"""SQLite rewrite of the data-storage loader, retaining the original 6-table model.

Run from the project root:
    python student3/load_to_sqlite.py
No PostgreSQL server, password, or psycopg package is needed.
"""
from __future__ import annotations
import argparse
import csv
csv.field_size_limit(2**31 - 1)  # Raw GBFS JSON payloads can exceed the default 128 KB limit.
from decimal import Decimal, InvalidOperation
import json
import logging
from pathlib import Path
import sqlite3
import sys
import time
from datetime import datetime, timezone

from prepare_raw_payloads import prepare

TABLES = [
    dict(table='stations', csv='stations_clean.csv', pk=['city','station_id'],
         coalesce=['name', 'latitude', 'longitude', 'capacity']),
    dict(table='station_status_history', csv='station_status_history_clean.csv',
         pk=['city','station_id','collected_at'], parent=['city','station_id']),
    dict(table='feed_freshness_history', csv='feed_freshness_history.csv', pk=['city','collected_at']),
    dict(table='free_vehicle_type_counts', csv='free_vehicle_type_counts.csv',
         pk=['city','collected_at','feed_name','vehicle_type_id']),
    dict(table='raw_gbfs_feed_stage', csv='raw_station_feed_payloads.csv',
         pk=['city','collected_at','feed_name'], rename={'payload_json':'payload'},
         allowed={'feed_name': {'station_information','station_status'}}),
]
ALL_TABLES = ['cities'] + [item['table'] for item in TABLES]
FORBIDDEN = {'bike_id', 'vehicle_id'}
BOOLEAN_FIELDS = {
    'invalid_coordinates', 'observed_in_current_snapshot', 'info_feed_stale_by_ttl',
    'status_feed_stale_by_ttl', 'info_feed_timestamp_ahead_of_collection',
    'status_feed_timestamp_ahead_of_collection', 'last_reported_stale_over_24h',
    'last_reported_future_vs_collection','status_missing','raw_snapshot_matched',
    'feed_stale_by_ttl',
    'capacity_exceeded','last_reported_placeholder_86400','station_not_installed',
    'inactive_station_placeholder_timestamp',
}
log = logging.getLogger('sqlite_loader')


def setup_logging(out_dir: Path):
    out_dir.mkdir(parents=True, exist_ok=True)
    log.setLevel(logging.INFO)
    for old in log.handlers[:]:
        old.close()
        log.removeHandler(old)
    formatter = logging.Formatter('%(asctime)s | %(levelname)s | %(message)s')
    for handler in (logging.StreamHandler(sys.stdout),
                    logging.FileHandler(out_dir / 'load.log', encoding='utf-8')):
        handler.setFormatter(formatter)
        log.addHandler(handler)


def connect(db: Path):
    db.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db)
    conn.execute('PRAGMA foreign_keys = ON')
    conn.execute('PRAGMA busy_timeout = 30000')
    if conn.execute('PRAGMA foreign_keys').fetchone()[0] != 1:
        raise RuntimeError('SQLite foreign keys could not be enabled')
    return conn


def read_csv(path: Path):
    with path.open(encoding='utf-8-sig', newline='') as fh:
        reader = csv.DictReader(fh)
        if not reader.fieldnames:
            raise ValueError(f'CSV is missing headers: {path}')
        return list(reader), reader.fieldnames


def validate(spec, rows, fieldnames, known_stations):
    rename = spec.get('rename', {})
    fieldnames = [rename.get(f,f) for f in fieldnames]
    rows = [{rename.get(k,k):v for k,v in row.items()} for row in rows]
    required = set(spec['pk']) | {'city'} | set(spec.get('allowed', {}))
    if not required.issubset(fieldnames):
        raise ValueError(f"{spec['csv']} missing columns {sorted(required-set(fieldnames))}")
    seen = set()
    good, bad = [], []
    for row in rows:
        for key in FORBIDDEN & row.keys():
            row.pop(key, None)
        missing = next((k for k in spec['pk'] if not str(row.get(k,'')).strip()), None)
        reason = f'missing key column {missing}' if missing else ''
        if not reason:
            for k, allowed in spec.get('allowed', {}).items():
                if row[k] not in allowed:
                    reason = f'{k} is not an accepted feed name'
                    break
        if not reason and known_stations is not None and 'parent' in spec:
            if tuple(row[k] for k in spec['parent']) not in known_stations:
                reason = 'no matching (city, station_id) in stations'
        key = tuple(row[k] for k in spec['pk'])
        if not reason and key in seen:
            reason = 'duplicate primary key in file (first valid row kept)'
        if reason:
            bad.append(dict(table=spec['table'], reject_reason=reason, **row))
        else:
            seen.add(key)
            good.append(row)
    return good, bad


def convert(value, field, affinity):
    if value is None or value == '':
        return None
    if field in BOOLEAN_FIELDS:
        val = str(value).strip().lower()
        if val in {'true', '1'}: return 1
        if val in {'false', '0'}: return 0
        raise ValueError(f'Invalid boolean value for {field}: {value!r}')
    if field == 'payload':
        json.loads(value)  # Fail before SQL when the source is not valid JSON.
        return value
    if affinity == 'INTEGER':
        try:
            v = Decimal(str(value))
            if not v.is_finite() or v != v.to_integral_value():
                raise ValueError(f'Invalid integer for {field}: {value!r}')
            return int(v)
        except InvalidOperation as exc:
            raise ValueError(f'Invalid integer for {field}: {value!r}') from exc
    if affinity == 'REAL':
        try:
            v = Decimal(str(value))
            if not v.is_finite():
                raise ValueError(f'Invalid number for {field}: {value!r}')
            return float(v)
        except InvalidOperation as exc:
            raise ValueError(f'Invalid number for {field}: {value!r}') from exc
    return value


def columns_for(conn, table):
    return {r[1]: r[2].upper() for r in conn.execute(f'PRAGMA table_info("{table}")')}


def make_upsert(table, cols, pk, coalesce):
    qcols = ', '.join('"'+c+'"' for c in cols)
    qs = ', '.join('?' for _ in cols)
    qpk = ', '.join('"'+c+'"' for c in pk)
    updates = []
    for c in cols:
        if c in pk: continue
        q = '"'+c+'"'
        val = f'COALESCE(excluded.{q}, "{table}".{q})' if c in coalesce else f'excluded.{q}'
        updates.append(f'{q}={val}')
    action = 'DO UPDATE SET '+', '.join(updates) if updates else 'DO NOTHING'
    return f'INSERT INTO "{table}" ({qcols}) VALUES ({qs}) ON CONFLICT ({qpk}) {action}'


def load(root: Path, db_path: Path, skip_schema=False, regenerate_raw=False, raw_source=None):
    data_dir = root / 'cleaned_output'
    out_dir = root / 'student3_output'
    setup_logging(out_dir)
    started = time.time()
    timestamp = datetime.now(timezone.utc).isoformat(timespec='seconds')
    report = dict(run_at_utc=timestamp, engine='SQLite', database=str(db_path), status='failed', tables={})
    conn = None
    try:
        prepare(root, force=regenerate_raw, raw_source=raw_source)
        frames, rejected = {}, []
        station_keys = None
        for spec in TABLES:
            path = data_dir / spec['csv']
            rows, fieldnames = read_csv(path)
            clean, bad = validate(spec, rows, fieldnames, station_keys)
            frames[spec['table']] = (clean, len(rows))
            rejected.extend(bad)
            if spec['table'] == 'stations':
                station_keys = {(r['city'], r['station_id']) for r in clean}
            log.info('Validated %-31s input=%5d, valid=%5d, rejected=%d', spec['table'],len(rows),len(clean),len(bad))

        rejects = out_dir / 'load_rejected_rows.csv'
        fields = ['table','reject_reason'] + sorted(set().union(*(set(r) for r in rejected)) - {'table','reject_reason'}) if rejected else ['table','reject_reason']
        with rejects.open('w',encoding='utf-8',newline='') as fh:
            w = csv.DictWriter(fh, fieldnames=fields)
            w.writeheader(); w.writerows(rejected)

        conn = connect(db_path)
        if not skip_schema:
            # Apply schema before the data transaction; any data load errors roll back all inserts/updates.
            conn.executescript((root/'sqlite_schema.sql').read_text(encoding='utf-8'))
        before = {table: conn.execute(f'SELECT COUNT(*) FROM {table}').fetchone()[0] for table in ALL_TABLES}
        conn.execute('BEGIN IMMEDIATE')
        try:
            cities = sorted({row['city'] for clean,_ in frames.values() for row in clean})
            conn.executemany('INSERT INTO cities (city) VALUES (?) ON CONFLICT(city) DO NOTHING', [(c,) for c in cities])
            report['tables']['cities'] = dict(csv_rows=None, rows_sent=len(cities), rejected_before_load=0)
            for spec in TABLES:
                table = spec['table']; valid, total = frames[table]
                affinities = columns_for(conn,table)
                csv_cols = list(valid[0]) if valid else list(read_csv(data_dir/spec['csv'])[1])
                cols = [c for c in csv_cols if c in affinities and c not in FORBIDDEN]
                for pk in spec['pk']:
                    if pk not in cols: raise ValueError(f'{table}: primary key column missing: {pk}')
                sql = make_upsert(table,cols,spec['pk'],spec.get('coalesce', []))
                # Keep rows as Python types, not implicit SQLite coercions; empty strings => NULL.
                tuples = [tuple(convert(row.get(c),c,affinities[c]) for c in cols) for row in valid]
                conn.executemany(sql, tuples)
                report['tables'][table] = dict(csv_rows=total,rows_sent=len(valid),rejected_before_load=total-len(valid))
                log.info('Upserted %-31s rows=%d', table,len(valid))
            violation = conn.execute('PRAGMA foreign_key_check').fetchall()
            if violation: raise sqlite3.IntegrityError(f'Foreign-key violations: {violation[:3]}')
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        after = {table: conn.execute(f'SELECT COUNT(*) FROM {table}').fetchone()[0] for table in ALL_TABLES}
        for table in ALL_TABLES:
            item=report['tables'][table]
            item['db_rows_before'] = before[table]
            item['db_rows_after'] = after[table]
            item['new_rows_inserted'] = after[table]-before[table]
            item['existing_rows_updated'] = (item.get('rows_sent',0)-item['new_rows_inserted']) if table != 'cities' else 0
        report['status'] = 'committed'
        report['rerun'] = any(before[t]>0 for t in ALL_TABLES)
        report['duration_seconds'] = round(time.time()-started,2)
        log.info('LOAD COMMITTED. New rows inserted: %s', {t:after[t]-before[t] for t in ALL_TABLES})
        log.info('Rows now in database: %s', {t:after[t] for t in ALL_TABLES})
    except Exception as exc:
        log.exception('Load failed; SQL data transaction rolled back: %s',exc)
        report['error']=f'{type(exc).__name__}: {exc}'
    finally:
        if conn: conn.close()
        (out_dir/'load_report.json').write_text(json.dumps(report,indent=2,ensure_ascii=False),encoding='utf-8')
    if report['status'] != 'committed': return 1
    runs=out_dir/'load_runs.csv'
    with runs.open('a',encoding='utf-8',newline='') as f:
        w=csv.writer(f)
        if f.tell()==0: w.writerow(['run_at_utc','table','rows_sent','db_rows_before','db_rows_after','new_rows_inserted'])
        for t in ALL_TABLES:
            x=report['tables'][t]
            w.writerow([timestamp,t,x.get('rows_sent'),x['db_rows_before'],x['db_rows_after'],x['new_rows_inserted']])
    return 0


def main():
    ap=argparse.ArgumentParser(description='Load cleaned GBFS data into SQLite')
    ap.add_argument('--project-root',type=Path,default=Path(__file__).resolve().parent.parent)
    ap.add_argument('--db',type=Path,default=None,help='SQLite database path; default student3_output/bike_sharing.sqlite')
    ap.add_argument('--skip-schema',action='store_true')
    ap.add_argument('--regenerate-raw',action='store_true')
    ap.add_argument('--raw-source',type=Path,default=None,help='Stage 1 ZIP or folder holding the raw JSON')
    args=ap.parse_args()
    root=args.project_root.resolve()
    db=(args.db if args.db is not None else root/'student3_output/bike_sharing.sqlite').resolve()
    return load(root,db,args.skip_schema,args.regenerate_raw,args.raw_source)


if __name__=='__main__':
    sys.exit(main())

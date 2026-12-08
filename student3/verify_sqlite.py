"""Automated SQLite storage verification; writes JSON and Markdown evidence.
Run: python student3/verify_sqlite.py
"""
from __future__ import annotations
import argparse
import csv
csv.field_size_limit(2**31-1)
import json
from datetime import datetime,timezone
from pathlib import Path
import sqlite3
import sys
from load_to_sqlite import connect, TABLES, ALL_TABLES


def csv_count_and_keys(path, key_cols):
    keys=set()
    with path.open(encoding='utf-8-sig',newline='') as f:
        for row in csv.DictReader(f):
            keys.add(tuple(row[c] for c in key_cols))
    return keys


def missing_keys(con, table, key_cols, keys):
    """How many CSV keys of this load batch are NOT in the database (must be 0)."""
    con.execute('DROP TABLE IF EXISTS temp.batch_keys')
    con.execute(f'CREATE TEMP TABLE batch_keys ({", ".join(key_cols)})')
    con.executemany(f'INSERT INTO temp.batch_keys VALUES ({", ".join("?" * len(key_cols))})', list(keys))
    on=' AND '.join(f'b.{c} = t.{c}' for c in key_cols)
    return con.execute(f'SELECT COUNT(*) FROM temp.batch_keys b LEFT JOIN "{table}" t ON {on} '
                       f'WHERE t.{key_cols[0]} IS NULL').fetchone()[0]


def scalar(conn, q, params=()):
    return conn.execute(q,params).fetchone()[0]


def verify(root, dbpath):
    results=[]
    def check(name, passed, detail=''):
        results.append(dict(check=name,passed=bool(passed),detail=str(detail)))
        print(f"[{'PASS' if passed else 'FAIL'}] {name}: {detail}")
    con=connect(dbpath)
    out=root/'student3_output'
    out.mkdir(exist_ok=True)
    sums={}
    try:
        # The database keeps the full history of all loads, so the check is: every row of
        # the latest cleaned batch is in the database (nothing lost), and the database has
        # at least as many rows. On a fresh build both numbers are equal.
        for spec in TABLES:
            t=spec['table']; keys=csv_count_and_keys(root/'cleaned_output'/spec['csv'],spec['pk'])
            got=scalar(con,f'SELECT COUNT(*) FROM "{t}"')
            lost=missing_keys(con,t,spec['pk'],keys)
            check('all batch rows stored: '+t,lost==0 and got>=len(keys),
                  f'CSV unique={len(keys)}, missing in SQLite={lost}, SQLite total={got}')
        check('cities count',scalar(con,'SELECT COUNT(*) FROM cities')==3,'3 cities expected')
        check('no duplicate station keys',scalar(con,'SELECT COUNT(*) FROM (SELECT city,station_id FROM stations GROUP BY city,station_id HAVING COUNT(*)>1)')==0)
        check('no duplicate history keys',scalar(con,'SELECT COUNT(*) FROM (SELECT city,station_id,collected_at FROM station_status_history GROUP BY city,station_id,collected_at HAVING COUNT(*)>1)')==0)
        check('no orphan records',scalar(con,'SELECT COUNT(*) FROM station_status_history h LEFT JOIN stations s ON h.city=s.city AND h.station_id=s.station_id WHERE s.station_id IS NULL')==0)
        check('no orphan stations',scalar(con,'SELECT COUNT(*) FROM stations s LEFT JOIN cities c ON s.city=c.city WHERE c.city IS NULL')==0)
        check('SQLite foreign keys enabled',scalar(con,'PRAGMA foreign_keys')==1)
        fk={t:len(list(con.execute(f'PRAGMA foreign_key_list("{t}")'))) for t in ALL_TABLES}
        indexes={t:[r[1] for r in con.execute(f'PRAGMA index_list("{t}")')] for t in ALL_TABLES}
        have_pks=all(any('autoindex' in x for x in indexes[t]) for t in ALL_TABLES)
        check('primary keys and foreign keys defined',have_pks and all(fk[t]>0 for t in ALL_TABLES if t!='cities'),str(fk))

        city,station_id=con.execute('SELECT city,station_id FROM stations ORDER BY city,station_id LIMIT 1').fetchone()
        existing=scalar(con,'SELECT collected_at FROM station_status_history WHERE city=? AND station_id=? LIMIT 1',(city,station_id))
        ts='2026-12-02T00:00:00Z'
        negative=[
            ('reject status with unknown station','INSERT INTO station_status_history(city,station_id,collected_at) VALUES (?,?,?)',(city,'NO_SUCH_STATION',ts)),
            ('reject negative bikes','INSERT INTO station_status_history(city,station_id,collected_at,bikes_available) VALUES (?,?,?,-5)',(city,station_id,ts)),
            ('reject invalid latitude','INSERT INTO stations(city,station_id,latitude,metadata_collected_at) VALUES (?,?,200,?)',(city,'TEST_BAD_LAT',ts)),
            ('reject duplicate observation','INSERT INTO station_status_history(city,station_id,collected_at) VALUES (?,?,?)',(city,station_id,existing)),
            ('reject station in unknown city','INSERT INTO stations(city,station_id,metadata_collected_at) VALUES (?,?,?)',('Atlantis','X1',ts)),
            ('reject NULL station_id','INSERT INTO stations(city,station_id,metadata_collected_at) VALUES (?,NULL,?)',(city,ts)),
        ]
        # SAVEPOINT per negative test; never persist test rows even if a check unexpectedly succeeds.
        for name,sql,params in negative:
            con.execute('SAVEPOINT negative_test')
            rejected=False
            try:
                con.execute(sql,params)
            except sqlite3.IntegrityError:
                rejected=True
            finally:
                con.execute('ROLLBACK TO negative_test')
                con.execute('RELEASE negative_test')
            check(name,rejected,'constraint rejected test row' if rejected else 'ERROR: invalid row accepted')
        check('negative tests leave no test rows', scalar(con,"SELECT COUNT(*) FROM stations WHERE station_id IN ('TEST_BAD_LAT','X1')")==0)
        with (root/'cleaned_output/stations_clean.csv').open(encoding='utf-8-sig',newline='') as f:
            empty={(r['city'],r['station_id']) for r in csv.DictReader(f) if r['capacity']==''}
        con.execute('DROP TABLE IF EXISTS temp.k'); con.execute('CREATE TEMP TABLE k (city, station_id)')
        con.executemany('INSERT INTO temp.k VALUES (?,?)',list(empty))
        zero=scalar(con,'SELECT COUNT(*) FROM temp.k JOIN stations s USING (city, station_id) WHERE s.capacity = 0')
        nulls=scalar(con,'SELECT COUNT(*) FROM stations WHERE capacity IS NULL')
        check('empty capacity never stored as 0',zero==0,f'CSV empty={len(empty)}, stored as 0={zero}, SQLite NULL={nulls}')
        with (root/'cleaned_output/station_status_history_clean.csv').open(encoding='utf-8-sig',newline='') as f:
            ttl0={(r['city'],r['station_id'],r['collected_at']) for r in csv.DictReader(f) if r['status_ttl_seconds'] in ('0','0.0')}
        con.execute('DROP TABLE IF EXISTS temp.t0'); con.execute('CREATE TEMP TABLE t0 (city, station_id, collected_at)')
        con.executemany('INSERT INTO temp.t0 VALUES (?,?,?)',list(ttl0))
        kept=scalar(con,'SELECT COUNT(*) FROM temp.t0 JOIN station_status_history h USING (city, station_id, collected_at) '
                        'WHERE h.status_ttl_seconds = 0')
        check('TTL zero preserved',kept==len(ttl0),f'CSV rows with TTL 0={len(ttl0)}, SQLite={kept}')
        leaked=[]
        for table in ALL_TABLES:
            leaked.extend([(table,r[1]) for r in con.execute(f'PRAGMA table_info("{table}")') if r[1] in {'bike_id','vehicle_id'}])
        check('no rotating bike or vehicle identifiers',not leaked,str(leaked or 'none'))
        invalid_json=scalar(con,'SELECT COUNT(*) FROM raw_gbfs_feed_stage WHERE NOT json_valid(payload)')
        check('all staged raw GBFS JSON documents valid',invalid_json==0,f'invalid={invalid_json}')
        # Data-quality checks added in the revised version.
        recomputed=scalar(con,'SELECT COUNT(*) FROM station_status_history WHERE bikes_available+docks_available>station_capacity')
        flagged=scalar(con,'SELECT COUNT(*) FROM station_status_history WHERE capacity_exceeded=1')
        check('capacity rule: every row above capacity is flagged',recomputed==flagged,f'above capacity={recomputed}, flagged={flagged}')
        wrong=scalar(con,'SELECT COUNT(*) FROM station_status_history WHERE last_reported_placeholder_86400=1 AND is_installed=1')
        known=scalar(con,'SELECT COUNT(*) FROM station_status_history WHERE last_reported_placeholder_86400=1 AND is_installed IS NOT NULL')
        check('86400 placeholder rows are not-installed stations',wrong==0,f'rows with known status={known}, installed={wrong}')
        dated=scalar(con,'SELECT COUNT(*) FROM station_status_history WHERE last_reported_placeholder_86400=1 AND last_reported IS NOT NULL')
        check('86400 placeholder never stored as a date',dated==0,f'stored as date={dated}')
        try:
            con.execute('SAVEPOINT false_flag')
            con.execute("UPDATE station_status_history SET capacity_exceeded=1 WHERE rowid=(SELECT rowid FROM station_status_history WHERE capacity_exceeded=0 LIMIT 1)")
            rejected=False
        except sqlite3.IntegrityError:
            rejected=True
        finally:
            con.execute('ROLLBACK TO false_flag'); con.execute('RELEASE false_flag')
        check('reject false capacity flag',rejected,'CHECK constraint rejected test update' if rejected else 'ERROR: accepted')
        sums['data_quality']=[dict(zip([d[0] for d in cur.description],r)) for cur in [con.execute('SELECT * FROM vw_data_quality_summary ORDER BY city')] for r in cur.fetchall()] if scalar(con,"SELECT COUNT(*) FROM sqlite_master WHERE name='vw_data_quality_summary'") else []
        sums['stations_per_city']=[dict(city=c,stations=n,in_current_snapshot=k) for c,n,k in con.execute(
            'SELECT city,COUNT(*),SUM(observed_in_current_snapshot) FROM stations GROUP BY city ORDER BY city')]
        sums['collections_per_city']=[dict(city=c,snapshots=n,first_collection=a,last_collection=b,status_rows=k) for c,n,a,b,k in con.execute(
            'SELECT city,COUNT(DISTINCT collected_at),MIN(collected_at),MAX(collected_at),COUNT(*) '
            'FROM station_status_history GROUP BY city ORDER BY city')]
    finally:
        con.close()

    success=sum(x['passed'] for x in results)
    report=dict(run_at_utc=datetime.now(timezone.utc).isoformat(timespec='seconds'),engine='SQLite',database=str(dbpath),passed=success,total=len(results),checks=results,summaries=sums)
    (out/'storage_verification_report.json').write_text(json.dumps(report,indent=2,ensure_ascii=False),encoding='utf-8')
    lines=['# SQLite Storage Verification Report','',f"Result: **{success}/{len(results)} checks passed**",'', '| # | Check | Result | Detail |','|---|---|---|---|']
    for i,r in enumerate(results,1):
        lines.append(f"| {i} | {r['check']} | {'PASS' if r['passed'] else 'FAIL'} | {r['detail'].replace('|','/')} |")
    lines+=['','## Stations per city','', '| City | Stations | Current snapshot |','|---|---:|---:|']
    for r in sums['stations_per_city']:
        lines.append(f"| {r['city']} | {r['stations']} | {r['in_current_snapshot']} |")
    lines+=['','## Historical observations','', '| City | Snapshots | Status rows |','|---|---:|---:|']
    for r in sums['collections_per_city']:
        lines.append(f"| {r['city']} | {r['snapshots']} | {r['status_rows']} |")
    (out/'storage_verification_report.md').write_text('\n'.join(lines)+'\n',encoding='utf-8')
    print(f'\nRESULT: {success}/{len(results)} checks passed')
    return 0 if success==len(results) else 1


if __name__=='__main__':
    ap=argparse.ArgumentParser()
    ap.add_argument('--project-root',type=Path,default=Path(__file__).resolve().parent.parent)
    ap.add_argument('--db',type=Path,default=None)
    args=ap.parse_args()
    root=args.project_root.resolve();db=(args.db or root/'student3_output/bike_sharing.sqlite').resolve()
    sys.exit(verify(root,db))

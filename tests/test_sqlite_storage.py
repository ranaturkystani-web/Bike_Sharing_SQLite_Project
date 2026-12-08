"""Self-contained SQLite storage tests; no PostgreSQL instance is required.
Run: python -m unittest discover -s tests -p 'test_sqlite_storage.py' -v
"""
from __future__ import annotations
import csv
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'student3'))
from load_to_sqlite import connect, load, convert, make_upsert

ROOT=Path(__file__).resolve().parents[1]


class TestSQLiteStorage(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        (self.root/'student3_output').mkdir()
        (self.root/'cleaned_output').mkdir()
        (self.root/'sqlite_schema.sql').write_text((ROOT/'sqlite_schema.sql').read_text(encoding='utf-8'),encoding='utf-8')

    def connection(self):
        c=connect(self.root/'student3_output/test.sqlite')
        c.executescript((self.root/'sqlite_schema.sql').read_text(encoding='utf-8'))
        return c

    def write_csv(self, name, fieldnames, rows):
        p=self.root/'cleaned_output'/name
        with p.open('w',encoding='utf-8',newline='') as f:
            w=csv.DictWriter(f,fieldnames=fieldnames)
            w.writeheader();w.writerows(rows)

    def minimal_files(self, invalid_bikes=False):
        self.write_csv('stations_clean.csv',['city','station_id','metadata_collected_at','latitude','longitude','capacity','invalid_coordinates','observed_in_current_snapshot'],[
            dict(city='Barcelona',station_id='A1',metadata_collected_at='2026-11-29T00:00:00Z',latitude='41.2',longitude='2.1',capacity='',invalid_coordinates='False',observed_in_current_snapshot='True')])
        self.write_csv('station_status_history_clean.csv',['city','station_id','collected_at','bikes_available','status_ttl_seconds','status_missing','raw_snapshot_matched'],[
            dict(city='Barcelona',station_id='A1',collected_at='2026-11-29T00:00:00Z',bikes_available='-5' if invalid_bikes else '2',status_ttl_seconds='0',status_missing='False',raw_snapshot_matched='True')])
        self.write_csv('feed_freshness_history.csv',['city','collected_at','status_ttl_seconds'],[
            dict(city='Barcelona',collected_at='2026-11-29T00:00:00Z',status_ttl_seconds='0')])
        self.write_csv('free_vehicle_type_counts.csv',['city','collected_at','feed_name','vehicle_type_id','available_vehicle_count','total_vehicle_records_observed'],[])
        self.write_csv('raw_station_feed_payloads.csv',['city','collected_at','feed_name','payload_json'],[
            dict(city='Barcelona',collected_at='2026-11-29T00:00:00Z',feed_name='station_status',payload_json='{"data":{"stations":[]}}')])

    def test_boolean_numeric_conversion(self):
        self.assertEqual(convert('True','observed_in_current_snapshot','INTEGER'),1)
        self.assertEqual(convert('False','observed_in_current_snapshot','INTEGER'),0)
        self.assertEqual(convert('0.0','status_ttl_seconds','INTEGER'),0)
        self.assertIsNone(convert('','capacity','INTEGER'))

    def test_bad_integer_is_not_silently_coerced(self):
        with self.assertRaises(ValueError):
            convert('0.5','capacity','INTEGER')

    def test_fks_are_enforced(self):
        with self.connection() as c:
            self.assertEqual(c.execute('PRAGMA foreign_keys').fetchone()[0],1)
            with self.assertRaises(sqlite3.IntegrityError):
                c.execute("INSERT INTO stations(city,station_id,metadata_collected_at) VALUES ('no-city','S1','2026-11-29')")

    def test_negative_values_rejected(self):
        with self.connection() as c:
            c.execute("INSERT INTO cities(city) VALUES ('Barcelona')")
            c.execute("INSERT INTO stations(city,station_id,metadata_collected_at) VALUES ('Barcelona','S1','2026-11-29')")
            with self.assertRaises(sqlite3.IntegrityError):
                c.execute("INSERT INTO station_status_history(city,station_id,collected_at,bikes_available) VALUES ('Barcelona','S1','2026-11-29',-8)")

    def test_json_validated(self):
        with self.connection() as c:
            c.execute("INSERT INTO cities(city) VALUES ('Barcelona')")
            with self.assertRaises(sqlite3.IntegrityError):
                c.execute("INSERT INTO raw_gbfs_feed_stage(city,collected_at,feed_name,payload) VALUES ('Barcelona','2026-11-29','station_status','not-json')")

    def test_atomic_rollback_after_data_constraint_failure(self):
        self.minimal_files(invalid_bikes=True)
        db=self.root/'student3_output/test.sqlite'
        self.assertEqual(load(self.root,db),1)
        with connect(db) as c:
            self.assertEqual(c.execute('SELECT COUNT(*) FROM cities').fetchone()[0],0)
            self.assertEqual(c.execute('SELECT COUNT(*) FROM stations').fetchone()[0],0)

    def test_rerun_does_not_duplicate(self):
        self.minimal_files(invalid_bikes=False)
        db=self.root/'student3_output/test.sqlite'
        self.assertEqual(load(self.root,db),0)
        self.assertEqual(load(self.root,db),0)
        with connect(db) as c:
            self.assertEqual(c.execute('SELECT COUNT(*) FROM stations').fetchone()[0],1)
            self.assertEqual(c.execute('SELECT COUNT(*) FROM station_status_history').fetchone()[0],1)
            self.assertEqual(c.execute('SELECT status_ttl_seconds FROM station_status_history').fetchone()[0],0)


if __name__=='__main__': unittest.main()

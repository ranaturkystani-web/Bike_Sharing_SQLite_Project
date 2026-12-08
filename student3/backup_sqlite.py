"""Portable backup of the SQLite database via SQLite's online backup API."""
from pathlib import Path
import sqlite3
import argparse

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument('--project-root',type=Path,default=Path(__file__).resolve().parent.parent)
    args=ap.parse_args()
    root=args.project_root.resolve()
    source=root/'student3_output/bike_sharing.sqlite'
    target=root/'student3_output/bike_sharing_backup.sqlite'
    if not source.is_file(): raise FileNotFoundError(source)
    with sqlite3.connect(source) as src, sqlite3.connect(target) as dst:
        src.backup(dst)
        integrity=dst.execute('PRAGMA integrity_check').fetchone()[0]
        if integrity != 'ok': raise RuntimeError(f'Backup integrity failed: {integrity}')
        n=dst.execute('SELECT COUNT(*) FROM station_status_history').fetchone()[0]
    print(f'Backup: {target}\nIntegrity: {integrity}; status rows: {n}')

if __name__=='__main__': main()

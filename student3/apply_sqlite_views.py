"""Create/recreate the SQLite analytics views (sql_transformations_sqlite.sql)."""
from pathlib import Path
import argparse
from load_to_sqlite import connect

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument('--project-root',type=Path,default=Path(__file__).resolve().parent.parent)
    ap.add_argument('--db',type=Path,default=None)
    args=ap.parse_args()
    root=args.project_root.resolve()
    path=(args.db or root/'student3_output/bike_sharing.sqlite').resolve()
    with connect(path) as con:
        con.executescript((root/'sql_transformations_sqlite.sql').read_text(encoding='utf-8'))
        con.commit()
        views=[r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='view' ORDER BY name")]
        print(f'Created {len(views)} SQLite views:')
        for view in views: print('  '+view)
        for view in views:
            cnt=con.execute(f'SELECT COUNT(*) FROM {view}').fetchone()[0]
            print(f'{view}: {cnt:,} rows')

if __name__=='__main__': main()

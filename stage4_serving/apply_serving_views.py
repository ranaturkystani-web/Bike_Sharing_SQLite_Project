"""Create the Stage 4 serving views (stage4_serving/serving_views.sql) in the SQLite database."""
from __future__ import annotations

import argparse
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REQUIRED_STAGE3_VIEWS = {"vw_latest_station_status", "vw_data_quality_summary"}


def apply(db: Path) -> dict[str, int]:
    con = sqlite3.connect(db)
    try:
        existing = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='view'")}
        missing = REQUIRED_STAGE3_VIEWS - existing
        if missing:
            raise RuntimeError(f"Stage 3 views missing (run student3/apply_sqlite_views.py first): {sorted(missing)}")
        con.executescript((ROOT / "stage4_serving" / "serving_views.sql").read_text(encoding="utf-8"))
        con.commit()
        views = [r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='view' AND name LIKE 'vw_s4_%' ORDER BY name")]
        return {v: con.execute(f"SELECT COUNT(*) FROM {v}").fetchone()[0] for v in views}
    finally:
        con.close()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", type=Path, default=ROOT / "student3_output" / "bike_sharing.sqlite")
    counts = apply(ap.parse_args().db)
    print(f"Created {len(counts)} Stage 4 serving views:")
    for name, n in counts.items():
        print(f"  {name}: {n:,} rows")


if __name__ == "__main__":
    main()

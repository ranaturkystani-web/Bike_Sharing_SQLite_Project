"""Stage 4 - one place that reads the serving views and defines every metric.

The dashboard (dashboard.py) and the analytics report (build_analytics.py) both use
these functions, so they always show the same numbers, and every number comes from
a SQL view in stage4_serving/serving_views.sql.
"""
from __future__ import annotations

import os
import sqlite3
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DB = Path(os.getenv("BIKE_DB_PATH", ROOT / "student3_output" / "bike_sharing.sqlite"))
DEFAULT_METADATA_DB = Path(os.getenv("BIKE_METADATA_DB", ROOT / "pipeline_runs" / "pipeline_metadata.sqlite"))

CITIES = ["New York", "Paris", "Barcelona"]
# Categorical colors in a fixed order (validated for colour-blind readers, all pairs).
CITY_COLORS = {"New York": "#257de0", "Paris": "#f47230", "Barcelona": "#00b894"}

METRICS = [
    # name, view, formula, meaning
    ("Stations", "vw_s4_city_kpis.stations", "COUNT(*) in the newest snapshot",
     "Stations listed by the operator at the last collection."),
    ("Stations in service", "vw_s4_city_kpis.stations_in_service", "is_installed = 1 (last known value for older snapshots)",
     "Stations that are physically installed."),
    ("Bikes available", "vw_s4_city_kpis.bikes_available", "SUM(bikes_available), stations in service",
     "Bikes a rider can take right now."),
    ("Docks available", "vw_s4_city_kpis.docks_available", "SUM(docks_available), stations in service",
     "Free places where a rider can return a bike."),
    ("Fill rate %", "vw_s4_city_kpis.fill_pct", "100 * bikes / (bikes + docks)",
     "How full the system is. 50% means half of the usable places hold a bike."),
    ("Empty stations %", "vw_s4_city_kpis.empty_pct", "100 * stations with 0 bikes (renting) / stations in service",
     "Share of stations where a rider cannot take a bike."),
    ("Full stations %", "vw_s4_city_kpis.full_pct", "100 * stations with 0 docks (returning) / stations in service",
     "Share of stations where a rider cannot return a bike."),
    ("Empty share of a station %", "vw_s4_station_problem_frequency.empty_share_pct",
     "100 * snapshots with 0 bikes / snapshots in service", "How often one station was empty during the day."),
    ("Quality flag rate %", "vw_s4_quality_rates.*_pct", "100 * flagged rows / status rows",
     "How much of the data carries each data-quality flag."),
]

LIMITS = [
    "The data covers one day (29 Nov 2026, about 10 hours, 7-10 snapshots per city). It shows the state "
    "during that day, not weekly or seasonal patterns.",
    "Snapshots are not evenly spaced in time, so the trend lines connect real collection times only.",
    "Cities are compared with the same formulas, but each operator defines its own feeds "
    "(for example capacity and disabled bikes), so small differences between cities are not meaningful.",
    "Older snapshots do not report whether a station is installed; the station's last known status is used "
    "(column status_source in vw_s4_station_status).",
]


def connect(db: Path | str | None = None) -> sqlite3.Connection:
    path = Path(db or DEFAULT_DB)
    if not path.exists():
        raise FileNotFoundError(f"Database not found: {path}. Run: python run_pipeline.py")
    con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)  # serving layer is read-only
    return con


def query(sql: str, db=None, params=()) -> pd.DataFrame:
    with connect(db) as con:
        return pd.read_sql_query(sql, con, params=params)


def city_kpis(db=None) -> pd.DataFrame:
    return query("SELECT * FROM vw_s4_city_kpis", db).set_index("city").reindex(CITIES).reset_index()


def city_timeline(db=None) -> pd.DataFrame:
    df = query("SELECT * FROM vw_s4_city_timeline ORDER BY city, collected_at", db)
    df["collected_at"] = pd.to_datetime(df["collected_at"], utc=True, format="ISO8601")
    return df


def station_latest(db=None) -> pd.DataFrame:
    return query("SELECT * FROM vw_s4_station_latest", db)


def problem_stations(db=None, kind: str = "empty", top: int = 10) -> pd.DataFrame:
    column = "empty_share_pct" if kind == "empty" else "full_share_pct"
    times = "times_empty" if kind == "empty" else "times_full"
    return query(
        f"""SELECT * FROM (
                SELECT city, station_id, name, capacity, snapshots_in_service, {times} AS times,
                       {column} AS share_pct,
                       ROW_NUMBER() OVER (PARTITION BY city ORDER BY {column} DESC, snapshots_in_service DESC, name) AS rk
                FROM vw_s4_station_problem_frequency)
            WHERE rk <= ? ORDER BY city, rk""", db, params=(top,))


def quality_rates(db=None) -> pd.DataFrame:
    return query("SELECT * FROM vw_s4_quality_rates", db).set_index("city").reindex(CITIES).reset_index()


def freshness(db=None) -> pd.DataFrame:
    return query("SELECT * FROM vw_s4_data_freshness", db).set_index("city").reindex(CITIES).reset_index()


def capacity_conflicts(db=None) -> pd.DataFrame:
    return query("SELECT * FROM vw_capacity_conflicts ORDER BY capacity_excess DESC, city, collected_at", db)


def pipeline_runs(metadata_db=None, limit: int = 20) -> dict[str, pd.DataFrame]:
    """Job, step and dataset tracking written by run_pipeline.py (empty frames if none yet)."""
    path = Path(metadata_db or DEFAULT_METADATA_DB)
    names = ["job_run", "step_run", "dataset_version", "column_lineage"]
    if not path.exists():
        return {n: pd.DataFrame() for n in names}
    with sqlite3.connect(f"file:{path}?mode=ro", uri=True) as con:
        jobs = pd.read_sql_query("SELECT * FROM job_run ORDER BY started_at DESC LIMIT ?", con, params=(limit,))
        last = jobs["run_id"].iloc[0] if len(jobs) else None
        steps = pd.read_sql_query("SELECT * FROM step_run WHERE run_id = ? ORDER BY started_at", con, params=(last,))
        data = pd.read_sql_query("SELECT * FROM dataset_version WHERE run_id = ? ORDER BY step, role, dataset",
                                 con, params=(last,))
        lineage = pd.read_sql_query("SELECT * FROM column_lineage ORDER BY stage, rowid", con)
    return {"job_run": jobs, "step_run": steps, "dataset_version": data, "column_lineage": lineage}

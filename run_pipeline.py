"""Run the whole pipeline: collect -> clean -> load -> views -> verify -> backup -> serve.

* Dependencies: every step lists the steps it needs. A step runs only when all of them
  succeeded; otherwise it is marked "skipped" (bad data never reaches the dashboard).
* Retries: a failed step is retried (PIPELINE_STEP_RETRIES, default 1) after a wait that
  doubles each time (PIPELINE_RETRY_WAIT_SECONDS, default 30).
* Tracking: every run, step attempt and dataset (rows, columns, SHA-256) is stored in
  pipeline_runs/pipeline_metadata.sqlite, with dataset-level and column-level lineage.
* Schedule: --interval-minutes and --runs repeat the whole pipeline at start-to-start intervals.
  The process must remain running; this is not a background service or hosted scheduler.

Examples (from the project root):
    python run_pipeline.py                       # rebuild from the submitted 29 Nov 2026 data
    python run_pipeline.py --collect             # collect fresh data first (needs internet)
    python run_pipeline.py --collect --interval-minutes 60 --runs 25   # hourly start-to-start for 24 h
"""
from __future__ import annotations

import argparse
import logging
import os
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

from pipeline_tracking import Tracker, now

ROOT = Path(__file__).resolve().parent
ARCHIVE = "input/Bike_Sharing_Project_Student1_Latest.zip"
STAGE1_OUTPUT = "stage1_output"
RUNS_DIR = ROOT / "pipeline_runs"
DB = "sqlite:student3_output/bike_sharing.sqlite#"
CLEAN = ["cleaned_output/stations_clean.csv", "cleaned_output/station_status_history_clean.csv",
         "cleaned_output/feed_freshness_history.csv", "cleaned_output/free_vehicle_type_counts.csv"]
TABLES = ["cities", "stations", "station_status_history", "feed_freshness_history",
          "free_vehicle_type_counts", "raw_gbfs_feed_stage"]
S3_VIEWS = ["vw_latest_station_status", "vw_station_status_enriched", "vw_city_availability_history",
            "vw_station_bike_change", "vw_station_fill_rank", "vw_capacity_conflicts", "vw_data_quality_summary"]
S4_VIEWS = ["vw_s4_station_status", "vw_s4_station_latest", "vw_s4_city_kpis", "vw_s4_city_timeline",
            "vw_s4_station_problem_frequency", "vw_s4_quality_rates", "vw_s4_data_freshness"]
SOURCES = ["https://gbfs.citibikenyc.com/gbfs/2.3/gbfs.json",
           "https://velib-metropole-opendata.smovengo.cloud/opendata/Velib_Metropole/gbfs.json",
           "https://barcelona.publicbikesystem.net/customer/gbfs/v3.0/gbfs.json"]


@dataclass
class Step:
    name: str
    command: list[str]
    needs: list[str] = field(default_factory=list)
    inputs: list[str] = field(default_factory=list)
    outputs: list[str] = field(default_factory=list)


def plan(collect: bool) -> list[Step]:
    py = sys.executable
    source = STAGE1_OUTPUT if collect else ARCHIVE
    steps = [
        Step("2_clean_and_validate", [py, "clean_bike_data.py", "--input", source, "--output", "cleaned_output"],
             needs=["1_collect"] if collect else [], inputs=[source],
             outputs=CLEAN + ["cleaned_output/validation_report.json", "cleaned_output/quality_report.json"]),
        Step("3_load_sqlite", [py, "student3/load_to_sqlite.py", "--regenerate-raw", "--raw-source", source],
             needs=["2_clean_and_validate"], inputs=CLEAN, outputs=[DB + t for t in TABLES]),
        Step("3_create_views", [py, "student3/apply_sqlite_views.py"], needs=["3_load_sqlite"],
             inputs=[DB + "stations", DB + "station_status_history"], outputs=[DB + v for v in S3_VIEWS]),
        Step("3_verify_storage", [py, "student3/verify_sqlite.py"], needs=["3_create_views"],
             inputs=[DB + t for t in TABLES], outputs=["student3_output/storage_verification_report.json"]),
        Step("3_backup", [py, "student3/backup_sqlite.py"], needs=["3_verify_storage"],
             inputs=["student3_output/bike_sharing.sqlite"], outputs=["student3_output/bike_sharing_backup.sqlite"]),
        Step("4_serving_views", [py, "stage4_serving/apply_serving_views.py"], needs=["3_create_views"],
             inputs=[DB + "station_status_history", DB + "stations", DB + "vw_data_quality_summary"],
             outputs=[DB + v for v in S4_VIEWS]),
        # The dashboard data is published only after the storage checks passed.
        Step("4_build_analytics", [py, "stage4_serving/build_analytics.py"],
             needs=["4_serving_views", "3_verify_storage"], inputs=[DB + v for v in S4_VIEWS],
             outputs=["stage4_output/analytics_report.html", "stage4_output/charts", "stage4_output/metrics",
                      "stage4_output/serving_manifest.json"]),
    ]
    if collect:
        steps.insert(0, Step("1_collect", [py, "stage1_ingestion/gbfs_ingest.py", "--city", "all",
                                           "--output", STAGE1_OUTPUT], inputs=SOURCES, outputs=[STAGE1_OUTPUT]))
    return steps


def setup_logger() -> logging.Logger:
    RUNS_DIR.mkdir(exist_ok=True)
    log = logging.getLogger("pipeline")
    log.setLevel(logging.INFO)
    if not log.handlers:
        fmt = logging.Formatter("%(asctime)s | %(levelname)s | %(message)s")
        for h in (logging.FileHandler(RUNS_DIR / "pipeline.log", encoding="utf-8"), logging.StreamHandler()):
            h.setFormatter(fmt)
            log.addHandler(h)
    return log


def run_once(collect: bool, log: logging.Logger, trigger: str = "manual") -> str:
    retries = int(os.getenv("PIPELINE_STEP_RETRIES", "1"))
    wait = float(os.getenv("PIPELINE_RETRY_WAIT_SECONDS", "30"))
    tracker = Tracker(ROOT, "collect" if collect else "archive", trigger)
    log.info("Run %s started (%s)", tracker.run_id, "collect" if collect else "archive")
    status: dict[str, str] = {}
    steps = plan(collect)
    for step in steps:
        blocked = [n for n in step.needs if status.get(n) != "success"]
        if blocked:
            status[step.name] = "skipped"
            tracker.step(step.name, 0, now(), "skipped", None, 0, step.needs, "")
            log.warning("SKIP  %s (needs %s, which did not succeed)", step.name, ", ".join(blocked))
            continue
        for attempt in range(1, retries + 2):
            started, t0 = now(), time.time()
            log.info("START %s (attempt %d)", step.name, attempt)
            result = subprocess.run(step.command, cwd=ROOT, capture_output=True, text=True)
            seconds = round(time.time() - t0, 2)
            log_file = f"pipeline_runs/{step.name}.out.txt"
            (ROOT / log_file).write_text(result.stdout + result.stderr, encoding="utf-8")
            ok = result.returncode == 0
            tracker.step(step.name, attempt, started, "success" if ok else "failed", result.returncode,
                         seconds, step.needs, log_file)
            if ok:
                status[step.name] = "success"
                tracker.datasets(step.name, step.inputs, step.outputs)
                log.info("DONE  %s in %.2fs", step.name, seconds)
                break
            status[step.name] = "failed"
            log.error("FAIL  %s (exit %d) - see %s", step.name, result.returncode, log_file)
            if attempt <= retries:
                delay = wait * (2 ** (attempt - 1))
                log.info("Retry %s in %.0fs", step.name, delay)
                time.sleep(delay)
    ok = sum(1 for s in status.values() if s == "success")
    final = "success" if ok == len(steps) else "failed"
    tracker.finish(final, ok, len(steps))
    path = tracker.export_json()
    log.info("Run %s %s: %d/%d steps succeeded. Tracking: %s", tracker.run_id, final, ok, len(steps),
             path.relative_to(ROOT))
    return final


def interval_wait_seconds(previous_start: float, interval_seconds: float, current_time: float) -> float:
    """Return the remaining wait to preserve start-to-start scheduling."""
    return max(0.0, previous_start + interval_seconds - current_time)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Run the bike-sharing data pipeline")
    ap.add_argument("--collect", action="store_true", help="collect fresh GBFS data first (needs internet)")
    ap.add_argument("--interval-minutes", type=float, default=0, help="start each run N minutes after the previous run started")
    ap.add_argument("--runs", type=int, default=1, help="how many runs in scheduled mode (25 runs = 24 hourly intervals)")
    args = ap.parse_args(argv)
    if args.runs < 1:
        ap.error("--runs must be at least 1")
    if args.interval_minutes < 0:
        ap.error("--interval-minutes cannot be negative")
    log = setup_logger()
    if not check_packages(log):
        return 1
    interval_seconds = args.interval_minutes * 60
    previous_start = None
    all_success = True
    for n in range(1, args.runs + 1):
        if previous_start is not None and interval_seconds > 0:
            delay = interval_wait_seconds(previous_start, interval_seconds, time.monotonic())
            if delay > 0:
                log.info("Waiting %.1f seconds until the next start-to-start interval", delay)
                time.sleep(delay)
        if args.runs > 1:
            log.info("Scheduled run %d of %d", n, args.runs)
        started_at = time.monotonic()
        result = run_once(args.collect, log, "scheduled" if args.runs > 1 else "manual")
        all_success = all_success and result == "success"
        previous_start = started_at
    return 0 if all_success else 1

if __name__ == "__main__":
    sys.exit(main())

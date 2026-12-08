# Bike Sharing Data Engineering Project (Stages 1-4)

Umm Al-Qura University - Data Engineering course project.
Team: Mariya Saeed Al-Alawi (445000367, Stage 1), Aryam Abdulazim Al-Luhaibi (445013235, Stage 2),
Wajd Sami Hakim (445004030, Stage 3), Rana Sulaiman Turkistani (445014031, Stage 4).

The pipeline collects public bike-share data from New York (Citi Bike), Paris (Velib')
and Barcelona (Bicing) using the GBFS standard, cleans and checks it, stores it in SQLite,
and serves it through an interactive dashboard and an analytics report.

![Architecture](docs/architecture.png)

## 1. Setup

```bash
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt                      # pandas, pandera, requests, matplotlib, streamlit
```

## 2. Run everything

```bash
python run_pipeline.py                       # rebuild all outputs from the submitted 29 Nov 2026 data
streamlit run stage4_serving/dashboard.py    # open the dashboard at http://localhost:8501
```

Other modes:

```bash
python run_pipeline.py --collect                                  # collect fresh data first (needs internet)
python run_pipeline.py --collect --interval-minutes 30 --runs 48  # every 30 minutes for 24 hours
docker compose up --build                                         # pipeline, then dashboard on port 8501
```

The runner executes: (collect) -> clean and validate -> load SQLite -> create views -> verify -> backup
-> serving views -> charts and report. Each step lists the steps it needs; if one fails it is retried
(`PIPELINE_STEP_RETRIES`, default 1) and every step that depends on it is skipped, so unchecked data
never reaches the dashboard. Every run, step and dataset (rows, columns, SHA-256) is stored in
`pipeline_runs/pipeline_metadata.sqlite`; column lineage is in `docs/column_lineage.csv`.

## 3. Run one stage at a time

| Stage | Command | Main output |
|---|---|---|
| 1 Ingestion | `python stage1_ingestion/gbfs_ingest.py --city all` | `stage1_output/` (raw JSON, metadata, CSV, logs) |
| 2 Cleaning + Pandera | `python clean_bike_data.py --input input/Bike_Sharing_Project_Student1_Latest.zip --output cleaned_output` | `cleaned_output/` |
| 3 Load | `python student3/load_to_sqlite.py` | `student3_output/bike_sharing.sqlite` |
| 3 Views | `python student3/apply_sqlite_views.py` | 12 SQL views |
| 3 Verify | `python student3/verify_sqlite.py` | `student3_output/storage_verification_report.md` |
| 3 Backup | `python student3/backup_sqlite.py` | `student3_output/bike_sharing_backup.sqlite` |
| 4 Serving views | `python stage4_serving/apply_serving_views.py` | 8 `vw_s4_*` views |
| 4 Charts + report | `python stage4_serving/build_analytics.py` | `stage4_output/analytics_report.html`, `charts/`, `metrics/` |
| 4 Dashboard | `streamlit run stage4_serving/dashboard.py` | http://localhost:8501 |
| Tests | `python -m unittest discover -s tests -v` | 50 tests |

Stage 1 settings (environment variables): `REQUEST_TIMEOUT` (30), `MAX_RETRIES` (3),
`BACKOFF_FACTOR` (2), `MIN_REQUEST_INTERVAL` (1), `LOG_LEVEL` (INFO), `GBFS_OUTPUT_DIR`,
`NY_GBFS_URL`, `PARIS_GBFS_URL`, `BARCELONA_GBFS_URL`.
Dashboard settings: `BIKE_DB_PATH`, `BIKE_METADATA_DB`.

## 4. Folder map

```
stage1_ingestion/gbfs_ingest.py   Stage 1: one module for the three cities
input/                            Data collected on 29 Nov 2026 (Stage 1 archive, not changed)
clean_bike_data.py                Stage 2: cleaning, enrichment, quality flags
validation_schema.py              Stage 2: Pandera schemas (required)
sqlite_schema.sql                 Stage 3: tables, keys, CHECK rules, indexes
sql_transformations_sqlite.sql    Stage 3: 12 analytical SQL views
student3/                         Stage 3: loader, views, verification, backup, ER diagram
stage4_serving/                   Stage 4: serving views, metrics, charts/report, dashboard
run_pipeline.py                   Runs all stages (dependencies, retries, schedule)
pipeline_tracking.py              Job, step, dataset and lineage tracking
tests/                            50 automated tests
docs/                             Architecture, lineage, sources/licenses, changes, evidence, screenshots
DATA_DICTIONARY.md                Meaning of every output column
```

## 5. Results on the submitted data (29 Nov 2026)

| Item | New York | Paris | Barcelona |
|---|---:|---:|---:|
| Stations in service (newest snapshot) | 2,475 | 1,520 | 530 |
| Bikes available | 36,554 | 20,029 | 4,652 |
| Fill rate (bikes / (bikes + free docks)) | 54.5% | 41.7% | 34.9% |
| Empty stations | 3.2% | 2.9% | 7.4% |
| Full stations | 5.8% | 1.6% | 1.3% |

Archive rebuild mode (2 Dec evidence): 7/7 steps succeeded. Latest collection-mode run (8 Dec 2026): 8/8 steps succeeded.
The 8 Dec Pandera 0.30.1 report passed 4 schemas (4,592 station rows, 4,592 history rows, 3 freshness rows, 1 vehicle-type aggregate).
The 29 Nov archive database verification passed 27/27 checks; a reload adds 0 rows; 50/50 automated tests pass (17.603 s). Data quality: 125 readings above capacity (flagged), 400 `last_reported = 86400`
rows in New York (all 240 with a known status are not-installed stations).

## 6. Data sources

See [docs/SOURCES_AND_LICENSES.md](docs/SOURCES_AND_LICENSES.md). No personal rider data is
collected. Single-vehicle feeds are saved only as counts per vehicle type.


## Submission review notes (8 Dec 2026)

- Source licence evidence and remaining operator verification: [`docs/SOURCES_AND_LICENSES.md`](docs/SOURCES_AND_LICENSES.md).
- Team roles, file-backed task tracker and pending authentic Git history: [`docs/TEAM_CHARTER_TASK_LOG.md`](docs/TEAM_CHARTER_TASK_LOG.md).
- Submitted-output provenance field completeness (no artificial backfill): [`docs/PROVENANCE_AUDIT.md`](docs/PROVENANCE_AUDIT.md).
- Latest collection-mode execution and Pandera evidence: [`docs/evidence_latest_run_20261208.md`](docs/evidence_latest_run_20261208.md).
- Final team/admin checks still needed: [`docs/BEFORE_SUBMISSION_AR.md`](docs/BEFORE_SUBMISSION_AR.md).
- See [`docs/CHANGES.md`](docs/CHANGES.md) for the documentation and execution-evidence revision.

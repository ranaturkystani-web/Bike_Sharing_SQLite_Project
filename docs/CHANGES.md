# Changes in the revised version (2 Dec 2026)

Each review point, what was changed, and the proof.

| # | Review point | What changed | Proof |
|---|---|---|---|
| 1 | Report said New York has no `capacity` | Stage 1 now saves `capacity` for all cities. The raw New York JSON has it for all 2,519 stations; the old script did not copy it. Report text corrected. | `test_new_york_downloads_all_12_feeds_and_keeps_capacity` |
| 2 | 7 New York feeds not downloaded, no reason | New module downloads every feed listed in `gbfs.json` (12 of 12). Any failure is written with its reason in `feed_metadata.json`. | `test_optional_feed_failure_is_recorded_and_run_continues` |
| 3 | `last_reported = 86400` not explained | Stage 1 now keeps `is_installed`, `is_renting`, `is_returning` and disabled counts. Stage 2 also takes them from raw JSON. All 240 placeholder rows with a known status are stations with `is_installed = 0`. | `test_86400_placeholder_is_explained_by_not_installed_stations`, SQLite check 25 |
| 4 | 125 rows with bikes + docks > capacity not caught | New flag `capacity_exceeded` (rows kept, not deleted), Pandera rule, SQLite CHECK, SQL view `vw_capacity_conflicts`. | `test_capacity_check_flags_all_125_rows`, SQLite checks 24 and 27 |
| 5 | Pandera optional | Pandera is required; a broken rule raises `SchemaErrors` and stops the run. Vehicle counts now use a Pandera schema too. | `TestPanderaContracts` (5 tests with deliberate bad data) |
| 6 | Row-by-row loop (`df.at`) | Raw JSON enrichment now joins each snapshot table to the CSV rows with `Series.map`; the station table uses one `groupby`. Outputs are identical to the old version. | Same row counts and values (39,600 / 4,579) |
| 7 | SQL too simple | 5 new views: history aggregates, `LAG` (bike change), `RANK` (fullest/emptiest), capacity conflicts, quality summary. 12 views in total. | `student3/apply_sqlite_views.py` output |
| 8 | Licenses, scheduling, copied scripts, naming, 404 test | One module `stage1_ingestion/gbfs_ingest.py` replaces 3 scripts (`*_test.py` names removed). All URLs and settings from environment variables. Scheduled mode (`--interval-minutes`, `--runs`). `run_pipeline.py` runs all stages with retries and logs. Licenses page prepared (team must confirm). | 13 ingestion tests incl. `test_permanent_404_is_not_retried` |
| 9 | Report and package | One report with one numbering, architecture diagram, team table. Old PostgreSQL files, cache folders and outdated notes removed. Loader log now prints new rows (0 on reload). | This package |

Also fixed: Stage 3 could read raw JSON only from the November ZIP file, so fresh
collections could not be loaded. `prepare_raw_payloads.py` now reads a ZIP or a Stage 1 folder
and rebuilds its file whenever Stage 2 output is newer.

The data collected on 29 Nov 2026 (`input/Bike_Sharing_Project_Student1_Latest.zip`) is not changed.

# Stage 4 - Serving, analytics and orchestration (added 2 Dec 2026)

| Rubric need | What was built | Proof |
|---|---|---|
| Functional analytics dashboard | `stage4_serving/dashboard.py` (Streamlit): city filter, KPI cards, trends with hover, station map with search, problem stations, data quality, pipeline and lineage, metric definitions | `tests/test_serving.py::test_dashboard_runs_without_errors`, `docs/screenshots/` |
| Report and charts | `stage4_serving/build_analytics.py`: 5 Matplotlib charts, 7 metric tables (CSV), one self-contained HTML report | `stage4_output/` |
| Numbers traceable to SQL | 8 serving views in `stage4_serving/serving_views.sql`; one metrics module used by both dashboard and report | KPI test recomputes the numbers with pandas |
| Retries and task dependencies | `run_pipeline.py`: each step lists its dependencies; failed steps are retried with growing wait; dependants are skipped | `docs/evidence_failure_handling.txt`, `TrackingTests` |
| Job and dataset tracking, column lineage | `pipeline_tracking.py`: runs, step attempts, dataset versions (rows, columns, SHA-256), lineage edges; `docs/column_lineage.csv` (46 rows, GBFS field -> dashboard number) | dashboard tab "Pipeline and lineage", `test_column_lineage_targets_exist` |

Also fixed while building Stage 4:
- Older snapshots do not report `is_installed`. Without a rule, not-installed stations were counted as
  "empty" in those snapshots (New York empty share jumped between 2.8% and 8.3%). The serving layer now
  uses the station's last known status (`status_source` column), which gives a stable series.
- The storage verification compared the newest batch with the whole database. In collect mode the database
  keeps all history, so the check now confirms that every batch row is stored (nothing lost, no duplicates).


# Documentation accuracy review (8 Dec 2026)

- Linked the operator-published Citi Bike policy and Vélib' open-data licence; recorded the Bicing CC BY 4.0 claim as a **third-party catalogue claim pending operator confirmation**.
- Added an evidence-based team charter/task log draft with real file references; did not fabricate deadlines, signatures or Git commits.
- Audited incomplete `source_provider` and `discovery_url` in the submitted historical output; corrected wording in the report rather than modifying the supplied historical data without an agreed backfill method.
- Corrected the presentation to distinguish the 29 Nov analysis archive and the local API replay feed-count test from the separate 8 Dec collection-mode run (8/8 steps).
- The review updated report/presentation wording and added supplied execution screenshots plus a run-evidence note. No Python algorithms, source CSVs, SQLite databases, test code or historical collection logs were changed. The missing 8 Dec run JSON was not reconstructed.

**Editorial assistance disclosure:** documentation language, source-page review and consistency checks in this revision received AI assistance; team members must review/approve the final factual statements. This does not establish authorship of the original code.


# Final alignment to the project-selection assignment and 8 Dec evidence

- Added a requirement-to-implementation mapping in the report for all items in the GBFS-Based Bike Sharing Data Engineering Pipeline assignment: three GBFS cities, station fields, Pandas cleaning, SQLite/SQL, time snapshots, Matplotlib charts, freshness, station identifiers and temporary vehicle-ID privacy.
- Updated the report summary with the 8 Dec collection-mode run ID `20261208T041156Z-5b6c1b`, 8/8 successful steps, Pandera 0.30.1 validation counts and the 50/50 test result.
- Corrected Stage 1 and slide 12 wording: the latest `--collect` run succeeded, but the terminal screenshot does not show per-city/per-feed counts or resolved URLs; the 12/4/8 feed inventory remains identified as local API replay evidence.
- Clarified that the 29 Nov analysis archive (24 snapshots, 44,177 input rows, 39,600 retained history observations) is separate from the 8 Dec validation output (4,592 station rows and 4,592 history rows).
- Added five supplied terminal screenshots and `docs/evidence_latest_run_20261208.md`.
- No code, source archive, CSV output, SQLite database, or test implementation was changed in this documentation/evidence update.


## Task-log alignment (8 Dec 2026)

- Added each member's reported start and end dates consistently to the report and project task log.
- Removed signature fields because the supplied Course Project Requirements specify collaborative task logs but do not state a signature requirement.
- Kept member review of dates and assigned responsibilities as an internal accuracy check; no approvals or signatures are fabricated.

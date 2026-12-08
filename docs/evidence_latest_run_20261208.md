# Latest collection-mode execution evidence — 8 December 2026

This note transcribes only details visible in the terminal screenshots supplied from the project machine. It does not reconstruct or invent a missing pipeline tracking JSON file.

## Run summary

- Command: `python run_pipeline.py --collect`
- Run ID shown in the terminal: `20261208T041156Z-5b6c1b`
- Terminal start: `2026-12-08 07:11:56` (machine-local terminal time)
- Terminal completion: `2026-12-08 07:12:57`
- Result: **8/8 pipeline steps succeeded**

## Step timings shown by the runner

| Step | Duration | Result |
|---|---:|---|
| `1_collect` | 38.95 s | Succeeded |
| `2_clean_and_validate` | 7.73 s | Succeeded |
| `3_load_sqlite` | 0.30 s | Succeeded |
| `3_create_views` | 0.62 s | Succeeded |
| `3_verify_storage` | 0.23 s | Succeeded |
| `3_backup` | 0.25 s | Succeeded |
| `4_serving_views` | 0.29 s | Succeeded |
| `4_build_analytics` | 12.40 s | Succeeded |

## Latest Pandera validation report

- Engine: Pandera
- Version: `0.30.1`
- Status: `passed`
- Schemas: `stations_clean`, `station_status_history`, `feed_freshness_history`, `free_vehicle_type_counts`
- `stations_rows`: 4,592
- `history_rows`: 4,592
- `freshness_rows`: 3
- `free_vehicle_rows`: 1
- Output checks visible in the supplied screenshot: output columns checked; vehicle-identifier columns absent; raw free-vehicle IDs not copied to output.

## Automated tests

The terminal test output reports: `Ran 50 tests in 17.603s` followed by `OK`.

## Important distinction between datasets

The 8 December validation counts above belong to the latest collection-mode run. The historical city-comparison charts and KPIs in the report/presentation remain based on the separate 29 November archive (24 city-time snapshots, 44,177 input rows before deduplication, 39,600 retained history observations). These counts must not be combined as if they were one dataset.

The 12 / 4 / 8 feed inventory in the report refers to the local API replay evidence. The 8 December terminal capture confirms that the collection step and all downstream steps succeeded, but it does not show per-city/per-feed download counts or the resolved feed URLs. Therefore this evidence is described as a successful collection-mode run, not as a per-feed live-endpoint audit.

## Evidence files

- `screenshots/latest_pipeline_success_20261208.png`
- `screenshots/latest_dataset_tracking_20261208.png`
- `screenshots/latest_pandera_validation_20261208.png`
- `screenshots/latest_output_privacy_audit_20261208.png`
- `screenshots/latest_50_tests_passed_20261208.png`

The terminal screenshot references `pipeline_runs/run_20261208T041156Z-5b6c1b.json`; that JSON file was not present in the project archive supplied for this review, so it has not been fabricated or added.

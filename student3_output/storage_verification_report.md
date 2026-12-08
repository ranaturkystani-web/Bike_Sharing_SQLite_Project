# SQLite Storage Verification Report

Result: **27/27 checks passed**

| # | Check | Result | Detail |
|---|---|---|---|
| 1 | all batch rows stored: stations | PASS | CSV unique=4579, missing in SQLite=0, SQLite total=4579 |
| 2 | all batch rows stored: station_status_history | PASS | CSV unique=39600, missing in SQLite=0, SQLite total=39600 |
| 3 | all batch rows stored: feed_freshness_history | PASS | CSV unique=24, missing in SQLite=0, SQLite total=24 |
| 4 | all batch rows stored: free_vehicle_type_counts | PASS | CSV unique=6, missing in SQLite=0, SQLite total=6 |
| 5 | all batch rows stored: raw_gbfs_feed_stage | PASS | CSV unique=28, missing in SQLite=0, SQLite total=28 |
| 6 | cities count | PASS | 3 cities expected |
| 7 | no duplicate station keys | PASS |  |
| 8 | no duplicate history keys | PASS |  |
| 9 | no orphan records | PASS |  |
| 10 | no orphan stations | PASS |  |
| 11 | SQLite foreign keys enabled | PASS |  |
| 12 | primary keys and foreign keys defined | PASS | {'cities': 0, 'stations': 1, 'station_status_history': 2, 'feed_freshness_history': 1, 'free_vehicle_type_counts': 1, 'raw_gbfs_feed_stage': 1} |
| 13 | reject status with unknown station | PASS | constraint rejected test row |
| 14 | reject negative bikes | PASS | constraint rejected test row |
| 15 | reject invalid latitude | PASS | constraint rejected test row |
| 16 | reject duplicate observation | PASS | constraint rejected test row |
| 17 | reject station in unknown city | PASS | constraint rejected test row |
| 18 | reject NULL station_id | PASS | constraint rejected test row |
| 19 | negative tests leave no test rows | PASS |  |
| 20 | empty capacity never stored as 0 | PASS | CSV empty=2, stored as 0=0, SQLite NULL=2 |
| 21 | TTL zero preserved | PASS | CSV rows with TTL 0=2136, SQLite=2136 |
| 22 | no rotating bike or vehicle identifiers | PASS | none |
| 23 | all staged raw GBFS JSON documents valid | PASS | invalid=0 |
| 24 | capacity rule: every row above capacity is flagged | PASS | above capacity=125, flagged=125 |
| 25 | 86400 placeholder rows are not-installed stations | PASS | rows with known status=240, installed=0 |
| 26 | 86400 placeholder never stored as a date | PASS | stored as date=0 |
| 27 | reject false capacity flag | PASS | CHECK constraint rejected test update |

## Stations per city

| City | Stations | Current snapshot |
|---|---:|---:|
| Barcelona | 536 | 534 |
| New York | 2519 | 2519 |
| Paris | 1524 | 1524 |

## Historical observations

| City | Snapshots | Status rows |
|---|---:|---:|
| Barcelona | 7 | 3742 |
| New York | 10 | 25190 |
| Paris | 7 | 10668 |

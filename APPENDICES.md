# Appendices A–J: Source Code and Supporting Materials

This index maps the report appendices to the corresponding files in this repository.

## Appendix A — How to Run the Project
- [README and run instructions](README.md)
- [Dependencies](requirements.txt)
- [Pipeline entry point](run_pipeline.py)

## Appendix B — API Calls
- [GBFS ingestion and API requests](stage1_ingestion/gbfs_ingest.py)

## Appendix C — Pandera Validation Schemas
- [Validation schemas](validation_schema.py)
- [Cleaning and validation implementation](clean_bike_data.py)

## Appendix D — SQL Code
- [SQLite schema](sqlite_schema.sql)
- [SQLite transformations and analytical views](sql_transformations_sqlite.sql)
- [Storage verification SQL](student3/verify_storage_sqlite.sql)
- [Serving views](stage4_serving/serving_views.sql)

## Appendix E — Python Code
- [GBFS ingestion](stage1_ingestion/gbfs_ingest.py)
- [Cleaning and validation](clean_bike_data.py)
- [Pipeline orchestration](run_pipeline.py)
- [Pipeline tracking](pipeline_tracking.py)
- [SQLite loading](student3/load_to_sqlite.py)
- [SQLite views setup](student3/apply_sqlite_views.py)
- [SQLite verification](student3/verify_sqlite.py)
- [SQLite backup](student3/backup_sqlite.py)
- [Serving metrics](stage4_serving/metrics.py)
- [Analytics generation](stage4_serving/build_analytics.py)
- [Dashboard](stage4_serving/dashboard.py)
- [Serving views setup](stage4_serving/apply_serving_views.py)

## Appendix F — Docker Files
- [Dockerfile](Dockerfile)
- [Docker Compose](docker-compose.yml)
- [Docker ignore rules](.dockerignore)

## Appendix G — Automated Test Results
- [Automated tests](tests/)
- [Test results](docs/test_results.txt)

## Appendix H — Column Lineage
- [Column lineage CSV](docs/column_lineage.csv)

## Appendix I — Execution Evidence
- [8 Dec collection-mode and Pandera evidence](docs/evidence_latest_run_20261208.md)
- [11 Dec Docker live execution evidence](docs/evidence_latest_run_20261211.md)
- [11 Dec scheduler update smoke checks](docs/evidence_scheduler_update_20261211.md)
- [Collection-mode execution evidence](docs/evidence_collect_mode_run.txt)
- [Failure-handling evidence](docs/evidence_failure_handling.txt)
- [Execution screenshots](docs/screenshots/)

## Appendix J — GitHub Repository and Publication
- [Public GitHub repository](https://github.com/ranaturkystani-web/Bike_Sharing_SQLite_Project)
- [Repository visibility, permissions, publication scope, data protection and update process](docs/GITHUB_PUBLICATION.md)
- [Project scope and tool-selection note](docs/PROJECT_SCOPE_AND_TOOL_NOTE.md)

## Data and privacy note
This repository is intended for source-code review and reproducibility. Raw third-party data archives, generated database files, and local runtime artifacts are not required to inspect the implementation. Data retrieval and any redistribution remain subject to the relevant provider terms documented in [Sources and Licenses](docs/SOURCES_AND_LICENSES.md).

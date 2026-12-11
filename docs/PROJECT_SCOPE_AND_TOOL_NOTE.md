# Project Scope, Tool Selection and AI-Assisted Support

## Database choice and requirement alignment

The original Project Selection Assignment PDF explicitly proposed SQLite. During Stage 3, a PostgreSQL-based handover was explored, but the final integrated implementation uses SQLite. The team retained SQLite because it keeps the project self-contained, portable and straightforward to rebuild locally without a separate database server.

This choice is consistent with the original assignment, but it does **not** satisfy the separate later Group Project Mandate, which lists PostgreSQL, DuckDB or Apache Iceberg as the permitted database/warehouse choices. The final integrated implementation therefore has a documented requirement gap against that later mandate. It is not presented as compliant with that database-engine requirement. A full migration was not attempted in the final packaging pass because it would require rebuilding and revalidating the pipeline, SQL layer, database evidence and dashboard.

## Periodic collection

The full-pipeline runner supports a local start-to-start schedule. Use `python run_pipeline.py --collect --interval-minutes 60 --runs 25` for one immediate run plus 24 hourly intervals. Keep the process running. Docker Compose performs one collection at startup and does not start the repeating schedule. No GitHub Actions schedule is configured.

## Dashboard filters

The dashboard provides a city multi-select, a city selector in the Stations tab, a station-status filter (all / empty / full), and a station-name search.

## AI-assisted support

AI tools were used as supplementary support for troubleshooting, understanding technical errors, comparing implementation options and improving documentation clarity. They did not replace the team's implementation, integration or verification work. The team remained responsible for editing and running the code, reviewing outputs, testing the pipeline and making the final technical decisions.

## Reproducibility

The public repository contains source code, SQL, validation schemas, Docker configuration, tests and documentation. It excludes the raw historical input archive and generated local outputs. Obtain the course input ZIP separately for archive-mode rebuilds, or use `python run_pipeline.py --collect` to retrieve current public data. The report and presentation are submitted separately in the course ZIP because they contain student-specific information.

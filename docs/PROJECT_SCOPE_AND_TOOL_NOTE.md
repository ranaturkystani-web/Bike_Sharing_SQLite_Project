# Project Scope, Tool Selection and AI-Assisted Support

## Database choice and requirement alignment

The original project brief proposed SQLite as the storage engine. During Stage 3, a PostgreSQL-based handover was explored, but the final integrated implementation uses SQLite. The team retained SQLite because it keeps the course project self-contained, portable and straightforward to rebuild locally without a separate database server.

This choice is consistent with the original project brief, but it does **not** satisfy the later Group Project Mandate, which explicitly limits the database/warehouse choices to PostgreSQL, DuckDB or Apache Iceberg. The final implementation therefore has a documented requirement gap. It is not presented as compliant with that database-engine requirement.

## AI-assisted support

AI tools were used only as supplementary support for troubleshooting, understanding technical errors, comparing implementation options and improving documentation clarity. They did not replace the team's implementation, integration or verification work. The team remained responsible for editing and running the code, reviewing outputs, testing the pipeline and making the final technical decisions.

## Reproducibility

The submitted source code, SQL, validation schemas, Docker configuration and tests are maintained in this repository. The course report and presentation are submitted separately in the course ZIP package because they contain student-specific information. Raw data archives and generated local outputs are not part of this public repository.

# GitHub Repository and Publication

The final source-code package is published in this public GitHub repository as a supplementary reference for the project submission.

- Repository: https://github.com/ranaturkystani-web/Bike_Sharing_SQLite_Project
- Default branch: `main`
- Appendix index: [Appendices A–J](../APPENDICES.md)

## Repository visibility and permissions

The repository visibility is **Public**. Anyone can view, clone and download the published source files without being granted write access. Public visibility does not allow the public to modify the repository. Changes can be pushed only by the repository owner or collaborators who have been explicitly invited and granted a write-capable permission. The connected owner account was verified with Admin and Push permissions. Repository administration and permission management remain under the owner's control.

## What is published

The repository contains source code, SQL scripts, Pandera validation schemas, Docker configuration, automated tests, documentation, column-lineage material and selected execution evidence. The [Appendices A–J index](../APPENDICES.md) maps the report appendices to their corresponding files.

## What is excluded and why

Raw third-party data archives are not redistributed. The source review records that Citi Bike's official policy prohibits stand-alone redistribution; Vélib' identifies the Open Licence; and a third-party catalogue lists Bicing's GBFS feed as CC BY 4.0, while operator-specific confirmation for that exact feed remains pending. Users must retrieve source data from providers, retain attribution and check the authoritative terms. This summary is not legal clearance; see [Sources and Licenses](SOURCES_AND_LICENSES.md). Generated databases, bulk CSV outputs, backups and local runtime files are excluded because they are not required for source-code review. API credentials, passwords and environment-specific secrets must not be committed.

The repository's `.gitignore` excludes local environment files, virtual environments, database and backup files, input archives, generated output folders, logs and temporary files. These ignore rules do not delete anything from a contributor's computer; they only prevent those local artifacts from being added to Git commits. The pipeline does not persist rotating `bike_id` or `vehicle_id` values. It retains aggregate vehicle counts by vehicle type only.

## How the repository is updated

A contributor makes and reviews a change, commits it, and pushes it to GitHub. Each pushed commit is recorded in the repository history, allowing the team to review changes and return to an earlier version. Only the owner and collaborators with granted write permission can push changes.

GitHub stores and versions the project files. It does not automatically execute the data pipeline or host the Streamlit dashboard. No GitHub Actions schedule is configured in this repository; scheduled collection is a process started and kept running by the user. If a run exceeds the interval, the next run starts as soon as the previous one finishes.

## How to refresh the data and rebuild the outputs

To collect a fresh snapshot and rebuild the outputs, an authorized user runs the following command in the configured project environment:

```bash
python run_pipeline.py --collect
```

The optional local schedule repeats the full pipeline hourly for 24 hours (one immediate run plus 24 hourly intervals). Runs are timed start-to-start. Keep the process running in a terminal; this is not a background service:

```bash
python run_pipeline.py --collect --interval-minutes 60 --runs 25
```

The public repository does not include the historical input archive; obtain it from the course ZIP for archive mode, or use `--collect` for new public data. The database, generated outputs and dashboard remain local or run in Docker unless separately deployed to a server. GitHub publication alone does not make the dashboard public or schedule data collection.

## Tool selection and scope note

The original Project Selection Assignment PDF explicitly proposed SQLite, and the final integrated implementation uses SQLite after a PostgreSQL handover was explored. This is portable for local course use, but it does not meet the later mandate's explicit PostgreSQL, DuckDB or Apache Iceberg requirement. This gap is disclosed in [Project Scope and Tool Note](PROJECT_SCOPE_AND_TOOL_NOTE.md), together with the team's explanation of supplementary AI-assisted troubleshooting and documentation support.

## Reproducibility and attribution

Reviewers can follow Appendix A to install dependencies and run the pipeline, then inspect the implementation and evidence in Appendices B–J. Source data must be obtained from the relevant GBFS providers, with provider attribution and licence conditions retained.

GitHub is a supplementary source-code reference for the final submission. It is not a claim that Git was used throughout the team's earlier development workflow.

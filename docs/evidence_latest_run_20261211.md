# Live Docker Execution Evidence — 11 December 2026

This record documents the live run performed on the project owner's Mac using the final course ZIP package.

## Command

```bash
docker compose up --build
```

Docker Compose built the pipeline and dashboard images, created the project network and containers, and attached to both services.

## Pipeline result

- Run ID: `20261211T080306Z-ba80b4`
- Mode: `collect`
- Collection step: completed in 89.79 seconds
- Pipeline result: `8/8 steps succeeded`
- Pipeline container exit code: `0`
- Dashboard: Streamlit server started on `0.0.0.0:8501`
- Local dashboard URL: http://localhost:8501

The eight successful steps were:
1. collect
2. clean and validate
3. load SQLite
4. create views
5. verify storage
6. backup
7. serving views
8. build analytics

## Dashboard values observed in the browser

The Overview page displayed one fresh snapshot for each city, collected on 11 December 2026:

| City | Bikes available | Fill rate |
|---|---:|---:|
| New York | 33,630 | 50.3% |
| Paris | 18,842 | 39.5% |
| Barcelona | 5,193 | 36.8% |

These are run-specific values, not permanent city statistics. The dashboard also showed the latest pipeline run as successful.

## What this evidence proves

The submitted Docker Compose configuration was successfully built and run on the owner's Mac. The live collection, processing, SQLite storage, view creation, verification, backup, analytics generation and Streamlit startup all completed in this run.

## Scope and limitations

- The run collects one fresh snapshot per city; it does not establish a continuous historical time series by itself.
- Docker Compose runs a one-time collection on startup. It does not schedule repeated collections.
- The dashboard is local at `localhost:8501`; it is not publicly hosted.
- The database engine is SQLite. This remains a disclosed gap against the later course mandate's PostgreSQL, DuckDB or Apache Iceberg database requirement.
- The evidence is based on the terminal output and browser view captured during the run; it is not a claim of a long-duration production deployment.

# Docker Live Demo Guide (Mac)

## Verified execution

The final Compose configuration was successfully run on the owner's Mac on 11 December 2026. Run ID `20261211T080306Z-ba80b4` completed all 8/8 pipeline steps, exited with code 0, and started Streamlit at http://localhost:8501. See [the recorded execution evidence](evidence_latest_run_20261211.md) for the command, step list and observed dashboard values.

## What Docker Compose does

Docker packages the Python runtime and required libraries. The Compose setup runs two services in sequence:

1. `pipeline`: runs `python run_pipeline.py --collect`, which fetches current GBFS data from the three configured city feeds, then cleans and validates it, loads the SQLite database, creates and verifies views, and builds analytics outputs.
2. `dashboard`: starts the Streamlit dashboard after the pipeline completes successfully and exposes it at http://localhost:8501.

The Compose default is configured for a fresh collection. The standalone Dockerfile default command remains archive mode unless a command override is supplied.

## Steps for the live demonstration

1. Install Docker Desktop for Mac if it is not already installed.
2. Open Docker Desktop and wait until its status indicates Docker is running.
3. Download and extract the final course ZIP. Open the extracted `Bike_Sharing_SQLite_Project` folder—the one containing `docker-compose.yml`.
4. Open Terminal. Type `cd ` (including a space), drag the extracted project folder from Finder into the Terminal window, then press Enter.
5. Run:

   ```bash
   docker compose up --build
   ```

6. Keep Terminal open. Wait until the pipeline reports that all stages succeeded and the dashboard service starts.
7. Open http://localhost:8501 in Safari or another browser.
8. Demonstrate the city multi-select in the sidebar, then open Stations and use the city selector, status filter (all / empty / full), and station-name search. These are distinct interactive filters; also show the trends chart and availability metrics. Explain that these values are read from the SQLite database created by the pipeline.
9. After the demo, return to Terminal, press Control+C, then run:

   ```bash
   docker compose down
   ```

## What to say while demonstrating

- The collector reads the public GBFS feeds for New York, Paris and Barcelona.
- The cleaning stage standardizes and validates the collected station and status records.
- The storage stage loads the cleaned data into related SQLite tables and creates SQL views.
- The serving stage calculates dashboard metrics and charts from those views.
- Streamlit presents the resulting metrics and allows interactive filtering.

## Important limitations

- Live collection requires internet access and the public GBFS feeds to be available.
- If a provider is unavailable or returns invalid data, the pipeline may stop before the dashboard starts. Do not describe a failed run as a successful live demonstration.
- The dashboard caches data for up to 60 seconds. After a new pipeline run, wait up to one minute and refresh the browser if values appear unchanged.
- This project uses SQLite. The course mandate's listed database options are PostgreSQL, DuckDB or Apache Iceberg; the SQLite choice remains a disclosed requirement gap.

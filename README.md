# Bike Sharing Data Engineering Project (Stages 1–4)

Umm Al-Qura University — Data Engineering course project.

The pipeline collects public bike-share data from New York (Citi Bike), Paris (Vélib') and Barcelona (Bicing) using the GBFS standard, cleans and validates it, stores it in SQLite, and serves it through an interactive dashboard and analytics report.

**Report appendix links:** [Appendices A–J index](APPENDICES.md)

![Architecture](docs/architecture.png)

## 1. Setup

```bash
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\\Scripts\\activate
pip install -r requirements.txt
```

## 2. Run the project

```bash
python run_pipeline.py
streamlit run stage4_serving/dashboard.py
```

Other modes:

```bash
python run_pipeline.py --collect
python run_pipeline.py --collect --interval-minutes 60 --runs 25
docker compose up --build
```

**Docker Compose behaviour:** the Compose pipeline service now runs `python run_pipeline.py --collect` by default. It attempts to collect fresh GBFS data from all three city feeds, then cleans and validates the data, loads SQLite, verifies storage and builds the analytics outputs. When the pipeline service finishes successfully, the dashboard starts on [http://localhost:8501](http://localhost:8501). This requires internet access and available upstream feeds. See [the Mac live-demo guide](docs/DOCKER_LIVE_DEMO.md) and [Appendix A](APPENDICES.md#appendix-a--how-to-run-the-project).

## 2.1 Verified Docker run (11 December 2026)

The final Compose configuration was run successfully on a Mac using:

```bash
docker compose up --build
```

The live collection-mode run `20261211T080306Z-ba80b4` completed all 8/8 pipeline steps, exited with code 0, and started the Streamlit dashboard at http://localhost:8501. The observed Overview snapshot showed New York 33,630 bikes (50.3% fill), Paris 18,842 (39.5%), and Barcelona 5,193 (36.8%). These are values from that specific run, not permanent statistics. Full details: [11 Dec live execution evidence](docs/evidence_latest_run_20261211.md).

## 2.1 Dashboard filters\n\nThe dashboard provides a city multi-select, a city selector on the Stations tab, a station-status filter (all / empty / full), and a station-name search.\n\n## 3. Main source files

| Component | Source |
|---|---|
| GBFS ingestion | `stage1_ingestion/gbfs_ingest.py` |
| Cleaning and validation | `clean_bike_data.py`, `validation_schema.py` |
| SQLite schema and transformations | `sqlite_schema.sql`, `sql_transformations_sqlite.sql` |
| SQLite loading and verification | `student3/` |
| Dashboard and analytics | `stage4_serving/` |
| Pipeline orchestration and tracking | `run_pipeline.py`, `pipeline_tracking.py` |
| Automated tests | `tests/` |

For direct links to every report appendix, see [APPENDICES.md](APPENDICES.md).

## 4. Data sources and redistribution

See [docs/SOURCES_AND_LICENSES.md](docs/SOURCES_AND_LICENSES.md) for source URLs, attribution, and licence notes. The project uses public GBFS feeds. Public availability does not automatically grant permission to redistribute raw archives or snapshots. Users should retrieve source data from the providers and comply with their terms.

## 5. Repository scope

This repository is provided for source-code review and reproducibility. Raw third-party archives, generated database files, and local runtime artifacts are not necessary to review the implementation and are kept outside the source-code index. GitHub was created after the main implementation work as a supplementary source-code reference; it is not evidence that Git was used for the team's earlier development workflow.

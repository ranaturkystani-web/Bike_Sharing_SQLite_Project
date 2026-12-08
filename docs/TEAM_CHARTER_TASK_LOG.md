# Team Charter and Task-Tracking Record (draft for confirmation)

**Project:** Bike Sharing Data Engineering System  
**Course:** Data Engineering  
**Prepared from:** the report's team-membership table, the submitted code folders and the team's existing Arabic task-allocation document.  
**Status:** roles, reported work periods and code evidence are populated; each member should review the dates and responsibility for accuracy. Authentic Git records are not included in this ZIP.

## Shared charter

**Purpose:** build a reproducible GBFS data pipeline for New York, Paris and Barcelona: ingestion → processing and validation → SQLite storage → analytics and dashboard.

**Team responsibilities:** participate in system design, understand every stage, test individual work and end-to-end integration, review project output together, and be prepared to answer cross-stage questions during the presentation.

**Team review process:** each primary stage owner reviews the corresponding code, output files, figures and the stated limitations before submitting. The group jointly verifies that the final report, slides, README and ZIP refer to the same project version.

## Stage ownership and evidence currently present in the package

| Member (student ID) | Assigned responsibility | Evidence files in ZIP | Status of evidence | Reported work period |
|---|---|---|---|---|
| Mariya Saeed Al-Alawi (445000367) | Data ingestion; GBFS feed discovery, retries, raw JSON, CSV, metadata and logging | `stage1_ingestion/gbfs_ingest.py`, `tests/test_ingestion.py`, `input/` | Code and local replay tests present; latest 8 Dec collection-mode run completed 8/8 steps. The terminal capture does not show per-city feed counts. | Sunday 29 Nov – Tuesday 1 Dec 2026 |
| Aryam Abdulazim Al-Luhaibi (445013235) | Data cleaning, normalization, quality flags, raw-JSON matching and Pandera | `clean_bike_data.py`, `validation_schema.py`, `tests/test_cleaning.py`, `cleaned_output/` | Code and output present; latest Pandera 0.30.1 report passed four schemas (4,592 station and 4,592 history rows). | Tuesday 1 Dec – Thursday 3 Dec 2026 |
| Wajd Sami Hakim (445004030) | SQLite schema, loading, SQL views, ERD, verification and backup | `sqlite_schema.sql`, `sql_transformations_sqlite.sql`, `student3/`, `student3_output/` | Code, SQLite database, ERD and 27/27 archived verification present; latest 8 Dec run also completed load, views, verification and backup steps. | Thursday 3 Dec – Saturday 5 Dec 2026 |
| Rana Sulaiman Turkistani (445014031) | SQL serving views, KPIs, Streamlit, charts, report, pipeline tracking and integration | `stage4_serving/`, `run_pipeline.py`, `pipeline_tracking.py`, `stage4_output/`, `docs/screenshots/` | Code, outputs and dashboard captures present; latest 8 Dec run completed serving views and analytics build. | Saturday 5 Dec – Monday 7 Dec 2026 |

**Important:** this table documents the *primary assignment* shown in the project documents and available files, not an exclusive-author claim. It does not prove who authored each individual line of code.

## Task tracker / handoff checkpoint

| Checkpoint | Artifact / proof | Current assessment | Final owner review |
|---|---|---|---|
| Source collection | Stage 1 code and GBFS source ZIP | Saved historical data and local-feed replay test available; latest 8 Dec collection-mode run succeeded 8/8. Per-city live-feed counts are not visible in the terminal capture. | Latest run screenshots are included under docs/screenshots/; confirm the resolved feed URLs if claiming a live per-feed audit |
| Clean and validate | `cleaned_output/validation_report.json` and `docs/test_results.txt` | Pandera 0.30.1 = passed on 8 Dec run (4 schemas; 4,592 station rows; 4,592 history rows; 3 freshness rows; 1 vehicle-type row) | Team to confirm current version |
| Store and verify | `student3_output/storage_verification_report.json` and SQLite DB | 27/27 archived verification present; latest collect-mode run shows storage verification and backup steps succeeded | Team to confirm current version |
| Present results | `stage4_output/`, `docs/screenshots/` and presentation | Output present; latest run shows serving views and analytics build succeeded | Team to confirm slide wording |
| Licences | `docs/SOURCES_AND_LICENSES.md` | Citi Bike and Vélib' verified; Bicing exact operator licence outstanding | Team to confirm public redistribution plans |
| Provenance | `docs/PROVENANCE_AUDIT.md` | Legacy source metadata gap documented; not falsely presented as complete | Team to decide whether a code/data remediation is required |
| Git history | Team's existing remote repository or locally tracked `.git/` folder | **No Git history is included in the submitted ZIP** | If a repository exists, add its URL and authentic commit evidence |

## Reported work periods (provided by Aryam on 8 December 2026)

- Mariya: Sunday 29 Nov – Tuesday 1 Dec 2026
- Aryam: Tuesday 1 Dec – Thursday 3 Dec 2026
- Wajd: Thursday 3 Dec – Saturday 5 Dec 2026
- Rana: Saturday 5 Dec – Monday 7 Dec 2026

These dates are recorded as the team's collaborative task log. Each member should review their own work period and assigned responsibility for accuracy. The supplied Course Project Requirements ask for collaborative task logs but do not specify signatures; no signed form is required in this project package.
## Actual Git evidence (fill only from the real repository)

- Repository URL: **not provided in this ZIP**
- Main branch / tag at submission: **not provided**
- Screenshot or export of `git log --oneline -10`: **not provided**
- If no Git repo was used, say so explicitly; **do not create old-looking fake commits**.

## Team review checklist (complete before submission)

- [ ] Mariya reviewed Stage 1 files, slides, reported dates and assigned responsibility.
- [ ] Aryam reviewed Stage 2 files, quality metrics, reported dates and assigned responsibility.
- [ ] Wajd reviewed SQLite, ERD, reported dates and assigned responsibility.
- [ ] Rana reviewed dashboard metrics, slides, reported dates and assigned responsibility.
- [ ] All members reviewed source licences and the full project report.

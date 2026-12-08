"""Job, step and dataset tracking (lineage) for run_pipeline.py.

Everything is stored in pipeline_runs/pipeline_metadata.sqlite:
    job_run          one row per pipeline run (status, mode, start / end)
    step_run         one row per step attempt (status, exit code, seconds)
    dataset_version  every dataset a step read or wrote: rows, columns, SHA-256, size
    lineage_edge     input dataset -> step -> output dataset (dataset-level lineage)
    column_lineage   column-level lineage from docs/column_lineage.csv

The dashboard reads these tables, so users can see when the data was built,
by which run, from which inputs, and whether every step succeeded.
"""
from __future__ import annotations

import csv
import hashlib
import json
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS job_run (
    run_id TEXT PRIMARY KEY, started_at TEXT NOT NULL, finished_at TEXT,
    status TEXT NOT NULL, mode TEXT NOT NULL, trigger TEXT, steps_ok INTEGER, steps_total INTEGER);
CREATE TABLE IF NOT EXISTS step_run (
    run_id TEXT NOT NULL REFERENCES job_run(run_id), step TEXT NOT NULL, attempt INTEGER NOT NULL,
    started_at TEXT NOT NULL, finished_at TEXT, status TEXT NOT NULL, exit_code INTEGER, seconds REAL,
    depends_on TEXT, log_file TEXT, PRIMARY KEY (run_id, step, attempt));
CREATE TABLE IF NOT EXISTS dataset_version (
    run_id TEXT NOT NULL REFERENCES job_run(run_id), step TEXT NOT NULL, role TEXT NOT NULL
        CHECK (role IN ('input','output')), dataset TEXT NOT NULL, kind TEXT, rows INTEGER,
    columns TEXT, sha256 TEXT, bytes INTEGER, modified_at TEXT,
    PRIMARY KEY (run_id, step, role, dataset));
CREATE TABLE IF NOT EXISTS lineage_edge (
    run_id TEXT NOT NULL REFERENCES job_run(run_id), source_dataset TEXT NOT NULL, step TEXT NOT NULL,
    target_dataset TEXT NOT NULL, PRIMARY KEY (run_id, source_dataset, step, target_dataset));
CREATE TABLE IF NOT EXISTS column_lineage (
    stage INTEGER, source_dataset TEXT, source_column TEXT, target_dataset TEXT, target_column TEXT,
    transformation TEXT);
"""


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def fingerprint(root: Path, dataset: str) -> dict:
    """Describe one dataset. Names: a path (file or folder), 'sqlite:<db>#<table or view>', or a URL."""
    if dataset.startswith("http"):
        return {"dataset": dataset, "kind": "api"}
    if dataset.startswith("sqlite:"):
        db, _, obj = dataset[len("sqlite:"):].partition("#")
        con = sqlite3.connect(f"file:{root / db}?mode=ro", uri=True)
        try:
            kind = con.execute("SELECT type FROM sqlite_master WHERE name = ?", (obj,)).fetchone()
            cols = [r[1] for r in con.execute(f'PRAGMA table_info("{obj}")')]
            rows = con.execute(f'SELECT COUNT(*) FROM "{obj}"').fetchone()[0]
        finally:
            con.close()
        return {"dataset": dataset, "kind": f"sqlite {kind[0] if kind else 'missing'}", "rows": rows,
                "columns": json.dumps(cols)}
    path = root / dataset
    if not path.exists():
        return {"dataset": dataset, "kind": "missing"}
    stat = path.stat()
    info = {"dataset": dataset, "modified_at": datetime.fromtimestamp(stat.st_mtime, timezone.utc)
            .isoformat(timespec="seconds")}
    if path.is_dir():
        files = [p for p in path.rglob("*") if p.is_file()]
        return {**info, "kind": "folder", "rows": len(files), "bytes": sum(p.stat().st_size for p in files)}
    info.update(kind=path.suffix.lstrip(".") or "file", bytes=stat.st_size, sha256=_sha256(path))
    if path.suffix == ".csv":
        with path.open(encoding="utf-8-sig", newline="") as fh:
            reader = csv.reader(fh)
            header = next(reader, [])
            info.update(columns=json.dumps(header), rows=sum(1 for _ in reader))
    return info


class Tracker:
    def __init__(self, root: Path, mode: str, trigger: str = "manual"):
        self.root = root
        self.db = root / "pipeline_runs" / "pipeline_metadata.sqlite"
        self.db.parent.mkdir(exist_ok=True)
        self.run_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid.uuid4().hex[:6]
        with self._con() as con:
            con.executescript(SCHEMA)
            con.execute("INSERT INTO job_run (run_id, started_at, status, mode, trigger) VALUES (?,?,?,?,?)",
                        (self.run_id, now(), "running", mode, trigger))
            self._load_column_lineage(con)

    def _con(self):
        return sqlite3.connect(self.db)

    def _load_column_lineage(self, con):
        path = self.root / "docs" / "column_lineage.csv"
        if not path.exists():
            return
        with path.open(encoding="utf-8", newline="") as fh:
            rows = [(r["stage"], r["source_dataset"], r["source_column"], r["target_dataset"],
                     r["target_column"], r["transformation"]) for r in csv.DictReader(fh)]
        con.execute("DELETE FROM column_lineage")
        con.executemany("INSERT INTO column_lineage VALUES (?,?,?,?,?,?)", rows)

    def step(self, step: str, attempt: int, started: str, status: str, exit_code, seconds,
             depends_on: list[str], log_file: str):
        with self._con() as con:
            con.execute("INSERT OR REPLACE INTO step_run VALUES (?,?,?,?,?,?,?,?,?,?)",
                        (self.run_id, step, attempt, started, now(), status, exit_code, seconds,
                         ",".join(depends_on), log_file))

    def datasets(self, step: str, inputs: list[str], outputs: list[str]):
        with self._con() as con:
            for role, names in (("input", inputs), ("output", outputs)):
                for name in names:
                    f = fingerprint(self.root, name)
                    con.execute("INSERT OR REPLACE INTO dataset_version VALUES (?,?,?,?,?,?,?,?,?,?)",
                                (self.run_id, step, role, name, f.get("kind"), f.get("rows"), f.get("columns"),
                                 f.get("sha256"), f.get("bytes"), f.get("modified_at")))
            con.executemany("INSERT OR REPLACE INTO lineage_edge VALUES (?,?,?,?)",
                            [(self.run_id, i, step, o) for i in inputs for o in outputs])

    def finish(self, status: str, ok: int, total: int):
        with self._con() as con:
            con.execute("UPDATE job_run SET finished_at=?, status=?, steps_ok=?, steps_total=? WHERE run_id=?",
                        (now(), status, ok, total, self.run_id))

    def export_json(self) -> Path:
        """Write a readable copy of this run's tracking data next to the database."""
        con = self._con()
        con.row_factory = sqlite3.Row
        try:
            data = {t: [dict(r) for r in con.execute(f"SELECT * FROM {t} WHERE run_id = ?", (self.run_id,))]
                    for t in ("job_run", "step_run", "dataset_version", "lineage_edge")}
        finally:
            con.close()
        out = self.root / "pipeline_runs" / f"run_{self.run_id}.json"
        out.write_text(json.dumps(data, indent=2), encoding="utf-8")
        return out

"""Stage 4 tests: serving views, analytics outputs, dashboard and pipeline tracking.

A fresh database is built in a temporary folder from the submitted archive, so the
tests do not depend on files left by an earlier run.
Run: python -m unittest tests/test_serving.py -v
"""
import csv
import json
import os
import shutil
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "student3"))
sys.path.insert(0, str(ROOT / "stage4_serving"))

from clean_bike_data import run_pipeline  # noqa: E402
from load_to_sqlite import load  # noqa: E402
import apply_serving_views  # noqa: E402
import metrics as m  # noqa: E402
import pipeline_tracking as pt  # noqa: E402


class ServingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="serving_test_"))
        root = cls.root = cls.tmp / "project"
        (root / "input").mkdir(parents=True)
        (root / "student3_output").mkdir()
        shutil.copy(ROOT / "input" / "Bike_Sharing_Project_Student1_Latest.zip", root / "input")
        shutil.copy(ROOT / "sqlite_schema.sql", root)
        run_pipeline(root / "input" / "Bike_Sharing_Project_Student1_Latest.zip", root / "cleaned_output")
        cls.db = root / "student3_output" / "bike_sharing.sqlite"
        assert load(root, cls.db) == 0
        con = sqlite3.connect(cls.db)
        con.executescript((ROOT / "sql_transformations_sqlite.sql").read_text(encoding="utf-8"))
        con.close()
        cls.view_counts = apply_serving_views.apply(cls.db)
        cls.history = pd.read_csv(root / "cleaned_output" / "station_status_history_clean.csv",
                                  dtype={"station_id": str}, low_memory=False)
        cls.stations = pd.read_csv(root / "cleaned_output" / "stations_clean.csv", dtype={"station_id": str})

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def newest(self):
        h = self.history
        newest = h.groupby("city").collected_at.transform("max")
        return h[h.collected_at == newest]

    def test_serving_views_exist(self):
        self.assertEqual(len(self.view_counts), 8)
        self.assertEqual(self.view_counts["vw_s4_station_latest"], 4577)
        self.assertEqual(self.view_counts["vw_s4_city_timeline"], 24)

    def test_kpis_match_an_independent_pandas_calculation(self):
        k = m.city_kpis(self.db).set_index("city")
        latest = self.newest()
        known = (self.history.dropna(subset=["is_installed"]).sort_values("collected_at")
                 .groupby(["city", "station_id"]).is_installed.last())
        installed = latest.is_installed.fillna(
            pd.Series([known.get((c, s), 1) for c, s in zip(latest.city, latest.station_id)], index=latest.index))
        latest = latest.assign(in_service=installed.eq(1))
        for city, d in latest.groupby("city"):
            s = d[d.in_service]
            self.assertEqual(k.loc[city, "stations"], len(d))
            self.assertEqual(k.loc[city, "stations_in_service"], len(s))
            self.assertEqual(k.loc[city, "bikes_available"], int(s.bikes_available.sum()))
            fill = round(100 * s.bikes_available.sum() / (s.bikes_available + s.docks_available).sum(), 1)
            self.assertAlmostEqual(k.loc[city, "fill_pct"], fill, places=1)
        self.assertEqual(k.loc["New York", "stations_not_installed"], 44)

    def test_known_values(self):
        k = m.city_kpis(self.db).set_index("city")
        self.assertEqual(k.loc["Barcelona", "empty_stations"], 39)
        self.assertEqual(k.loc["New York", "full_stations"], 144)
        self.assertEqual(k.loc["Paris", "bikes_available"], 20029)

    def test_older_snapshots_use_last_known_install_status(self):
        sources = m.query("SELECT status_source, COUNT(*) n FROM vw_s4_station_status GROUP BY 1", self.db)
        counts = dict(zip(sources.status_source, sources.n))
        self.assertEqual(counts["reported"], 23346)
        self.assertEqual(sum(counts.values()), 39600)
        # Stations that are not installed must never be counted as "empty".
        bad = m.query("SELECT COUNT(*) n FROM vw_s4_station_status WHERE in_service = 0 AND is_empty = 1", self.db)
        self.assertEqual(int(bad.n[0]), 0)

    def test_problem_station_shares_are_percentages(self):
        p = m.query("SELECT * FROM vw_s4_station_problem_frequency", self.db)
        self.assertTrue(p.empty_share_pct.between(0, 100).all())
        self.assertTrue((p.times_empty <= p.snapshots_in_service).all())

    def test_serving_layer_is_read_only(self):
        con = m.connect(self.db)
        with self.assertRaises(sqlite3.OperationalError):
            con.execute("DELETE FROM stations")
        con.close()

    def test_analytics_outputs(self):
        import build_analytics
        out = self.tmp / "stage4_output"
        manifest = build_analytics.build(self.db, out)
        self.assertEqual(len(manifest["charts"]), 5)
        for chart in manifest["charts"]:
            self.assertGreater((out / "charts" / chart).stat().st_size, 10_000)
        report = (out / "analytics_report.html").read_text(encoding="utf-8")
        self.assertIn("36,554", report)       # New York bikes available
        self.assertIn("Limits of this analysis", report)
        kpis = pd.read_csv(out / "metrics" / "city_kpis.csv")
        self.assertEqual(int(kpis.stations.sum()), 4577)

    def test_dashboard_runs_without_errors(self):
        from streamlit.testing.v1 import AppTest
        os.environ["BIKE_DB_PATH"] = str(self.db)
        os.environ["BIKE_METADATA_DB"] = str(self.tmp / "none.sqlite")
        try:
            import importlib
            importlib.reload(m)
            at = AppTest.from_file(str(ROOT / "stage4_serving" / "dashboard.py"), default_timeout=90).run()
            self.assertEqual(len(at.exception), 0, [e.value for e in at.exception])
            values = [x.value for x in at.metric]
            self.assertIn("36,554", values)
            at.radio[0].set_value("Empty stations %").run()
            at.selectbox[0].set_value("Barcelona").run()
            self.assertEqual(len(at.exception), 0)
        finally:
            os.environ.pop("BIKE_DB_PATH"); os.environ.pop("BIKE_METADATA_DB")
            importlib.reload(m)

    def test_column_lineage_targets_exist(self):
        con = sqlite3.connect(self.db)
        objects = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type IN ('table','view')")}
        with (ROOT / "docs" / "column_lineage.csv").open(encoding="utf-8") as fh:
            rows = list(csv.DictReader(fh))
        self.assertGreater(len(rows), 40)
        for r in rows:
            self.assertEqual(len(r), 6)
            if r["target_dataset"].startswith("sqlite:") and r["target_column"] != "*":
                obj = r["target_dataset"][len("sqlite:"):]
                self.assertIn(obj, objects)
                cols = {c[1] for c in con.execute(f'PRAGMA table_info("{obj}")')}
                self.assertIn(r["target_column"], cols, r)
        con.close()


class TrackingTests(unittest.TestCase):
    def test_tracker_records_run_steps_datasets_and_lineage(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "docs").mkdir()
            shutil.copy(ROOT / "docs" / "column_lineage.csv", root / "docs")
            (root / "data.csv").write_text("a,b\n1,2\n3,4\n", encoding="utf-8")
            t = pt.Tracker(root, "archive")
            t.step("2_clean", 1, pt.now(), "success", 0, 0.1, [], "log.txt")
            t.datasets("2_clean", ["missing_input.zip"], ["data.csv"])
            t.finish("success", 1, 1)
            exported = json.loads(t.export_json().read_text())
            self.assertEqual(exported["job_run"][0]["status"], "success")
            out = [d for d in exported["dataset_version"] if d["role"] == "output"][0]
            self.assertEqual((out["rows"], json.loads(out["columns"])), (2, ["a", "b"]))
            self.assertEqual(len(out["sha256"]), 64)
            self.assertEqual(exported["lineage_edge"][0]["target_dataset"], "data.csv")

    def test_failed_step_blocks_dependent_steps(self):
        import run_pipeline as rp
        steps = {s.name: s for s in rp.plan(collect=True)}
        self.assertEqual(steps["2_clean_and_validate"].needs, ["1_collect"])
        self.assertIn("3_verify_storage", steps["4_build_analytics"].needs)
        names = list(steps)
        for s in steps.values():  # every dependency runs earlier in the plan
            for need in s.needs:
                self.assertLess(names.index(need), names.index(s.name))


if __name__ == "__main__":
    unittest.main()

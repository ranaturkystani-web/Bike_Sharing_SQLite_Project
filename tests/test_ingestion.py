"""Tests for stage1_ingestion/gbfs_ingest.py.

A small local HTTP server replays the real JSON files collected on 29 Nov 2026
(from input/Bike_Sharing_Project_Student1_Latest.zip), so the tests need no
internet and always give the same result. Error routes simulate 503, 404 and 429.

Run: python -m unittest tests/test_ingestion.py -v
"""
import csv
import json
import shutil
import sys
import tempfile
import threading
import unittest
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "stage1_ingestion"))
import gbfs_ingest as gi  # noqa: E402

ARCHIVE = ROOT / "input" / "Bike_Sharing_Project_Student1_Latest.zip"
FOLDERS = {"new_york": "New_York", "paris": "Paris", "barcelona": "Barcelona"}


class ReplayHandler(BaseHTTPRequestHandler):
    raw_root: Path = None
    base: str = ""
    counters: dict = {}
    broken_feed: tuple = ()  # (city, feed) answered with 404

    def log_message(self, *args):
        pass

    def _send(self, code, body=None, headers=None):
        self.send_response(code)
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        if body is not None:
            self.wfile.write(json.dumps(body).encode())

    def do_GET(self):
        path = self.path.strip("/")
        count = self.counters[path] = self.counters.get(path, 0) + 1
        if path == "flaky":  # fails twice, then works
            return self._send(503) if count <= 2 else self._send(200, {"ok": True})
        if path == "missing":
            return self._send(404)
        if path == "busy":  # asks the client to wait 7 seconds once
            return self._send(429, headers={"Retry-After": "7"}) if count == 1 else self._send(200, {"ok": True})
        if path == "notjson":
            self.send_response(200); self.end_headers(); self.wfile.write(b"<html>"); return
        city, _, feed = path.partition("/")
        if city not in FOLDERS:
            return self._send(404)
        if (city, feed) == self.broken_feed:
            return self._send(404)
        folder = self.raw_root / FOLDERS[city]
        if feed == "gbfs.json":
            discovery = json.loads((folder / "gbfs.json").read_text(encoding="utf-8-sig"))
            # Point every feed URL to this local server.
            data = discovery["data"]
            feeds = data["feeds"] if "feeds" in data else data["en"]["feeds"]
            for item in feeds:
                item["url"] = f"{self.base}/{city}/{item['name']}"
            return self._send(200, discovery)
        file = folder / f"{feed}.json"
        if file.exists():
            return self._send(200, json.loads(file.read_text(encoding="utf-8-sig")))
        # Optional feed that was not saved in Nov: answer with a valid empty GBFS document.
        return self._send(200, {"last_updated": 0, "ttl": 60, "data": {}})


class IngestionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="ingest_test_"))
        with zipfile.ZipFile(ARCHIVE) as z:
            for member in z.namelist():
                if "/raw_data/" in member and member.count("/") == 3 and member.endswith(".json"):
                    z.extract(member, cls.tmp)
        ReplayHandler.raw_root = cls.tmp / "Bike_Sharing_Project" / "raw_data"
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), ReplayHandler)
        ReplayHandler.base = f"http://127.0.0.1:{cls.server.server_address[1]}"
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def setUp(self):
        ReplayHandler.counters = {}
        ReplayHandler.broken_feed = ()
        self.sleeps = []
        self.settings = gi.Settings(timeout=5, max_retries=3, backoff=2, min_interval=0, log_level="WARNING")
        self.out = Path(tempfile.mkdtemp(prefix="ingest_out_", dir=self.tmp))

    def client(self, settings=None):
        import logging
        return gi.GBFSClient(settings or self.settings, logging.getLogger("test"), sleep=self.sleeps.append)

    def run_city(self, key, monkey_env=True):
        import os
        os.environ[gi.CITIES[key]["url_env"]] = f"{ReplayHandler.base}/{key}/gbfs.json"
        try:
            return gi.ingest_city(key, self.out, settings=self.settings, sleep=self.sleeps.append)
        finally:
            os.environ.pop(gi.CITIES[key]["url_env"], None)

    # --- retry policy -----------------------------------------------------
    def test_temporary_503_is_retried_with_exponential_backoff(self):
        self.assertEqual(self.client().get_json(f"{ReplayHandler.base}/flaky"), {"ok": True})
        self.assertEqual(ReplayHandler.counters["flaky"], 3)
        self.assertEqual(self.sleeps, [2, 4])  # backoff 2 * 2^attempt

    def test_permanent_404_is_not_retried(self):
        with self.assertRaises(gi.PermanentHTTPError):
            self.client().get_json(f"{ReplayHandler.base}/missing")
        self.assertEqual(ReplayHandler.counters["missing"], 1)
        self.assertEqual(self.sleeps, [])

    def test_retry_after_header_is_respected(self):
        self.client().get_json(f"{ReplayHandler.base}/busy")
        self.assertEqual(self.sleeps, [7.0])

    def test_gives_up_after_max_retries(self):
        settings = gi.Settings(timeout=5, max_retries=1, backoff=2, min_interval=0, log_level="WARNING")
        with self.assertRaises(Exception):
            self.client(settings).get_json(f"{ReplayHandler.base}/flaky")
        self.assertEqual(ReplayHandler.counters["flaky"], 2)

    def test_connection_failure_is_retried(self):
        with self.assertRaises(gi.requests.ConnectionError):
            self.client().get_json("http://127.0.0.1:1/test")
        self.assertEqual(self.sleeps, [2, 4, 8])

    def test_invalid_json_is_reported(self):
        with self.assertRaises(ValueError):
            self.client().get_json(f"{ReplayHandler.base}/notjson")

    def test_rate_limit_waits_between_requests(self):
        settings = gi.Settings(timeout=5, max_retries=0, backoff=2, min_interval=1.5, log_level="WARNING")
        client = self.client(settings)
        client.get_json(f"{ReplayHandler.base}/new_york/gbfs.json")
        client.get_json(f"{ReplayHandler.base}/new_york/gbfs.json")
        self.assertEqual(len(self.sleeps), 1)
        self.assertGreater(self.sleeps[0], 1.0)

    def test_settings_come_from_environment(self):
        import os
        old = dict(os.environ)
        os.environ.update({"REQUEST_TIMEOUT": "45", "MAX_RETRIES": "5", "MIN_REQUEST_INTERVAL": "2"})
        try:
            s = gi.Settings.from_env()
            self.assertEqual((s.timeout, s.max_retries, s.min_interval), (45.0, 5, 2.0))
            os.environ["MAX_RETRIES"] = "-1"
            with self.assertRaises(ValueError):
                gi.Settings.from_env()
        finally:
            os.environ.clear(); os.environ.update(old)

    # --- full collection run ----------------------------------------------
    def test_new_york_downloads_all_12_feeds_and_keeps_capacity(self):
        summary = self.run_city("new_york")
        self.assertEqual(summary["stations"], 2519)
        self.assertEqual(summary["feeds_discovered"], 12)
        self.assertEqual(summary["feeds_downloaded"], 12)
        self.assertEqual(summary["missing_capacity"], 0)
        with (self.out / "new_york_stations.csv").open(encoding="utf-8-sig") as fh:
            rows = list(csv.DictReader(fh))
        self.assertTrue(all(r["capacity"] != "" for r in rows))
        placeholder = [r for r in rows if r["last_reported"] == "86400"]
        self.assertEqual(len(placeholder), 40)
        self.assertTrue(all(r["is_installed"] == "0" for r in placeholder))

    def test_vehicle_ids_are_never_saved(self):
        self.run_city("new_york")
        raw = self.out / "raw_data" / "New_York"
        self.assertFalse((raw / "free_bike_status.json").exists())
        summary = json.loads((raw / "free_vehicle_type_counts.json").read_text())
        self.assertNotIn("bike_id", json.dumps(summary))

    def test_paris_and_barcelona_formats(self):
        paris = self.run_city("paris")
        barcelona = self.run_city("barcelona")
        self.assertEqual((paris["stations"], barcelona["stations"]), (1524, 534))
        meta = json.loads((self.out / "raw_data" / "Paris" / "feed_metadata.json").read_text())
        self.assertIsNone(meta["api_reported_gbfs_version"])
        meta = json.loads((self.out / "raw_data" / "Barcelona" / "feed_metadata.json").read_text())
        self.assertEqual(meta["api_reported_gbfs_version"], "3.0")

    def test_optional_feed_failure_is_recorded_and_run_continues(self):
        ReplayHandler.broken_feed = ("new_york", "system_alerts")
        summary = self.run_city("new_york")
        self.assertEqual(summary["feeds_failed"], 1)
        meta = json.loads((self.out / "raw_data" / "New_York" / "feed_metadata.json").read_text())
        self.assertIn("system_alerts", meta["not_downloaded_feeds"])
        self.assertIn("404", meta["not_downloaded_feeds"]["system_alerts"])

    def test_required_feed_failure_stops_the_run(self):
        ReplayHandler.broken_feed = ("paris", "station_status")
        with self.assertRaises(gi.PermanentHTTPError):
            self.run_city("paris")


if __name__ == "__main__":
    unittest.main()

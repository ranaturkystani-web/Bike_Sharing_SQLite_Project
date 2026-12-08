from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from clean_bike_data import parse_utc, run_pipeline

SOURCE_ZIP = ROOT / "input" / "Bike_Sharing_Project_Student1_Latest.zip"


class TestHelpers(unittest.TestCase):
    def test_parse_unix_seconds_and_iso_utc(self):
        self.assertEqual(parse_utc("1795953494").year, 2026)
        self.assertEqual(parse_utc("2026-11-29T12:26:05Z").year, 2026)
        self.assertTrue(pd.isna(parse_utc("not-a-time")))
        self.assertTrue(pd.isna(parse_utc("")))


class TestLatestStudent1Archive(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not SOURCE_ZIP.exists():
            raise RuntimeError(f"Expected supplied Student 1 archive at {SOURCE_ZIP}")
        cls.temp = tempfile.TemporaryDirectory(prefix="student2_test_")
        cls.output = Path(cls.temp.name) / "cleaned_output"
        cls.report = run_pipeline(SOURCE_ZIP, cls.output)

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def test_real_archive_row_counts_and_deduplication(self):
        self.assertEqual(self.report["input_files"], 27)
        self.assertEqual(self.report["input_rows"], 44177)
        self.assertIn("api_reported_gbfs_version", self.report["input_manifest_columns"])
        self.assertEqual(self.report["csv_snapshot_groups"], 24)
        self.assertEqual(self.report["duplicate_rows_removed_same_city_station_collection_time"], 4577)
        self.assertEqual(self.report["duplicate_groups_with_conflicting_values"], 0)
        self.assertEqual(self.report["historical_observations_retained"], 39600)
        self.assertEqual(self.report["distinct_stations_ever_observed"], 4579)
        self.assertEqual(self.report["current_snapshot_station_rows"], 4577)
        self.assertEqual(self.report["rejected_rows"], 0)

    def test_latest_city_snapshot_counts(self):
        self.assertEqual(self.report["current_snapshot_by_city"], {
            "New York": 2519, "Barcelona": 534, "Paris": 1524
        })
        current = pd.read_csv(self.output / "station_status_current_snapshot.csv", dtype={"station_id": "string"})
        self.assertEqual(current.groupby("city").size().to_dict(), {
            "Barcelona": 534, "New York": 2519, "Paris": 1524
        })
        # Two Barcelona stations exist in older snapshots but not in the newest snapshot.
        stations = pd.read_csv(self.output / "stations_clean.csv", dtype={"station_id": "string"})
        old_barcelona = stations[(stations.city == "Barcelona") & (~stations.observed_in_current_snapshot)]
        self.assertEqual(len(old_barcelona), 2)

    def test_raw_json_audit_and_capacity_enrichment(self):
        audit = pd.read_csv(self.output / "raw_json_validation.csv")
        self.assertEqual(len(audit), 14)
        self.assertEqual(int(audit.unmatched_information_records.sum()), 0)
        self.assertEqual(int(audit.orphan_status_records.sum()), 0)
        stations = pd.read_csv(self.output / "stations_clean.csv")
        current = stations[stations.observed_in_current_snapshot]
        self.assertEqual(int(current.capacity.isna().sum()), 0)
        self.assertEqual(self.report["enrichment"]["capacity_filled_from_raw_json"], 15114)

    def test_feed_freshness_preserves_zero_ttl_and_reports_stale_feeds(self):
        current = pd.read_csv(self.output / "station_status_current_snapshot.csv", dtype={"station_id": "string"})
        barcelona = current[current.city == "Barcelona"]
        self.assertTrue((barcelona.info_ttl_seconds == 0).all())
        self.assertTrue((barcelona.status_ttl_seconds == 0).all())
        self.assertTrue(barcelona.info_feed_timestamp_ahead_of_collection.all())
        self.assertTrue(barcelona.status_feed_timestamp_ahead_of_collection.all())
        self.assertTrue(barcelona.info_feed_stale_by_ttl.isna().all())
        self.assertTrue(barcelona.status_feed_stale_by_ttl.isna().all())
        new_york = current[current.city == "New York"]
        self.assertTrue(new_york.status_feed_stale_by_ttl.all())
        paris = current[current.city == "Paris"]
        self.assertTrue((paris.status_ttl_seconds == 3600).all())
        self.assertTrue(paris.status_feed_stale_by_ttl.eq(False).all())

    def test_bad_last_reported_is_flagged_without_dropping_station(self):
        current = pd.read_csv(self.output / "station_status_current_snapshot.csv", dtype={"station_id": "string"})
        new_york = current[current.city == "New York"]
        flagged = new_york.issue_flags.fillna("").str.contains("invalid_last_reported", regex=False)
        self.assertEqual(int(flagged.sum()), 40)
        self.assertEqual(len(new_york), 2519)

    def test_paris_version_is_not_claimed_as_feed_reported(self):
        stations = pd.read_csv(self.output / "stations_clean.csv")
        paris = stations[stations.city == "Paris"]
        self.assertTrue((paris.gbfs_version.astype(str) == "1.0").all())
        self.assertTrue(paris.gbfs_version_evidence.str.startswith("manual_unverified").all())

    def test_privacy_safe_vehicle_aggregation(self):
        privacy = json.loads((self.output / "vehicle_privacy_audit.json").read_text(encoding="utf-8"))
        self.assertFalse(privacy["vehicle_ids_persisted"])
        self.assertEqual(privacy["by_city"]["New York"]["latest_vehicle_records_observed"], 0)
        self.assertFalse(privacy["by_city"]["Barcelona"]["feed_present_in_supplied_snapshots"])
        vehicle = pd.read_csv(self.output / "free_vehicle_type_counts.csv", dtype=str, keep_default_na=False)
        self.assertFalse({"bike_id", "vehicle_id"}.intersection({c.casefold() for c in vehicle.columns}))
        self.assertTrue(vehicle.vehicle_type_id.fillna("").ne("").all())
        self.assertTrue(vehicle.vehicle_type_id.eq("__no_available_vehicle__").all())

    def test_output_keys_and_validation(self):
        history = pd.read_csv(self.output / "station_status_history_clean.csv", dtype={"station_id": "string"}, low_memory=False)
        self.assertFalse(history.duplicated(["city", "station_id", "collected_at"]).any())
        validation = json.loads((self.output / "validation_report.json").read_text(encoding="utf-8"))
        self.assertEqual(validation["status"], "passed")


    def test_capacity_check_flags_all_125_rows(self):
        history = pd.read_csv(self.output / "station_status_history_clean.csv",
                              dtype={"station_id": "string"}, low_memory=False)
        over = (history.bikes_available + history.docks_available) > history.station_capacity
        self.assertEqual(int(over.sum()), 125)
        self.assertTrue(history.loc[over, "capacity_exceeded"].eq(True).all())
        self.assertTrue(history.loc[over, "issue_flags"].str.contains("capacity_exceeded").all())
        by_city = history[history.capacity_exceeded.eq(True)].groupby("city").size().to_dict()
        self.assertEqual(by_city, {"New York": 21, "Paris": 104})

    def test_86400_placeholder_is_explained_by_not_installed_stations(self):
        ny = self.report["quality_by_city"]["New York"]
        self.assertEqual(ny["last_reported_86400_history_rows"], 400)
        self.assertEqual(ny["last_reported_86400_with_install_status_known"], 240)
        # Every placeholder row with a known install status is a not-installed station.
        self.assertEqual(ny["last_reported_86400_confirmed_not_installed"], 240)
        self.assertEqual(ny["last_reported_86400_current_confirmed_not_installed"], 40)


class TestPanderaContracts(unittest.TestCase):
    """Pandera must stop the run when a rule is broken (deliberate failures)."""

    def _history(self, **changes):
        row = {"city": "Paris", "station_id": "1", "collected_at": "2026-11-29T12:00:00Z",
               "bikes_available": 10, "docks_available": 5, "bikes_disabled": 0, "docks_disabled": 0,
               "is_installed": 1, "is_renting": 1, "is_returning": 1, "station_capacity": 20,
               "capacity_exceeded": False, "last_reported_placeholder_86400": False,
               "last_reported": "2026-11-29T11:59:00Z", "info_ttl_seconds": 0, "status_ttl_seconds": 0}
        row.update(changes)
        return pd.DataFrame([row])

    def test_valid_row_passes(self):
        from validation_schema import HISTORY_SCHEMA
        HISTORY_SCHEMA.validate(self._history(), lazy=True)

    def test_unflagged_capacity_violation_is_rejected(self):
        from pandera.errors import SchemaErrors
        from validation_schema import HISTORY_SCHEMA
        with self.assertRaises(SchemaErrors):
            HISTORY_SCHEMA.validate(self._history(bikes_available=18, docks_available=5), lazy=True)
        # The same row is accepted once it carries the flag.
        HISTORY_SCHEMA.validate(self._history(bikes_available=18, docks_available=5,
                                              capacity_exceeded=True), lazy=True)

    def test_negative_count_and_bad_flag_are_rejected(self):
        from pandera.errors import SchemaErrors
        from validation_schema import HISTORY_SCHEMA
        for bad in ({"bikes_available": -1}, {"is_installed": 2}):
            with self.assertRaises(SchemaErrors):
                HISTORY_SCHEMA.validate(self._history(**bad), lazy=True)

    def test_placeholder_date_cannot_be_stored(self):
        from pandera.errors import SchemaErrors
        from validation_schema import HISTORY_SCHEMA
        with self.assertRaises(SchemaErrors):
            HISTORY_SCHEMA.validate(self._history(last_reported_placeholder_86400=True,
                                                  last_reported="1970-01-02T00:00:00Z"), lazy=True)

    def test_duplicate_station_key_is_rejected(self):
        from pandera.errors import SchemaErrors
        from validation_schema import STATION_SCHEMA
        frame = pd.DataFrame([{"city": "Paris", "station_id": "1", "latitude": 48.8, "longitude": 2.3, "capacity": 20}] * 2)
        with self.assertRaises(SchemaErrors):
            STATION_SCHEMA.validate(frame, lazy=True)


class TestBackwardCompatibilityAndPrivacy(unittest.TestCase):
    def test_previous_11_column_csv_is_still_supported(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "legacy_project"
            root.mkdir()
            frame = pd.DataFrame([{
                "city": "New York", "station_id": "station-1", "name": "Test Station",
                "latitude": "40.7", "longitude": "-73.9", "bikes_available": "4",
                "docks_available": "6", "last_reported": "1795953494",
                "collected_at": "2026-11-29T12:00:00Z", "info_last_updated": "",
                "status_last_updated": "",
            }])
            frame.to_csv(root / "new_york_stations.csv", index=False)
            output = Path(temp) / "output"
            report = run_pipeline(root, output)
            self.assertEqual(report["current_snapshot_station_rows"], 1)
            history = pd.read_csv(output / "station_status_history_clean.csv")
            self.assertTrue(pd.isna(history.info_ttl_seconds.iloc[0]))
            self.assertTrue(pd.isna(history.status_ttl_seconds.iloc[0]))

    def test_invalid_measurements_are_nulled_and_station_is_retained(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "invalid_measurements"
            root.mkdir()
            frame = pd.DataFrame([{
                "city": "New York", "station_id": "station-invalid", "name": "Invalid sample",
                "latitude": "95", "longitude": "-181", "capacity": "-1",
                "bikes_available": "-2", "docks_available": "1.5",
                "last_reported": "1795953494", "collected_at": "2026-11-29T12:00:00Z",
                "info_last_updated": "", "status_last_updated": "",
            }])
            frame.to_csv(root / "new_york_stations.csv", index=False)
            output = Path(temp) / "output"
            report = run_pipeline(root, output)
            stations = pd.read_csv(output / "stations_clean.csv")
            history = pd.read_csv(output / "station_status_history_clean.csv", low_memory=False)
            self.assertEqual(report["rejected_rows"], 0)
            self.assertEqual(len(stations), 1)
            self.assertTrue(bool(stations.invalid_coordinates.iloc[0]))
            self.assertTrue(pd.isna(stations.latitude.iloc[0]))
            self.assertTrue(pd.isna(stations.longitude.iloc[0]))
            self.assertTrue(pd.isna(stations.capacity.iloc[0]))
            self.assertTrue(pd.isna(history.bikes_available.iloc[0]))
            self.assertTrue(pd.isna(history.docks_available.iloc[0]))
            flags = history.issue_flags.iloc[0]
            self.assertIn("invalid_capacity", flags)
            self.assertIn("invalid_bikes_available", flags)
            self.assertIn("invalid_docks_available", flags)

    def test_rotating_vehicle_ids_are_never_written_to_outputs(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "project"
            normalized = root / "normalized_data"
            raw = root / "raw_data" / "New_York"
            normalized.mkdir(parents=True)
            raw.mkdir(parents=True)
            collected = "2026-11-29T12:00:00Z"
            columns = [
                "city", "station_id", "name", "latitude", "longitude", "capacity",
                "bikes_available", "docks_available", "last_reported", "collected_at",
                "info_last_updated", "status_last_updated", "info_ttl", "status_ttl",
                "gbfs_version", "source_provider", "discovery_url", "info_source_url", "status_source_url",
            ]
            row = ["New York", "station-1", "Test Station", "40.7", "-73.9", "10", "4", "6",
                   "1795953494", collected, "1795953494", "1795953494", "60", "60", "2.3",
                   "test", "https://example.test/gbfs.json", "https://example.test/info.json", "https://example.test/status.json"]
            pd.DataFrame([row], columns=columns).to_csv(normalized / "new_york_stations.csv", index=False)
            (normalized / "normalization_manifest.json").write_text(json.dumps({
                "standard_columns": columns,
                "files": [{"output": "normalized_data/new_york_stations.csv", "rows": 1}],
            }), encoding="utf-8")
            (raw / "feed_metadata.json").write_text(json.dumps({"city": "New York", "collection_time": collected}), encoding="utf-8")
            (raw / "station_information.json").write_text(json.dumps({
                "version": "2.3", "last_updated": 1795953494, "ttl": 60,
                "data": {"stations": [{"station_id": "station-1", "name": "Test Station", "lat": 40.7, "lon": -73.9, "capacity": 10}]},
            }), encoding="utf-8")
            (raw / "station_status.json").write_text(json.dumps({
                "version": "2.3", "last_updated": 1795953494, "ttl": 60,
                "data": {"stations": [{"station_id": "station-1", "num_bikes_available": 4, "num_docks_available": 6, "last_reported": 1795953494}]},
            }), encoding="utf-8")
            (raw / "free_bike_status.json").write_text(json.dumps({
                "version": "2.3", "last_updated": 1795953494, "ttl": 60,
                "data": {"bikes": [
                    {"bike_id": "ROTATING-SECRET-001", "vehicle_type_id": "classic"},
                    {"bike_id": "ROTATING-SECRET-002", "vehicle_type_id": "classic", "is_reserved": True},
                    {"bike_id": "ROTATING-SECRET-003", "vehicle_type_id": "electric", "is_disabled": True},
                ]},
            }), encoding="utf-8")
            output = Path(temp) / "output"
            run_pipeline(root, output)
            vehicle = pd.read_csv(output / "free_vehicle_type_counts.csv", dtype=str, keep_default_na=False)
            self.assertEqual(vehicle.available_vehicle_count.astype(int).sum(), 1)
            self.assertEqual(set(vehicle.vehicle_type_id), {"classic"})
            combined = "\n".join(p.read_text(encoding="utf-8", errors="ignore") for p in output.iterdir() if p.is_file())
            self.assertNotIn("ROTATING-SECRET-001", combined)
            self.assertNotIn("ROTATING-SECRET-002", combined)
            self.assertNotIn("ROTATING-SECRET-003", combined)


if __name__ == "__main__":
    unittest.main(verbosity=2)

"""Stage 1 - one ingestion module for all three GBFS systems.

Replaces the three city scripts (new_york.py, paris_test.py, barcelona_test.py).
The output folder layout is the same as before, so Stage 2 reads it unchanged.

Examples (run from the project root):
    python stage1_ingestion/gbfs_ingest.py --city all
    python stage1_ingestion/gbfs_ingest.py --city paris --output stage1_output
    python stage1_ingestion/gbfs_ingest.py --city all --interval-minutes 30 --runs 48

Settings come from environment variables (defaults in brackets):
    REQUEST_TIMEOUT [30]  MAX_RETRIES [3]  BACKOFF_FACTOR [2]
    MIN_REQUEST_INTERVAL [1]  LOG_LEVEL [INFO]  GBFS_OUTPUT_DIR [stage1_output]
    NY_GBFS_URL  PARIS_GBFS_URL  BARCELONA_GBFS_URL  (override the discovery URLs)
"""
from __future__ import annotations

import argparse
import csv
import json
import logging
import os
import sys
import time
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path

import requests

# ----------------------------------------------------------------------------
# 1. City configuration (one place for all city differences)
# ----------------------------------------------------------------------------
CITIES = {
    "new_york": {
        "label": "New York",
        "folder": "New_York",
        "provider": "Citi Bike (Lyft)",
        "url_env": "NY_GBFS_URL",
        "default_url": "https://gbfs.citibikenyc.com/gbfs/2.3/gbfs.json",
    },
    "paris": {
        "label": "Paris",
        "folder": "Paris",
        "provider": "Velib Metropole",
        "url_env": "PARIS_GBFS_URL",
        "default_url": "https://velib-metropole-opendata.smovengo.cloud/opendata/Velib_Metropole/gbfs.json",
    },
    "barcelona": {
        "label": "Barcelona",
        "folder": "Barcelona",
        "provider": "Bicing (Barcelona Public Bike System)",
        "url_env": "BARCELONA_GBFS_URL",
        "default_url": "https://barcelona.publicbikesystem.net/customer/gbfs/v3.0/gbfs.json",
    },
}
REQUIRED_FEEDS = ("station_information", "station_status")
# Feeds that list single vehicles carry rotating bike/vehicle IDs. We never save
# them raw; we save only counts per vehicle type (privacy rule).
VEHICLE_FEEDS = ("free_bike_status", "vehicle_status")
RETRY_STATUS_CODES = {429, 500, 502, 503, 504}

CSV_COLUMNS = [
    "city", "station_id", "name", "latitude", "longitude", "capacity",
    "bikes_available", "docks_available", "bikes_disabled", "docks_disabled",
    "is_installed", "is_renting", "is_returning", "last_reported", "collected_at",
    "info_last_updated", "status_last_updated", "info_ttl", "status_ttl",
    "gbfs_version", "source_provider", "discovery_url", "info_source_url", "status_source_url",
]


@dataclass
class Settings:
    timeout: float
    max_retries: int
    backoff: float
    min_interval: float
    log_level: str

    @classmethod
    def from_env(cls) -> "Settings":
        s = cls(
            timeout=float(os.getenv("REQUEST_TIMEOUT", "30")),
            max_retries=int(os.getenv("MAX_RETRIES", "3")),
            backoff=float(os.getenv("BACKOFF_FACTOR", "2")),
            min_interval=float(os.getenv("MIN_REQUEST_INTERVAL", "1")),
            log_level=os.getenv("LOG_LEVEL", "INFO").upper(),
        )
        if s.timeout <= 0:
            raise ValueError("REQUEST_TIMEOUT must be greater than 0")
        if s.max_retries < 0 or s.backoff < 0 or s.min_interval < 0:
            raise ValueError("MAX_RETRIES, BACKOFF_FACTOR and MIN_REQUEST_INTERVAL cannot be negative")
        return s


class PermanentHTTPError(Exception):
    """A 4xx error (other than 429). Retrying will not help, so we fail at once."""


# ----------------------------------------------------------------------------
# 2. HTTP client: timeout, retry with exponential backoff, Retry-After, rate limit
# ----------------------------------------------------------------------------
class GBFSClient:
    def __init__(self, settings: Settings, logger: logging.Logger, session: requests.Session | None = None,
                 sleep=time.sleep):
        self.s = settings
        self.log = logger
        self.session = session or requests.Session()
        self.session.headers.update({"User-Agent": "UQU-BikeSharing-DataEngineering/2.0"})
        self.sleep = sleep
        self._last_request = 0.0
        self.request_count = 0

    def _rate_limit(self):
        wait = self.s.min_interval - (time.monotonic() - self._last_request)
        if wait > 0:
            self.sleep(wait)
        self._last_request = time.monotonic()

    @staticmethod
    def _retry_after(response) -> float | None:
        value = response.headers.get("Retry-After") if response is not None else None
        if not value:
            return None
        try:
            return max(0.0, float(value))
        except ValueError:
            try:
                when = parsedate_to_datetime(value)
                return max(0.0, (when - datetime.now(timezone.utc)).total_seconds())
            except (TypeError, ValueError):
                return None

    def get_json(self, url: str) -> dict:
        for attempt in range(self.s.max_retries + 1):
            self._rate_limit()
            self.request_count += 1
            self.log.info("GET %s (attempt %d)", url, attempt + 1)
            try:
                response = self.session.get(url, timeout=self.s.timeout)
            except (requests.ConnectionError, requests.Timeout) as error:
                if attempt >= self.s.max_retries:
                    self.log.error("Failed after %d retries: %s (%s)", self.s.max_retries, url, error)
                    raise
                delay = self.s.backoff * (2 ** attempt)
                self.log.warning("Connection problem, retry %d/%d in %.2fs: %s",
                                 attempt + 1, self.s.max_retries, delay, error)
                self.sleep(delay)
                continue

            if response.status_code < 400:
                try:
                    return response.json()
                except ValueError as error:
                    self.log.error("Response is not valid JSON: %s", url)
                    raise ValueError(f"Invalid JSON from {url}") from error

            if response.status_code not in RETRY_STATUS_CODES:
                self.log.error("HTTP %d is permanent, no retry: %s", response.status_code, url)
                raise PermanentHTTPError(f"HTTP {response.status_code} for {url}")

            if attempt >= self.s.max_retries:
                self.log.error("HTTP %d after %d retries: %s", response.status_code, self.s.max_retries, url)
                response.raise_for_status()
            delay = self._retry_after(response)
            source = "Retry-After header"
            if delay is None:
                delay, source = self.s.backoff * (2 ** attempt), "backoff"
            self.log.warning("HTTP %d, retry %d/%d in %.2fs (%s)", response.status_code,
                             attempt + 1, self.s.max_retries, delay, source)
            self.sleep(delay)
        raise RuntimeError("unreachable")


# ----------------------------------------------------------------------------
# 3. Helpers for GBFS differences between versions 1.x/2.x and 3.0
# ----------------------------------------------------------------------------
def discover_feeds(discovery: dict) -> dict[str, str]:
    """Return {feed_name: url}. v3 has data.feeds; v1/v2 have data.<language>.feeds."""
    data = discovery.get("data") or {}
    if isinstance(data.get("feeds"), list):
        feeds = data["feeds"]
    else:
        language = "en" if "en" in data else next(iter(data), None)
        feeds = (data.get(language) or {}).get("feeds", []) if language else []
    return {f["name"]: f["url"] for f in feeds if isinstance(f, dict) and f.get("name") and f.get("url")}


def feed_last_updated(payload: dict | None):
    if not isinstance(payload, dict):
        return None
    # Paris uses the non-standard key lastUpdatedOther.
    return payload.get("last_updated", payload.get("lastUpdatedOther"))


def station_name(record: dict):
    name = record.get("name")
    if isinstance(name, list):  # GBFS 3.0 localized names
        english = next((x.get("text") for x in name if isinstance(x, dict) and x.get("language") == "en"), None)
        return english or next((x.get("text") for x in name if isinstance(x, dict)), None) or record.get("address")
    if isinstance(name, dict):
        return name.get("text")
    return name or record.get("address")


def to_flag(value):
    """GBFS 1.x/2.x use 0/1; 3.0 uses true/false. Store 1/0, keep missing as empty."""
    if value is None:
        return None
    return 1 if value in (True, 1, "1", "true", "True") else 0


def summarize_vehicles(feed_name: str, payload: dict) -> dict:
    data = payload.get("data") or {}
    records = data.get("bikes") if feed_name == "free_bike_status" else data.get("vehicles")
    records = records if isinstance(records, list) else []
    counts, available = Counter(), 0
    for item in records:
        if not isinstance(item, dict):
            continue
        if item.get("is_reserved") in (True, 1) or item.get("is_disabled") in (True, 1):
            continue
        available += 1
        counts[str(item.get("vehicle_type_id") or "unspecified")] += 1  # IDs are never read
    return {
        "feed_name": feed_name,
        "total_vehicle_records_observed": len(records),
        "available_vehicle_count": available,
        "counts_by_vehicle_type_id": dict(sorted(counts.items())),
        "last_updated": feed_last_updated(payload),
        "ttl": payload.get("ttl"),
        "note": "Aggregated at collection time. Individual vehicle IDs are not stored.",
    }


def build_station_rows(city: dict, info: dict, status: dict, collected_at: str, version, urls: dict) -> list[dict]:
    info_records = (info.get("data") or {}).get("stations") or []
    status_by_id = {str(s.get("station_id")): s for s in (status.get("data") or {}).get("stations") or []}
    rows = []
    for record in info_records:
        sid = str(record.get("station_id"))
        st = status_by_id.get(sid, {})
        bikes = st.get("num_bikes_available", st.get("num_vehicles_available"))
        disabled = st.get("num_bikes_disabled", st.get("num_vehicles_disabled"))
        rows.append({
            "city": city["label"],
            "station_id": sid,
            "name": station_name(record),
            "latitude": record.get("lat"),
            "longitude": record.get("lon"),
            "capacity": record.get("capacity"),
            "bikes_available": bikes,
            "docks_available": st.get("num_docks_available"),
            "bikes_disabled": disabled,
            "docks_disabled": st.get("num_docks_disabled"),
            "is_installed": to_flag(st.get("is_installed")),
            "is_renting": to_flag(st.get("is_renting")),
            "is_returning": to_flag(st.get("is_returning")),
            "last_reported": st.get("last_reported"),
            "collected_at": collected_at,
            "info_last_updated": feed_last_updated(info),
            "status_last_updated": feed_last_updated(status),
            "info_ttl": info.get("ttl"),
            "status_ttl": status.get("ttl"),
            "gbfs_version": version,
            "source_provider": city["provider"],
            "discovery_url": urls["discovery"],
            "info_source_url": urls["station_information"],
            "status_source_url": urls["station_status"],
        })
    return rows


def write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def write_csv(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8-sig") as fh:
        writer = csv.DictWriter(fh, fieldnames=CSV_COLUMNS)
        writer.writeheader()
        writer.writerows(rows)


def make_logger(city_key: str, out: Path, level: str) -> logging.Logger:
    logger = logging.getLogger(f"ingest.{city_key}")
    logger.setLevel(level)
    for handler in list(logger.handlers):
        handler.close()
        logger.removeHandler(handler)
    (out / "logs").mkdir(parents=True, exist_ok=True)
    fmt = logging.Formatter("%(asctime)s | %(levelname)s | " + city_key + " | %(message)s")
    for handler in (logging.FileHandler(out / "logs" / f"{city_key}_ingestion.log", encoding="utf-8"),
                    logging.StreamHandler(sys.stdout)):
        handler.setFormatter(fmt)
        logger.addHandler(handler)
    logger.propagate = False
    return logger


# ----------------------------------------------------------------------------
# 4. One collection run for one city
# ----------------------------------------------------------------------------
def ingest_city(city_key: str, out: Path, settings: Settings | None = None,
                session: requests.Session | None = None, sleep=time.sleep) -> dict:
    settings = settings or Settings.from_env()
    city = CITIES[city_key]
    log = make_logger(city_key, out, settings.log_level)
    client = GBFSClient(settings, log, session=session, sleep=sleep)
    discovery_url = os.getenv(city["url_env"], city["default_url"])
    started = datetime.now(timezone.utc)
    log.info("Collection started for %s", city["label"])

    discovery = client.get_json(discovery_url)
    feed_urls = discover_feeds(discovery)
    missing = [f for f in REQUIRED_FEEDS if f not in feed_urls]
    if missing:
        raise ValueError(f"{city['label']}: required feeds missing from gbfs.json: {missing}")
    log.info("Discovered %d feeds: %s", len(feed_urls), ", ".join(feed_urls))

    payloads, failures = {"gbfs": discovery}, {}
    collected_at = None
    for name, url in feed_urls.items():
        if name == "gbfs":
            continue
        try:
            payloads[name] = client.get_json(url)
            if name == "station_status":
                collected_at = datetime.now(timezone.utc)
        except (PermanentHTTPError, requests.RequestException, ValueError) as error:
            if name in REQUIRED_FEEDS:
                raise
            failures[name] = str(error)
            log.warning("Optional feed %s not downloaded: %s", name, error)

    collected_at = collected_at or datetime.now(timezone.utc)
    stamp = collected_at.strftime("%Y%m%d_%H%M%S")
    version = discovery.get("version") or payloads["station_status"].get("version")
    version_note = ("reported by gbfs.json" if discovery.get("version") else
                    "not reported: the feed has no 'version' field (this field exists only from GBFS 1.1)")

    # Raw files: vehicle feeds are replaced by a privacy-safe summary.
    raw_files = {}
    for name, payload in payloads.items():
        if name in VEHICLE_FEEDS:
            raw_files["free_vehicle_type_counts"] = summarize_vehicles(name, payload)
        else:
            raw_files[name] = payload

    metadata = {
        "city": city["label"],
        "data_provider": city["provider"],
        "collection_started_at": started.isoformat(),
        "collection_time": collected_at.isoformat(),
        "api_reported_gbfs_version": version,
        "version_source": version_note,
        "discovery_url": discovery_url,
        "total_discovered_feeds": len(feed_urls),
        "downloaded_feeds": sorted(n for n in feed_urls if n in payloads),
        "not_downloaded_feeds": {n: failures[n] for n in sorted(failures)},
        "http_requests_made": client.request_count,
        "feeds": {
            n: {"url": u, "downloaded": n in payloads,
                "last_updated": feed_last_updated(payloads.get(n)), "ttl": (payloads.get(n) or {}).get("ttl"),
                "version": (payloads.get(n) or {}).get("version"), "failure_reason": failures.get(n)}
            for n, u in feed_urls.items()
        },
        "settings": {"REQUEST_TIMEOUT": settings.timeout, "MAX_RETRIES": settings.max_retries,
                     "BACKOFF_FACTOR": settings.backoff, "MIN_REQUEST_INTERVAL": settings.min_interval},
    }
    raw_files["feed_metadata"] = metadata

    latest_dir = out / "raw_data" / city["folder"]
    history_dir = latest_dir / "historical" / stamp
    for name, payload in raw_files.items():
        write_json(latest_dir / f"{name}.json", payload)
        write_json(history_dir / f"{name}.json", payload)

    urls = {"discovery": discovery_url, **feed_urls}
    rows = build_station_rows(city, payloads["station_information"], payloads["station_status"],
                              collected_at.isoformat(), version, urls)
    write_csv(out / f"{city_key}_stations.csv", rows)
    write_csv(out / "historical_data" / f"{city_key}_{stamp}.csv", rows)

    summary = {
        "city": city["label"], "collected_at": collected_at.isoformat(), "stations": len(rows),
        "feeds_discovered": len(feed_urls), "feeds_downloaded": len(metadata["downloaded_feeds"]),
        "feeds_failed": len(failures),
        "stations_without_status": sum(1 for r in rows if r["bikes_available"] is None),
        "missing_capacity": sum(1 for r in rows if r["capacity"] is None),
        "missing_coordinates": sum(1 for r in rows if r["latitude"] is None or r["longitude"] is None),
    }
    log.info("Collection finished: %s", json.dumps(summary))
    return summary


def run(cities: list[str], out: Path, interval_minutes: float = 0, runs: int = 1) -> list[dict]:
    """Collect once, or repeatedly on a fixed interval (simple built-in scheduler)."""
    results = []
    for run_number in range(1, runs + 1):
        for key in cities:
            try:
                results.append(ingest_city(key, out))
            except Exception as error:  # one city failing must not stop the others
                logging.getLogger(f"ingest.{key}").error("Run failed: %s", error)
                results.append({"city": CITIES[key]["label"], "error": str(error)})
        if run_number < runs and interval_minutes > 0:
            time.sleep(interval_minutes * 60)
    return results


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Collect GBFS bike-share data for New York, Paris and Barcelona")
    parser.add_argument("--city", choices=["all", *CITIES], default="all")
    parser.add_argument("--output", type=Path, default=Path(os.getenv("GBFS_OUTPUT_DIR", "stage1_output")))
    parser.add_argument("--interval-minutes", type=float, default=0, help="minutes between runs (scheduled mode)")
    parser.add_argument("--runs", type=int, default=1, help="number of runs in scheduled mode")
    args = parser.parse_args(argv)
    cities = list(CITIES) if args.city == "all" else [args.city]
    results = run(cities, args.output, args.interval_minutes, args.runs)
    print(json.dumps(results, indent=2))
    return 1 if any("error" in r for r in results) else 0


if __name__ == "__main__":
    sys.exit(main())

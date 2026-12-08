"""Student 2 ETL for the latest Student 1 GBFS ingestion package.

Reads the latest Student 1 CSV snapshots (or normalized_data/manifest when present),
audits paired raw GBFS JSON snapshots, enriches missing source fields only from
the matching raw snapshot, cleans/validates data,
and exports database-ready station/history tables.

Privacy: bike_id / vehicle_id are never copied to outputs or used as keys.
station_id is a persistent key scoped by city.
"""
from __future__ import annotations

import argparse
import json
import math
import re
import tempfile
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from zipfile import ZipFile

import pandas as pd

CITY_MAP = {
    "new_york": {"label": "New York", "folder": "New_York"},
    "barcelona": {"label": "Barcelona", "folder": "Barcelona"},
    "paris": {"label": "Paris", "folder": "Paris"},
}
REQUIRED_COLUMNS = [
    "city", "station_id", "name", "latitude", "longitude",
    "bikes_available", "docks_available", "last_reported", "collected_at",
    "info_last_updated", "status_last_updated",
]
OPTIONAL_COLUMNS = [
    "capacity", "info_ttl", "status_ttl", "gbfs_version", "source_provider",
    "discovery_url", "info_source_url", "status_source_url", "api_reported_gbfs_version",
    # Station status fields kept by the improved Stage 1 collector (v2). For older
    # CSVs they are filled from the matching raw station_status JSON when possible.
    "bikes_disabled", "docks_disabled", "is_installed", "is_renting", "is_returning",
]
STATUS_FLAG_COLUMNS = ["is_installed", "is_renting", "is_returning"]
STATUS_COUNT_COLUMNS = ["bikes_disabled", "docks_disabled"]
# Fields copied from the matching raw JSON snapshot when the CSV value is blank.
RAW_STATION_FIELDS = ["name", "latitude", "longitude", "capacity"] + STATUS_COUNT_COLUMNS + STATUS_FLAG_COLUMNS
# GBFS placeholder value seen in New York: last_reported = 86400 (1970-01-02).
LAST_REPORTED_PLACEHOLDER = "86400"
ALL_SOURCE_COLUMNS = REQUIRED_COLUMNS + OPTIONAL_COLUMNS
NUMERIC_COLUMNS = ["latitude", "longitude", "capacity", "bikes_available", "docks_available"]
TTL_COLUMNS = ["info_ttl", "status_ttl"]
EARLIEST_PLAUSIBLE = pd.Timestamp("2000-01-01T00:00:00Z")
UTC_NAT = pd.Timestamp("NaT", tz="UTC")
STALE_STATION_REPORT_HOURS = 24.0
FUTURE_TOLERANCE = pd.Timedelta(minutes=10)
RAW_SNAPSHOT_MATCH_TOLERANCE_SECONDS = 15.0


def _is_blank(value) -> bool:
    if value is None:
        return True
    try:
        if pd.isna(value):
            return True
    except (TypeError, ValueError):
        pass
    return str(value).strip().casefold() in {"", "none", "null", "nan", "nat"}


def _blank_mask(values: pd.Series) -> pd.Series:
    """Vectorized version of _is_blank for a whole column."""
    text = values.astype("string").str.strip().str.casefold()
    return (text.isna() | text.isin(["", "none", "null", "nan", "nat", "<na>"])).astype(bool)


def _gbfs_flag(value):
    """GBFS 1.x/2.x use 0/1, GBFS 3.0 uses true/false. Return 1, 0 or None."""
    if value is None:
        return None
    return 1 if value in (True, 1, "1", "true", "True") else 0


def parse_utc(value) -> pd.Timestamp | pd.NaT:
    """Parse GBFS Unix seconds or ISO-8601 timestamps to UTC; never guess ms."""
    if _is_blank(value):
        return UTC_NAT
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        try:
            return pd.to_datetime(float(value), unit="s", utc=True, errors="coerce")
        except (ValueError, TypeError, OverflowError):
            return UTC_NAT
    token = str(value).strip()
    if re.fullmatch(r"[+-]?\d+(?:\.\d+)?", token):
        try:
            return pd.to_datetime(float(token), unit="s", utc=True, errors="coerce")
        except (ValueError, TypeError, OverflowError):
            return UTC_NAT
    try:
        parsed = pd.to_datetime(token.replace("Z", "+00:00"), utc=True, errors="coerce")
        return UTC_NAT if pd.isna(parsed) else parsed
    except (ValueError, TypeError, OverflowError):
        return UTC_NAT


def parse_utc_series(values: pd.Series) -> pd.Series:
    """Vectorized parser for mixed GBFS Unix-second and ISO-8601 columns."""
    text = values.astype("string").str.strip()
    blank = text.isna() | text.eq("") | text.str.casefold().isin({"none", "null", "nan", "nat"})
    numeric = text.str.fullmatch(r"[+-]?\d+(?:\.\d+)?", na=False) & ~blank
    result = pd.Series(pd.NaT, index=values.index, dtype="datetime64[ns, UTC]")
    if numeric.any():
        numbers = pd.to_numeric(text.loc[numeric], errors="coerce")
        result.loc[numeric] = pd.to_datetime(numbers, unit="s", utc=True, errors="coerce")
    iso_mask = ~numeric & ~blank
    if iso_mask.any():
        iso_text = text.loc[iso_mask].str.replace("Z", "+00:00", regex=False)
        result.loc[iso_mask] = pd.to_datetime(iso_text, utc=True, errors="coerce", format="mixed")
    return result


def _iso(value) -> str | None:
    # Fast path for already-parsed Pandas/Python datetimes (used on full columns).
    if isinstance(value, pd.Timestamp):
        ts = value
    elif isinstance(value, datetime):
        ts = pd.Timestamp(value)
        if ts.tzinfo is None:
            ts = ts.tz_localize("UTC")
        else:
            ts = ts.tz_convert("UTC")
    else:
        ts = parse_utc(value)
    if pd.isna(ts):
        return None
    return ts.isoformat().replace("+00:00", "Z")


def _as_nonnegative_integer(value):
    if _is_blank(value):
        return pd.NA, False
    try:
        number = float(str(value).strip())
    except (TypeError, ValueError):
        return pd.NA, True
    if not math.isfinite(number) or number < 0 or not number.is_integer():
        return pd.NA, True
    return int(number), False


def _as_number(value):
    if _is_blank(value):
        return float("nan"), False
    try:
        number = float(str(value).strip())
    except (TypeError, ValueError):
        return float("nan"), True
    if not math.isfinite(number):
        return float("nan"), True
    return number, False


def _city_key_from_name(name: str) -> str | None:
    base = Path(name).name.casefold()
    for key in CITY_MAP:
        if base.startswith(key + "_") or base == key + "_stations.csv":
            return key
    return None


def _safe_extract(zip_path: Path, destination: Path) -> None:
    with ZipFile(zip_path) as archive:
        for member in archive.infolist():
            target = (destination / member.filename).resolve()
            if not str(target).startswith(str(destination.resolve()) + "/") and target != destination.resolve():
                raise ValueError(f"Unsafe path in input ZIP: {member.filename}")
        archive.extractall(destination)


def _looks_like_project_root(path: Path) -> bool:
    return (
        (path / "normalized_data").is_dir()
        or (path / "raw_data").is_dir()
        or (path / "historical_data").is_dir()
        or any(path.glob("*_stations.csv"))
    )


def _find_project_root(path: Path) -> Path:
    if _looks_like_project_root(path):
        return path
    manifests = list(path.rglob("normalization_manifest.json"))
    if manifests:
        return manifests[0].parent.parent
    candidates = [p for p in path.iterdir() if p.is_dir()] if path.is_dir() else []
    for candidate in candidates:
        if _looks_like_project_root(candidate):
            return candidate
    return path


def _selected_csv_files(project_root: Path) -> tuple[list[Path], dict]:
    normalized = project_root / "normalized_data"
    manifest_path = normalized / "normalization_manifest.json"
    manifest = {}
    if manifest_path.exists():
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        files = []
        for item in manifest.get("files", []):
            rel = item.get("output")
            if rel:
                candidate = project_root / rel
                if candidate.exists() and candidate.suffix.casefold() == ".csv":
                    files.append(candidate)
        if files:
            return sorted(set(files)), manifest
    if normalized.exists():
        files = sorted(normalized.rglob("*.csv"))
        if files:
            return files, manifest
    # Backward-compatible fallback for the previous 11-column student-1 archive.
    files = []
    for pattern in ("*_stations.csv", "historical_data/*.csv"):
        files.extend(project_root.glob(pattern))
    files = [p for p in files if p.is_file() and _city_key_from_name(p.name)]
    if not files:
        raise ValueError("No normalized station CSV files found. Expected normalized_data/ or *_stations.csv.")
    return sorted(set(files)), manifest


def _read_csv_snapshots(project_root: Path) -> tuple[pd.DataFrame, dict, dict]:
    files, manifest = _selected_csv_files(project_root)
    frames = []
    source_counts = {}
    source_column_union = []
    for file_path in files:
        rel = str(file_path.relative_to(project_root)).replace("\\", "/")
        city_key = _city_key_from_name(file_path.name)
        if city_key is None:
            continue
        frame = pd.read_csv(file_path, dtype="string", keep_default_na=False, encoding="utf-8-sig")
        for column in frame.columns:
            if column not in source_column_union:
                source_column_union.append(column)
        missing = set(REQUIRED_COLUMNS) - set(frame.columns)
        if missing:
            raise ValueError(f"{rel} missing required columns: {sorted(missing)}")
        for column in ALL_SOURCE_COLUMNS:
            if column not in frame.columns:
                frame[column] = ""
        frame = frame[ALL_SOURCE_COLUMNS].copy()
        frame["source_file"] = rel
        normalized_rel = "/" + rel.casefold() + "/"
        frame["source_type"] = "historical" if "/historical_data/" in normalized_rel else "latest"
        frame["expected_city"] = CITY_MAP[city_key]["label"]
        source_counts[rel] = int(len(frame))
        frames.append(frame)
    if not frames:
        raise ValueError("No recognized New York, Barcelona, or Paris CSV files found")
    if not manifest:
        manifest = {"standard_columns": source_column_union, "manifest_source": "inferred_from_source_csv_headers"}
    return pd.concat(frames, ignore_index=True), source_counts, manifest


def _load_json(path: Path) -> dict | None:
    try:
        value = json.loads(path.read_text(encoding="utf-8-sig"))
        return value if isinstance(value, dict) else None
    except (OSError, json.JSONDecodeError):
        return None


def _parse_folder_timestamp(name: str) -> pd.Timestamp | pd.NaT:
    match = re.search(r"(\d{8}_\d{6})", name)
    if not match:
        return pd.NaT
    try:
        return pd.Timestamp(datetime.strptime(match.group(1), "%Y%m%d_%H%M%S").replace(tzinfo=timezone.utc))
    except ValueError:
        return pd.NaT


def _feed_timestamp(feed: dict | None):
    if not isinstance(feed, dict):
        return None
    return feed.get("last_updated") if feed.get("last_updated") is not None else feed.get("lastUpdatedOther")


def _feed_age(collected_at, last_updated):
    collection_ts = parse_utc(collected_at)
    updated_ts = parse_utc(last_updated)
    if pd.isna(collection_ts) or pd.isna(updated_ts):
        return None
    return round((collection_ts - updated_ts).total_seconds(), 3)


def _ttl_value(value):
    result, invalid = _as_nonnegative_integer(value)
    return (None if pd.isna(result) else int(result)), invalid


def _localized_name(value, fallback=None):
    if isinstance(value, str):
        return value.strip() or fallback
    if isinstance(value, dict):
        return value.get("text") or fallback
    if isinstance(value, list):
        english = next((x.get("text") for x in value if isinstance(x, dict) and x.get("language") == "en" and x.get("text")), None)
        first = next((x.get("text") for x in value if isinstance(x, dict) and x.get("text")), None)
        return english or first or fallback
    return fallback


def _snapshot_file_map(folder: Path) -> dict[str, Path]:
    return {p.stem: p for p in folder.glob("*.json")}


def _discover_raw_snapshots(project_root: Path) -> list[dict]:
    candidates: list[dict] = []
    for city_key, cfg in CITY_MAP.items():
        city_root = project_root / "raw_data" / cfg["folder"]
        if not city_root.exists():
            continue
        folders = [city_root]
        for hist_root in [city_root / "historical", project_root / "historical_data" / cfg["folder"]]:
            if hist_root.exists():
                folders.extend(p for p in hist_root.iterdir() if p.is_dir())
        for folder in folders:
            file_map = _snapshot_file_map(folder)
            if "station_information" not in file_map or "station_status" not in file_map:
                continue
            metadata = _load_json(file_map.get("feed_metadata")) if file_map.get("feed_metadata") else {}
            collected = None
            if metadata:
                collected = (metadata.get("collection_completed_at") or metadata.get("collection_time")
                             or metadata.get("collection_started_at"))
            collected_ts = parse_utc(collected) if collected else _parse_folder_timestamp(folder.name)
            if pd.isna(collected_ts):
                # Current city root should have metadata; a timestamp-less folder is not guessed.
                continue
            candidates.append({
                "city_key": city_key,
                "city": cfg["label"],
                "collected_at_ts": collected_ts,
                "collected_at": _iso(collected_ts),
                "folder": folder,
                "files": file_map,
                "metadata": metadata or {},
                "snapshot_source": str(folder.relative_to(project_root)).replace("\\", "/"),
            })
        # Legacy flat historical JSON files named feed_YYYYMMDD_HHMMSS.json.
        hist_root = city_root / "historical"
        if hist_root.exists():
            grouped: dict[str, dict[str, Path]] = defaultdict(dict)
            for file_path in hist_root.glob("*.json"):
                match = re.match(r"(station_information|station_status|free_bike_status|vehicle_status|gbfs|feed_metadata)_(\d{8}_\d{6})\.json$", file_path.name)
                if match:
                    grouped[match.group(2)][match.group(1)] = file_path
            for stamp, files in grouped.items():
                if "station_information" not in files or "station_status" not in files:
                    continue
                collected_ts = _parse_folder_timestamp(stamp)
                candidates.append({
                    "city_key": city_key, "city": cfg["label"],
                    "collected_at_ts": collected_ts, "collected_at": _iso(collected_ts),
                    "folder": hist_root, "files": files, "metadata": {},
                    "snapshot_source": str(hist_root.relative_to(project_root)).replace("\\", "/") + f"/{stamp}",
                })
    # The archive may contain the same JSON snapshot in raw_data/ and historical_data/.
    # Keep the most complete copy, preferring one with feed metadata.
    chosen = {}
    for item in candidates:
        key = (item["city_key"], item["collected_at_ts"].floor("s"))
        score = (len(item["files"]), bool(item["metadata"]))
        if key not in chosen or score > chosen[key][0]:
            chosen[key] = (score, item)
    return sorted((v[1] for v in chosen.values()), key=lambda x: (x["city"], x["collected_at_ts"]))


def _snapshot_audit(snapshot: dict) -> tuple[dict, dict, list[dict], dict]:
    files = snapshot["files"]
    info = _load_json(files["station_information"])
    status = _load_json(files["station_status"])
    if not info or not status:
        return {}, {}, [], {"city": snapshot["city"], "collected_at": snapshot["collected_at"],
                            "raw_snapshot_source": snapshot["snapshot_source"], "parse_error": True}
    info_records = (info.get("data") or {}).get("stations") or []
    status_records = (status.get("data") or {}).get("stations") or []
    if not isinstance(info_records, list): info_records = []
    if not isinstance(status_records, list): status_records = []
    # Flatten nested GBFS station records for QA; localized names are normalized separately.
    info_df = pd.json_normalize(info_records) if info_records else pd.DataFrame(columns=["station_id"])
    status_df = pd.json_normalize(status_records) if status_records else pd.DataFrame(columns=["station_id"])

    def ids(frame):
        if "station_id" not in frame:
            return []
        return [str(x).strip() for x in frame["station_id"].tolist() if not _is_blank(x)]

    info_ids, status_ids = ids(info_df), ids(status_df)
    info_set, status_set = set(info_ids), set(status_ids)
    missing_info_ids = len(info_records) - len(info_ids)
    missing_status_ids = len(status_records) - len(status_ids)
    duplicates_info = len(info_ids) - len(info_set)
    duplicates_status = len(status_ids) - len(status_set)
    unmatched_info = sorted(info_set - status_set)
    orphan_status = sorted(status_set - info_set)
    detail_rows = []
    for sid in unmatched_info:
        detail_rows.append({"city": snapshot["city"], "collected_at": snapshot["collected_at"],
                            "station_id": sid, "reason": "station_information_without_station_status"})
    for sid in orphan_status:
        detail_rows.append({"city": snapshot["city"], "collected_at": snapshot["collected_at"],
                            "station_id": sid, "reason": "station_status_without_station_information"})

    station_map = {}
    for record in info_records:
        if not isinstance(record, dict) or _is_blank(record.get("station_id")):
            continue
        sid = str(record["station_id"]).strip()
        lat = record.get("lat", record.get("latitude"))
        lon = record.get("lon", record.get("longitude"))
        station_map.setdefault(sid, {
            "name": _localized_name(record.get("name"), record.get("address")),
            "latitude": lat,
            "longitude": lon,
            "capacity": record.get("capacity"),
        })

    # Station status fields (installed / renting / disabled counts) by station_id.
    for record in status_records:
        if not isinstance(record, dict) or _is_blank(record.get("station_id")):
            continue
        entry = station_map.setdefault(str(record["station_id"]).strip(), {})
        entry.update({
            "bikes_disabled": record.get("num_bikes_disabled", record.get("num_vehicles_disabled")),
            "docks_disabled": record.get("num_docks_disabled"),
            "is_installed": _gbfs_flag(record.get("is_installed")),
            "is_renting": _gbfs_flag(record.get("is_renting")),
            "is_returning": _gbfs_flag(record.get("is_returning")),
        })

    metadata = snapshot.get("metadata") or {}
    feeds_meta = metadata.get("feeds") or {}
    info_feed_meta = feeds_meta.get("station_information") or {}
    status_feed_meta = feeds_meta.get("station_status") or {}
    info_updated = _feed_timestamp(info)
    status_updated = _feed_timestamp(status)
    if _is_blank(info_updated):
        info_updated = info_feed_meta.get("last_updated")
    if _is_blank(status_updated):
        status_updated = status_feed_meta.get("last_updated")
    info_ttl_raw = info.get("ttl") if not _is_blank(info.get("ttl")) else info_feed_meta.get("ttl")
    status_ttl_raw = status.get("ttl") if not _is_blank(status.get("ttl")) else status_feed_meta.get("ttl")
    info_ttl, info_ttl_invalid = _ttl_value(info_ttl_raw)
    status_ttl, status_ttl_invalid = _ttl_value(status_ttl_raw)
    info_age = _feed_age(snapshot["collected_at"], info_updated)
    status_age = _feed_age(snapshot["collected_at"], status_updated)
    info_version = info.get("version")
    status_version = status.get("version")
    reported_versions = [str(v) for v in (info_version, status_version) if not _is_blank(v)]
    reported_version = reported_versions[0] if reported_versions else None
    metadata_version = metadata.get("api_reported_gbfs_version")
    if _is_blank(metadata_version):
        metadata_version = next((v.get("version") for v in feeds_meta.values()
                                 if isinstance(v, dict) and not _is_blank(v.get("version"))), None)
    manual_version = metadata.get("documented_gbfs_version")
    version_source = metadata.get("version_source")
    if not _is_blank(reported_version):
        version_evidence = "reported_in_station_feed"
    elif not _is_blank(metadata_version):
        reported_version = str(metadata_version)
        version_evidence = "reported_in_feed_metadata"
    elif not _is_blank(manual_version):
        version_evidence = "manual_unverified: " + str(version_source or "official reference pending")
    else:
        version_evidence = "not_reported_by_source"

    raw_vehicle_feed_name = next((n for n in ("free_bike_status", "vehicle_status") if n in files), None)
    safe_summary_path = files.get("free_vehicle_type_counts")
    vehicle_rows = []
    vehicle_summary = {"feed_present": raw_vehicle_feed_name is not None or safe_summary_path is not None,
                       "feed_name": raw_vehicle_feed_name, "total_vehicle_records_observed": 0,
                       "available_vehicle_count": 0}
    if safe_summary_path is not None:
        # New collector versions intentionally save only this privacy-safe aggregate,
        # not the raw feed containing rotating vehicle identifiers.
        safe_summary = _load_json(safe_summary_path) or {}
        raw_vehicle_feed_name = safe_summary.get("feed_name") or raw_vehicle_feed_name or "aggregated_vehicle_status"
        vehicle_summary["feed_name"] = raw_vehicle_feed_name
        vehicle_summary["total_vehicle_records_observed"] = int(safe_summary.get("total_vehicle_records_observed") or 0)
        vehicle_summary["available_vehicle_count"] = int(safe_summary.get("available_vehicle_count") or 0)
        counts = safe_summary.get("counts_by_vehicle_type_id") or {}
        vehicle_summary["last_updated"] = safe_summary.get("last_updated")
        vehicle_summary["ttl_seconds"], _ = _ttl_value(safe_summary.get("ttl"))
        vehicle_age = _feed_age(snapshot["collected_at"], vehicle_summary["last_updated"])
        vehicle_summary["feed_age_seconds"] = vehicle_age
        vehicle_summary["feed_stale_by_ttl"] = (
            vehicle_age > vehicle_summary["ttl_seconds"]
            if vehicle_age is not None and vehicle_age >= 0 and vehicle_summary["ttl_seconds"] is not None else None
        )
        for type_id, count in sorted(counts.items()):
            vehicle_rows.append({
                "city": snapshot["city"], "collected_at": snapshot["collected_at"],
                "feed_name": raw_vehicle_feed_name, "vehicle_type_id": str(type_id),
                "available_vehicle_count": int(count),
                "total_vehicle_records_observed": vehicle_summary["total_vehicle_records_observed"],
                "last_updated": _iso(vehicle_summary["last_updated"]),
                "ttl_seconds": vehicle_summary["ttl_seconds"], "feed_age_seconds": vehicle_age,
                "feed_stale_by_ttl": vehicle_summary["feed_stale_by_ttl"],
                "source_file": snapshot["snapshot_source"],
            })
        if not counts:
            vehicle_rows.append({
                "city": snapshot["city"], "collected_at": snapshot["collected_at"],
                "feed_name": raw_vehicle_feed_name, "vehicle_type_id": "__no_available_vehicle__",
                "available_vehicle_count": 0,
                "total_vehicle_records_observed": vehicle_summary["total_vehicle_records_observed"],
                "last_updated": _iso(vehicle_summary["last_updated"]),
                "ttl_seconds": vehicle_summary["ttl_seconds"], "feed_age_seconds": vehicle_age,
                "feed_stale_by_ttl": vehicle_summary["feed_stale_by_ttl"],
                "source_file": snapshot["snapshot_source"],
            })
    elif raw_vehicle_feed_name:
        vehicle_payload = _load_json(files[raw_vehicle_feed_name]) or {}
        vehicle_data = vehicle_payload.get("data") or {}
        records = vehicle_data.get("bikes") if raw_vehicle_feed_name == "free_bike_status" else vehicle_data.get("vehicles")
        if records is None:
            records = vehicle_data.get("vehicles", vehicle_data.get("bikes", []))
        if not isinstance(records, list): records = []
        counts = Counter()
        available = 0
        for vehicle in records:
            if not isinstance(vehicle, dict):
                continue
            vehicle_summary["total_vehicle_records_observed"] += 1
            if vehicle.get("is_reserved") is True or vehicle.get("is_disabled") is True:
                continue
            available += 1
            # Deliberately do not access bike_id / vehicle_id. Only retain type-level counts.
            type_id = str(vehicle.get("vehicle_type_id") or "unspecified")
            counts[type_id] += 1
        vehicle_summary["available_vehicle_count"] = available
        vehicle_summary["counts_by_vehicle_type_id"] = dict(counts)
        vehicle_summary["last_updated"] = _feed_timestamp(vehicle_payload)
        vehicle_summary["ttl_seconds"], _ = _ttl_value(vehicle_payload.get("ttl"))
        vehicle_summary["version"] = vehicle_payload.get("version")
        vehicle_age = _feed_age(snapshot["collected_at"], vehicle_summary["last_updated"])
        vehicle_summary["feed_age_seconds"] = vehicle_age
        vehicle_summary["feed_stale_by_ttl"] = (
            vehicle_age > vehicle_summary["ttl_seconds"]
            if vehicle_age is not None and vehicle_age >= 0 and vehicle_summary["ttl_seconds"] is not None else None
        )
        for type_id, count in sorted(counts.items()):
            vehicle_rows.append({
                "city": snapshot["city"], "collected_at": snapshot["collected_at"],
                "feed_name": raw_vehicle_feed_name, "vehicle_type_id": type_id,
                "available_vehicle_count": count,
                "total_vehicle_records_observed": vehicle_summary["total_vehicle_records_observed"],
                "last_updated": _iso(vehicle_summary["last_updated"]),
                "ttl_seconds": vehicle_summary["ttl_seconds"], "feed_age_seconds": vehicle_age,
                "feed_stale_by_ttl": vehicle_summary["feed_stale_by_ttl"],
                "source_file": snapshot["snapshot_source"],
            })
        if not counts:
            vehicle_rows.append({
                "city": snapshot["city"], "collected_at": snapshot["collected_at"],
                "feed_name": raw_vehicle_feed_name, "vehicle_type_id": "__no_available_vehicle__",
                "available_vehicle_count": 0,
                "total_vehicle_records_observed": vehicle_summary["total_vehicle_records_observed"],
                "last_updated": _iso(vehicle_summary["last_updated"]),
                "ttl_seconds": vehicle_summary["ttl_seconds"], "feed_age_seconds": vehicle_age,
                "feed_stale_by_ttl": vehicle_summary["feed_stale_by_ttl"],
                "source_file": snapshot["snapshot_source"],
            })

    audit = {
        "city": snapshot["city"], "collected_at": snapshot["collected_at"],
        "raw_snapshot_source": snapshot["snapshot_source"],
        "station_information_records": len(info_records),
        "station_status_records": len(status_records),
        "distinct_information_station_ids": len(info_set),
        "distinct_status_station_ids": len(status_set),
        "missing_information_station_ids": missing_info_ids,
        "missing_status_station_ids": missing_status_ids,
        "duplicate_information_station_ids": duplicates_info,
        "duplicate_status_station_ids": duplicates_status,
        "unmatched_information_records": len(unmatched_info),
        "orphan_status_records": len(orphan_status),
        "missing_coordinates_in_information": int(sum(
            1 for x in info_records if isinstance(x, dict)
            and (_is_blank(x.get("lat", x.get("latitude"))) or _is_blank(x.get("lon", x.get("longitude"))))
        )),
        "info_last_updated": _iso(info_updated), "info_ttl_seconds": info_ttl,
        "info_feed_age_seconds": info_age,
        "info_feed_stale_by_ttl": info_age > info_ttl if info_age is not None and info_age >= 0 and info_ttl is not None else None,
        "info_timestamp_ahead_of_collection": info_age < 0 if info_age is not None else None,
        "status_last_updated": _iso(status_updated), "status_ttl_seconds": status_ttl,
        "status_feed_age_seconds": status_age,
        "status_feed_stale_by_ttl": status_age > status_ttl if status_age is not None and status_age >= 0 and status_ttl is not None else None,
        "status_timestamp_ahead_of_collection": status_age < 0 if status_age is not None else None,
        "gbfs_version_reported": reported_version,
        "gbfs_version_evidence": version_evidence,
        "vehicle_feed_present": raw_vehicle_feed_name is not None,
        "vehicle_feed_name": raw_vehicle_feed_name,
        "vehicle_records_observed": vehicle_summary["total_vehicle_records_observed"],
        "available_vehicle_count": vehicle_summary["available_vehicle_count"],
        "vehicle_ids_persisted": False,
    }
    enrichment = {"station_map": station_map, "info_last_updated": info_updated,
                  "status_last_updated": status_updated, "info_ttl": info_ttl,
                  "status_ttl": status_ttl, "gbfs_version": reported_version,
                  "gbfs_version_evidence": version_evidence,
                  "metadata": metadata, "info_payload": info, "status_payload": status}
    return enrichment, audit, detail_rows, {"summary": vehicle_summary, "rows": vehicle_rows}


def _load_raw_snapshots(project_root: Path) -> tuple[list[dict], list[dict], list[dict], dict]:
    snapshots = _discover_raw_snapshots(project_root)
    audits, unmatched_rows, vehicle_rows = [], [], []
    for snapshot in snapshots:
        enrichment, audit, details, vehicle = _snapshot_audit(snapshot)
        audits.append(audit)
        unmatched_rows.extend(details)
        vehicle_rows.extend(vehicle["rows"])
        snapshot["enrichment"] = enrichment
        snapshot["audit"] = audit
        snapshot["vehicle_summary"] = vehicle["summary"]
    summary = {
        "raw_json_snapshots_audited": len(snapshots),
        "raw_json_snapshots_by_city": dict(Counter(x["city"] for x in snapshots)),
    }
    return snapshots, audits, unmatched_rows, {"summary": summary, "vehicle_rows": vehicle_rows}


def _fill_blanks(df: pd.DataFrame, index: pd.Index, field: str, values) -> int:
    """Fill blank cells of df[field] (rows in index) from values. Returns rows filled."""
    current = df.loc[index, field]
    if isinstance(values, pd.Series):
        candidate = values.reindex(index)
        fill = _blank_mask(current) & ~_blank_mask(candidate)
        if fill.any():
            df.loc[fill[fill].index, field] = candidate[fill].map(str)
    else:
        if _is_blank(values):
            return 0
        fill = _blank_mask(current)
        if fill.any():
            df.loc[fill[fill].index, field] = str(values)
    return int(fill.sum())


def _enrich_from_raw(df: pd.DataFrame, snapshots: list[dict]) -> tuple[pd.DataFrame, dict, list[dict]]:
    """Fill blank CSV fields from the raw JSON snapshot taken at the same time.

    Works one snapshot at a time (24 groups) with whole-column operations: each
    snapshot's stations become a small table that is matched to the CSV rows by
    station_id with Series.map (a join), so there is no row-by-row Python loop.
    """
    df = df.copy()
    df["raw_snapshot_matched"] = False
    df["raw_snapshot_source"] = ""
    df["gbfs_version_evidence"] = "not_reported_by_source"
    enrich_counts = Counter()
    match_rows = []
    by_city = defaultdict(list)
    for snap in snapshots:
        by_city[snap["city"]].append(snap)
    for (city, collected_text), indexes in df.groupby(["city", "collected_at"], dropna=False).groups.items():
        if _is_blank(city) or _is_blank(collected_text):
            continue
        target_ts = parse_utc(collected_text)
        candidates = by_city.get(str(city), [])
        if pd.isna(target_ts) or not candidates:
            continue
        match = min(candidates, key=lambda x: abs((x["collected_at_ts"] - target_ts).total_seconds()))
        diff = abs((match["collected_at_ts"] - target_ts).total_seconds())
        if diff > RAW_SNAPSHOT_MATCH_TOLERANCE_SECONDS:
            continue
        idx = pd.Index(indexes)
        enrichment = match.get("enrichment", {})
        metadata = enrichment.get("metadata", {})
        df.loc[idx, "raw_snapshot_matched"] = True
        df.loc[idx, "raw_snapshot_source"] = match["snapshot_source"]
        enrich_counts["rows_matched_to_raw_json"] += len(idx)

        # 1) Station-level fields: join CSV rows to the raw station table on station_id.
        raw_stations = pd.DataFrame.from_dict(enrichment.get("station_map", {}), orient="index", dtype=object)
        station_ids = df.loc[idx, "station_id"].astype("string").str.strip()
        for field in RAW_STATION_FIELDS:
            if field in raw_stations:
                filled = _fill_blanks(df, idx, field, station_ids.map(raw_stations[field]))
                if filled:
                    enrich_counts[f"{field}_filled_from_raw_json"] += filled

        # 2) Snapshot-level fields: one value for the whole snapshot.
        for field, raw_key in (("info_last_updated", "info_last_updated"),
                               ("status_last_updated", "status_last_updated"),
                               ("info_ttl", "info_ttl"), ("status_ttl", "status_ttl"),
                               ("gbfs_version", "gbfs_version")):
            filled = _fill_blanks(df, idx, field, enrichment.get(raw_key))
            if filled:
                enrich_counts[f"{field}_filled_from_raw_json"] += filled

        # 3) Where the GBFS version comes from (provenance).
        evidence = enrichment.get("gbfs_version_evidence", "not_reported_by_source")
        has_version = ~_blank_mask(df.loc[idx, "gbfs_version"])
        from_source = has_version & (evidence != "not_reported_by_source")
        df.loc[from_source[from_source].index, "gbfs_version_evidence"] = evidence
        rest = ~from_source
        if not _is_blank(metadata.get("documented_gbfs_version")):
            note = "manual_unverified: " + str(metadata.get("version_source") or "official reference pending")
            df.loc[rest[rest].index, "gbfs_version_evidence"] = note
        else:
            csv_only = rest & has_version
            df.loc[csv_only[csv_only].index, "gbfs_version_evidence"] = \
                "present_in_normalized_csv; raw feed did not report version"

        # 4) Provenance URLs from feed_metadata.json, only where blank.
        feeds_meta = metadata.get("feeds") or {}
        for field, value in (("source_provider", metadata.get("source_provider")),
                             ("discovery_url", metadata.get("discovery_url")),
                             ("info_source_url", (feeds_meta.get("station_information") or {}).get("url")),
                             ("status_source_url", (feeds_meta.get("station_status") or {}).get("url"))):
            filled = _fill_blanks(df, idx, field, value)
            if filled:
                enrich_counts[f"{field}_filled_from_feed_metadata"] += filled
        match_rows.append({
            "city": city, "csv_collected_at": _iso(target_ts),
            "raw_collected_at": match["collected_at"], "difference_seconds": round(diff, 3),
            "raw_snapshot_source": match["snapshot_source"], "rows_matched": len(idx),
        })
    return df, dict(enrich_counts), match_rows


def _clean_frame(df: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, pd.DataFrame, dict]:
    df = df.copy()
    raw_rows = len(df)
    for col in ALL_SOURCE_COLUMNS:
        if col not in df:
            df[col] = ""
    for col in ["city", "station_id", "name", "source_provider", "gbfs_version", "api_reported_gbfs_version", "discovery_url", "info_source_url", "status_source_url"]:
        df[col] = df[col].astype("string").str.strip()
    df["city_mismatch"] = df["city"].str.casefold().ne(df["expected_city"].astype("string").str.casefold()).fillna(True)
    df["empty_name"] = df["name"].eq("").fillna(True)
    df.loc[df["empty_name"], "name"] = pd.NA

    # Numeric validation: invalid measures become NULL, never fabricated zero.
    numeric_invalid_counts = {}
    for col in NUMERIC_COLUMNS:
        parsed = df[col].map(_as_number)
        df[col] = [x[0] for x in parsed]
        df[f"invalid_{col}"] = [x[1] for x in parsed]
        numeric_invalid_counts[col] = int(df[f"invalid_{col}"].sum())
    df["invalid_latitude"] = df["latitude"].isna() | ~df["latitude"].between(-90, 90)
    df["invalid_longitude"] = df["longitude"].isna() | ~df["longitude"].between(-180, 180)
    df["invalid_coordinates"] = df["invalid_latitude"] | df["invalid_longitude"]
    df.loc[df["invalid_latitude"], "latitude"] = float("nan")
    df.loc[df["invalid_longitude"], "longitude"] = float("nan")
    for col in ["capacity", "bikes_available", "docks_available"]:
        converted = df[col].map(lambda x: _as_nonnegative_integer(x) if not pd.isna(x) else (pd.NA, False))
        df[col] = pd.array([x[0] for x in converted], dtype="Int64")
        df[f"invalid_{col}"] = [x[1] for x in converted]
    # Station status flags (0/1) and disabled counts; missing stays NULL.
    for col in STATUS_FLAG_COLUMNS + STATUS_COUNT_COLUMNS:
        converted = df[col].map(lambda x: _as_nonnegative_integer(x) if not pd.isna(x) else (pd.NA, False))
        df[col] = pd.array([x[0] for x in converted], dtype="Int64")
    # Diagnosis of last_reported = 86400 (1970-01-02): check the station's own status.
    df["last_reported_placeholder_86400"] = df["last_reported"].astype("string").str.strip().eq(LAST_REPORTED_PLACEHOLDER).fillna(False)
    df["station_not_installed"] = df["is_installed"].eq(0).astype("boolean")
    df["inactive_station_placeholder_timestamp"] = (
        df["last_reported_placeholder_86400"] & df["is_installed"].eq(0).fillna(False)
    )
    # Capacity check: available bikes + available docks must not be more than the
    # station capacity. Capacity is the latest known value for the station (the same
    # value stored in stations_clean). Rows are flagged, never deleted.
    with_capacity = df.loc[df["capacity"].notna()].copy()
    with_capacity["_order"] = parse_utc_series(with_capacity["collected_at"])
    capacity_map = (with_capacity.sort_values("_order", kind="stable")
                    .groupby(["city", "station_id"])["capacity"].last())
    keys = pd.MultiIndex.from_frame(df[["city", "station_id"]].astype(object))
    df["station_capacity"] = pd.array(capacity_map.reindex(keys).to_numpy(), dtype="Int64")
    total = df["bikes_available"] + df["docks_available"]
    df["capacity_exceeded"] = (total > df["station_capacity"]).astype("boolean")
    df["capacity_excess"] = (total - df["station_capacity"]).where(df["capacity_exceeded"].fillna(False))

    # Parse all timestamps; 86400 (1970) is a known invalid last_reported sentinel.
    time_fields = ["collected_at", "last_reported", "info_last_updated", "status_last_updated"]
    for col in time_fields:
        df[col + "_ts"] = parse_utc_series(df[col])
    df["invalid_collected_at"] = df["collected_at_ts"].isna()
    df["invalid_last_reported"] = (
        df["last_reported_ts"].notna()
        & ((df["last_reported_ts"] < EARLIEST_PLAUSIBLE)
           | (df["collected_at_ts"].notna() & (df["last_reported_ts"] > df["collected_at_ts"] + FUTURE_TOLERANCE)))
    ).fillna(False)
    df.loc[df["invalid_last_reported"], "last_reported_ts"] = pd.NaT
    for col in ["info_last_updated", "status_last_updated"]:
        ts_col = col + "_ts"
        invalid = (
            df[ts_col].notna()
            & ((df[ts_col] < EARLIEST_PLAUSIBLE)
               | (df["collected_at_ts"].notna() & (df[ts_col] > df["collected_at_ts"] + FUTURE_TOLERANCE)))
        ).fillna(False)
        df["invalid_" + col] = invalid
        df.loc[invalid, ts_col] = pd.NaT
    ttl_invalid_counts = {}
    for col in TTL_COLUMNS:
        parsed = df[col].map(_ttl_value)
        df[col + "_seconds"] = pd.array([x[0] for x in parsed], dtype="Int64")
        df["invalid_" + col] = [x[1] for x in parsed]
        ttl_invalid_counts[col] = int(df["invalid_" + col].sum())
    # Keep timestamps as ISO-8601 UTC strings. Missing upstream times stay NULL.
    for col in time_fields:
        df[col] = df[col + "_ts"].map(_iso).astype("string")
    df["last_reported_age_hours"] = (
        (df["collected_at_ts"] - df["last_reported_ts"]).dt.total_seconds() / 3600
    ).round(3)
    stale_station = (df["last_reported_age_hours"] > STALE_STATION_REPORT_HOURS).mask(df["last_reported_age_hours"].isna(), pd.NA)
    future_station = (df["last_reported_age_hours"] < 0).mask(df["last_reported_age_hours"].isna(), pd.NA)
    df["last_reported_stale_over_24h"] = stale_station.astype("boolean")
    df["last_reported_future_vs_collection"] = future_station.astype("boolean")

    for feed in ["info", "status"]:
        updated_col = "info_last_updated_ts" if feed == "info" else "status_last_updated_ts"
        ttl_col = feed + "_ttl_seconds"
        age_col = feed + "_feed_age_seconds"
        stale_col = feed + "_feed_stale_by_ttl"
        ahead_col = feed + "_feed_timestamp_ahead_of_collection"
        df[age_col] = (df["collected_at_ts"] - df[updated_col]).dt.total_seconds().round(3)
        has_inputs = (
            df["collected_at_ts"].notna()
            & df[updated_col].notna()
            & df[ttl_col].notna()
            & df[age_col].ge(0)
        )
        # A future feed timestamp indicates a collection-clock/order issue, not a fresh feed.
        # Keep freshness unknown until a non-negative age can be established.
        df[stale_col] = pd.Series(pd.NA, index=df.index, dtype="boolean")
        df.loc[has_inputs, stale_col] = df.loc[has_inputs, age_col] > df.loc[has_inputs, ttl_col].astype(float)
        df[ahead_col] = (df[age_col] < 0).mask(df[age_col].isna(), pd.NA).astype("boolean")

    df["status_missing"] = df["bikes_available"].isna() & df["docks_available"].isna()
    df["raw_snapshot_matched"] = df.get("raw_snapshot_matched", False)
    df["raw_snapshot_matched"] = df["raw_snapshot_matched"].fillna(False).astype(bool)
    df["gbfs_version_evidence"] = df.get("gbfs_version_evidence", "not_reported_by_source").fillna("not_reported_by_source")
    if "api_reported_gbfs_version" in df:
        api_version = df["api_reported_gbfs_version"].astype("string").str.strip()
        fill_api_version = (df["gbfs_version"].isna() | df["gbfs_version"].eq("") ) & api_version.notna() & api_version.ne("")
        df.loc[fill_api_version, "gbfs_version"] = api_version.loc[fill_api_version]
        df.loc[fill_api_version, "gbfs_version_evidence"] = "reported_in_csv_api_metadata"

    flags = [
        "city_mismatch", "empty_name", "invalid_latitude", "invalid_longitude", "invalid_capacity",
        "invalid_bikes_available", "invalid_docks_available", "invalid_collected_at",
        "invalid_last_reported", "invalid_info_last_updated", "invalid_status_last_updated",
        "invalid_info_ttl", "invalid_status_ttl", "status_missing", "last_reported_stale_over_24h",
        "last_reported_future_vs_collection", "info_feed_stale_by_ttl", "status_feed_stale_by_ttl",
        "info_feed_timestamp_ahead_of_collection", "status_feed_timestamp_ahead_of_collection",
        "capacity_exceeded", "station_not_installed", "inactive_station_placeholder_timestamp",
    ]
    df["issue_flags"] = ""
    for flag in flags:
        if flag not in df:
            continue
        mask = df[flag].fillna(False).astype(bool)
        df.loc[mask, "issue_flags"] += flag + ";"
    # Only reject missing/invalid natural keys or city mismatch; retain bad measurements with NULLs.
    df["empty_city"] = df["city"].isna() | df["city"].eq("")
    df["empty_station_id"] = df["station_id"].isna() | df["station_id"].eq("")
    reject_mask = df["empty_city"] | df["empty_station_id"] | df["city_mismatch"] | df["invalid_collected_at"]
    rejected = df.loc[reject_mask].copy()
    valid = df.loc[~reject_mask].copy()

    # Resolve duplicate copies only at the same (city, station_id, collected_at).
    # Historical observations at different times are retained.
    business_cols = [c for c in ALL_SOURCE_COLUMNS if c in valid.columns]
    duplicate_candidates = valid.loc[valid.duplicated(subset=["city", "station_id", "collected_at"], keep=False)]
    conflict_counts = []
    if len(duplicate_candidates):
        variants = duplicate_candidates.drop_duplicates(subset=["city", "station_id", "collected_at"] + business_cols)
        variant_counts = variants.groupby(["city", "station_id", "collected_at"], dropna=False).size()
        conflict_keys = variant_counts[variant_counts > 1].reset_index(name="conflicting_versions")
        if len(conflict_keys):
            duplicate_sizes = duplicate_candidates.groupby(["city", "station_id", "collected_at"], dropna=False).size().reset_index(name="duplicate_rows")
            conflict_keys = conflict_keys.merge(duplicate_sizes, on=["city", "station_id", "collected_at"], how="left")
            conflict_counts = conflict_keys.to_dict(orient="records")
    valid["_completeness"] = valid[ALL_SOURCE_COLUMNS].replace("", pd.NA).notna().sum(axis=1)
    valid["_source_priority"] = valid["source_type"].map({"historical": 0, "latest": 1}).fillna(0)
    valid = valid.sort_values(["_completeness", "_source_priority", "source_file"], kind="stable")
    duplicate_mask = valid.duplicated(subset=["city", "station_id", "collected_at"], keep="last")
    duplicates = valid.loc[duplicate_mask].copy()
    selected = valid.loc[~duplicate_mask].copy()
    selected = selected.drop(columns=["_completeness", "_source_priority"])
    # Recalculate the per-snapshot freshness table after duplicate resolution.
    freshness_cols = [
        "city", "collected_at", "info_last_updated", "info_ttl_seconds", "info_feed_age_seconds",
        "info_feed_stale_by_ttl", "info_feed_timestamp_ahead_of_collection", "status_last_updated",
        "status_ttl_seconds", "status_feed_age_seconds", "status_feed_stale_by_ttl",
        "status_feed_timestamp_ahead_of_collection", "gbfs_version", "gbfs_version_evidence",
        "source_provider", "discovery_url", "info_source_url", "status_source_url", "raw_snapshot_matched",
    ]
    freshness_rows = []
    for (city, collected_at), group in selected.groupby(["city", "collected_at"], dropna=False):
        row = {col: None for col in freshness_cols}
        row["city"], row["collected_at"] = city, collected_at
        for col in freshness_cols[2:]:
            if col in group:
                vals = group[col].dropna()
                if len(vals): row[col] = vals.iloc[0]
        row["source_files"] = ";".join(sorted(group["source_file"].dropna().astype(str).unique()))
        freshness_rows.append(row)
    freshness_history = pd.DataFrame(freshness_rows)
    # Station dimension: latest metadata per city-scoped persistent station_id.
    selected = selected.sort_values("collected_at_ts", kind="stable")
    current_times = selected.groupby("city")["collected_at"].max().to_dict()
    # One groupby instead of a Python loop per station: last() keeps the newest
    # non-missing value of each field; tail(1) gives the newest row for provenance.
    keys = ["city", "station_id"]
    ordered = selected.copy()
    ordered["name"] = ordered["name"].mask(_blank_mask(ordered["name"]))
    grouped = ordered.groupby(keys, sort=True)
    stations = grouped[["name", "latitude", "longitude", "capacity"]].last()
    newest = grouped.tail(1).set_index(keys)
    stations["invalid_coordinates"] = stations["latitude"].isna() | stations["longitude"].isna()
    stations["metadata_collected_at"] = newest["collected_at"]
    stations["capacity_source_collected_at"] = (
        ordered.loc[ordered["capacity"].notna()].groupby(keys)["collected_at"].last()
    )
    for col in ["source_provider", "gbfs_version", "gbfs_version_evidence",
                "discovery_url", "info_source_url", "status_source_url"]:
        stations[col] = newest[col]
    stations = stations.reset_index()
    if len(stations):
        stations["capacity"] = pd.array(stations["capacity"], dtype="Int64")
        stations["observed_in_current_snapshot"] = stations["metadata_collected_at"].eq(stations["city"].map(current_times))
        stations = stations.sort_values(["city", "station_id"]).reset_index(drop=True)
    history_cols = [
        "city", "station_id", "bikes_available", "docks_available", "last_reported", "collected_at",
        "info_last_updated", "status_last_updated", "info_ttl_seconds", "status_ttl_seconds",
        "info_feed_age_seconds", "status_feed_age_seconds", "info_feed_stale_by_ttl",
        "status_feed_stale_by_ttl", "info_feed_timestamp_ahead_of_collection",
        "status_feed_timestamp_ahead_of_collection", "last_reported_age_hours",
        "last_reported_stale_over_24h", "last_reported_future_vs_collection", "status_missing",
        "raw_snapshot_matched", "gbfs_version", "gbfs_version_evidence", "source_provider",
        "discovery_url", "info_source_url", "status_source_url",
        "bikes_disabled", "docks_disabled", "is_installed", "is_renting", "is_returning",
        "station_capacity", "capacity_exceeded", "capacity_excess",
        "last_reported_placeholder_86400", "station_not_installed", "inactive_station_placeholder_timestamp",
        "issue_flags", "source_file",
    ]
    history = selected[history_cols].sort_values(["city", "station_id", "collected_at"], kind="stable").reset_index(drop=True)
    latest_known = history.sort_values("collected_at", kind="stable").drop_duplicates(["city", "station_id"], keep="last")
    current_times = history.groupby("city")["collected_at"].max().to_dict()
    latest_known["observed_in_current_snapshot"] = latest_known["collected_at"].eq(latest_known["city"].map(current_times))
    latest_known = latest_known.sort_values(["city", "station_id"]).reset_index(drop=True)
    current_snapshot = history.loc[history["collected_at"].eq(history["city"].map(current_times))].copy()
    current_snapshot = current_snapshot.sort_values(["city", "station_id"]).reset_index(drop=True)
    issues = history.loc[history["issue_flags"].fillna("").ne("")].copy()
    report = {
        "input_rows": int(raw_rows),
        "input_files": 0,  # populated by caller
        "rejected_rows": int(len(rejected)),
        "duplicate_rows_removed_same_city_station_collection_time": int(len(duplicates)),
        "duplicate_groups_with_conflicting_values": int(len(conflict_counts)),
        "historical_observations_retained": int(len(history)),
        "latest_known_station_observations": int(len(latest_known)),
        "current_snapshot_station_rows": int(len(current_snapshot)),
        "distinct_stations_ever_observed": int(len(stations)),
        "latest_known_by_city": {},
        "current_snapshot_by_city": {},
        "quality_by_city": {},
        "raw_json_audit": {},
        "enrichment": {},
        "notes": [
            "CSV inputs are discovered from normalized_data/normalization_manifest.json when present; otherwise top-level city CSVs and historical_data CSVs are read and normalized to a common internal schema.",
            "Raw GBFS JSON snapshots are audited and used only to fill blank fields for the matching city/station/collection snapshot.",
            "station_id is persistent and is always scoped by city; history key is (city, station_id, collected_at).",
            "bike_id and vehicle_id are never copied, exported, or used as keys. Free-vehicle feeds are aggregated by vehicle_type_id only.",
            "TTL=0 is retained as a valid source value. Missing last_updated/ttl remain NULL and freshness is unknown.",
            "A feed timestamp later than collection time is flagged; TTL freshness remains unknown for negative feed age and the timestamp is not rewritten.",
            "last_reported older than 24 hours is a station-report diagnostic, separate from GBFS feed TTL freshness.",
            "Paris version 1.0 is marked manual/unverified when the source feed does not report a version.",
            "stations_clean includes every station observed in the supplied history; observed_in_current_snapshot identifies stations present in the newest city snapshot.",
            "capacity_exceeded = bikes_available + docks_available > station capacity (latest known capacity). Rows are flagged and kept; NULL means the check was not possible.",
            "last_reported = 86400 is a placeholder (1970-01-02). Where is_installed is known, these rows are checked: inactive_station_placeholder_timestamp = placeholder AND is_installed = 0.",
        ],
    }
    for city in [v["label"] for v in CITY_MAP.values()]:
        city_known = latest_known[latest_known["city"] == city]
        city_current = current_snapshot[current_snapshot["city"] == city]
        city_stations = stations[stations["city"] == city]
        city_history = history[history["city"] == city]
        report["latest_known_by_city"][city] = int(len(city_known))
        report["current_snapshot_by_city"][city] = int(len(city_current))
        invalid_last_reported = city_current["issue_flags"].fillna("").str.contains("invalid_last_reported", regex=False)
        report["quality_by_city"][city] = {
            "distinct_stations_ever_observed": int(len(city_stations)),
            "stations_in_current_snapshot": int(len(city_current)),
            "stations_not_in_current_snapshot": int((~city_stations["observed_in_current_snapshot"]).sum()),
            "historical_observations": int(len(history[history["city"] == city])),
            "invalid_coordinates_current_station_dimension": int(city_stations["invalid_coordinates"].sum()),
            "capacity_missing_current_station_dimension": int(city_stations.loc[city_stations["observed_in_current_snapshot"], "capacity"].isna().sum()),
            "invalid_last_reported_current_snapshot": int(invalid_last_reported.sum()),
            "missing_or_invalid_last_reported_current_snapshot": int(city_current["last_reported"].isna().sum()),
            "station_reports_older_than_24h_current_snapshot": int(city_current["last_reported_stale_over_24h"].fillna(False).sum()),
            "info_feed_stale_by_ttl_current_snapshot": int(city_current["info_feed_stale_by_ttl"].fillna(False).sum()),
            "status_feed_stale_by_ttl_current_snapshot": int(city_current["status_feed_stale_by_ttl"].fillna(False).sum()),
            "info_feed_freshness_unknown_current_snapshot": int(city_current["info_feed_stale_by_ttl"].isna().sum()),
            "status_feed_freshness_unknown_current_snapshot": int(city_current["status_feed_stale_by_ttl"].isna().sum()),
            "info_ttl_zero_current_snapshot": int(city_current["info_ttl_seconds"].eq(0).sum()),
            "status_ttl_zero_current_snapshot": int(city_current["status_ttl_seconds"].eq(0).sum()),
            "status_missing_current_snapshot": int(city_current["status_missing"].sum()),
            "info_feed_timestamp_ahead_of_collection_current_snapshot": int(city_current["info_feed_timestamp_ahead_of_collection"].fillna(False).sum()),
            "status_feed_timestamp_ahead_of_collection_current_snapshot": int(city_current["status_feed_timestamp_ahead_of_collection"].fillna(False).sum()),
            "capacity_exceeded_history_rows": int(city_history["capacity_exceeded"].fillna(False).sum()),
            "capacity_exceeded_current_snapshot": int(city_current["capacity_exceeded"].fillna(False).sum()),
            "capacity_check_not_possible_history_rows": int(city_history["capacity_exceeded"].isna().sum()),
            "last_reported_86400_history_rows": int(city_history["last_reported_placeholder_86400"].sum()),
            "last_reported_86400_with_install_status_known": int((city_history["last_reported_placeholder_86400"] & city_history["is_installed"].notna()).sum()),
            "last_reported_86400_confirmed_not_installed": int(city_history["inactive_station_placeholder_timestamp"].sum()),
            "last_reported_86400_current_snapshot": int(city_current["last_reported_placeholder_86400"].sum()),
            "last_reported_86400_current_confirmed_not_installed": int(city_current["inactive_station_placeholder_timestamp"].sum()),
            "not_installed_current_snapshot": int(city_current["station_not_installed"].fillna(False).sum()),
        }
    report["duplicate_conflict_examples"] = conflict_counts[:50]
    return stations, history, latest_known, current_snapshot, rejected, duplicates, issues, freshness_history, report


def _last_nonblank(series):
    if series is None:
        return None
    for value in reversed(list(series)):
        if not _is_blank(value):
            return value
    return None


def _manual_validate(stations, history, freshness, vehicle_counts):
    if stations.duplicated(["city", "station_id"]).any():
        raise ValueError("stations_clean must be unique by (city, station_id)")
    if history.duplicated(["city", "station_id", "collected_at"]).any():
        raise ValueError("station_status_history_clean must be unique by (city, station_id, collected_at)")
    if history["station_id"].isna().any() or history["collected_at"].isna().any():
        raise ValueError("History keys cannot be NULL")
    for col in ["bikes_available", "docks_available"]:
        if (history[col].dropna() < 0).any():
            raise ValueError(f"{col} cannot be negative")
    for frame_name, frame in (("history", history), ("freshness", freshness)):
        for col in ["info_ttl_seconds", "status_ttl_seconds"]:
            if col in frame and (frame[col].dropna() < 0).any():
                raise ValueError(f"{frame_name}.{col} cannot be negative")
    for col in ["available_vehicle_count", "total_vehicle_records_observed"]:
        if col in vehicle_counts and (vehicle_counts[col].dropna() < 0).any():
            raise ValueError(f"{col} cannot be negative")
    if len(vehicle_counts) and vehicle_counts.duplicated(["city", "collected_at", "feed_name", "vehicle_type_id"]).any():
        raise ValueError("free_vehicle_type_counts key must be unique")
    if ((stations["latitude"].dropna() < -90) | (stations["latitude"].dropna() > 90)).any():
        raise ValueError("Latitude outside valid range")
    if ((stations["longitude"].dropna() < -180) | (stations["longitude"].dropna() > 180)).any():
        raise ValueError("Longitude outside valid range")
    forbidden = {"bike_id", "vehicle_id"}
    for frame in [stations, history, freshness, vehicle_counts]:
        if forbidden.intersection({str(c).casefold() for c in frame.columns}):
            raise ValueError("Privacy violation: vehicle identifiers must not be output")
    return {"engine": "manual", "status": "passed", "stations_rows": int(len(stations)),
            "history_rows": int(len(history)), "freshness_rows": int(len(freshness)),
            "free_vehicle_rows": int(len(vehicle_counts))}


def _pandera_validate(stations, history, freshness, vehicle_counts):
    from validation_schema import validate_with_pandera
    return validate_with_pandera(stations, history, freshness, vehicle_counts)


def _build_vehicle_privacy_audit(raw_audits: list[dict]) -> dict:
    by_city = {}
    for city in [v["label"] for v in CITY_MAP.values()]:
        rows = [x for x in raw_audits if x.get("city") == city]
        feed_rows = [x for x in rows if x.get("vehicle_feed_present")]
        if feed_rows:
            latest = sorted(feed_rows, key=lambda x: x.get("collected_at") or "")[-1]
            by_city[city] = {
                "feed_present_in_supplied_snapshots": True,
                "feed_name": latest.get("vehicle_feed_name"),
                "latest_vehicle_records_observed": int(latest.get("vehicle_records_observed") or 0),
                "latest_available_vehicle_count": int(latest.get("available_vehicle_count") or 0),
                "vehicle_ids_persisted": False,
                "handling": "aggregated by vehicle_type_id only; no bike_id/vehicle_id exported",
            }
        else:
            by_city[city] = {
                "feed_present_in_supplied_snapshots": False,
                "feed_name": None,
                "latest_vehicle_records_observed": None,
                "latest_available_vehicle_count": None,
                "vehicle_ids_persisted": False,
                "handling": "no free-bike/vehicle-status feed found in supplied snapshots; vehicle_types catalog is not a live vehicle-status feed",
            }
    return {"policy": "Never persist or key on rotating bike_id/vehicle_id; retain only aggregate counts by vehicle_type_id.",
            "vehicle_ids_persisted": False, "by_city": by_city}


def _process_project(project_root: Path, output: Path) -> dict:
    source_df, source_counts, input_manifest = _read_csv_snapshots(project_root)
    raw_snapshots, raw_audits, unmatched_raw, vehicle_pack = _load_raw_snapshots(project_root)
    enriched_df, enrichment_counts, match_rows = _enrich_from_raw(source_df, raw_snapshots)
    stations, history, latest_known, current_snapshot, rejected, duplicates, issues, freshness, report = _clean_frame(enriched_df)

    report["input_files"] = len(source_counts)
    report["source_files"] = source_counts
    report["input_rows"] = int(len(source_df))
    report["raw_json_audit"] = {
        "snapshots_audited": len(raw_audits),
        "snapshots_by_city": dict(Counter(x.get("city") for x in raw_audits)),
        "snapshots_with_station_id_mismatches": int(sum(
            1 for x in raw_audits if (x.get("unmatched_information_records", 0) or 0)
            + (x.get("orphan_status_records", 0) or 0) > 0
        )),
        "total_unmatched_information_records": int(sum(x.get("unmatched_information_records", 0) or 0 for x in raw_audits)),
        "total_orphan_status_records": int(sum(x.get("orphan_status_records", 0) or 0 for x in raw_audits)),
    }
    report["enrichment"] = enrichment_counts
    report["csv_snapshot_groups"] = int(source_df[["city", "collected_at"]].drop_duplicates().shape[0])
    report["raw_csv_snapshot_matches"] = len(match_rows)
    report["raw_json_validation_rows"] = len(raw_audits)
    report["vehicle_privacy"] = _build_vehicle_privacy_audit(raw_audits)
    report["input_manifest_columns"] = input_manifest.get("standard_columns", [])
    report["source_data_was_modified"] = False
    report["source_archive_name"] = project_root.name

    output.mkdir(parents=True, exist_ok=True)
    stations.to_csv(output / "stations_clean.csv", index=False, encoding="utf-8-sig")
    history.to_csv(output / "station_status_history_clean.csv", index=False, encoding="utf-8-sig")
    latest_known.to_csv(output / "station_status_latest_clean.csv", index=False, encoding="utf-8-sig")
    current_snapshot.to_csv(output / "station_status_current_snapshot.csv", index=False, encoding="utf-8-sig")
    freshness.to_csv(output / "feed_freshness_history.csv", index=False, encoding="utf-8-sig")
    pd.DataFrame(raw_audits).to_csv(output / "raw_json_validation.csv", index=False, encoding="utf-8-sig")
    pd.DataFrame(match_rows).to_csv(output / "raw_snapshot_matches.csv", index=False, encoding="utf-8-sig")
    pd.DataFrame(unmatched_raw, columns=["city", "collected_at", "station_id", "reason"]).to_csv(
        output / "unmatched_raw_status_rows.csv", index=False, encoding="utf-8-sig")
    vehicle_counts = pd.DataFrame(vehicle_pack["vehicle_rows"], columns=[
        "city", "collected_at", "feed_name", "vehicle_type_id", "available_vehicle_count",
        "total_vehicle_records_observed", "last_updated", "ttl_seconds", "feed_age_seconds",
        "feed_stale_by_ttl", "source_file",
    ])
    vehicle_counts.to_csv(output / "free_vehicle_type_counts.csv", index=False, encoding="utf-8-sig")
    rejected_cols = [c for c in ALL_SOURCE_COLUMNS + ["source_file", "source_type", "expected_city",
                      "city_mismatch", "empty_city", "empty_station_id", "invalid_collected_at", "issue_flags"]
                     if c in rejected.columns]
    duplicate_cols = [c for c in ALL_SOURCE_COLUMNS + ["source_file", "source_type", "expected_city",
                       "raw_snapshot_matched", "raw_snapshot_source"] if c in duplicates.columns]
    rejected[rejected_cols].to_csv(output / "rejected_rows.csv", index=False, encoding="utf-8-sig")
    duplicates[duplicate_cols].to_csv(output / "duplicate_source_rows.csv", index=False, encoding="utf-8-sig")
    pd.DataFrame(report.get("duplicate_conflict_examples", []), columns=[
        "city", "station_id", "collected_at", "duplicate_rows", "conflicting_versions"
    ]).to_csv(output / "duplicate_conflicts.csv", index=False, encoding="utf-8-sig")
    issues.to_csv(output / "quality_issues.csv", index=False, encoding="utf-8-sig")
    for key, cfg in CITY_MAP.items():
        current_snapshot[current_snapshot["city"] == cfg["label"]].to_csv(output / f"{key}_latest_clean.csv", index=False, encoding="utf-8-sig")

    manual_result = _manual_validate(stations, history, freshness, vehicle_counts)
    # Pandera is required: a failure raises SchemaErrors and stops the run.
    validation = _pandera_validate(stations, history, freshness, vehicle_counts)
    report["validation"] = validation
    report["validation_manual"] = manual_result
    report["vehicle_privacy"]["output_columns_checked"] = True
    report["vehicle_privacy"]["vehicle_identifier_columns_present"] = False
    report["vehicle_privacy"]["raw_free_vehicle_ids_are_not_copied_to_output"] = True
    (output / "vehicle_privacy_audit.json").write_text(json.dumps(report["vehicle_privacy"], ensure_ascii=False, indent=2), encoding="utf-8")
    (output / "quality_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    (output / "validation_report.json").write_text(json.dumps(validation, ensure_ascii=False, indent=2), encoding="utf-8")

    # Provenance manifest for reproducible reruns.
    run_manifest = {
        "source_project_root": project_root.name,
        "source_files": list(source_counts),
        "source_file_count": len(source_counts),
        "source_rows": int(len(source_df)),
        "raw_json_snapshot_count": len(raw_audits),
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "outputs": sorted(p.name for p in output.iterdir() if p.is_file()),
    }
    (output / "run_manifest.json").write_text(json.dumps(run_manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    return report


def run_pipeline(input_path: Path, output_path: Path) -> dict:
    input_path = input_path.expanduser().resolve()
    output_path = output_path.expanduser().resolve()
    if input_path.is_file() and input_path.suffix.casefold() == ".zip":
        with tempfile.TemporaryDirectory(prefix="student2_ingestion_") as tmp:
            extract_root = Path(tmp)
            _safe_extract(input_path, extract_root)
            project_root = _find_project_root(extract_root)
            return _process_project(project_root, output_path)
    if not input_path.exists() or not input_path.is_dir():
        raise ValueError(f"Input must be an existing project directory or ZIP: {input_path}")
    return _process_project(_find_project_root(input_path), output_path)


def main():
    parser = argparse.ArgumentParser(description="Student 2 GBFS data cleaning and quality pipeline")
    parser.add_argument("--input", type=Path, required=True, help="Student 1 project ZIP or extracted project folder")
    parser.add_argument("--output", type=Path, default=Path("cleaned_output"))
    args = parser.parse_args()
    report = run_pipeline(args.input, args.output)
    print(json.dumps({
        "input_rows": report["input_rows"],
        "input_files": report["input_files"],
        "distinct_stations_ever_observed": report["distinct_stations_ever_observed"],
        "current_snapshot_station_rows": report["current_snapshot_station_rows"],
        "historical_observations_retained": report["historical_observations_retained"],
        "duplicate_rows_removed_same_city_station_collection_time": report["duplicate_rows_removed_same_city_station_collection_time"],
        "rejected_rows": report["rejected_rows"],
        "raw_json_snapshots_audited": report["raw_json_audit"]["snapshots_audited"],
        "validation": report["validation"],
    }, ensure_ascii=False, indent=2, default=str))


if __name__ == "__main__":
    main()

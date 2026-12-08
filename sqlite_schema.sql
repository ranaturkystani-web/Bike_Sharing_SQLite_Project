-- SQLite 3 schema for the bike-sharing project (data storage stage).
-- Composite keys and SQL constraints preserve the original relational design.
-- Timestamps are stored as UTC ISO-8601 text, numeric fields as INTEGER/REAL,
-- and GBFS JSON payloads as JSON-validated TEXT (not PostgreSQL JSONB).
-- Every SQLite connection MUST use PRAGMA foreign_keys=ON.

CREATE TABLE IF NOT EXISTS cities (
    city TEXT NOT NULL PRIMARY KEY
);

CREATE TABLE IF NOT EXISTS stations (
    city TEXT NOT NULL,
    station_id TEXT NOT NULL,
    name TEXT,
    latitude REAL CHECK (latitude IS NULL OR latitude BETWEEN -90 AND 90),
    longitude REAL CHECK (longitude IS NULL OR longitude BETWEEN -180 AND 180),
    capacity INTEGER CHECK (capacity IS NULL OR capacity >= 0),
    invalid_coordinates INTEGER NOT NULL DEFAULT 0 CHECK (invalid_coordinates IN (0,1)),
    metadata_collected_at TEXT NOT NULL,
    capacity_source_collected_at TEXT,
    source_provider TEXT,
    gbfs_version TEXT,
    gbfs_version_evidence TEXT,
    discovery_url TEXT,
    info_source_url TEXT,
    status_source_url TEXT,
    observed_in_current_snapshot INTEGER NOT NULL DEFAULT 0 CHECK (observed_in_current_snapshot IN (0,1)),
    PRIMARY KEY (city, station_id),
    FOREIGN KEY (city) REFERENCES cities(city)
);

CREATE TABLE IF NOT EXISTS station_status_history (
    city TEXT NOT NULL,
    station_id TEXT NOT NULL,
    collected_at TEXT NOT NULL,
    bikes_available INTEGER CHECK (bikes_available IS NULL OR bikes_available >= 0),
    docks_available INTEGER CHECK (docks_available IS NULL OR docks_available >= 0),
    last_reported TEXT,
    info_last_updated TEXT,
    status_last_updated TEXT,
    info_ttl_seconds INTEGER CHECK (info_ttl_seconds IS NULL OR info_ttl_seconds >= 0),
    status_ttl_seconds INTEGER CHECK (status_ttl_seconds IS NULL OR status_ttl_seconds >= 0),
    info_feed_age_seconds REAL,
    status_feed_age_seconds REAL,
    info_feed_stale_by_ttl INTEGER CHECK (info_feed_stale_by_ttl IS NULL OR info_feed_stale_by_ttl IN (0,1)),
    status_feed_stale_by_ttl INTEGER CHECK (status_feed_stale_by_ttl IS NULL OR status_feed_stale_by_ttl IN (0,1)),
    info_feed_timestamp_ahead_of_collection INTEGER CHECK (info_feed_timestamp_ahead_of_collection IS NULL OR info_feed_timestamp_ahead_of_collection IN (0,1)),
    status_feed_timestamp_ahead_of_collection INTEGER CHECK (status_feed_timestamp_ahead_of_collection IS NULL OR status_feed_timestamp_ahead_of_collection IN (0,1)),
    last_reported_age_hours REAL,
    last_reported_stale_over_24h INTEGER CHECK (last_reported_stale_over_24h IS NULL OR last_reported_stale_over_24h IN (0,1)),
    last_reported_future_vs_collection INTEGER CHECK (last_reported_future_vs_collection IS NULL OR last_reported_future_vs_collection IN (0,1)),
    status_missing INTEGER NOT NULL DEFAULT 0 CHECK (status_missing IN (0,1)),
    raw_snapshot_matched INTEGER NOT NULL DEFAULT 0 CHECK (raw_snapshot_matched IN (0,1)),
    gbfs_version TEXT,
    gbfs_version_evidence TEXT,
    source_provider TEXT,
    discovery_url TEXT,
    info_source_url TEXT,
    status_source_url TEXT,
    -- Station status fields and data-quality flags added in the revised version.
    bikes_disabled INTEGER CHECK (bikes_disabled IS NULL OR bikes_disabled >= 0),
    docks_disabled INTEGER CHECK (docks_disabled IS NULL OR docks_disabled >= 0),
    is_installed INTEGER CHECK (is_installed IS NULL OR is_installed IN (0,1)),
    is_renting INTEGER CHECK (is_renting IS NULL OR is_renting IN (0,1)),
    is_returning INTEGER CHECK (is_returning IS NULL OR is_returning IN (0,1)),
    station_capacity INTEGER CHECK (station_capacity IS NULL OR station_capacity >= 0),
    capacity_exceeded INTEGER CHECK (capacity_exceeded IS NULL OR capacity_exceeded IN (0,1)),
    capacity_excess INTEGER CHECK (capacity_excess IS NULL OR capacity_excess > 0),
    last_reported_placeholder_86400 INTEGER NOT NULL DEFAULT 0 CHECK (last_reported_placeholder_86400 IN (0,1)),
    station_not_installed INTEGER CHECK (station_not_installed IS NULL OR station_not_installed IN (0,1)),
    inactive_station_placeholder_timestamp INTEGER NOT NULL DEFAULT 0 CHECK (inactive_station_placeholder_timestamp IN (0,1)),
    issue_flags TEXT,
    source_file TEXT,
    -- A flagged row must really break the capacity rule (no false flags).
    CHECK (capacity_exceeded IS NOT 1 OR bikes_available + docks_available > station_capacity),
    PRIMARY KEY (city, station_id, collected_at),
    FOREIGN KEY (city, station_id) REFERENCES stations(city, station_id)
);

CREATE TABLE IF NOT EXISTS feed_freshness_history (
    city TEXT NOT NULL,
    collected_at TEXT NOT NULL,
    info_last_updated TEXT,
    info_ttl_seconds INTEGER CHECK (info_ttl_seconds IS NULL OR info_ttl_seconds >= 0),
    info_feed_age_seconds REAL,
    info_feed_stale_by_ttl INTEGER CHECK (info_feed_stale_by_ttl IS NULL OR info_feed_stale_by_ttl IN (0,1)),
    info_feed_timestamp_ahead_of_collection INTEGER CHECK (info_feed_timestamp_ahead_of_collection IS NULL OR info_feed_timestamp_ahead_of_collection IN (0,1)),
    status_last_updated TEXT,
    status_ttl_seconds INTEGER CHECK (status_ttl_seconds IS NULL OR status_ttl_seconds >= 0),
    status_feed_age_seconds REAL,
    status_feed_stale_by_ttl INTEGER CHECK (status_feed_stale_by_ttl IS NULL OR status_feed_stale_by_ttl IN (0,1)),
    status_feed_timestamp_ahead_of_collection INTEGER CHECK (status_feed_timestamp_ahead_of_collection IS NULL OR status_feed_timestamp_ahead_of_collection IN (0,1)),
    gbfs_version TEXT,
    gbfs_version_evidence TEXT,
    source_provider TEXT,
    discovery_url TEXT,
    info_source_url TEXT,
    status_source_url TEXT,
    raw_snapshot_matched INTEGER CHECK (raw_snapshot_matched IS NULL OR raw_snapshot_matched IN (0,1)),
    source_files TEXT,
    PRIMARY KEY (city, collected_at),
    FOREIGN KEY (city) REFERENCES cities(city)
);

CREATE TABLE IF NOT EXISTS free_vehicle_type_counts (
    city TEXT NOT NULL,
    collected_at TEXT NOT NULL,
    feed_name TEXT NOT NULL,
    vehicle_type_id TEXT NOT NULL,
    available_vehicle_count INTEGER NOT NULL CHECK (available_vehicle_count >= 0),
    total_vehicle_records_observed INTEGER NOT NULL CHECK (total_vehicle_records_observed >= 0),
    last_updated TEXT,
    ttl_seconds INTEGER CHECK (ttl_seconds IS NULL OR ttl_seconds >= 0),
    feed_age_seconds REAL,
    feed_stale_by_ttl INTEGER CHECK (feed_stale_by_ttl IS NULL OR feed_stale_by_ttl IN (0,1)),
    source_file TEXT,
    PRIMARY KEY (city, collected_at, feed_name, vehicle_type_id),
    FOREIGN KEY (city) REFERENCES cities(city)
);

CREATE TABLE IF NOT EXISTS raw_gbfs_feed_stage (
    city TEXT NOT NULL,
    collected_at TEXT NOT NULL,
    feed_name TEXT NOT NULL CHECK (feed_name IN ('station_information', 'station_status')),
    payload TEXT NOT NULL CHECK (json_valid(payload)),
    raw_collected_at TEXT,
    source_file TEXT,
    PRIMARY KEY (city, collected_at, feed_name),
    FOREIGN KEY (city) REFERENCES cities(city)
);

CREATE INDEX IF NOT EXISTS idx_status_city_time ON station_status_history(city, collected_at DESC);
CREATE INDEX IF NOT EXISTS idx_status_station_time ON station_status_history(city, station_id, collected_at DESC);
CREATE INDEX IF NOT EXISTS idx_freshness_city_time ON feed_freshness_history(city, collected_at DESC);
CREATE INDEX IF NOT EXISTS idx_raw_stage_city_time ON raw_gbfs_feed_stage(city, collected_at DESC);

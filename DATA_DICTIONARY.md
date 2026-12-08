# Data Dictionary - Stage 2 outputs (also loaded into SQLite)

## `stations_clean.csv`

| Column | Meaning |
|---|---|
| `city`, `station_id` | Persistent station key, scoped by city |
| `name` | Latest known station name |
| `latitude`, `longitude` | Validated decimal coordinates; invalid values become NULL |
| `capacity` | Latest available non-negative whole-number capacity; may be enriched from the matching raw station_information JSON snapshot |
| `invalid_coordinates` | Whether the retained station metadata lacks valid coordinates |
| `metadata_collected_at` | Collection time of the latest station observation |
| `capacity_source_collected_at` | Collection time from which the retained capacity value came |
| `source_provider`, `gbfs_version`, `gbfs_version_evidence` | Feed provenance and whether the version is source-reported or manual/unverified |
| `discovery_url`, `info_source_url`, `status_source_url` | GBFS source URLs |
| `observed_in_current_snapshot` | True if the station appears in the newest snapshot for its city |

## `station_status_history_clean.csv`

| Column | Meaning |
|---|---|
| `city`, `station_id`, `collected_at` | Historical observation key; all three are required |
| `bikes_available`, `docks_available` | Non-negative whole-number availability; invalid values become NULL, never zero |
| `last_reported` | Station-level status timestamp normalized to UTC |
| `info_last_updated`, `status_last_updated` | Feed-level update timestamps normalized to UTC |
| `info_ttl_seconds`, `status_ttl_seconds` | Original GBFS TTL values; zero is retained as zero |
| `info_feed_age_seconds`, `status_feed_age_seconds` | Collection timestamp minus feed `last_updated`; negative values indicate source timestamp ahead of collection time |
| `info_feed_stale_by_ttl`, `status_feed_stale_by_ttl` | True only when feed age exceeds the supplied TTL; NULL if either input is unavailable |
| `*_timestamp_ahead_of_collection` | Flags a feed timestamp later than the recorded collection time |
| `last_reported_age_hours` | Age of station status at collection time |
| `last_reported_stale_over_24h` | Diagnostic heuristic; separate from GBFS TTL freshness |
| `last_reported_future_vs_collection` | Station report timestamp later than collection time |
| `status_missing` | Both availability fields are missing |
| `raw_snapshot_matched` | Whether matching raw JSON snapshot was available for this CSV collection |
| `gbfs_version`, `gbfs_version_evidence` | GBFS version and provenance; Paris 1.0 is explicitly marked manual/unverified |
| `bikes_disabled`, `docks_disabled` | Broken bikes / out-of-service docks reported by the station (NULL if unknown) |
| `is_installed`, `is_renting`, `is_returning` | Station status: 1 = yes, 0 = no, NULL = unknown. Taken from the CSV (new collector) or from the matching raw JSON |
| `station_capacity` | Latest known capacity of the station (same value as `stations_clean.capacity`) |
| `capacity_exceeded` | True when `bikes_available + docks_available > station_capacity`. Row is kept and flagged; NULL = check not possible |
| `capacity_excess` | How many bikes + docks are above capacity (only for flagged rows) |
| `last_reported_placeholder_86400` | True when the source sent `last_reported = 86400` (1970-01-02). The value is never stored as a date |
| `station_not_installed` | True when `is_installed = 0` |
| `inactive_station_placeholder_timestamp` | True when the 86400 placeholder belongs to a station with `is_installed = 0` (diagnosis of the 86400 value) |
| `issue_flags` | Semicolon-separated quality flags |
| `source_file` | Normalized CSV source path within Student 1's archive |

## Other outputs

| File | Purpose |
|---|---|
| `station_status_latest_clean.csv` | Latest known observation per station; includes older-only stations with `observed_in_current_snapshot=false` |
| `station_status_current_snapshot.csv` | Only stations in the newest collection snapshot for each city |
| `feed_freshness_history.csv` | One row per city and collection time, with both feeds' TTL freshness calculations |
| `raw_json_validation.csv` | Per raw JSON snapshot: station counts, ID matching, missing coordinates, feed times/TTL, version evidence and vehicle feed presence |
| `raw_snapshot_matches.csv` | Match between source CSV snapshots and their raw JSON counterparts |
| `unmatched_raw_status_rows.csv` | Station IDs in status feed without a matching information-feed station; empty for the supplied snapshots |
| `free_vehicle_type_counts.csv` | Privacy-safe counts by `vehicle_type_id`; contains no bike/vehicle IDs. `__no_available_vehicle__` is a sentinel row when a feed is present but has zero available vehicles. |
| `quality_issues.csv` | Historical observations with one or more quality flags |
| `duplicate_source_rows.csv` | Overlapping copies removed for the exact same city/station/collection time |
| `duplicate_conflicts.csv` | Duplicate keys whose source values conflict; empty when none are found |
| `rejected_rows.csv` | Rows rejected only for invalid/missing city, station key or collection time |
| `quality_report.json` | Run statistics and per-city data-quality results |
| `validation_report.json` | Pandera validation result (Pandera is required; a failed rule stops the run) |
| `vehicle_privacy_audit.json` | City-by-city status of free-bike feed availability and privacy handling |
| `run_manifest.json` | Input files, row counts, raw JSON snapshot count and generated outputs |

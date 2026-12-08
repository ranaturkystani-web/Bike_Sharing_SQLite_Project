-- SQLite transformation layer (ELT): analytical SQL run inside the database after loading.
-- Run: python student3/apply_sqlite_views.py
-- All views are read-only and can be recreated safely.

DROP VIEW IF EXISTS vw_latest_station_status;
CREATE VIEW vw_latest_station_status AS
SELECT h.* FROM station_status_history AS h
JOIN (SELECT city, MAX(collected_at) AS collected_at FROM station_status_history GROUP BY city) AS mx
  ON mx.city=h.city AND mx.collected_at=h.collected_at;

DROP VIEW IF EXISTS vw_station_status_enriched;
CREATE VIEW vw_station_status_enriched AS
SELECT h.city, h.station_id, s.name, s.latitude, s.longitude, s.capacity,
       h.collected_at, h.bikes_available, h.docks_available, h.last_reported,
       h.status_missing, h.info_ttl_seconds, h.status_ttl_seconds,
       h.status_feed_stale_by_ttl, h.last_reported_stale_over_24h, h.issue_flags
FROM station_status_history h
JOIN stations s ON h.city=s.city AND h.station_id=s.station_id;

DROP VIEW IF EXISTS vw_city_availability_aggregates;
CREATE VIEW vw_city_availability_aggregates AS
SELECT city, collected_at, COUNT(*) AS stations_reporting,
       SUM(bikes_available) AS bikes_available, SUM(docks_available) AS docks_available,
       AVG(bikes_available) AS avg_bikes_per_reporting_station
FROM vw_latest_station_status GROUP BY city, collected_at;

DROP VIEW IF EXISTS vw_station_rolling_3_observations;
CREATE VIEW vw_station_rolling_3_observations AS
SELECT city, station_id, collected_at, bikes_available, docks_available,
       AVG(bikes_available) OVER (PARTITION BY city,station_id ORDER BY collected_at
           ROWS BETWEEN 2 PRECEDING AND CURRENT ROW) AS bikes_rolling_3,
       AVG(docks_available) OVER (PARTITION BY city,station_id ORDER BY collected_at
           ROWS BETWEEN 2 PRECEDING AND CURRENT ROW) AS docks_rolling_3
FROM station_status_history;

DROP VIEW IF EXISTS vw_raw_station_information;
CREATE VIEW vw_raw_station_information AS
SELECT r.city, r.collected_at, CAST(json_extract(j.value,'$.station_id') AS TEXT) AS station_id,
       json_extract(j.value,'$.name') AS name,
       json_extract(j.value,'$.lat') AS latitude,
       json_extract(j.value,'$.lon') AS longitude,
       json_extract(j.value,'$.capacity') AS capacity
FROM raw_gbfs_feed_stage r, json_each(r.payload, '$.data.stations') AS j
WHERE r.feed_name='station_information';

DROP VIEW IF EXISTS vw_raw_station_status;
CREATE VIEW vw_raw_station_status AS
SELECT r.city, r.collected_at, CAST(json_extract(j.value,'$.station_id') AS TEXT) AS station_id,
       json_extract(j.value,'$.num_bikes_available') AS bikes_available,
       json_extract(j.value,'$.num_docks_available') AS docks_available
FROM raw_gbfs_feed_stage r, json_each(r.payload, '$.data.stations') AS j
WHERE r.feed_name='station_status';

DROP VIEW IF EXISTS vw_raw_station_enriched;
CREATE VIEW vw_raw_station_enriched AS
SELECT i.city,i.collected_at,i.station_id,i.name,i.latitude,i.longitude,i.capacity,
       s.bikes_available,s.docks_available
FROM vw_raw_station_information i
LEFT JOIN vw_raw_station_status s
  ON i.city=s.city AND i.collected_at=s.collected_at AND i.station_id=s.station_id;

-- ---------------------------------------------------------------------------
-- Added in the revised version: history aggregates, LAG, RANK and quality views
-- ---------------------------------------------------------------------------

-- City totals for EVERY collection time (vw_city_availability_aggregates above
-- covers only the newest snapshot).
DROP VIEW IF EXISTS vw_city_availability_history;
CREATE VIEW vw_city_availability_history AS
SELECT city, collected_at,
       COUNT(*) AS stations_reporting,
       SUM(bikes_available) AS bikes_available,
       SUM(docks_available) AS docks_available,
       ROUND(AVG(bikes_available), 2) AS avg_bikes_per_station
FROM station_status_history
GROUP BY city, collected_at;

-- Change in available bikes since the previous snapshot of the same station (LAG).
DROP VIEW IF EXISTS vw_station_bike_change;
CREATE VIEW vw_station_bike_change AS
SELECT city, station_id, collected_at, bikes_available,
       LAG(bikes_available) OVER w AS previous_bikes_available,
       LAG(collected_at)    OVER w AS previous_collected_at,
       bikes_available - LAG(bikes_available) OVER w AS bikes_change
FROM station_status_history
WINDOW w AS (PARTITION BY city, station_id ORDER BY collected_at);

-- Fullest and emptiest stations per city in the newest snapshot (RANK).
-- Only installed stations with a known capacity above 0 are ranked.
DROP VIEW IF EXISTS vw_station_fill_rank;
CREATE VIEW vw_station_fill_rank AS
SELECT l.city, l.station_id, s.name, s.capacity, l.bikes_available,
       ROUND(1.0 * l.bikes_available / s.capacity, 3) AS fill_ratio,
       RANK() OVER (PARTITION BY l.city ORDER BY 1.0 * l.bikes_available / s.capacity DESC) AS rank_fullest,
       RANK() OVER (PARTITION BY l.city ORDER BY 1.0 * l.bikes_available / s.capacity ASC)  AS rank_emptiest
FROM vw_latest_station_status l
JOIN stations s ON s.city = l.city AND s.station_id = l.station_id
WHERE s.capacity > 0 AND l.bikes_available IS NOT NULL AND COALESCE(l.is_installed, 1) = 1;

-- Rows where available bikes + available docks are more than the station capacity.
DROP VIEW IF EXISTS vw_capacity_conflicts;
CREATE VIEW vw_capacity_conflicts AS
SELECT h.city, h.station_id, s.name, h.collected_at, h.bikes_available, h.docks_available,
       h.station_capacity, h.capacity_excess, h.is_installed
FROM station_status_history h
JOIN stations s ON s.city = h.city AND s.station_id = h.station_id
WHERE h.capacity_exceeded = 1;

-- One row per city: how many rows carry each data-quality flag.
DROP VIEW IF EXISTS vw_data_quality_summary;
CREATE VIEW vw_data_quality_summary AS
SELECT city,
       COUNT(*) AS status_rows,
       SUM(capacity_exceeded = 1) AS capacity_exceeded_rows,
       SUM(last_reported_placeholder_86400) AS last_reported_86400_rows,
       SUM(inactive_station_placeholder_timestamp) AS placeholder_rows_not_installed,
       SUM(station_not_installed = 1) AS not_installed_rows,
       SUM(status_feed_stale_by_ttl = 1) AS stale_status_feed_rows,
       SUM(status_feed_timestamp_ahead_of_collection = 1) AS feed_time_ahead_rows,
       SUM(last_reported_stale_over_24h = 1) AS station_report_older_than_24h_rows
FROM station_status_history
GROUP BY city;

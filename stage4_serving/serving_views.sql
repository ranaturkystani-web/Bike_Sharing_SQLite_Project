-- Stage 4 - Serving layer: metric views read by the dashboard and the analytics report.
-- Every number shown to users comes from one of these views (traceable to SQL).
-- Run: python stage4_serving/apply_serving_views.py   (after the Stage 3 views exist)
--
-- Definitions used everywhere:
--   in service  = station is installed (is_installed = 1; see the rule for older snapshots below)
--   empty       = in service, renting, and 0 bikes available  (a rider cannot take a bike)
--   full        = in service, returning, and 0 docks available (a rider cannot return a bike)
--   fill ratio  = bikes_available / (bikes_available + docks_available)

-- Older snapshots (collected before the revised Stage 1) do not report is_installed /
-- is_renting / is_returning. For those rows the station's last known value is used;
-- if a station never reported it, the station is treated as in service.
DROP VIEW IF EXISTS vw_s4_station_known_status;
CREATE VIEW vw_s4_station_known_status AS
SELECT city, station_id, is_installed, is_renting, is_returning, collected_at AS status_known_at
FROM (SELECT city, station_id, is_installed, is_renting, is_returning, collected_at,
             ROW_NUMBER() OVER (PARTITION BY city, station_id ORDER BY collected_at DESC) AS rn
      FROM station_status_history WHERE is_installed IS NOT NULL)
WHERE rn = 1;

DROP VIEW IF EXISTS vw_s4_station_status;
CREATE VIEW vw_s4_station_status AS
SELECT city, station_id, collected_at, bikes_available, docks_available, bikes_disabled,
       is_installed, is_renting, is_returning, status_source, capacity_exceeded, issue_flags,
       installed_flag AS in_service,
       CASE WHEN bikes_available + docks_available > 0
            THEN 1.0 * bikes_available / (bikes_available + docks_available) END AS fill_ratio,
       CASE WHEN installed_flag = 1 AND renting_flag = 1 AND bikes_available = 0 THEN 1 ELSE 0 END AS is_empty,
       CASE WHEN installed_flag = 1 AND returning_flag = 1 AND docks_available = 0 THEN 1 ELSE 0 END AS is_full
FROM (
    SELECT h.city, h.station_id, h.collected_at, h.bikes_available, h.docks_available,
           h.bikes_disabled, h.is_installed, h.is_renting, h.is_returning,
           h.capacity_exceeded, h.issue_flags,
           CASE WHEN h.is_installed IS NOT NULL THEN 'reported'
                WHEN k.is_installed IS NOT NULL THEN 'last_known'
                ELSE 'assumed' END                          AS status_source,
           COALESCE(h.is_installed, k.is_installed, 1)      AS installed_flag,
           COALESCE(h.is_renting,   k.is_renting,   1)      AS renting_flag,
           COALESCE(h.is_returning, k.is_returning, 1)      AS returning_flag
    FROM station_status_history h
    LEFT JOIN vw_s4_station_known_status k ON k.city = h.city AND k.station_id = h.station_id
);

-- Newest snapshot of every station, with name and location (for the map and station table).
DROP VIEW IF EXISTS vw_s4_station_latest;
CREATE VIEW vw_s4_station_latest AS
SELECT v.*, s.name, s.latitude, s.longitude, s.capacity
FROM vw_s4_station_status v
JOIN (SELECT city, MAX(collected_at) AS collected_at FROM station_status_history GROUP BY city) AS mx
  ON mx.city = v.city AND mx.collected_at = v.collected_at
JOIN stations s ON s.city = v.city AND s.station_id = v.station_id;

-- One row per city: the headline numbers of the newest snapshot.
DROP VIEW IF EXISTS vw_s4_city_kpis;
CREATE VIEW vw_s4_city_kpis AS
SELECT city,
       MAX(collected_at)                                         AS snapshot_utc,
       COUNT(*)                                                  AS stations,
       SUM(in_service)                                           AS stations_in_service,
       COUNT(*) - SUM(in_service)                                AS stations_not_installed,
       SUM(CASE WHEN in_service = 1 THEN capacity END)           AS total_capacity,
       SUM(CASE WHEN in_service = 1 THEN bikes_available END)    AS bikes_available,
       SUM(CASE WHEN in_service = 1 THEN docks_available END)    AS docks_available,
       SUM(CASE WHEN in_service = 1 THEN bikes_disabled END)     AS bikes_disabled,
       ROUND(100.0 * SUM(CASE WHEN in_service = 1 THEN bikes_available END)
             / SUM(CASE WHEN in_service = 1 THEN bikes_available + docks_available END), 1) AS fill_pct,
       SUM(is_empty)                                             AS empty_stations,
       SUM(is_full)                                              AS full_stations,
       ROUND(100.0 * SUM(is_empty) / SUM(in_service), 1)         AS empty_pct,
       ROUND(100.0 * SUM(is_full)  / SUM(in_service), 1)         AS full_pct
FROM vw_s4_station_latest
GROUP BY city;

-- The same numbers for every collection time (trend during the day).
DROP VIEW IF EXISTS vw_s4_city_timeline;
CREATE VIEW vw_s4_city_timeline AS
SELECT city, collected_at,
       SUM(in_service)                                           AS stations_in_service,
       SUM(CASE WHEN in_service = 1 THEN bikes_available END)    AS bikes_available,
       SUM(CASE WHEN in_service = 1 THEN docks_available END)    AS docks_available,
       ROUND(100.0 * SUM(CASE WHEN in_service = 1 THEN bikes_available END)
             / SUM(CASE WHEN in_service = 1 THEN bikes_available + docks_available END), 1) AS fill_pct,
       ROUND(100.0 * SUM(is_empty) / SUM(in_service), 1)         AS empty_pct,
       ROUND(100.0 * SUM(is_full)  / SUM(in_service), 1)         AS full_pct
FROM vw_s4_station_status
GROUP BY city, collected_at;

-- How often each station was empty or full across all snapshots ("problem stations").
DROP VIEW IF EXISTS vw_s4_station_problem_frequency;
CREATE VIEW vw_s4_station_problem_frequency AS
SELECT v.city, v.station_id, s.name, s.latitude, s.longitude, s.capacity,
       SUM(v.in_service)                                   AS snapshots_in_service,
       SUM(v.is_empty)                                     AS times_empty,
       SUM(v.is_full)                                      AS times_full,
       ROUND(100.0 * SUM(v.is_empty) / SUM(v.in_service), 1) AS empty_share_pct,
       ROUND(100.0 * SUM(v.is_full)  / SUM(v.in_service), 1) AS full_share_pct
FROM vw_s4_station_status v
JOIN stations s ON s.city = v.city AND s.station_id = v.station_id
GROUP BY v.city, v.station_id
HAVING SUM(v.in_service) > 0;

-- Data-quality rates per city (share of status rows carrying each flag).
DROP VIEW IF EXISTS vw_s4_quality_rates;
CREATE VIEW vw_s4_quality_rates AS
SELECT city, status_rows,
       capacity_exceeded_rows,  ROUND(100.0 * capacity_exceeded_rows / status_rows, 2)  AS capacity_exceeded_pct,
       last_reported_86400_rows, ROUND(100.0 * last_reported_86400_rows / status_rows, 2) AS last_reported_86400_pct,
       not_installed_rows,      ROUND(100.0 * not_installed_rows / status_rows, 2)      AS not_installed_pct,
       stale_status_feed_rows,  ROUND(100.0 * stale_status_feed_rows / status_rows, 2)  AS stale_status_feed_pct,
       feed_time_ahead_rows,    ROUND(100.0 * feed_time_ahead_rows / status_rows, 2)    AS feed_time_ahead_pct,
       station_report_older_than_24h_rows,
       ROUND(100.0 * station_report_older_than_24h_rows / status_rows, 2)              AS station_report_older_than_24h_pct
FROM vw_data_quality_summary;

-- When the data was collected and how fresh the source feed was (shown on the dashboard).
DROP VIEW IF EXISTS vw_s4_data_freshness;
CREATE VIEW vw_s4_data_freshness AS
SELECT f.city, f.collected_at AS newest_collection_utc, f.status_last_updated,
       f.status_ttl_seconds, f.status_feed_age_seconds, f.status_feed_stale_by_ttl,
       f.source_provider, f.discovery_url,
       (SELECT COUNT(DISTINCT collected_at) FROM station_status_history h WHERE h.city = f.city) AS snapshots,
       (SELECT MIN(collected_at) FROM station_status_history h WHERE h.city = f.city) AS first_collection_utc
FROM feed_freshness_history f
JOIN (SELECT city, MAX(collected_at) AS collected_at FROM feed_freshness_history GROUP BY city) AS mx
  ON mx.city = f.city AND mx.collected_at = f.collected_at;

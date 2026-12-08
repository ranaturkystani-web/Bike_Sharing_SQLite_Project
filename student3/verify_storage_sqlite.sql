-- Read-only SQLite checks and summary queries (use DB Browser for SQLite).
-- These queries match the current 6-table SQLite storage model.
-- 1. Six table counts.
SELECT 'cities' AS table_name, COUNT(*) AS row_count FROM cities
UNION ALL SELECT 'stations', COUNT(*) FROM stations
UNION ALL SELECT 'station_status_history', COUNT(*) FROM station_status_history
UNION ALL SELECT 'feed_freshness_history', COUNT(*) FROM feed_freshness_history
UNION ALL SELECT 'free_vehicle_type_counts', COUNT(*) FROM free_vehicle_type_counts
UNION ALL SELECT 'raw_gbfs_feed_stage', COUNT(*) FROM raw_gbfs_feed_stage;

-- 2. Station count by city: includes 2 Barcelona historical-only stations.
SELECT city, COUNT(*) AS stations, SUM(observed_in_current_snapshot) AS in_current_snapshot,
       SUM(CASE WHEN capacity IS NULL THEN 1 ELSE 0 END) AS missing_capacity
FROM stations GROUP BY city ORDER BY city;

-- 3. History snapshots and row counts per city.
SELECT city, COUNT(DISTINCT collected_at) AS snapshots, COUNT(*) AS observations,
       MIN(collected_at) AS first_collected_at, MAX(collected_at) AS latest_collected_at
FROM station_status_history GROUP BY city ORDER BY city;

-- 4. Duplicate stations (expect zero rows).
SELECT city, station_id, COUNT(*) FROM stations GROUP BY city,station_id HAVING COUNT(*)>1;

-- 5. Duplicate station-status records (expect zero rows).
SELECT city,station_id,collected_at,COUNT(*) FROM station_status_history
GROUP BY city,station_id,collected_at HAVING COUNT(*)>1;

-- 6. Orphan history (expect zero).
SELECT COUNT(*) AS orphan_status_rows FROM station_status_history h
LEFT JOIN stations s ON h.city=s.city AND h.station_id=s.station_id
WHERE s.station_id IS NULL;

-- 7. SQLite FK violations (expect no rows). Foreign keys enabled by the Python loader.
PRAGMA foreign_key_check;

-- 8. Missing capacity and TTL=0 preserved.
SELECT (SELECT COUNT(*) FROM stations WHERE capacity IS NULL) AS null_capacity,
       (SELECT COUNT(*) FROM station_status_history WHERE status_ttl_seconds=0) AS zero_ttl;

-- 9. Latest collection per city.
SELECT city,collected_at,stations_reporting,bikes_available,docks_available
FROM vw_city_availability_aggregates ORDER BY city;

-- 10. SQLite database page size / page count (size = page_count*page_size).
PRAGMA page_count;
PRAGMA page_size;

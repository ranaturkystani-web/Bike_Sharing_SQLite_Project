# Provenance Audit of Submitted CSV Outputs

This audit compares the report's claims with the files in the submitted ZIP **without changing any values**.

| Output table | Rows | Nonblank `source_provider` | Nonblank `discovery_url` | Nonblank `info_source_url` | Nonblank `status_source_url` |
|---|---:|---:|---:|---:|---:|
| `stations_clean.csv` | 4,579 | 0 | 2,058 | 4,577 | 4,577 |
| `station_status_history_clean.csv` | 39,600 | 0 | 2,592 | 8,693 | 8,693 |
| `station_status_current_snapshot.csv` | 4,577 | 0 | 2,058 | 4,577 | 4,577 |

`source_provider` is entirely blank in these saved CSVs. Historical `discovery_url` and the two feed-URL fields are incomplete in the older collected snapshots. The schema **contains** these columns; it is inaccurate to say that *every row has a value* for all of them.

### Why the missing metadata matters

The most recent raw JSON snapshots may provide a matching feed URL, while many of the older CSV-only snapshots do not carry full collection metadata. The cleaning code only enriches a row from available time-matched raw JSON metadata. Its lack of a fallback prevents fabricating row-level acquisition evidence.

### Current decision

1. **No historic source-provider field or collection URL was invented.** Missing remains missing.
2. The report now states that provenance fields are available where supplied by the archived collection or matching raw snapshot, and otherwise are null.
3. Operator names and discovery endpoints for each city are documented separately in `docs/SOURCES_AND_LICENSES.md` as a **reference directory**, not evidence that those values were present in every historical snapshot.
4. If the assessment requires complete per-row provenance, an owner should approve a documented backfill method, rerun the cleaning code, SQLite load, tests and report/slide validation, then replace the old outputs together.

This gap is **not** a Pandera failure; the saved validation report lists PASSED. Whether to make those fields mandatory is a project/data-provenance design decision that needs review.

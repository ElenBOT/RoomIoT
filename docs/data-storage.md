# Data storage

## Database

All history is in one SQLite file: `data/sensord/history.db` (journal mode `delete`).

| Table | Columns | Contents |
|---|---|---|
| `readings` | `ts, ref, value`, PK `(ref, ts)` | Numeric raw and derived readings. `ref` = `<sensor>.<key>`, e.g. `aht20.temp` |
| `readings_text` | `ts, ref, text` | Text derived readings, e.g. `ens160.air_quality` = "Good" |
| `rollups_5m` | `bucket, ref, avg, min, max, count` | 300 s buckets |
| `rollups_1h` | same | 3600 s buckets |
| `rollups_6h` | same | 21600 s buckets |
| `computed_readings` | `ts, ref, value` | Materialized computed dashboard metrics, `ref` = `page:<dashboard>.<metric>` |
| `computed_text` | `ts, ref, text` | Text computed metrics |
| `formula_hashes` | `ref, hash, updated_ts` | Hash of each computed/derived formula, to detect changes |
| `rollup_meta` | `key, value` | Internal bookkeeping |

`ts` and `bucket` are Unix seconds.

## Rollups and tier choice

Long ranges would return too many raw points, so plots read rollups. `choose_tier()` picks the
**coarsest** tier that still gives at least `max_pts` buckets (default 1000) in the requested range;
otherwise raw rows are used.

| Range | Typical tier |
|---|---|
| up to about 1 day | raw |
| about 7-30 days | 5 min |
| about 180 days | 1 h |
| about 1-2 years | 6 h |

Each rollup bucket keeps average, min and max, so the optional min-max **Band** in Plot settings can be drawn on rollup views.
Rollups are updated when new samples arrive and cached in memory; the cache is dropped when the database file changes.

## Retention

`HISTORY_DAYS = 730`. `rollups.prune_old()` deletes rows older than 730 days from all reading, computed and rollup tables.
It runs from `sensorpipe` every 500 pipeline runs.

## Computed metrics

Computed dashboard metrics (`def compute(sensors)`) are evaluated and stored in `computed_readings` with the
namespace `page:<dashboard id>.<metric id>`, and get their own rollups.
The formula hash is stored in `formula_hashes`. When a formula changes, the UI asks **"Recompute past data?"**;
the recompute runs as a background job (`POST /hub/recompute`, progress via `GET /hub/recompute/<job>`).
The same prompt exists for changed derived readings.

## Sizes (measured 2026-12-25, 12.25 days of data)

| Table | Rows | Bytes incl. index |
|---|---|---|
| `readings` | 193,482 | 11.5 MB (about 59 B/row) |
| `readings_text` | 17,299 | 1.3 MB |
| `computed_readings` | 52,418 | 4.5 MB |
| `rollups_5m` | 49,162 | 3.9 MB |
| `rollups_1h` | 4,116 | 0.3 MB |
| `rollups_6h` | 697 | 0.07 MB |
| **file** | | **21.5 MB** |

- About 15,800 numeric rows per day for all sensors together, i.e. roughly 0.9 MB/day for `readings`.
- The whole database grows by about 1.7 MB/day with computed metrics and rollups included.
- The storage estimates in the UI use the measured bytes per row and add about 30 % for rollups (`ROLLUP_OVERHEAD = 1.30`).

## Other stored files

| File | Contents |
|---|---|
| `data/sensor_prefs.json` (+ `.bak`) | Sensor user settings |
| `data/pages.json` (+ `.bak`) | Dashboards |
| `data/controller_prefs.json` | Control settings |
| `data/detectors/` | Detector `.py` files (shared and per dashboard) |
| `data/ctl.db` | IR control state, rules and log (dry-run) |
| `data/sensord/` | Plugin builds, `sensord.conf`, logs |
| `/run/sensor_ctx/<id>.json` | RAM pool (latest sample only, lost on restart) |

`data/` is in `.gitignore`.

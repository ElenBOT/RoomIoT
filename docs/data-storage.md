# Data storage

## Database

All history is in one SQLite file: `data/sensord/history.db`, opened via `roomiot/db.py` in **WAL mode**
(`PRAGMA journal_mode=WAL`, `PRAGMA synchronous=NORMAL`, `PRAGMA temp_store=MEMORY`, `PRAGMA busy_timeout=30000`,
schema version `PRAGMA user_version = 3`).

| Table | Columns | Contents |
|---|---|---|
| `readings` | `ts, ref, value`, PK `(ref, ts)` | Numeric raw and derived readings. `ref` = `<sensor>.<key>`, e.g. `aht20.temp` |
| `readings_text` | `ts, ref, text`, PK `(ref, ts)` | RLE change-only text derived readings, e.g. `ens160.air_quality` = `"Good"` |
| `rollups_5m` | `bucket, ref, avg, min, max, count` | 300 s buckets |
| `rollups_1h` | same | 3600 s buckets |
| `rollups_6h` | same | 21600 s buckets |
| `computed_readings` | `ts, ref, value`, PK `(ref, ts)` | Materialized computed dashboard metrics, `ref` = `page:<dashboard>.<metric>` |
| `computed_text` | `ts, ref, text`, PK `(ref, ts)` | RLE change-only text computed metrics |
| `history_recent` | `kind, ts, ref, val` | Live rows (all four reading tables) staged since the last merge |
| `formula_hashes` | `ref, hash, updated_ts` | Hash of each computed/derived formula, to detect changes |
| `rollup_meta` | `key, value` | Internal bookkeeping |

`ts` and `bucket` are Unix seconds.

## RAM write batching and read-time flush

To reduce SD card write amplification, `roomiot/sensorpipe.py` buffers incoming numeric and text rows in RAM
and flushes them to `history.db` in a single transaction every `ROOMIOT_FLUSH_S` seconds (default **10 s**,
`0` writes immediately). Buffered rows are also flushed cleanly on `SIGTERM` / `SIGINT` and via `atexit`.

To prevent newly polled readings from lagging behind in charts or exports, every `history.db` read path
(`page_query.py`, `export.py`, `pageapi.py`, `driverapi.py`, `localapi.py`, and `Pipe.history()`) calls
`sensorpipe.flush_if_buffered(db_path)` immediately before opening a read-only connection. When the RAM buffer
is empty, `flush_if_buffered()` is a fast no-op.

## Low-write staging

Every main table is indexed by `(ref, ts)`, so each ref's newest rows live on their own 4 KiB index page.
Writing one sample of ~17 numeric refs plus three rollup tiers straight into those tables dirtied about
70 pages, and closing the connection checkpointed them again: roughly 0.6 MB per minute.

The service (`db.LiveWriter`) now avoids that:

- Each flush commits its rows to `history_recent`, a small append-only table, so a commit touches about
  one or two pages. Computed metrics are still evaluated on every flush and the SSE event is unchanged.
- The writer connection stays open, so the WAL is checkpointed every 1000 pages instead of after every
  commit. It uses `PRAGMA synchronous=FULL`, so every commit is durable as before.
- `db.open_ro()` shows staged rows together with the main tables, and rollup readers add the buckets
  those rows affect. Results are identical to direct writes.
- Staged rows move into the main tables, with their rollups, in one transaction every `ROOMIOT_MERGE_S`
  seconds (default **1800**), when 3000 rows are staged, and when the service stops. Any other writer
  (recompute, rename, prune) merges them first. Duplicate or late rows also go in directly.
  `ROOMIOT_MERGE_S=0` turns staging off.
- After a crash the staged rows are safe in the database and are visible at the next start.

External tools that read `history.db` directly while the service runs will not see the staged rows.
Stop the service or read a copy made with `python3 -m roomiot.db backup`, which merges them.

## RLE change-only text storage

Text readings (`readings_text` and `computed_text`) are stored with **run-length encoding (RLE)**: a new row is
inserted only when the text value for a `ref` changes from the previous stored value. On read, the latest row
at or before a timestamp carries forward until the next change. Schema migration `user_version = 2` compacted
existing duplicate text rows in place, cutting text table size by over 95 % for mostly-steady labels such as
`"Good"` / `"Moderate"`.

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
Rollups are refreshed when staged rows merge (readers include staged rows until then) and cached in memory; the cache is dropped when the database file changes.

## Retention and backups

- **Retention:** `HISTORY_DAYS = 730`. `rollups.prune_old()` deletes rows older than 730 days from all reading,
  computed and rollup tables. It runs from `sensorpipe` every 500 pipeline runs.
- **Online backup:** `python3 -m roomiot.db backup <dest>` uses SQLite's online backup API, safe while the
  service is running in WAL mode.

## Computed metrics

Computed dashboard metrics (`def compute(sensors)`) are evaluated and materialized in `computed_readings` /
`computed_text` with the namespace `page:<dashboard id>.<metric id>`, and get their own rollups.

Each computed metric has an optional `schedule` controlling when it updates:
- `{"mode": "on_change"}` (default): dependency-driven via `rollups.on_new_samples()` whenever an input sensor or upstream computed metric changes.
- `{"mode": "interval", "interval_s": <int >= 10>}`: NTP/wall-clock aligned grid (`floor(now / interval_s) * interval_s`), evaluated by `rollups.run_scheduled_computed()` from `sensorpipe`.
- `{"mode": "daily", "times": ["HH:MM", ...]}`: evaluated at one or more local Asia/Taipei (UTC+8) wall-clock times per day (`24:00` normalizes to `00:00`), with automatic catch-up of the latest missed slot after restart.

The formula hash (including any non-default schedule) is stored in `formula_hashes`. When a formula or schedule changes, the UI asks **"Recompute past data?"**;
the recompute runs as a background job (`POST /hub/recompute`, progress via `GET /hub/recompute/<job>`).
For `interval` and `daily` metrics, recompute evaluates only the aligned wall-clock schedule timestamps rather than every raw sample.
The same prompt exists for changed derived readings.

## Storage footprint

- Numeric readings average roughly **59 B/row** (including index), or ~0.9 MB/day across 4 sensors (~15,800 rows/day).
- Text readings (`readings_text`, `computed_text`) store only state transitions via RLE, typically a few dozen
  rows per day rather than one row per sample.
- The storage estimates in the UI use the measured bytes per numeric row and add about 30 % for rollups
  (`ROLLUP_OVERHEAD = 1.30`).

## Other stored files

| File | Contents |
|---|---|
| `data/sensor_prefs.json` (+ `.bak`) | Sensor user settings |
| `data/pages.json` (+ `.bak`) | Dashboards |
| `data/alerts.json` (+ `.bak`) | Threshold alert rules and event history |
| `data/controller_prefs.json` | Control settings |
| `data/detectors/` | Detector `.py` files (shared and per dashboard) |
| `data/ctl.db` | IR control state, rules and log (dry-run) |
| `data/sensord/` | Plugin builds, `sensord.conf`, logs, `history.db` (+ `-wal`/`-shm`) |
| `/run/sensor_ctx/<id>.json` | RAM pool (latest sample only, lost on restart) |

`data/` is in `.gitignore`.

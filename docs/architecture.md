# RoomIoT architecture and maintenance guide

This document describes how RoomIoT works internally: processes, modules, storage, data flow,
real-time updates, MQTT ingestion, alerting, security, and how to extend and operate it.
It is written for maintainers and future refactoring work. User-facing guides are linked from the
[documentation index](README.md) and the [root README](../README.md).

It reflects the code after the phased overhaul (SQLite WAL and RAM write batching, schema
versioning, ETag caching, SSE live events, the `pages.py` split, shared frontend helpers,
MQTT LWT / QoS 1 / optional auth, threshold alerts and the optional write token).

Contents:

1. [System overview and high-level architecture](#1-system-overview-and-high-level-architecture)
2. [Repository and module map](#2-repository-and-module-map)
3. [Storage engine and data lifecycle](#3-storage-engine-and-data-lifecycle)
4. [Metrics, dashboards and export pipeline](#4-metrics-dashboards-and-export-pipeline)
5. [Real-time updates and HTTP caching](#5-real-time-updates-and-http-caching)
6. [MQTT ingestion, LWT and client SDKs](#6-mqtt-ingestion-lwt-and-client-sdks)
7. [Alerting engine and security model](#7-alerting-engine-and-security-model)
8. [Extension guides](#8-extension-guides)
9. [Testing, CI and operations](#9-testing-ci-and-operations)
10. [Known inconsistencies and technical debt](#10-known-inconsistencies-and-technical-debt)

---

## 1. System overview and high-level architecture

RoomIoT runs as **one Python process** (`roomiot/server.py`, started by `room-iot.service`, port 8080)
plus a **C acquisition daemon** (`sensord`) that the Python process starts as a child. The backend uses
only the Python standard library; the browser UI is plain HTML, CSS and JavaScript with no build step.

```text
  Local sensors (I2C, ...)                 Remote nodes (MCU / other SBC)
        |                                          |
        v                                          | MQTT 3.1.1 (Mosquitto broker)
  sensord (C): one child per sensor                v
  loads drivers/<id>/driver.c plugin        roomiot/mqttsub.py  (LWT /availability, /meta)
        |                                          |
        | writes latest sample                     | writes same file format
        v                                          v
  +-------------------------------------------------------+
  |  RAM pool: /run/sensor_ctx/<sensor_id>.json (tmpfs)   |
  +-------------------------------------------------------+
        |
        | polled once per second (mtime change)
        v
  roomiot/sensorpipe.py  Pipe
    - raw readings + per-sensor def derive(raw)  (derivepy.py)
    - RAM write buffer, flushed every ROOMIOT_FLUSH_S seconds (default 10)
        |
        +--------------------+-------------------------+
        |                    |                         |
        v                    v                         v
  SQLite history.db     rollups.on_new_samples    alerts.evaluate
  (WAL, user_version=3)  - rollups 5m/1h/6h        (threshold / offline rules,
  readings               - materialized computed    webhook POST in a thread)
  readings_text (RLE)      metrics
  computed_*               (rollups.py)
  rollups_*
        ^                    |
        |                    v
        |              events.BUS  "sample"  (after each flush)
        |                    |
        |                    v
  +---------------------------------------------------------------+
  | roomiot/server.py   stdlib ThreadingHTTPServer, port 8080     |
  |  static/ files: weak ETag + 304, HTML with server-rendered nav |
  |  /api/*  localapi.py        /hub/*  driverapi, pageapi, ...    |
  |  /hub/events  SSE stream    /ctl/*  IR control (dry-run)       |
  |  API responses: Cache-Control: no-store                       |
  +---------------------------------------------------------------+
        |
        v
  Browser UI (static/)
    dom.js (shared helpers, toast)   live-events.js (SSE + visibility-aware fallback)
    home*.js, page.js, sensors.js, page-editor.js, download-modal.js, nav.js
```

Key design choices:

- **One sample, one timestamp.** Every reading produced from one sensor sample (raw and derived) is
  stored with that sample's own Unix timestamp. Different sensors are never forced onto a shared
  time grid in storage.
- **The RAM pool decouples acquisition from storage.** `sensord` plugins and the MQTT subscriber both
  write `/run/sensor_ctx/<id>.json` in the same schema, so everything downstream is transport-agnostic.
- **Storage keeps the raw truth; presentation reshapes it.** Rollups, chart tiers and the download
  alignment options (`raw`, `1m`, `5m`, `1h`) are computed at read time from the stored rows.
- **Configuration is layered.** Hardware facts live in read-only driver folders in git; user choices
  live in JSON files under `data/` (ignored by git).

---

## 2. Repository and module map

### Directories

| Path | Responsibility |
|---|---|
| `roomiot/` | Python backend (HTTP server, pipeline, storage, MQTT, alerts) |
| `roomiot/ctl/` | Older IR-AC control API (`/ctl/*`), dry-run sender, rules, its own SQLite `data/ctl.db` |
| `static/` | Web UI: HTML pages, CSS, JavaScript |
| `sensord/` | C acquisition daemon, plugin runtime (`sensor_rt.c`), plugin templates, C tests, `build.sh` |
| `drivers/<id>/` | Sensor driver package: `manifest.json` + `driver.c` (aht20, aht21, bh1750, dht11, ens160, virtual) |
| `controllers/` | Control manifests (hardware facts for controls) |
| `sensors/` | Older `sensors/<id>.json` definitions, still read for the legacy output devices (IR LED, RF 433 MHz) |
| `clients/python/`, `clients/arduino/` | MQTT publisher SDKs for remote nodes |
| `examples/mqtt_publisher/` | Standalone reference MQTT publisher |
| `docs/` | Documentation |
| `tests/` | Python `unittest` files and JavaScript tests (node) |
| `tools/` | Small helper scripts (I2C read check) |
| `.github/workflows/ci.yml` | GitHub Actions CI |
| `data/` | Runtime state, created on first start, not in git |

### Backend modules (`roomiot/`)

| Module | Lines | Responsibility |
|---|---:|---|
| `server.py` | 893 | HTTP server: static files with ETag/304, server-rendered top navigation, route dispatch to `/api`, `/hub`, `/ctl`, SSE endpoint, optional write token, clean shutdown on SIGTERM/SIGINT |
| `paths.py` | 10 | `ROOT` (project root) so modules find `static/`, `data/`, `drivers/` |
| `db.py` | 157 | `open_rw` / `open_ro` context managers that always close the connection, WAL pragmas, `SCHEMA_VERSION = 2`, `migrate_history_db()`, `backup_sqlite()`, CLI `python3 -m roomiot.db backup` |
| `sensorpipe.py` | 432 | `Pipe`: watches the RAM pool, runs derived readings, buffers rows in RAM, flushes to `history.db`, calls rollups and alerts, publishes SSE `sample` |
| `rollups.py` | 1168 | Rollup tables, RLE text inserts and compaction, materialized computed metrics, retention (`prune_old`), tier choice, background recompute jobs, startup backfill |
| `drivers.py` | 1149 | Driver manifests merged with user preferences (`effective_all()`), derived readings per sample |
| `driverapi.py` | 451 | `/hub/drivers*` routes (prefs, preview, test read, remove, per-sensor export) |
| `hardware.py` | 394 | Generic connection settings: manifest defaults + user overrides |
| `sensorbuild.py` | 414 | Compiles driver C plugins with gcc, writes `sensord.conf`, talks to `sensord`, locates the RAM pool |
| `sensordapi.py` | 264 | `/hub/sensord*`, `/hub/ctx*` routes; `boot()` starts plugins, the `Pipe` and the MQTT subscriber |
| `mqtt311.py` | 205 | Minimal MQTT 3.1.1 client: CONNECT with optional auth and LWT, publish/subscribe QoS 0/1, PUBACK |
| `mqttsub.py` | 428 | Subscriber thread for MQTT sensors; writes pool files; offline timeout and LWT handling |
| `derivepy.py` | 384 | Restricted Python for `def derive(raw)` |
| `computepy.py` | 999 | Restricted Python for `def compute(sensors)`, including history helpers |
| `mathexpr.py` | 261 | Safe math expression evaluator (legacy expression formulas) |
| `pages.py` | 78 | Facade that re-exports `page_schema`, `page_query` and `export` for compatibility |
| `page_schema.py` | 939 | Dashboard schema: validation, ID rules, defaults, CRUD on `data/pages.json` |
| `page_query.py` | 746 | Dashboard series queries, reactive computed series, metric catalog, storage and dependency stats |
| `depgraph.py` | 368 | Read-only metric dependency graph and configuration hints |
| `export.py` | 466 | CSV/TXT export for dashboards and sensors with `align=raw\|1m\|5m\|1h` and RLE forward-fill |
| `pageapi.py` | 609 | `/hub/pages*`, `/hub/detectors*`, `/hub/recompute*` routes; publishes SSE `config` |
| `detectors.py` | 573 | Sandboxed Python detectors attached to dashboards |
| `alerts.py` | 446 | Threshold and offline alert rules, hysteresis, cooldown, webhook delivery, `/hub/alerts*` |
| `events.py` | 82 | `EventBus`: thread-safe SSE pub/sub with bounded per-client queues; global `BUS` |
| `localapi.py` | 192 | Read-only `/api/*` for the room sensor (AHT20) |
| `controllers.py` | 143 | Controls list and `data/controller_prefs.json` |
| `hubinfo.py` | 290 | `GET /hub/status` system and network status for Home |
| `devreg.py` | 512 | Device registry `devices.json` and settings |
| `metrics.py` | 166 | Stdlib-only Prometheus `/metrics` (0.0.4) exposition (uptime, DB size, pipe buffer/flushes, SSE, MQTT, alerts, sensors) |
| `sdnotify.py` | 64 | Stdlib-only systemd `sd_notify` helper (`READY=1`, `WATCHDOG=1`, `STOPPING=1` over `NOTIFY_SOCKET`) |
| `acdev.py`, `ac_detect.py` | 121 / 376 | AC-run detection for `GET /api/ac` |

### Frontend modules (`static/`)

| File | Lines | Responsibility |
|---|---:|---|
| `dom.js` | shared | Shared helpers exposed as `window.RoomIoTDom`: `el`, `fmtVal`, `ago`, `apiJson`, `toast`, `getToken`, `setToken`, `authFetch` |
| `live-events.js` | 173 | `window.RoomIoTLive`: one shared `EventSource` on `/hub/events`, debounce, reconnect backoff, polling fallback, pauses while the tab is hidden |
| `common.js` / `common.css` | 1607 / 471 | Shared page chrome and widgets |
| `nav.js` / `nav.css` | 351 / 82 | Top navigation behaviour (the nav markup itself is rendered by the server) |
| `home.js`, `home-pages.js` | 794 / 254 | Home page lists (sensors, dashboards, controls) |
| `page.js` | 2374 | Dashboard view: metric cards, plots, range selection |
| `page-editor.js` | 2388 | Manage dashboards: metrics, plots, layouts, detectors; Ctrl/Cmd+S save, Esc |
| `sensors.js` | 1441 | Manage sensors: prefs, derived readings; Ctrl/Cmd+S save, Esc |
| `sensors-client.js` | 160 | Browser client for `/hub/drivers` and `/hub/drivers/<id>/series` |
| `charttypes.js`, `charttypes-editor.js` | 516 / 293 | Plot types: styled lines, bars, pie and text blocks, and their editor controls |
| `download-modal.js` | 416 | Shared download dialog: range, columns, format, interval (`raw`, `1m`, `5m`, `1h`) |
| `derive.js`, `datasrc.js` | 146 / 208 | Browser-side formula helpers and data sources |
| `shared-ui.js`, `list-reorder.js`, `about-help.js`, `fonts.js`, `i18n.js` | | Shared widgets, drag reorder, About popups, fonts |

Pages: `home.html`, `page.html?id=<dashboard>`, `sensors.html`, `page-editor.html`, `controllers.html`,
`ir-ac.html`. `/` serves `home.html`; `/settings.html` and `/overview.html` redirect to Home.

---

## 3. Storage engine and data lifecycle

### 3.1 Layered configuration

| Layer | Location | Written by | In git |
|---|---|---|---|
| Driver package | `drivers/<id>/manifest.json`, `drivers/<id>/driver.c` | Developer | yes |
| Sensor preferences | `data/sensor_prefs.json` (+ `.bak`) | Sensors page (`PUT /hub/drivers/<id>/prefs`) | no |
| Dashboards | `data/pages.json` (+ `.bak`) | Dashboard editor (`/hub/pages`) | no |
| Alert rules and history | `data/alerts.json` | `/hub/alerts` | no |
| Control preferences | `data/controller_prefs.json` | `PUT /hub/controllers` | no |
| Device registry | `devices.json` | `PUT /hub/devices` | yes (local edits may exist) |
| Detector code | `data/detectors/` | `/hub/detectors` | no |

The effective sensor configuration is the manifest merged with the user's preferences
(`drivers.effective_all()`). JSON files are written atomically (temporary file + `os.replace`), and the
previous version is kept as `.bak` for prefs and dashboards.

### 3.2 `history.db` schema

All history lives in `data/sensord/history.db`. Timestamps (`ts`, `bucket`) are Unix seconds.

| Table | Columns | Contents |
|---|---|---|
| `readings` | `ts, ref, value REAL`, PK `(ref, ts)` | Numeric raw and derived readings; `ref` = `<sensor>.<key>` |
| `readings_text` | `ts, ref, text`, PK `(ref, ts)` | Text derived readings, stored RLE (change points only) |
| `computed_readings` | `ts, ref, value`, PK `(ref, ts)` | Materialized numeric computed dashboard metrics; `ref` = `page:<dashboard>.<metric>` |
| `computed_text` | `ts, ref, text`, PK `(ref, ts)` | Materialized text computed metrics, stored RLE |
| `rollups_5m` / `rollups_1h` / `rollups_6h` | `bucket, ref, avg, min, max, count`, PK `(ref, bucket)` | Pre-aggregated numeric series (300 s, 3600 s, 21600 s) |
| `history_recent` | `kind, ts, ref, val` (no index) | Live rows staged between merges (see 3.4) |
| `formula_hashes` | `ref, hash, updated_ts` | Hash of each derived/computed formula, to detect changes |
| `rollup_meta` | `key, value` | Bookkeeping (`rollups_v1`, `schema_v2_ts`) |

**Schema versioning.** `PRAGMA user_version` records the schema version; the current
`db.SCHEMA_VERSION` is **3**:

- 1: base tables listed above.
- 2: RLE text storage for `readings_text` / `computed_text`, plus WAL mode.
- 3: `history_recent` staging table (additive; existing tables are untouched).

`rollups.ensure_tables()` calls `db.migrate_history_db()`, which creates missing tables and advances
`user_version`. It returns immediately when the database is already at `SCHEMA_VERSION`.

### 3.3 SQLite WAL mode and connection handling

Every read-write connection opened through `db.open_rw()` applies:

```sql
PRAGMA busy_timeout=<max(5000, timeout*1000)>;
PRAGMA journal_mode=WAL;
PRAGMA synchronous=NORMAL;
PRAGMA wal_autocheckpoint=1000;
PRAGMA temp_store=MEMORY;
```

Read connections (`db.open_ro()`) open the file with URI `mode=ro` and `PRAGMA query_only=ON`.
Both helpers are context managers that **always close** the connection; Python's own
`with sqlite3.connect(...)` only commits or rolls back and leaves the handle open until garbage
collection.

Why this matters on an embedded SBC:

- In the default rollback-journal mode with `synchronous=FULL`, every commit creates, fsyncs and
  deletes a journal file, and readers can block writers. On a MicroSD card this multiplies the
  number of flash writes and wears the card faster.
- In WAL mode commits append to `history.db-wal` and are checkpointed back in batches; with
  `synchronous=NORMAL` SQLite does not fsync on every commit (it syncs at checkpoints). A power loss
  can lose the last transactions but cannot corrupt the database.
- WAL lets chart and export readers run while the pipeline writes.

### 3.4 RAM write batching and clean shutdown

`sensorpipe.Pipe` polls the RAM pool once per second. New rows are **not** written immediately:

1. `Pipe._history()` appends numeric rows and text rows to in-memory buffers.
2. `Pipe.flush()` writes the whole buffer in **one transaction**: `INSERT OR REPLACE` into
   `readings`, RLE inserts into `readings_text`, then `rollups.on_new_samples()` (rollups and
   computed metrics). After the commit it publishes the SSE `sample` event.
3. A flush happens when the buffer is due (`ROOMIOT_FLUSH_S`, default **10** seconds; `0` writes
   immediately). If a flush fails, the rows are put back into the buffer and retried.
4. Every `history.db` read path (`page_query.py`, `export.py`, `pageapi.py`, `driverapi.py`,
   `localapi.py`, and `Pipe.history()`) calls `sensorpipe.flush_if_buffered(db_path)` before opening
   a read-only connection, so charts, series, and exports see freshly polled readings immediately
   without waiting for the next timer tick. When the buffer is empty, `flush_if_buffered()` is a no-op.
5. On `SIGTERM`/`SIGINT`, `server.py` sends `STOPPING=1` via `sdnotify`, closes SSE clients, and calls
   `PIPE.stop()`, which joins the watcher thread and flushes. An `atexit` hook also flushes on normal
   interpreter exit.

Consequences to keep in mind:

- A hard kill (`SIGKILL`, power loss) loses at most the rows buffered since the last flush.

Batching plus WAL turns many small per-sample commits into fewer grouped commits. On its own that is
not enough when sensors sample slower than the flush interval, because each flush still rewrites one
index page per ref and rollup tier.

**Low-write staging.** The service's pipeline writes through `db.LiveWriter`, one long-lived
connection (`synchronous=FULL`; closing a connection per flush used to force a checkpoint every time):

- New rows are appended to `history_recent` (no secondary index, so about one page per commit).
  Rollup updates are deferred.
- For each `(table, ref)` staged rows are always newer than the rows in the main table. A write that
  would break this merges everything first and continues directly in the same transaction.
- While staging, the writer and every `db.open_ro()` reader get TEMP views named like the main tables
  that concatenate both sides. Readers pin one snapshot. `db.recent_rollups()` computes the affected
  rollup buckets on demand for `rollups._rollup_rows_cached()` and `export._query_bucketed_numeric()`.
- `db.merge_recent()` moves staged rows home and updates rollups: every `ROOMIOT_MERGE_S` (default
  1800 s), at 3000 staged rows, on `Pipe.stop()`, and inside `db.open_rw()` and `db.backup_sqlite()`.
- Code that writes history must go through `db.open_rw()` (or `db.plain_writer()` plus
  `db.merge_recent()`); the live writer goes direct while such a writer is open. New read queries over
  a whole table (`GROUP BY ref`, `MAX(ts)`) should query `main.<table>` and the staging table
  separately, or use `ORDER BY ts DESC LIMIT 1`, to keep using the index.

### 3.5 RLE (run-length encoded) text storage

Text readings usually stay constant for long periods (for example an air-quality label or a light
state). `readings_text` and `computed_text` therefore store **only change points**:

- `rollups.insert_rle_text(db, table, ts, ref, text)` writes a row only when `text` differs from the
  latest stored state at or before `ts`. It handles same-timestamp overwrites and out-of-order
  inserts, and removes a following row that became redundant.
- `insert_rle_text_rows()` applies this to a batch, ordered by ref and time.
- `compact_rle_text()` removes consecutive identical rows from existing data (used once for the
  migration of older databases).

Reading RLE data back:

- **Carry-in.** `rollups.query_text_series(..., carry_in=True)` prepends the last state before the
  range start (placed at `frm_ts`) when no change point sits exactly at the start, so charts and
  KPIs are not blank across quiet periods.
- **`max_skew` exemption.** When a computed metric reads its inputs at time `t`, continuous inputs
  must be recent (`max_skew = max(180 s, 2 x largest sampling interval)`). RLE text inputs are exempt:
  an unchanged state is still valid however old its change point is
  (`rollups._eval_computed_at`, `page_query.compute_reactive_series`).
- **Retention anchors.** `prune_old()` deletes numeric rows older than the cutoff, but for each RLE
  ref it keeps the newest row older than the cutoff, so the state in effect at the cutoff is not lost.
- **Export expansion.** Downloads forward-fill RLE columns onto every output row (see section 4).

Numeric readings and numeric computed metrics are **not** RLE-encoded, so rollup averages and plots
stay correct.

### 3.6 Rollups, retention and backup

- `rollups.on_new_samples()` updates `rollups_5m`, `rollups_1h` and `rollups_6h` for numeric refs
  written in the flush, then re-evaluates computed metrics that depend on changed refs (in
  dependency order within a dashboard) and stores them in `computed_readings` / `computed_text`.
- `choose_tier()` picks the coarsest rollup tier that still yields at least `max_pts` buckets
  (default 1000) for the requested range; otherwise raw rows are used.
- On start, `ensure_backfill_async()` runs `backfill_all()` once in a background thread to fill
  missing rollups and materialize computed metrics that have no formula hash yet.
- **Retention:** `HISTORY_DAYS = 730`. `prune_old()` runs from the flush path when
  `Pipe.runs % 500 == 1`.
- **Online backup:** `db.backup_sqlite(src, dst)` uses SQLite's online backup API in small page
  steps, writes to a temporary file and renames it, so it is consistent while the service writes:

  ```sh
  python3 -m roomiot.db backup /path/to/history-backup.db            # default source: data/sensord/history.db
  python3 -m roomiot.db backup /path/to/copy.db /path/to/other.db    # explicit source
  ```

  Copying `history.db` alone with `cp` while WAL is active can miss committed data still in the
  `-wal` file; use the backup command instead.

---

## 4. Metrics, dashboards and export pipeline

Dashboards (called *pages* in code) are stored in `data/pages.json`. The former single module
`pages.py` is now split into three modules behind a compatibility facade:

| Module | Responsibility |
|---|---|
| `page_schema.py` | Validation and normalization of dashboards, ID rules (`ID_RE = ^[a-z0-9][a-z0-9_-]{0,63}$`, metric key and identifier patterns, colour patterns, layout icons), defaults, identifier migration, CRUD (`load_all`, `save_all`, `get_page`, `upsert_page`, `rename_and_upsert_page`, `delete_page`, `set_pages_nav`) |
| `page_query.py` | `metric_catalog()`, `query_page_data()` (series for plots, tier choice, latest values, stats), reactive computed series, `export_scope_keys()`, storage statistics and sensor dependency analysis |
| `depgraph.py` | `build()`: dependency graph nodes, edges and hints for `GET /hub/pages/<id>/graph` (drawn by `static/depgraph.js`) |
| `export.py` | `export_page_csv/txt`, `export_sensor_csv/txt`, `export_selection`, alignment handling |
| `pages.py` | Re-exports the public names of the three modules so existing imports (`import pages`) keep working |

### Metric tiers

| Tier | Source | Stored in |
|---|---|---|
| raw | Direct sensor reading from the driver manifest | `readings` |
| derived | Per-sensor `def derive(raw)` (number or string) | `readings` or `readings_text` |
| computed | Dashboard-level `def compute(sensors)` across one or more sensors | `computed_readings` or `computed_text` (materialized by `rollups.py`) |

Computed metrics support three update schedules (via the optional `schedule` field):

- **`on_change`** (default): evaluated by `rollups.on_new_samples()` whenever a referenced input changes.
- **`interval`** (`interval_s >= 10`): evaluated on an NTP/wall-clock aligned grid (`floor(now / interval_s) * interval_s`) by `rollups.run_scheduled_computed()` from `Pipe._loop()`, independent of raw arrival timing.
- **`daily`** (`times: ["HH:MM", ...]`): evaluated at one or more Asia/Taipei (UTC+8) wall-clock times per day (`24:00` normalizes to `00:00`), with automatic catch-up of the latest missed slot after restart.

Inputs are aligned by taking the latest sample at or before the evaluation time, with staleness protection
`max_skew = max(180 s, 2 x largest sampling interval)` for continuous inputs (RLE text inputs are
exempt; scheduled computed metrics contribute their schedule period — `interval_s` or `86400 s` for daily —
when referenced by another computed metric). Scheduled writes also cascade in topological order to any
`on_change` computed metric on the same dashboard that depends on them. `query_page_data()` reads
materialized computed series when they exist and falls back to computing the series reactively for
metrics that are not materialized yet.

When a formula or schedule changes, the stored hash in `formula_hashes` no longer matches and the UI offers
**Recompute past data?**. The recompute runs as a background job
(`POST /hub/recompute`, progress via `GET /hub/recompute/<job>`). Scheduled metrics recompute only at
their aligned wall-clock schedule timestamps rather than iterating every raw row.

### Export

Downloads are requested from the shared download dialog (`static/download-modal.js`):

- Dashboard: `GET /hub/pages/<id>/export?from=&to=&format=csv|txt&align=raw|1m|5m|1h&...`
- Sensor: `GET /hub/drivers/<id>/export?from=&to=&format=csv|txt&align=raw|1m|5m|1h&keys=`

An unknown `align` value returns HTTP 400. Behaviour per interval:

| `align` | Rows | Numeric columns | RLE text columns |
|---|---|---|---|
| `raw` (default) | Union of the real sample timestamps of the selected columns | Value only at its own sample time; empty otherwise | Forward-filled: each row shows the state in effect, seeded from the last change before `from` |
| `1m` | Equal 60 s buckets from the first to the last bucket that has data | Average of the samples in the bucket (computed from raw rows) | State in effect at the end of the bucket |
| `5m` | Equal 300 s buckets | Bucket average from `rollups_5m` when that ref has rollups, else averaged from raw rows | Same as `1m` |
| `1h` | Equal 3600 s buckets | Bucket average from `rollups_1h` when available, else raw rows | Same as `1m` |

Notes:

- Numeric columns are **not** forward-filled in any mode; a bucket without samples stays empty.
- Boolean metrics are exported from the bucket average with a 0.5 threshold.
- Computed metrics that are not materialized are taken from `query_page_data()` and bucketed in
  Python.
- CSV for dashboards starts with `ts` followed by the metric keys. Sensor CSV and both TXT formats
  also include a readable time column (Asia/Taipei). TXT files start with comment lines that include
  the interval label.
- The export builds the result in memory (`io.StringIO`) and sends it as one response.

---

## 5. Real-time updates and HTTP caching

### 5.1 Server-Sent Events

- `GET /hub/events` (`server.py` `_sse_events()`) subscribes to `events.BUS` and streams
  `text/event-stream`. It sends a `: connected` comment first and a `: keepalive` comment every
  `KEEPALIVE_S = 25` seconds. `HEAD` returns the headers only.
- Limits: at most 32 clients; a further client gets HTTP 503 with `Retry-After: 5`. Each client has a
  queue of 64 frames; when it is full the oldest frame is dropped, so a stalled tab can never block
  the pipeline.
- Events published:
  - `sample`: `{"ts", "sensors", "count"}`, published by `sensorpipe` after each successful flush.
  - `config`: `{"scope": "pages" | "drivers", "detail": ...}`, published by `pageapi.py` and
    `driverapi.py` after configuration changes.
- On shutdown `BUS.close_all()` wakes every stream so handler threads exit.

Client side, `static/live-events.js` (`window.RoomIoTLive`):

- `RoomIoTLive.subscribe(handler, {debounceMs, fallbackMs, events})` shares one `EventSource`
  across all subscribers on the page. Defaults: debounce 500 ms, fallback polling every 30 s.
- If the stream fails, it reconnects with exponential backoff (2 s doubling up to 30 s) and runs the
  fallback polling timer while disconnected.
- On `visibilitychange` to hidden, the stream is closed and timers stop; when the tab becomes
  visible again it reconnects and triggers a `visible` refresh.
- Current users: `home.js`, `home-pages.js`, `page.js`, `sensors.js`. Each keeps a plain
  `setInterval` fallback for the case where `live-events.js` is not loaded.

Because `sample` is published after a flush, live refreshes are grouped by the flush interval
(default 10 s) rather than arriving for every individual sample.

### 5.2 HTTP caching

| Response | Headers |
|---|---|
| Static non-HTML files (JS, CSS, fonts, images) | `ETag: W/"<mtime_ns>-<size>"`, `Cache-Control: no-cache` |
| HTML pages | `ETag: W/"<mtime_ns>-<len>-<sha256[:16] of rendered body>"`, `Cache-Control: no-cache` |
| Matching `If-None-Match` | `304 Not Modified` with the ETag |
| API responses (`/api`, `/hub`, `/ctl`) | `Cache-Control: no-store` (default in `_send()`) |

`no-cache` means the browser may store the file but must revalidate it; unchanged files cost only a
small 304 response. The HTML ETag includes a hash of the rendered body because the server injects the
top navigation (`inject_top_nav()`), which depends on the dashboard list and control visibility, not
only on the HTML file. Responses of at least 400 bytes are gzip-compressed when the client accepts it.

---

## 6. MQTT ingestion, LWT and client SDKs

Remote nodes publish to a local Mosquitto broker. `roomiot/mqttsub.py` runs a subscriber thread
(started from `sensordapi.boot()`) using the standard-library client `roomiot/mqtt311.py`.

Topics (default `<topic>` = `roomiot/sensors/<sensor_id>`, configurable per instance):

| Topic | Direction | Content |
|---|---|---|
| `<topic>` | node -> broker | Telemetry: flat JSON with the driver's reading keys, optional `ts` |
| `<topic>/meta` | node -> broker, retained | Descriptor sent when the node starts (model, node name, interval, readings) |
| `<topic>/availability` | node -> broker, retained | `"online"` after connect; `"offline"` as the node's Last Will |

Behaviour:

- The subscriber connects with `ROOMIOT_MQTT_USER` / `ROOMIOT_MQTT_PASS` when a user is set, and
  subscribes to the data, `/meta` and `/availability` topics with **QoS 1**. Incoming QoS 1
  publishes are acknowledged with PUBACK. Broker reconnects use exponential backoff up to 30 s.
- For each enabled MQTT instance it writes `/run/sensor_ctx/<id>.json` in the same schema as
  `sensord`, so `sensorpipe` stores MQTT samples exactly like local ones.
- After enabling, an instance is `waiting` until its first telemetry packet. It becomes
  **Disconnected** (pool `status: "error"`) when no message arrives within its offline timeout
  (`sampling.timeout_s`, default `max(180, 3 x interval)`), or immediately when a retained
  `"offline"` arrives on `/availability` (LWT).
- `mqtt311.Client` supports CONNECT username/password and will topic/payload/retain/QoS 0 or 1, so
  it can also be used by publishers.

Client SDKs:

- [clients/python/](../clients/python/): single-file publisher; registers the LWT by default
  (`lwt=True`), publishes `/meta` with QoS 1 and retained `"online"`.
- [clients/arduino/RoomIoTPublisher/](../clients/arduino/RoomIoTPublisher/): header-only Arduino /
  ESP32 library with LWT helpers and always-on and deep-sleep examples.
- Protocol reference: [mqtt-protocol.md](mqtt-protocol.md).

---

## 7. Alerting engine and security model

### 7.1 Alerts (`roomiot/alerts.py`)

Rules and the last 50 alert events are stored in `data/alerts.json` (override with
`ROOMIOT_ALERTS`). `sensorpipe.Pipe.poll()` calls `alerts.evaluate(res, docs=docs)` for every batch
of changed samples; exceptions there are swallowed so alerting can never stop data collection.

Rule fields:

| Field | Meaning |
|---|---|
| `id` | `^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$`, generated as `alert-<8 hex>` if omitted |
| `name` | Display name (required, up to 100 chars) |
| `enabled` | Default `true` |
| `metric_ref` | `<sensor>.<key>` for numeric rules; for `offline` the sensor id prefix is used |
| `op` | `>`, `>=`, `<`, `<=`, `==`, `!=`, `offline` |
| `threshold` | Finite number (required unless `op` is `offline`) |
| `hysteresis` | Default 0; for `>`/`>=` the rule recovers when value <= threshold - hysteresis, for `<`/`<=` when value >= threshold + hysteresis |
| `cooldown_s` | Default 1800, range 0 to 604800 |
| `webhook_url` | Optional `http://` or `https://` URL |
| `message_tpl` | Optional text with `{name}`, `{metric_ref}`, `{value}`, `{threshold}`, `{op}` |

Evaluation model:

- A rule fires on the transition into the triggered state and then becomes *active*. It stays active
  until the value recovers (hysteresis), so a value hovering around the threshold does not fire
  repeatedly. Cooldown additionally suppresses notifications that would repeat too soon.
- `offline` rules trigger when the sensor's pool document has `status == "error"` (sensor error,
  MQTT timeout or LWT offline) and recover when the status is `"ready"` again. They are evaluated
  only when that sensor's pool document is part of the current poll.
- Webhook delivery is an HTTP POST with a JSON payload
  (`rule_id, name, metric_ref, value, threshold, op, ts, message`), 5 s timeout, in a daemon thread.
  The result is recorded in the event (`webhook_ok`, `webhook_error`).
- Hysteresis/cooldown state is kept in memory and resets on service restart or rule update.

REST API:

| Method | Path | Action |
|---|---|---|
| GET | `/hub/alerts` | `{ok, rules, history}` |
| POST | `/hub/alerts` | Create a rule (201) |
| PUT | `/hub/alerts/<id>` | Update a rule |
| DELETE | `/hub/alerts/<id>` | Delete a rule |
| POST | `/hub/alerts/<id>/test` | Send a `[TEST]` webhook (dry run if no URL) |

Alert rules can also be managed from the compact Alerts panel on the Sensors page (add, edit, enable, test, delete, and recent events).

### 7.2 Security model

- The server listens on all interfaces and has **no login** by default. Keep it on a trusted LAN or
  private network.
- **Optional write guard:** when the environment variable `ROOMIOT_TOKEN` is set and non-empty,
  every `POST`, `PUT`, `DELETE` and `PATCH` must send either
  `Authorization: Bearer <token>` or `X-RoomIoT-Token: <token>`; otherwise the server answers
  `401` with `WWW-Authenticate: Bearer`. `GET`/`HEAD` are not guarded. The comparison uses
  `hmac.compare_digest`. The browser UI sends the token through `RoomIoTDom.authFetch`: write methods (`POST`, `PUT`, `DELETE`, `PATCH`) attach `X-RoomIoT-Token` when `sessionStorage` holds `roomiot_token`. If a write returns `401`, a compact prompt asks for the token, stores it in `sessionStorage` for that tab, and retries the request once. A second `401` clears the stored token and shows an error toast. `RoomIoTDom.apiJson` uses the same path. A reverse proxy can instead inject `Authorization: Bearer <token>` or `X-RoomIoT-Token: <token>` on mutating requests, so browsers never see the token.
- **Delete protection for stored data:** `/api/*` paths containing `delete`, `clear`, `reset`,
  `remove` or `wipe` return 403 on GET; non-GET methods on `/api/*` return 405.
- MQTT authentication is optional and configured on the broker plus `ROOMIOT_MQTT_USER` /
  `ROOMIOT_MQTT_PASS`. There is no TLS in `mqtt311.py`; keep the broker on localhost or a trusted
  network.
- Derived, computed and detector code runs in restricted Python interpreters. They guard against
  mistakes but are not a hardened sandbox.

---

## 8. Extension guides

### 8.1 Add a new sensor driver

1. Create `drivers/<id>/manifest.json` (id, model, transport, hardware fields, raw readings, default
   derived readings) and `drivers/<id>/driver.c` from the templates in `sensord/templates/`.
   Follow [driver-guide.md](driver-guide.md) for the manifest reference and the C plugin skeleton.
2. For an MQTT sensor, set the transport to `mqtt` and define the topic; no C acquisition is needed.
3. Restart the service (`sudo systemctl restart room-iot.service`). At start, `sensordapi.boot()`
   compiles changed plugins with gcc and rewrites `sensord.conf`.
4. Adjust name, interval and derived readings on the Sensors page; these are stored in
   `data/sensor_prefs.json`.
5. Add tests under `tests/` (see `tests/test_drivers.py`) and run the full suite.

### 8.2 Add a database schema migration

1. In `roomiot/db.py`, increase `SCHEMA_VERSION` (for example to 4) and document the new version in
   the module docstring.
2. In `migrate_history_db()`, add a step `if ver < 4:` that performs the change (new table, column,
   index or data rewrite) and then sets `PRAGMA user_version = 4`. Keep every step idempotent
   (`CREATE TABLE IF NOT EXISTS`, check columns before `ALTER TABLE`), because databases can arrive
   from any older version.
3. Add new table DDL to `_HISTORY_DDL` if fresh databases need it.
4. Take an online backup first (`python3 -m roomiot.db backup ...`), then add tests in
   `tests/test_phase1_infra.py` style that open an old-version database and check the migration.
5. Update the schema table in this document and in [data-storage.md](data-storage.md).

### 8.3 Add an API endpoint or a frontend view

Backend:

1. Put the handler in the module that owns the data (for example `pageapi.py` for dashboards,
   `driverapi.py` for sensors, `alerts.py` for alerts) and dispatch to it from `_hub()` in
   `server.py`.
2. Return JSON through the handler's `_send`/`_j` helpers so API responses keep
   `Cache-Control: no-store`.
3. Mutating methods are automatically covered by the optional `ROOMIOT_TOKEN` guard when they go
   through `do_POST`/`do_PUT`/`do_DELETE`. Make sure the path prefix is listed in `do_POST` and
   `do_DELETE`.
4. If a change should refresh open browsers, publish `_events.BUS.publish("config", {...})`.
5. Open SQLite through `db.open_ro` / `db.open_rw`.

Frontend:

1. Add the script to the page's HTML after `dom.js` (and `live-events.js` if it shows live data).
2. Use `RoomIoTDom.el`, `fmtVal`, `ago`, `apiJson` and `toast` instead of copying helpers.
3. For live updates call `RoomIoTLive.subscribe(refresh, {debounceMs, fallbackMs})` rather than a
   bare `setInterval`.
4. Keep UI text English and follow the "less UI" principle: no unnecessary labels or descriptions.

### 8.4 Add a new MQTT publisher device

1. Use the Python or Arduino client, or any MQTT 3.1.1 client.
2. Connect to the broker (with username/password if the broker requires it) and register the LWT:
   topic `<topic>/availability`, payload `offline`, retained.
3. After connecting, publish retained `"online"` to `<topic>/availability` and the retained
   descriptor to `<topic>/meta`.
4. Publish flat JSON readings to `<topic>`.
5. In RoomIoT, enable the MQTT sensor instance (or add a driver with transport `mqtt`) and make sure
   its topic matches. For deep-sleep nodes, raise the offline timeout above the sleep interval.
6. Test with `mosquitto_pub` as shown in [mqtt-protocol.md](mqtt-protocol.md).

---

## 9. Testing, CI and operations

### 9.1 Tests

```sh
CTL_NOSCHED=1 python3 -m unittest discover -s tests -p "test_*.py"
sh sensord/build.sh test            # C unit tests
node tests/test_nav.js              # JavaScript tests (node is not installed on every board)
```

`CTL_NOSCHED=1` prevents the IR rule scheduler from starting during tests. Tests that touch runtime
files should use temporary directories and the override variables (`ROOMIOT_PREFS`,
`ROOMIOT_DRIVERS`, `SENSORD_DATA`, `ROOMIOT_ALERTS`) so they never read or write the live `data/`.
`tests/test_english_only.py` checks that UI and documentation text is English.

### 9.2 CI

`.github/workflows/ci.yml` runs on pushes and pull requests to `main` with Python 3.11 and 3.12:

1. `python3 -m py_compile roomiot/*.py roomiot/ctl/*.py`
2. A privacy scan of tracked files for private network identifiers.
3. The Python unit tests listed explicitly in the workflow, with `CTL_NOSCHED=1`.

The CI list is explicit, so a newly added `tests/test_*.py` file must be added to the workflow to run
in CI.

### 9.3 Environment variables

| Variable | Default | Purpose |
|---|---|---|
| `DEV_PORT` | `8081` in code; service sets `8080` | HTTP listen port |
| `DEV_UPSTREAM` | `http://127.0.0.1:8080` | Legacy upstream used by AC detection fallback |
| `CTL_NOSCHED` | unset | Do not start the `/ctl` rule scheduler |
| `CTL_DATA` | `data/` | Control API data directory |
| `ROOMIOT_FLUSH_S` | `10` | Seconds between RAM buffer flushes to `history.db` (`0` = write immediately) |
| `ROOMIOT_MERGE_S` | `1800` | Seconds between merges of staged live rows into the main tables (`0` = write directly) |
| `ROOMIOT_DRIVERS` | `drivers/` | Driver folder (tests) |
| `ROOMIOT_PREFS` | `data/sensor_prefs.json` | Sensor preferences file (tests) |
| `SENSORD_DATA` | `data/sensord/` | sensord data directory, including `history.db` |
| `SENSOR_CTX_DIR` | `/run/sensor_ctx` (or under `XDG_RUNTIME_DIR`) | RAM pool directory |
| `SENSORD_AUTOSTART` | `1` | Start sensord and the pipeline at service start |
| `ROOMIOT_MQTT_HOST` | `127.0.0.1` | MQTT broker host |
| `ROOMIOT_MQTT_PORT` | `1883` | MQTT broker port |
| `ROOMIOT_MQTT_USER` | unset | MQTT username (enables authentication) |
| `ROOMIOT_MQTT_PASS` | unset | MQTT password (only used when a user is set) |
| `ROOMIOT_ALERTS` | `data/alerts.json` | Alert rules and history file |
| `ROOMIOT_TOKEN` | unset | Enables the write guard for POST/PUT/DELETE/PATCH |
| `HUB_DEVICES`, `HUB_SETTINGS`, `HUB_SENSORS` | `devices.json`, `dev_settings.json`, `sensors/` | Paths for registry, settings and older definitions |
| `SENSOR_TZ_MIN`, `SENSORS_WARM_TZ` | `480` | Time zone offset in minutes (Asia/Taipei) |
| `SENSORS_NOWARM` | unset | Skip warming the AC detection cache at start |

### 9.4 Service management

- Restart only the service: `sudo systemctl restart room-iot.service`. This restarts the web app,
  `sensord` and the plugins, and flushes buffered rows on SIGTERM.
- Do not reboot the board from scripts; on some boards a reboot needs a manual power cycle. See
  [deploy-and-operations.md](deploy-and-operations.md).
- Logs: `journalctl -u room-iot.service`.
- Prometheus metrics: `GET /metrics` (`text/plain; version=0.0.4`, `Cache-Control: no-store`) exposes
  `roomiot_up`, `roomiot_process_uptime_seconds`, `roomiot_db_size_bytes`, `roomiot_pipe_buffered_rows`,
  `roomiot_pipe_flushes_total`, `roomiot_pipe_flush_errors_total`, `roomiot_sse_clients`,
  `roomiot_mqtt_connected`, `roomiot_alert_rules_total`, `roomiot_alert_events_total`, and
  `roomiot_sensors_total{status="working|error|other"}`.
- Systemd integration: `roomiot/sdnotify.py` sends `READY=1` once listening, pings `WATCHDOG=1` at
  half of `WATCHDOG_USEC` when enabled, and sends `STOPPING=1` on clean shutdown (clean no-op when
  `NOTIFY_SOCKET` is unset).
- Backups: use `python3 -m roomiot.db backup <dst>` for `history.db`, and copy the JSON files in
  `data/` (`sensor_prefs.json`, `pages.json`, `alerts.json`, `controller_prefs.json`).
- Never commit runtime files (`data/`, `devices.json.bak`, logs) or local leftovers.

---

## 10. Known inconsistencies and technical debt

Found while writing this document; useful starting points for later clean-up:

- `server.py` still carries historical comments about an earlier development copy and a proxy.
- `static/sensors-client.js` `live()` uses a 15 s `setInterval` that is not paused for hidden tabs.
- `compact_rle_text()` opens its own `sqlite3.connect` instead of `db.open_rw()`.

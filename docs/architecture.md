# Architecture

## Processes

| Part | What it does |
|---|---|
| `sensord` (C, `sensord/`) | Started by the web app. Runs **one child process per sensor**. Each child loads that sensor's C plugin, calls `startup()` once and `acquire()` every sampling interval. |
| C plugins (`drivers/<id>/driver.c`) | Talk to the chip (I2C) and publish raw values. Compiled at service start when the source changed (`roomiot/sensorbuild.py`, gcc). |
| RAM pool (`/run/sensor_ctx/<id>.json`) | Latest sample of each sensor: `{id, ts, seq, status, values, raw, error}`. Plugins can read each other's file (the ENS160 reads `aht21.json`). |
| `roomiot/sensorpipe.py` | Watches the pool, runs the sensor's `def derive(raw)`, stores raw + derived values in SQLite. |
| `roomiot/server.py` | HTTP server on port 8080: static files from `static/`, `/api/*`, `/hub/*`, `/ctl/*`. Starts `sensord`. |
| `roomiot/rollups.py` | Rollup tables, materialized computed metrics, retention, background recompute jobs. |

All of this runs inside `room-iot.service`, so restarting the service restarts the web app, `sensord` and the plugins.

## Data flow

```mermaid
flowchart LR
  HW[Sensors on I2C0 / I2C1] --> PL[C plugin acquire]
  SD[sensord: one process per sensor] --> PL
  PL --> POOL["/run/sensor_ctx/ID.json (RAM pool)"]
  POOL --> PIPE[sensorpipe: raw + def derive raw]
  PIPE --> DB[(data/sensord/history.db)]
  DB --> RU[rollups 5m / 1h / 6h]
  DB --> CP[computed_readings]
  DB --> API[roomiot/server.py HTTP API :8080]
  RU --> API
  CP --> API
  API --> UI[Web UI: Home, dashboards, Manage sensors / dashboards / controls]
  MAN["drivers/ID/manifest.json"] --> SD
  PREFS["data/sensor_prefs.json"] --> SD
  PREFS --> PIPE
  PAGES["data/pages.json"] --> API
```

## Configuration layers

- **Driver packages** (read-only in the UI): `drivers/<id>/manifest.json` and `drivers/<id>/driver.c` for sensors, `controllers/<id>/manifest.json` for controls. The manifest defines the chip, default connection settings, editable connection fields, raw readings and default derived readings.
- **User settings** (written by the UI, not in git because `data/` is ignored):
  - `data/sensor_prefs.json`: sensor name, description, interval, enabled, order, connection overrides (`hardware`), wiring record (`pins`), derived readings.
  - `data/pages.json`: dashboards (metrics, plots, layouts, detectors, top-bar order and visibility).
  - `data/controller_prefs.json`: control name, enabled, shown on Home, order.
- `devices.json`: device registry (controls are listed here).

The effective connection is the manifest default merged with the user's `hardware` override. Python writes
it to `sensord.conf`; `sensord` starts each plugin with `SENSOR_CFG_*` environment variables, which the plugin
reads in `startup()` using `cfg_int()` and `cfg_str()`. A reload restarts only plugins whose configuration
changed, without recompiling. Future USB serial, BLE or MQTT drivers can declare their own fields in the
same generic dictionary; see [sensors and manifests](sensors-and-manifests.md#other-transports).

## Main files

| File | Role |
|---|---|
| `roomiot/drivers.py`, `roomiot/driverapi.py` | Manifests + prefs, `/hub/drivers` |
| `roomiot/sensordapi.py`, `roomiot/sensorbuild.py` | sensord control, plugin builds |
| `roomiot/derivepy.py` | Restricted Python for `def derive(raw)` |
| `roomiot/computepy.py` | Restricted Python for `def compute(sensors)` |
| `roomiot/pages.py`, `roomiot/pageapi.py` | Dashboards and `/hub/pages` |
| `roomiot/detectors.py` | Python detectors |
| `roomiot/controllers.py` | Controls list and prefs |
| `roomiot/localapi.py` | `/api/*` for the room sensor (AHT20) |
| `static/sensors.js`, `static/page-editor.js`, `static/controllers.js`, `static/home*.js`, `static/page.js` | Web UI pages |
| `static/about-help.js` | Renderer for the About popups (bold subtitles + bullets) |

## Web UI pages

| URL | Page |
|---|---|
| `/home.html` | Home: Sensors, Dashboards, Controls lists, System & network |
| `/page.html?id=<dashboard>` | A dashboard (e.g. `temp-humidity`, `air-quality`, `light`, `aht21-combo`) |
| `/sensors.html?id=<sensor>` | Manage sensors |
| `/page-editor.html` | Manage dashboards |
| `/controllers.html` | Manage controls (shell, under development) |
| `/ir-ac.html` | Control page, currently shows "Under development" |

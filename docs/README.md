# Room IoT documentation

Room IoT is a small room-monitoring web app on an Orange Pi Zero. C plugins read the sensors,
the readings are stored in SQLite, and a Python web server (`devserver.py`, `room-iot.service`, port **8080**)
serves the web UI and the HTTP API.

These files are a first draft (t154u). They overlap on purpose and will be merged later.
The in-page **About** popups give the same overview in short form.

## Index

| File | Contents |
|---|---|
| [architecture.md](architecture.md) | Processes, data flow, main files |
| [hardware-wiring.md](hardware-wiring.md) | Board, I2C buses, header pins, sensor addresses, IR and RF circuits |
| [sensors-and-manifests.md](sensors-and-manifests.md) | Driver folders, `manifest.json` fields, prefs, `def derive(raw)`, removing a sensor |
| [data-storage.md](data-storage.md) | SQLite schema, rollups, retention, computed metrics, measured sizes |
| [dashboards.md](dashboards.md) | Dashboards: metric tiers, plots, layouts, detectors, recompute, download |
| [http-api.md](http-api.md) | HTTP endpoints |
| [deploy-and-operations.md](deploy-and-operations.md) | systemd service, restart, power-cycle note, backups, git tags |
| [release-notes-draft.md](release-notes-draft.md) | Recent changes (t131u to t154u) |

## Older documents (kept as they are)

| File | Contents |
|---|---|
| [`../SETUP.md`](../SETUP.md) | Board setup and reproduction guide: OS, packages, overlays, service unit, checks |
| [`../DRIVER_GUIDE.md`](../DRIVER_GUIDE.md) | How to add a sensor: manifest reference, C plugin skeleton, derived readings |
| [`../SENSORS.md`](../SENSORS.md) | Older sensor-definition guide (t59u/t65u, `sensors/<id>.json`); partly superseded by driver folders |
| [ir-control.md](ir-control.md) | Older IR-AC control notes (`/ctl/*`, dry-run sender) |
| [sensor-correlation-and-aht20-necessity.md](sensor-correlation-and-aht20-necessity.md) | Analysis of AHT20 / AHT21 / DHT11 correlation |
| [sensor-examples/](sensor-examples/) | Example sensor definitions for the older format |

## Names used in the UI

- **Dashboards** are called *pages* inside the code and files (`data/pages.json`, `/hub/pages`, `page.html`).
- **Controls** are called *controllers* inside the code (`controllers/`, `/hub/controllers`). They are under development.
- **Plots** were called *charts* in older versions.

## Standing rules

- Room temperature and humidity use **only the AHT20**. The AHT21 is kept raw (offset 0) for comparison and feeds the ENS160 compensation.
- Everything is served on port 8080.
- Deleting stored data through the API is blocked: `POST /api/delete` returns 405, `GET /api/delete` returns 403.
- The web UI is English only.

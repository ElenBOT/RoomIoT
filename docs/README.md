# Room IoT documentation

Room IoT is a small room-monitoring framework for single-board computers. C plugins read the sensors,
the readings are stored in SQLite, and a Python web server (`roomiot/server.py`, `room-iot.service`, port **8080**)
serves the web UI and the HTTP API.

The project overview and the recommended reading order are in the [root README](../README.md).
This page lists every document.

## Index

| File | Contents | Audience |
|---|---|---|
| [setup.md](setup.md) | Board setup and reproduction guide: OS, packages, overlays, service unit, checks | Users, operators |
| [dashboards.md](dashboards.md) | Dashboards: metric tiers, plots, layouts, detectors, recompute, download | Users, developers |
| [sensors-and-manifests.md](sensors-and-manifests.md) | Driver folders, `manifest.json` fields, prefs, `def derive(raw)`, removing a sensor | Users, developers |
| [hardware-wiring.md](hardware-wiring.md) | Board, I2C buses, header pins, sensor addresses, IR and RF circuits (reference setup, optional) | Users |
| [deploy-and-operations.md](deploy-and-operations.md) | systemd service, restart, power-cycle note, backups, git tags | Operators |
| [data-storage.md](data-storage.md) | SQLite schema, rollups, retention, computed metrics, measured sizes | Operators, developers |
| [architecture.md](architecture.md) | Processes, data flow, main files | Developers, agents |
| [driver-guide.md](driver-guide.md) | How to add a sensor: manifest reference, C plugin skeleton, derived readings | Developers, agents |
| [http-api.md](http-api.md) | HTTP endpoints | Developers, agents |

## Background and older notes

| File | Contents |
|---|---|
| [sensor-definitions-legacy.md](sensor-definitions-legacy.md) | Older sensor-definition guide (t59u/t65u, `sensors/<id>.json`); partly superseded by driver folders |
| [ir-control.md](ir-control.md) | Older IR-AC control notes (`/ctl/*`, dry-run sender) |
| [sensor-correlation-and-aht20-necessity.md](sensor-correlation-and-aht20-necessity.md) | Analysis of AHT20 / AHT21 / DHT11 correlation |
| [sensor-examples/](sensor-examples/) | Example sensor definitions for the older format |
| [release-notes-draft.md](release-notes-draft.md) | Recent changes (t131u to t154u) |

## Names used in the UI

- **Dashboards** are called *pages* inside the code and files (`data/pages.json`, `/hub/pages`, `page.html`).
- **Controls** are called *controllers* inside the code (`controllers/`, `/hub/controllers`). They are under development.
- **Plots** were called *charts* in older versions.

## Standing rules

- Room temperature and humidity use **only the AHT20**. The AHT21 is kept raw (offset 0) for comparison and feeds the ENS160 compensation.
- Everything is served on port 8080.
- Deleting stored data through the API is blocked: `POST /api/delete` returns 405, `GET /api/delete` returns 403.
- The web UI is English only.

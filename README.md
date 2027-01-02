# RoomIoT

RoomIoT is a small, reusable IoT framework for single-board computers (SBC) running Linux.
It reads sensors through a C acquisition daemon (`sensord`), stores the readings in SQLite,
and serves an English web UI plus an HTTP API from one Python process on port **8080**.

<img width="1855" height="990" alt="image" src="https://github.com/user-attachments/assets/de996b4a-6718-4c1e-b28f-d71d15012107" />
<img width="1867" height="992" alt="image" src="https://github.com/user-attachments/assets/02010583-7319-4748-9474-ce9fcce0911f" />


What you get:

- **Sensor drivers** described by a `manifest.json` plus a small C plugin, compiled on the board.
- **Dashboards** built in the browser: metrics in three tiers (raw, derived, computed), plots, layouts and Python detectors.
- **Derived readings** (`def derive(raw)`) and **computed metrics** (`def compute(sensors)`) written in restricted Python.
- **History** with rollups and retention, and CSV/JSON download.
- **Controls** (for example an IR remote) as a generic, still experimental part of the framework.

## Quick start

Requirements: a Linux SBC or PC with Python 3, `gcc` and `git`; I2C enabled if you use I2C sensors.

```
git clone https://github.com/ElenBOT/RoomIoT.git
cd RoomIoT
sh sensord/build.sh                 # builds sensord into data/sensord/bin
python3 roomiot/server.py           # or: python3 -m roomiot   (port 8080, DEV_PORT to change)
```

Then open `http://<board>:8080/`. To run it as a service, see the systemd instructions in
[docs/deploy-and-operations.md](docs/deploy-and-operations.md).

Runtime state (database, dashboards, sensor preferences) is created under `data/` on first start and is not part of git.

## Remote MQTT nodes

Other boards and MCUs can publish sensor readings over MQTT. See the
[MQTT protocol](docs/mqtt-protocol.md) for topics and message formats, or use one of the clients:

- [clients/python/](clients/python/): single-file Python publisher, standard library only.
- [clients/arduino/RoomIoTPublisher/](clients/arduino/RoomIoTPublisher/): header-only Arduino / ESP32 library with always-on and deep-sleep examples.

## Repository layout

| Path | Contents |
|---|---|
| `roomiot/` | Python backend. `server.py` is the HTTP server (`python3 -m roomiot` runs the same); `ctl/` holds the control API |
| `static/` | Web UI (HTML, CSS, JavaScript) |
| `sensord/` | C acquisition daemon, plugin runtime, plugin templates and C tests |
| `drivers/` | Sensor drivers: one folder per sensor with `manifest.json` and its C plugin source |
| `controllers/` | Control manifests (hardware facts for controls) |
| `sensors/` | Definitions of the legacy output devices (IR LED, RF 433 MHz) |
| `docs/` | All documentation |
| `tests/` | Python and JavaScript tests |
| `tools/` | Small helper scripts (I2C read check) |
| `devices.json` | Device registry read by the server (controls are listed here) |

## Documentation reading guide

Start with this README, then follow the path that matches what you want to do.
[docs/README.md](docs/README.md) is the full index of every document.

### I want to use RoomIoT (set up a board and use the web UI)

1. [docs/setup.md](docs/setup.md): prepare the OS, packages and buses, then install and start the service.
2. [docs/dashboards.md](docs/dashboards.md): build dashboards, metrics, plots, layouts, detectors and downloads.
3. [docs/sensors-and-manifests.md](docs/sensors-and-manifests.md): what the Sensors page shows and which settings you can change there.
4. [docs/hardware-wiring.md](docs/hardware-wiring.md): optional, board and wiring notes for the reference setup.

### I want to operate or maintain an installation

1. [docs/deploy-and-operations.md](docs/deploy-and-operations.md): systemd service, restart, checks, backups and git.
2. [docs/data-storage.md](docs/data-storage.md): SQLite schema, rollups, retention and where runtime files live.
3. [docs/setup.md](docs/setup.md): troubleshooting commands and hardware checks.

### I want to develop RoomIoT or add hardware (developers and AI agents)

1. [docs/architecture.md](docs/architecture.md): system overview, module map, storage engine, export pipeline, live updates, MQTT, alerts, extension guides and operations.
2. [docs/driver-guide.md](docs/driver-guide.md): how to add a sensor driver, the manifest reference and the C plugin skeleton.
3. [docs/sensors-and-manifests.md](docs/sensors-and-manifests.md): driver folders, preferences and derived readings.
4. [docs/http-api.md](docs/http-api.md): HTTP endpoints.
5. [docs/data-storage.md](docs/data-storage.md) and [docs/dashboards.md](docs/dashboards.md): storage and dashboard internals.

### Background and older notes

- [docs/ir-control.md](docs/ir-control.md): IR control notes (dry-run sender).
- [docs/sensor-definitions-legacy.md](docs/sensor-definitions-legacy.md): the older `sensors/<id>.json` definition format, partly superseded by driver folders.
- [docs/sensor-examples/](docs/sensor-examples/): example definitions in the older format.
- [docs/sensor-correlation-and-aht20-necessity.md](docs/sensor-correlation-and-aht20-necessity.md): analysis of sensor correlation on the reference setup.
- [docs/release-notes-draft.md](docs/release-notes-draft.md): recent changes.

## Tests

```
python3 -m unittest discover -s tests -p "test_*.py"
sh sensord/build.sh test            # C unit tests
node tests/test_nav.js              # JavaScript tests need node (not installed on every board)
```

## Rules kept by the project

- The web UI is English only.
- Everything is served on port 8080.
- Deleting stored readings through the API is blocked: `POST /api/delete` returns 405 and `GET /api/delete` returns 403.

## License

RoomIoT is licensed under the [Apache License 2.0](LICENSE).

Copyright 2026 ElenBOT

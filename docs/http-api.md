# HTTP API

Served by `roomiot/server.py` on port 8080. JSON unless noted. This list follows the code as of t154u.

## Pages (static)

| Method | Path | Notes |
|---|---|---|
| GET | `/` | Opens `home.html` |
| GET | `/home.html`, `/page.html?id=`, `/sensors.html`, `/page-editor.html`, `/controllers.html`, `/ir-ac.html` | Web UI |
| GET | `/settings.html`, `/overview.html` | Redirect to Home |

## Room sensor (`/api/*`, `roomiot/localapi.py`, AHT20)

| Method | Path | Notes |
|---|---|---|
| GET | `/api/current` | Latest temperature / humidity |
| GET | `/api/recent` | Recent readings |
| GET | `/api/history?from=&to=` | History |
| GET | `/api/stats` | Statistics |
| GET | `/api/config` | Configuration |
| GET | `/api/export` | Export |
| GET | `/api/time` | Server time |
| GET | `/api/ac` | AC detection (`roomiot/acdev.py`) |
| POST | `/api/*` | 405 |
| any | paths containing delete / clear / reset / remove / wipe | 403 |

## Sensors (`/hub/drivers`, `roomiot/driverapi.py`)

| Method | Path | Notes |
|---|---|---|
| GET | `/hub/drivers` | All drivers: manifest, prefs, live pool doc, runtime, status |
| GET | `/hub/drivers/<id>` | One driver |
| PUT | `/hub/drivers/<id>/prefs` | `{name?, description?, sampling?: {interval_s}, enabled?, order?, derived_items?, derived_py?}` |
| POST | `/hub/drivers/<id>/preview` | `{code}`: run `def derive(raw)` on the live raw reading, nothing saved |
| POST | `/hub/drivers/<id>/validate-derive` | Check derived code |
| POST | `/hub/drivers/<id>/test-read` | One acquisition now |
| POST | `/hub/drivers/<id>/remove` | Archive the driver folder to `drivers/_removed/` |
| GET | `/hub/drivers/<id>/export?from=&to=&keys=&format=csv\|txt` | Per-sensor export |

## sensord (`roomiot/sensordapi.py`)

| Method | Path | Notes |
|---|---|---|
| GET | `/hub/sensord` | sensord status, pool docs, pipeline |
| POST | `/hub/sensord/start` | Start sensord |
| POST | `/hub/sensord/reload` | Rewrite the config from drivers + prefs and reload |
| POST | `/hub/sensord/acquire/<id>` | Acquire now |
| POST | `/hub/sensord/rerun/<id>` | Restart the plugin |
| POST | `/hub/sensord/period/<id>` | `{ms}`, this run only |
| GET | `/hub/sensord/templates` | C templates |
| GET | `/hub/sensord/history?ref=&from=&to=` | History of stored values |
| GET | `/hub/ctx`, `/hub/ctx/<id>` | Raw RAM pool documents |
| GET | `/hub/sensors/<id>/build` | Build status |
| POST | `/hub/sensors/<id>/build*` | 410 (building from the browser was removed) |
| GET | `/hub/sensors/<id>/driver` | Kernel driver / overlay status |

## Older sensor definitions (`/hub/sensors`)

`GET /hub/sensors`, `GET /hub/sensors/<id>`, `/hub/sensors/<id>/readings`, `/hub/sensors/<id>/series`,
`/hub/sensors/<id>/export`, `POST /hub/sensors/<id>/archive`, `/hub/sensors/export`, `templates`, `pinmap`, `values`,
and POST `check`, `test`, `import`, `conflicts`. These come from the older `sensors/<id>.json` definitions.

## Dashboards (`/hub/pages`, `roomiot/pageapi.py`)

| Method | Path | Notes |
|---|---|---|
| GET | `/hub/pages` | All dashboards, metric catalog, detectors |
| POST | `/hub/pages` | Create a dashboard |
| PUT | `/hub/pages/nav` | Top-bar order and Show flags: `{pages: [{id, visible, order}]}` |
| POST | `/hub/pages/validate-compute` | Check `def compute(sensors)` |
| GET | `/hub/pages/<id>` | One dashboard |
| PUT | `/hub/pages/<id>` | Save a dashboard |
| DELETE | `/hub/pages/<id>` | Delete a dashboard definition (not sensor data) |
| GET | `/hub/pages/<id>/deps` | Sensor dependency |
| GET | `/hub/pages/<id>/graph` | Read-only dependency graph with hints; `?scope=all` for every dashboard |
| GET | `/hub/pages/<id>/data?from=&to=&max_pts=&ts=delta` | Metric series for the plots; `ts=delta` = delta-encoded timestamps |
| GET | `/hub/pages/<id>/export?from=&to=&format=csv\|txt&chart=&axis=&sel=1` | Download |
| GET / POST | `/hub/pages/<id>/detectors` | List / upload a detector for this dashboard |
| POST | `/hub/pages/<id>/detectors/preview` | Test detector code |
| GET / PUT / DELETE | `/hub/pages/<id>/detectors/<did>` | Read, enable/disable, delete |
| GET / POST | `/hub/pages/<id>/detect/<did>` | Run a detector |

## Detectors (`/hub/detectors`)

| Method | Path | Notes |
|---|---|---|
| GET / POST | `/hub/detectors` | List (`?code=1` includes code) / save |
| POST | `/hub/detectors/preview` | Run code on sample data |
| GET / DELETE | `/hub/detectors/<id>` | Read / delete |

## Recompute

| Method | Path | Notes |
|---|---|---|
| POST | `/hub/recompute` | `{kind: "computed"\|"derived", page_id \| sensor_id, keys?, only_new?}` starts a background job |
| GET | `/hub/recompute/<job>` | Job progress |

## Controls, registry, status

| Method | Path | Notes |
|---|---|---|
| GET | `/hub/controllers` | Controls (from `devices.json`, read-only) + `data/controller_prefs.json` + manifests |
| PUT | `/hub/controllers` | Save name, enabled, visible, order |
| GET / PUT | `/hub/devices` | Device registry `devices.json` |
| GET / PUT | `/hub/settings` | Settings |
| GET | `/hub/status` | System and device status for Home |
| GET/POST/PUT | `/ctl/*` | Older IR-AC control API (`state`, `send`, `brands`, `sensors`, `log`, `health`, `rules`), dry-run |

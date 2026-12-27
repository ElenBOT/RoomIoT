# docs/driver-guide.md — adding a sensor to Room IoT (op0-roomiot)

For developers and AI agents. The web UI can **not** add hardware: a new sensor is a driver
folder plus a C plugin, added on the board. The UI (Sensors page) changes the
display name, sampling interval, enabled flag, connection settings and per-sensor derived readings.

## 1. Architecture

```
drivers/<id>/manifest.json ──┐  (read-only hardware facts, in git)
data/sensor_prefs.json ──────┤  (user prefs: name / interval / enabled / hardware / derived; NOT in git)
                             ▼
                   roomiot/drivers.py  effective config = manifest + prefs
                             │
drivers/<id>/driver.c ────► sensorbuild (gcc, at service start when the source changed)
                             ▼
sensord (C, one child process per sensor: startup() once, acquire() every interval)
                             ▼
/run/sensor_ctx/<id>.json       shared RAM pool (tmpfs): {id, ts, seq, status, values, raw, error}
   │  (other plugins may read it: ens160 reads $SENSOR_CTX_DIR/aht21.json for compensation)
   │  /run (a RuntimeDirectory of room-iot.service), not /dev/shm: logind's RemoveIPC wipes op0's /dev/shm files at ssh logout
   ▼
sensorpipe.Pipe (1 s watcher) → raw readings + the sensor's def derive(raw) -> dict (roomiot/derivepy.py)
   ▼                               all stored with the sample's own ts
data/sensord/history.db   readings(ts, ref "<id>.<key>", value REAL)       numbers (unchanged)
                          readings_text(ts, ref, text)                     string derived values (t93u)
   ▼
HTTP API (roomiot/server.py, port 8080):  /api/* (room sensor), /hub/sensors/<id>/{readings,series},
                                     /hub/drivers[/<id>[/prefs|/preview|/test-read]]
   ▼
Web UI: Home, Temp & Humidity, Light, Air, user pages (page.html: cross-sensor formulas at query time), Sensors
```

Key files: `roomiot/drivers.py` (manifests + prefs), `roomiot/mathexpr.py` (safe formulas), `roomiot/sensorpipe.py`,
`roomiot/driverapi.py` (`/hub/drivers`), `roomiot/sensordapi.py` (sensord control, boot), `roomiot/sensorbuild.py`
(compile), `sensord/` (C runtime; `sensor_api.h` is the plugin API), `static/derive.js`
(browser formulas + staleness), `static/sensors.js` (Sensors page).

## 2. `manifest.json` reference

Annotated example (`drivers/aht20/manifest.json`; comments are not allowed in the real file):

```jsonc
{
  "schema_version": 1,
  "id": "aht20",                     // = folder name; a-z 0-9 _; also the sensord id and the ref prefix "aht20.temp"
  "model": "AHT20",                  // chip
  "vendor": "Aosong (ASAIR)",
  "default_name": "AHT20 room sensor",   // shown until the user renames it (prefs)
  "category": "temp_hum",            // temp_hum | light | air_quality | generic
  "color": "#0e7490",
  "summary": "One paragraph: what it is, where it sits, what it is used for.",
  "protocol": "i2c",                 // i2c | spi | uart | 1wire | gpio | analog | kernel | usb | serial | ble | mqtt | wifi
  "speed_khz": 100,
  "hardware": {"transport": "i2c", "bus": 1, "addr": "0x38", "wiring_note": ""},
  "hardware_schema": {"addr_fixed": true, "addr_options": ["0x38"], "bus_range": {"min": 0, "max": 31}, "fields": {"bus": {"label": "I2C Bus", "type": "integer", "min": 0, "max": 31, "help": "Bus number 0-31 for /dev/i2c-N"}, "addr": {"label": "I2C Address", "type": "hex", "min": 3, "max": 119, "help": "7-bit hexadecimal address, e.g. 0x38"}, "wiring_note": {"label": "Wiring note", "type": "string", "max_length": 200, "optional": true, "runtime": false}}},
  "overlay": "i2c1",                 // device-tree overlay it needs (root + manual power cycle to enable)
  "pins": [                          // Orange Pi Zero 26-pin header
    {"header_pin": 17, "gpio": null,   "signal": "3V3", "wire": "VIN"},
    {"header_pin": 16, "gpio": "PA19", "signal": "SDA", "bus_fn": "TWI1_SDA (I2C1 SDA)"},
    {"header_pin": 18, "gpio": "PA18", "signal": "SCL", "bus_fn": "TWI1_SCK (I2C1 SCL)"},
    {"header_pin": 20, "gpio": null,   "signal": "GND"}
  ],
  "supply_v": 3.3,
  "sampling": {"default_s": 60, "min_s": 2, "max_s": 3600},   // the UI only allows min_s..max_s
  "driver": {
    "kind": "c_plugin",
    "plugin_c": "drivers/aht20/driver.c",   // relative to ~/dev-frontend
    "template": "aht20_i2c",
    "align": false,                  // true = acquire on wall-clock multiples of the interval
    "libs": "",                      // extra -l flags, e.g. "-lgpiod"
    "depends_on": [],                // sensors whose pool file this plugin reads (ens160: ["aht21"])
    "pool_file": "/run/sensor_ctx/aht20.json"
  },
  "readings": [                      // RAW outputs of acquire() only (its ctx_set keys)
    {"key": "temp", "label": "Temperature", "unit": "°C", "digits": 1, "range": [-40, 85],
     "accuracy": "±0.3 °C typ.", "resolution": "0.01 °C", "color": "#e0663d", "notes": "…"}
  ],
  "derived_py": "def derive(raw):\n    t = raw[\"temp\"]\n    rh = raw[\"hum\"]\n    if t is None or rh is None:\n        return {}\n    e = rh / 100 * 6.105 * math.exp(17.27 * t / (237.7 + t))\n    return {\"feels_like\": round(t + 0.33 * e - 4.0, 2)}\n",
                                     // default derive(raw); the user can replace it on the Sensors page
  "derived_meta": {                  // optional display hints for keys derive() returns
    "feels_like": {"label": "Feels like", "unit": "°C", "digits": 1, "color": "#0f766e"}
  },
  "notes": ["…"], "datasheet_notes": ["…"]
}
```

Validation (`drivers.validate_manifest`): id = folder name, category / protocol from the lists, i2c needs
`hardware.bus` (0–31) + `hardware.addr` (`0x03`–`0x77`); legacy manifests with top-level `bus`, `bus_num` and `address` still load, `1 ≤ min_s ≤ default_s ≤ max_s`, `driver.kind`
`c_plugin`, `plugin_c` a relative `.c` path, unique reading keys, a `derived_py` that passes the derive checks (section 4).
An invalid manifest is skipped and listed as a warning on the Sensors page.

`data/sensor_prefs.json` (written by the UI; stores only user overrides):
```json
{"schema_version": 1, "sensors": {"aht20": {"name": "AHT20 room sensor", "sampling": {"interval_s": 60},
  "hardware": {"wiring_note": "30 cm lead"},
  "enabled": true, "derived_py": "def derive(raw):\n    return {\"feels_like\": ...}\n"}}}
```
No `derived_py` key = the manifest default. A manifest update never overwrites prefs; if saved code
stops passing the checks the default is used and the UI says so.
A sensor another enabled sensor depends on (`depends_on`) cannot be disabled.

## 3. The C plugin

One file with two sections (see `drivers/aht20/driver.c`; API in `sensord/sensor_api.h`):

```c
//// meta {"title": "…", "source": "custom", "sensors": ["myid"], "note": "…"}
//// startup
static int fd = -1;
int startup(void) {                    /* once per plugin start: open the bus, check the chip, configure */
    int bus = cfg_int("bus", 1);
    int addr = cfg_int("addr", 0x44);
    fd = i2c_open(bus, addr);
    if (fd < 0) return ctx_error("cannot open /dev/i2c-%d", bus);
    return SENSOR_OK;
}
//// acquire
int acquire(void) {                    /* every interval: read, convert, publish raw values */
    uint8_t b[6];
    if (i2c_read(fd, b, 6)) return ctx_error("read failed");
    ctx_set_raw("%02x %02x", b[0], b[1]);  /* optional: raw bytes for the Advanced view */
    ctx_set("temp", rnd(0.0 /* convert b[] here */, 2));   /* one ctx_set per manifest "readings" key */
    return SENSOR_OK;
}
```
Helpers (sensor_api.h): `i2c_open / i2c_write / i2c_read / i2c_write_read`, `sleep_ms`, `ctx_set`,
`ctx_set_raw`, `ctx_status("warming")`, `ctx_error(fmt, …)` (the sample is marked error and nothing is
stored), `log_msg`, `read_file` + `json_number` (read another sensor's pool file, e.g. ENS160 ← `aht21.json`), `rnd`.

### Runtime configuration

Python merges the manifest's `hardware` defaults with the user's `hardware` overrides and writes the result
as optional `key=value` pairs at the end of that sensor's line in `data/sensord/sensord.conf` (values are
percent-encoded). `sensord` passes each pair to that plugin only, as `SENSOR_CFG_<UPPER_KEY>`.
In `startup()`, use `cfg_int("bus", 1)` for decimal or hexadecimal integers and `cfg_str("port", "/dev/ttyUSB0")`
for text. If a variable is missing, the supplied default is used; a malformed integer makes `cfg_int` return -1.
When the configuration changes, `reload` restarts only the affected plugin with the new environment.
No recompilation is needed. Changing only the wiring note does not restart the plugin.

To add a USB serial, BLE or MQTT driver, declare its fields in the same `hardware` and `hardware_schema`
blocks (see [sensors and manifests](sensors-and-manifests.md#other-transports)) and read them with these
helpers. The driver must implement the transport itself; the bundled drivers currently use I2C.

Steps to add sensor `myid`:
1. Wire it (3V3, GND, bus pins) and make sure the bus exists (`ls /dev/i2c-*`, `i2cdetect -y N`).
   A new bus / overlay needs root (`/boot/armbianEnv.txt`) and a **manual power cycle — never run
   `sudo reboot` on this board; tell the user to power-cycle it**.
2. Write `drivers/myid/driver.c` (startup / acquire as above; keys = manifest readings). Generic starting points are in `sensord/templates/`.
3. Write `drivers/myid/manifest.json` (section 2).
4. Check: `python3 -c "import drivers; print(drivers.manifests()[1])"` (warnings) and `python3 tests/test_drivers.py`
   (update its expected driver list).
5. `sudo systemctl restart room-iot.service` — boot compiles every plugin whose source changed
   (`data/sensord/build/<id>/current/`), rewrites `data/sensord/sensord.conf` and reloads sensord.
   A failed compile is logged (`journalctl -u room-iot`) and the previous build keeps running.
6. Verify: `cat /run/sensor_ctx/myid.json`, `curl -s localhost:8080/hub/drivers/myid`,
   `sqlite3 data/sensord/history.db "select * from readings where ref like 'myid.%' order by ts desc limit 5"`.
7. The sensor now shows on Home (row → `sensors.html?id=myid`), on the Sensors page (interval, enabled,
   derive) and as `myid.<key>` readings for user pages. Commit `drivers/myid/`.

To change an existing plugin: edit its `.c` file and restart the service (same rebuild rule).
sensord is the only owner of the I²C buses: never read a sensor from a second program.

## 4. Derived readings

**Per-sensor (t93u): `def derive(raw) -> dict`** (manifest `derived_py`, or Sensors page → Basic):

```python
def derive(raw):                       # raw = {"aqi": 2.0, "eco2": 596.0, ...}; a missing value is None
    aqi = raw["aqi"]
    if aqi is None:
        return {}
    names = ["Excellent", "Good", "Moderate", "Poor", "Unhealthy"]
    return {"air_quality": names[int(aqi) - 1] if 1 <= aqi <= 5 else None}
```
Each key of the returned dict becomes the reading `<id>.<key>`; values are numbers, strings (≤ 64
chars, one line) or None. `sensorpipe` runs it right after every sample and stores the results with the
**same ts** as the raw values: numbers in `readings` (e.g. `aht20.feels_like`), strings in
`readings_text` (e.g. `ens160.air_quality`), so numeric queries / charts / CSV never meet a string.
Changes apply from the next sample on; old rows are not rewritten. If derive() raises, the raw values are
still stored and the error (with its line) shows in the API. Try before saving:
`POST /hub/drivers/<id>/preview {"code": "def derive(raw): ..."}` → `{raw, result, types}` on the live pool
file; `PUT /hub/drivers/<id>/prefs {"derived_py": "..."}` saves, `{"derived_py": null}` = manifest default.

Example (the aht20 / aht21 default - the formula is written out, no helper function):

    def derive(raw):
        t = raw["temp"]      # °C
        rh = raw["hum"]      # %RH
        if t is None or rh is None:
            return {}
        # water vapour pressure (hPa), Magnus form
        e = rh / 100 * 6.105 * math.exp(17.27 * t / (237.7 + t))
        # Apparent temperature (Steadman / Australian BoM), indoor so wind = 0
        feels = t + 0.33 * e - 4.0
        return {"feels_like": round(feels, 2)}

Available names: `math.exp` etc. for writing formulas out, plus the shortcuts `apparent_temp(t, rh)`, `dew_point(t, rh)`, `magnus_rh(rh, t_meas, t_real)` (None in → None
out), `clamp(x, lo, hi)`, `math.*` (sqrt, exp, log, floor, …), and the builtins `round` (None-safe) `abs min max
int float str bool len sum any all range sorted enumerate zip list dict tuple set isinstance`.
Checks (`roomiot/derivepy.py`, before anything runs): exactly one top-level `def derive(raw)` (helpers defs and constants
allowed); no `import`, `global`, `nonlocal`, `while`, `class`, `with`, `lambda`, `yield`; no name or attribute
starting with `_` (no dunder access); `eval exec compile open getattr type …` are not reachable; `**` only with a
constant exponent ≤ 8; no string/list repetition with `*`. At run time a line budget stops runaway loops and
the output is validated. This guards against mistakes on a LAN dev box; it is not a hardened sandbox, so
the port must stay LAN/tailnet-only.

How it compares (learning note): a whitelisted expression language (the old `mathexpr` rows, still used for
page formulas) is the safest but cannot return strings or branch; restricted Python (this) is the usual
pragmatic choice on a single-user device; a real sandbox would run the code in a separate process with
seccomp / resource limits (or WebAssembly / Lua), which is what multi-tenant products do.

**Page-level / cross-sensor** (page wizard → `devices.json` `layout.derived`, e.g. `aht21.temp - temp`):
computed in the browser at query time, never stored. Staleness protection (`static/derive.js`):
- `max_skew = max(180 s, 2 × the largest sampling interval of the referenced sensors)`;
- charts: for each time t every referenced reading uses its latest sample at or before t, only if it is
  within `max(max_skew, chart bucket)` of t and the samples are within that of each other — otherwise
  the point is `null` (a gap). A stale sensor is never mixed with a fresh one;
- live tiles: if any sensor's latest sample is older than max_skew (or the samples are further apart),
  the tile shows `–` and `stale: <sensor id>`.

Page formula grammar (identical in `roomiot/mathexpr.py` and `derive.js`): numbers, names, `+ - * /`, unary `-`,
parentheses and the functions `apparent_temp(t, h)`, `dew_point(t, h)`, `magnus_rh(rh, t_meas, t_real)`,
`abs`, `min`, `max`, `round(x, digits)`, `clamp(x, lo, hi)`, `exp`, `log`, `sqrt`. Anything else
(attributes, indexing, strings, `**`, comparisons, keywords, `__`) is rejected. A missing input, `/0`
or a domain error gives no value. Python side: `ast.parse(mode="eval")` + node whitelist, no `eval`.

## 5. Tests

On the board: `python3 tests/test_derivepy.py`, `python3 tests/test_drivers.py`, `python3 tests/test_mathexpr.py`.
Node (on the agent box, the board has no node): `node tests/test_derive_stale.js` and the other `tests/*.js`.
Delete APIs must stay blocked: `POST /api/delete` → 405, `GET /api/delete` → 403.

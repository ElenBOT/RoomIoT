# Sensors and manifests

## Driver folder

Each sensor is a self-contained folder `drivers/<id>/` with a `manifest.json` and, for the bundled drivers, a `driver.c` containing `startup()` and `acquire()`. Generic starting points remain in `sensord/templates/`. The folder name is the sensor id
(lowercase letters, digits and `_`). At service start the app scans these folders. An invalid manifest is
skipped and shown as a warning on Manage sensors.

Current drivers: `aht20`, `aht21`, `bh1750`, `ens160`.

Two layers make the effective sensor configuration (`roomiot/drivers.py`):

| Layer | File | Who writes it |
|---|---|---|
| Driver package: chip specification, default connections, raw readings, default derived readings and C plugin | `drivers/<id>/manifest.json`, `drivers/<id>/driver.c` | Developer (in git) |
| User settings | `data/sensor_prefs.json` | Web UI (not in git) |

## `manifest.json` fields

| Field | Meaning |
|---|---|
| `schema_version` | 1 |
| `id` | Sensor id, must equal the folder name |
| `model`, `vendor` | Chip name and maker |
| `default_name` | Name shown until the user renames the sensor |
| `category` | `temp_hum`, `light`, `air_quality` or `generic` |
| `summary`, `notes`, `datasheet_notes` | Texts shown in the About popups of Manage sensors |
| `protocol` | `i2c`, `spi`, `uart`, `1wire`, `gpio`, `analog`, `kernel`, `usb`, `serial`, `ble`, `mqtt`, `wifi` |
| `hardware` | Default connection values, e.g. `{"transport": "i2c", "bus": 1, "addr": "0x38"}` |
| `hardware_schema` | Editable fields and constraints: `fields` (`integer`, `hex` or `string`), `addr_fixed`, `addr_options`, `bus_range` |
| `speed_khz` | I2C bus speed, e.g. 100 |
| `overlay` | Device-tree overlay the bus needs, e.g. `i2c1` |
| `pins` | Default wiring record: list of `{header_pin, gpio, signal, wire / bus_fn}` for the wiring table |
| `supply_v` | Supply voltage |
| `sampling` | `{default_s, min_s, max_s}`; the UI only allows min_s..max_s |
| `driver` | `{kind: "c_plugin", plugin_c, template, align, libs, depends_on, pool_file}` |
| `readings` | Raw outputs of the plugin: `{key, label, unit, digits, range, accuracy, resolution, color, notes}` |
| `derived_py` | Default `def derive(raw)` |
| `derived_meta` | Optional label, unit, digits, color for derived keys |

Short example (see `drivers/bh1750/manifest.json` for a full one):

```json
{
  "schema_version": 1,
  "id": "bh1750",
  "model": "BH1750",
  "default_name": "BH1750 light",
  "category": "light",
  "protocol": "i2c",
  "hardware": {
    "transport": "i2c",
    "bus": 0,
    "addr": "0x23"
  },
  "hardware_schema": {
    "addr_fixed": false,
    "addr_options": [
      "0x23",
      "0x5C"
    ],
    "bus_range": {
      "min": 0,
      "max": 31
    },
    "fields": {
      "bus": {
        "label": "I2C Bus",
        "type": "integer",
        "min": 0,
        "max": 31,
        "help": "Bus number 0-31 for /dev/i2c-N"
      },
      "addr": {
        "label": "I2C Address",
        "type": "hex",
        "min": 3,
        "max": 119,
        "help": "7-bit hexadecimal address, e.g. 0x38"
      }
    }
  },
  "sampling": {"default_s": 60, "min_s": 30, "max_s": 3600},
  "driver": {"kind": "c_plugin", "plugin_c": "drivers/bh1750/driver.c", "depends_on": []},
  "readings": [{"key": "lux", "label": "Light", "unit": "lx", "digits": 0}]
}
```

The full reference and the C plugin skeleton are in [`driver-guide.md`](driver-guide.md).

## `data/sensor_prefs.json`

Per sensor: `name`, `description`, `sampling.interval_s`, `enabled`, `order`, `hardware`, `pins`, and the derived readings
(`derived_items`: list of `{key, label, unit, code}`, or the older single `derived_py`).
Only these can be changed through the API. The driver manifest itself is never written by the web UI.

## Connection overrides

`PUT /hub/drivers/<id>/prefs` accepts a partial `hardware` object, for example:

```json
{"hardware": {"bus": 1, "addr": "0x38"}}
```

Only values that differ from the driver defaults are stored. Missing values use the manifest defaults, so
existing installations need no migration. Send `{"hardware": null}` to reset all connection settings, or set
one field to `null` to reset that field. `GET /hub/drivers` returns the effective `hardware`,
`hardware_defaults`, `hardware_schema` and `warnings` for each sensor, plus `available_i2c_buses`.

- **Errors (HTTP 400, nothing saved):** a bus that is not a whole number from 0 to 31, a malformed address,
  or an address outside the 7-bit range 0x03–0x77.
- **Warnings (saved, but shown to the user):** the I2C device does not exist, the address differs from a
  fixed or supported address of the chip, or another enabled sensor uses the same bus and address.

The combined **Hardware & Wiring** section of Manage sensors shows these fields as text boxes, with live errors
and warnings. Saving a connection change regenerates `data/sensord/sensord.conf` and reloads `sensord`.

The power button beside **1. General** turns the selected sensor on or off immediately.
Turn the sensor off before editing Hardware & Wiring: while it is on, those controls are disabled and
the API rejects changes to hardware or pins with HTTP 409. Save the changes, then turn the sensor on
again to reconnect. If an enabled sensor cannot open the bus, receives no acknowledgement, or reports an
error, its status is **Disconnected** and the page shows the reason.

The same section contains an editable wiring table. The same `PUT` request accepts `pins`: a list of up to
40 rows, each with `header_pin` (1–200, or `null` if not connected), `gpio` (for example `PA18`, or `null`),
`signal`, and `wire` or `bus_fn` (the description of the connection). Rows can be added or removed.
`GET /hub/drivers` returns the effective `pins` and the manifest's `pins_defaults`. Send `{"pins": null}` to
restore the defaults. **Reset to default** in the UI restores the connection settings and the wiring together.

Wiring rows are only a record of the actual connections. The I2C pin-to-bus mapping is determined by the
board's hardware / Device Tree overlay. Changing only `pins` does not restart the sensor plugin.

## Other transports

The same `hardware` dictionary can describe other connections. Declare the default values in `hardware`
and each editable field in `hardware_schema.fields`; the backend validates them and the Sensors page renders
them without transport-specific code. For example:

| Transport | Example `hardware` fields |
|---|---|
| I2C (implemented) | `bus`, `addr` |
| USB serial | `port` (`/dev/ttyUSB0`), `baud` |
| BLE | `mac`, `uuid` |
| WiFi / MQTT | `broker`, `topic` |

USB, BLE and MQTT drivers are not included yet: the driver itself must implement that communication.
Field keys are lowercase letters, digits and `_`; values are strings or integers. Set `"runtime": false` on a
field that is only informational. Do not store passwords or other secrets in a manifest.

## Derived readings: `def derive(raw)`

```python
def derive(raw):
    t = raw["temp"]      # °C
    rh = raw["hum"]      # %RH
    if t is None or rh is None:
        return None
    # water vapour pressure (hPa), Magnus form
    e = (rh / 100.0) * 6.105 * math.exp(17.27 * t / (237.7 + t))
    # Apparent temperature (Steadman / Australian BoM), indoor so wind = 0
    return round(t + 0.33 * e - 4.0, 2)
```

- `raw` holds this sensor's raw readings; a missing value is `None`.
- The result is a number, a short text, `None`, or a dict of such values (one derived reading per key).
- Runs right after each sample; results are stored with the **same timestamp** as the raw values
  (numbers in `readings`, texts in `readings_text`).
- Reading ids: `^[A-Za-z_][A-Za-z0-9_]*$`, at most 32 characters.
- The code is checked before it runs (`roomiot/derivepy.py`): no `import`, no names starting with `_`, a line budget at run time.
  This guards against mistakes; it is not a hardened sandbox.
- When a derived formula changes, the UI asks **"Recompute past data?"**.

## Manage sensors page

Sections: 1. General (Sensor ID read-only, Name, Description), 2. Sampling interval (with storage estimate),
3. Readings (raw read-only, derived editable, + Derived), 4. Hardware & Wiring, 5. Runtime
(Test read, Restart plugin, Reload sensord), 6. RAM pool.
Changes stay a draft until **Save changes**; **Cancel** discards them. A sensor is enabled or disabled on Home.

## Removing a sensor

**Delete sensor** moves `drivers/<id>/` to `drivers/_removed/<id>-<YYYYmmdd-HHMMSS>/` and stops the sensor. History and prefs are kept;
moving the folder back restores the sensor. A sensor that another sensor depends on (e.g. the AHT21, used by the ENS160) cannot be removed.

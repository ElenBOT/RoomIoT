# Sensors and manifests

## Driver folder

Each sensor is a folder `drivers/<id>/` with a `manifest.json`. The folder name is the sensor id
(lowercase letters, digits and `_`). At service start the app scans these folders. An invalid manifest is
skipped and shown as a warning on Manage sensors.

Current drivers: `aht20`, `aht21`, `bh1750`, `ens160`.

Two layers make the effective sensor configuration (`roomiot/drivers.py`):

| Layer | File | Who writes it |
|---|---|---|
| Hardware facts | `drivers/<id>/manifest.json` | Developer, on the board (in git) |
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
| `protocol` | `i2c`, `spi`, `uart`, `1wire`, `gpio`, `analog`, `kernel` |
| `bus`, `bus_num`, `speed_khz` | e.g. `/dev/i2c-1`, 1, 100 |
| `address`, `address_fixed` | I2C address, e.g. `"0x38"` |
| `overlay` | Device-tree overlay the bus needs, e.g. `i2c1` |
| `pins` | List of `{header_pin, gpio, signal, wire / bus_fn}` for the wiring table |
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
  "bus": "/dev/i2c-0",
  "bus_num": 0,
  "address": "0x23",
  "sampling": {"default_s": 60, "min_s": 30, "max_s": 3600},
  "driver": {"kind": "c_plugin", "plugin_c": "sensord/templates/bh1750_i2c.c", "depends_on": []},
  "readings": [{"key": "lux", "label": "Light", "unit": "lx", "digits": 0}]
}
```

The full reference and the C plugin skeleton are in [`driver-guide.md`](driver-guide.md).

## `data/sensor_prefs.json`

Per sensor: `name`, `description`, `sampling.interval_s`, `enabled`, `order`, and the derived readings
(`derived_items`: list of `{key, label, unit, code}`, or the older single `derived_py`).
Only these can be changed through the API; hardware facts are rejected.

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
3. Readings (raw read-only, derived editable, + Derived), 4. Hardware, 5. Wiring, 6. Runtime
(Test read, Restart plugin, Reload sensord), 7. RAM pool.
Changes stay a draft until **Save changes**; **Cancel** discards them. A sensor is enabled or disabled on Home.

## Removing a sensor

**Delete sensor** moves `drivers/<id>/` to `drivers/_removed/<id>-<YYYYmmdd-HHMMSS>/` and stops the sensor. History and prefs are kept;
moving the folder back restores the sensor. A sensor that another sensor depends on (e.g. the AHT21, used by the ENS160) cannot be removed.

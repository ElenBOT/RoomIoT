# Sensor definitions — developer guide

Since t59u every sensor and output device in Room IoT is described by one JSON definition file:
how it is wired (communication protocol, GPIO pins), how often it is read, which values it
produces, and a **read script** that turns raw data into values. On the web, the "Sensor
definitions" page (`/sensors.html`, reached from the buttons on the Home "Sensors" header) lets you
add, edit, test, export and import definitions.

> Scope: the development copy only (port 8081, `~/dev-frontend`). The production app on 8080 /
> `dht-web.service`, the real DHT11 reader (`dht11.c`, one stored reading every 60 s) and
> `roomiot/ac_detect.py` are not touched by any of this. UI language: English only for now (see "Languages").

> **t65u: the sensors now run on a C pipeline (sensord).** Read "Acquisition in C: sensord" at the end
> first. The Python read scripts below are still kept and are used as the *fallback* when sensord is not
> running or a sensor's ctx file is stale.

## Where things live

| Path | Contents |
|---|---|
| `sensors/<id>.json` | One definition (written from the built-ins on first start; after that the file wins) |
| `sensors/<id>.json.bak` | The previous version (kept on every save) |
| `sensors/archive/<id>.<UTC time>.json` | Archived definitions (there is no delete; archive = move here) |
| `roomiot/sensordefs.py` | Format validation, storage, pin conflicts, export/import, test read, simulated series |
| `roomiot/sensordefs_builtin.py` | Built-in definitions (dht11 / bh1750 / ens160 / ir-led / rf433) and the templates |
| `roomiot/sensorbox.py`, `roomiot/sensorbox_child.py` | Script sandbox (static check + child process) |
| `docs/sensor-examples/*.json` | One exported example per template, plus a bundle of the built-ins |

The environment variable `HUB_SENSORS` changes the definitions folder (used by the tests).

## Definition format (schema_version 1)

```json
{
  "schema_version": 1,
  "id": "my-i2c",                 // a-z 0-9 - _, 2-32 chars, must not be a reserved word
  "name": "I²C sensor",
  "model": "I2C-REG", "vendor": "", "notes": "",
  "kind": "sensor",               // sensor | output
  "device_type": "generic",       // temp_hum | light | air | ir_ac | rf433 | generic
  "mode": "dry_run",              // real (built-in dht11 only) | simulated | dry_run | planned
  "protocol": {"type": "i2c", "bus": 0, "address": 64, "speed_khz": 100},
  "pins": [{"role": "int", "gpio": "PA6", "dir": "in", "pull": "up"}],
  "sampling": {"interval_s": 60, "min_s": 30, "max_s": 3600},
  "values": [{"key": "value", "label": "Value", "unit": "", "min": null, "max": null,
              "decimals": 2, "color": "#5b6b7a"}],
  "script": "def read(ctx):\n    ...",
  "test": {"mock": {"i2c": {"0x40": {"0x00": [9, 154]}}}}
}
```

### Communication protocols (`protocol.type`)

| type | fields | pins |
|---|---|---|
| `gpio-1wire` | none | `data` (DHT-style single wire) |
| `gpio` | `carrier_khz` (IR carrier, optional) | custom roles (tx / rx / led ...) |
| `i2c` | `bus` 0-3, `address` 0x03-0x77, `speed_khz` | SDA/SCL follow from the bus and are claimed automatically |
| `spi` | `bus`, `cs`, `mode` 0-3, `speed_hz` | MOSI/MISO/SCK/CS claimed automatically |
| `uart` | `port` (ttyS0-ttyS3), `baud`, `format` (8N1 ...) | TX/RX claimed automatically |
| `analog` | `channel`, `bits`, `vref` | external ADC (the board has none) |
| `sim` | none | none (pure simulation) |

### Pins and conflicts

- Pins use Allwinner names: `PA5`, `PG7`. GPIO number = bank x 32 + index (PA5 = 5, PG7 = 199).
- Checks: two definitions on one pin, the same pin twice inside one definition, duplicate I²C
  addresses or ADC channels, reserved pins (PA17 status LED), pins that are not on a header, and
  the 26-pin header, which is not soldered yet (reported as a note).
- Severity: when a `real` definition is involved (the real DHT11 is on PA5) it is an **error**
  and saving is refused; everything else is a **warning** (simulated / dry-run definitions do not
  occupy a pin for real).
- UART0's RX is PA5 as well (the DHT11 sits on the debug-header RX), so choosing `ttyS0` conflicts.

### Modes

- `real`: only the built-in `dht11`. Its script decodes a 5-byte frame rebuilt from the **latest
  stored production reading** (`/api/current`). It never touches `/dev/mem` and does not change the
  60 s store interval.
- `simulated`: the script computes values from the time (built-in BH1750 / ENS160). Charts, Home
  and downloads read the server-computed series.
- `dry_run`: bus helpers return `test.mock` data and writes are only recorded. Use this for new hardware.
- `planned`: a placeholder entry (for example RF 433 MHz).

## The read script

A script is a small subset of Python. It must define `def read(ctx):` and return
`{value_key: number or None}`. Top-level lines may only be constants (`REG = 0x00`); no calls.

```python
REG = 0x10

def read(ctx):
    addr = ctx["protocol"]["address"]
    raw = i2c.read(addr, REG, 2)          # [msb, lsb]
    return {"lux": rnd(u16be(raw) / 1.2, 0)}
```

`ctx`: `id`, `mode`, `protocol` (the whole protocol object), `pins` (`{role: GPIO number}`),
`sampling`, `t` (UNIX seconds).

### What is available

- Built-ins: `abs all any bool dict divmod enumerate float int len list max min pow range reversed round sorted str sum tuple zip`
- Methods: `append copy count endswith extend get index insert items join keys lower pop split startswith strip upper values`
- `math.*`: `sin cos tan asin acos atan atan2 sqrt exp log log10 pow floor ceil fabs hypot isfinite pi e`
- `sim.*`: `noise(t, period, salt)`, `hash01(seed)`, `hour(t)`, `minute(t)`, `weekday(t)`,
  `day_seed(t)`, `daily_wave(t, mean, amp, peak_hour=14)` (identical, point for point, to the demo formulas in common.js)
- `gpio.read(pin)`, `gpio.write(pin, v)`, `gpio.dht_frame(pin)`, `gpio.pulses(pin, n)`
- `i2c.read(addr, reg, n)`, `i2c.read_raw(addr, n)`, `i2c.write(addr, bytes)`
- `spi.xfer(bytes)`, `uart.read(n)`, `uart.readline()`, `uart.write(bytes)`, `adc.read(ch)`
- `board.latest()`: the latest production reading `{ts, temp_c, humidity_pct}` (real mode only)
- Helpers: `clamp(x, lo, hi)`, `rnd(x, d)` (rounds like JS), `log(...)`, `fail(msg)`,
  `unpack(fmt, bytes)` (struct format subset), `u16be s16be u16le s16le u24be(bytes, off)`,
  `bits(v, lo, n)`, `crc8(bytes, poly=0x31, init=0xFF)`, `checksum8(bytes)`,
  `sleep_ms(ms)` (recorded only, at most 5 s in total), `now()`, `apparent_temp(t, rh)`

### What is not allowed (sandbox)

`import`, files, `open`, `eval/exec`, `__dunder__` attributes, `class` / `global` and similar
statements, access to module or object internals, the network. Scripts run in a separate process
(`python3 -I -S -B`) with 2 s CPU, 256 MB memory, no file writes and `nice 10`. Maximum script size: 16 kB.
All bus helpers are currently **dry runs**: no definition drives GPIO / I²C hardware yet.

### Test data (`test.mock`)

```json
{"gpio": {"6": 1, "pulses": [80, 80, 50, 26]},
 "i2c":  {"0x23": {"0x10": [1, 44]}, "0x38": {"raw": [28, 128, 0, 0, 0, 0, 0]}},
 "spi":  {"response": [0, 1, 2]},
 "uart": {"rx": [255, 134, 1, 144], "line": "T=21.5"},
 "adc":  {"0": 512},
 "dht_frame": [61, 0, 25, 3, 89]}
```

## HTTP API (8081 `/hub/sensors`)

| Method path | Description |
|---|---|
| `GET /hub/sensors` | All definitions plus warnings, conflicts, board pins, protocols, templates, API notes |
| `POST /hub/sensors` | Create (body = a definition) |
| `GET/PUT /hub/sensors/<id>` | Read / save (validated first; the previous version goes to `.bak`; an "error" conflict returns 400) |
| `POST /hub/sensors/<id>/archive` | Archive (there is no DELETE) |
| `GET /hub/sensors/<id>/export` | Export one definition (download) |
| `GET /hub/sensors/export` | Export all (`format: roomiot-sensors`) |
| `POST /hub/sensors/import?dry=1&overwrite=1` | Import; nothing is written unless everything passes; `dry=1` only checks |
| `POST /hub/sensors/check` | `{"script": "..."}` returns line errors `[{line, col, message}]` |
| `POST /hub/sensors/conflicts` | `{"def": {...}}` returns this draft's clashes with the saved definitions |
| `POST /hub/sensors/test?tz=480` | `{"def": {...}}` runs `read(ctx)` once (no need to save first) |
| `GET /hub/sensors/templates/<name>` | A template |
| `GET /hub/sensors/values?tz=480` | Current values of the simulated definitions |
| `GET /hub/sensors/<id>/series?from&to&step&tz` | Time series of a simulated definition (up to 30000 points per call, cached) |

`/api/delete` is unchanged: POST returns 405, GET on `*delete*` returns 403.

## Export / import format

```json
{"format": "roomiot-sensors", "schema_version": 1, "exported_at": "...Z",
 "board": "Orange Pi Zero (H2+)", "sensors": [ {definition}, ... ]}
```

Exporting one definition uses the same envelope (`sensors` has one entry). Every definition is
validated again on import, including the script and conflicts; if any one fails, nothing is
written. Existing ids need "overwrite"; overwritten files keep a `.bak`. The locked fields of a
built-in definition (id, kind, device_type, mode; for dht11 also model, protocol and pins) are
restored to the built-in values whether you edit or import.

## Adding a sensor

1. `/sensors.html` -> "New" -> pick a template (DHT22, AHT21, generic I²C, UART, analog, simulated ...).
2. Change the id, name, protocol settings and pins; read the conflict notes.
3. Edit the values table and the read script; the gutter marks error lines.
4. Fill in `test.mock` and press "Test read".
5. Save (writes `sensors/<id>.json`); press "Add to Home" if it should get a device entry.
6. "Export" gives you the JSON to hand to another developer, who loads it with "Import".

## How the built-ins relate to the pages

- Home, the nav bar, the Light / Air pages, custom pages and data downloads read the model, the
  values and the sampling interval from the definitions. When the server cannot be reached, only
  built-in scripts that were **not changed** fall back to the identical formula in the browser;
  changed or user definitions show the last value or "-".
- A user's simulated definitions appear in the custom-page and download value lists (`<id>.<key>`).
- If a definition file is broken or missing, the built-in one takes over (`source: builtin-fallback`,
  with a warning on the page).

## Languages

The UI ships in English only. All UI text lives in per-module tables shaped `{ en: {...} }` and the
shared `static/i18n.js` (`RoomI18n`) decides the active language (always `en` until a language pack
is registered). Server messages (validation, script and conflict errors) are English too. To add a
language later: add a table next to `en` in each module, list the language in `RoomI18n`, and add
its `<option>` to the header picker.

## Pinout, pin labels and per-reading scripts (t61u)

**Pinout.** `GET /hub/sensors/pinmap` → `{board, headers, owners, sensors}`. Headers: the soldered
3-pin debug UART header (PA4 TX, PA5 RX, GND — the DHT11 data line is on PA5 here), the 26-pin
header (not soldered on this board, drawn for planning; full numbering with 3.3V / 5V / GND) and the
13-pin header (USB / audio / IR, no GPIO). `owners[gpio]` lists every sensor claiming a pin (own
pins plus its I2C/SPI/UART bus pins; `shared` names a shared bus such as `i2c0`). The Sensors page
draws this as an SVG: power / ground distinct, free GPIO grey, claimed pins in the sensor colour
(`color` in the definition, default from a palette).

**Pin labels.** `pins[].label` (≤ 12 characters, e.g. `DAT`, `SCL`, `SDA`) is free text shown on the
GPIO chips of the sensor detail and in the pinout.

**Readings.** Each `values[]` entry may carry its own `script`:

```python
def read(ctx):
    # ctx["shared"] holds what the sensor script returned (its dict)
    return ctx["shared"].get("temp")
```

It returns one number. `value("sensor.key")` reads another reading (literal string only), e.g.
`return value("dht11.temp") - value("bme.temp")`. References are resolved by the hub before the
script runs (the DHT11 from the stored production readings — no `/dev/mem`); cycles are rejected on
save and at run time. Definitions without per-reading scripts still work: each value then reads
`shared[key]`. On first start `migrate_readings` adds the default per-reading script to existing
definitions (original kept as `sensors/<id>.json.pre-t61u`).

API: `GET /hub/sensors/<id>/readings` (all readings with current values) and
`GET /hub/sensors/<id>/readings/<key>` (one reading: value, unit, ts, mode). Both accept `?tz=<minutes east of UTC>` (default 0) — simulated day curves follow that clock, as the pages do (`tz=480` for Taipei).

**Derived page readings.** A user page (`layout.derived`) can define readings such as
`{"key": "=diff", "label": "Diff", "unit": "°C", "expr": "dht11.temp - bme.temp"}`: numbers,
`+ - * /`, parentheses, readings as `<sensor>.<key>` (built-ins also by their short page key). Charts
have `type` (`line` / `area` / `bar` / `value`) and `range` (`page` / `1h` / `6h` / `1d` / `7d`).
Downloads add the column `calc_<page>_<name>` with the expression in the CSV header / JSON meta.
For more than arithmetic, add a simulated sensor whose reading script uses `value(...)`.


## Acquisition in C: sensord (t65u)

### The picture

```
              (C, your code)                      (tmpfs, one file per sensor)          (Python, your code)
 sensord ──► plugin process per sensor ──ctx_set()──► /dev/shm/sensor_ctx/<id>.json ──► get() per reading ──► API / pages / history
   │ epoll + timerfd: WHEN to acquire                 atomic tmp + rename                 dependency graph
   │ state machine: starting → warming → ready → error                                    (value("a.b"), cycle check)
   └ Unix socket: status / acquire now / rerun / period / reload / stop   ◄── dev server (8081 only)
```

Three script areas per sensor on the Sensors page:

| area | language | runs where | job |
|---|---|---|---|
| `startup()` | C | once when the plugin process starts | open the bus, configure the chip, say how long it needs to warm up |
| `acquire()` | C | on the sensor's own schedule (period) in sensord | talk to the hardware, `ctx_set("temp", 25.1)` |
| `get()` per reading | restricted Python | in the dev server when a ctx file changes | read numbers from `ctx` only and return one value |

Example get(): `def get(): return ctx["dht11"]["temp"] + 0.1*ctx["dht11"]["hum"]`.
get() may use `value("dht11.feels_like")` for another reading; the server orders the gets so dependencies
run first and refuses a definition that makes a cycle (`get() cycle: a.x → b.y → a.x`). get() can not touch
hardware (`gpio`, `i2c`, … are rejected with "belongs in the C acquire()").

### Concepts worth learning (why it is built this way)

* **Separate "when" from "how".** The schedule (period, minimum interval, timeouts, back-off) lives in one
  place, sensord. Your C only says *how* to read the chip. Pages never trigger hardware reads; they read the
  latest ctx. This is the usual split in embedded firmware: a scheduler/main loop plus small drivers.
* **One process per plugin = isolation.** A bug (segfault, endless loop) in one sensor's C kills only that
  child. sensord sees the exit (or an acquire timeout), marks it `error`, and restarts it with back-off
  (1 s, 2 s, 4 s … 60 s; reset after the next good acquire). Children get `PR_SET_PDEATHSIG`, so they die with sensord.
* **epoll + timerfd.** sensord is single-threaded. Every event source is a file descriptor: one
  `timerfd` (CLOCK_MONOTONIC, immune to clock changes) per sensor, each child's stdout pipe, the Unix
  socket and a `signalfd`. `epoll_wait` sleeps until any of them is ready — no busy loop, no threads, no locks.
* **State machine.** `off → starting → (warming →) ready ⇄ error`. `startup()` returning `N > 0` means
  "warming for N ms" (the ENS160 needs ~3 min); acquire is gated until `ready`. A startup that takes longer than
  its timeout is an error. "Acquire now" from the page is refused while not ready, while an acquire runs, or
  if it is sooner than the minimum interval (sensors like the DHT11 must not be read too often).
* **tmpfs + atomic rename.** Each plugin writes `.<id>.json.tmp.<pid>` and `rename()`s it over `<id>.json`.
  Rename is atomic on one filesystem, so a reader sees the old file or the new file, never half a file.
  tmpfs (`/dev/shm`, RAM) costs no SD-card writes; a snapshot is copied to `data/sensord/ctx_snapshot.json`
  every 15 min. Each sensor writes only its own file, so no locking is needed between sensors.
* **Kernel driver vs user space.** Timing-critical protocols (DHT11's 1-wire-like pulses are tens of µs)
  are best done in the kernel (`dht11` IIO driver) or with exact-timing tricks; I2C chips (BH1750, ENS160) are
  easy from user space through `/dev/i2c-N` + `ioctl(I2C_SLAVE)`. With a kernel driver, acquire() only reads
  sysfs files such as `/sys/bus/iio/devices/iio:device0/in_temp_input` — the "kernel driver" source type.
* **Why the dev DHT11 does not bit-bang PA5.** Production's reader already drives PA5 through `/dev/mem` every
  60 s. Two programs toggling one pin at the same time corrupt both reads. So the dev default
  (`dht11_proxy`) reads production's latest stored reading from `127.0.0.1:8080/api/current` and writes it
  into ctx. The bit-bang template exists (on PA6, disabled) for learning; the C runtime refuses PA5.

### Source types and templates (`sensord/templates/*.c`)

| source | meaning | templates |
|---|---|---|
| custom | your own C (user-space GPIO / I2C) | `bh1750_i2c`, `ens160_i2c`, `generic_i2c`, `dht11_bitbang` (disabled), `dry_run` |
| kernel | a Linux driver does the bus work; C reads IIO sysfs | `kernel_iio`, `dht11_iio` (disabled until the overlay exists) |
| vendor | call a vendor C SDK (header + lib installed by root) | `vendor_lib` |
| sim | simulated, bit-identical to the Python sims of the pages | `bh1750_sim`, `ens160_sim`, `sim` |
| proxy | the DHT11 reading production stored | `dht11_proxy` (dev default) |

Defaults: dht11 → dht11_proxy, bh1750 → bh1750_sim, ens160 → ens160_sim, ir-led → dry_run (not run), rf433 planned.
The sims align time to the sampling period like the Python `current()`; a test (`tests/test_sensord.py`)
checks the C values equal the Python series values.

### C helper API (`sensord/sensor_api.h`)

`int startup(void)`, `int acquire(void)` return `SENSOR_OK` (0), `SENSOR_WARMING` / a positive warm-up in ms
(startup), or `SENSOR_ERROR` (< 0). Helpers: `ctx_set(key, v)`, `ctx_set_raw(text)` (≤1 kB), `ctx_status(s)`,
`ctx_error(fmt, …)`, `now_s()`, `period_s()`, `tz_min()`, `sleep_ms(ms)`, `log_msg(fmt, …)` (→ plugin log),
`read_file`, `read_double` (sysfs), `gpio_get/gpio_set(chip, line)` (libgpiod when its header is installed,
otherwise a logged dry run; PA5 refused), `i2c_open(bus, addr)`, `i2c_write`, `i2c_read`, `i2c_write_read`,
`i2c_close`, `http_get_local(port, path, buf, n)` (127.0.0.1 GET only), `json_number`, `rnd`, `clamp`,
`apparent_temp`, `sim_hash01`, `sim_noise`, `sim_hour`, `sim_weekday`, `sim_day_seed`.

### Compile, test, activate, roll back (dev 8081 only)

1. **Save & compile** saves `c` into the definition and runs `gcc -O2 -std=gnu11 -Wall` as user op0 into
   `data/sensord/build/<id>/staging`. The plugin file is `prelude + #line 1 "startup.c" + startup +
   #line 1 "acquire.c" + acquire`, so gcc's errors carry the line numbers of *your* text area; the page marks
   them in the gutter and lists them (click jumps to the line). Link errors (undefined reference) are listed too.
2. **Test run** runs the staged plugin once (`--once`, startup + one acquire, 15 s limit) into a private temp ctx.
3. **Activate** moves running → previous, staged → running, and tells sensord to reload (it restarts that plugin).
4. **Roll back** swaps running and previous and puts the previous sources back into the editor.

No sudo is involved anywhere: gcc and the plugins run as op0. The endpoints exist only in the dev server and
refuse requests that carry proxy headers (`X-Forwarded-For` …), so production 8080 can never reach them.
**Security:** code compiled here runs as op0 — it can do anything op0 can (files in /home/op0, the network,
GPIO/I2C devices op0's groups allow). It is not a sandbox; only people on the tailnet reach 8081.

### HTTP (8081)

| method + path | |
|---|---|
| GET `/hub/sensord` | daemon status (per sensor: state, pid, restarts, crashes, acq ok/err, last message), ctx docs, pipeline stats |
| POST `/hub/sensord/start` · `/acquire/<id>` · `/rerun/<id>` · `/period/<id>` `{"ms"}` | control |
| GET `/hub/sensord/templates` · `/hub/sensord/history?ref=bh1750.lux&from=&to=` | templates; get() history (data/sensord/history.db, 30 days) |
| GET `/hub/ctx` · `/hub/ctx/<id>` | the raw ctx files |
| GET / POST `/hub/sensors/<id>/build` | build status + C sources / save & compile |
| POST `/hub/sensors/<id>/build/test` · `/activate` · `/rollback` | |
| GET `/hub/sensors/<id>/driver` | read-only kernel driver / overlay status + the root steps to enable it |
| POST `/hub/sensors/check` `{"script", "entry": "get"}` | check a get() |

`/hub/sensors/<id>/readings/<key>` answers `"source": "sensord"` when the value came from a fresh ctx file
(age ≤ 3 periods + 15 s, status not error) and `"fallback"` when the Python path computed it.

### Files

```
sensord/                 C sources: sensord.c (daemon), sched.c/h (state machine + conf), ctxfile.c/h,
                         sensor_rt.c (plugin runtime + main), sensor_api.h, build.sh, tests/, templates/
roomiot/sensorbuild.py           compile / test / activate / rollback, sensord.conf, socket client, start
roomiot/sensorpipe.py            get() graph, ctx watcher, cache, history, snapshot
roomiot/sensordapi.py            the HTTP routes above + boot (migrate, build, start sensord, start watcher)
data/sensord/            bin/ (sensord, libsensorrt.a), build/<id>/{staging,current,prev}, sensord.conf,
                         sensord.sock (0600), sensord.log, logs/<id>.log, history.db, ctx_snapshot.json
/dev/shm/sensor_ctx/     <id>.json (tmpfs; /run is root-only on this board)
```

`sh sensord/build.sh [outdir]` builds the daemon + runtime, `sh sensord/build.sh test [outdir]` runs the C unit tests
(no `make` on the board). sensord is started by the dev server at boot (as op0, `setsid`, re-parented to init);
it keeps running across dev-server restarts.

### Root steps (not done; each needs you on the board with sudo)

| goal | command |
|---|---|
| real GPIO from C (libgpiod instead of the dry-run stub) | `sudo apt install libgpiod-dev` (op0 is already in group gpio) |
| I2C bus 0 on PA11/PA12 (BH1750, ENS160) | add `i2c0` to `overlays=` in `/boot/armbianEnv.txt`, reboot |
| /dev/i2c-* for op0 | `sudo groupadd -f i2c; echo 'KERNEL=="i2c-[0-9]*", GROUP="i2c", MODE="0660"' \| sudo tee /etc/udev/rules.d/60-i2c.rules; sudo usermod -aG i2c op0` (re-login) |
| keep user services / `/run/user/1000` without a login | `sudo loginctl enable-linger op0` (then sensord could be a `systemd --user` unit) |
| ctx under /run instead of /dev/shm (optional) | `/etc/tmpfiles.d/sensor_ctx.conf`: `d /run/sensor_ctx 0755 op0 op0` |
| kernel drivers dht11 / bh1750 / ens160 | not built in this kernel (6.18 sunxi); needs a kernel/module build + an overlay |

`CAP_SYS_RAWIO` is not needed (no /dev/mem in the C runtime).

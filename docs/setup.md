# op0-roomiot — setup & reproduction guide

Orange Pi Zero (Allwinner H2+/H3, armv7l) running the **Room IoT app**: `dev-frontend` (web UI + API on port **8080**, systemd `room-iot.service`)
and `sensord` (C acquisition daemon) reading an AHT20 (I2C1), an AHT21 + ENS160 combo board and a BH1750 (I2C0).
Written 2026-12-13 from what was observed on the board; updated after the legacy cleanup (section 1b) the switch to the real sensors (section 6b, t79u) and the second temperature sensor (section 6c, t88u). Commands marked **[root]** must be run by a person with sudo; nothing
in this guide needs root at run time.

## 1. Baseline observed on op0-roomiot

| item | value |
|---|---|
| OS / kernel | Armbian_community 26.11.0-trunk.33 (Debian trixie), 6.18.48-current-sunxi, armv7l |
| RAM / disk | 484 MB RAM, 7.2 GB root (≈19 % used) |
| network | LAN 192.168.1.100, tailnet 100.64.0.10, name `op0-roomiot.example.ts.net` |
| user | `op0` (uid 1000), groups incl. `i2c`, `dialout`, `sudo`, `docker` — **not** `gpio` (no such group yet) |
| `/boot/armbianEnv.txt` | `overlay_prefix=sun8i-h3`, `overlays=usbhost2 usbhost3 i2c0 i2c1` (i2c0 enabled natively; **i2c1 enabled 2026-12-13** for the remote AHT20 — backup of the previous file: `/boot/armbianEnv.txt.pre-i2c1`) |
| devices | `/dev/i2c-0` (root:i2c 0660), `/dev/gpiochip0`, `/dev/gpiochip1` (root:root **0600** — op0 cannot open them), no IIO devices |
| tools present | python3 3.13, curl, tar, rsync, `gpiodetect`, libgpiod.so.3 runtime |
| tools missing (as found) | i2c-tools (`i2cdetect`), make, node, `/usr/include/gpiod.h`. gcc, git and sqlite3 were already present when checked on 2026-12-13; **i2c-tools installed 2026-12-13 (t79u)** |
| as found (before cleanup) | an older AHT20 + IR panel stack: `ir-panel.service` (port 8080, polled I2C0 every 30 s), `nginx` (80, proxy to it), `i2c0-overlay`, `ir-gpio-overlay`, `sensor-power-gpio` (GPIO 198 = PG6 driven low) |

## 1b. Legacy cleanup done on 2026-12-13

Removed (stopped, disabled, files deleted, `daemon-reload`): `ir-panel.service`, `i2c0-overlay.service`, `ir-gpio-overlay.service`, `sensor-power-gpio.service`, their `/usr/local/bin/apply-*.sh` scripts, `/usr/local/lib/overlays/ir-gpio.dtbo`, the live `ir-gpio` configfs overlay (the `/dev/lirc*` devices are gone) and the exported GPIO 198 (PG6). `nginx.service` is stopped and disabled (package still installed; `sudo apt purge nginx nginx-common nginx-light` removes it). Home directory: `~/ir-panel`, `~/hitachi_*` and `~/__pycache__` deleted.
The `i2c0` overlay comes from `/boot/armbianEnv.txt` at boot (the `/dev/i2c-0` node appears before any configfs overlay). The old configfs `i2c0` overlay is still loaded in the running kernel (harmless, gone after the next reboot).
With `ir-panel` gone, the I2C bus no longer shows the "first transfers fail with ENXIO" effect: it was contention with that app's 30 s polling.

Port plan: **8080 = Room IoT (`room-iot.service`)**. Nothing else listens (only ssh 22, tailscale, systemd-resolved, avahi-style 5355).

## 2. Wiring (Orange Pi Zero 26-pin header)

Pin numbers are the physical header positions; the Sensors page of dev-frontend (`/sensors.html`) draws the same map.

| header pin | name | goes to |
|---|---|---|
| 1 (and 17) | 3.3 V | AHT21+ENS160 `3V3`, `CS` (ENS160 I2C mode) ; BH1750 `VCC` ; IR LED anode side (via 22 Ω LED) ; SYN115 `VCC` |
| 3 | PA12 = I2C0 SDA | AHT21+ENS160 `SDA` ; BH1750 `SDA` |
| 5 | PA11 = I2C0 SCL | AHT21+ENS160 `SCL` ; BH1750 `SCL` |
| 6 / 9 / 14 / 20 / 25 | GND | module GNDs, BH1750 `ADD` (→ 0x23), ENS160 `ADD` (→ 0x52), S8050 emitter, SYN115 GND |
| 7 | PA6 (PWM1) | 1 kΩ → S8050 base (IR LED driver) |
| 11 | PA1 (UART2 RX) | SYN115 `DAT` (RF433 transmitter, antenna = 14 cm wire) |

Notes: AHT21+ENS160 `VIN` and `NT` are unconnected. IR LED: S8050 NPN, **E → GND, B → 1 kΩ → PA6, C → 22 Ω → IR LED → 3.3 V**.
The IR LED and RF433 transmitter were **not tested** (no reference receiver yet).

I2C addresses: **BH1750 0x23**, **AHT21 0x38**, **ENS160 0x52** (all on `/dev/i2c-0`).

**I2C1 (added 2026-12-13):** `i2c1` is now enabled in `/boot/armbianEnv.txt` (overlay `/boot/dtb/overlay/sun8i-h3-i2c1.dtbo`), giving `/dev/i2c-1` (root:i2c 0660). Pins: **Pin 16 = PA19 = I2C1 SDA**, **Pin 18 = PA18 = I2C1 SCL**. A standalone **AHT20 at 0x38** is wired there and was detected and read successfully (`i2cdetect -y 1` shows 0x38; status 0x18 = calibrated, CRC OK). Since t88u it is the sensord definition **`aht20`** and the sensor of the main Temp & Humidity page (section 6c). Note: the board needs a **manual power cycle** to reboot; do not rely on `sudo reboot`.

## 3. Packages (root)

Already enough to *run* the stack (python3, curl, tar). Needed to build/extend (state 2026-12-13: gcc 14.2, git, sqlite3 and i2c-tools are installed; libgpiod-dev / gpiod / make are not):

```
[root] sudo apt update
[root] sudo apt install -y gcc make git sqlite3 i2c-tools libgpiod-dev gpiod
```

* `gcc` — required to compile new/edited plugins from the Sensors page (the prebuilt `sensord` and plugin binaries copied from op0-dht run without it, but "Save & compile" and a fresh `sensord/build.sh` need it).
* `i2c-tools` — `i2cdetect -y 0` for quick bus scans. `libgpiod-dev` — lets the C runtime use real GPIO instead of the dry-run stub. `git`, `sqlite3` — convenience.
* Optional: `nodejs` (only for the JS unit tests in `tests/`).

## 4. Device-tree overlay (root, already done here)

```
grep ^overlays= /boot/armbianEnv.txt          # must contain i2c0, e.g. overlays=usbhost2 usbhost3 i2c0
[root] sudo sed -i 's/^overlays=\(.*\)$/overlays=\1 i2c0/' /boot/armbianEnv.txt   # only if i2c0 is missing
[root] sudo reboot
```

`overlay_prefix=sun8i-h3` makes `i2c0` resolve to `/boot/dtb/overlay/sun8i-h3-i2c0.dtbo` (SCL=PA11, SDA=PA12).
Check: `ls -l /dev/i2c-0`. (Here the older `i2c0-overlay.service` also applies the same overlay through configfs; harmless.)

## 5. Permissions without root at run time (root, one-time)

I2C already works for op0 (`/dev/i2c-0` is `root:i2c 0660`, op0 is in group `i2c`). For real GPIO (needed later for the IR LED on PA6 / RF433 on PA1 from C):

```
[root] sudo groupadd -f gpio
[root] echo 'SUBSYSTEM=="gpio", KERNEL=="gpiochip[0-9]*", GROUP="gpio", MODE="0660"' | sudo tee /etc/udev/rules.d/60-gpio.rules
[root] echo 'KERNEL=="i2c-[0-9]*", GROUP="i2c", MODE="0660"' | sudo tee /etc/udev/rules.d/60-i2c.rules
[root] sudo usermod -aG gpio,i2c op0
[root] sudo udevadm control --reload && sudo udevadm trigger     # then log out/in (new SSH session) so groups apply
```

Verify: `id | tr , '\n' | grep -E 'gpio|i2c'` and `ls -l /dev/gpiochip0 /dev/i2c-0`.
Caution: PA6 / PA1 / PG6 are used by the older `ir-panel` stack (IR overlay, `sensor-power-gpio` = PG6). Don't drive them from dev-frontend while `ir-panel` is running.

## 6. Deploy Room IoT (dev-frontend + sensord) as `room-iot.service`

The tree was copied from op0-dht (`~/dev-frontend`, excluding `backup/`, logs, `__pycache__`, sockets). Layout:
`roomiot/server.py`, `static/`, `sensors/*.json` (definitions), `sensord/` (C sources, templates, `build.sh`),
`data/sensord/{bin,build}` (prebuilt binaries, same armv7l/trixie libc), `data/ctl.db`, `docs/sensor-definitions-legacy.md` (architecture), `tools/i2ctest.py`.

To reproduce on a fresh board: copy that tree to `~/dev-frontend` (rsync/tar), install gcc (section 3) so the dev server can rebuild
`sensord`/plugins when needed (`ensure_runtime()` does it automatically when sources are newer than the binaries), then install the unit:

```
[root] sudo tee /etc/systemd/system/room-iot.service >/dev/null <<'EOF'
[Unit]
Description=Room IoT web app (devserver + sensord) on port 8080
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=op0
WorkingDirectory=/home/op0/dev-frontend
Environment=DEV_PORT=8080
Environment=CTL_NOSCHED=1
Environment=DEV_UPSTREAM=http://127.0.0.1:8080
ExecStart=/usr/bin/python3 /home/op0/dev-frontend/roomiot/server.py
Restart=on-failure
RestartSec=3

[Install]
WantedBy=multi-user.target
EOF
[root] sudo systemctl daemon-reload && sudo systemctl enable --now room-iot.service
```

* `DEV_PORT=8080` — the bind port (default in the code is 8081).
* `CTL_NOSCHED=1` — the IR-controller scheduler stays off, so the app never emits IR on its own.
* `DEV_UPSTREAM=http://127.0.0.1:8080` — the app itself. Since t79u `GET /api/*` is answered locally (`roomiot/localapi.py`, from the sensord history), nothing is proxied any more; the upstream is only used by the AC detector (`roomiot/acdev.py`), which reads this app's own `/api/history`.
* The app starts `sensord` itself (as op0) and compiles missing plugin builds; both live in the service's cgroup, so `systemctl restart room-iot` restarts everything, and `systemctl stop` stops sensord and plugins too. ctx files: `/dev/shm/sensor_ctx/<id>.json` (`/run` is not writable by op0).
* Sensors: `aht20`, `aht21`, `bh1750`, `ens160` are real (sections 6b, 6c). The `dht11` definition inherited from op0-dht was archived to `sensors/archive/` (no DHT11 on this board).

Operate / verify:

```
systemctl status room-iot --no-pager; journalctl -u room-iot -n 30 --no-pager
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8080/                       # 200
curl -s -o /dev/null -w '%{http_code}\n' -X POST http://127.0.0.1:8080/api/delete      # 405
curl -s -o /dev/null -w '%{http_code}\n' 'http://127.0.0.1:8080/api/delete?x=1'        # 403
curl -s http://127.0.0.1:8080/hub/sensord | python3 -m json.tool | head -30            # sensord state per sensor
ls /dev/shm/sensor_ctx; pgrep -af 'devserver|bin/sensord'; ss -ltn                     # only 8080 (plus ssh 22)
```

## 6b. Real sensors (t79u, 2026-12-13)

| definition | chip / address | C driver | readings (`get()`, history refs) |
|---|---|---|---|
| `aht21` | AHT21, I2C0 `0x38` | `drivers/aht21/driver.c`: status 0x71 (bit 3 = calibrated, else init `BE 08 00`), trigger `AC 33 00`, wait 80 ms, read 7 bytes, CRC-8 poly 0x31 | `temp` (°C, has `offset = 0.0`), `hum` (%RH), `feels_like` (apparent temperature from `value("aht21.temp")` + hum) |
| `bh1750` | BH1750, I2C0 `0x23` | `drivers/bh1750/driver.c`: power on `0x01`, continuous H-res `0x10`; acquire reads 2 bytes, lx = count / 1.2 (re-inits if the read fails) | `lux` |
| `ens160` | ENS160, I2C0 `0x52` | `drivers/ens160/driver.c`: PART_ID must be 0x0160, OPMODE set to STANDARD (0x02) only if it is not already; acquire writes the AHT21 reading (from `/dev/shm/sensor_ctx/aht21.json`) to TEMP_IN/RH_IN, then reads DATA_STATUS..ECO2 (0x20-0x25) | `eco2`, `tvoc`, `aqi`, `validity` (0 normal, 1 warm-up, 2 initial start-up, 3 invalid) |

* Data path: sensord timer (60 s each) → plugin `acquire()` → `/dev/shm/sensor_ctx/<id>.json` → Python `get()` per reading (`roomiot/sensorpipe.py`) → `data/sensord/history.db` (table `readings(ts, ref, value)`, 30 days kept). The pages read only that: `/api/current|history|stats|export` (temperature page, `roomiot/localapi.py`, AHT21) and `/hub/sensors/<id>/series` (Light / Air pages, only buckets that have data). There are **no simulated values or Python fallbacks** for real sensors: no fresh sensord reading = "–" / `disconnected`.
* The C runtime (`sensord/sensor_rt.c`) retries an I2C read/write up to 5 times (1 ms apart) on `EAGAIN/ENXIO/EBUSY/EREMOTEIO/EIO/ETIMEDOUT`.
* Self-heating: the ENS160 heater warms the AHT21 on the same module (about +3-4 °C here). Set `offset` in the `aht21` → `temp` reading's `get()` (Sensors page) after comparing with a reference thermometer; `feels_like` follows automatically. The ENS160 compensation intentionally uses the raw AHT21 value.
* Built-in definitions live in `roomiot/sensordefs_builtin.py` (written to `sensors/<id>.json` only when the file is missing). The C part comes from `sensorbuild.DEFAULT_TEMPLATE` and is compiled automatically at start if there is no build yet.
* Rebuild a plugin by hand: `curl -X POST -d '{}' localhost:8080/hub/sensors/<id>/build`, then `.../build/test` (one real read, private ctx dir), then `.../build/activate`.
* Fresh start of the history (what t79u did): `sudo systemctl stop room-iot; rm -f data/sensord/history.db* data/sensord/ctx_snapshot.json /dev/shm/sensor_ctx/*.json; sudo systemctl start room-iot`.
* Sampling rate: Home → Sampling rates (saves `sampling.interval_s` in the definition and applies it to sensord at once), or the Sensors page. No rebuild needed.

## 6c. Two temperature & humidity pages (t88u, 2026-12-13)

| definition | chip / bus / address | where | used for |
|---|---|---|---|
| `aht20` | AHT20, **I2C1** (`/dev/i2c-1`, pin 16 PA19 SDA / pin 18 PA18 SCL), `0x38` | standalone, on a 20-30 cm lead away from the board | room temperature / humidity: the built-in device `temp` (**Temp & Humidity**, `index.html`), `/api/current, /recent, /history, /stats, /export, /config`, the AC detector |
| `aht21` | AHT21, I2C0 `0x38` | on the AHT21+ENS160 combo board, stuck to the Orange Pi case (reads ~5-7 °C high / ~15 %RH low) | its own user page **AHT21 (Combo)** (`page.html?id=aht21`) and the raw input of the ENS160 compensation (`aht21.json` ctx file, unchanged) |

* Both AHTs have the address `0x38`: that is no clash because they are on different buses. `sensordefs.conflicts()` keys the address check on `(bus, address)` (same bus + same address is still an error). `drivers/aht20/driver.c` uses `#define BUS 1`, `drivers/aht21/driver.c` `#define BUS 0`; both retry I2C 5 x 1 ms and verify the CRC-8.
* The main device `temp` is `sensor: aht20` (`devreg.DEFAULT`, `sensordefs_builtin.DEVICE_SENSOR`, `static/nav.js`, `static/sensors-client.js`). History in `data/sensord/history.db` was **kept**: the old `aht21.*` rows stay (they show on the AHT21 page); `aht20.*` rows start with the first sample after t88u (2026-12-13 14:17 UTC+8).
* The second page is a normal user page of the multi-panel system (`devices.json`, id `aht21`, nav order 2): 5 tiles (AHT21 temperature, humidity, feels like, and the two differences to the AHT20) and 4 charts (AHT21 alone, temperature AHT21 vs AHT20, humidity AHT21 vs AHT20, the differences). Derived readings: `aht21.temp - temp`, `aht21.hum - hum` (the plain keys `temp` / `hum` are the AHT20).
* User-page catalogue: `devreg.values_catalog()` and `RoomSensors.extendCatalog()` now add the values of **every** simulated or real definition that is not a built-in device's own sensor as `<def id>.<key>`. Home lists every real definition (`/hub/status` -> `sensors`), so the AHT21 shows up there although it has no device of its own.
* `static/page.js`: tiles of a real definition come from `/hub/sensors/<id>/readings` (they used to be computed from the room sensor's /api, wrong for a second real sensor); each chart is built separately (a chart that compares two sensors only spans the shorter history, the others keep theirs); readings of a page that mixes sensors are prefixed with their model.
* Add another sensor the same way: a definition file in `sensors/` (or the Sensors page), then **Add page** on Home and pick its readings.

## 6d. Sensor drivers, preferences and derived readings (t92u + t93u, 2026-12-13)

Full guide: [`~/dev-frontend/docs/driver-guide.md`](driver-guide.md) (how a driver works, how to add one, formulas, staleness rules).

* Hardware facts are read-only manifests in git: `drivers/{aht20,aht21,bh1750,ens160}/manifest.json` (chip, bus, address, header pins,
  raw readings with range/accuracy, C plugin path, `depends_on`, default `derive(raw)` in `derived_py`).
* What the user may change lives in `data/sensor_prefs.json` (untracked): display name, `sampling.interval_s` (within the manifest's
  min/max), `enabled`, `derived_py`. Effective config = manifest + prefs (`drivers.effective()`). Old `sensors/<id>.json` files of the four
  built-ins were moved to `sensors/archive/pre-t92u/` and only used once to seed the prefs.
* Per-sensor derived readings (t93u): one Python function per sensor, `def derive(raw): return {...}` (manifest
  `derived_py`, user copy in prefs `derived_py`), run by `roomiot/derivepy.py` (ast checks + restricted builtins + step budget).
  Values may be numbers or strings; stored with the same `ts` as the raw sample: numbers in `readings` (unchanged,
  e.g. `aht20.feels_like`), strings in the new `readings_text(ts, ref, text)` table (e.g. `ens160.air_quality`).
* Cross-sensor formulas on pages (e.g. AHT21 − AHT20) use `roomiot/mathexpr.py` / `static/derive.js` (one grammar), computed only
  at query time, never stored; inputs are paired within `max_skew = max(180 s, 2 × the largest sampling interval)`,
  otherwise the point is null and live tiles show `– · stale: <id>`.
* APIs (port 8080 only): `GET /hub/drivers[/<id>]`, `PUT /hub/drivers/<id>/prefs`, `POST /hub/drivers/<id>/preview` (`{code}`: runs derive(raw) on the live pool
  file, nothing saved), `POST /hub/drivers/<id>/test-read`, `POST /hub/sensord/reload`. The old in-browser C/Python editing routes
  (`POST /hub/sensors`, templates, check, test, import, conflicts, archive, build) answer 410. `/api/delete` stays blocked (POST 405, GET 403).
* UI: Home has no sampling section any more; a sensor row opens `sensors.html?id=<id>`. `sensors.html` opens in **Basic**
  (name, interval, enabled, live readings, a derive(raw) code box with Test / Save / Reset); **Advanced** shows
  Hardware & Wiring (editable connection and pin records), raw-reading spec, sensord runtime, the pool document and Test read / Restart plugin / Reload sensord.
* RAM pool moved to `/run/sensor_ctx`: systemd-logind (`RemoveIPC=yes`, Debian default) deleted every `/dev/shm` file owned by op0 whenever
  op0's last ssh session ended, so live values / ENS160 compensation vanished until the next sample. Drop-in (root, done):
  ```
  # /etc/systemd/system/room-iot.service.d/t92u-ctx.conf
  [Service]
  RuntimeDirectory=sensor_ctx
  RuntimeDirectoryMode=0755
  Environment=SENSOR_CTX_DIR=/run/sensor_ctx
  ```
  then `sudo systemctl daemon-reload && sudo systemctl restart room-iot.service`. The ENS160 plugin reads `$SENSOR_CTX_DIR/aht21.json`.
* Checks: `python3 tests/test_derivepy.py`, `python3 tests/test_drivers.py`, `python3 tests/test_mathexpr.py`, `node tests/test_derive_stale.js` (needs node, run on a PC).
* Rollback point: git tag `pre-t92u-checkpoint`; backup of history.db / devices.json / sensors/ / sensord.conf in `~/backup/t92u/`.
  After changing drivers or overlays never `sudo reboot` this board: it needs a manual power cycle.

## 7. Verify the hardware (no root)

```
i2cdetect -y 0                      # after installing i2c-tools: expect 23 38 52
python3 ~/dev-frontend/tools/i2ctest.py 0     # real reads of BH1750 / AHT21 / ENS160 (works without i2c-tools)
```

**I2C quirk (gone):** while the old `ir-panel` app was polling the bus, the first 1–3 transfers after idle failed with `ENXIO (6)`. With that app removed the bus is clean on the first try. `i2ctest.py` still retries a few times (harmless) — if you see ENXIO again, look for another process using `/dev/i2c-0`. Scanning all 112 addresses is slow (~100 ms per absent address); `i2ctest.py` only probes 0x23/0x38/0x52/0x5c unless `--full`.

Results on 2026-12-13 after the cleanup: bus scan shows **0x23 0x38 0x52**. BH1750 → 25.8 lx; AHT21 → 33.2 °C / 51.4 % RH (CRC ok; warm because the module sits next to the ENS160); ENS160 → PART_ID 0x0160, standard mode, AQI 2, TVOC ≈104 ppb, eCO2 ≈556 ppm, but still in its "initial start-up" validity state (a brand-new ENS160 needs ~1 h of running before values are trustworthy). (Earlier the same day the BH1750 did not answer; it did after the cleanup/rewiring.)

## 8. Autostart

`room-iot.service` is enabled, so the app and sensord come back after a reboot (`systemctl is-enabled room-iot`). After a reboot check `/dev/i2c-0` exists (comes from the `i2c0` overlay in armbianEnv).

## 9. Known gaps

* The AHT21 on the combo board reads about 5-7 °C high and ~15 %RH low (ENS160 heater plus the Orange Pi case it is stuck to); its `offset` is 0.0 on purpose: the AHT20 is the room reference and the second page shows the difference.
* ENS160 `validity` is 2 (initial start-up) for the first hour after every power-up of the board.
* The JS tests in `tests/*.js` pass (t88u refreshed `test_nav.js` / `test_t61u.js` for the AHT20). Many Python tests (`test_sensors.py`, `test_hub.py`, `test_sensord.py`, `test_readings.py`) still encode the op0-dht model (DHT11 real, BH1750/ENS160 simulated) and fail on those expectations (27 failures before and after t88u); they need rewriting for this board.
* IR LED (PA6) and RF433 (PA1) are wired but untested; real GPIO from C needs `libgpiod-dev` and the gpio group (sections 3 and 5). `/dev/lirc*` no longer exist (the old IR overlay was removed).
* The web app is unauthenticated (reachable on LAN and tailnet).

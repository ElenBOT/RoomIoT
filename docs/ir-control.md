# IR-AC control (8081 dev only, t24u)

This page and API live only on the 8081 dev frontend (`~/dev-frontend`).
They do **not** write `/var/lib/dht-web/readings.db`, do not change
`dht-web.service`, and do not enable GPIO.

## What it is

- Page: `/ir-ac.html` — a remote-style control surface (brand, power,
  setpoint, mode, fan, swing, sleep) plus a visual rule builder and an
  activity log.
- API: `/ctl/*` on port 8081 (JSON). GET `/api/*` is still a read-only
  proxy to production 8080; `delete` / `clear` / `reset` / `remove` /
  `wipe` stay blocked.
- Store: `~/dev-frontend/data/ctl.db` (override with `$CTL_DATA`).
- Sender: dry-run only. Commands are logged as the frame that *would*
  have been sent.

The 8081 process is started with `nohup` and is **not** a systemd unit.
The scheduler thread therefore stops on reboot until 8081 is started
again.

## Rule language

A small IF/THEN language that the visual builder also generates. We
chose this over “user Python on the board” so:

- a phone user can build automations without a sandbox,
- the text is reviewable and validatable,
- there is no `eval` / `exec` path.

Times and weekdays use **Asia/Taipei**, not the board’s UTC clock.

```
rule "Too hot: turn on"
pri 20
enabled yes
if temp >= 28 for 10 min
then power on, mode cool, set 26, fan auto
hysteresis 1
min-on 20 min
min-off 15 min

rule "Weeknight off"
pri 40
if time in 23:00-07:00 and day in mon-fri
then power off
```

- Sensors: `temp`, `hum` (real, from `/api/current` + `/api/history`);
  `tvoc`, `eco2`, `aqi`, `lux` (demo, labelled in the UI);
  `ac_on` (from `/api/ac` detection).
- Operators: `>= <= > < == !=`. Optional `for N min` (also `s` / `h`).
- Time windows wrap midnight. Days: `mon-fri`, `sat,sun`, `daily`.
- Conditions in a rule are AND. For OR, write two rules.
- Higher `pri` wins when two enabled rules match in the same tick.
- Hysteresis applies to numeric sensor conditions once a rule has
  latched (e.g. `temp >= 28` with `hysteresis 1` stays true until
  temp < 27).
- Global compressor protection (min-on, min-off, cooldown) applies to
  both manual sends and rules. A rule may raise its own min-on/min-off
  floors. The remote can override with an explicit “Send anyway”.

The scheduler evaluates enabled rules about every 60 seconds (one
background thread).

## API

| Method | Path | Purpose |
|--------|------|---------|
| GET    | `/ctl/health` | process + scheduler status |
| GET/POST | `/ctl/state` | brand, last-sent, pending, safety, snapshot |
| POST   | `/ctl/send` | dry-run send `{state, force?, source?}` |
| GET    | `/ctl/brands` | brand catalog |
| GET    | `/ctl/sensors?refresh=1` | snapshot + real/demo tags |
| GET    | `/ctl/rules` | list |
| POST   | `/ctl/rules` | create (one or several rules in `text`) |
| GET/PUT/DELETE | `/ctl/rules/<id>` | read / update / delete |
| POST   | `/ctl/rules/<id>/enable` | `{enabled: true/false}` |
| POST   | `/ctl/rules/validate` | `{text}` |
| POST   | `/ctl/rules/simulate` | `{from,to,text? or ids?, include_disabled?}` |
| GET    | `/ctl/rules/examples` | built-in templates (disabled) |
| GET    | `/ctl/log?limit=` | activity log (newest first) |

POST to any other path on 8081 is still `405 read-only dev proxy`.

## Hardware path (later; not enabled)

The board is an Orange Pi Zero (Allwinner H2+, armv7l). A typical IR
emitter is an IR LED + transistor on a GPIO, driven at ~38 kHz.

Recommended later path, in order:

1. **Confirm the pin and kernel support** before wiring. On Allwinner
   boards this is usually a `gpio-ir-tx` / `sunxi-ir` overlay, not an
   ESP8266 pin map. Do not enable an overlay or export a GPIO until
   the LED is in place and the pin is confirmed.
2. **Encode the frame in software.** IRremoteESP8266 is the best
   catalog of AC protocol encodings (`DAIKIN`, `PANASONIC_AC`,
   `GREE`, `MITSUBISHI_AC`, …) but it targets ESP, not this SoC. Port
   or translate the protocol for the chosen brand to raw mark/space
   timings (µs). Python helpers such as `hvac_ir` cover only some
   brands; treat them as a starting point, not a complete library.
3. **Transmit with `ir-ctl`** (v4l-utils) on a `lirc` / `gpio-ir-tx`
   character device, *or* a small C helper using `pigpio` / `lgpio`
   wave timing. `LIRC` + `irsend` is the older equivalent.
4. **Plug it in behind `BrandSender`.** `roomiot/ctl/ir.py` already has a
   `DryRunSender` and a `BrandSender` protocol. A future `IrCtlSender`
   should implement the same `send(brand_id, state) -> dict` shape and
   be selected by a config flag (default remains dry-run). Keep a
   per-brand encoder map using the `protocol` field already stored in
   the catalog (Heran/Maxe are often Gree OEM, etc.). Confirm the
   exact variant (DAIKIN vs DAIKIN216, …) against the indoor unit.

Until that lands, every command is stored with `dry_run=1`.

## Resource budget

The control DB is tiny (WAL, `cache_size=-500` ≈ 500 KiB). The
scheduler does one tick per minute: one `/api/current`, optionally a
short `/api/history` lookback for `for N min` conditions, and a
bounded log table (last 500 rows). It must stay well under the board’s
~484 MiB RAM; measure RSS of the 8081 process after deploy.

## Tests

From `dev/`:

```
python3 -m unittest tests.test_rules tests.test_ir tests.test_store
```

API checks: `tests/run_api.sh` (curl against 8081).

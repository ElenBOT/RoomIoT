"""t59u built-in sensor definitions and editor templates (schema_version 1).

BUILTINS are the five devices of this hub. t79u (op0-roomiot): AHT21, BH1750 and ENS160
are real (I2C0, read by the sensord C plugins), IR LED dry-run, RF 433 MHz planned. They are written to
sensors/<id>.json on first start (never overwritten) and are the fallback whenever a
file is missing or unreadable, so the app keeps working with no sensors/ folder at all.

TEMPLATES are starting points for "Add sensor" in sensors.html; their scripts run in
dry-run mode against the mock data in ``test.mock``.
"""

DHT11_SCRIPT = '''\
# DHT11 on PA5 (one-wire, 40-bit frame).
# The production reader (dht11.c in /opt/dht-web) samples the pin and stores the
# reading; this definition decodes the same 5-byte frame:
#   [hum_int, hum_dec, temp_int, temp_dec, checksum]
# In the dev server gpio.dht_frame() rebuilds the frame from the latest stored
# reading, so a test read never touches /dev/mem.

def read(ctx):
    f = gpio.dht_frame(ctx["pins"]["data"])
    if f is None:
        fail("no reading stored yet")
    if checksum8(f[0:4]) != f[4]:
        fail("checksum mismatch")
    hum = f[0] + f[1] * 0.1
    temp = (f[2] & 0x7F) + f[3] * 0.1
    if f[2] & 0x80:
        temp = -temp
    return {"temp": rnd(temp, 1), "hum": rnd(hum, 1),
            "feels_like": rnd(apparent_temp(temp, hum), 1)}
'''

BH1750_SIM_SCRIPT = '''\
# BH1750 light sensor - SIMULATED (no sensor is wired yet).
# Makes the indoor-light demo curve the Light page has always shown:
# daylight through a window plus an evening lamp and a few night wake-ups.
# A real BH1750 would be read like the "BH1750" template:
#   i2c.write(ADDR, [0x10]); sleep_ms(180); lux = u16be(i2c.read_raw(ADDR, 2)) / 1.2

def daylight(t):
    h = sim.hour(t)
    dawn = 6.0
    dusk = 18.0
    day = 0
    if h >= dawn and h < dusk:
        x = (h - dawn) / (dusk - dawn)
        elev = math.sin(math.pi * x)
        peak = 52 + 22 * sim.noise(t, 3 * 86400, 40)
        cloud = 0.58 + 0.42 * sim.noise(t, 1500, 41)
        day = 4 + peak * math.pow(elev, 1.15) * cloud
        day += max(0, sim.noise(t, 2400, 42) - 0.78) * 40
    elif h >= dusk and h < 19.0:
        k = (19.0 - h) / 1.0
        day = 4 * k * k
    elif h >= 5.3 and h < dawn:
        k = (h - 5.3) / 0.7
        day = 4 * k * k
    return day

def lamp(t):
    seed = sim.day_seed(t)
    h = sim.hour(t)
    lx = 0
    ev_start = 18.15 + 0.55 * sim.hash01(seed * 17 + 1)
    ev_end = 22.15 + 1.05 * sim.hash01(seed * 17 + 2)
    if h >= ev_start and h < ev_end:
        lx = 210 + 90 * sim.hash01(seed * 17 + 3)
        if sim.hash01(seed * 17 + 4) > 0.48:
            g0 = ev_start + 1.0 + 1.6 * sim.hash01(seed * 17 + 5)
            g1 = g0 + (12 + 22 * sim.hash01(seed * 17 + 6)) / 60
            if h >= g0 and h < g1:
                lx = 0
    if sim.hash01(seed * 17 + 7) > 0.60:
        n0 = 1.5 + 2.6 * sim.hash01(seed * 17 + 8)
        n1 = n0 + (7 + 13 * sim.hash01(seed * 17 + 9)) / 60
        if h >= n0 and h < n1:
            lx = 140 + 50 * sim.hash01(seed * 17 + 10)
    return lx

def read(ctx):
    t = ctx["t"]
    lx = daylight(t) + lamp(t)
    m = math.floor(t / 60)
    if sim.hash01(m * 31 + 19) > 0.993:
        lx *= 0.30 + 0.25 * sim.hash01(m + 21)
    jitter = (sim.noise(t, 90, 18) - 0.5) * max(1.2, lx * 0.03)
    return {"lux": clamp(rnd(lx + jitter), 0, 65535)}
'''

ENS160_SIM_SCRIPT = '''\
# ENS160 air-quality sensor - SIMULATED (no sensor is wired yet).
# Room activity: breakfast, lunch and evening cooking raise TVOC / eCO2.
# AQI 1-5 follows TVOC (approximate demo mapping).
# A real ENS160 would be read like the "ENS160" template (registers 0x21-0x25).

def aqi_from_tvoc(tvoc):
    if tvoc < 70:
        return 1
    if tvoc < 200:
        return 2
    if tvoc < 600:
        return 3
    if tvoc < 1500:
        return 4
    return 5

def read(ctx):
    t = ctx["t"]
    h = sim.hour(t)
    dow = sim.weekday(t)
    weekend = dow == 0 or dow == 6
    activity = 0.15 + 0.1 * sim.noise(t, 7200, 21)
    if h >= 7.5 and h <= 8.5:
        activity += 0.4 if weekend else 0.9
    if h >= 11.5 and h <= 13.5:
        activity += 0.5 if weekend else 0.7
    if h >= 18 and h <= 21.5:
        activity += 0.6 + 0.8 * sim.noise(t, 1800, 22)
    if h >= 21.5 and h <= 23:
        activity += 0.25
    if h >= 1 and h <= 6:
        activity *= 0.4
    tvoc = clamp(rnd(50 + activity * 900 + (sim.noise(t, 600, 23) - 0.5) * 80), 0, 65000)
    eco2 = clamp(rnd(420 + activity * 900 + (sim.noise(t, 600, 24) - 0.5) * 60), 400, 65000)
    return {"eco2": eco2, "tvoc": tvoc, "aqi": aqi_from_tvoc(tvoc)}
'''

OUTPUT_SCRIPT = '''\
# Output device: nothing to read. The IR sender lives in /ctl (dry run).
def read(ctx):
    return {}
'''

V_TEMP = {"key": "temp", "label": "Temperature", "unit": "°C", "min": 0, "max": 50, "decimals": 1, "color": "#e0663d"}
V_HUM = {"key": "hum", "label": "Humidity", "unit": "%RH", "min": 20, "max": 90, "decimals": 0, "color": "#2f7fd1"}
V_FEELS = {"key": "feels_like", "label": "Feels like", "unit": "°C", "min": -10, "max": 60, "decimals": 1, "color": "#0f766e"}
# t79u/t88u: AHT20 / AHT21 readings. offset corrects self-heating (0.0 = raw value).
def _aht_gets(sid, hint):
    temp = ('def get():\n'
            '    # offset in °C added to the raw %s value; 0.0 = raw.\n%s'
            '    offset = 0.0\n'
            '    return rnd(ctx["%s"]["temp"] + offset, 2)\n') % (sid.upper(), hint, sid)
    feels = ('def get():\n'
             '    # uses the temp reading (with its offset) and the humidity\n'
             '    return rnd(apparent_temp(value("%s.temp"), ctx["%s"]["hum"]), 1)\n') % (sid, sid)
    return temp, feels
AHT21_TEMP_GET, AHT21_FEELS_GET = _aht_gets("aht21",
    '    # The ENS160 heater on the same module warms the AHT21: compare with a reference\n'
    '    # thermometer after ~30 min and put the difference here, e.g. -3.5\n')
AHT20_TEMP_GET, AHT20_FEELS_GET = _aht_gets("aht20",
    '    # The AHT20 sits away from the board, so it normally needs no correction; compare it\n'
    '    # with a reference thermometer and put the difference here if it does.\n')

BUILTINS = [
    {
        "schema_version": 1, "id": "aht20", "name": "AHT20 room sensor", "model": "AHT20", "vendor": "Aosong (ASAIR)",
        "notes": "Standalone AHT20 on I2C1 (PA18 SCL / PA19 SDA, header pins 18 / 16), address 0x38, on a 20-30 cm lead away from the board. Read by the C plugin in sensord. This is the room temperature / humidity sensor of the Temp & Humidity page.",
        "kind": "sensor", "device_type": "temp_hum", "mode": "real",
        "protocol": {"type": "i2c", "bus": 1, "address": 0x38, "speed_khz": 100},
        "pins": [],
        "sampling": {"interval_s": 60, "min_s": 2, "max_s": 3600},
        "values": [dict(V_TEMP, min=-40, max=85, get=AHT20_TEMP_GET), dict(V_HUM, min=0, max=100, decimals=1),
                   dict(V_FEELS, get=AHT20_FEELS_GET)],
        "script": DHT11_SCRIPT,
        "test": {"mock": {}},
    },
    {
        "schema_version": 1, "id": "aht21", "name": "AHT21 combo board", "model": "AHT21", "vendor": "Aosong (ASAIR)",
        "notes": "AHT21 on the AHT21+ENS160 combo board (stuck on the Orange Pi case), I2C0 (PA11 SCL / PA12 SDA), address 0x38. Read by the C plugin in sensord. Its reading also feeds the ENS160 compensation. Board self-heating and the Orange Pi warm it by several degrees: it is kept as a second page to compare with the AHT20.",
        "kind": "sensor", "device_type": "temp_hum", "mode": "real",
        "protocol": {"type": "i2c", "bus": 0, "address": 0x38, "speed_khz": 100},
        "pins": [],
        "sampling": {"interval_s": 60, "min_s": 2, "max_s": 3600},
        "values": [dict(V_TEMP, min=-40, max=85, get=AHT21_TEMP_GET), dict(V_HUM, min=0, max=100, decimals=1),
                   dict(V_FEELS, get=AHT21_FEELS_GET)],
        "script": DHT11_SCRIPT,
        "test": {"mock": {}},
    },
    {
        "schema_version": 1, "id": "bh1750", "name": "BH1750 light", "model": "BH1750", "vendor": "ROHM",
        "notes": "BH1750 on I2C0 (PA11 SCL / PA12 SDA), address 0x23 (ADDR low). Read by the C plugin in sensord (continuous high-resolution mode, lx = count / 1.2).",
        "kind": "sensor", "device_type": "light", "mode": "real",
        "protocol": {"type": "i2c", "bus": 0, "address": 0x23, "speed_khz": 100},
        "pins": [],
        "sampling": {"interval_s": 60, "min_s": 30, "max_s": 3600},
        "values": [{"key": "lux", "label": "Illuminance", "unit": "lx", "min": 0, "max": 65535, "decimals": 1, "color": "#c48a16"}],
        "script": BH1750_SIM_SCRIPT,
        "test": {"mock": {}},
    },
    {
        "schema_version": 1, "id": "ens160", "name": "ENS160 air quality", "model": "ENS160", "vendor": "ScioSense",
        "notes": "ENS160 on the AHT21+ENS160 module, I2C0 (PA11 SCL / PA12 SDA), address 0x52. Read by the C plugin in sensord (STANDARD mode); the AHT21 reading is written to TEMP_IN / RH_IN for compensation. Needs ~3 min warm-up after power-on; validity 2 = initial start-up (first hour of a new chip).",
        "kind": "sensor", "device_type": "air", "mode": "real",
        "protocol": {"type": "i2c", "bus": 0, "address": 0x52, "speed_khz": 100},
        "pins": [],
        "sampling": {"interval_s": 60, "min_s": 30, "max_s": 3600},
        "values": [
            {"key": "eco2", "label": "eCO₂", "unit": "ppm", "min": 400, "max": 65000, "decimals": 0, "color": "#3b82c4"},
            {"key": "tvoc", "label": "TVOC", "unit": "ppb", "min": 0, "max": 65000, "decimals": 0, "color": "#0f9d8e"},
            {"key": "aqi", "label": "AQI", "unit": "", "min": 1, "max": 5, "decimals": 0, "color": "#7c5cbf"},
            {"key": "validity", "label": "Validity", "unit": "", "min": 0, "max": 3, "decimals": 0, "color": "#64748b"},
        ],
        "script": ENS160_SIM_SCRIPT,
        "test": {"mock": {}},
    },
    {
        "schema_version": 1, "id": "ir-led", "name": "IR transmitter (AC remote)", "model": "IR LED (dry-run)", "vendor": "",
        "notes": "Output device. Commands from the AC remote page are only simulated for now (/ctl dry-run): no pin is assigned and no infrared is sent. Fill in the pin once it is decided.",
        "kind": "output", "device_type": "ir_ac", "mode": "dry_run",
        "protocol": {"type": "gpio", "carrier_khz": 38},
        "pins": [{"role": "tx", "gpio": "", "num": None, "dir": "out", "pull": "none"}],
        "sampling": {"interval_s": 60, "min_s": 60, "max_s": 3600},
        "values": [],
        "script": OUTPUT_SCRIPT,
        "test": {"mock": {}},
    },
    {
        "schema_version": 1, "id": "rf433", "name": "RF 433 MHz transceiver", "model": "RF 433MHz", "vendor": "",
        "notes": "Placeholder: no hardware or code yet.",
        "kind": "output", "device_type": "rf433", "mode": "planned",
        "protocol": {"type": "gpio"},
        "pins": [{"role": "tx", "gpio": "", "num": None, "dir": "out", "pull": "none"},
                 {"role": "rx", "gpio": "", "num": None, "dir": "in", "pull": "none"}],
        "sampling": {"interval_s": 60, "min_s": 60, "max_s": 3600},
        "values": [],
        "script": OUTPUT_SCRIPT.replace("The IR sender lives in /ctl (dry run).", "Planned: no hardware yet."),
        "test": {"mock": {}},
    },
]

# registry device id -> definition id (the five built-in devices)
DEVICE_SENSOR = {"temp": "aht20", "light": "bh1750", "air": "ens160", "ac": "ir-led", "rf433": "rf433"}


def _aht21_mock(t=24.6, h=58.2):
    hr = int(h / 100.0 * (1 << 20))
    tr = int((t + 50) / 200.0 * (1 << 20))
    b = [0x1C, (hr >> 12) & 0xFF, (hr >> 4) & 0xFF, ((hr & 0x0F) << 4) | ((tr >> 16) & 0x0F), (tr >> 8) & 0xFF, tr & 0xFF]
    c = 0xFF
    for x in b:
        c ^= x
        for _ in range(8):
            c = ((c << 1) ^ 0x31) & 0xFF if c & 0x80 else (c << 1) & 0xFF
    return b + [c]


TEMPLATES = [
    {
        "template": "dht11", "title": "DHT11 temperature & humidity (single-wire)",
        "def": {
            "schema_version": 1, "id": "dht11-2", "name": "DHT11 temperature & humidity", "model": "DHT11", "vendor": "Aosong (ASAIR)",
            "notes": "", "kind": "sensor", "device_type": "temp_hum", "mode": "dry_run",
            "protocol": {"type": "gpio-1wire"},
            "pins": [{"role": "data", "gpio": "PA6", "num": 6, "dir": "inout", "pull": "up"}],
            "sampling": {"interval_s": 60, "min_s": 2, "max_s": 3600},
            "values": [V_TEMP, V_HUM, V_FEELS],
            "script": DHT11_SCRIPT.replace("on PA5", "on a GPIO").replace(
                "# The production reader (dht11.c in /opt/dht-web) samples the pin and stores the\n# reading; this definition decodes the same 5-byte frame:",
                "# Decodes the 5-byte frame:").replace(
                "# In the dev server gpio.dht_frame() rebuilds the frame from the latest stored\n# reading, so a test read never touches /dev/mem.",
                "# Dry run: the frame comes from test.mock.dht_frame."),
            "test": {"mock": {"dht_frame": [61, 0, 25, 3, 89]}},
        },
    },
    {
        "template": "dht22", "title": "DHT22 / AM2302 temperature & humidity (single-wire)",
        "def": {
            "schema_version": 1, "id": "dht22", "name": "DHT22 temperature & humidity", "model": "DHT22", "vendor": "Aosong (ASAIR)",
            "notes": "", "kind": "sensor", "device_type": "temp_hum", "mode": "dry_run",
            "protocol": {"type": "gpio-1wire"},
            "pins": [{"role": "data", "gpio": "PA6", "num": 6, "dir": "inout", "pull": "up"}],
            "sampling": {"interval_s": 60, "min_s": 2, "max_s": 3600},
            "values": [dict(V_TEMP, min=-40, max=80), dict(V_HUM, min=0, max=100, decimals=1), V_FEELS],
            "script": '''\
# DHT22 / AM2302: 40-bit frame, humidity and temperature are 16-bit x0.1,
# temperature bit 15 = negative.

def read(ctx):
    f = gpio.dht_frame(ctx["pins"]["data"])
    if f is None:
        fail("no frame")
    if checksum8(f[0:4]) != f[4]:
        fail("checksum mismatch")
    hum = u16be(f, 0) / 10
    raw = u16be(f, 2)
    temp = (raw & 0x7FFF) / 10
    if raw & 0x8000:
        temp = -temp
    return {"temp": temp, "hum": hum, "feels_like": rnd(apparent_temp(temp, hum), 1)}
''',
            "test": {"mock": {"dht_frame": [0x02, 0x4C, 0x00, 0xFB, 0x49]}},
        },
    },
    {
        "template": "bh1750", "title": "BH1750 light (I²C)",
        "def": {
            "schema_version": 1, "id": "bh1750-2", "name": "BH1750 light", "model": "BH1750", "vendor": "ROHM",
            "notes": "", "kind": "sensor", "device_type": "light", "mode": "dry_run",
            "protocol": {"type": "i2c", "bus": 0, "address": 0x23, "speed_khz": 100},
            "pins": [],
            "sampling": {"interval_s": 60, "min_s": 30, "max_s": 3600},
            "values": [{"key": "lux", "label": "Illuminance", "unit": "lx", "min": 0, "max": 65535, "decimals": 1, "color": "#c48a16"}],
            "script": '''\
# BH1750: continuous high-resolution mode (0x10), 1 lx resolution, 120-180 ms.

def read(ctx):
    addr = ctx["protocol"]["address"]
    i2c.write(addr, [0x10])
    sleep_ms(180)
    raw = i2c.read_raw(addr, 2)
    return {"lux": rnd(u16be(raw) / 1.2)}
''',
            "test": {"mock": {"i2c": {"0x23": {"raw": [0x01, 0x2C]}}}},
        },
    },
    {
        "template": "ens160", "title": "ENS160 air quality (I²C)",
        "def": {
            "schema_version": 1, "id": "ens160-2", "name": "ENS160 air quality", "model": "ENS160", "vendor": "ScioSense",
            "notes": "", "kind": "sensor", "device_type": "air", "mode": "dry_run",
            "protocol": {"type": "i2c", "bus": 0, "address": 0x53, "speed_khz": 100},
            "pins": [],
            "sampling": {"interval_s": 60, "min_s": 30, "max_s": 3600},
            "values": [
                {"key": "eco2", "label": "eCO₂", "unit": "ppm", "min": 400, "max": 65000, "decimals": 0, "color": "#3b82c4"},
                {"key": "tvoc", "label": "TVOC", "unit": "ppb", "min": 0, "max": 65000, "decimals": 0, "color": "#0f9d8e"},
                {"key": "aqi", "label": "AQI", "unit": "", "min": 1, "max": 5, "decimals": 0, "color": "#7c5cbf"},
            ],
            "script": '''\
# ENS160: OPMODE 0x10 = 0x02 (standard). DATA_AQI 0x21 (bits 0-2),
# DATA_TVOC 0x22 (uint16 LE, ppb), DATA_ECO2 0x24 (uint16 LE, ppm).

def read(ctx):
    addr = ctx["protocol"]["address"]
    i2c.write(addr, [0x10, 0x02])
    aqi = bits(i2c.read(addr, 0x21, 1)[0], 0, 3)
    tvoc = u16le(i2c.read(addr, 0x22, 2))
    eco2 = u16le(i2c.read(addr, 0x24, 2))
    return {"eco2": eco2, "tvoc": tvoc, "aqi": aqi}
''',
            "test": {"mock": {"i2c": {"0x53": {"0x21": [2], "0x22": [0x96, 0x00], "0x24": [0x58, 0x02]}}}},
        },
    },
    {
        "template": "aht21", "title": "AHT21 / AHT20 temperature & humidity (I²C)",
        "def": {
            "schema_version": 1, "id": "aht21-2", "name": "AHT21 temperature & humidity", "model": "AHT21", "vendor": "Aosong (ASAIR)",
            "notes": "", "kind": "sensor", "device_type": "temp_hum", "mode": "dry_run",
            "protocol": {"type": "i2c", "bus": 0, "address": 0x38, "speed_khz": 100},
            "pins": [],
            "sampling": {"interval_s": 60, "min_s": 2, "max_s": 3600},
            "values": [dict(V_TEMP, min=-40, max=85), dict(V_HUM, min=0, max=100, decimals=1), V_FEELS],
            "script": '''\
# AHT21: trigger 0xAC 0x33 0x00, wait 80 ms, read 7 bytes:
# status, 20-bit humidity, 20-bit temperature, CRC-8 (poly 0x31, init 0xFF).

def read(ctx):
    addr = ctx["protocol"]["address"]
    i2c.write(addr, [0xAC, 0x33, 0x00])
    sleep_ms(80)
    b = i2c.read_raw(addr, 7)
    if b[0] & 0x80:
        fail("sensor busy")
    if crc8(b[0:6]) != b[6]:
        fail("CRC mismatch")
    hr = (b[1] << 12) | (b[2] << 4) | (b[3] >> 4)
    tr = ((b[3] & 0x0F) << 16) | (b[4] << 8) | b[5]
    hum = hr / 1048576 * 100
    temp = tr / 1048576 * 200 - 50
    return {"temp": rnd(temp, 1), "hum": rnd(hum, 1), "feels_like": rnd(apparent_temp(temp, hum), 1)}
''',
            "test": {"mock": {"i2c": {"0x38": {"raw": _aht21_mock()}}}},
        },
    },
    {
        "template": "i2c-reg", "title": "Generic I²C register",
        "def": {
            "schema_version": 1, "id": "my-i2c", "name": "I²C sensor", "model": "I2C-REG", "vendor": "",
            "notes": "Reads one 16-bit register and scales it. Edit the address, the register and the scaling formula.",
            "kind": "sensor", "device_type": "generic", "mode": "dry_run",
            "protocol": {"type": "i2c", "bus": 0, "address": 0x40, "speed_khz": 100},
            "pins": [],
            "sampling": {"interval_s": 60, "min_s": 30, "max_s": 3600},
            "values": [{"key": "value", "label": "Value", "unit": "", "min": -32768, "max": 32767, "decimals": 2, "color": "#5b6b7a"}],
            "script": '''\
# Generic I2C register: signed 16-bit big-endian at REG, then scale + offset.
REG = 0x00
SCALE = 0.01
OFFSET = 0

def read(ctx):
    addr = ctx["protocol"]["address"]
    raw = i2c.read(addr, REG, 2)
    return {"value": s16be(raw) * SCALE + OFFSET}
''',
            "test": {"mock": {"i2c": {"0x40": {"0x00": [0x09, 0x9A]}}}},
        },
    },
    {
        "template": "sim", "title": "Simulated sensor (daily pattern)",
        "def": {
            "schema_version": 1, "id": "my-sim", "name": "Simulated sensor", "model": "SIM", "vendor": "",
            "notes": "No hardware: one cycle per day plus smooth noise.", "kind": "sensor", "device_type": "generic", "mode": "simulated",
            "protocol": {"type": "sim"},
            "pins": [],
            "sampling": {"interval_s": 60, "min_s": 30, "max_s": 3600},
            "values": [{"key": "value", "label": "Value", "unit": "", "min": 0, "max": 100, "decimals": 1, "color": "#5b6b7a"}],
            "script": '''\
# Simulated value: a daily cycle (peak at 15:00) plus smooth noise.

def read(ctx):
    t = ctx["t"]
    v = sim.daily_wave(t, 50, 20, 15) + (sim.noise(t, 900, 7) - 0.5) * 6
    return {"value": rnd(clamp(v, 0, 100), 1)}
''',
            "test": {"mock": {}},
        },
    },
    {
        "template": "uart", "title": "UART serial sensor (e.g. MH-Z19 CO₂)",
        "def": {
            "schema_version": 1, "id": "mhz19", "name": "MH-Z19 CO₂", "model": "MH-Z19B", "vendor": "Winsen",
            "notes": "UART 9600 8N1. Send the command FF 01 86 00 00 00 00 00 79; the reply is 9 bytes.", "kind": "sensor",
            "device_type": "generic", "mode": "dry_run",
            "protocol": {"type": "uart", "port": "ttyS1", "baud": 9600, "format": "8N1"},
            "pins": [],
            "sampling": {"interval_s": 60, "min_s": 30, "max_s": 3600},
            "values": [{"key": "co2", "label": "CO₂", "unit": "ppm", "min": 0, "max": 5000, "decimals": 0, "color": "#3b82c4"}],
            "script": '''\
# MH-Z19: send the read command, reply = FF 86 HI LO .. .. .. .. CHK

def read(ctx):
    uart.write([0xFF, 0x01, 0x86, 0, 0, 0, 0, 0, 0x79])
    r = uart.read(9)
    if len(r) < 9 or r[0] != 0xFF or r[1] != 0x86:
        fail("bad reply")
    if (0xFF - (sum(r[1:8]) & 0xFF) + 1) & 0xFF != r[8]:
        fail("checksum mismatch")
    return {"co2": u16be(r, 2)}
''',
            "test": {"mock": {"uart": {"rx": [0xFF, 0x86, 0x02, 0x58, 0x00, 0x00, 0x00, 0x00, 0x20]}}},
        },
    },
    {
        "template": "analog", "title": "Analog sensor (external ADC, e.g. soil moisture)",
        "def": {
            "schema_version": 1, "id": "soil", "name": "Soil moisture", "model": "ADC", "vendor": "",
            "notes": "The Orange Pi Zero has no built-in ADC; add an external one (for example an ADS1115 on I²C).", "kind": "sensor",
            "device_type": "generic", "mode": "dry_run",
            "protocol": {"type": "analog", "channel": 0, "bits": 12, "vref": 3.3},
            "pins": [],
            "sampling": {"interval_s": 60, "min_s": 30, "max_s": 3600},
            "values": [{"key": "moisture", "label": "Moisture", "unit": "%", "min": 0, "max": 100, "decimals": 0, "color": "#2f7fd1"}],
            "script": '''\
# Analog: raw ADC count -> volts -> percentage between DRY and WET calibration points.
DRY = 2.80
WET = 1.20

def read(ctx):
    p = ctx["protocol"]
    raw = adc.read(p["channel"])
    volts = raw / ((1 << p["bits"]) - 1) * p["vref"]
    pct = (DRY - volts) / (DRY - WET) * 100
    return {"moisture": rnd(clamp(pct, 0, 100))}
''',
            "test": {"mock": {"adc": {"0": 2100}}},
        },
    },
]


# t79u: the real I2C built-ins use the template's Python read() for dry-run test reads only
# (the real reading is done by their C plugin in sensord).
def _tpl_def(name):
    return next(t["def"] for t in TEMPLATES if t["template"] == name)


import copy as _copy
for _b in BUILTINS:
    if _b["id"] in ("aht20", "aht21", "bh1750", "ens160"):
        _t = _tpl_def("aht21" if _b["id"] == "aht20" else _b["id"])
        _b["script"] = _t["script"]
        _b["test"] = _copy.deepcopy(_t["test"])
        _i2c = _b["test"].get("mock", {}).get("i2c") or {}
        for _k in list(_i2c):
            if int(_k, 16) != _b["protocol"]["address"]:
                _i2c["0x%02x" % _b["protocol"]["address"]] = _i2c.pop(_k)

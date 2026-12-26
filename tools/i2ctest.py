#!/usr/bin/env python3
"""I2C scan + one real read of BH1750 (0x23), AHT21 (0x38), ENS160 (0x52) on /dev/i2c-N. No root needed (group i2c)."""
import fcntl, os, struct, sys, time
I2C_SLAVE = 0x0703
args = [a for a in sys.argv[1:] if not a.startswith('--')]
BUS = int(args[0]) if args else 0

class Dev:
    def __init__(self, addr):
        self.fd = os.open("/dev/i2c-%d" % BUS, os.O_RDWR)
        fcntl.ioctl(self.fd, I2C_SLAVE, addr)
    def _retry(self, fn, tries=8):
        # Observed on op0-roomiot: the first 1-3 transfers after idle (or after NAKs from an absent address) fail with ENXIO,
        # then the bus works. Retry immediately (a sleep between retries makes it worse).
        for i in range(tries):
            try: return fn()
            except OSError as e:
                if e.errno != 6 or i == tries - 1: raise
    def w(self, b): return self._retry(lambda: os.write(self.fd, bytes(b)))
    def r(self, n): return self._retry(lambda: os.read(self.fd, n))
    def reg(self, reg, n=1): self.w([reg]); return self.r(n)
    def close(self): os.close(self.fd)

def probe(addr):
    """i2cdetect-style: a bare 1-byte read (never writes to the chip)."""
    d = None
    try:
        d = Dev(addr)
        d._retry(lambda: os.read(d.fd, 1), tries=5)
        return True
    except OSError:
        return False
    finally:
        if d: d.close()

found = [a for a in sorted(set([0x23, 0x38, 0x52, 0x5c]) | (set(range(0x08, 0x78)) if "--full" in sys.argv else set())) if probe(a)]
print("bus %d devices:" % BUS, " ".join("0x%02x" % a for a in found) or "none")

def bh1750():
    d = Dev(0x23)
    d.w([0x01]); d.w([0x10]); time.sleep(0.18)
    raw = struct.unpack(">H", d.r(2))[0]; d.close()
    return {"lux": round(raw / 1.2, 1), "raw": raw}

def aht21():
    d = Dev(0x38)
    st = d.r(1)[0]
    if not st & 0x08:                         # not calibrated: init
        d.w([0xBE, 0x08, 0x00]); time.sleep(0.02)
    d.w([0xAC, 0x33, 0x00]); time.sleep(0.1)
    for _ in range(10):
        b = d.r(7)
        if not b[0] & 0x80: break
        time.sleep(0.02)
    d.close()
    hum_raw = (b[1] << 12) | (b[2] << 4) | (b[3] >> 4)
    t_raw = ((b[3] & 0x0F) << 16) | (b[4] << 8) | b[5]
    crc = 0xFF
    for x in b[:6]:
        crc ^= x
        for _ in range(8): crc = ((crc << 1) ^ 0x31) & 0xFF if crc & 0x80 else (crc << 1) & 0xFF
    return {"temp_c": round(t_raw / 2**20 * 200 - 50, 2), "rh": round(hum_raw / 2**20 * 100, 1), "status": hex(st), "crc_ok": crc == b[6]}

def ens160(comp=None):
    d = Dev(0x52)
    part = struct.unpack("<H", d.reg(0x00, 2))[0]
    out = {"part_id": hex(part), "opmode_before": d.reg(0x10)[0]}
    if part != 0x0160: out["error"] = "unexpected PART_ID"; d.close(); return out
    if out["opmode_before"] != 0x02:
        d.w([0x10, 0x02]); time.sleep(0.05)   # standard mode
    if comp:                                  # temp compensation in K*64, RH in %*512
        d.w([0x13] + list(struct.pack("<HH", int((comp[0] + 273.15) * 64), int(comp[1] * 512))))
    time.sleep(1.2)
    st = d.reg(0x20)[0]
    out["data_status"] = hex(st)
    out["validity"] = {0: "normal", 1: "warm-up (~3 min)", 2: "initial start-up (~1 h first time)", 3: "invalid"}[(st >> 2) & 3]
    out["newdat"] = bool(st & 0x02)
    out["aqi"] = d.reg(0x21)[0] & 7
    out["tvoc_ppb"] = struct.unpack("<H", d.reg(0x22, 2))[0]
    out["eco2_ppm"] = struct.unpack("<H", d.reg(0x24, 2))[0]
    d.close()
    return out

res = {}
t = None
for name, addr, fn in (("BH1750", 0x23, bh1750), ("AHT21", 0x38, aht21)):
    if addr in found:
        try: res[name] = fn()
        except Exception as e: res[name] = {"error": repr(e)}
    else: res[name] = {"error": "not found at 0x%02x" % addr}
if "temp_c" in res.get("AHT21", {}): t = (res["AHT21"]["temp_c"], res["AHT21"]["rh"])
if 0x52 in found:
    try: res["ENS160"] = ens160(t)
    except Exception as e: res["ENS160"] = {"error": repr(e)}
else: res["ENS160"] = {"error": "not found at 0x52"}
for k, v in res.items(): print(k, v)

//// meta {"title": "ENS160 - real, I2C (user space)", "source": "custom", "sensors": ["ens160"], "note": "ENS160: bus and address are read at startup from the merged hardware configuration. Uses the AHT21 reading for compensation. Warm-up: ~3 min after power-on."}
//// startup
static int bus = 0;
static int addr = 0x52;
/* t92u: the pool dir comes from sensord (SENSOR_CTX_DIR, /run/sensor_ctx under room-iot.service) */
/* compensation source: instance id from SENSOR_CFG_COMP_SOURCE (default aht21) */
static char aht_file[64] = "aht21.json";
static int safe_sensor_id(const char *s) {
    if (!s || !*s || strlen(s) > 39) return 0;
    if (!((*s >= 'A' && *s <= 'Z') || (*s >= 'a' && *s <= 'z') || *s == '_')) return 0;
    for (; *s; s++)
        if (!((*s >= 'A' && *s <= 'Z') || (*s >= 'a' && *s <= 'z') || (*s >= '0' && *s <= '9') || *s == '_')) return 0;
    return 1;
}
static int fd = -1;
int startup(void) {
    {
        const char *tr = cfg_str("transport", "i2c");
        if (strcmp(tr, "i2c")) return ctx_error("transport '%s' not supported by ens160 driver", tr);
    }
    bus = cfg_int("bus", 0);
    addr = cfg_int("addr", 0x52);
    if (bus < 0 || bus > 31) return ctx_error("invalid I2C bus (expected 0-31)");
    if (addr < 0x03 || addr > 0x77) return ctx_error("invalid I2C address (expected 0x03-0x77)");
    {
        const char *src = cfg_str("comp_source", "aht21");
        if (!safe_sensor_id(src)) return ctx_error("invalid compensation source '%s'", src ? src : "");
        snprintf(aht_file, sizeof aht_file, "%s.json", src);
    }
    fd = i2c_open(bus, addr);
    if (fd < 0) return ctx_error("cannot open /dev/i2c-%d", bus);
    uint8_t reg = 0x00, id[2];
    if (i2c_write_read(fd, &reg, 1, id, 2)) return ctx_error("ENS160 did not ACK at 0x%02x", addr);
    if ((id[0] | id[1] << 8) != 0x0160) return ctx_error("PART_ID 0x%04x, not an ENS160", id[0] | id[1] << 8);
    uint8_t mreg = 0x10, mode = 0;
    if (i2c_write_read(fd, &mreg, 1, &mode, 1)) return ctx_error("cannot read OPMODE");
    if (mode != 0x02) {                           /* only switch when needed: a mode change restarts warm-up */
        uint8_t set[2] = {0x10, 0x02};            /* OPMODE = STANDARD (gas sensing) */
        if (i2c_write(fd, set, 2)) return ctx_error("cannot set OPMODE");
        log_msg("OPMODE 0x%02x -> STANDARD", mode);
        sleep_ms(50);
    }
    return SENSOR_OK;
}
//// acquire
/* compensation: write the AHT21's temperature / humidity (from its sensor_ctx file).
   t130u: sensord starts every sensor on the same grid, but the ENS160 used to finish ~110 ms
   before the AHT21 wrote aht21.json, so the compensation came from the previous cycle (~60 s old).
   Now wait (max 2 s, polling every 20 ms) until aht21.json holds this cycle's sample, i.e. its ts
   is within half a sampling period of this acquire's time. If the AHT21 is disabled, slower or
   late, the wait times out and the last AHT21 value is used, as before. */
#define AHT_WAIT_MS 2000
#define AHT_POLL_MS 20
static int read_aht(const char *path, char *buf, int n, double *ts, double *seq) {
    if (read_file(path, buf, n) < 0) return -1;
    if (json_number(buf, "ts", ts)) *ts = -1e18;
    if (json_number(buf, "seq", seq)) *seq = -1;
    return 0;
}
static void feed_compensation(void) {
    char buf[2048];
    double t, rh, ts, seq;
    char path[512];
    const char *dir = getenv("SENSOR_CTX_DIR");
    snprintf(path, sizeof path, "%s/%s", (dir && *dir) ? dir : "/dev/shm/sensor_ctx", aht_file);
    double fresh_s = period_s() / 2.0;           /* older than this = a previous cycle */
    int waited = 0, have = 0;
    for (;;) {
        have = read_aht(path, buf, sizeof buf, &ts, &seq) == 0;
        if (have && now_s() - ts < fresh_s && ts - now_s() < fresh_s) break;   /* this cycle's AHT21 sample */
        if (waited >= AHT_WAIT_MS) break;
        sleep_ms(AHT_POLL_MS);
        waited += AHT_POLL_MS;
    }
    if (!have) { log_msg("compensation: no aht21.json after %d ms, TEMP_IN/RH_IN unchanged", waited); return; }
    if (json_number(buf, "temp", &t) || json_number(buf, "hum", &rh)) {
        log_msg("compensation: aht21.json has no temp/hum (seq %.0f), TEMP_IN/RH_IN unchanged", seq);
        return;
    }
    log_msg("compensation: aht21 seq %.0f ts %.0f (%.1f s before this read), waited %d ms%s",
            seq, ts, now_s() - ts, waited, waited >= AHT_WAIT_MS ? " (timeout: last AHT21 value)" : "");
    unsigned tk = (unsigned)((t + 273.15) * 64.0 + 0.5);   /* TEMP_IN: Kelvin * 64 */
    unsigned rr = (unsigned)(rh * 512.0 + 0.5);            /* RH_IN: %RH * 512 */
    uint8_t w[5] = {0x13, tk & 0xff, tk >> 8, rr & 0xff, rr >> 8};   /* 0x13..0x16, auto-increment */
    i2c_write(fd, w, 5);
}
int acquire(void) {
    feed_compensation();
    uint8_t reg = 0x20, b[6];         /* DATA_STATUS, DATA_AQI, DATA_TVOC (2), DATA_ECO2 (2) */
    if (i2c_write_read(fd, &reg, 1, b, 6)) return ctx_error("read failed");
    ctx_set_raw("%02x %02x %02x %02x %02x %02x", b[0], b[1], b[2], b[3], b[4], b[5]);
    int validity = (b[0] >> 2) & 3;   /* 0 normal, 1 warm-up, 2 initial start-up, 3 invalid */
    ctx_set("validity", validity);
    if (validity == 3) return ctx_error("invalid output (validity flag 3)");
    if (validity == 1) ctx_status("warming");
    ctx_set("aqi", b[1] & 7);
    ctx_set("tvoc", b[2] | b[3] << 8);
    ctx_set("eco2", b[4] | b[5] << 8);
    return SENSOR_OK;
}

//// meta {"title": "AHT21 - real, I2C (user space)", "source": "custom", "sensors": ["aht21"], "note": "AHT21: bus and address are read at startup from the merged hardware configuration."}
//// startup
static int bus = 0;
static int addr = 0x38;
static int fd = -1;

/* CRC-8, polynomial 0x31 (x^8 + x^5 + x^4 + 1), init 0xFF - from the AHT2x datasheet */
static uint8_t crc8(const uint8_t *d, int n) {
    uint8_t c = 0xFF;
    for (int i = 0; i < n; i++) {
        c ^= d[i];
        for (int b = 0; b < 8; b++) c = (c & 0x80) ? (uint8_t)((c << 1) ^ 0x31) : (uint8_t)(c << 1);
    }
    return c;
}

int startup(void) {
    {
        const char *tr = cfg_str("transport", "i2c");
        if (strcmp(tr, "i2c")) return ctx_error("transport '%s' not supported by aht21 driver", tr);
    }
    bus = cfg_int("bus", 0);
    addr = cfg_int("addr", 0x38);
    if (bus < 0 || bus > 31) return ctx_error("invalid I2C bus (expected 0-31)");
    if (addr < 0x03 || addr > 0x77) return ctx_error("invalid I2C address (expected 0x03-0x77)");
    fd = i2c_open(bus, addr);
    if (fd < 0) return ctx_error("cannot open /dev/i2c-%d", bus);
    sleep_ms(40);                         /* >= 40 ms after power-on */
    uint8_t q = 0x71, st = 0;             /* read the status byte */
    if (i2c_write_read(fd, &q, 1, &st, 1)) return ctx_error("AHT21 did not ACK at 0x%02x", addr);
    if (!(st & 0x08)) {                   /* bit 3 = calibration coefficients loaded */
        uint8_t init[3] = {0xBE, 0x08, 0x00};
        if (i2c_write(fd, init, 3)) return ctx_error("init command failed");
        sleep_ms(10);
        if (i2c_write_read(fd, &q, 1, &st, 1) || !(st & 0x08))
            return ctx_error("calibration bit not set (status 0x%02x)", st);
    }
    log_msg("AHT21 ready, status 0x%02x", st);
    return SENSOR_OK;
}
//// acquire
int acquire(void) {
    uint8_t cmd[3] = {0xAC, 0x33, 0x00}, b[7];   /* trigger one measurement */
    if (i2c_write(fd, cmd, 3)) return ctx_error("trigger failed");
    sleep_ms(80);                                 /* conversion takes ~75 ms */
    for (int i = 0; ; i++) {
        if (i2c_read(fd, b, 7)) return ctx_error("read failed");
        if (!(b[0] & 0x80)) break;                /* bit 7 = busy */
        if (i >= 5) return ctx_error("sensor still busy");
        sleep_ms(20);
    }
    ctx_set_raw("%02x %02x %02x %02x %02x %02x %02x", b[0], b[1], b[2], b[3], b[4], b[5], b[6]);
    if (crc8(b, 6) != b[6]) return ctx_error("CRC mismatch (got 0x%02x, want 0x%02x)", b[6], crc8(b, 6));
    /* 20-bit humidity, then 20-bit temperature */
    uint32_t rh = ((uint32_t)b[1] << 12) | ((uint32_t)b[2] << 4) | (b[3] >> 4);
    uint32_t tr = ((uint32_t)(b[3] & 0x0F) << 16) | ((uint32_t)b[4] << 8) | b[5];
    ctx_set("temp", rnd(tr * 200.0 / 1048576.0 - 50.0, 2));
    ctx_set("hum", rnd(rh * 100.0 / 1048576.0, 2));
    return SENSOR_OK;
}

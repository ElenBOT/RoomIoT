//// meta {"title": "BH1750 - real, I2C (user space)", "source": "custom", "sensors": ["bh1750"], "note": "BH1750: bus and address are read at startup from the merged hardware configuration."}
//// startup
static int bus = 0;
static int addr = 0x23;
static int fd = -1;
static int bh_init(void) {
    uint8_t on = 0x01, mode = 0x10;   /* power on, then continuous high-resolution mode (1 lx, 120 ms) */
    if (i2c_write(fd, &on, 1)) return -1;
    if (i2c_write(fd, &mode, 1)) return -1;
    sleep_ms(180);                    /* first conversion */
    return 0;
}
int startup(void) {
    {
        const char *tr = cfg_str("transport", "i2c");
        if (strcmp(tr, "i2c")) return ctx_error("transport '%s' not supported by bh1750 driver", tr);
    }
    bus = cfg_int("bus", 0);
    addr = cfg_int("addr", 0x23);
    if (bus < 0 || bus > 31) return ctx_error("invalid I2C bus (expected 0-31)");
    if (addr < 0x03 || addr > 0x77) return ctx_error("invalid I2C address (expected 0x03-0x77)");
    fd = i2c_open(bus, addr);
    if (fd < 0) return ctx_error("cannot open /dev/i2c-%d", bus);
    if (bh_init()) return ctx_error("BH1750 did not ACK at 0x%02x", addr);
    return SENSOR_OK;
}
//// acquire
int acquire(void) {
    uint8_t b[2];
    if (i2c_read(fd, b, 2)) {                        /* e.g. the module lost power: set it up again */
        if (bh_init() || i2c_read(fd, b, 2)) return ctx_error("read failed");
    }
    ctx_set_raw("%02x %02x", b[0], b[1]);
    ctx_set("lux", rnd(((b[0] << 8) | b[1]) / 1.2, 1));   /* datasheet: lx = count / 1.2 */
    return SENSOR_OK;
}

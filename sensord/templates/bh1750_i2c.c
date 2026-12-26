//// meta {"title": "BH1750 - real, I2C (user space)", "source": "custom", "sensors": ["bh1750"], "note": "BH1750 on I2C0 (PA11 SCL / PA12 SDA), address 0x23 (ADDR pin low; 0x5c when high). Needs the i2c0 overlay and /dev/i2c-0 access (op0 in group i2c)."}
//// startup
#define BUS 0
#define ADDR 0x23           /* ADDR pin low; 0x5c when high */
static int fd = -1;
static int bh_init(void) {
    uint8_t on = 0x01, mode = 0x10;   /* power on, then continuous high-resolution mode (1 lx, 120 ms) */
    if (i2c_write(fd, &on, 1)) return -1;
    if (i2c_write(fd, &mode, 1)) return -1;
    sleep_ms(180);                    /* first conversion */
    return 0;
}
int startup(void) {
    fd = i2c_open(BUS, ADDR);
    if (fd < 0) return ctx_error("cannot open /dev/i2c-%d", BUS);
    if (bh_init()) return ctx_error("BH1750 did not ACK at 0x%02x", ADDR);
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

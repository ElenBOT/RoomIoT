//// meta {"title": "Generic I2C register read", "source": "custom", "note": "Reads two bytes from one register of a chip on /dev/i2c-N. Change BUS, ADDR, REG and the scaling."}
//// startup
#define BUS 0
#define ADDR 0x40
#define REG 0x00
static int fd = -1;
int startup(void) {
    fd = i2c_open(BUS, ADDR);
    return fd < 0 ? ctx_error("cannot open /dev/i2c-%d @0x%02x", BUS, ADDR) : SENSOR_OK;
}
//// acquire
int acquire(void) {
    uint8_t r = REG, b[2];
    if (i2c_write_read(fd, &r, 1, b, 2)) return ctx_error("read failed");
    ctx_set_raw("%02x %02x", b[0], b[1]);
    ctx_set("value", (b[0] << 8) | b[1]);
    return SENSOR_OK;
}

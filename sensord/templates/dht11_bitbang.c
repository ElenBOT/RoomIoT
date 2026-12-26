//// meta {"title": "DHT11 - bit-bang on a GPIO (DISABLED on this board)", "source": "custom", "sensors": ["dht11"], "disabled": true, "note": "Do NOT build this for PA5 while production's dht11 reader runs: both would drive the same one-wire line and corrupt each other. Use it only for a second DHT11 on a free GPIO, after installing libgpiod-dev (root step). The DHT11 needs ~18 ms low, then sends 40 bits as 26-28 us (0) / 70 us (1) high pulses; user-space timing is tight, a kernel driver (IIO template) is the robust way."}
//// startup
#define CHIP 0
#define LINE 6          /* PA6 - a free GPIO, NOT PA5 */
int startup(void) {
    if (gpio_set(CHIP, LINE, 1) < 0) return ctx_error("GPIO not available (dry run: no libgpiod headers)");
    return 1000;        /* DHT11 wants ~1 s after power-up before the first read */
}
//// acquire
int acquire(void) {
    uint8_t f[5] = {0};
    /* start signal: pull low 18 ms, release */
    gpio_set(CHIP, LINE, 0); sleep_ms(18); gpio_set(CHIP, LINE, 1);
    /* ... measure 40 high pulses here (needs a busy-wait timer; see the note) ... */
    if ((uint8_t)(f[0] + f[1] + f[2] + f[3]) != f[4]) return ctx_error("checksum mismatch");
    ctx_set("hum", f[0] + f[1] * 0.1);
    ctx_set("temp", (f[2] & 0x7f) + f[3] * 0.1);
    return SENSOR_OK;
}

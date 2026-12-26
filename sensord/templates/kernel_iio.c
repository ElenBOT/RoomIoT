//// meta {"title": "Kernel driver - read IIO sysfs", "source": "kernel", "note": "When a kernel driver supports the chip (IIO subsystem), the kernel does the bus work and you only read numbers from sysfs. Enabling a driver/overlay is a root step done once on the board; this code only reads files."}
//// startup
#define DEV "/sys/bus/iio/devices/iio:device0"
int startup(void) {
    char name[64];
    if (read_file(DEV "/name", name, sizeof name) < 0) return ctx_error("no IIO device at " DEV);
    log_msg("driver: %s", name);
    return SENSOR_OK;
}
//// acquire
int acquire(void) {
    double raw, scale = 1;
    if (read_double(DEV "/in_illuminance_raw", &raw)) return ctx_error("read failed");
    read_double(DEV "/in_illuminance_scale", &scale);
    ctx_set("value", raw * scale);
    return SENSOR_OK;
}

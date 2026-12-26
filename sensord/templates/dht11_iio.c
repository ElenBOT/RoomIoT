//// meta {"title": "DHT11 - kernel driver (IIO sysfs)", "source": "kernel", "sensors": ["dht11"], "disabled": true, "driver": "dht11", "note": "The Linux dht11 driver does the microsecond timing in the kernel and shows readings under /sys/bus/iio/devices/iio:deviceN/. This board's kernel has no dht11 module, and PA5 is used by production, so this stays a template."}
//// startup
#define DEV "/sys/bus/iio/devices/iio:device0"
int startup(void) {
    char name[64];
    if (read_file(DEV "/name", name, sizeof name) < 0) return ctx_error("no IIO device at " DEV " (driver not loaded)");
    log_msg("IIO device: %s", name);
    return SENSOR_OK;
}
//// acquire
int acquire(void) {
    double t, h;
    if (read_double(DEV "/in_temp_input", &t) || read_double(DEV "/in_humidityrelative_input", &h))
        return ctx_error("IIO read failed (the dht11 driver returns EIO on a bad frame; next period retries)");
    ctx_set("temp", t / 1000.0);      /* milli-degrees C */
    ctx_set("hum", h / 1000.0);       /* milli-percent */
    return SENSOR_OK;
}

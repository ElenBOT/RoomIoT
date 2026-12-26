//// meta {"title": "Vendor library (SDK) call", "source": "vendor", "note": "Some sensors ship a C SDK. Install its header + library on the board (root step), then call it here; link flags go in the definition's c.libs (e.g. -lvendor). Without the SDK this template reports an error."}
//// startup
/* #include <vendor_sensor.h> */
int startup(void) {
#ifdef VENDOR_SDK
    if (vendor_init() != 0) return ctx_error("vendor_init failed");
    return SENSOR_OK;
#else
    return ctx_error("vendor SDK not installed (see the note)");
#endif
}
//// acquire
int acquire(void) {
#ifdef VENDOR_SDK
    double v;
    if (vendor_read(&v) != 0) return ctx_error("vendor_read failed");
    ctx_set("value", v);
    return SENSOR_OK;
#else
    return ctx_error("vendor SDK not installed");
#endif
}

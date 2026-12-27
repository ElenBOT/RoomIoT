//// meta {"title": "Virtual sensor - generated values, no hardware", "source": "custom", "sensors": ["virtual"], "note": "Virtual sensor: outputs a sine wave, random walk-free noise or a fixed value from its configuration. Touches no hardware."}
//// startup
static char mode[16] = "sine";
static double base = 25.0;
static double amplitude = 5.0;
static double period_s_cfg = 300.0;
int startup(void) {
    {
        const char *tr = cfg_str("transport", "virtual");
        if (strcmp(tr, "virtual")) return ctx_error("transport '%s' not supported by virtual driver", tr);
    }
    const char *m = cfg_str("mode", "sine");
    if (strcmp(m, "sine") && strcmp(m, "random") && strcmp(m, "fixed"))
        return ctx_error("invalid mode '%s' (expected sine, random or fixed)", m);
    snprintf(mode, sizeof mode, "%s", m);
    base = cfg_double("base", 25.0);
    amplitude = cfg_double("amplitude", 5.0);
    period_s_cfg = cfg_double("period_s", 300.0);
    if (period_s_cfg <= 0) return ctx_error("period_s must be greater than 0");
    return SENSOR_OK;
}
//// acquire
int acquire(void) {
    double t = now_s();
    double v;
    if (!strcmp(mode, "fixed")) {
        v = base;
    } else if (!strcmp(mode, "random")) {
        /* deterministic per sample time, independent of other instances */
        const char *id = getenv("SENSOR_ID");
        double salt = 0;
        for (const char *p = id ? id : ""; *p; p++) salt = salt * 31 + (unsigned char)*p;
        v = base + amplitude * (sim_hash01(floor(t) + salt) * 2.0 - 1.0);
    } else {
        v = base + amplitude * sin(2.0 * M_PI * t / period_s_cfg);
    }
    ctx_set_raw("mode=%s", mode);
    ctx_set("value", rnd(v, 2));
    return SENSOR_OK;
}

//// meta {"title": "Simulated value (sine + noise)", "source": "sim", "align": true, "note": "A demo value for trying the pipeline without hardware."}
//// startup
int startup(void) {
    return SENSOR_OK;
}
//// acquire
int acquire(void) {
    double t = now_s();
    double v = 20 + 5 * sin(2 * M_PI * t / 86400) + (sim_noise(t, 600, 7) - 0.5);
    ctx_set("value", rnd(v, 2));
    return SENSOR_OK;
}

//// meta {"title": "BH1750 - simulated (same curve as the Light page)", "source": "sim", "sensors": ["bh1750"], "align": true, "note": "No BH1750 is wired yet. This makes the same indoor-light demo curve as before (window daylight, evening lamp, a few night wake-ups), bit-for-bit equal to the Python version."}
//// startup
int startup(void) {
    return SENSOR_OK;
}
//// acquire
static double daylight(double t) {
    double h = sim_hour(t), dawn = 6.0, dusk = 18.0, day = 0;
    if (h >= dawn && h < dusk) {
        double x = (h - dawn) / (dusk - dawn);
        double elev = sin(M_PI * x);
        double peak = 52 + 22 * sim_noise(t, 3 * 86400, 40);
        double cloud = 0.58 + 0.42 * sim_noise(t, 1500, 41);
        day = 4 + peak * pow(elev, 1.15) * cloud;
        day += fmax(0, sim_noise(t, 2400, 42) - 0.78) * 40;
    } else if (h >= dusk && h < 19.0) {
        double k = (19.0 - h) / 1.0; day = 4 * k * k;
    } else if (h >= 5.3 && h < dawn) {
        double k = (h - 5.3) / 0.7; day = 4 * k * k;
    }
    return day;
}
static double lamp(double t) {
    double seed = sim_day_seed(t), h = sim_hour(t), lx = 0;
    double ev_start = 18.15 + 0.55 * sim_hash01(seed * 17 + 1);
    double ev_end = 22.15 + 1.05 * sim_hash01(seed * 17 + 2);
    if (h >= ev_start && h < ev_end) {
        lx = 210 + 90 * sim_hash01(seed * 17 + 3);
        if (sim_hash01(seed * 17 + 4) > 0.48) {
            double g0 = ev_start + 1.0 + 1.6 * sim_hash01(seed * 17 + 5);
            double g1 = g0 + (12 + 22 * sim_hash01(seed * 17 + 6)) / 60;
            if (h >= g0 && h < g1) lx = 0;
        }
    }
    if (sim_hash01(seed * 17 + 7) > 0.60) {
        double n0 = 1.5 + 2.6 * sim_hash01(seed * 17 + 8);
        double n1 = n0 + (7 + 13 * sim_hash01(seed * 17 + 9)) / 60;
        if (h >= n0 && h < n1) lx = 140 + 50 * sim_hash01(seed * 17 + 10);
    }
    return lx;
}
int acquire(void) {
    double t = now_s();
    double lx = daylight(t) + lamp(t);
    double m = floor(t / 60);
    if (sim_hash01(m * 31 + 19) > 0.993) lx *= 0.30 + 0.25 * sim_hash01(m + 21);
    double jitter = (sim_noise(t, 90, 18) - 0.5) * fmax(1.2, lx * 0.03);
    ctx_set("lux", clamp(rnd(lx + jitter, 0), 0, 65535));
    return SENSOR_OK;
}

//// meta {"title": "ENS160 - simulated (same curve as the Air page)", "source": "sim", "sensors": ["ens160"], "align": true, "note": "No ENS160 is wired yet. Room activity (breakfast, lunch, evening cooking) raises TVOC / eCO2; AQI 1-5 follows TVOC. Same numbers as the Python version."}
//// startup
int startup(void) {
    return SENSOR_OK;
}
//// acquire
static int aqi_from_tvoc(double tvoc) {
    if (tvoc < 70) return 1;
    if (tvoc < 200) return 2;
    if (tvoc < 600) return 3;
    if (tvoc < 1500) return 4;
    return 5;
}
int acquire(void) {
    double t = now_s(), h = sim_hour(t);
    int dow = sim_weekday(t), weekend = dow == 0 || dow == 6;
    double activity = 0.15 + 0.1 * sim_noise(t, 7200, 21);
    if (h >= 7.5 && h <= 8.5) activity += weekend ? 0.4 : 0.9;
    if (h >= 11.5 && h <= 13.5) activity += weekend ? 0.5 : 0.7;
    if (h >= 18 && h <= 21.5) activity += 0.6 + 0.8 * sim_noise(t, 1800, 22);
    if (h >= 21.5 && h <= 23) activity += 0.25;
    if (h >= 1 && h <= 6) activity *= 0.4;
    double tvoc = clamp(rnd(50 + activity * 900 + (sim_noise(t, 600, 23) - 0.5) * 80, 0), 0, 65000);
    double eco2 = clamp(rnd(420 + activity * 900 + (sim_noise(t, 600, 24) - 0.5) * 60, 0), 400, 65000);
    ctx_set("eco2", eco2);
    ctx_set("tvoc", tvoc);
    ctx_set("aqi", aqi_from_tvoc(tvoc));
    return SENSOR_OK;
}

//// meta {"title": "DHT11 - latest production reading (dev default)", "source": "proxy", "sensors": ["dht11"], "note": "Production's dht11 reader already owns PA5 (it reads it through /dev/mem every 60 s). Two programs bit-banging the same one-wire pin at once corrupt each other's frames, so the dev pipeline does not touch PA5: it reads production's latest stored reading (read-only GET 127.0.0.1:8080/api/current) and puts it into sensor_ctx."}
//// startup
int startup(void) {
    /* nothing to set up: production's reader owns the pin */
    return SENSOR_OK;
}
//// acquire
int acquire(void) {
    char body[8192];
    double ts, temp, hum;
    if (http_get_local(8080, "/api/current", body, sizeof body) < 0)
        return ctx_error("production API on 127.0.0.1:8080 did not answer");
    if (json_number(body, "temp", &temp) || json_number(body, "hum", &hum) || json_number(body, "ts", &ts))
        return ctx_error("no reading stored yet");
    ctx_set("temp", temp);
    ctx_set("hum", hum);
    ctx_set("reading_ts", ts);
    ctx_set_raw("%.80s", body);
    if (now_s() - ts > 300) ctx_status("stale");    /* production has not stored a reading for 5 min */
    return SENSOR_OK;
}

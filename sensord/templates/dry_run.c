//// meta {"title": "Dry run (no hardware)", "source": "custom", "note": "Does nothing on the hardware; useful for outputs such as the IR LED, which have no readings."}
//// startup
int startup(void) {
    log_msg("dry run: no hardware touched");
    return SENSOR_OK;
}
//// acquire
int acquire(void) {
    ctx_status("dry_run");
    return SENSOR_OK;
}

#include "sched.h"
#include <stdio.h>
#include <string.h>

const char *sched_state_name(int st) {
    static const char *n[] = {"off", "starting", "warming", "ready", "error"};
    return st >= 0 && st <= ST_ERROR ? n[st] : "?";
}

int sched_next(int st, int ev) {
    if (ev == EV_DISABLE) return ST_OFF;
    if (ev == EV_CHILD_EXIT || ev == EV_TIMEOUT) return st == ST_OFF ? ST_OFF : ST_ERROR;
    switch (st) {
    case ST_OFF:      return ev == EV_SPAWN ? ST_STARTING : ST_OFF;
    case ST_STARTING: return ev == EV_STARTUP_OK ? ST_READY : ev == EV_STARTUP_WARM ? ST_WARMING : ev == EV_STARTUP_FAIL ? ST_ERROR : ST_STARTING;
    case ST_WARMING:  return ev == EV_WARM_DONE ? ST_READY : ev == EV_STARTUP_FAIL ? ST_ERROR : ST_WARMING;
    case ST_READY:    return ev == EV_SPAWN ? ST_STARTING : ST_READY;      /* acquire errors keep the sensor ready (next period retries) */
    case ST_ERROR:    return ev == EV_BACKOFF_DONE || ev == EV_SPAWN ? ST_STARTING : ST_ERROR;
    }
    return st;
}

int sched_backoff_ms(int restarts) {
    if (restarts < 0) restarts = 0;
    if (restarts > 6) return 60000;
    int ms = 1000 << restarts;
    return ms > 60000 ? 60000 : ms;
}

int sched_can_acquire(int st, int busy, long long now_ms, long long last_ms, int min_interval_ms) {
    if (st != ST_READY) return 1;
    if (busy) return 2;
    if (last_ms > 0 && now_ms - last_ms < min_interval_ms) return 3;
    return 0;
}
const char *sched_reason(int why) {
    switch (why) { case 0: return "ok"; case 1: return "not ready"; case 2: return "busy (an acquire is running)"; case 3: return "too soon (min interval)"; }
    return "?";
}

int sched_parse_line(const char *line, sconf *c) {
    memset(c, 0, sizeof *c);
    char id[64], exe[512];
    int n = sscanf(line, "%63s %d %d %d %d %d %d %511s", id, &c->enabled, &c->period_ms, &c->min_interval_ms,
                   &c->startup_timeout_ms, &c->acquire_timeout_ms, &c->align, exe);
    if (n != 8 || strlen(id) > SC_MAX_ID || strlen(exe) > SC_MAX_PATH || id[0] == '#') return -1;
    if (c->period_ms < 1000 || c->period_ms > 86400000 || c->min_interval_ms < 0 || c->startup_timeout_ms < 100 || c->acquire_timeout_ms < 100) return -1;
    if (c->enabled != 0 && c->enabled != 1) return -1;
    strcpy(c->id, id); strcpy(c->exe, exe);
    return 0;
}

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

static int hexval(int c) {
    if (c >= '0' && c <= '9') return c - '0';
    if (c >= 'a' && c <= 'f') return c - 'a' + 10;
    if (c >= 'A' && c <= 'F') return c - 'A' + 10;
    return -1;
}
static int key_char(int c) { return (c >= 'a' && c <= 'z') || (c >= '0' && c <= '9') || c == '_'; }

/* Decode one key=value token into SENSOR_CFG_<UPPER_KEY> and its value. */
int sched_decode_cfg(const char *token, char *env, size_t env_n, char *val, size_t val_n) {
    const char *eq = strchr(token, '=');
    if (!eq || eq == token || eq - token > 31 || token[0] < 'a' || token[0] > 'z') return -1;
    size_t n = (size_t)(eq - token);
    if (n + 12 > env_n || !val_n) return -1;
    memcpy(env, "SENSOR_CFG_", 11);
    for (size_t i = 0; i < n; i++) {
        if (!key_char((unsigned char)token[i])) return -1;
        env[11 + i] = (token[i] >= 'a' && token[i] <= 'z') ? (char)(token[i] - 'a' + 'A') : token[i];
    }
    env[11 + n] = 0;
    size_t k = 0;
    for (const char *p = eq + 1; *p; p++) {
        int c = (unsigned char)*p;
        if (c == '%') {
            if (!p[1] || !p[2]) return -1;
            int a = hexval((unsigned char)p[1]), b = hexval((unsigned char)p[2]);
            if (a < 0 || b < 0) return -1;
            c = a * 16 + b; p += 2;
        }
        if (c == 0 || k + 1 >= val_n) return -1;
        val[k++] = (char)c;
    }
    val[k] = 0;
    return 0;
}

int sched_parse_line(const char *line, sconf *c) {
    memset(c, 0, sizeof *c);
    char id[64], exe[512]; int used = 0;
    int n = sscanf(line, "%63s %d %d %d %d %d %d %511s%n", id, &c->enabled, &c->period_ms, &c->min_interval_ms,
                   &c->startup_timeout_ms, &c->acquire_timeout_ms, &c->align, exe, &used);
    if (n != 8 || strlen(id) > SC_MAX_ID || strlen(exe) > SC_MAX_PATH || id[0] == '#') return -1;
    if (c->period_ms < 1000 || c->period_ms > 86400000 || c->min_interval_ms < 0 || c->startup_timeout_ms < 100 || c->acquire_timeout_ms < 100) return -1;
    if (c->enabled != 0 && c->enabled != 1) return -1;
    strcpy(c->id, id); strcpy(c->exe, exe);
    const char *p = line + used;
    size_t k = 0;
    while (*p) {
        while (*p == ' ' || *p == '\t' || *p == '\r' || *p == '\n') p++;
        if (!*p) break;
        const char *end = p;
        while (*end && *end != ' ' && *end != '\t' && *end != '\r' && *end != '\n') end++;
        size_t len = (size_t)(end - p);
        if (k + len + 2 > sizeof c->cfg) return -1;
        char token[SC_MAX_CFG + 1], env[64], val[SC_MAX_CFG + 1];
        memcpy(token, p, len); token[len] = 0;
        if (sched_decode_cfg(token, env, sizeof env, val, sizeof val)) return -1;
        if (k) c->cfg[k++] = ' ';
        memcpy(c->cfg + k, token, len); k += len; c->cfg[k] = 0;
        p = end;
    }
    return 0;
}

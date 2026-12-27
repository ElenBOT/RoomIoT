/* sched.h — sensord's per-sensor state machine and timing rules (pure, unit-tested). */
#ifndef SCHED_H
#define SCHED_H
#include <stddef.h>
enum s_state { ST_OFF, ST_STARTING, ST_WARMING, ST_READY, ST_ERROR };
enum s_event { EV_SPAWN, EV_STARTUP_OK, EV_STARTUP_WARM, EV_STARTUP_FAIL, EV_TIMEOUT, EV_WARM_DONE,
               EV_ACQ_OK, EV_ACQ_FAIL, EV_CHILD_EXIT, EV_BACKOFF_DONE, EV_DISABLE };
const char *sched_state_name(int st);
int  sched_next(int st, int ev);                     /* new state for an event */
int  sched_backoff_ms(int restarts);                 /* 1 s, 2 s, 4 s … capped at 60 s */
/* may an acquire start now? 0 = yes; else a reason: 1 not ready, 2 busy, 3 too soon (min interval) */
int  sched_can_acquire(int st, int busy, long long now_ms, long long last_ms, int min_interval_ms);
const char *sched_reason(int why);

#define SC_MAX_ID 39
#define SC_MAX_PATH 255
#define SC_MAX_CFG 4095
typedef struct {
    char id[SC_MAX_ID + 1];
    int enabled, period_ms, min_interval_ms, startup_timeout_ms, acquire_timeout_ms, align;
    char exe[SC_MAX_PATH + 1];
    char cfg[SC_MAX_CFG + 1];   /* optional key=percent-encoded-value pairs */
} sconf;
/* "<id> <enabled> <period_ms> <min_interval_ms> <startup_timeout_ms> <acquire_timeout_ms> <align> <exe> [key=value ... ]"
   returns 0 ok, -1 malformed / out of range (period ≥ 1000 ms, timeouts ≥ 100 ms) */
int sched_parse_line(const char *line, sconf *c);
int sched_decode_cfg(const char *token, char *env, size_t env_n, char *val, size_t val_n);
#endif

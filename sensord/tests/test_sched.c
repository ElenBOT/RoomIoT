/* C unit tests: sensord state machine, back-off, acquire gating, config lines. */
#include "../sched.h"
#include <stdio.h>
#include <string.h>
static int fails = 0, n = 0;
#define CHECK(c) do { n++; if (!(c)) { fails++; fprintf(stderr, "FAIL %s:%d: %s\n", __FILE__, __LINE__, #c); } } while (0)
int main(void) {
    /* happy path: off → starting → ready */
    CHECK(sched_next(ST_OFF, EV_SPAWN) == ST_STARTING);
    CHECK(sched_next(ST_STARTING, EV_STARTUP_OK) == ST_READY);
    /* warm-up: starting → warming → ready; acquire is gated until ready */
    CHECK(sched_next(ST_STARTING, EV_STARTUP_WARM) == ST_WARMING);
    CHECK(sched_can_acquire(ST_WARMING, 0, 10000, 0, 0) == 1);
    CHECK(sched_next(ST_WARMING, EV_WARM_DONE) == ST_READY);
    CHECK(sched_can_acquire(ST_STARTING, 0, 10000, 0, 0) == 1);
    /* failures: startup fail / timeout / crash → error; back-off done → starting again */
    CHECK(sched_next(ST_STARTING, EV_STARTUP_FAIL) == ST_ERROR);
    CHECK(sched_next(ST_STARTING, EV_TIMEOUT) == ST_ERROR);
    CHECK(sched_next(ST_READY, EV_CHILD_EXIT) == ST_ERROR);
    CHECK(sched_next(ST_ERROR, EV_BACKOFF_DONE) == ST_STARTING);
    CHECK(sched_next(ST_ERROR, EV_ACQ_OK) == ST_ERROR);
    /* an acquire error keeps the sensor ready (next period retries) */
    CHECK(sched_next(ST_READY, EV_ACQ_FAIL) == ST_READY);
    CHECK(sched_next(ST_READY, EV_DISABLE) == ST_OFF && sched_next(ST_OFF, EV_CHILD_EXIT) == ST_OFF);
    /* back-off doubles and caps at 60 s */
    CHECK(sched_backoff_ms(0) == 1000 && sched_backoff_ms(1) == 2000 && sched_backoff_ms(5) == 32000);
    CHECK(sched_backoff_ms(6) == 60000 && sched_backoff_ms(40) == 60000 && sched_backoff_ms(-3) == 1000);
    /* gating: busy, min interval */
    CHECK(sched_can_acquire(ST_READY, 0, 10000, 0, 2000) == 0);
    CHECK(sched_can_acquire(ST_READY, 1, 10000, 0, 2000) == 2);
    CHECK(sched_can_acquire(ST_READY, 0, 10000, 9000, 2000) == 3);
    CHECK(sched_can_acquire(ST_READY, 0, 10000, 8000, 2000) == 0);
    CHECK(!strcmp(sched_reason(3), "too soon (min interval)") && !strcmp(sched_state_name(ST_WARMING), "warming"));
    /* config lines */
    sconf c;
    CHECK(sched_parse_line("bh1750 1 60000 30000 15000 10000 1 /x/current/plugin\n", &c) == 0);
    CHECK(!strcmp(c.id, "bh1750") && c.enabled == 1 && c.period_ms == 60000 && c.min_interval_ms == 30000 && c.align == 1 && !strcmp(c.exe, "/x/current/plugin"));
    CHECK(sched_parse_line("bh1750 1 500 0 15000 10000 1 /x", &c) == -1);       /* period < 1 s */
    CHECK(sched_parse_line("bh1750 2 60000 0 15000 10000 1 /x", &c) == -1);     /* enabled must be 0/1 */
    CHECK(sched_parse_line("bh1750 1 60000 0 15000", &c) == -1);                /* too short */
    CHECK(sched_parse_line("# comment 1 60000 0 15000 10000 1 /x", &c) == -1);
    printf("test_sched: %d checks, %d failed\n", n, fails);
    return fails ? 1 : 0;
}

/* sensord.c — the Room IoT sensor daemon (t65u, dev only).
 *
 * One epoll loop. Per sensor: one CLOCK_MONOTONIC timerfd for its sampling period (fires on a
 * fixed grid, so the schedule does not drift), one timerfd for timeouts / warm-up / restart
 * back-off, and one child process running that sensor's compiled plugin. A plugin crash only
 * restarts that sensor (back-off 1 s, 2 s, 4 s … 60 s). Commands come over a Unix socket:
 *   status | acquire <id> | rerun <id> | period <id> <ms> | reload | stop
 * Pages never trigger acquires: sensors run on their own schedule; pages read sensor_ctx.
 *
 * usage: sensord -c <conf> -s <socket>
 * conf:  "@ctx_dir <dir>", "@log_dir <dir>", "@tz_min <n>", then one line per sensor (see sched.h).
 */
#define _GNU_SOURCE
#include "sched.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdarg.h>
#include <stdint.h>
#include <errno.h>
#include <signal.h>
#include <time.h>
#include <unistd.h>
#include <fcntl.h>
#include <sys/epoll.h>
#include <sys/timerfd.h>
#include <sys/signalfd.h>
#include <sys/socket.h>
#include <sys/un.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <sys/prctl.h>

#define MAXS 32
typedef struct {
    int used; sconf c; int st; pid_t pid; int to_fd, from_fd, tfd, afd; char busy;
    int restarts, stopping, want_restart, acquired, reset_result; long long last_acq_ms; int last_rc; char last_msg[300];
    long acq_ok, acq_err, overruns, crashes; char rbuf[512]; int rlen; ino_t ino; time_t mtime;
} sensor;
static sensor S[MAXS];
static char CTX_DIR[256] = "/dev/shm/sensor_ctx", LOG_DIR[256] = ".", CONF[256], SOCK[108];
static int TZ = 0, EP = -1, RUN = 1;

static long long mono_ms(void) { struct timespec t; clock_gettime(CLOCK_MONOTONIC, &t); return (long long)t.tv_sec * 1000 + t.tv_nsec / 1000000; }
static void say(const char *fmt, ...) {
    char b[400]; va_list a; va_start(a, fmt); vsnprintf(b, sizeof b, fmt, a); va_end(a);
    time_t t = time(NULL); struct tm tm; gmtime_r(&t, &tm);
    fprintf(stderr, "%04d-%02d-%02dT%02d:%02d:%02dZ sensord: %s\n", tm.tm_year + 1900, tm.tm_mon + 1, tm.tm_mday, tm.tm_hour, tm.tm_min, tm.tm_sec, b);
    fflush(stderr);
}
static void arm(int fd, long long first_ms, long long every_ms) {
    struct itimerspec it = {{every_ms / 1000, (every_ms % 1000) * 1000000L}, {first_ms / 1000, (first_ms % 1000) * 1000000L}};
    if (first_ms == 0 && every_ms == 0) memset(&it, 0, sizeof it);
    else if (first_ms <= 0) it.it_value.tv_nsec = 1000000;
    timerfd_settime(fd, 0, &it, NULL);
}
static void ep_add(int fd, int type, int idx) { struct epoll_event e = {.events = EPOLLIN, .data.u64 = ((uint64_t)type << 32) | (uint32_t)idx}; epoll_ctl(EP, EPOLL_CTL_ADD, fd, &e); }
static void set_state(sensor *s, int ev) { int n = sched_next(s->st, ev); if (n != s->st) say("%s: %s -> %s", s->c.id, sched_state_name(s->st), sched_state_name(n)); s->st = n; }
static void send_cmd(sensor *s, const char *cmd) { if (s->to_fd >= 0 && write(s->to_fd, cmd, strlen(cmd)) < 0) say("%s: write to plugin failed", s->c.id); }

static void spawn(sensor *s) {
    struct stat stt;
    s->acquired = 0;
    if (s->reset_result) {
        s->last_rc = 0; s->last_msg[0] = 0; s->reset_result = 0;
    }
    if (stat(s->c.exe, &stt) != 0) { snprintf(s->last_msg, sizeof s->last_msg, "no build at %s", s->c.exe); s->st = ST_ERROR; arm(s->afd, sched_backoff_ms(s->restarts++), 0); return; }
    s->ino = stt.st_ino; s->mtime = stt.st_mtime;
    int in[2], out[2];
    if (pipe2(in, O_CLOEXEC) || pipe2(out, O_CLOEXEC)) { say("pipe: %s", strerror(errno)); return; }
    pid_t p = fork();
    if (p == 0) {
        char lp[400], v[32];
        dup2(in[0], 0); dup2(out[1], 1);
        snprintf(lp, sizeof lp, "%s/%s.log", LOG_DIR, s->c.id);
        int lf = open(lp, O_WRONLY | O_CREAT | O_APPEND, 0644); if (lf >= 0) dup2(lf, 2);
        prctl(PR_SET_PDEATHSIG, SIGKILL);
        setenv("SENSOR_ID", s->c.id, 1); setenv("SENSOR_CTX_DIR", CTX_DIR, 1);
        snprintf(v, sizeof v, "%d", s->c.period_ms / 1000); setenv("SENSOR_PERIOD_S", v, 1);
        snprintf(v, sizeof v, "%d", TZ); setenv("SENSOR_TZ_MIN", v, 1);
        snprintf(v, sizeof v, "%d", s->c.align); setenv("SENSOR_ALIGN", v, 1);
        /* Each child gets only its own hardware configuration. */
        for (;;) {
            char *found = NULL;
            for (char **e = environ; e && *e; e++) if (!strncmp(*e, "SENSOR_CFG_", 11)) { found = *e; break; }
            if (!found) break;
            char name[128]; size_t n = strcspn(found, "=");
            if (n >= sizeof name) break;
            memcpy(name, found, n); name[n] = 0; unsetenv(name);
        }
        char cfg[SC_MAX_CFG + 1]; strcpy(cfg, s->c.cfg);
        char *save = NULL;
        for (char *t = strtok_r(cfg, " ", &save); t; t = strtok_r(NULL, " ", &save)) {
            char env[64], val[SC_MAX_CFG + 1];
            if (sched_decode_cfg(t, env, sizeof env, val, sizeof val) || setenv(env, val, 1)) _exit(126);
        }
        sigset_t m; sigemptyset(&m); sigprocmask(SIG_SETMASK, &m, NULL);
        execl(s->c.exe, s->c.exe, (char *)NULL);
        _exit(127);
    }
    close(in[0]); close(out[1]);
    if (p < 0) { close(in[1]); close(out[0]); say("fork: %s", strerror(errno)); return; }
    s->pid = p; s->to_fd = in[1]; s->from_fd = out[0]; s->rlen = 0;
    fcntl(s->from_fd, F_SETFL, O_NONBLOCK);
    ep_add(s->from_fd, 5, (int)(s - S));
    set_state(s, EV_SPAWN); if (s->st != ST_STARTING) s->st = ST_STARTING;
    s->busy = 'S'; send_cmd(s, "S\n"); arm(s->afd, s->c.startup_timeout_ms, 0);
    say("%s: started pid %d (%s)", s->c.id, (int)p, s->c.exe);
}
static void kill_child(sensor *s, int restart) {
    if (s->pid > 0) { s->stopping = 1; s->want_restart = restart; kill(s->pid, SIGKILL); }
    else if (restart && s->c.enabled) spawn(s);
}
static void start_period(sensor *s) { arm(s->tfd, 50, s->c.period_ms); }

static void on_reply(sensor *s, char *line) {
    int rc = 0; char msg[200] = "";
    if (sscanf(line, "R %d %199[^\n]", &rc, msg) < 1) return;
    char was = s->busy; s->busy = 0; arm(s->afd, 0, 0);
    s->last_rc = rc; snprintf(s->last_msg, sizeof s->last_msg, "%s", msg);
    if (was == 'S') {
        if (rc == 0) { set_state(s, EV_STARTUP_OK); start_period(s); }
        else if (rc > 0) { set_state(s, EV_STARTUP_WARM); arm(s->afd, rc > 600000 ? 600000 : rc, 0); }
        else { set_state(s, EV_STARTUP_FAIL); kill_child(s, 0); }
    } else if (was == 'A') { s->acquired = 1; if (rc < 0) s->acq_err++; else { s->acq_ok++; s->restarts = 0; } }   /* back-off resets only after a good acquire */
}
static void on_child_out(sensor *s) {
    for (;;) {
        ssize_t r = read(s->from_fd, s->rbuf + s->rlen, sizeof s->rbuf - 1 - s->rlen);
        if (r <= 0) { if (r == 0 || (errno != EAGAIN && errno != EINTR)) { epoll_ctl(EP, EPOLL_CTL_DEL, s->from_fd, NULL); close(s->from_fd); s->from_fd = -1; } return; }
        s->rlen += (int)r; s->rbuf[s->rlen] = 0;
        char *nl;
        while ((nl = strchr(s->rbuf, '\n'))) { *nl = 0; on_reply(s, s->rbuf); int k = (int)(nl + 1 - s->rbuf); memmove(s->rbuf, nl + 1, s->rlen - k + 1); s->rlen -= k; }
        if (s->rlen >= (int)sizeof s->rbuf - 1) s->rlen = 0;
    }
}
static void on_exit_(pid_t p, int status) {
    for (int i = 0; i < MAXS; i++) {
        sensor *s = &S[i]; if (!s->used || s->pid != p) continue;
        if (s->from_fd >= 0) { epoll_ctl(EP, EPOLL_CTL_DEL, s->from_fd, NULL); close(s->from_fd); s->from_fd = -1; }
        if (s->to_fd >= 0) { close(s->to_fd); s->to_fd = -1; }
        s->pid = 0; s->busy = 0; arm(s->tfd, 0, 0); arm(s->afd, 0, 0);
        if (s->stopping) {
            s->stopping = 0;
            if (s->want_restart && s->c.enabled) { s->st = ST_OFF; spawn(s); }
            else if (!s->c.enabled) set_state(s, EV_DISABLE);
            else { s->st = ST_ERROR; arm(s->afd, sched_backoff_ms(s->restarts++), 0); }
            return;
        }
        s->crashes++;
        snprintf(s->last_msg, sizeof s->last_msg, "plugin exited (%s %d)", WIFSIGNALED(status) ? "signal" : "code", WIFSIGNALED(status) ? WTERMSIG(status) : WEXITSTATUS(status));
        say("%s: %s", s->c.id, s->last_msg);
        set_state(s, EV_CHILD_EXIT);
        if (s->c.enabled) arm(s->afd, sched_backoff_ms(s->restarts++), 0);
        return;
    }
}
static void do_acquire(sensor *s) { char cmd[64]; snprintf(cmd, sizeof cmd, "A %.3f\n", (double)time(NULL)); s->busy = 'A'; s->last_acq_ms = mono_ms(); send_cmd(s, cmd); arm(s->afd, s->c.acquire_timeout_ms, 0); }
static void on_tick(sensor *s) {
    uint64_t n; if (read(s->tfd, &n, sizeof n) < 0) return;
    if (n > 1) s->overruns += (long)(n - 1);
    int why = sched_can_acquire(s->st, s->busy, mono_ms(), 0, 0);
    if (why == 0) do_acquire(s); else if (why == 2) s->overruns++;
}
static void on_aux(sensor *s) {
    uint64_t n; if (read(s->afd, &n, sizeof n) < 0) return;
    if (s->busy) { snprintf(s->last_msg, sizeof s->last_msg, "%s timed out", s->busy == 'S' ? "startup" : "acquire"); say("%s: %s", s->c.id, s->last_msg); set_state(s, EV_TIMEOUT); kill_child(s, 0); return; }
    if (s->st == ST_WARMING) { set_state(s, EV_WARM_DONE); start_period(s); return; }
    if (s->st == ST_ERROR && s->pid == 0 && s->c.enabled) spawn(s);
}

/* ---------------- config ---------------- */
static sensor *find(const char *id) { for (int i = 0; i < MAXS; i++) if (S[i].used && !strcmp(S[i].c.id, id)) return &S[i]; return NULL; }
static int load_conf(void) {
    FILE *f = fopen(CONF, "r"); if (!f) { say("cannot read %s", CONF); return -1; }
    char line[SC_MAX_CFG + 1024]; int seen[MAXS] = {0};
    while (fgets(line, sizeof line, f)) {
        if (!strchr(line, '\n') && !feof(f)) {
            int ch; while ((ch = fgetc(f)) != EOF && ch != '\n') {}
            say("conf line too long"); continue;
        }
        if (line[0] == '@') {
            char k[32], v[256]; if (sscanf(line, "@%31s %255s", k, v) != 2) continue;
            if (!strcmp(k, "ctx_dir")) snprintf(CTX_DIR, sizeof CTX_DIR, "%s", v);
            else if (!strcmp(k, "log_dir")) snprintf(LOG_DIR, sizeof LOG_DIR, "%s", v);
            else if (!strcmp(k, "tz_min")) TZ = atoi(v);
            continue;
        }
        if (line[0] == '#' || line[0] == '\n') continue;
        sconf c; if (sched_parse_line(line, &c) != 0) { say("bad conf line: %.80s", line); continue; }
        sensor *s = find(c.id);
        if (!s) {
            for (int i = 0; i < MAXS; i++) if (!S[i].used) { s = &S[i]; break; }
            if (!s) { say("too many sensors"); break; }
            memset(s, 0, sizeof *s); s->used = 1; s->c = c; s->to_fd = s->from_fd = -1; s->st = ST_OFF;
            s->tfd = timerfd_create(CLOCK_MONOTONIC, TFD_CLOEXEC | TFD_NONBLOCK); s->afd = timerfd_create(CLOCK_MONOTONIC, TFD_CLOEXEC | TFD_NONBLOCK);
            ep_add(s->tfd, 3, (int)(s - S)); ep_add(s->afd, 4, (int)(s - S));
            seen[s - S] = 1;
            if (c.enabled) spawn(s);
            continue;
        }
        seen[s - S] = 1;
        struct stat st; int exe_changed = strcmp(s->c.exe, c.exe) || stat(c.exe, &st) || st.st_ino != s->ino || st.st_mtime != s->mtime;
        int restart = exe_changed || s->c.enabled != c.enabled || s->c.align != c.align || s->c.period_ms != c.period_ms || strcmp(s->c.cfg, c.cfg);
        s->c = c;
        if (restart) {
            s->restarts = 0; s->reset_result = 1;
            if (s->pid > 0) kill_child(s, c.enabled);
            else if (c.enabled) spawn(s);
            else s->st = ST_OFF;
        }
    }
    fclose(f);
    for (int i = 0; i < MAXS; i++) if (S[i].used && !seen[i]) { S[i].c.enabled = 0; kill_child(&S[i], 0); S[i].st = ST_OFF; }
    return 0;
}

/* ---------------- commands ---------------- */
static void jstr(char *o, int n, const char *s) { int k = 0; o[k++] = '"'; for (; *s && k < n - 3; s++) { if (*s == '"' || *s == '\\') o[k++] = '\\'; o[k++] = (*s < 0x20) ? ' ' : *s; } o[k++] = '"'; o[k] = 0; }
static void reply(int fd, const char *s) { if (write(fd, s, strlen(s)) < 0) {} }
static void command(int fd, char *cmd) {
    char a[64] = "", b[64] = "", out[16384]; int k = 0;
    cmd[strcspn(cmd, "\r\n")] = 0; sscanf(cmd, "%*s %63s %63s", a, b);
    if (!strncmp(cmd, "status", 6) || !strncmp(cmd, "ping", 4)) {
        long long now = mono_ms();
        k += snprintf(out + k, sizeof out - k, "{\"ok\":true,\"pid\":%d,\"ctx_dir\":\"%s\",\"tz_min\":%d,\"sensors\":[", (int)getpid(), CTX_DIR, TZ);
        int first = 1;
        for (int i = 0; i < MAXS && k < (int)sizeof out - 700; i++) {
            sensor *s = &S[i]; if (!s->used) continue; char m[420]; jstr(m, sizeof m, s->last_msg);
            k += snprintf(out + k, sizeof out - k, "%s{\"id\":\"%s\",\"state\":\"%s\",\"enabled\":%d,\"pid\":%d,\"period_ms\":%d,\"busy\":%s,"
                          "\"restarts\":%d,\"crashes\":%ld,\"acq_ok\":%ld,\"acq_err\":%ld,\"overruns\":%ld,\"last_rc\":%d,\"last_msg\":%s,\"last_acquire_age_ms\":%lld,\"acquired\":%s}",
                          first ? "" : ",", s->c.id, sched_state_name(s->st), s->c.enabled, (int)s->pid, s->c.period_ms, s->busy ? "true" : "false",
                          s->restarts, s->crashes, s->acq_ok, s->acq_err, s->overruns, s->last_rc, m, s->last_acq_ms ? now - s->last_acq_ms : -1, s->acquired ? "true" : "false");
            first = 0;
        }
        snprintf(out + k, sizeof out - k, "]}\n"); reply(fd, out); return;
    }
    if (!strncmp(cmd, "reload", 6)) { load_conf(); reply(fd, "{\"ok\":true}\n"); return; }
    if (!strncmp(cmd, "stop", 4)) { RUN = 0; reply(fd, "{\"ok\":true}\n"); return; }
    sensor *s = a[0] ? find(a) : NULL;
    if (!s) { reply(fd, "{\"ok\":false,\"error\":\"unknown command or sensor\"}\n"); return; }
    if (!strncmp(cmd, "acquire", 7)) {
        int why = sched_can_acquire(s->st, s->busy, mono_ms(), s->last_acq_ms, s->c.min_interval_ms);
        if (why) { snprintf(out, sizeof out, "{\"ok\":false,\"error\":\"%s\"}\n", sched_reason(why)); reply(fd, out); return; }
        do_acquire(s); reply(fd, "{\"ok\":true}\n"); return;
    }
    if (!strncmp(cmd, "rerun", 5)) { s->restarts = 0; if (!s->c.enabled) { reply(fd, "{\"ok\":false,\"error\":\"sensor is disabled\"}\n"); return; } kill_child(s, 1); reply(fd, "{\"ok\":true}\n"); return; }
    if (!strncmp(cmd, "period", 6)) {
        int ms = atoi(b); if (ms < 1000 || ms > 86400000) { reply(fd, "{\"ok\":false,\"error\":\"period must be 1000-86400000 ms\"}\n"); return; }
        s->c.period_ms = ms; if (s->st == ST_READY) start_period(s); reply(fd, "{\"ok\":true}\n"); return;
    }
    reply(fd, "{\"ok\":false,\"error\":\"unknown command\"}\n");
}

int main(int argc, char **argv) {
    int o;
    while ((o = getopt(argc, argv, "c:s:")) != -1) {
        if (o == 'c') snprintf(CONF, sizeof CONF, "%s", optarg);
        else if (o == 's') snprintf(SOCK, sizeof SOCK, "%s", optarg);
    }
    if (!CONF[0] || !SOCK[0]) { fprintf(stderr, "usage: sensord -c <conf> -s <socket>\n"); return 2; }
    signal(SIGPIPE, SIG_IGN);
    sigset_t m; sigemptyset(&m); sigaddset(&m, SIGCHLD); sigaddset(&m, SIGTERM); sigaddset(&m, SIGINT); sigprocmask(SIG_BLOCK, &m, NULL);
    int sfd = signalfd(-1, &m, SFD_CLOEXEC | SFD_NONBLOCK);
    EP = epoll_create1(EPOLL_CLOEXEC); ep_add(sfd, 2, 0);
    int ls = socket(AF_UNIX, SOCK_STREAM | SOCK_CLOEXEC, 0);
    struct sockaddr_un a = {.sun_family = AF_UNIX}; snprintf(a.sun_path, sizeof a.sun_path, "%s", SOCK);
    unlink(SOCK); umask(077);
    if (bind(ls, (struct sockaddr *)&a, sizeof a) || listen(ls, 8)) { say("socket %s: %s", SOCK, strerror(errno)); return 1; }
    umask(022);
    ep_add(ls, 1, 0);
    mkdir(CTX_DIR, 0755);
    load_conf(); mkdir(CTX_DIR, 0755);
    say("running, pid %d, conf %s, socket %s, ctx %s", (int)getpid(), CONF, SOCK, CTX_DIR);
    struct epoll_event ev[16];
    while (RUN) {
        int n = epoll_wait(EP, ev, 16, -1);
        if (n < 0) { if (errno == EINTR) continue; break; }
        for (int i = 0; i < n; i++) {
            int type = (int)(ev[i].data.u64 >> 32), idx = (int)(ev[i].data.u64 & 0xffffffff);
            if (type == 1) {
                int c = accept4(ls, NULL, NULL, SOCK_CLOEXEC); if (c < 0) continue;
                struct timeval tv = {1, 0}; setsockopt(c, SOL_SOCKET, SO_RCVTIMEO, &tv, sizeof tv);
                char buf[256]; ssize_t r = read(c, buf, sizeof buf - 1);
                if (r > 0) { buf[r] = 0; command(c, buf); }
                close(c);
            } else if (type == 2) {
                struct signalfd_siginfo si;
                while (read(sfd, &si, sizeof si) == sizeof si) {
                    if (si.ssi_signo == SIGCHLD) { int st; pid_t p; while ((p = waitpid(-1, &st, WNOHANG)) > 0) on_exit_(p, st); }
                    else RUN = 0;
                }
            } else if (type == 3) on_tick(&S[idx]);
            else if (type == 4) on_aux(&S[idx]);
            else if (type == 5 && S[idx].from_fd >= 0) on_child_out(&S[idx]);
        }
    }
    for (int i = 0; i < MAXS; i++) if (S[i].used && S[i].pid > 0) kill(S[i].pid, SIGKILL);
    unlink(SOCK); say("stopped");
    return 0;
}

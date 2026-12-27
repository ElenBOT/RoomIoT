/* sensor_rt.c — the runtime linked into every sensor plugin executable (t65u).
 *
 * The plugin process talks to sensord over stdin/stdout, one line each way:
 *   sensord → plugin:  "S"                    run startup()
 *                      "A <epoch_s>"          run acquire(), then write the ctx file
 *                      "Q"                    exit
 *   plugin → sensord:  "R <rc> <message>"     the return code of that call
 * Logs go to stderr (sensord points it at the sensor's log file).
 * "--once" runs startup + acquire one time and prints the ctx JSON (the editor's test run).
 */
#define _GNU_SOURCE
#include "sensor_api.h"
#include "ctxfile.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdarg.h>
#include <math.h>
#include <time.h>
#include <errno.h>
#include <limits.h>
#include <ctype.h>
#include <unistd.h>
#include <fcntl.h>
#include <sys/ioctl.h>
#include <sys/socket.h>
#include <netinet/in.h>
#include <arpa/inet.h>
#ifdef __linux__
#include <linux/i2c-dev.h>
#include <linux/i2c.h>
#endif
#ifdef HAVE_GPIOD
#include <gpiod.h>
#endif

static ctx_doc D;
static const char *CTX_DIR = ".";
static double T_NOW = 0;
static int PERIOD = 60, TZ = 0, ALIGN = 0, STATUS_SET = 0;

/* ---------------- runtime hardware configuration ---------------- */
const char *cfg_str(const char *key, const char *def) {
    if (!key || !*key) return def;
    char name[64] = "SENSOR_CFG_";
    size_t n = 11;
    for (const char *p = key; *p; p++) {
        if (n + 1 >= sizeof name) return def;
        name[n++] = (char)toupper((unsigned char)*p);
    }
    name[n] = 0;
    const char *v = getenv(name);
    return v ? v : def;
}
int cfg_int(const char *key, int def) {
    const char *v = cfg_str(key, NULL);
    if (!v) return def;
    char *e;
    errno = 0;
    long n = strtol(v, &e, 0);
    if (e == v || *e || errno == ERANGE || n < INT_MIN || n > INT_MAX) {
        log_msg("invalid integer configuration for %s", key);
        return -1;
    }
    return (int)n;
}

double cfg_double(const char *key, double def) {
    const char *v = cfg_str(key, NULL);
    if (!v) return def;
    char *e;
    errno = 0;
    double n = strtod(v, &e);
    if (e == v || *e || errno == ERANGE || n != n) {
        log_msg("invalid number configuration for %s", key);
        return def;
    }
    return n;
}

/* ---------------- results ---------------- */
void ctx_set(const char *key, double v) { if (ctx_put(&D, key, v) != 0) log_msg("ctx_set: bad key '%s' (a-z0-9_, max 24) or too many values", key); }
void ctx_set_raw(const char *fmt, ...) { va_list a; va_start(a, fmt); vsnprintf(D.raw, sizeof D.raw, fmt, a); va_end(a); }
void ctx_status(const char *s) { snprintf(D.status, sizeof D.status, "%s", s); STATUS_SET = 1; }
int ctx_error(const char *fmt, ...) { va_list a; va_start(a, fmt); vsnprintf(D.error, sizeof D.error, fmt, a); va_end(a); return SENSOR_ERROR; }

/* ---------------- time ---------------- */
double now_s(void) { return T_NOW; }
int period_s(void) { return PERIOD; }
int tz_min(void) { return TZ; }
void sleep_ms(int ms) { if (ms <= 0) return; struct timespec t = {ms / 1000, (long)(ms % 1000) * 1000000L}; while (nanosleep(&t, &t) && errno == EINTR) {} }

void log_msg(const char *fmt, ...) {
    char b[512]; va_list a; va_start(a, fmt); vsnprintf(b, sizeof b, fmt, a); va_end(a);
    time_t t = time(NULL); struct tm tm; gmtime_r(&t, &tm);
    fprintf(stderr, "%04d-%02d-%02dT%02d:%02d:%02dZ [%s] %s\n", tm.tm_year + 1900, tm.tm_mon + 1, tm.tm_mday, tm.tm_hour, tm.tm_min, tm.tm_sec, D.id, b);
    fflush(stderr);
}

/* ---------------- files ---------------- */
int read_file(const char *path, char *buf, int n) {
    int fd = open(path, O_RDONLY | O_CLOEXEC); if (fd < 0 || n <= 0) { if (fd >= 0) close(fd); return -1; }
    int k = (int)read(fd, buf, n - 1); close(fd);
    if (k < 0) return -1;
    buf[k] = 0; return k;
}
int read_double(const char *path, double *out) {
    char b[64]; if (read_file(path, b, sizeof b) < 0) return -1;
    char *e; double v = strtod(b, &e); if (e == b) return -1; *out = v; return 0;
}

/* ---------------- GPIO ---------------- */
int gpio_get(int chip, int line) {
    if (chip == 0 && line == 5 && !getenv("SENSOR_ALLOW_PA5")) { log_msg("gpio_get: PA5 is owned by the production DHT11 reader"); return -1; }
#ifdef HAVE_GPIOD
    (void)chip; (void)line; log_msg("gpio_get: libgpiod build — wire your own request here"); return -1;
#else
    log_msg("gpio_get(%d,%d): dry run (no libgpiod headers on this board)", chip, line); return -1;
#endif
}
int gpio_set(int chip, int line, int value) {
    if (chip == 0 && line == 5 && !getenv("SENSOR_ALLOW_PA5")) { log_msg("gpio_set: PA5 is owned by the production DHT11 reader"); return -1; }
    log_msg("gpio_set(%d,%d,%d): dry run (no libgpiod headers on this board)", chip, line, value); return -1;
}

/* ---------------- I2C ---------------- */
int i2c_open(int bus, int addr) {
    char p[32]; snprintf(p, sizeof p, "/dev/i2c-%d", bus);
    int fd = open(p, O_RDWR | O_CLOEXEC);
    if (fd < 0) { log_msg("i2c_open: %s: %s (is the i2c%d overlay enabled?)", p, strerror(errno), bus); return -1; }
#ifdef I2C_SLAVE
    if (ioctl(fd, I2C_SLAVE, addr) < 0) { log_msg("i2c_open: address 0x%02x: %s", addr, strerror(errno)); close(fd); return -1; }
#endif
    return fd;
}
/* t79u: a busy / briefly absent bus (another process mid-transfer, a NACK while the chip
 * is converting) returns EAGAIN / ENXIO / EBUSY / EREMOTEIO / EIO: retry a few times, 1 ms apart. */
static int i2c_transient(int e) { return e == EAGAIN || e == ENXIO || e == EBUSY || e == EREMOTEIO || e == EIO || e == ETIMEDOUT; }
#define I2C_TRIES 5
int i2c_write(int fd, const uint8_t *b, int n) {
    int e = 0;
    for (int i = 0; i < I2C_TRIES; i++) {
        if ((int)write(fd, b, n) == n) return 0;
        e = errno; if (!i2c_transient(e)) break;
        usleep(1000);
    }
    log_msg("i2c_write(%d bytes): %s", n, strerror(e)); return -1;
}
int i2c_read(int fd, uint8_t *b, int n) {
    int e = 0;
    for (int i = 0; i < I2C_TRIES; i++) {
        if ((int)read(fd, b, n) == n) return 0;
        e = errno; if (!i2c_transient(e)) break;
        usleep(1000);
    }
    log_msg("i2c_read(%d bytes): %s", n, strerror(e)); return -1;
}
int i2c_write_read(int fd, const uint8_t *w, int wn, uint8_t *r, int rn) { return i2c_write(fd, w, wn) || i2c_read(fd, r, rn) ? -1 : 0; }
void i2c_close(int fd) { if (fd >= 0) close(fd); }

/* ---------------- local HTTP (read-only) ---------------- */
int http_get_local(int port, const char *path, char *buf, int n) {
    int s = socket(AF_INET, SOCK_STREAM | SOCK_CLOEXEC, 0); if (s < 0) return -1;
    struct timeval tv = {5, 0}; setsockopt(s, SOL_SOCKET, SO_RCVTIMEO, &tv, sizeof tv); setsockopt(s, SOL_SOCKET, SO_SNDTIMEO, &tv, sizeof tv);
    struct sockaddr_in a = {0}; a.sin_family = AF_INET; a.sin_port = htons((uint16_t)port); a.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
    if (connect(s, (struct sockaddr *)&a, sizeof a) < 0) { close(s); return -1; }
    char rq[512]; int k = snprintf(rq, sizeof rq, "GET %s HTTP/1.0\r\nHost: 127.0.0.1\r\nConnection: close\r\n\r\n", path);
    if (write(s, rq, k) != k) { close(s); return -1; }
    int len = 0; ssize_t r;
    while (len < n - 1 && (r = read(s, buf + len, n - 1 - len)) > 0) len += (int)r;
    close(s); buf[len] = 0;
    char *body = strstr(buf, "\r\n\r\n"); if (!body || strncmp(buf, "HTTP/1.", 7) || !strstr(buf, " 200")) return -1;
    body += 4; int bl = (int)strlen(body); memmove(buf, body, bl + 1); return bl;
}
int json_number(const char *js, const char *key, double *out) {
    char pat[64]; snprintf(pat, sizeof pat, "\"%s\"", key);
    const char *p = strstr(js, pat); if (!p) return -1;
    p += strlen(pat); while (*p == ' ' || *p == ':') p++;
    char *e; double v = strtod(p, &e); if (e == p) return -1; *out = v; return 0;
}

/* ---------------- maths (bit-for-bit like sensorbox_child.py) ---------------- */
double rnd(double x, int d) { double k = pow(10, d); return floor(x * k + 0.5) / k; }
double clamp(double x, double lo, double hi) { return x < lo ? lo : (x > hi ? hi : x); }
double apparent_temp(double t, double rh) { double e = (rh / 100.0) * 6.105 * exp(17.27 * t / (237.7 + t)); return t + 0.33 * e - 4.0; }
double sim_hash01(double seed) {
    if (!isfinite(seed)) seed = 0.0;
    uint32_t x = (uint32_t)(int64_t)seed ^ 0x9e3779b9u;
    x = x * 0x21f0aaadu;
    x = (x ^ (x >> 15)) * 0x735a2d97u;
    return (double)(x ^ (x >> 15)) / 4294967296.0;
}
double sim_noise(double t, double period, double salt) {
    double p = t / period, i = floor(p), f = p - i, s = f * f * (3 - 2 * f);
    return sim_hash01(i * 1103515245.0 + salt) * (1 - s) + sim_hash01((i + 1) * 1103515245.0 + salt) * s;
}
static long long local_s(double t) { return (long long)floor(t + TZ * 60.0); }
static long long floordiv_(long long a, long long b) { long long q = a / b; return (a % b != 0 && ((a < 0) != (b < 0))) ? q - 1 : q; }
static long long floormod_(long long a, long long b) { return a - floordiv_(a, b) * b; }
double sim_hour(double t) {
    long long x = local_s(t);
    return (double)floormod_(floordiv_(x, 3600), 24) + (double)floormod_(floordiv_(x, 60), 60) / 60.0 + (double)floormod_(x, 60) / 3600.0;
}
static void ymd(double t, int *y, int *m, int *d, long long *days) {
    long long dd = floordiv_(local_s(t), 86400), z = dd + 719468, era = floordiv_(z, 146097), doe = z - era * 146097;
    long long yoe = (doe - doe / 1460 + doe / 36524 - doe / 146096) / 365, yy = yoe + era * 400;
    long long doy = doe - (365 * yoe + yoe / 4 - yoe / 100), mp = (5 * doy + 2) / 153;
    int dm = (int)(doy - (153 * mp + 2) / 5 + 1), mm = (int)(mp < 10 ? mp + 3 : mp - 9);
    *y = (int)(yy + (mm <= 2 ? 1 : 0)); *m = mm; *d = dm; *days = dd;
}
int sim_weekday(double t) { int y, m, d; long long days; ymd(t, &y, &m, &d, &days); return (int)floormod_(days + 4, 7); }
int sim_day_seed(double t) { int y, m, d; long long days; ymd(t, &y, &m, &d, &days); return y * 10000 + m * 100 + d; }

/* ---------------- plugin main ---------------- */
static const char *oneline(const char *s) { static char b[CTX_ERR_MAX + 1]; int i = 0; for (; s[i] && i < CTX_ERR_MAX; i++) b[i] = (s[i] == '\n' || s[i] == '\r') ? ' ' : s[i]; b[i] = 0; return b; }
static int run_acquire(double t) {
    ctx_reset(&D); STATUS_SET = 0;
    T_NOW = ALIGN ? floor(t / PERIOD) * PERIOD : t;
    int rc = acquire();
    D.ts = T_NOW; D.seq++;
    if (!STATUS_SET) snprintf(D.status, sizeof D.status, "%s", rc == 0 ? "ready" : rc > 0 ? "warming" : "error");
    if (rc < 0 && !D.error[0]) snprintf(D.error, sizeof D.error, "acquire returned %d", rc);
    if (ctx_write(CTX_DIR, &D) != 0) log_msg("could not write %s/%s.json: %s", CTX_DIR, D.id, strerror(errno));
    return rc;
}

int main(int argc, char **argv) {
    const char *e;
    snprintf(D.id, sizeof D.id, "%s", (e = getenv("SENSOR_ID")) ? e : "sensor");
    if ((e = getenv("SENSOR_CTX_DIR"))) CTX_DIR = e;
    if ((e = getenv("SENSOR_PERIOD_S"))) PERIOD = atoi(e) > 0 ? atoi(e) : 60;
    if ((e = getenv("SENSOR_TZ_MIN"))) TZ = atoi(e);
    if ((e = getenv("SENSOR_ALIGN"))) ALIGN = atoi(e);
    setvbuf(stdout, NULL, _IOLBF, 0);
    if (argc > 1 && !strcmp(argv[1], "--once")) {
        double t = (e = getenv("SENSOR_NOW")) ? atof(e) : (double)time(NULL);
        int rc = startup();
        if (rc < 0) { printf("{\"ok\":false,\"stage\":\"startup\",\"rc\":%d}\n", rc); return 2; }
        if (rc > 0) sleep_ms(rc > 5000 ? 5000 : rc);
        rc = run_acquire(t);
        char js[8192]; int jl = ctx_json(&D, js, sizeof js); if (jl > 0 && js[jl - 1] == '\n') js[jl - 1] = 0;
        printf("{\"ok\":%s,\"stage\":\"acquire\",\"rc\":%d,\"ctx\":%s}\n", rc >= 0 ? "true" : "false", rc, js);
        return rc < 0 ? 3 : 0;
    }
    char line[256];
    while (fgets(line, sizeof line, stdin)) {
        int rc;
        if (line[0] == 'S') {
            ctx_reset(&D); rc = startup();
            if (rc < 0) {
                if (!D.error[0]) snprintf(D.error, sizeof D.error, "startup failed");
                snprintf(D.status, sizeof D.status, "error");
                D.ts = (double)time(NULL); D.seq++;
                if (ctx_write(CTX_DIR, &D) != 0) log_msg("could not write %s/%s.json: %s", CTX_DIR, D.id, strerror(errno));
            }
            printf("R %d %s\n", rc, rc < 0 ? oneline(D.error) : "ok");
        }
        else if (line[0] == 'A') { rc = run_acquire(atof(line + 1)); printf("R %d %s\n", rc, rc < 0 ? oneline(D.error) : "ok"); }
        else if (line[0] == 'Q') break;
        else printf("R -1 unknown command\n");
    }
    return 0;
}

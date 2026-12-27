/* sensor_api.h — the C helper API for Room IoT sensor plugins (t65u).
 *
 * A plugin is two functions you write in the web editor:
 *
 *   int startup(void)   runs once when sensord (re)starts the plugin: open buses,
 *                       configure the chip. Return 0 = ready, N > 0 = "warming, ready in
 *                       N ms" (sensord waits, acquire is gated until then), < 0 = error.
 *   int acquire(void)   runs on the sensor's own schedule (sampling interval). Read the
 *                       hardware, store numbers with ctx_set(); return 0 = ok,
 *                       SENSOR_WARMING = values not valid yet, < 0 = error.
 *
 * Every plugin runs in its own process, so a crash only restarts that sensor.
 * After acquire() returns, the runtime writes <ctx dir>/<id>.json atomically
 * (temp file + rename): {id, ts, status, values, raw, error, seq}.
 * The per-reading get() scripts (Python, on the server) read those values.
 */
#ifndef SENSOR_API_H
#define SENSOR_API_H
#include <stdint.h>
#include <stddef.h>

#define SENSOR_OK        0
#define SENSOR_WARMING   1
#define SENSOR_ERROR    -1

int startup(void);
int acquire(void);

/* ---- per-sensor hardware configuration: SENSOR_CFG_<UPPER_KEY>, read in startup() ---- */
const char *cfg_str(const char *key, const char *def);
int cfg_int(const char *key, int def);   /* decimal or 0x hex; missing -> def, malformed -> -1 */
double cfg_double(const char *key, double def);   /* decimal number; missing or malformed -> def */

/* ---- results (sensor_ctx) ---- */
void ctx_set(const char *key, double v);          /* one number, key a-z0-9_ (max 24) */
void ctx_set_raw(const char *fmt, ...);           /* free text / hex dump, cut at 1 kB */
void ctx_status(const char *status);              /* e.g. "warming", "ready" (default from rc) */
int  ctx_error(const char *fmt, ...);             /* sets the error text, returns SENSOR_ERROR */

/* ---- time ---- */
double now_s(void);           /* this acquire's time (epoch s); simulated sensors: aligned to the interval */
int    period_s(void);        /* sampling interval in seconds */
int    tz_min(void);          /* user's time zone, minutes east of UTC (Asia/Taipei = 480) */
void   sleep_ms(int ms);

/* ---- logging (goes to the sensor's log, shown in the editor) ---- */
void log_msg(const char *fmt, ...);

/* ---- files: sysfs, IIO (kernel drivers) ---- */
int read_file(const char *path, char *buf, int n);      /* bytes read (NUL-terminated) or -1 */
int read_double(const char *path, double *out);         /* 0 ok, -1 error */

/* ---- GPIO (libgpiod when the board has its headers, else a dry-run stub that returns -1) ----
 * PA5 (gpiochip0 line 5) is refused: production's dht11 reader owns it. */
int gpio_get(int chip, int line);
int gpio_set(int chip, int line, int value);

/* ---- I2C via /dev/i2c-N (needs the i2c overlay; see docs/sensor-definitions-legacy.md) ---- */
int  i2c_open(int bus, int addr);                       /* fd or -1 */
int  i2c_write(int fd, const uint8_t *buf, int n);
int  i2c_read(int fd, uint8_t *buf, int n);
int  i2c_write_read(int fd, const uint8_t *w, int wn, uint8_t *r, int rn);
void i2c_close(int fd);

/* ---- local read-only HTTP (127.0.0.1 only, GET only) — the dev DHT11 reads production's stored reading ---- */
int http_get_local(int port, const char *path, char *buf, int n);   /* body length or -1 */
int json_number(const char *json, const char *key, double *out);    /* first "key": number → 0 */

/* ---- maths shared with the Python sandbox / web pages (same results) ---- */
double rnd(double x, int decimals);          /* round half up like JS Math.round */
double clamp(double x, double lo, double hi);
double apparent_temp(double t, double rh);
double sim_hash01(double seed);
double sim_noise(double t, double period, double salt);
double sim_hour(double t);
int    sim_weekday(double t);
int    sim_day_seed(double t);

#endif

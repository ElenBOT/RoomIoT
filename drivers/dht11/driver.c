//// meta {"title": "DHT11 - MQTT (published by the node that reads the DHT11)", "source": "custom", "sensors": ["dht11"], "note": "DHT11 over MQTT: readings are published by the remote node and received by the RoomIoT MQTT subscriber, so sensord does not poll this plugin. Local GPIO mode is not implemented."}
//// startup
#include <unistd.h>
#include <fcntl.h>
#include <errno.h>
#include <sys/wait.h>
static char url[320] = "";
static char temp_key[48] = "temp";
static char hum_key[48] = "hum";
static int timeout_s = 5;
static int wifi_mode = 0;

static int key_ok(const char *s) {
    if (!s || !*s || strlen(s) > 40) return 0;
    for (; *s; s++)
        if (!((*s >= 'A' && *s <= 'Z') || (*s >= 'a' && *s <= 'z') || (*s >= '0' && *s <= '9') || *s == '_' || *s == '.' || *s == '-')) return 0;
    return 1;
}

int startup(void) {
    const char *tr = cfg_str("transport", "mqtt");
    if (!strcmp(tr, "mqtt"))
        return ctx_error("MQTT readings are received by the RoomIoT MQTT subscriber");
    if (!strcmp(tr, "gpio"))
        return ctx_error("DHT11 local GPIO mode not wired / requires dht11 kernel IIO or GPIO driver");
    if (strcmp(tr, "wifi"))
        return ctx_error("transport '%s' not supported by dht11 driver", tr);
    wifi_mode = 1;
    const char *u = cfg_str("url", "");
    if (!u || !*u) return ctx_error("no endpoint URL configured (set Endpoint URL in Communication)");
    if ((strncmp(u, "http://", 7) && strncmp(u, "https://", 8)) || u[0] == '-' || strlen(u) >= sizeof url)
        return ctx_error("endpoint URL must start with http:// or https://");
    for (const char *p = u; *p; p++)
        if ((unsigned char)*p <= ' ' || (unsigned char)*p == 127) return ctx_error("endpoint URL contains whitespace");
    snprintf(url, sizeof url, "%s", u);
    const char *tk = cfg_str("temp_key", "temp"), *hk = cfg_str("hum_key", "hum");
    if (!*tk) tk = "temp";
    if (!*hk) hk = "hum";
    if (!key_ok(tk) || !key_ok(hk)) return ctx_error("invalid temp/hum key");
    snprintf(temp_key, sizeof temp_key, "%s", tk);
    snprintf(hum_key, sizeof hum_key, "%s", hk);
    timeout_s = cfg_int("timeout_s", 5);
    if (timeout_s < 1 || timeout_s > 60) return ctx_error("timeout must be 1-60 s");
    return SENSOR_OK;
}

/* GET url with curl (handles http, https, DNS names). Body -> buf. Returns body length or -1. */
static int http_fetch(char *buf, int n, char *why, int whyn) {
    int pfd[2];
    if (pipe(pfd)) { snprintf(why, whyn, "HTTP fetch failed (pipe)"); return -1; }
    pid_t pid = fork();
    if (pid < 0) { close(pfd[0]); close(pfd[1]); snprintf(why, whyn, "HTTP fetch failed (fork)"); return -1; }
    if (pid == 0) {
        char tmo[16];
        snprintf(tmo, sizeof tmo, "%d", timeout_s);
        dup2(pfd[1], 1);
        int nul = open("/dev/null", O_WRONLY);
        if (nul >= 0) dup2(nul, 2);
        execlp("curl", "curl", "-fsS", "--max-time", tmo, "--", url, (char *)NULL);
        _exit(127);
    }
    close(pfd[1]);
    int len = 0;
    ssize_t r;
    while (len < n - 1 && (r = read(pfd[0], buf + len, n - 1 - len)) > 0) len += (int)r;
    buf[len] = 0;
    char sink[256];
    while (read(pfd[0], sink, sizeof sink) > 0) { }   /* drain if the body is larger than buf */
    close(pfd[0]);
    int st = 0;
    while (waitpid(pid, &st, 0) < 0 && errno == EINTR) { }
    if (!WIFEXITED(st) || WEXITSTATUS(st) != 0) {
        int code = WIFEXITED(st) ? WEXITSTATUS(st) : -1;
        if (code == 28) snprintf(why, whyn, "HTTP fetch failed: timeout after %d s (%s)", timeout_s, url);
        else if (code == 7) snprintf(why, whyn, "HTTP fetch failed: cannot connect to %s", url);
        else if (code == 6) snprintf(why, whyn, "HTTP fetch failed: cannot resolve host of %s", url);
        else if (code == 22) snprintf(why, whyn, "HTTP fetch failed: HTTP error from %s", url);
        else snprintf(why, whyn, "HTTP fetch failed (curl exit %d) from %s", code, url);
        return -1;
    }
    return len;
}

/* "error" that is not null means the remote reports no valid reading. */
static int remote_error(const char *js) {
    const char *p = strstr(js, "\"error\"");
    if (!p) return 0;
    p += 7;
    while (*p == ' ' || *p == ':') p++;
    return strncmp(p, "null", 4) != 0;
}

//// acquire
int acquire(void) {
    char body[16384], why[400];
    double temp, hum;
    if (!wifi_mode) return ctx_error("DHT11 is not configured");
    if (http_fetch(body, sizeof body, why, sizeof why) < 0) return ctx_error("%s", why);
    if (remote_error(body)) return ctx_error("remote sensor reports an error (no valid reading)");
    if (json_number(body, temp_key, &temp) || json_number(body, hum_key, &hum))
        return ctx_error("no valid temp/hum in response");
    if (temp < -40 || temp > 85 || hum < 0 || hum > 100)
        return ctx_error("no valid temp/hum in response (out of range)");
    ctx_set("temp", rnd(temp, 1));
    ctx_set("hum", rnd(hum, 1));
    ctx_set_raw("%.120s", body);
    return SENSOR_OK;
}

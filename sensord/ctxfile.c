/* ctxfile.c — JSON writer for sensor_ctx files (no allocation, no libc JSON). */
#define _GNU_SOURCE
#include "ctxfile.h"
#include <stdio.h>
#include <string.h>
#include <math.h>
#include <unistd.h>
#include <fcntl.h>

void ctx_reset(ctx_doc *d) { d->n = 0; d->raw[0] = 0; d->error[0] = 0; d->status[0] = 0; }

int ctx_key_ok(const char *k) {
    size_t n = strlen(k);
    if (n == 0 || n > CTX_KEY_MAX || !(k[0] >= 'a' && k[0] <= 'z')) return 0;
    for (size_t i = 0; i < n; i++)
        if (!((k[i] >= 'a' && k[i] <= 'z') || (k[i] >= '0' && k[i] <= '9') || k[i] == '_')) return 0;
    return 1;
}

int ctx_put(ctx_doc *d, const char *key, double v) {
    if (!ctx_key_ok(key)) return -1;
    for (int i = 0; i < d->n; i++) if (!strcmp(d->keys[i], key)) { d->vals[i] = v; return 0; }
    if (d->n >= CTX_MAX_VALUES) return -1;
    snprintf(d->keys[d->n], sizeof d->keys[0], "%s", key);
    d->vals[d->n++] = v;
    return 0;
}

/* append helpers: return -1 once the buffer is full */
typedef struct { char *p; int n, len; } sb;
static int put(sb *b, const char *s, int k) {
    if (b->len + k >= b->n) return -1;
    memcpy(b->p + b->len, s, k); b->len += k; b->p[b->len] = 0; return 0;
}
static int puts_(sb *b, const char *s) { return put(b, s, (int)strlen(s)); }
static int putstr(sb *b, const char *s) {           /* JSON string with escapes */
    if (puts_(b, "\"")) return -1;
    for (const unsigned char *c = (const unsigned char *)s; *c; c++) {
        char e[8];
        if (*c == '"' || *c == '\\') { e[0] = '\\'; e[1] = *c; if (put(b, e, 2)) return -1; }
        else if (*c == '\n') { if (puts_(b, "\\n")) return -1; }
        else if (*c == '\t') { if (puts_(b, "\\t")) return -1; }
        else if (*c < 0x20) { snprintf(e, sizeof e, "\\u%04x", *c); if (puts_(b, e)) return -1; }
        else if (put(b, (const char *)c, 1)) return -1;
    }
    return puts_(b, "\"");
}
static int putnum(sb *b, double v) {
    char t[40];
    if (!isfinite(v)) return puts_(b, "null");
    snprintf(t, sizeof t, "%.10g", v);
    return puts_(b, t);
}

int ctx_json(const ctx_doc *d, char *out, int n) {
    sb b = {out, n, 0};
    char t[64];
    if (n > 0) out[0] = 0;
    if (puts_(&b, "{\"id\":") || putstr(&b, d->id)) return -1;
    snprintf(t, sizeof t, ",\"ts\":%.3f,\"seq\":%ld,\"status\":", d->ts, d->seq);
    if (puts_(&b, t) || putstr(&b, d->status[0] ? d->status : "ready")) return -1;
    if (puts_(&b, ",\"values\":{")) return -1;
    for (int i = 0; i < d->n; i++) {
        if ((i && puts_(&b, ",")) || putstr(&b, d->keys[i]) || puts_(&b, ":") || putnum(&b, d->vals[i])) return -1;
    }
    if (puts_(&b, "},\"raw\":") || putstr(&b, d->raw) || puts_(&b, ",\"error\":") || putstr(&b, d->error) || puts_(&b, "}\n"))
        return -1;
    return b.len;
}

int ctx_write(const char *dir, const ctx_doc *d) {
    char js[8192], tmp[512], dst[512];
    int len = ctx_json(d, js, sizeof js);
    if (len < 0) return -1;
    snprintf(dst, sizeof dst, "%s/%s.json", dir, d->id);
    snprintf(tmp, sizeof tmp, "%s/.%s.json.tmp.%d", dir, d->id, (int)getpid());
    int fd = open(tmp, O_WRONLY | O_CREAT | O_TRUNC | O_CLOEXEC, 0644);
    if (fd < 0) return -1;
    int off = 0;
    while (off < len) { ssize_t w = write(fd, js + off, len - off); if (w <= 0) { close(fd); unlink(tmp); return -1; } off += (int)w; }
    if (close(fd) != 0 || rename(tmp, dst) != 0) { unlink(tmp); return -1; }   /* readers see old or new, never half */
    return 0;
}

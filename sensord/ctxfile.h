/* ctxfile.h — one sensor's sensor_ctx document, written atomically. */
#ifndef CTXFILE_H
#define CTXFILE_H
#define CTX_MAX_VALUES 32
#define CTX_KEY_MAX 24
#define CTX_RAW_MAX 1024
#define CTX_ERR_MAX 300
typedef struct {
    char id[40];
    double ts;
    char status[16];                 /* ready | warming | error | starting */
    int n;
    char keys[CTX_MAX_VALUES][CTX_KEY_MAX + 1];
    double vals[CTX_MAX_VALUES];
    char raw[CTX_RAW_MAX + 1];
    char error[CTX_ERR_MAX + 1];
    long seq;
} ctx_doc;

void ctx_reset(ctx_doc *d);                       /* clears values/raw/error, keeps id + seq */
int  ctx_put(ctx_doc *d, const char *key, double v);   /* 0 ok, -1 bad key / full */
int  ctx_json(const ctx_doc *d, char *out, int n);     /* JSON text length, -1 if it does not fit */
int  ctx_write(const char *dir, const ctx_doc *d);     /* tmp + rename; 0 ok, -1 error */
int  ctx_key_ok(const char *key);
#endif

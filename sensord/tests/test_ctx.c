/* C unit tests: sensor_ctx writer (atomic rename, JSON escaping, limits). */
#define _GNU_SOURCE
#include "../ctxfile.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <math.h>
#include <dirent.h>
#include <unistd.h>
static int fails = 0, n = 0;
#define CHECK(c) do { n++; if (!(c)) { fails++; fprintf(stderr, "FAIL %s:%d: %s\n", __FILE__, __LINE__, #c); } } while (0)
static char *slurp(const char *p) { FILE *f = fopen(p, "r"); if (!f) return NULL; static char b[16384]; size_t k = fread(b, 1, sizeof b - 1, f); b[k] = 0; fclose(f); return b; }
int main(void) {
    char dir[] = "/tmp/ctxtestXXXXXX"; CHECK(mkdtemp(dir) != NULL);
    ctx_doc d; memset(&d, 0, sizeof d); strcpy(d.id, "bh1750");
    CHECK(ctx_key_ok("lux") && ctx_key_ok("t2_x") && !ctx_key_ok("Lux") && !ctx_key_ok("2x") && !ctx_key_ok("") && !ctx_key_ok("a-b"));
    CHECK(!ctx_key_ok("abcdefghijklmnopqrstuvwxy"));          /* 25 chars */
    CHECK(ctx_put(&d, "lux", 12.5) == 0 && ctx_put(&d, "lux", 13) == 0 && d.n == 1 && d.vals[0] == 13);
    CHECK(ctx_put(&d, "bad key", 1) == -1);
    CHECK(ctx_put(&d, "nan", NAN) == 0);
    snprintf(d.raw, sizeof d.raw, "a\"b\\c\nd\x01");
    d.ts = 1796500000.5; d.seq = 7; strcpy(d.status, "ready");
    CHECK(ctx_write(dir, &d) == 0);
    char p[300]; snprintf(p, sizeof p, "%s/bh1750.json", dir);
    char *js = slurp(p); CHECK(js != NULL);
    if (js) {
        CHECK(strstr(js, "\"id\":\"bh1750\"") && strstr(js, "\"ts\":1796500000.500") && strstr(js, "\"seq\":7"));
        CHECK(strstr(js, "\"values\":{\"lux\":13,\"nan\":null}") != NULL);
        CHECK(strstr(js, "\"raw\":\"a\\\"b\\\\c\\nd\\u0001\"") != NULL);
    }
    /* no temp file left behind (written as .<id>.json.tmp.<pid>, then renamed) */
    DIR *dd = opendir(dir); struct dirent *e; int files = 0, tmps = 0;
    while ((e = readdir(dd))) { if (e->d_name[0] == '.' && strstr(e->d_name, ".tmp.")) tmps++; else if (e->d_name[0] != '.') files++; }
    closedir(dd); CHECK(files == 1 && tmps == 0);
    /* rewrite replaces atomically; status default; error text */
    ctx_reset(&d); CHECK(d.n == 0 && d.raw[0] == 0); d.status[0] = 0; strcpy(d.error, "no ACK"); d.seq++;
    CHECK(ctx_write(dir, &d) == 0); js = slurp(p);
    CHECK(js && strstr(js, "\"status\":\"ready\"") && strstr(js, "\"error\":\"no ACK\"") && strstr(js, "\"values\":{}") && strstr(js, "\"seq\":8"));
    /* full buffer → -1, values limit */
    char small[20]; CHECK(ctx_json(&d, small, sizeof small) == -1);
    ctx_reset(&d); char k[8]; int ok = 0; for (int i = 0; i < CTX_MAX_VALUES + 3; i++) { snprintf(k, sizeof k, "v%d", i); ok += ctx_put(&d, k, i) == 0; }
    CHECK(ok == CTX_MAX_VALUES);
    /* unwritable dir → -1 */
    CHECK(ctx_write("/nonexistent_dir_t65u", &d) == -1);
    unlink(p); rmdir(dir);
    printf("test_ctx: %d checks, %d failed\n", n, fails);
    return fails ? 1 : 0;
}

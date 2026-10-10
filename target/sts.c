/*
 * sts.c - SOAR Test Shell core. No malloc, no float printf.
 *
 * Two front ends on the same UART, same tests:
 *   - Human  (Termite, PuTTY, CubeIDE terminal):  help | devices | run sensor.read
 *     -> readable output, PASS/FAIL judged on the board against `expect`.
 *   - Machine (soartest runner):  lines prefixed "sts "  -> @-tagged JSON.
 */
#include "sts.h"

#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

extern const sts_test_t __start_sts_tests[];
extern const sts_test_t __stop_sts_tests[];

#ifndef STS_MAX_VALS
#define STS_MAX_VALS 16
#endif

typedef struct {
    char        k[24];
    double      num;
    char        str[48];
    uint8_t     kind;       /* 0 int, 1 float, 2 string */
} sts_value_t;

struct sts_ctx {
    const sts_test_t *t;
    const void *dev;        /* current sts_sensor_t / sts_flash_t, or NULL */
    const char *dev_name;
    bool  human;
    int   argc;
    char *keys[STS_MAX_ARGS];
    char *vals[STS_MAX_ARGS];
    char  msg[64];
    char  defbuf[48];
    int   nvals;
    sts_value_t v[STS_MAX_VALS];
};

/* ======================================================================== */
/* Output helpers                                                           */
/* ======================================================================== */
static void out(const char *s) { sts_port_write(s, strlen(s)); }

static void outf(const char *fmt, ...)
{
    char b[STS_OUT_MAX];
    va_list ap; va_start(ap, fmt); vsnprintf(b, sizeof b, fmt, ap); va_end(ap);
    out(b);
}

static size_t json_str(char *buf, size_t cap, size_t pos, const char *s)
{
    if (pos < cap) buf[pos++] = '"';
    for (; s && *s && pos + 2 < cap; s++) {
        char c = *s;
        if (c == '"' || c == '\\') { buf[pos++] = '\\'; buf[pos++] = c; }
        else if ((unsigned char)c < 0x20) { buf[pos++] = ' '; }
        else buf[pos++] = c;
    }
    if (pos < cap) buf[pos++] = '"';
    if (pos < cap) buf[pos] = '\0'; else buf[cap - 1] = '\0';
    return pos;
}

static size_t cat(char *buf, size_t cap, size_t pos, const char *s)
{
    while (*s && pos + 1 < cap) buf[pos++] = *s++;
    buf[pos < cap ? pos : cap - 1] = '\0';
    return pos;
}

/* Float -> text without printf float support (newlib-nano safe). */
static void fmt_f(char *r, size_t n, double v)
{
    if (v != v) { snprintf(r, n, "nan"); return; }
    if (v > 2e9 || v < -2e9) { snprintf(r, n, v > 0 ? "1e99" : "-1e99"); return; }
    const char *sign = (v < 0) ? "-" : "";
    if (v < 0) v = -v;
    uint32_t ip = (uint32_t)v;
    uint32_t fp = (uint32_t)((v - (double)ip) * 10000.0 + 0.5);
    if (fp >= 10000) { ip++; fp -= 10000; }
    snprintf(r, n, "%s%lu.%04lu", sign, (unsigned long)ip, (unsigned long)fp);
}

/* ======================================================================== */
/* Args                                                                     */
/* ======================================================================== */
static const char *desc_default(sts_ctx_t *ctx, const char *key)
{
    const char *d = ctx->t->args;
    size_t klen = strlen(key);
    while (d && *d) {
        while (*d == ' ' || *d == ',') d++;
        if (strncmp(d, key, klen) == 0 && d[klen] == ':') {
            const char *eq = d + klen;
            while (*eq && *eq != '=' && *eq != ',') eq++;
            if (*eq != '=') break;
            eq++;
            size_t n = 0;
            while (eq[n] && eq[n] != ',' && n + 1 < sizeof ctx->defbuf) n++;
            memcpy(ctx->defbuf, eq, n);
            ctx->defbuf[n] = '\0';
            while (n && ctx->defbuf[n - 1] == ' ') ctx->defbuf[--n] = '\0';
            return ctx->defbuf;
        }
        while (*d && *d != ',') d++;
    }
    return NULL;
}

static const char *arg_raw(sts_ctx_t *ctx, const char *key)
{
    for (int i = 0; i < ctx->argc; i++)
        if (strcmp(ctx->keys[i], key) == 0) return ctx->vals[i];
    return desc_default(ctx, key);
}

uint32_t sts_arg_u32(sts_ctx_t *ctx, const char *key)
{
    const char *v = arg_raw(ctx, key);
    return v ? (uint32_t)strtoul(v, NULL, 0) : 0u;
}

int32_t sts_arg_i32(sts_ctx_t *ctx, const char *key)
{
    const char *v = arg_raw(ctx, key);
    return v ? (int32_t)strtol(v, NULL, 0) : 0;
}

bool sts_arg_given(sts_ctx_t *ctx, const char *key)
{
    const char *v = arg_raw(ctx, key);
    return v && *v && strcmp(v, "auto") != 0;
}

const sts_sensor_t *sts_sensor(sts_ctx_t *ctx)
{
    return ctx->t->devclass == STS_DEV_SENSOR ? (const sts_sensor_t *)ctx->dev : NULL;
}

const sts_flash_t *sts_flash(sts_ctx_t *ctx)
{
    return ctx->t->devclass == STS_DEV_FLASH ? (const sts_flash_t *)ctx->dev : NULL;
}

const char *sts_arg_str(sts_ctx_t *ctx, const char *key)
{
    const char *v = arg_raw(ctx, key);
    return v ? v : "";
}

static int hexnib(char c)
{
    if (c >= '0' && c <= '9') return c - '0';
    if (c >= 'a' && c <= 'f') return c - 'a' + 10;
    if (c >= 'A' && c <= 'F') return c - 'A' + 10;
    return -1;
}

size_t sts_arg_hex(sts_ctx_t *ctx, const char *key, uint8_t *o, size_t max)
{
    const char *s = sts_arg_str(ctx, key);
    if (s[0] == '0' && (s[1] == 'x' || s[1] == 'X')) s += 2;
    size_t n = 0;
    while (s[0] && s[1] && n < max) {
        int hi = hexnib(s[0]), lo = hexnib(s[1]);
        if (hi < 0 || lo < 0) break;
        o[n++] = (uint8_t)((hi << 4) | lo);
        s += 2;
    }
    return n;
}

/* ======================================================================== */
/* Values: stored for the on-board check, streamed in machine mode          */
/* ======================================================================== */
static sts_value_t *store(sts_ctx_t *ctx, const char *k, uint8_t kind)
{
    for (int i = 0; i < ctx->nvals; i++)
        if (strcmp(ctx->v[i].k, k) == 0) { ctx->v[i].kind = kind; return &ctx->v[i]; }
    if (ctx->nvals >= STS_MAX_VALS) return NULL;
    sts_value_t *v = &ctx->v[ctx->nvals++];
    memset(v, 0, sizeof *v);
    strncpy(v->k, k, sizeof v->k - 1);
    v->kind = kind;
    return v;
}

static void emit_val_raw(sts_ctx_t *ctx, const char *key, const char *raw)
{
    if (ctx->human) return;               /* human mode prints after the run */
    char b[STS_OUT_MAX];
    size_t p = cat(b, sizeof b, 0, "@V {\"k\":");
    p = json_str(b, sizeof b, p, key);
    p = cat(b, sizeof b, p, ",\"v\":");
    p = cat(b, sizeof b, p, raw);
    cat(b, sizeof b, p, "}\r\n");
    out(b);
}

void sts_val_i32(sts_ctx_t *ctx, const char *k, int32_t v)
{
    sts_value_t *s = store(ctx, k, 0); if (s) s->num = v;
    char r[16]; snprintf(r, sizeof r, "%ld", (long)v); emit_val_raw(ctx, k, r);
}

void sts_val_u32(sts_ctx_t *ctx, const char *k, uint32_t v)
{
    sts_value_t *s = store(ctx, k, 0); if (s) s->num = v;
    char r[16]; snprintf(r, sizeof r, "%lu", (unsigned long)v); emit_val_raw(ctx, k, r);
}

void sts_val_f32(sts_ctx_t *ctx, const char *k, float v)
{
    sts_value_t *s = store(ctx, k, 1); if (s) s->num = v;
    char r[32];
    fmt_f(r, sizeof r, v);
    emit_val_raw(ctx, k, (v != v) ? "null" : r);
}

void sts_val_str(sts_ctx_t *ctx, const char *k, const char *str)
{
    sts_value_t *s = store(ctx, k, 2);
    if (s) { strncpy(s->str, str, sizeof s->str - 1); s->str[sizeof s->str - 1] = '\0'; }
    char r[STS_OUT_MAX / 2]; json_str(r, sizeof r, 0, str); emit_val_raw(ctx, k, r);
}

void sts_val_hex(sts_ctx_t *ctx, const char *k, const uint8_t *b, size_t n)
{
    static const char H[] = "0123456789abcdef";
    char r[STS_OUT_MAX / 2];
    size_t p = 0;
    r[p++] = '"';
    for (size_t i = 0; i < n && p + 3 < sizeof r; i++) { r[p++] = H[b[i] >> 4]; r[p++] = H[b[i] & 0xF]; }
    r[p++] = '"'; r[p] = '\0';
    sts_value_t *s = store(ctx, k, 2);
    if (s) {
        size_t m = p - 2 < sizeof s->str - 1 ? p - 2 : sizeof s->str - 1;
        memcpy(s->str, r + 1, m); s->str[m] = '\0';
    }
    emit_val_raw(ctx, k, r);
}

void sts_log(sts_ctx_t *ctx, const char *fmt, ...)
{
    char m[STS_OUT_MAX / 2], b[STS_OUT_MAX];
    va_list ap; va_start(ap, fmt); vsnprintf(m, sizeof m, fmt, ap); va_end(ap);
    if (ctx->human) { outf("  | %s\r\n", m); return; }
    size_t p = cat(b, sizeof b, 0, "@L {\"m\":");
    p = json_str(b, sizeof b, p, m);
    cat(b, sizeof b, p, "}\r\n");
    out(b);
}

void sts_set_msg(sts_ctx_t *ctx, const char *msg)
{
    strncpy(ctx->msg, msg ? msg : "", sizeof ctx->msg - 1);
    ctx->msg[sizeof ctx->msg - 1] = '\0';
}

/* ======================================================================== */
/* On-board expectation check (human mode). Same syntax as the host:        */
/*   key==v  != < <= > >=   key in [lo,hi]   key in {a,b}   key~text        */
/* `~` on the board: ".+" = non-empty, otherwise substring match.           */
/* ======================================================================== */
static double num(const char *s, char **end)
{
    while (*s == ' ') s++;
    if (s[0] == '0' && (s[1] == 'x' || s[1] == 'X')) return (double)strtoul(s, end, 16);
    return strtod(s, end);
}

static const sts_value_t *find_val(sts_ctx_t *ctx, const char *k, size_t klen)
{
    for (int i = 0; i < ctx->nvals; i++)
        if (strlen(ctx->v[i].k) == klen && strncmp(ctx->v[i].k, k, klen) == 0) return &ctx->v[i];
    return NULL;
}

/* Checks one clause [c, e). Returns true if OK; on failure writes reason. */
static bool check_clause(sts_ctx_t *ctx, const char *c, const char *e, const char **key, size_t *klen,
                         char *why, size_t wn)
{
    char cl[96];
    while (c < e && *c == ' ') c++;
    size_t n = (size_t)(e - c) < sizeof cl - 1 ? (size_t)(e - c) : sizeof cl - 1;
    memcpy(cl, c, n); cl[n] = '\0';
    while (n && cl[n - 1] == ' ') cl[--n] = '\0';
    if (!n) return true;

    size_t k = 0;
    while (cl[k] && (cl[k] == '_' || cl[k] == '.' || (cl[k] >= 'a' && cl[k] <= 'z') ||
                     (cl[k] >= 'A' && cl[k] <= 'Z') || (cl[k] >= '0' && cl[k] <= '9'))) k++;
    *key = c; *klen = k;
    char *op = cl + k;
    while (*op == ' ') op++;

    if (strncmp(cl, "status", k) == 0 && k == 6) return true;   /* handled by caller */
    const sts_value_t *v = find_val(ctx, cl, k);
    if (!v) { snprintf(why, wn, "not reported"); return false; }

    if (strncmp(op, "in", 2) == 0) {
        char *p = op + 2;
        while (*p == ' ') p++;
        if (*p == '[') {
            char *q; double lo = num(p + 1, &q); while (*q == ' ' || *q == ',') q++;
            double hi = num(q, &q);
            if (v->kind != 2 && v->num >= lo && v->num <= hi) return true;
        } else if (*p == '{') {
            char *q = p + 1;
            while (*q && *q != '}') {
                char *before = q;
                double a = num(q, &q);
                if (q == before) break;                    /* not a number */
                if (v->kind != 2 && v->num == a) return true;
                while (*q == ' ' || *q == ',') q++;
                if (*q && *q != '}' && (*q < '0' || *q > '9') && *q != '-') break;
            }
        }
        snprintf(why, wn, "expected %.28s", op);
        return false;
    }
    if (*op == '~') {
        const char *pat = op + 1;
        bool ok = (strcmp(pat, ".+") == 0 || strcmp(pat, ".*") == 0)
                      ? (pat[1] == '*' || v->str[0] != '\0')
                      : strstr(v->str, pat) != NULL;
        if (!ok) snprintf(why, wn, "expected ~%.27s", pat);
        return ok;
    }

    int o; size_t ol;
    if      (!strncmp(op, "==", 2)) { o = 0; ol = 2; }
    else if (!strncmp(op, "!=", 2)) { o = 1; ol = 2; }
    else if (!strncmp(op, "<=", 2)) { o = 2; ol = 2; }
    else if (!strncmp(op, ">=", 2)) { o = 3; ol = 2; }
    else if (*op == '<')            { o = 4; ol = 1; }
    else if (*op == '>')            { o = 5; ol = 1; }
    else { snprintf(why, wn, "bad clause %.24s", cl); return false; }

    const char *rhs = op + ol;
    while (*rhs == ' ') rhs++;
    bool ok;
    if (v->kind == 2) {
        int cmp = strcmp(v->str, rhs);
        ok = (o == 0) ? cmp == 0 : (o == 1) ? cmp != 0 : false;
    } else {
        double r = num(rhs, NULL), x = v->num;
        ok = (o == 0) ? x == r : (o == 1) ? x != r : (o == 2) ? x <= r :
             (o == 3) ? x >= r : (o == 4) ? x <  r : x > r;
    }
    if (!ok) snprintf(why, wn, "expected %.28s", op);
    return ok;
}

/* ======================================================================== */
/* Test + device tables                                                     */
/* ======================================================================== */
static size_t test_count(void) { return (size_t)(__stop_sts_tests - __start_sts_tests); }

static const sts_test_t *find_test(const char *name)
{
    for (const sts_test_t *t = __start_sts_tests; t < __stop_sts_tests; t++)
        if (strcmp(t->name, name) == 0) return t;
    return NULL;
}

static const char *class_name(uint32_t c)
{
    return c == STS_DEV_SENSOR ? "sensor" : c == STS_DEV_FLASH ? "flash" : "";
}

static size_t dev_count(uint32_t c)
{
    return c == STS_DEV_SENSOR ? sts_sensor_count : c == STS_DEV_FLASH ? sts_flash_count : 0;
}

static const void *dev_at(uint32_t c, size_t i)
{
    if (c == STS_DEV_SENSOR) return &sts_sensors[i];
    if (c == STS_DEV_FLASH)  return &sts_flashes[i];
    return NULL;
}

static const char *dev_name(uint32_t c, size_t i)
{
    return c == STS_DEV_SENSOR ? sts_sensors[i].name : c == STS_DEV_FLASH ? sts_flashes[i].name : "";
}

static const char *dev_part(uint32_t c, size_t i)
{
    const char *p = c == STS_DEV_SENSOR ? sts_sensors[i].part : c == STS_DEV_FLASH ? sts_flashes[i].part : "";
    return p ? p : "";
}

static int find_dev(uint32_t c, const char *name)
{
    for (size_t i = 0; i < dev_count(c); i++)
        if (strcmp(dev_name(c, i), name) == 0) return (int)i;
    return -1;
}

/* Device-specific expectation (sensor.read checks the sensor's `expect`). */
static const char *dev_expect(const sts_test_t *t, size_t i)
{
    if (!(t->flags & STS_F_DEV_EXPECT) || t->devclass != STS_DEV_SENSOR) return "";
    return sts_sensors[i].expect ? sts_sensors[i].expect : "";
}

/* "baro" matches "baro.*"; "all" matches everything. */
static bool in_group(const sts_test_t *t, const char *g)
{
    if (strcmp(g, "all") == 0) return true;
    size_t n = strlen(g);
    return strncmp(t->name, g, n) == 0 && t->name[n] == '.';
}

static const char *status_str(sts_status_t s)
{
    switch (s) {
    case STS_PASS: return "PASS";
    case STS_FAIL: return "FAIL";
    case STS_SKIP: return "SKIP";
    default:       return "ERROR";
    }
}

static char *next_tok(char **cursor)
{
    char *s = *cursor;
    while (*s == ' ') s++;
    if (!*s) { *cursor = s; return NULL; }
    char *e = s;
    while (*e && *e != ' ') e++;
    if (*e) *e++ = '\0';
    *cursor = e;
    return s;
}

/* ======================================================================== */
/* Running one test (on one device)                                         */
/* ======================================================================== */
static sts_ctx_t s_ctx;   /* static: keeps the value table off the task stack */

static void print_value(const sts_value_t *v, const char *why)
{
    char r[56];
    if (v->kind == 2)      snprintf(r, sizeof r, "\"%s\"", v->str);
    else if (v->kind == 1) fmt_f(r, sizeof r, v->num);
    else if (v->num >= 0 && v->num > 9)
        snprintf(r, sizeof r, "%lu (0x%lX)", (unsigned long)v->num, (unsigned long)v->num);
    else snprintf(r, sizeof r, "%ld", (long)v->num);
    if (why && *why) outf("    %-14s = %-22s  x %s\r\n", v->k, r, why);
    else             outf("    %-14s = %s\r\n", v->k, r);
}

/* Evaluate every clause of `expr`; record reasons per value. */
static bool judge(sts_ctx_t *ctx, const char *expr, char why[][40], char *missing, size_t mn)
{
    bool ok = true;
    const char *c = expr;
    while (c && *c) {
        const char *e = strchr(c, ';');
        if (!e) e = c + strlen(c);
        const char *key = NULL; size_t klen = 0; char w[40] = "";
        if (!check_clause(ctx, c, e, &key, &klen, w, sizeof w)) {
            ok = false;
            const sts_value_t *v = key ? find_val(ctx, key, klen) : NULL;
            if (v) strncpy(why[v - ctx->v], w, 39);
            else {
                size_t m = strlen(missing);
                snprintf(missing + m, mn - m, "%s%.*s", m ? ", " : "", (int)klen, key ? key : "?");
            }
        }
        c = *e ? e + 1 : e;
    }
    return ok;
}

static sts_status_t run_one(const sts_test_t *t, int dev, char **keys, char **vals, int argc, bool human)
{
    sts_ctx_t *ctx = &s_ctx;
    memset(ctx, 0, sizeof *ctx);
    ctx->t = t; ctx->human = human; ctx->argc = argc;
    if (dev >= 0) { ctx->dev = dev_at(t->devclass, (size_t)dev); ctx->dev_name = dev_name(t->devclass, (size_t)dev); }
    for (int i = 0; i < argc; i++) { ctx->keys[i] = keys[i]; ctx->vals[i] = vals[i]; }

    uint32_t t0 = sts_port_millis();
    sts_status_t st = t->fn(ctx);
    uint32_t ms = sts_port_millis() - t0;

    if (!human) {
        char b[STS_OUT_MAX];
        size_t p = cat(b, sizeof b, 0, "@R {\"name\":");
        p = json_str(b, sizeof b, p, t->name);
        p = cat(b, sizeof b, p, ",\"dev\":");
        p = json_str(b, sizeof b, p, ctx->dev_name ? ctx->dev_name : "");
        char mid[48];
        snprintf(mid, sizeof mid, ",\"status\":\"%s\",\"ms\":%lu,\"msg\":", status_str(st), (unsigned long)ms);
        p = cat(b, sizeof b, p, mid);
        p = json_str(b, sizeof b, p, ctx->msg);
        cat(b, sizeof b, p, "}\r\n");
        out(b);
        return st;
    }

    /* Human: judge on the board, then print a readable report. */
    char why[STS_MAX_VALS][40];
    char missing[96] = "";
    memset(why, 0, sizeof why);
    if (st == STS_PASS) {
        bool ok = judge(ctx, t->expect, why, missing, sizeof missing);
        if (dev >= 0) ok = judge(ctx, dev_expect(t, (size_t)dev), why, missing, sizeof missing) && ok;
        if (!ok) st = STS_FAIL;
    }

    char title[48];
    if (ctx->dev_name) snprintf(title, sizeof title, "%s[%s]", t->name, ctx->dev_name);
    else               snprintf(title, sizeof title, "%s", t->name);
    size_t nl = strlen(title);
    char dots[32];
    size_t nd = nl < 26 ? 28 - nl : 2;
    memset(dots, '.', nd); dots[nd] = '\0';
    outf("%s %s %-5s (%lu ms)%s%s\r\n", title, dots, status_str(st), (unsigned long)ms,
         ctx->msg[0] ? "  " : "", ctx->msg);
    for (int i = 0; i < ctx->nvals; i++) print_value(&ctx->v[i], why[i]);
    if (missing[0]) outf("    x not reported: %s\r\n", missing);
    return st;
}

/* ======================================================================== */
/* Machine commands ("sts ..." prefix, used by the soartest runner)         */
/* ======================================================================== */
static void m_hello(void)
{
    outf("@H {\"proto\":%d,\"fw\":\"%s\",\"board\":\"%s\",\"n\":%u}\r\n",
         STS_PROTO_VERSION, STS_FW_VERSION, STS_BOARD, (unsigned)test_count());
}

static void m_list(void)
{
    char b[STS_OUT_MAX * 2];
    for (const sts_test_t *t = __start_sts_tests; t < __stop_sts_tests; t++) {
        size_t p = cat(b, sizeof b, 0, "@T {\"name\":");
        p = json_str(b, sizeof b, p, t->name);
        p = cat(b, sizeof b, p, ",\"args\":");   p = json_str(b, sizeof b, p, t->args);
        p = cat(b, sizeof b, p, ",\"expect\":"); p = json_str(b, sizeof b, p, t->expect);
        p = cat(b, sizeof b, p, ",\"help\":");   p = json_str(b, sizeof b, p, t->help);
        p = cat(b, sizeof b, p, ",\"class\":");  p = json_str(b, sizeof b, p, class_name(t->devclass));
        char tail[48];
        snprintf(tail, sizeof tail, ",\"timeout\":%lu,\"flags\":%lu}\r\n",
                 (unsigned long)t->timeout_ms, (unsigned long)t->flags);
        cat(b, sizeof b, p, tail);
        out(b);
    }
    unsigned nd = 0;
    for (uint32_t c = STS_DEV_SENSOR; c <= STS_DEV_FLASH; c++) {
        for (size_t i = 0; i < dev_count(c); i++, nd++) {
            size_t p = cat(b, sizeof b, 0, "@D {\"class\":");
            p = json_str(b, sizeof b, p, class_name(c));
            p = cat(b, sizeof b, p, ",\"name\":");   p = json_str(b, sizeof b, p, dev_name(c, i));
            p = cat(b, sizeof b, p, ",\"part\":");   p = json_str(b, sizeof b, p, dev_part(c, i));
            p = cat(b, sizeof b, p, ",\"expect\":");
            p = json_str(b, sizeof b, p, c == STS_DEV_SENSOR && sts_sensors[i].expect ? sts_sensors[i].expect : "");
            cat(b, sizeof b, p, "}\r\n");
            out(b);
        }
    }
    outf("@E {\"n\":%u,\"nd\":%u}\r\n", (unsigned)test_count(), nd);
}

static void m_error(const char *name, const char *msg)
{
    char b[STS_OUT_MAX];
    size_t p = cat(b, sizeof b, 0, "@R {\"name\":");
    p = json_str(b, sizeof b, p, name);
    p = cat(b, sizeof b, p, ",\"status\":\"ERROR\",\"ms\":0,\"msg\":");
    p = json_str(b, sizeof b, p, msg);
    cat(b, sizeof b, p, "}\r\n");
    out(b);
}

/* ======================================================================== */
/* Human commands (Termite / PuTTY)                                         */
/* ======================================================================== */
static void flags_str(uint32_t f, char *b, size_t n)
{
    b[0] = '\0';
    if (f & STS_F_DESTRUCTIVE) strncat(b, " [destructive]", n - strlen(b) - 1);
    if (f & STS_F_SLOW)        strncat(b, " [slow]", n - strlen(b) - 1);
    if (f & STS_F_MANUAL)      strncat(b, " [manual]", n - strlen(b) - 1);
    if (f & STS_F_HOST)        strncat(b, " [needs host]", n - strlen(b) - 1);
}

static void h_help(void)
{
    out("\r\nSOAR test shell\r\n"
        "  list [suite]             show tests              e.g. list sensor\r\n"
        "  devices                  show sensors and flash chips on this board\r\n"
        "  help <test>              inputs, defaults, expected outputs\r\n"
        "  run <test> [k=v ...]     run on every device     e.g. run sensor.read\r\n"
        "  run <test> dev=<name>    run on one device       e.g. run sensor.read dev=imu\r\n"
        "  <device>.<test>          shortcut                e.g. imu.read  baro.whoami  nor.id\r\n"
        "  run <device>             every test on a device  e.g. run baro\r\n"
        "  run <suite> | run all    a group; destructive/slow/manual tests\r\n"
        "                           are skipped unless you add force=1\r\n\r\n");
}

static void dev_list_line(uint32_t c)
{
    for (size_t i = 0; i < dev_count(c); i++) outf("%s%s", i ? " " : "", dev_name(c, i));
}

static void h_list(const char *suite)
{
    char fl[64];
    unsigned n = 0;
    for (const sts_test_t *t = __start_sts_tests; t < __stop_sts_tests; t++) {
        if (suite && !in_group(t, suite)) continue;
        flags_str(t->flags, fl, sizeof fl);
        outf("  %-16s %s%s\r\n", t->name, t->help, fl);
        if (t->devclass) { out("                   on: "); dev_list_line(t->devclass); out("\r\n"); }
        n++;
    }
    outf("  (%u tests)  'help <test>' for details, 'devices' for the hardware\r\n", n);
}

static void h_devices(void)
{
    out("sensors:\r\n");
    for (size_t i = 0; i < sts_sensor_count; i++) {
        const sts_sensor_t *s = &sts_sensors[i];
        outf("  %-8s %-12s id 0x%02X @ reg 0x%02X   channels: %s\r\n", s->name, s->part ? s->part : "",
             s->id_value, s->id_reg, s->channels ? s->channels : "-");
        if (s->expect && *s->expect) outf("           expect: %s\r\n", s->expect);
    }
    out("flash:\r\n");
    for (size_t i = 0; i < sts_flash_count; i++) {
        const sts_flash_t *f = &sts_flashes[i];
        outf("  %-8s %-12s jedec 0x%06lX   sector %lu B   scratch @ 0x%06lX\r\n", f->name,
             f->part ? f->part : "", (unsigned long)f->jedec, (unsigned long)f->sector,
             (unsigned long)f->test_addr);
    }
}

static void h_detail(const sts_test_t *t)
{
    char fl[64];
    flags_str(t->flags, fl, sizeof fl);
    outf("%s - %s%s\r\n", t->name, t->help, fl);
    outf("  inputs : %s\r\n", (t->args && *t->args) ? t->args : "(none)");
    outf("  expect : %s\r\n", (t->expect && *t->expect) ? t->expect : "(none)");
    if (t->devclass) {
        out("  devices: "); dev_list_line(t->devclass); out("   (dev=<name> picks one)\r\n");
        if (t->flags & STS_F_DEV_EXPECT)
            for (size_t i = 0; i < dev_count(t->devclass); i++)
                outf("    %-8s also expects: %s\r\n", dev_name(t->devclass, i),
                     *dev_expect(t, i) ? dev_expect(t, i) : "(nothing)");
    }
    outf("  timeout: %lu ms\r\n", (unsigned long)t->timeout_ms);
    outf("  e.g.   : run %s%s\r\n", t->name, t->devclass ? " dev=..." : "");
}

typedef struct { unsigned pass, fail, skip, gated; } tally_t;

static void tally(tally_t *y, sts_status_t st)
{
    if (st == STS_PASS) y->pass++; else if (st == STS_SKIP) y->skip++; else y->fail++;
}

/* Run t on device `only` (-1 = every device of its class). */
static void run_on_devices(const sts_test_t *t, int only, char **k, char **v, int argc, bool human, tally_t *y)
{
    if (!t->devclass) { tally(y, run_one(t, -1, k, v, argc, human)); return; }
    if (dev_count(t->devclass) == 0) {
        if (human) outf("%s: no %s devices in this firmware (STS_%s table)\r\n", t->name,
                        class_name(t->devclass), t->devclass == STS_DEV_SENSOR ? "SENSORS" : "FLASHES");
        y->skip++;
        return;
    }
    for (size_t i = 0; i < dev_count(t->devclass); i++)
        if (only < 0 || (size_t)only == i) tally(y, run_one(t, (int)i, k, v, argc, human));
}

/* "imu.read" -> test "sensor.read", device "imu" (any class).
 * Returns the test, and writes the device name into *dev. */
static char s_alias_dev[24];
static const sts_test_t *find_alias(const char *name, const char **dev)
{
    const char *dot = strchr(name, '.');
    if (!dot || (size_t)(dot - name) >= sizeof s_alias_dev) return NULL;
    memcpy(s_alias_dev, name, (size_t)(dot - name));
    s_alias_dev[dot - name] = '\0';
    for (uint32_t c = STS_DEV_SENSOR; c <= STS_DEV_FLASH; c++) {
        if (find_dev(c, s_alias_dev) < 0) continue;
        char full[48];
        snprintf(full, sizeof full, "%s%s", class_name(c), dot);   /* sensor + .read */
        const sts_test_t *t = find_test(full);
        if (t && t->devclass == c) { *dev = s_alias_dev; return t; }
    }
    return NULL;
}

static void h_run(char *rest, bool human)
{
    char *cur = rest;
    char *target = next_tok(&cur);
    if (!target) { if (human) out("usage: run <test|device|suite|all> [k=v ...]\r\n"); else m_error("", "missing test name"); return; }

    char *keys[STS_MAX_ARGS], *vals[STS_MAX_ARGS];
    int argc = 0;
    bool force = false;
    const char *dev = NULL;
    for (char *tok; (tok = next_tok(&cur)) != NULL;) {
        char *eq = strchr(tok, '=');
        if (!eq) continue;
        *eq = '\0';
        if (strcmp(tok, "force") == 0) { force = eq[1] == '1'; continue; }
        if (strcmp(tok, "dev") == 0)   { dev = eq + 1; continue; }
        if (argc < STS_MAX_ARGS) { keys[argc] = tok; vals[argc] = eq + 1; argc++; }
    }

    tally_t y = {0, 0, 0, 0};
    const sts_test_t *one = find_test(target);
    if (!one) {                                   /* imu.read, nor.write ... */
        const char *adev = NULL;
        one = find_alias(target, &adev);
        if (one && !dev) dev = adev;
    }
    if (one) {
        int di = -1;
        if (one->devclass && dev) {
            di = find_dev(one->devclass, dev);
            if (di < 0) {
                if (human) { outf("no %s called '%s'. Try: ", class_name(one->devclass), dev); dev_list_line(one->devclass); out("\r\n"); }
                else m_error(one->name, "unknown dev");
                return;
            }
        } else if (one->devclass && !human) {
            m_error(one->name, "dev= required");
            return;
        }
        run_on_devices(one, di, keys, vals, argc, human, &y);
        if (human && (y.pass + y.fail + y.skip) > 1)
            outf("---- %u passed, %u failed, %u skipped ----\r\n", y.pass, y.fail, y.skip);
        return;
    }
    if (!human) { m_error(target, "unknown test"); return; }

    const uint32_t gate = STS_F_DESTRUCTIVE | STS_F_SLOW | STS_F_MANUAL | STS_F_HOST;
    bool any = false;
    for (uint32_t c = STS_DEV_SENSOR; c <= STS_DEV_FLASH; c++) {      /* "run baro" */
        int di = find_dev(c, target);
        if (di < 0) continue;
        any = true;
        for (const sts_test_t *t = __start_sts_tests; t < __stop_sts_tests; t++) {
            if (t->devclass != c) continue;
            if ((t->flags & gate) && !force) { y.gated++; continue; }
            run_on_devices(t, di, keys, vals, argc, true, &y);
        }
    }
    if (!any) {                                                        /* "run sensor", "run all" */
        for (const sts_test_t *t = __start_sts_tests; t < __stop_sts_tests; t++) {
            if (!in_group(t, target)) continue;
            any = true;
            if ((t->flags & gate) && !force) { y.gated++; continue; }
            run_on_devices(t, -1, keys, vals, argc, true, &y);
        }
    }
    if (!any) { outf("nothing called '%s' - try 'list' or 'devices'\r\n", target); return; }
    outf("---- %u passed, %u failed, %u skipped, %u gated (force=1 to include) ----\r\n",
         y.pass, y.fail, y.skip, y.gated);
}

/* ======================================================================== */
/* Dispatcher                                                               */
/* ======================================================================== */
static bool dispatch(char *line, bool claim_unknown);

void sts_handle_line(char *line) { (void)dispatch(line, true); }

/* For boards that already own the debug UART (e.g. PlumbingBayBoard's
 * DebugTask): call this first and fall through to your own handler when it
 * returns false. It claims "sts ..." lines and the human shell verbs
 * (help, list, devices, run, or a test name) and leaves everything else. */
bool sts_try_handle_line(char *line) { return dispatch(line, false); }

static bool dispatch(char *line, bool claim_unknown)
{
    size_t n = strlen(line);
    while (n && (line[n - 1] == '\r' || line[n - 1] == '\n' || line[n - 1] == ' ')) line[--n] = '\0';
    while (*line == ' ') line++;
    if (!*line) return false;

    bool human = strncmp(line, "sts ", 4) != 0;
    char *cmd = human ? line : line + 4;

    if (!human) {
        if (strcmp(cmd, "hello") == 0)         m_hello();
        else if (strcmp(cmd, "list") == 0)     m_list();
        else if (strncmp(cmd, "run ", 4) == 0) h_run(cmd + 4, false);
        else m_error("", "unknown command");
        return true;
    }

    /* split "verb rest..." without mangling rest */
    char *verb = cmd, *rest = cmd;
    while (*rest && *rest != ' ') rest++;
    if (*rest) *rest++ = '\0';
    while (*rest == ' ') rest++;
    char first[48] = "";
    size_t fl = 0;
    while (rest[fl] && rest[fl] != ' ' && fl + 1 < sizeof first) { first[fl] = rest[fl]; fl++; }
    first[fl] = '\0';

    bool known = !strcmp(verb, "help") || !strcmp(verb, "?") || !strcmp(verb, "list") ||
                 !strcmp(verb, "ls") || !strcmp(verb, "devices") || !strcmp(verb, "dev") ||
                 !strcmp(verb, "run") || find_test(verb) != NULL || find_alias(verb, &(const char *){0}) != NULL;
    if (!known && !claim_unknown) {
        if (*rest) verb[strlen(verb)] = ' ';          /* hand the line back untouched */
        return false;
    }

    if (!strcmp(verb, "help") || !strcmp(verb, "?")) {
        const sts_test_t *t = fl ? find_test(first) : NULL;
        if (!t && fl) t = find_alias(first, &(const char *){0});
        if (t) h_detail(t); else h_help();
    } else if (!strcmp(verb, "list") || !strcmp(verb, "ls")) {
        h_list(fl ? first : NULL);
    } else if (!strcmp(verb, "devices") || !strcmp(verb, "dev")) {
        h_devices();
    } else if (!strcmp(verb, "run")) {
        if (fl) h_run(rest, true);
        else out("usage: run <test|device|suite|all> [k=v ...]\r\n");
    } else if (find_test(verb) || find_alias(verb, &(const char *){0})) {   /* type a test or imu.read */
        if (*rest) verb[strlen(verb)] = ' ';
        h_run(verb, true);
    } else {
        outf("unknown command '%s' - type 'help'\r\n", verb);
    }
    return true;
}

/* ======================================================================== */
/* ISR-safe line assembly: ISR writes, task consumes.                       */
/* ======================================================================== */
static char              s_rx[STS_LINE_MAX];
static char              s_line[STS_LINE_MAX];
static volatile uint16_t s_rx_len;
static volatile bool     s_ready;

void sts_rx_char(char c)
{
    if (s_ready) return;                       /* previous line not consumed yet */
    if (c == '\b' || c == 0x7F) {              /* backspace (PuTTY / char-mode terminals) */
        if (s_rx_len) s_rx_len--;
        return;
    }
    if (c == '\n' || c == '\r') {              /* Termite sends CR, CR+LF or LF */
        if (s_rx_len == 0) return;
        memcpy(s_line, s_rx, s_rx_len);
        s_line[s_rx_len] = '\0';
        s_rx_len = 0;
        s_ready = true;
        return;
    }
    if (s_rx_len + 1 < STS_LINE_MAX) s_rx[s_rx_len++] = c;
}

void sts_poll(void)
{
    if (!s_ready) return;
    sts_handle_line(s_line);
    s_ready = false;
}

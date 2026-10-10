/*
 * sts.h - SOAR Test Shell (on-target half of soar-test)
 *
 * Two kinds of tests, both self-describing (inputs, expected outputs, flags)
 * so the host discovers them with `sts list` and nothing is hard-coded there:
 *
 *  1. Generic tests that run once per device in your tables:
 *       STS_SENSORS(...)  -> sensor.whoami / read / reg / write
 *       STS_FLASHES(...)  -> flash.id / read / erase / write / rw / speed
 *     Adding a chip = adding a table row. See examples/.../sts_board.c.
 *
 *  2. One-off tests for everything else:
 *       STS_TEST(pyro_cont, "pyro.continuity", "channel:u32=0",
 *                "ohms in [0.5,5.0]", 200, STS_F_MANUAL, "E-match continuity")
 *       { ... sts_val_f32(ctx, "ohms", r); return STS_PASS; }
 *
 * Wire protocol: see README "STS wire protocol". Lines starting "sts " get
 * @-tagged JSON (for the runner); anything else gets readable text (Termite).
 */
#ifndef STS_H
#define STS_H

#include <stdint.h>
#include <stddef.h>
#include <stdbool.h>

#ifdef __cplusplus
extern "C" {
#endif

#define STS_PROTO_VERSION 1

#ifndef STS_LINE_MAX
#define STS_LINE_MAX 256          /* max command line length              */
#endif
#ifndef STS_MAX_ARGS
#define STS_MAX_ARGS 12           /* max key=value pairs per run command  */
#endif
#ifndef STS_OUT_MAX
#define STS_OUT_MAX 256           /* scratch buffer for one output line   */
#endif
#ifndef STS_FW_VERSION
#define STS_FW_VERSION "dev"
#endif
#ifndef STS_BOARD
#define STS_BOARD "soar"
#endif

typedef enum { STS_PASS = 0, STS_FAIL, STS_SKIP, STS_ERROR } sts_status_t;

/* Flags — the host uses these to gate what runs (see soartest.yaml). */
enum {
    STS_F_DESTRUCTIVE = 1u << 0,  /* erases/writes persistent storage        */
    STS_F_SLOW        = 1u << 1,  /* > a few seconds                          */
    STS_F_MANUAL      = 1u << 2,  /* needs a jumper/human (loopback plug...) */
    STS_F_HOST        = 1u << 3,  /* needs a host-side hook (CAN adapter...) */
    STS_F_DEV_EXPECT  = 1u << 4,  /* also check the device's own `expect`     */
};

/* ======================================================================== */
/* Device tables: describe each IC once, generic tests run on all of them.  */
/* Fill these in ONE file in your repo (see examples/.../sts_board.c).       */
/* ======================================================================== */
typedef enum { STS_DEV_NONE = 0, STS_DEV_SENSOR, STS_DEV_FLASH } sts_devclass_t;

typedef struct {
    const char *name;         /* short name you type: "imu", "baro"          */
    const char *part;         /* part number, for humans: "LSM6DSO"          */
    /* register access (for sensor.whoami / sensor.reg / sensor.write)       */
    int (*reg_read)(uint8_t reg, uint8_t *val);
    int (*reg_write)(uint8_t reg, uint8_t val);
    uint8_t  id_reg;          /* WHO_AM_I / chip-id register                 */
    uint8_t  id_value;        /* value it must return                        */
    uint8_t  write_reg;       /* safe register for sensor.write (0 = none)   */
    /* measurements (for sensor.read)                                        */
    int (*sample)(float *out);/* fill one value per channel, in order        */
    const char *channels;     /* "ax,ay,az,acc_norm"  (max STS_MAX_CHANNELS) */
    const char *expect;       /* "acc_norm in [9.0,10.6]" - checked on read  */
} sts_sensor_t;

typedef struct {
    const char *name;         /* "nor", "sd", "int"                          */
    const char *part;         /* "W25Q128JV"                                 */
    uint32_t jedec;           /* expected ID (0 = don't check)               */
    uint32_t sector;          /* erase unit in bytes, e.g. 4096              */
    uint32_t test_addr;       /* scratch area destructive tests may use      */
    int (*read_id)(uint32_t *id);
    int (*read)(uint32_t addr, uint8_t *buf, size_t n);
    int (*write)(uint32_t addr, const uint8_t *buf, size_t n);
    int (*erase)(uint32_t addr);               /* erase the sector at addr  */
} sts_flash_t;

#ifndef STS_MAX_CHANNELS
#define STS_MAX_CHANNELS 8
#endif

/* Use exactly once per firmware:  STS_SENSORS({...}, {...});              */
#define STS_SENSORS(...)                                                        \
    const sts_sensor_t sts_sensors[] = { __VA_ARGS__ };                         \
    const size_t sts_sensor_count = sizeof sts_sensors / sizeof sts_sensors[0]
#define STS_FLASHES(...)                                                        \
    const sts_flash_t sts_flashes[] = { __VA_ARGS__ };                          \
    const size_t sts_flash_count = sizeof sts_flashes / sizeof sts_flashes[0]

extern const sts_sensor_t sts_sensors[];
extern const size_t       sts_sensor_count;
extern const sts_flash_t  sts_flashes[];
extern const size_t       sts_flash_count;

typedef struct sts_ctx sts_ctx_t;
typedef sts_status_t (*sts_fn_t)(sts_ctx_t *ctx);

typedef struct {
    const char *name;     /* "suite.case" — suite = text before first '.'  */
    const char *args;     /* "key:type=default, ..." types: u32 i32 str hex */
    const char *expect;   /* "key op value; ..." evaluated on the host      */
    const char *help;
    sts_fn_t    fn;
    uint32_t    timeout_ms;
    uint32_t    flags;
    uint32_t    devclass;   /* sts_devclass_t: run once per device of class */
} sts_test_t;

/*
 * Auto-registration: descriptors land in the "sts_tests" linker section.
 * GNU ld provides __start_sts_tests/__stop_sts_tests automatically on hosts;
 * on STM32 add the 6-line snippet from target/sts_tests.ld to your .ld file.
 */
#define STS_TEST_CLASS(cls, ident, name_, args_, expect_, timeout_ms_, flags_, help_) \
    static sts_status_t ident(sts_ctx_t *ctx);                                  \
    __attribute__((used, section("sts_tests"), aligned(sizeof(void *))))        \
    static const sts_test_t ident##__sts_desc = {                               \
        name_, args_, expect_, help_, ident, timeout_ms_, flags_, cls };        \
    static sts_status_t ident(sts_ctx_t *ctx)

/* A one-off test (uart.echo, can.tx, your pyro.continuity ...). */
#define STS_TEST(...)        STS_TEST_CLASS(STS_DEV_NONE, __VA_ARGS__)
/* A generic test that runs once per entry in STS_SENSORS / STS_FLASHES.
 * Inside, sts_sensor(ctx) / sts_flash(ctx) gives the current device. */
#define STS_SENSOR_TEST(...) STS_TEST_CLASS(STS_DEV_SENSOR, __VA_ARGS__)
#define STS_FLASH_TEST(...)  STS_TEST_CLASS(STS_DEV_FLASH, __VA_ARGS__)

const sts_sensor_t *sts_sensor(sts_ctx_t *ctx);
const sts_flash_t  *sts_flash(sts_ctx_t *ctx);
bool                sts_arg_given(sts_ctx_t *ctx, const char *key); /* not "auto"/default */

/* ---- Inputs (defaults come from the args descriptor) ------------------- */
uint32_t    sts_arg_u32(sts_ctx_t *ctx, const char *key);
int32_t     sts_arg_i32(sts_ctx_t *ctx, const char *key);
const char *sts_arg_str(sts_ctx_t *ctx, const char *key);       /* never NULL */
size_t      sts_arg_hex(sts_ctx_t *ctx, const char *key, uint8_t *out, size_t max);

/* ---- Outputs (each becomes a key the host can check) ------------------- */
void sts_val_i32(sts_ctx_t *ctx, const char *key, int32_t v);
void sts_val_u32(sts_ctx_t *ctx, const char *key, uint32_t v);
void sts_val_f32(sts_ctx_t *ctx, const char *key, float v);
void sts_val_str(sts_ctx_t *ctx, const char *key, const char *s);
void sts_val_hex(sts_ctx_t *ctx, const char *key, const uint8_t *b, size_t n);
void sts_log(sts_ctx_t *ctx, const char *fmt, ...);
void sts_set_msg(sts_ctx_t *ctx, const char *msg);

/* Fail fast inside a test body. */
#define STS_REQUIRE(cond, msg) \
    do { if (!(cond)) { sts_set_msg(ctx, (msg)); return STS_FAIL; } } while (0)
/* Drivers not bound for this board return STS_ENOTIMPL (weak defaults in
 * suites/sts_drivers_weak.c) -> the test reports SKIP instead of failing. */
#define STS_ENOTIMPL (-1000)
#define STS_SKIP_IF_UNBOUND(r) \
    do { if ((r) == STS_ENOTIMPL) { sts_set_msg(ctx, "driver not bound"); return STS_SKIP; } } while (0)
#define STS_CHECK_OK(expr) \
    do { int _r = (expr); \
         if (_r == STS_ENOTIMPL) { sts_set_msg(ctx, "driver not bound"); return STS_SKIP; } \
         if (_r != 0) { sts_set_msg(ctx, #expr " failed"); \
             sts_val_i32(ctx, "err", _r); return STS_ERROR; } } while (0)

/* ---- Shell integration -------------------------------------------------- */
void sts_rx_char(char c);        /* call from UART RX ISR / callback (ISR-safe) */
void sts_poll(void);             /* call from a task / main loop                */
void sts_handle_line(char *line);/* or feed whole lines yourself                */
bool sts_try_handle_line(char *line); /* share a UART: false = not ours, handle it */

/* ---- Port layer: implement these 2 functions for your board ------------- */
void     sts_port_write(const char *s, size_t n);
uint32_t sts_port_millis(void);

#ifdef __cplusplus
}
#endif
#endif /* STS_H */

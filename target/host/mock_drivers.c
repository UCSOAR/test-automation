/* Fake hardware for the host simulator (`--port sim-c`). This file is also a
 * worked example of the device tables: compare with examples/.../sts_board.c. */
#include "sts.h"
#include "sts_drivers.h"
#include <math.h>
#include <stdlib.h>
#include <string.h>

static float noise(float a) { return a * ((float)rand() / (float)RAND_MAX * 2.0f - 1.0f); }

/* ---- fake register files ------------------------------------------------ */
static uint8_t r_imu[256] = { [0x0F] = 0x6C };
static uint8_t r_baro[256] = { [0xD0] = 0x58 };          /* BMP-style chip id */
static uint8_t r_highg[256] = { [0x00] = 0xE5 };
static uint8_t r_mag[256] = { [0x0F] = 0x3D };
static uint8_t r_radio[256] = { [0x42] = 0x12 };

#define REGS(nm, arr) \
    static int nm##_rr(uint8_t r, uint8_t *v) { *v = arr[r]; return 0; } \
    static int nm##_rw(uint8_t r, uint8_t v)  { arr[r] = v; return 0; }
REGS(imu, r_imu)
REGS(baro, r_baro)
REGS(highg, r_highg)
REGS(mag, r_mag)
REGS(radio, r_radio)

static int imu_sample(float *o)
{
    o[0] = noise(.05f); o[1] = noise(.05f); o[2] = 9.81f + noise(.05f);
    o[3] = sqrtf(o[0]*o[0] + o[1]*o[1] + o[2]*o[2]);
    o[4] = sqrtf(3e-5f + noise(1e-5f));
    return 0;
}
static int baro_sample(float *o) { o[0] = 88400.0f + noise(15.0f); o[1] = 22.5f + noise(.1f); return 0; }
static int highg_sample(float *o) { o[0] = 1.0f + noise(.05f); return 0; }
static int mag_sample(float *o) { o[0] = 54.8f + noise(.3f); return 0; }

STS_SENSORS(
    { .name = "imu",   .part = "LSM6DSO",  .reg_read = imu_rr,   .reg_write = imu_rw,
      .id_reg = 0x0F, .id_value = 0x6C, .write_reg = 0x10,
      .sample = imu_sample, .channels = "ax,ay,az,acc_norm,gyro_norm",
      .expect = "acc_norm in [9.0,10.6]; gyro_norm<0.15" },
    { .name = "baro",  .part = "BMP390",   .reg_read = baro_rr,  .reg_write = baro_rw,
      .id_reg = 0xD0, .id_value = 0x58, .write_reg = 0x1C,
      .sample = baro_sample, .channels = "pressure_pa,temp_c",
      .expect = "pressure_pa in [30000,110000]; temp_c in [-20,60]" },
    { .name = "highg", .part = "ADXL375",  .reg_read = highg_rr, .reg_write = highg_rw,
      .id_reg = 0x00, .id_value = 0xE5, .write_reg = 0x2C,
      .sample = highg_sample, .channels = "acc_norm_g", .expect = "acc_norm_g in [0.6,1.4]" },
    { .name = "mag",   .part = "LIS3MDL",  .reg_read = mag_rr,   .reg_write = mag_rw,
      .id_reg = 0x0F, .id_value = 0x3D, .write_reg = 0x20,
      .sample = mag_sample, .channels = "field_ut", .expect = "field_ut in [20,80]" },
    { .name = "radio", .part = "SX1276",   .reg_read = radio_rr, .reg_write = radio_rw,
      .id_reg = 0x42, .id_value = 0x12, .write_reg = 0x06 },
);

/* ---- flash: 16 MiB NOR in RAM, erased = 0xFF, writes only clear bits ---- */
static uint8_t s_nor[16u << 20];
static int s_init;
static void nor_init(void) { if (!s_init) { memset(s_nor, 0xFF, sizeof s_nor); s_init = 1; } }
static int nor_id(uint32_t *id) { *id = 0xEF4018; return 0; }
static int nor_erase(uint32_t a) { nor_init(); if (a + 4096 > sizeof s_nor) return -1; memset(&s_nor[a], 0xFF, 4096); return 0; }
static int nor_write(uint32_t a, const uint8_t *d, size_t n) { nor_init(); if (a + n > sizeof s_nor) return -1; for (size_t i = 0; i < n; i++) s_nor[a + i] &= d[i]; return 0; }
static int nor_read(uint32_t a, uint8_t *d, size_t n) { nor_init(); if (a + n > sizeof s_nor) return -1; memcpy(d, &s_nor[a], n); return 0; }

STS_FLASHES(
    { .name = "nor", .part = "W25Q128JV", .jedec = 0xEF4018, .sector = 4096, .test_addr = 0xFF0000,
      .read_id = nor_id, .read = nor_read, .write = nor_write, .erase = nor_erase },
);

/* ---- one-off test hooks --------------------------------------------------- */
int drv_gps_count_nmea(uint32_t w, uint32_t *ok, uint32_t *bad) { *ok = (w / 1000u) * 6u; *bad = 0; return 0; }
int drv_radio_tx(const uint8_t *d, size_t n, uint32_t t) { (void)d; (void)t; return n ? 0 : -1; }
int drv_can_loopback(uint32_t id, const uint8_t *d, uint8_t len, uint8_t *rx, uint8_t *rl) { (void)id; memcpy(rx, d, len); *rl = len; return 0; }
int drv_can_tx(uint32_t id, const uint8_t *d, uint8_t len) { (void)id; (void)d; return len <= 8 ? 0 : -1; }
int drv_can_rx(uint32_t t, uint32_t *id, uint8_t *d, uint8_t *len) { (void)t; *id = 0x2A0; d[0] = 0x55; d[1] = 0xAA; *len = 2; return 0; }
int drv_sys_info(uint32_t *clk, uint32_t *uid, uint32_t *rc) { *clk = 168000000u; *uid = 0x00360027u; *rc = 1; return 0; }
int drv_sys_heap_free(uint32_t *b) { *b = 23456; return 0; }
/* drv_uart_loopback intentionally missing -> uart.loopback SKIPs. */

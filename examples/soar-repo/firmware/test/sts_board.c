/*
 * sts_board.c - the ONE file that describes SOAR's hardware to soar-test.
 *
 * Add a sensor  -> add a row to STS_SENSORS. It automatically gets
 *                  sensor.whoami, sensor.read, sensor.reg and sensor.write.
 * Add a flash   -> add a row to STS_FLASHES. It automatically gets
 *                  flash.id, flash.read, flash.erase, flash.write, flash.rw, flash.speed.
 * Leave a field out (NULL / 0) and only the tests that need it SKIP.
 *
 * The functions on the right are thin wrappers around SOAR's drivers -
 * names here are placeholders, point them at your real driver calls.
 */
#include "sts.h"
#include "sts_drivers.h"
#include "lsm6dso.h"
#include "bmp390.h"
#include "adxl375.h"
#include "lis3mdl.h"
#include "sx1276.h"
#include "w25q.h"
#include <math.h>

/* ---- register access: one pair per chip (SPI or I2C, your call) --------- */
static int imu_rr(uint8_t r, uint8_t *v)   { return lsm6dso_read_reg(&g_imu, r, v); }
static int imu_rw(uint8_t r, uint8_t v)    { return lsm6dso_write_reg(&g_imu, r, v); }
static int baro_rr(uint8_t r, uint8_t *v)  { return bmp390_read_reg(&g_baro, r, v); }
static int baro_rw(uint8_t r, uint8_t v)   { return bmp390_write_reg(&g_baro, r, v); }
static int highg_rr(uint8_t r, uint8_t *v) { return adxl375_read_reg(&g_highg, r, v); }
static int highg_rw(uint8_t r, uint8_t v)  { return adxl375_write_reg(&g_highg, r, v); }
static int mag_rr(uint8_t r, uint8_t *v)   { return lis3mdl_read_reg(&g_mag, r, v); }
static int mag_rw(uint8_t r, uint8_t v)    { return lis3mdl_write_reg(&g_mag, r, v); }
static int radio_rr(uint8_t r, uint8_t *v) { return sx1276_read_reg(&g_radio, r, v); }
static int radio_rw(uint8_t r, uint8_t v)  { return sx1276_write_reg(&g_radio, r, v); }

/* ---- one sample: fill one float per channel, in the order listed -------- */
static int imu_sample(float *o)
{
    float a[3], g[3];
    int r = lsm6dso_read_si(&g_imu, a, g);           /* m/s^2, rad/s */
    o[0] = a[0]; o[1] = a[1]; o[2] = a[2];
    o[3] = sqrtf(a[0]*a[0] + a[1]*a[1] + a[2]*a[2]);
    o[4] = sqrtf(g[0]*g[0] + g[1]*g[1] + g[2]*g[2]);
    return r;
}
static int baro_sample(float *o)  { return bmp390_read(&g_baro, &o[0], &o[1]); }        /* Pa, degC */
static int highg_sample(float *o) { float a[3]; int r = adxl375_read_g(&g_highg, a);
                                    o[0] = sqrtf(a[0]*a[0] + a[1]*a[1] + a[2]*a[2]); return r; }
static int mag_sample(float *o)   { float m[3]; int r = lis3mdl_read_ut(&g_mag, m);
                                    o[0] = sqrtf(m[0]*m[0] + m[1]*m[1] + m[2]*m[2]); return r; }

/* ---- the sensor table ---------------------------------------------------- */
STS_SENSORS(
    { .name = "imu",   .part = "LSM6DSO",
      .reg_read = imu_rr, .reg_write = imu_rw,
      .id_reg = 0x0F, .id_value = 0x6C,          /* WHO_AM_I                   */
      .write_reg = 0x10,                         /* CTRL1_XL: safe to poke     */
      .sample = imu_sample, .channels = "ax,ay,az,acc_norm,gyro_norm",
      .expect = "acc_norm in [9.0,10.6]; gyro_norm<0.15" },     /* at rest   */

    { .name = "baro",  .part = "BMP390",
      .reg_read = baro_rr, .reg_write = baro_rw,
      .id_reg = 0x00, .id_value = 0x60, .write_reg = 0x1C,
      .sample = baro_sample, .channels = "pressure_pa,temp_c",
      .expect = "pressure_pa in [30000,110000]; temp_c in [-20,60]" },

    { .name = "highg", .part = "ADXL375",
      .reg_read = highg_rr, .reg_write = highg_rw,
      .id_reg = 0x00, .id_value = 0xE5, .write_reg = 0x2C,
      .sample = highg_sample, .channels = "acc_norm_g",
      .expect = "acc_norm_g in [0.6,1.4]" },

    { .name = "mag",   .part = "LIS3MDL",
      .reg_read = mag_rr, .reg_write = mag_rw,
      .id_reg = 0x0F, .id_value = 0x3D, .write_reg = 0x20,
      .sample = mag_sample, .channels = "field_ut",
      .expect = "field_ut in [20,80]" },

    { .name = "radio", .part = "SX1276",         /* ID + register checks only */
      .reg_read = radio_rr, .reg_write = radio_rw,
      .id_reg = 0x42, .id_value = 0x12, .write_reg = 0x06 },
);

/* ---- the flash table ------------------------------------------------------ */
static int nor_id(uint32_t *id)                              { return w25q_read_jedec(&g_flash, id); }
static int nor_read(uint32_t a, uint8_t *d, size_t n)        { return w25q_read(&g_flash, a, d, n); }
static int nor_write(uint32_t a, const uint8_t *d, size_t n) { return w25q_write(&g_flash, a, d, n); }
static int nor_erase(uint32_t a)                             { return w25q_erase_4k(&g_flash, a); }

STS_FLASHES(
    { .name = "nor", .part = "W25Q128JV",
      .jedec = 0xEF4018, .sector = 4096,
      .test_addr = 0xFF0000,                     /* last 64 KiB: never used by flight logs */
      .read_id = nor_id, .read = nor_read, .write = nor_write, .erase = nor_erase },
);

/* ---- one-off tests (sts_drivers.h). Leave out what you don't have. ------- */
int drv_can_loopback(uint32_t id, const uint8_t *d, uint8_t n, uint8_t *rx, uint8_t *rn) { return soar_can_loopback(id, d, n, rx, rn); }
int drv_can_tx(uint32_t id, const uint8_t *d, uint8_t n)                       { return soar_can_send(id, d, n); }
int drv_can_rx(uint32_t t, uint32_t *id, uint8_t *d, uint8_t *n)               { return soar_can_recv(t, id, d, n); }
int drv_sys_heap_free(uint32_t *b)                                             { *b = xPortGetFreeHeapSize(); return 0; }

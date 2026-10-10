/*
 * Generic sensor tests. Each one runs once per entry in your STS_SENSORS
 * table, so adding a sensor = adding one table row (no new test code).
 *
 *   sensor.whoami   ID register == id_value
 *   sensor.read     average N samples of every channel; checks the
 *                   sensor's own `expect` (e.g. "acc_norm in [9,10.6]")
 *   sensor.reg      peek raw register(s)            (debugging)
 *   sensor.write    write a register, read back, restore the old value
 */
#include "sts.h"
#include <string.h>

#define NEED(fn) do { if (!s->fn) { sts_set_msg(ctx, #fn " not set in STS_SENSORS"); return STS_SKIP; } } while (0)

STS_SENSOR_TEST(sensor_whoami, "sensor.whoami", "", "id_match==1",
                100, 0, "Read the ID register and compare to id_value")
{
    const sts_sensor_t *s = sts_sensor(ctx);
    NEED(reg_read);
    uint8_t id = 0;
    STS_CHECK_OK(s->reg_read(s->id_reg, &id));
    sts_val_u32(ctx, "id", id);
    sts_val_u32(ctx, "expected", s->id_value);
    sts_val_u32(ctx, "id_match", id == s->id_value);
    return STS_PASS;
}

STS_SENSOR_TEST(sensor_read, "sensor.read", "samples:u32=8", "",
                1000, STS_F_DEV_EXPECT, "Average N samples of every channel, check the sensor's expect")
{
    const sts_sensor_t *s = sts_sensor(ctx);
    NEED(sample);
    NEED(channels);

    char names[STS_MAX_CHANNELS][24];
    int nch = 0;
    for (const char *c = s->channels; *c && nch < STS_MAX_CHANNELS;) {
        while (*c == ' ' || *c == ',') c++;
        size_t n = 0;
        while (c[n] && c[n] != ',' && c[n] != ' ' && n + 1 < sizeof names[0]) n++;
        if (!n) break;
        memcpy(names[nch], c, n); names[nch][n] = '\0';
        nch++;
        c += n;
    }

    uint32_t samples = sts_arg_u32(ctx, "samples");
    if (samples < 1 || samples > 256) samples = 8;
    float sum[STS_MAX_CHANNELS] = {0}, one[STS_MAX_CHANNELS];
    for (uint32_t i = 0; i < samples; i++) {
        memset(one, 0, sizeof one);
        STS_CHECK_OK(s->sample(one));
        for (int k = 0; k < nch; k++) sum[k] += one[k];
    }
    for (int k = 0; k < nch; k++) sts_val_f32(ctx, names[k], sum[k] / (float)samples);
    return STS_PASS;
}

STS_SENSOR_TEST(sensor_reg, "sensor.reg", "reg:u32=auto, len:u32=1", "",
                100, 0, "Peek raw register(s); reg defaults to the ID register")
{
    const sts_sensor_t *s = sts_sensor(ctx);
    NEED(reg_read);
    uint8_t reg = sts_arg_given(ctx, "reg") ? (uint8_t)sts_arg_u32(ctx, "reg") : s->id_reg;
    uint32_t len = sts_arg_u32(ctx, "len");
    if (len < 1 || len > 16) len = 1;
    uint8_t buf[16];
    for (uint32_t i = 0; i < len; i++) STS_CHECK_OK(s->reg_read((uint8_t)(reg + i), &buf[i]));
    sts_val_u32(ctx, "reg", reg);
    if (len == 1) sts_val_u32(ctx, "value", buf[0]);
    else          sts_val_hex(ctx, "bytes", buf, len);
    return STS_PASS;
}

STS_SENSOR_TEST(sensor_write, "sensor.write", "reg:u32=auto, val:u32=0x5A", "match==1; restored==1",
                200, 0, "Write a register, read it back, then restore the old value")
{
    const sts_sensor_t *s = sts_sensor(ctx);
    NEED(reg_read);
    NEED(reg_write);
    if (!sts_arg_given(ctx, "reg") && s->write_reg == 0) {
        sts_set_msg(ctx, "no write_reg set for this sensor (or pass reg=0x..)");
        return STS_SKIP;
    }
    uint8_t reg = sts_arg_given(ctx, "reg") ? (uint8_t)sts_arg_u32(ctx, "reg") : s->write_reg;
    uint8_t val = (uint8_t)sts_arg_u32(ctx, "val");
    uint8_t old = 0, back = 0, after = 0;
    STS_CHECK_OK(s->reg_read(reg, &old));
    STS_CHECK_OK(s->reg_write(reg, val));
    STS_CHECK_OK(s->reg_read(reg, &back));
    STS_CHECK_OK(s->reg_write(reg, old));
    STS_CHECK_OK(s->reg_read(reg, &after));
    sts_val_u32(ctx, "reg", reg);
    sts_val_u32(ctx, "wrote", val);
    sts_val_u32(ctx, "read_back", back);
    sts_val_u32(ctx, "match", back == val);
    sts_val_u32(ctx, "restored", after == old);
    return STS_PASS;
}

/* One-off tests that don't fit the sensor/flash tables: gps, radio, can, sys.
 * (Radio chip ID is checked by sensor.whoami - add it to STS_SENSORS.) */
#include "sts.h"
#include "sts_drivers.h"
#include <string.h>

/* ----------------------------------------------------------------- gps --- */
STS_TEST(gps_nmea, "gps.nmea", "window_ms:u32=2000", "sentences>=5; bad_cksum==0",
         3000, 0, "Count valid NMEA sentences in a window (UART + baud check)")
{
    uint32_t ok = 0, bad = 0;
    STS_CHECK_OK(drv_gps_count_nmea(sts_arg_u32(ctx, "window_ms"), &ok, &bad));
    sts_val_u32(ctx, "sentences", ok);
    sts_val_u32(ctx, "bad_cksum", bad);
    return STS_PASS;
}

/* --------------------------------------------------------------- radio --- */
STS_TEST(radio_tx, "radio.tx", "data:hex=534f41522d5354", "tx_done==1",
         2000, 0, "Transmit one packet, wait for TxDone IRQ")
{
    uint8_t d[64];
    size_t n = sts_arg_hex(ctx, "data", d, sizeof d);
    int r = drv_radio_tx(d, n, 1500);
    STS_SKIP_IF_UNBOUND(r);
    sts_val_u32(ctx, "tx_done", r == 0);
    return STS_PASS;
}

/* ----------------------------------------------------------------- can --- */
STS_TEST(can_loopback, "can.loopback", "id:u32=0x123, data:hex=0102030405060708",
         "rx_match==1", 200, 0, "Internal loopback mode (no transceiver/bus needed)")
{
    uint8_t d[8], rx[8]; uint8_t rl = 0;
    uint8_t n = (uint8_t)sts_arg_hex(ctx, "data", d, sizeof d);
    STS_CHECK_OK(drv_can_loopback(sts_arg_u32(ctx, "id"), d, n, rx, &rl));
    sts_val_u32(ctx, "rx_match", rl == n && memcmp(d, rx, n) == 0);
    return STS_PASS;
}

/* Board transmits; host hook listens on the USB-CAN adapter and verifies. */
STS_TEST(can_tx, "can.tx", "id:u32=0x321, data:hex=cafe0001", "sent==1",
         500, STS_F_HOST, "Board -> bus. Host hook asserts the frame arrived")
{
    uint8_t d[8];
    uint8_t n = (uint8_t)sts_arg_hex(ctx, "data", d, sizeof d);
    int r = drv_can_tx(sts_arg_u32(ctx, "id"), d, n);
    STS_SKIP_IF_UNBOUND(r);
    sts_val_u32(ctx, "sent", r == 0);
    return STS_PASS;
}

/* Host hook transmits while the board waits; board reports what it got. */
STS_TEST(can_rx, "can.rx", "timeout_ms:u32=1000", "got==1",
         1500, STS_F_HOST, "Bus -> board. Host hook sends a frame, board reports it")
{
    uint32_t id = 0; uint8_t d[8]; uint8_t n = 0;
    int r = drv_can_rx(sts_arg_u32(ctx, "timeout_ms"), &id, d, &n);
    STS_SKIP_IF_UNBOUND(r);
    sts_val_u32(ctx, "got", r == 0);
    if (r == 0) { sts_val_u32(ctx, "id", id); sts_val_hex(ctx, "data", d, n); }
    return STS_PASS;
}

/* ----------------------------------------------------------------- sys --- */
STS_TEST(sys_info, "sys.info", "", "sysclk_hz>=16000000", 100, 0, "Clock, UID, reset cause")
{
    uint32_t clk = 0, uid = 0, rc = 0;
    STS_CHECK_OK(drv_sys_info(&clk, &uid, &rc));
    sts_val_u32(ctx, "sysclk_hz", clk);
    sts_val_u32(ctx, "uid0", uid);
    sts_val_u32(ctx, "reset_cause", rc);
    return STS_PASS;
}

STS_TEST(sys_heap, "sys.heap", "", "heap_free>=4096", 100, 0, "FreeRTOS free heap")
{
    uint32_t f = 0;
    STS_CHECK_OK(drv_sys_heap_free(&f));
    sts_val_u32(ctx, "heap_free", f);
    return STS_PASS;
}

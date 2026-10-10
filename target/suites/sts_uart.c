#include "sts.h"
#include "sts_drivers.h"
#include <string.h>

/* Debug-link echo: proves the host<->board UART path end to end.
 * Host hook (soartest/hooks/builtin.py) checks echo == data. */
STS_TEST(uart_echo, "uart.echo",
         "data:hex=deadbeef00ff55aa",
         "len>=1",
         200, 0, "Echo a hex payload back over the debug UART")
{
    uint8_t buf[64];
    size_t n = sts_arg_hex(ctx, "data", buf, sizeof buf);
    STS_REQUIRE(n > 0, "empty payload");
    sts_val_u32(ctx, "len", (uint32_t)n);
    sts_val_hex(ctx, "echo", buf, n);
    return STS_PASS;
}

/* Peripheral UART loopback (needs a TX->RX jumper on that port). */
STS_TEST(uart_loopback, "uart.loopback",
         "port:u32=2, len:u32=32",
         "mismatch==0",
         500, STS_F_MANUAL, "TX->RX loopback on a peripheral UART (jumper required)")
{
    uint8_t tx[64], rx[64];
    uint32_t n = sts_arg_u32(ctx, "len");
    if (n > sizeof tx) n = sizeof tx;
    for (uint32_t i = 0; i < n; i++) tx[i] = (uint8_t)(i * 37u + 11u);
    memset(rx, 0, sizeof rx);
    STS_CHECK_OK(drv_uart_loopback((uint8_t)sts_arg_u32(ctx, "port"), tx, rx, n, 200));
    uint32_t bad = 0;
    for (uint32_t i = 0; i < n; i++) bad += (tx[i] != rx[i]);
    sts_val_u32(ctx, "mismatch", bad);
    return STS_PASS;
}

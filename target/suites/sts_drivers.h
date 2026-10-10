/*
 * sts_drivers.h - hooks for the one-off tests: uart, gps, radio, can, sys.
 *
 * Sensors and flash chips are NOT listed here. Describe those once in your
 * STS_SENSORS / STS_FLASHES tables (see sts.h and examples/.../sts_board.c).
 *
 * Implement whichever of these your board has (return 0 = ok, <0 = error).
 * Anything you leave out falls back to a weak stub and its test reports SKIP.
 */
#ifndef STS_DRIVERS_H
#define STS_DRIVERS_H
#include <stdint.h>
#include <stddef.h>

/* --- uart: debug link + optional peripheral UART loopback (jumper TX->RX) */
int  drv_uart_loopback(uint8_t port, const uint8_t *tx, uint8_t *rx, size_t n, uint32_t timeout_ms);

/* --- gps (e.g. u-blox M9N) ------------------------------------------------ */
int  drv_gps_count_nmea(uint32_t window_ms, uint32_t *sentences, uint32_t *bad_cksum);

/* --- radio (e.g. SX1276 LoRa / RFM95) ------------------------------------ */
int  drv_radio_tx(const uint8_t *d, size_t n, uint32_t timeout_ms);

/* --- can (bxCAN / FDCAN) -------------------------------------------------- */
int  drv_can_loopback(uint32_t id, const uint8_t *d, uint8_t len, uint8_t *rx, uint8_t *rx_len);
int  drv_can_tx(uint32_t id, const uint8_t *d, uint8_t len);
int  drv_can_rx(uint32_t timeout_ms, uint32_t *id, uint8_t *d, uint8_t *len);

/* --- sys ------------------------------------------------------------------ */
int  drv_sys_info(uint32_t *sysclk_hz, uint32_t *uid0, uint32_t *reset_cause);
int  drv_sys_heap_free(uint32_t *bytes);

#endif

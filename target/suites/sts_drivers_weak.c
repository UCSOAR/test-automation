/* Weak "not bound" defaults: any driver your board doesn't provide makes its
 * test SKIP instead of failing to link. */
#include "sts.h"
#include "sts_drivers.h"

#define W __attribute__((weak))
W int drv_uart_loopback(uint8_t port, const uint8_t *tx, uint8_t *rx, size_t n, uint32_t timeout_ms) { (void)port; (void)tx; (void)rx; (void)n; (void)timeout_ms; return STS_ENOTIMPL; }
W int drv_gps_count_nmea(uint32_t window_ms, uint32_t *sentences, uint32_t *bad_cksum) { (void)window_ms; (void)sentences; (void)bad_cksum; return STS_ENOTIMPL; }
W int drv_radio_tx(const uint8_t *d, size_t n, uint32_t timeout_ms) { (void)d; (void)n; (void)timeout_ms; return STS_ENOTIMPL; }
W int drv_can_loopback(uint32_t id, const uint8_t *d, uint8_t len, uint8_t *rx, uint8_t *rx_len) { (void)id; (void)d; (void)len; (void)rx; (void)rx_len; return STS_ENOTIMPL; }
W int drv_can_tx(uint32_t id, const uint8_t *d, uint8_t len) { (void)id; (void)d; (void)len; return STS_ENOTIMPL; }
W int drv_can_rx(uint32_t timeout_ms, uint32_t *id, uint8_t *d, uint8_t *len) { (void)timeout_ms; (void)id; (void)d; (void)len; return STS_ENOTIMPL; }
W int drv_sys_info(uint32_t *sysclk_hz, uint32_t *uid0, uint32_t *reset_cause) { (void)sysclk_hz; (void)uid0; (void)reset_cause; return STS_ENOTIMPL; }
W int drv_sys_heap_free(uint32_t *bytes) { (void)bytes; return STS_ENOTIMPL; }

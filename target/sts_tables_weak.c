/* Empty default device tables. Your board file overrides them with
 * STS_SENSORS(...) / STS_FLASHES(...); until then generic tests just
 * report "no devices". Kept in its own file so the compiler can't fold
 * the weak count into sts.c. */
#include "sts.h"

__attribute__((weak)) const sts_sensor_t sts_sensors[1];
__attribute__((weak)) const size_t       sts_sensor_count = 0;
__attribute__((weak)) const sts_flash_t  sts_flashes[1];
__attribute__((weak)) const size_t       sts_flash_count = 0;

/* Test-firmware entry point (SOAR repo). Same BSP/driver init as flight,
 * but instead of the flight state machine it starts the test shell. */
#include "main.h"
#include "FreeRTOS.h"
#include "task.h"
#include "sts.h"

void sts_port_start(void);          /* target/port/sts_port_stm32_hal.c */
void soar_bsp_init(void);           /* your existing clock/GPIO/SPI/I2C/UART init */
void soar_drivers_init(void);       /* your existing sensor/flash driver init */

int main(void)
{
    HAL_Init();
    soar_bsp_init();
    soar_drivers_init();
    sts_port_start();
    vTaskStartScheduler();
    for (;;) {}
}

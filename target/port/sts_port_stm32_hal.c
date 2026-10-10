/*
 * STM32 HAL + FreeRTOS port for the SOAR Test Shell.
 *
 * Wiring (3 steps):
 *   1. Set STS_UART below to the debug UART handle (CubeMX name).
 *   2. Call sts_port_start() once after MX_USARTx_UART_Init() — it arms a
 *      1-byte interrupt RX and spawns the shell task.
 *   3. Forward the HAL RX callback (or call sts_port_rx_cplt from yours).
 *
 * Board already has a debug-command task on this UART (PlumbingBayBoard's
 * DebugTask)? Build with -DSTS_PORT_NO_RX and call sts_try_handle_line(msg)
 * at the top of its handler instead; see examples/.../debugtask_hook.md.
 *
 * Only compiled into the *test* firmware target (see target/CMakeLists.txt),
 * so flight builds carry zero test code.
 */
#include "sts.h"
#include "main.h"            /* CubeMX: pulls in stm32xxxx_hal.h */
#include "FreeRTOS.h"
#include "task.h"

#ifndef STS_UART
extern UART_HandleTypeDef huart1;
#define STS_UART huart1
#endif
#ifndef STS_TASK_STACK_WORDS
#define STS_TASK_STACK_WORDS 768
#endif
#ifndef STS_TASK_PRIO
#define STS_TASK_PRIO (tskIDLE_PRIORITY + 2)
#endif

static uint8_t      s_byte;
static TaskHandle_t s_task;

void sts_port_write(const char *s, size_t n)
{
    HAL_UART_Transmit(&STS_UART, (uint8_t *)s, (uint16_t)n, 100);
}

uint32_t sts_port_millis(void)
{
    return HAL_GetTick();
}

void sts_port_rx_cplt(UART_HandleTypeDef *h)
{
    if (h != &STS_UART) return;
    sts_rx_char((char)s_byte);
    HAL_UART_Receive_IT(&STS_UART, &s_byte, 1);
    if (s_task) {
        BaseType_t woken = pdFALSE;
        vTaskNotifyGiveFromISR(s_task, &woken);
        portYIELD_FROM_ISR(woken);
    }
}

/* Remove this if your project already defines the callback; call
 * sts_port_rx_cplt(huart) from your implementation instead. */
#ifndef STS_PORT_NO_RX
__attribute__((weak)) void HAL_UART_RxCpltCallback(UART_HandleTypeDef *h)
{
    sts_port_rx_cplt(h);
}
#endif

static void sts_task(void *arg)
{
    (void)arg;
    for (;;) {
        ulTaskNotifyTake(pdTRUE, pdMS_TO_TICKS(50));
        sts_poll();
    }
}

void sts_port_start(void)
{
#ifdef STS_PORT_NO_RX
    return;                 /* another task owns RX and forwards lines to us */
#endif
    HAL_UART_Receive_IT(&STS_UART, &s_byte, 1);
    xTaskCreate(sts_task, "sts", STS_TASK_STACK_WORDS, NULL, STS_TASK_PRIO, &s_task);
}

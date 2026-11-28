/**
 ********************************************************************************
 * @file    RunTimeStatsTimer.c
 * @brief   FreeRTOS run-time stats counter for the profiler, without a
 *          hardware timer: the Cortex-M7 DWT cycle counter, scaled to
 *          PROFILER_STATS_HZ (20 kHz = 20x the 1 kHz tick, as FreeRTOS advises).
 *
 *          The 32-bit cycle counter wraps every 2^32 / SystemCoreClock seconds
 *          (about 9 s at 480 MHz). Each read adds the cycles since the previous
 *          read, so it stays correct as long as it is read at least that often:
 *          FreeRTOS reads it on every context switch, and the ProfilerTask wakes
 *          every 2 s. The returned 20 kHz count wraps after about 59 hours.
 *
 *          Hooked up in FreeRTOSConfig.h:
 *            portCONFIGURE_TIMER_FOR_RUN_TIME_STATS() -> StartStatsTimer()
 *            portGET_RUN_TIME_COUNTER_VALUE()         -> GetStatsTimerCount()
 ********************************************************************************
 */
#include "stm32h7xx.h"     /* CMSIS: DWT, CoreDebug, SystemCoreClock, PRIMASK */
#include <stdint.h>

#define PROFILER_STATS_HZ 20000UL

static uint32_t lastCycles = 0;    /* DWT->CYCCNT at the previous read */
static uint32_t remCycles = 0;     /* cycles not yet worth a whole count */
static uint32_t count = 0;         /* PROFILER_STATS_HZ counts since start */

void StartStatsTimer(void)
{
    CoreDebug->DEMCR |= CoreDebug_DEMCR_TRCENA_Msk;   /* enable the DWT block */
    DWT->LAR = 0xC5ACCE55UL;                          /* unlock DWT writes (Cortex-M7) */
    DWT->CYCCNT = 0;
    DWT->CTRL |= DWT_CTRL_CYCCNTENA_Msk;
    lastCycles = 0;
    remCycles = 0;
    count = 0;
}

uint32_t GetStatsTimerCount(void)
{
    /* Called from the scheduler (PendSV) and from tasks: keep the update atomic */
    uint32_t primask = __get_PRIMASK();
    __disable_irq();

    uint32_t cyclesPerCount = SystemCoreClock / PROFILER_STATS_HZ;
    if (cyclesPerCount == 0) {
        cyclesPerCount = 1;
    }
    uint32_t now = DWT->CYCCNT;
    uint32_t elapsed = now - lastCycles;              /* unsigned: correct across one wrap */
    lastCycles = now;

    count += elapsed / cyclesPerCount;
    remCycles += elapsed % cyclesPerCount;
    if (remCycles >= cyclesPerCount) {
        remCycles -= cyclesPerCount;
        count++;
    }
    uint32_t result = count;

    __set_PRIMASK(primask);
    return result;
}

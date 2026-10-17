/* Host-native build of the test shell: runs the REAL sts.c + suites over
 * stdin/stdout with mock drivers. Used by `soartest --port sim` so the whole
 * framework (and new suites) can be exercised in CI with no hardware. */
#include "sts.h"
#include <stdio.h>
#include <string.h>
#include <time.h>

void sts_port_write(const char *s, size_t n) { fwrite(s, 1, n, stdout); fflush(stdout); }

uint32_t sts_port_millis(void)
{
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (uint32_t)(ts.tv_sec * 1000u + ts.tv_nsec / 1000000u);
}

/* Stand-in for PlumbingBayBoard's DebugTask::HandleDebugMessage(): lines the
 * test shell doesn't claim fall through to the board's own debug commands.
 * This is exactly the hook a real board uses (see sts_try_handle_line). */
static void debugtask(const char *msg)
{
    if (!strcmp(msg, "sysreset")) { printf("ASSERT: System reset requested\r\n[boot] SOAR test firmware (host sim)\r\n"); }
    else if (!strcmp(msg, "sysinfo")) {
        printf("\r\n\t-- Avionics Core System Info --\r\nCurrent System Heap Use: 23456 Bytes\r\n"
               "Lowest Ever Heap Size\t: 21012 Bytes\r\nDebug Task Runtime  \t: 51234 ms\r\n\r\n");
    }
    else if (!strcmp(msg, "blinkled")) printf("Debug 'LED blink' command requested\r\n");
    else if (!strcmp(msg, "ptc")) printf("Debug 'Pressure Transducer' Sample and Output Received\r\nPT1: 14.7 psi\r\n");
    else if (!strcmp(msg, "tct")) printf("Debug 'Thermocouple' Sampling Temperature Reading\r\nTC1: 22.5 C  TC2: 22.8 C\r\n");
    /* MEV.cpp prints these labels swapped (OpenMEV prints "closed"); mirrored here */
    else if (!strcmp(msg, "openMEV")) printf("closed\r\n");
    else if (!strcmp(msg, "closeMEV")) printf("opened\r\n");
    else if (!strcmp(msg, "s") || !strcmp(msg, "i") || !strcmp(msg, "o") || !strcmp(msg, "e")) { /* silent */ }
    else printf("Debug, unknown command: %s\r\n", msg);
    fflush(stdout);
}

int main(void)
{
    char line[STS_LINE_MAX];
    printf("[boot] SOAR test firmware (host sim)\r\n");   /* log noise: ignored by host */
    fflush(stdout);
    while (fgets(line, sizeof line, stdin)) {
        size_t n = strlen(line);
        while (n && (line[n - 1] == '\n' || line[n - 1] == '\r')) line[--n] = '\0';
        if (!n) continue;
        if (!sts_try_handle_line(line)) debugtask(line);
    }
    return 0;
}

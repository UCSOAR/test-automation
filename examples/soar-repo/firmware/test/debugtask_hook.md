# Sharing the debug UART with DebugTask (PlumbingBayBoard)

PlumbingBayBoard's `DebugTask` already owns the debug UART's receive interrupt.
Rather than fight it, let DebugTask hand lines to the test shell first.

1. Build the test firmware with `-DSTS_PORT_NO_RX`. Then `sts_port_start()` no
   longer arms the UART or starts its own task.
2. Add three lines at the top of `DebugTask::HandleDebugMessage()`:

```cpp
#include "sts.h"   // only in the test firmware build

void DebugTask::HandleDebugMessage(const char* msg)
{
#ifdef SOAR_TEST_FW
    if (sts_try_handle_line((char*)msg)) {      // "sts ...", help, list, run, test names
        debugMsgIdx = 0; isDebugMsgReady = false;
        return;
    }
#endif
    //-- SYSTEM / CHAR COMMANDS -- (unchanged)
    if (strcmp(msg, "sysreset") == 0) {
    ...
```

`sts_try_handle_line()` claims only:

- lines starting with `sts ` (the runner)
- the shell verbs `help`, `list`, `devices`, `run`
- a test name typed on its own, e.g. `sensor.read`

Everything else, such as `sysinfo`, `ptc`, `openMEV` or `s`, returns `false` with the line
untouched, and DebugTask handles it exactly as before. That is what the `commands:`
block in `soartest.yaml` tests.

The host simulator (`target/host/main.c`) is wired the same way, so
`sts run cmd --port sim-c` exercises this exact path.

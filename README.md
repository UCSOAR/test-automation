# SOAR test-automation

`soar-test`, the hardware test framework for SOAR avionics boards. Board tests describe themselves, so the
host discovers them and runs them with no host-side test code.

```
./sts run -p smoke                        # from inside the submodule
tools/soar-test/sts run -p smoke          # from the SOAR repo root
```
Windows works natively: Git Bash uses `./sts`, cmd/PowerShell uses `sts.cmd`
(or `.\sts` from the folder), and `update.cmd` rebuilds the Python env and dashboard.
On macOS, Terminal uses `./sts`, `./sim`, `./update`, and the `macos/` folder has
double-clickable Finder launchers (`sts.command`, `sim.command`, `update.command`).
Only Python 3.9+ is required (Node.js is only needed to rebuild the web dashboard).
`sts` is a script in this folder, not a global command, so always give a path
to it (`./sts`, not `sts`).

## Framework map

![Architecture: PC side, debug UART, board side](docs/overview.svg)

For the full interactive map, open [`docs/framework-map.html`](docs/framework-map.html) in a
browser. It covers everything in this section plus the protocol, the file map and the
command sheets.

- **The PC side never contains test logic, and the board never contains PC logic.** They
  only share the line protocol on the debug UART, so either side can be swapped: a
  terminal instead of the runner, or a simulator instead of the board.
- **Your hardware lives in one file.** `sts_board.c` holds the device tables and hooks.
- **Run settings live in one file.** `soartest.yaml` holds the port, profiles and
  overrides.

### How a run works

![Sequence of one sts run](docs/run-sequence.svg)

The runner starts with no list of tests. It asks the board (`@T` tests, `@D` devices),
expands each generic test into one case per chip, applies your config, and runs each
case. The board reports raw values (`@V`) and a status (`@R`). The host checks them
against the expected values, then writes JUnit and `last_run.json`. Every line on the wire
is also written to `debug_log/` with a timestamp.

### From a test down to the chip

![Driver call stack](docs/driver-stack.svg)

| Generic test | imu | baro | highg | mag | radio | nor |
|---|:-:|:-:|:-:|:-:|:-:|:-:|
| `sensor.whoami` · `reg` · `write` | runs | runs | runs | runs | runs | – |
| `sensor.read` | runs | runs | runs | runs | skip (no `sample`) | – |
| `flash.id` · `flash.read` | – | – | – | – | – | runs |
| `flash.erase` · `write` · `rw` | – | – | – | – | – | gated: destructive |
| `flash.speed` | – | – | – | – | – | gated: destructive, slow |

Each cell is one case, named `test[device]`, e.g. `sensor.read[baro]`.

### Where inputs and expected values come from

Later layers override earlier ones, and none of them needs a reflash:

1. **Firmware `STS_TEST` defaults:** `samples:u32=8`, `expect "id_match==1"`, timeout, flags.
2. **The device row:** the row's `expect`, `test_addr`, `id_value`.
3. **`soartest.yaml` `suites`:** include and exclude patterns, plus the destructive, slow and manual gates.
4. **Profile (`-p`):** replaces `suites` (smoke, sensors, bench, flight-ready).
5. **`overrides`:** `args`, `expect` (replaces) and `expect+` (adds).
6. **Command line:** `--set`, `--expect`, `--destructive`, `--port`, patterns.

### Design decisions

| # | Decision | Why | Cost |
|---|---|---|---|
| D1 | **Tests describe themselves**: `STS_TEST` descriptors live in a linker section, and the host discovers them with `sts list` | Single source of truth. New tests need no host code | A six-line linker-script snippet |
| D2 | **Device tables + generic tests**: chips are rows, and `sensor.*` / `flash.*` run on every row | A new chip is a row, not a test file | Chip-specific checks are one-off tests |
| D3 | **Board measures, host judges** (machine mode) | Limits change per site without reflashing. Every value is recorded | The terminal uses firmware limits only |
| D4 | **Two front ends, one firmware**: `sts ` prefix gives JSON, plain text gives a readable verdict | The bench terminal and CI run the same test code. The bench needs no Python | The expectation checker exists in both C and Python |
| D5 | **Tagged line protocol** (`@X {json}`) | Shares the UART with flight logs, works with any terminal, easy to read in logs | No spaces in argument values. Lines max 256 bytes |
| D6 | **Missing pieces SKIP**: weak tables and stubs, NULL fields | One firmware links on every board revision, so bring-up can go one chip at a time | A forgotten driver shows SKIP, not FAIL |
| D7 | **Gate flags, not separate suites** | Flash erase never runs by accident, and every test stays visible | Remember `--destructive` on the bench |
| D8 | **Built on pytest** | JUnit, `-x`, `-k`, `--lf` and CI for free | pytest is a dependency (the launcher installs it) |
| D9 | **Host hooks** for external gear (CAN adapter) | Covers tests the board can't check alone | Needs the adapter, otherwise SKIP |
| D10 | **Two simulators that must agree** (`sim` Python, `sim-c` real C) | Works on Windows with no compiler, and CI still exercises the C code | The Python board must be kept in step |
| D11 | **Everything logged** to `debug_log/` | Every failure leaves its raw UART evidence behind | Log files pile up (the folder is git-ignored) |
| D12 | **No flashing or debugger built in** | Less to maintain. Nothing fights CubeIDE or your probe | One manual flash step before a run |
| D13 | **Zero-setup, Windows-native launchers** | A new member gets a green run in minutes | The first run is slower while it installs |
| D14 | **Test code stays out of flight builds** (separate CMake library) | Zero test bytes in the flight image | Two firmware builds to keep compiling |

## The tests

Generic tests run once for every chip in your device tables, so one name covers
every chip. Results show up per chip, e.g. `sensor.read[baro]`.

| Test | What it checks | Safe? |
|---|---|---|
| `sensor.whoami` | ID register equals `id_value` | yes |
| `sensor.read` | averages N samples of every channel, checks the sensor's `expect` | yes |
| `sensor.reg` | reads raw registers (for debugging) | yes |
| `sensor.write` | writes a register, reads it back, restores the old value | yes |
| `flash.id` | JEDEC ID equals `jedec` | yes |
| `flash.read` | reads a block and reports its CRC and first bytes | yes |
| `flash.erase` | erases one sector, then checks it reads back as 0xFF | destructive |
| `flash.write` | writes the bytes you give, then reads them back | destructive |
| `flash.rw` | full cycle: erase, check blank, write a pattern, verify, CRC | destructive |
| `flash.speed` | write and read throughput | destructive, slow |

One-off tests cover everything else: `uart.echo`, `uart.loopback`, `can.loopback`,
`can.tx`, `can.rx`, `gps.nmea`, `radio.tx`, `sys.info`, `sys.heap`.

The board's own debug commands (`sysinfo`, `ptc`, `openMEV` …) are tested as `cmd.*`,
configured entirely in `soartest.yaml`; see [Testing the board's own commands](#testing-the-boards-own-commands-commands).

## Add to a board repo (one time)

Clone (or `git submodule add`) this repo as `soar-test/` in the board repo root, then run it:

```sh
git submodule add https://github.com/UCSOAR/test-automation.git soar-test
./soar-test/sts            # Windows cmd: soar-test\sts
```

That's all. The first launch sets the repo up by itself (each step only once, nothing is
overwritten): `soartest.yaml`, `test/commands.yaml` (`auto: true`: a test per DebugTask
command), `sts`/`sim` launchers in the root, `soar-test` left out of the CubeIDE build
(`.cproject`), the log folders in `.gitignore`, and the SoarOS profiler in the firmware.
Review with `git status`, rebuild and flash, and from then on just run `./sts`.
Every launch checks what is already set up and only does what is missing, so there is
nothing to pass: on a set-up repo it changes nothing.

Code it puts into the firmware is fenced and labelled, so nobody edits it by accident:

```c
/* >>> soar-test: AUTO-GENERATED, don't edit. `./sts uninstall` removes this block */
...
/* <<< soar-test */
```

Include lines end in `/* soar-test: auto-generated, don't edit */`, and the copied profiler
files start with an `AUTO-GENERATED by soar-test` header (edit them in
`soar-test/soartest/firmware/profiler` instead; `./sts` writes that copy back).

`./sts uninstall` takes it all out again: the fenced blocks and marked lines, the profiler
files (the original SoarOS ones come back from git), the `.cproject` changes, the launchers,
config and `.gitignore` lines. Files you edited are kept, and so are `debug_log/` and
`test-reports/`. Running `./sts` afterwards sets everything up again.

### Test shell firmware (optional, for `sensor.*` / `flash.*` tests)

```sh
git submodule add https://github.com/UCSOAR/test-automation.git tools/soar-test
cp tools/soar-test/soartest/templates/soartest.yaml .     # or: tools/soar-test/sts init
```

Firmware side (`examples/soar-repo/` has every file):

1. `add_subdirectory(tools/soar-test/target)`, then build a `soar_test_fw` target
   that links `soar_test`. Flight builds never link it.
2. Paste `target/sts_tests.ld` into the linker script.
3. Write **`sts_board.c`**, the one file that describes your hardware (below).
4. Call `sts_port_start()` in the test `main`.

## Describing your hardware (`sts_board.c`)

One row per chip. Each row gets every generic test automatically:

```c
STS_SENSORS(
    { .name = "imu", .part = "LSM6DSO",
      .reg_read = imu_rr, .reg_write = imu_rw,     // your driver wrappers
      .id_reg = 0x0F, .id_value = 0x6C,            // sensor.whoami
      .write_reg = 0x10,                           // sensor.write (0 = skip)
      .sample = imu_sample,                        // sensor.read
      .channels = "ax,ay,az,acc_norm",
      .expect = "acc_norm in [9.0,10.6]" },
    { .name = "baro", ... },
);

STS_FLASHES(
    { .name = "nor", .part = "W25Q128JV", .jedec = 0xEF4018,
      .sector = 4096, .test_addr = 0xFF0000,       // scratch area tests may erase
      .read_id = nor_id, .read = nor_read, .write = nor_write, .erase = nor_erase },
);
```

- **Adding a chip:** add a row. There's no new test code, and the host side doesn't change.
- **Leaving fields out:** any field you leave out (NULL or 0) makes only the tests that need it report SKIP.
- **The `sample` function:** it fills one float per channel, in the order the channels are listed. A channel can be a derived value like `acc_norm`, so the expected value can be a simple range.

## Configuring a run (`soartest.yaml`)

A pattern can name a suite (`sensor`), a test (`sensor.read`), a device (`imu`)
or one case (`sensor.read[baro]`). Globs work too (`*.whoami`).

```yaml
profiles:
  smoke: { include: ["sensor.whoami", "flash.id", "uart.echo", "sys.*"] }
overrides:
  sensor.read:        { args: { samples: 16 } }               # all sensors
  sensor.read[baro]:  { expect+: "pressure_pa in [85000, 92000]" }
  nor:                { args: { addr: 0xF00000 } }            # every flash test on nor
```

## Daily use

| Command | What it does |
|---|---|
| `sts list` | Shows the board's devices and every test, with what will run |
| `sts list -v imu` | Shows inputs and expected outputs for everything on the IMU |
| `sts all` | Runs **every** test (on-board, board commands, protobuf), lists the gated ones and asks first; ends with a per-group table. `--safe` skips gated, `-y` doesn't ask |
| `sts run` | Runs everything selected in `soartest.yaml` |
| `sts run -p smoke` | Runs a named profile |
| `sts run imu baro` | Runs every test on those devices |
| `sts run sensor.read` | Runs one test on every sensor |
| `sts run baro.read` (or `'sensor.read[baro]'`) | Runs one test on one device |
| `sts run flash --destructive` | Includes the tests that erase flash (also `--slow`, `--manual`, `--can`) |
| `sts run --set 'sensor.read[baro]:samples=32'` | Changes an input without reflashing |
| `sts run --expect 'baro:pressure_pa>80000'` | Adds a check |
| `sts run -n 50 flash.rw --destructive` | Stress run |
| `sts … --port sim` | Uses a simulated board (pure Python, no hardware) |
| `sts run cmd` | Every board debug command in `commands:` |
| `sts dash` | Web dashboard: live sensors, readings log, tests, config |
| `sts term` | Serial terminal, logged to `debug_log/` |
| `./sim` | The simulated board, no hardware: `./sim` (dashboard), `./sim term` (type at it), `./sim run cmd`, `./sim com COM11` |
| `sts packs` | Lists the shared driver command packs |
| `sts proto` | Protobuf terminal: wraps commands in SoarProto, shows bytes, expected vs actual |
| `sts run proto --destructive` | Every named protobuf message in `proto.messages:` as a test |
| `sts run -- -x -v` | Passes anything after `--` to pytest |

Reports go to `test-reports/`: JUnit XML (for CI) and `last_run.json`, which holds
every measured value.

## Web dashboard (`sts dash`)

**Quick start:** run `./sts` (or `./soar-test/sts` from the board repo) with no arguments. If
the dashboard sources changed since the last build it runs `npm install` / `npm run build`
first (needs Node.js; `--no-build` skips it). The dashboard opens; pick the board's COM port at the top (it's remembered), then press
**▶ Run all tests**. The small menu next to it chooses whether "all" also includes
destructive (erase flash, reset), manual (valves, CAN, rocket state) and slow tests.

A local web page for the bench, built with Svelte. It has five parts:

- **All sensors:** live cards for every sensor (values, a sparkline, ok / alarm / stale)
  and a readings log of every sample from every sensor. You can filter the log by sensor
  and export it as CSV.
- **One tab per sensor** (`imu`, `baro`, …): a live chart with channel toggles and a time
  window, min / max / mean / noise per channel, alarm limits, this sensor's test limits,
  and its test results.
- **Tests:** every case grouped by suite. Select tests and run them with live progress,
  stop a run, and pick a profile and gates. Click a test to change its inputs and
  expected values. Profiles, the default selection and the board commands (`commands:`)
  are all editable here too.
- **Terminal:** a live UART view with `>` / `<` markers and a box to type commands.
- **Proto:** the protobuf terminal (see below): type `PBB_OPEN_MEV`, see the message,
  the bytes and the expected reaction before sending; after sending, every expectation
  gets a ✓ / ✗. Live protocol-UART traffic (sys_state, pressures, temperatures) below.

The Tests and Terminal pages also have **quick test buttons**: UART, Flash, Sensors,
Board commands and Protobuf, each showing its last result. Tick "allow flash
write/erase & valves" to include `flash.write` / `flash.erase` / `flash.rw` and the
valve messages.

**Saving:** changes are saved to `soartest.dashboard.yaml` next to `soartest.yaml`.
Sections in that file replace the same sections of `soartest.yaml`, so `./sts run`
uses them too. Live readings are also written to
`debug_log/<time>_readings.csv`.

**Updating after edits or pulls:** run `update.cmd` (Windows) or `./update` (macOS / Linux / Git Bash)
to reinstall the Python package into `.venv` and rebuild the dashboard (`npm install` + `npm run build`).
Pass `--pull` to run `git pull --ff-only` first. On macOS, you can also double-click
`macos/update.command`, `macos/sts.command`, or `macos/sim.command` directly from Finder.

```sh
./update                         # Windows: update.cmd (add --pull to git pull first)
./sts dash                       # opens http://127.0.0.1:8765
./sts dash --port sim            # try it without a board
./sts dash --host 0.0.0.0        # let other laptops on the bench Wi-Fi open it
```

The backend is part of `soartest` and uses only the Python standard library. It owns
the serial port, so close Termite or `sts term` first. When you work on the UI,
`npm run dev` in `dashboard/` runs the page with hot reload against a running `./sts dash`.

## From a serial terminal (`sts term`, Termite, PuTTY)

`sts term` works like Termite, but it also saves the whole session to
`debug_log/`, with a timestamp on every line:

```
./sts term                  # uses target.port from soartest.yaml (auto = first ST-Link)
./sts term --port COM5
```

```
2026-10-10 15:03:50.583 # opened COM5 (term)
2026-10-10 15:03:50.583 > run sensor.read dev=baro
2026-10-10 15:03:50.601 < sensor.read[baro] ........... PASS  (12 ms)
2026-10-10 15:03:50.601 <     pressure_pa    = 88407.7161
2026-10-10 15:03:58.112 # closed
```

`>` is a line sent to the board, `<` is a line received from it, and `#` is a note from
the tool. Each session gets its own file, named `<date>_<time>_<command>_<port>.log`.
`sts run` and `sts list` log the same way, so failed CI runs leave the raw UART
traffic behind. Set `debug_log:` in `soartest.yaml` to change the folder, or
`debug_log: false` to turn logging off.

Plain Termite or PuTTY also work at **115200 8N1**. In Termite, set "Append CR-LF"
and turn local echo on. They won't write this log, though.

```
help                           commands
devices                        sensors and flash chips on this board
list / list sensor             tests
help sensor.read               inputs, devices, expected outputs
run sensor.whoami              one test on every sensor
run sensor.read dev=baro       one test on one device
imu.read                       same thing, shorter: <device>.<test>
baro.whoami / nor.id / imu.write reg=0x10 val=0x40
run baro                       every test on the barometer
run flash.read addr=0x0 len=64
run flash.write dev=nor data=deadbeef     (writes! erases the sector first)
run all                        everything; destructive/slow tests need force=1
```

The board checks each result and prints PASS or FAIL with the reason:

```
sensor.read[baro] ........... PASS  (12 ms)
    pressure_pa    = 88406.5234
    temp_c         = 22.5079
sensor.whoami[mag] .......... FAIL  (1 ms)
    id             = 0                       x expected ==1
---- 17 passed, 1 failed, 0 skipped, 4 gated (force=1 to include) ----
```

The terminal uses the limits in the firmware tables. `soartest.yaml` overrides
only apply through `sts`. Only one program can have the COM port open, so close
the terminal before running `sts`.

## The simulator from a terminal (`sts sim`)

`--port sim` is a simulated board written in Python (`soartest/sim.py`, plus
`sim_proto.py` for the protocol UART). It answers like the real firmware: the test
shell, `imu.read`, DebugTask commands (`sysinfo`, `ptc`, `openMEV`…) and SoarProto
frames. `--port sim-c` runs the real `sts.c` compiled for your PC instead (needs gcc).

It answers the debug commands in **your** board's commands file (each pack has a `sim:`
reply), so on DAQ `baro1` prints a pressure and `flash_test` runs a fake self test.

`./sim` is the short way in (from the board repo root, or `./soar-test/sim`):

```sh
./sim                  # dashboard on the simulator (same page as ./sts)
./sim term             # type at it right here, like Termite (exit to quit)
./sim run cmd          # every board command test; add --destructive --manual for all
./sim list             # what tests exist
./sim proto            # protobuf terminal
./sim tcp              # PuTTY: Connection type "Raw", localhost, port 7000
./sim help
```

In cmd / PowerShell use `sim.cmd` the same way.

**Real Termite** needs a COM port. Install the free [com0com](https://sourceforge.net/projects/com0com/)
virtual null-modem, which creates a linked pair (e.g. `COM10` ⇄ `COM11`):

```sh
./sts sim --com COM11           # the simulated board sits on COM11
                                # Termite: open COM10, 115200, Append CR-LF
./sts sim --com COM11 --proto-com COM13     # also the protocol UART (pair COM12 ⇄ COM13)
./sts proto --port COM10 --proto-port COM12 # protobuf terminal against the simulated board
```

Everything typed and printed is logged to `debug_log/<time>_sim_<port>.log`.

## Protobuf terminal and tests (`sts proto`, `proto:`)

PlumbingBayBoard takes SoarProto commands on its protocol UART (USART1 "Conduit_DMB",
**57600 8N1**). That's a separate UART from the debug one, so you need a USB-UART
adapter on it. Every frame is built like this (from `SoarProto/ProtocolTask.cpp`):

```
COBS( [msg id 1 B] [protobuf payload] [CRC16-XMODEM over id+payload, 2 B little endian] ) 00
      2 = ControlMessage   3 = CommandMessage   4 = TelemetryMessage
```

`sts proto` reads the `.proto` files from your repo (`proto.schema`), so new messages
work without touching the tool. Type what you want to send:

```
proto> PBB_OPEN_MEV                              any enum value: the message is filled in
proto> open_mev                                  a named message from soartest.yaml
proto> CommandMessage pbb_command=PBB_CLOSE_MEV source=NODE_RCU
proto> ControlMessage {"ping": {"ping_ack_id": 7}}
proto> PBB_CLOSE_MEV corrupt=crc                 break it on purpose: crc | cobs | short
proto> hex 03 08 04 00                           raw bytes
```

It prints what was sent (fields, protobuf bytes, the frame), what came back on **both**
UARTs, and checks it against what the firmware should do:

```
sent     CommandMessage source=NODE_DMB target=NODE_PBB message_id=MSG_COMMAND source_sequence_num=1 pbb_command{command_enum=PBB_OPEN_MEV}
  protobuf  08 04 10 05 18 03 20 01 32 02 08 01
  frame     id=03 | payload | crc=34CC -> COBS -> 00
  wire      10 03 08 04 10 05 18 03 20 01 32 02 08 01 cc 34 00  (17 bytes)
observed (604 ms)
  debug  < PROTO-INFO: Received PBB Command Messageclosed
expected (from firmware)
  PASS  debug UART shows: Received PBB Command Message  (seen)
  PASS  reply frame: none  (no reply)
  LOOK  board does: MEV servo OPENS (TIM8 CH4, CCR4=109) ...  (check by eye)
PASS
```

What the firmware does, and so what is expected (`protolink.predict()`):

| You send | Debug UART | Reply frame | Board |
|---|---|---|---|
| `PBB_OPEN_MEV` / `PBB_CLOSE_MEV` from NODE_DMB to NODE_PBB | `PROTO-INFO: Received PBB Command Message` | none (PBB doesn't ACK) | MEV moves |
| same, from another source or to another target | nothing | none | ignored |
| a DMB / RCU / SOB command | nothing | none | ignored |
| a Control or Telemetry message | nothing | none | ignored (empty handler) |
| bad CRC | `Message Checksum Invalid!` | ControlMessage nack | rejected |
| bad COBS | `COBS Decode Failed` | ControlMessage nack | rejected |
| fewer than 4 bytes | nothing | none | dropped |

The board also sends `sys_state` and pressure / temperature telemetry about once a second.
Those are shown separately and never count as a reply.

Named messages in `soartest.yaml` become terminal shortcuts, dashboard buttons and
tests (`sts run proto`). Anything you don't specify is taken from the table above:

```yaml
proto:
  port: COM8                # the USB-UART on USART1
  baud: 57600
  schema: Components/SoarProtocol/SoarProto
  as: NODE_DMB              # we act as the DMB
  to: NODE_PBB
  messages:
    valves:
      destructive: true     # moves the MEV: needs --destructive
      open_mev:  PBB_OPEN_MEV
      close_mev: {send: PBB_CLOSE_MEV, debug: "Received PBB Command Message", reply: none}
    robustness:
      bad_crc:      {send: PBB_CLOSE_MEV, corrupt: crc}   # expects "Checksum Invalid" + NACK
      wrong_source: {send: PBB_OPEN_MEV, as: NODE_RCU}    # expects: ignored
```

`debug:` is text that must appear on the debug UART, `debug_not:` text that must not,
`reply:` is `none`, `ack`, `nack` or a frame kind like `TelemetryMessage.presspbb`, and
`effect:` is shown to the person at the bench. With `--port sim` the protocol UART is
simulated too, so all of this runs without hardware (and in CI).

> **Firmware note:** `MEV.cpp` prints `closed` in `OpenMEV()` and `opened` in
> `CloseMEV()`. The labels are swapped. The simulator copies that on purpose.

## Automatic setup

Every `./sts` run reads the board's `Components/**/DebugTask.cpp` and makes a test for each
debug command (`commands: {auto: true}`, the default):

- known commands use the shared packs (`sysinfo`/`sysreset` -> system, `profile` -> profiler,
  `sensors` -> polling_task, `flash_test` -> flash_mx66)
- any other command expects the first text it prints, or just that it isn't rejected
- reset/erase commands are gated *destructive*; valves, rocket state, CAN and GPIO are *manual*
- commands that never return, stream (dump) or take arguments are left out

The result is in `test/commands.auto.yaml`. Your own commands file always wins: an auto test
for a command you already test is dropped, and `auto: {skip: [cmd, ...]}` leaves commands out.

If the firmware has no profiler yet, `./sts` adds it by itself (`auto_profiler: false` in
soartest.yaml turns that off; `./sts setup-profiler` does only this step). It copies the fixed `ProfilerTask` + `RunTimeStatsTimer.c` into
`SoarOS/Profiler` and edits `FreeRTOSConfig.h`, `SystemDefines.hpp`, `main_system.cpp`,
`DebugTask.cpp` and `.cproject`. It is safe to run again; check `git diff`, rebuild and flash.


DAQ and FCB run the SoarOS profiler task (`SoarOS/Profiler`). Debug command `profile`
starts it, `stop profiling` stops it; while on it prints every 2 s:

```
Task Name, Task State, Task Priority, Stack High Water Mark (words), Task CPU Usage

IDLE, Ready, 0, 103, 88%
CANTask, Blocked, 2, 53, 3%
Tmr Svc, Blocked, 2, 965, <1%

Free Heap (bytes), Min Ever Free Heap (bytes)
19296, 18640
```

CPU % is FreeRTOS run-time stats (share since boot). The stack column is the least stack the
task has ever had left. The run-time counter is `SoarOS/Profiler/RunTimeStatsTimer.c`: the
Cortex-M7 cycle counter scaled to 20 kHz, so the README's spare hardware timer and CubeMX
change aren't needed. Enabled in `Core/Inc/FreeRTOSConfig.h` (`USER CODE BEGIN Defines`,
`configGENERATE_RUN_TIME_STATS 1`; set it to 0 to compile the profiler out).

The dashboard's **Profiler** section sends `profile`, reads one table and sends
`stop profiling` (or repeats every 3 s); stacks under 256 B are red. Its **Graph** tab plots
CPU % per task and the heap over the samples taken. The `profiler` pack
makes it a test (`cmd.system.profile`) that fails if the heap ever dropped under 1 KB
(`with: {min_heap: ...}`).

## Board commands from driver packs (`use:`)

Boards name their debug commands differently (DAQ `baro1`, PBB `ptc`), but the same
driver code prints the same output. A **pack** (`soartest/packs/*.yaml`) describes one
driver's output once, including numbers to pull out and check. A board's commands file
only says which of its commands triggers each pack:

```yaml
# DAQBoard/test/commands.yaml        (soartest.yaml:  commands: test/commands.yaml)
not: "unknown command"
use:
  - system                                    # sysinfo (heap >= 1024), sysreset, unknown command
  - pack: baro_ms56xx                         # MS5607 / MS5611 tasks
    as: baro07                                # -> test cmd.baro07.read
    with: {cmd: baro1, label: Baro07, pressure_check: "pressure > 0"}
  - pack: mag_mmc5983
    with: {cmd: mag}
  - pack: flash_mx66                          # flash_test self test; flash_clear (destructive)
  - rocket_state                              # launch / coast / ... (manual)
can:                                          # board-only commands, normal syntax
  airbrakes: "Sending CAN"
```

| Pack | Driver code | Tests |
|---|---|---|
| `system` | SoarOS DebugTask | sysinfo (heap value), rejects_garbage, sysreset |
| `baro_ms56xx` | MS5607Driver / MS5611Driver | read: parses `pressure`, `temp`, checks `pressure_check` |
| `mag_mmc5983` | MMC5983MA_SPI | read: parses scaled `x`, `y`, `z` |
| `imu` | LSM6DSO / IMU32 tasks | read |
| `flash_mx66` | Flash/FlashTask + LoggingService | selftest (erase/write/verify must say OK), clear |
| `rocket_state` | PollingTask | launch, coast, recovery, land, abort |
| `pt_tc` | PT / thermocouple tasks | pressure_transducer, thermocouple |
| `polling_task` | PollingTask `PRINT_SENSORS` (debug `sensors`) | one reply → live cards baro07, baro11, imu16, imu32, mag |

Another board with the same drivers copies those `use:` lines and changes `cmd` /
`label`. A new driver gets a new pack: copy one, change the text and `values:`. Put
board-private packs in `<board>/test/packs/`. `sts packs` lists them all with their
params. The dashboard's command editor shows the expanded result; saving from there
writes the expanded tree to `soartest.dashboard.yaml`.

Leaf settings added for this: `values:` (name → regex with one number group, shown in
the results), `check:` (limits on those values, same syntax as test limits), `sim:`
(what the simulator replies) and `live: true` (the dashboard polls it as a sensor; value
names like `baro07.pressure` split one command into several sensor cards).

## Testing the board's own commands (`commands:`)

The board's existing debug commands (PlumbingBayBoard's `DebugTask`: `sysinfo`,
`ptc`, `tct`, `openMEV` …) are tested from `soartest.yaml`. You don't write any code
for them. Each entry is a command name and the reply you expect. Group commands into
blocks, nested as deep as you like:

```yaml
commands:
  not: "unknown command"          # applies to everything below
  timeout_ms: 500

  system:
    sysinfo:  "Current System Heap Use"        # name: expected reply
    blinkled: "LED blink"
    rejects_garbage: { send: bogus123, expect: "unknown command", not: [] }
    sysreset: { expect: "reset requested", reboots: true, destructive: true }

  sensors:
    ptc: "Pressure Transducer"
    tct: "Thermocouple"

  valves:
    manual: true                  # whole block gated: moves hardware
    openMEV:  {}
    closeMEV: {}
```

- **Names:** each command becomes a test named `cmd.<block>.<name>`. `sts run cmd`, `sts run cmd.sensors` and `sts run sysinfo` all work.
- **Settings:** `send` (the text to send, default is the name), `expect` (text or regex, or a list), `not`, `timeout_ms`, `manual`, `destructive`, `slow`, `reboots` (wait for the board to answer again), `wait_ms`, `help`.
- **Inheritance:** a setting on a block applies to every command inside it. `not: []` turns an inherited `not` off.
- **Matching:** checks are case-insensitive. A command with no `expect` passes as long as the board doesn't reject it.

A failure shows what was sent, what was wanted and the full reply:

```
command check failed: no reply matching /PT2:/
  sent:   'ptc'
  wanted: send "ptc" · expect /PT2:/ · not /unknown command/
  reply (500 ms):
    | Debug 'Pressure Transducer' Sample and Output Received
    | PT1: 14.7 psi
```

On the board, `DebugTask` keeps the UART. It passes test-shell lines to
`sts_try_handle_line()` and handles everything else itself, as before.
[`examples/soar-repo/firmware/test/debugtask_hook.md`](examples/soar-repo/firmware/test/debugtask_hook.md)
shows the three-line change.

## Adding a one-off test

For anything that isn't a sensor or a flash chip:

```c
STS_TEST(pyro_cont, "pyro.continuity",
         "channel:u32=0",                 // inputs + defaults
         "ohms in [0.5,5.0]",             // expected outputs
         200, STS_F_MANUAL, "E-match continuity (no firing)")
{
    float r;
    STS_CHECK_OK(pyro_measure(sts_arg_u32(ctx, "channel"), &r));
    sts_val_f32(ctx, "ohms", r);
    return STS_PASS;
}
```

Rebuild the test firmware. On the next run the host finds the new test by itself.

Expectation syntax: `==` `!=` `<` `<=` `>` `>=`, `x in [lo,hi]`, `x in {a,b}`,
`x~regex`, `status==SKIP`. Separate clauses with `;`. Hex values like `0x6C` work.

## Developing the framework itself

```sh
pip install -e .[can] && pytest tests && soartest run --port sim --destructive --slow
# with a C toolchain, tests/ also checks the Python sim matches the C suites (--port sim-c)
```

See [DESIGN.md](DESIGN.md) for the architecture.

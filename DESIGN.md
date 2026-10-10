# soar-test design

Visual version: [`docs/framework-map.html`](docs/framework-map.html) (open in a browser), with diagrams in [`docs/`](docs/).

## Goals

- **One command.** `sts run` handles setup, test, and reports. Building and programming the test firmware stays in your existing toolchain. A new
  member should get a green run in under 5 minutes.
- **Adding tests is cheap.** A new peripheral test is one C block. The host needs no
  edits, no registration table, and no YAML.
- **Configurable without reflashing.** Inputs, expected outputs, which suites run, and
  gating are all set in YAML or CLI flags.
- **A drop-in submodule.** No SOAR-specific code lives in the submodule. SOAR code
  connects to it in exactly one file (`sts_board.c`: the device tables plus a few hooks).
- **Runs without hardware, on any OS.** `--port sim` is a pure-Python simulated
  board, so it needs only Python and works on Windows. `--port sim-c` builds the real
  on-target C code for the PC with mock drivers. CI runs both, and a test fails if
  the two disagree.

## Architecture

```
 SOAR repo                                         tools/soar-test (submodule)
 ─────────                                         ──────────────────────────
 soartest.yaml ─────────────┐
 hil/*.py (scenarios/hooks) │       ┌──────────── HOST (Python) ─────────────┐
                            └──────►│ cli → config → transport (serial|sim)  │
                                    │      dut: hello / list / run           │
                                    │      selection: include/exclude/gates  │
                                    │      expect: host-side checks          │
                                    │      hooks: CAN adapter, GS radio, ... │
                                    │      pytest plugin → JUnit + JSON      │
                                    └───────────────┬────────────────────────┘
                                         debug UART │ "sts run sensor.read dev=baro"
                                    ┌───────────────▼────────────────────────┐
 firmware/test/main_test.c ────────►│ TARGET (C, test firmware only)          │
 firmware/test/sts_board.c ───────►│ sts.c   shell + registry (linker sect.) │
                                    │ suites/ uart flash sensors comms sys    │
                                    │ sts_drivers.h  ← the only coupling      │
                                    │ port/   STM32 HAL + FreeRTOS            │
                                    └─────────────────────────────────────────┘
```

## Key decisions

**1. Self-describing tests.** Each `STS_TEST()` puts a descriptor (name, inputs with
defaults, expected outputs, timeout, flags, help) in the `sts_tests` linker section.
`sts list` sends all descriptors to the host, and the pytest plugin creates one case
for each. This is the "debug help function" idea: the firmware is the single source
of truth for what can be tested and what counts as a pass.

**2. The board measures and the host judges.** The firmware reports raw values
(`@V pressure_pa=88406.5`). The host checks them against expectations. This means
limits can change per board or location (for example, Calgary is about 88 kPa) through
`overrides:` without reflashing, and every measured value is logged even when the
test passes. That gives the team trend data for free.

**3a. Two front ends, one firmware.** A human in Termite types `run sensor.read`
and gets readable output. The board then checks the results against `expect`
itself, using the same syntax as the host; on the board, `~` means substring
match. The runner sends `sts run sensor.read dev=baro` and gets `@`-tagged JSON. The
`sts ` prefix is the only thing that tells the two apart, so the bench terminal
and CI exercise exactly the same test code.

**3. The protocol is line-based and tolerates log output.** Only lines that start with
`@X ` count, so the test shell can share the debug UART with normal logs. It needs no
float printf, no malloc, about 2 KB of flash, and one FreeRTOS task.

| Line | Meaning |
|---|---|
| `@H {proto,fw,board,n}` | Handshake |
| `@T {name,args,expect,help,timeout,flags}` | One descriptor |
| `@E {n,nd}` | End of list. The host checks both counts to catch UART overruns. |
| `@V {k,v}` | One measured value |
| `@L {m}` | Log line |
| `@D {class,name,part,expect}` | One device-table row (after the `@T` lines) |
| `@R {name,dev,status,ms,msg}` | Result: PASS, FAIL, SKIP, or ERROR. The host adds TIMEOUT. |

**4. Missing pieces SKIP, they don't break the build.** The device tables and
one-off driver hooks have weak defaults (empty tables, stubs returning
`STS_ENOTIMPL`). A table field left as NULL or 0 makes only the tests that need it
SKIP. One firmware build covers every SOAR revision; the tables differ, the tests
don't.

**5. Gating flags instead of separate suites.** `DESTRUCTIVE` (flash erase), `SLOW`,
`MANUAL` (jumpers, e-matches) and `HOST` (needs an adapter) tests are always
discovered. They run only when enabled in config or by flag, or when you name the test
explicitly (for example `sts run flash.rw`).

**6. Host hooks for things the board cannot verify alone.** A hook is a Python
generator that runs before and after a board test. CAN uses it like this:

- `can.loopback`: on-target only (internal loopback mode)
- `can.tx`: the board transmits, and the host's python-can adapter checks the
  frame's ID and payload
- `can.rx`: the host transmits while the board waits, and the board reports what it
  received

The same pattern covers a ground-station radio, a programmable PSU, or a logic analyzer.

**7. Built on pytest.** Running inside pytest gives JUnit output, `-x`, `-k`, and
`--lf` for free. Multi-step scenarios go in `hil/*.py` and use the same `dut` fixture.

**Board command tests (`commands:`).** The board's existing debug commands are
tested from YAML: a name, the reply expected, and optional settings, grouped into
nested blocks whose settings apply to everything inside them. They run host-side
over the same transport and log, as `cmd.<block>.<name>` cases. On the board,
`sts_try_handle_line()` lets an existing command task (DebugTask) keep the UART. It
claims only test-shell lines and passes everything else through untouched.

## Generic tests + device tables

Tests are written once against a small device interface, not once per chip.
`sts_board.c` holds two tables:

- `STS_SENSORS`: each row gives a name, register read/write functions, the ID
  register and value, a safe write register, a `sample()` function with channel
  names, and an `expect` for the channels.
- `STS_FLASHES`: each row gives a name, the JEDEC ID, the sector size, a scratch
  address, and id/read/write/erase functions.

The board reports its tables in `sts list` (`@D` lines). The host then expands each
generic test into one case per device, e.g. `sensor.read[imu]` and
`sensor.read[baro]`. Results, overrides and selection all work at that level, and
patterns can name the suite, the test, the device or the exact case.

| Test | Expected by default |
|---|---|
| `sensor.whoami` | `id_match==1` |
| `sensor.read` | the device's own `expect` |
| `sensor.reg` | (none; for debugging) |
| `sensor.write` | `match==1; restored==1` |
| `flash.id` | `id_match==1` |
| `flash.read` | `bytes>=1` |
| `flash.erase`* | `blank_errors==0` |
| `flash.write`* | `mismatch==0` |
| `flash.rw`* | `blank_errors==0; mismatch==0; crc_match==1` |
| `flash.speed`*‡ | `write_kbps>=100; read_kbps>=1000` |
| one-off: `uart.*`, `can.*`, `gps.nmea`, `radio.tx`, `sys.*` | per test |

\* destructive (only inside each chip's `test_addr` scratch area)  ‡ slow

## Configuration precedence

firmware defaults → `soartest.yaml` → `profiles.<name>` (replaces `suites:`) →
`overrides:` per test/glob → CLI (`--port`, `--set`, `--expect`, gate flags).

## Out of scope / next steps

- On-target timeouts. The host enforces the timeout and drains late output. A
  watchdog-based abort in `sts.c` could come later.
- Parallel boards. Run one `sts` per port today. Adding `--port` lists with xdist
  would be easy.
- Power and current measurement hooks (PSU over SCPI) for a sleep-current test.
- A flight-log replay suite that feeds recorded sensor data into the UKF through a
  `sim.*` test.

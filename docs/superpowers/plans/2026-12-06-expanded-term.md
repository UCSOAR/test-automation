# Expanded Browser Terminal & Per-Component Logging Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Upgrade the `sts` browser terminal with `UART-SerialTerminal` features (colorization, `h` auto-discovery, `:control` commands, COM port pause/release, LCP+Tab completion, deduplicated history, fzf-style fuzzy history search, live profiler interception into `Profiler.svelte`, tagging, and hex/struct decoding) plus per-session suite and component log files in `debug_log/`.

**Architecture:** Extend `soartest/seriallog.py` to write session folders with lazy suite-level and component-level log files while staying backwards-compatible with `SerialLog`. Add `soartest/term_features.py` for command scraping and streaming profiler interception, wire new endpoints and monotonic line IDs into `soartest/dashboard_server.py`, and upgrade `dashboard/src/pages/Term.svelte` with focused Svelte 5 sub-components (`TermHistory.svelte`, `HexDecoder.svelte`) and pure JS helpers (`termUtils.js`).

**Tech Stack:** Python 3.9+ stdlib (`pyserial`, `pyyaml`, `pytest`), Svelte 5, Vite 6, Node.js (`node --test` for pure JS utility tests).

**Spec:** [2026-12-06-expanded-term-design.md](file:///run/media/JADMC/6206949806946F33/Users/eljav/Documents/SOAR/2026/test-automation/docs/superpowers/specs/2026-12-06-expanded-term-design.md)

## Global Constraints

- Windows-native Python 3.9+ stdlib + existing dependencies (`pyserial`, `pyyaml`, `pytest`); zero new Python or npm packages.
- All generated log filenames must be Windows-safe (`[a-z0-9_-]`, no `:`, `*`, `?`, `<`, `>`, `|`).
- `SerialLog` must retain `.path`, `.tx(line)`, `.rx(line)`, `.note(text)`, and `.close()` for backwards compatibility with `sts run`, `sts term`, and `tests/test_framework.py`.
- Preserve `store.svelte.js`'s non-reactive ring-buffer + throttled `app.tick` performance model.
- Reuse existing `Plots.svelte` and `Profiler.svelte` views without duplicating them.
- No Vim mode and no AndreyOS integration.
- One clean, tested commit per task on branch `Javier/expanded-term`.

## Review Focus

1. **Windows-unsafe component names or empty prefixes** (e.g., `[COM12:err]` or `[INFO]`): sanitizer must produce safe filenames and skip generic severity tags (`INFO`, `WARN`, `WARNING`, `ERROR`, `DEBUG`, `SYSTEM`, `PASS`, `FAIL`, `OK`).
2. **Interleaved/partial profiler output**: if `profile` starts streaming and is interrupted by non-profiler lines or a reset before the `Free Heap` row, `ProfilerInterceptor` must not swallow normal terminal output indefinitely.
3. **Port pause/resume while polling or on `sim` transport**: pausing must stop sensor polling cleanly, release the handle without closing `SerialLog`, reject `send()` with a clear error while paused, and restore prior polling state on resume.
4. **Malformed or odd-length hex / truncated struct input**: `HexDecoder` and `decodeStruct` must report a clear inline error instead of throwing `RangeError` or crashing Svelte rendering.
5. **High-rate RX bursts & Windows timestamp collisions**: monotonic line `id`s must keep tags attached to the exact line even when multiple lines share the same millisecond timestamp, and `tokenizeTelemetry` must not choke on long lines or ANSI escape codes.

---

## File Map

- Modify: `soartest/seriallog.py` — session folder layout, lazy suite channel logs, component router, `channel()` context manager, `tag()` helper.
- Create: `soartest/term_features.py` — `scrape_soar_commands`, `collect_commands`, `ProfilerInterceptor`.
- Modify: `soartest/dashboard_server.py` — monotonic line IDs, `SerialLog` channel/component context wiring, `h` auto-discovery, live profiler SSE forwarding, `pause_port()`/`resume_port()`, `/api/pause`, `/api/resume`, `/api/discover`, `/api/tag`.
- Create: `dashboard/src/lib/termUtils.js` — `stripAnsi`, `tokenizeTelemetry`, `longestCommonPrefix`, `tabComplete`, `pushHistory`, `fuzzyFilter`, `parseHexBytes`, `decodePrimitives`, `decodeStruct`.
- Modify: `dashboard/src/lib/api.js` — add `pause`, `resume`, `discover`, `tag`.
- Modify: `dashboard/src/lib/store.svelte.js` — handle `profiler` and `tag` SSE events, store `app.profiler` and `app.tags`.
- Modify: `dashboard/src/pages/Profiler.svelte` — react to live intercepted `app.profiler` updates from the terminal.
- Create: `dashboard/src/lib/TermHistory.svelte` — `fzf`-style fuzzy history search panel with highlighted match indices and keyboard navigation.
- Create: `dashboard/src/lib/HexDecoder.svelte` — hex/struct decoder panel (LE/BE primitives, ASCII, binary, custom struct format).
- Modify: `dashboard/src/pages/Term.svelte` — split-pane terminal UI, SOAR colorization, clickable hex tokens, LCP+Tab completion, `:control` commands, tagging, port pause/resume, display freeze, profiler spam hiding, expand toggle.
- Create: `tests/test_seriallog.py`, `tests/test_term_features.py`, `tests/test_dashboard_term.py`, `dashboard/src/lib/termUtils.test.mjs`.

---

### Task 1: Per-Session & Per-Component Logging (`soartest/seriallog.py`)

**Files:**
- Modify: `soartest/seriallog.py`
- Test: `tests/test_seriallog.py`

**Interfaces:**
- Consumes: `cfg` dict from `soartest/config.py` (`debug_log`, `_root`, `commands`).
- Produces:
  - `SerialLog(folder, tag, port, known_components=None)` with:
    - `.session_dir: Path` — `folder/<stamp>_<tag>_<safe_port>`
    - `.path: Path` — `session_dir / "all.log"`
    - `.channel(name: str, component: str | None = None)` — thread-safe context manager routing writes to `<name>.log` (one of `terminal`, `tests`, `sensors`, `profiler`, `proto`) and optionally `components/<component>.log`
    - `.tx(line: str, channel: str | None = None, component: str | None = None) -> str | None` (returns resolved component name or `None`)
    - `.rx(line: str, channel: str | None = None, component: str | None = None) -> str | None`
    - `.note(text: str, channel: str | None = None, component: str | None = None) -> None`
    - `.tag(label: str, line: str = "", component: str | None = None) -> None`
    - `.detect_component(line: str, explicit: str | None = None) -> str | None`
    - `.active_files() -> list[str]` (relative paths inside `session_dir`)
    - `.close() -> None`
  - `open_log(cfg: dict, tag: str, port: str, known_components: set[str] | None = None) -> SerialLog | None`

- [ ] **Step 1: Write failing tests in `tests/test_seriallog.py`**

Cover:
- `test_session_dir_and_backwards_compat`: `SerialLog` creates `<stamp>_<tag>_<port>/all.log`, `.path` points to `all.log`, `tx`/`rx`/`note`/`close` write timestamped `>`, `<`, `#` lines to `all.log`.
- `test_lazy_channel_logs`: writing under `with log.channel("tests"):` creates `tests.log` without creating unused `sensors.log` or `profiler.log`.
- `test_component_routing_prefix_and_sticky`: `[IMU] ax=0.01` routes to `components/imu.log`; `tx("bq_cells")` routes to `components/bq.log` and subsequent RX `"Cell 1: 3700 mV"` within sticky window also routes to `components/bq.log`.
- `test_ignore_severity_prefixes_and_sanitize_windows_names`: `[INFO]`, `[ERROR]`, `[WARN]`, `[DEBUG]`, `[SYSTEM]` do not create component files; unsafe names like `[COM12:err*]` sanitize to `com12_err`.
- `test_tag_writes_to_all_terminal_and_component`: `log.tag("boot-ok", "Cell 1: 3700 mV", component="bq")` writes `# TAG [boot-ok]` to `all.log`, `terminal.log`, and `components/bq.log`.

- [ ] **Step 2: Run tests to verify they fail**

Run: `pytest tests/test_seriallog.py -v`
Expected: FAIL (missing `session_dir`, `channel`, `tag`, component routing).

- [ ] **Step 3: Implement session & component logging in `soartest/seriallog.py`**

Implement `SerialLog` using `threading.RLock` + `threading.local()` stack for active `(channel, component)` context, lazy file handles dict `self._files`, `_sanitize_name(name)` stripping non-`[a-z0-9_-]`, severity-tag ignore set, `known_components` matching (from `cfg["commands"]` groups + device names + default SOAR prefixes `imu, baro, highg, mag, radio, nor, flash, bq, fs, gps, can, uart, sys, proto`), and 1.5 s TX-to-RX component stickiness for `terminal` channel. Update `open_log()` to extract known component names from `cfg`.

- [ ] **Step 4: Run tests to verify they pass**

Run: `pytest tests/test_seriallog.py tests/test_framework.py -v`
Expected: PASS (all new and existing tests green).

- [ ] **Step 5: Commit**

```bash
git add soartest/seriallog.py tests/test_seriallog.py
git commit -m "feat(seriallog): add per-session suite and component log routing"
```

---

### Task 2: Terminal Backend Helpers (`soartest/term_features.py`)

**Files:**
- Create: `soartest/term_features.py`
- Test: `tests/test_term_features.py`

**Interfaces:**
- Consumes: `soartest/profiler.py` (`HEADER`, `HEAP_HEADER`, `_ANSI`, `_HEAP`, `parse`), `soartest/commands.py` (`parse`).
- Produces:
  - `scrape_soar_commands(text: str) -> set[str]`
  - `collect_commands(cfg: dict, tests: list, discovered: set[str]) -> list[str]`
  - `ProfilerInterceptor`:
    - `.feed(line: str) -> tuple[bool, dict | None]` — returns `(is_profiler_line, parsed_report_or_none)`
    - `.reset() -> None`

- [ ] **Step 1: Write failing tests in `tests/test_term_features.py`**

Cover:
- `test_scrape_soar_commands_rendered_and_source`: parses `sysinfo - System info`, `bq_cells - BQ76942: read cells`, `SOAR_PRINT("fs_test - run fs\\nfs_log - log\\n")`, ignores section headers like `-- DEBUG COMMANDS --` and invalid tokens with spaces.
- `test_collect_commands_merges_and_sorts`: merges discovered board commands, `soartest.yaml` command `send` strings, `sts` test names, standard commands (`help`, `devices`, `list`, `profile`, `stop profiling`), and `:control` commands (`:p`, `:r`, `:e`, `:c`, `:h`, `:tag`, `:decode`, `:discover`).
- `test_profiler_interceptor_complete_table`: feeds ANSI-prefixed `Task Name, Task State...` through `Free Heap...` and `19296, 18640`, verifies every table line returns `is_profiler_line=True`, final line returns parsed dict with `ok=True`, and subsequent normal line returns `(False, None)`.
- `test_profiler_interceptor_aborts_on_interrupted_stream`: feeds `Task Name, Task State...`, one task row, then 3 unrelated non-CSV lines; verifies interceptor resets cleanly and stops swallowing normal lines.

- [ ] **Step 2: Run tests to verify they fail**

Run: `pytest tests/test_term_features.py -v`
Expected: FAIL (`ModuleNotFoundError: No module named 'soartest.term_features'`).

- [ ] **Step 3: Implement `soartest/term_features.py`**

Implement `scrape_soar_commands` (matching `UART-SerialTerminal/core/src/serial_terminal.cpp` logic + allowing `.` in `sts` subcommands), `collect_commands`, and stateful `ProfilerInterceptor` (tracks `in_table`, `want_heap`, `non_matching_streak` abort threshold of 2 lines so interrupted streams never swallow normal traffic).

- [ ] **Step 4: Run tests to verify they pass**

Run: `pytest tests/test_term_features.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add soartest/term_features.py tests/test_term_features.py
git commit -m "feat(term): add command auto-discovery scraper and streaming profiler interceptor"
```

---

### Task 3: Dashboard Server Integration (`soartest/dashboard_server.py`)

**Files:**
- Modify: `soartest/dashboard_server.py`
- Test: `tests/test_dashboard_term.py`

**Interfaces:**
- Consumes: `SerialLog` from Task 1, `scrape_soar_commands`, `collect_commands`, `ProfilerInterceptor` from Task 2.
- Produces:
  - SSE `"line"` events: `{"type": "line", "id": int, "dir": ">" | "<", "text": str, "t": float, "component": str | None, "profiler": bool}`
  - SSE `"profiler"` events: `{"type": "profiler", ...parsed_report}`
  - SSE `"tag"` events: `{"type": "tag", "id": int, "label": str, "line_id": int | None, "line": str, "component": str | None, "t": float}`
  - `GET /api/state` additions: `commands: list[str]`, `port_paused: bool`, `log_dir: str | None`, `log_files: list[str]`, `tags: list[dict]`
  - `POST /api/pause` -> `{"ok": True, "port_paused": True}`
  - `POST /api/resume` -> `{"ok": True, "port_paused": False}`
  - `POST /api/discover` -> `{"ok": True, "commands": list[str], "added": int}`
  - `POST /api/tag` (`{label, line_id?, line?, component?}`) -> `{"ok": True, "tag": dict}`

- [ ] **Step 1: Write failing tests in `tests/test_dashboard_term.py`**

Using `Board(cfg, hub)` with `--port sim` (and `make_handler` or direct `Board` method calls):
- `test_monotonic_line_ids_and_state_fields`: verifies `Board.connect("sim")` populates `commands`, `log_dir`, `port_paused=False`, `tags=[]`, and sent/received lines carry strictly increasing `id`s.
- `test_pause_and_resume_port`: verifies `pause_port()` saves & disables `poll["enabled"]`, sets `port_paused=True`, rejects `send()` with `RuntimeError`, keeps `log` open, and `resume_port()` restores `port_paused=False` and `poll["enabled"]`.
- `test_live_profiler_interception_on_send`: feeding simulated `ProfilerTask` lines through the transport listener publishes a `"profiler"` event on `Hub` and marks those `"line"` events with `"profiler": True` while writing to `profiler.log`.
- `test_tag_creation_and_logging`: `board.add_tag("check1", line_id=3, line="Cell 1: 3700 mV", component="bq")` publishes `"tag"` event, appends to `board.tags`, and writes `# TAG [check1]` to `all.log`, `terminal.log`, and `components/bq.log`.
- `test_discover_commands`: `board.discover_commands()` scrapes commands from `h` reply and updates `state()["commands"]`.

- [ ] **Step 2: Run tests to verify they fail**

Run: `pytest tests/test_dashboard_term.py -v`
Expected: FAIL (missing methods/attributes on `Board`).

- [ ] **Step 3: Wire features into `soartest/dashboard_server.py`**

Update `Board`:
- Wrap `poll_loop` reads in `log.channel("sensors", component=dev)`, `run_tests` in `log.channel("tests", component=c.dev.name if c.dev else None)`, `/api/profile` in `log.channel("profiler")`, and `send()` in `log.channel("terminal")`.
- Add `_line_seq`, `_tag_seq`, `port_paused`, `_poll_was_enabled`, `discovered_commands`, `tags`, `profiler_interceptor`.
- In transport listener: run `ProfilerInterceptor.feed(line)` on `<` lines; if profiler line, log to `profiler` channel and if a complete report is returned publish `{"type": "profiler", **rep}`; detect component; emit `"line"` event with `id`, `component`, `profiler`.
- Also re-scrape commands passively if a user sends `h` in `send()` (or via `discover_commands()`).
- Implement `pause_port()`, `resume_port()`, `discover_commands()`, `add_tag()`, and HTTP routes `/api/pause`, `/api/resume`, `/api/discover`, `/api/tag`.
- Guard `send()` to return HTTP 409 with `"port is paused (run :r or Resume Port)"` when `port_paused` is True.

- [ ] **Step 4: Run tests to verify they pass**

Run: `pytest tests/test_dashboard_term.py tests/test_seriallog.py tests/test_term_features.py tests/test_framework.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add soartest/dashboard_server.py tests/test_dashboard_term.py
git commit -m "feat(dashboard): wire component logs, command discovery, profiler interception, port pause, and tags"
```

---

### Task 4: Frontend Terminal Utilities & Store/Profiler Wiring

**Files:**
- Create: `dashboard/src/lib/termUtils.js`
- Create: `dashboard/src/lib/termUtils.test.mjs`
- Modify: `dashboard/src/lib/api.js`
- Modify: `dashboard/src/lib/store.svelte.js`
- Modify: `dashboard/src/pages/Profiler.svelte`

**Interfaces:**
- Consumes: Task 3 SSE events (`line` with `id/component/profiler`, `profiler`, `tag`) and HTTP endpoints (`/api/pause`, `/api/resume`, `/api/discover`, `/api/tag`).
- Produces:
  - `termUtils.js`:
    - `stripAnsi(text: string) -> string`
    - `tokenizeTelemetry(text: string) -> Array<{type: 'err'|'warn'|'ok'|'hex'|'plain', text: string}>`
    - `longestCommonPrefix(list: string[]) -> string`
    - `tabComplete(input: string, commands: string[], cycleState: {prefix: string, matches: string[], index: number} | null) -> {value: string, matches: string[], cycleState}`
    - `pushHistory(history: string[], cmd: string, cap?: number) -> string[]`
    - `fuzzyScore(query: string, target: string) -> {score: number, indices: number[]} | null`
    - `fuzzyFilter(query: string, items: string[]) -> Array<{item: string, score: number, indices: number[]}>`
    - `parseHexBytes(input: string) -> {bytes: Uint8Array | null, error: string}`
    - `decodePrimitives(bytes: Uint8Array, littleEndian?: boolean) -> {len, u8, i8, u16, i16, u32, i32, f32, ascii, bits}`
    - `decodeStruct(bytes: Uint8Array, fmt: string) -> {fields: Array<{spec, offset, value}>, error: string}`
  - `api.js`: `pause()`, `resume()`, `discover()`, `tag(payload)`
  - `store.svelte.js`: `app.profiler`, `app.tags`

- [ ] **Step 1: Write failing Node unit tests in `dashboard/src/lib/termUtils.test.mjs`**

Using `node:test` and `node:assert/strict`:
- `tokenizeTelemetry`: classifies `ERR_I2C`, `HAL_ERROR`, `FAIL`, `WARN`, `HAL_BUSY`, `HAL_OK`, `PASS`, `0xDEADBEEF`, strips ANSI escapes cleanly.
- `tabComplete`: given `['bq_cells', 'bq_current', 'bq_connect', 'baro']`, Tab on `'bq'` completes to `'bq_'` (LCP) and returns all 3 matches; next Tab cycles `'bq_cells'` -> `'bq_connect'` -> `'bq_current'`.
- `pushHistory`: consecutive duplicate `'sysinfo'` is collapsed to one entry; non-consecutive `'sysinfo'`, `'baro'`, `'sysinfo'` keeps both.
- `fuzzyFilter`: `'bqc'` matches `'bq_cells'` with indices `[0, 1, 3]` and scores higher than looser matches.
- `parseHexBytes` & `decodePrimitives` & `decodeStruct`: parses `'0x01 0x02 0x03 0x04'` and `'deadbeef'`, decodes LE/BE `u16`/`u32`/`f32`, decodes `'<HB'` on `[0x34, 0x12, 0xFF]` -> `[0x1234, 0xFF]`, returns clean error on odd-length hex or truncated struct buffer.

- [ ] **Step 2: Run Node tests to verify they fail**

Run: `node --test dashboard/src/lib/termUtils.test.mjs`
Expected: FAIL (`ERR_MODULE_NOT_FOUND`).

- [ ] **Step 3: Implement `termUtils.js`, update `api.js`, `store.svelte.js`, and `Profiler.svelte`**

- Implement all exported functions in `dashboard/src/lib/termUtils.js`.
- Add `pause`, `resume`, `discover`, `tag` to `dashboard/src/lib/api.js`.
- In `dashboard/src/lib/store.svelte.js`: add `profiler: null` and `tags: []` to `app`; sync `app.tags` in `refresh()`; handle `case 'profiler': app.profiler = ev;` and `case 'tag': app.tags = [...app.tags, ev].slice(-200);` in `onEvent`.
- In `dashboard/src/pages/Profiler.svelte`: add `$effect` watching `app.profiler` so when a live intercepted profiler report arrives from the terminal (`ev.ok`), it sets `rep = ev; err = ''; record(ev);` automatically.

- [ ] **Step 4: Run Node tests and build check**

Run: `node --test dashboard/src/lib/termUtils.test.mjs && npm --prefix dashboard run build`
Expected: All Node tests PASS and Vite build succeeds.

- [ ] **Step 5: Commit**

```bash
git add dashboard/src/lib/termUtils.js dashboard/src/lib/termUtils.test.mjs dashboard/src/lib/api.js dashboard/src/lib/store.svelte.js dashboard/src/pages/Profiler.svelte
git commit -m "feat(dashboard): add terminal utilities and live profiler SSE integration"
```

---

### Task 5: Split-Pane Browser Terminal UI (`TermHistory.svelte`, `HexDecoder.svelte`, `Term.svelte`)

**Files:**
- Create: `dashboard/src/lib/TermHistory.svelte`
- Create: `dashboard/src/lib/HexDecoder.svelte`
- Modify: `dashboard/src/pages/Term.svelte`

**Interfaces:**
- Consumes: `termUtils.js`, `api.js`, `store.svelte.js` (`app.st.commands`, `app.st.port_paused`, `app.st.log_dir`, `app.tags`, `uartLines`).
- Produces: Complete upgraded browser terminal section inside `App.svelte` + rebuilt `dashboard/dist/`.

- [ ] **Step 1: Create `dashboard/src/lib/TermHistory.svelte`**

Implements the `fzf`-style fuzzy history search panel:
- Search input (exposes `focusSearch()` method for `Ctrl+R`), uses `fuzzyFilter(query, history)`.
- Renders matched characters highlighted in `--accent`, supports `ArrowUp`/`ArrowDown`/`Enter` (fill input) / `Shift+Enter` (send immediately) / `Escape` (return focus to command input), and shows count.

- [ ] **Step 2: Create `dashboard/src/lib/HexDecoder.svelte`**

Implements the Hex / Struct Decoder panel:
- Bindable `hexInput` prop (populated when clicking any cyan `0x...` token in the terminal or running `:decode <hex>`).
- Endianness toggle (`Little-Endian` / `Big-Endian`).
- Primitive decode table (`u8`, `i8`, `u16`, `i16`, `u32`, `i32`, `f32`, ASCII, binary bits per byte).
- Custom struct format input (default `<H`, placeholder e.g. `<HffB`) showing decoded fields table or inline error.

- [ ] **Step 3: Upgrade `dashboard/src/pages/Term.svelte`**

Implement the split-pane terminal workspace:
- **Top Toolbar**:
  - Text filter input, Tag filter `<select>`, `Hide profiler` checkbox (default checked so intercepted profiler tables stay in the Profiler view), `Local echo` checkbox (default checked), `Freeze` (display pause), `Pause Port` / `Resume Port` (real COM handle release), `Discover (h)` button, `Save CSV`, `Clear`, `Expand` height toggle, and side panel tab buttons (`History` | `Tags` | `Decoder` | `Hide`).
  - Session log directory indicator (`debug_log/<session>/`).
- **Main Split Layout**:
  - **Left (Output Pane)**: renders `shown` lines (including local system notices from `:help`, `:echo`, etc.), colorized via `tokenizeTelemetry(l.text)`. Cyan `hex` tokens are clickable buttons that open the `Decoder` tab pre-filled with that hex value. Each line has a subtle hover `+tag` button and displays attached tag pills.
  - **Right (Collapsible Side Panel)**:
    - `History`: mounts `<TermHistory />` (backed by `localStorage` deduplicated history via `pushHistory`).
    - `Tags`: quick-add tag form + clickable list of session tags from `app.tags`.
    - `Decoder`: mounts `<HexDecoder />`.
- **Dedicated Input Bar (Bottom)**:
  - Candidate pills row shown whenever Tab completion has >1 match (highlighting the active cycled candidate).
  - Command input with:
    - `Tab`: calls `tabComplete(...)` (LCP on first press, cycles matches on repeated presses).
    - `ArrowUp` / `ArrowDown`: walks deduplicated history.
    - `Ctrl+R`: opens `History` side tab and focuses fuzzy search.
    - `Ctrl+L`: clears terminal display.
    - `:control` command handling before hitting UART:
      - `:p` / `:pause` -> `api.pause()`
      - `:r` / `:resume` -> `api.resume()`
      - `:e` / `:echo` -> toggle local echo
      - `:c` / `:cls` / `:clear` -> clear display
      - `:h` / `:help` -> print inline control help in terminal
      - `:tag <label> [note]` -> tag most recent line (or bookmark with note) via `api.tag(...)`
      - `:decode <hex>` -> open Decoder tab with `<hex>`
      - `:discover` -> call `api.discover()`

- [ ] **Step 4: Build dashboard and verify zero build errors**

Run: `npm --prefix dashboard run build`
Expected: Clean Vite production build updating `dashboard/dist/`.

- [ ] **Step 5: Commit**

```bash
git add dashboard/src/lib/TermHistory.svelte dashboard/src/lib/HexDecoder.svelte dashboard/src/pages/Term.svelte dashboard/dist
git commit -m "feat(term-ui): upgrade browser terminal with split-pane history, completion, colorization, tags, and hex decoder"
```

---

### Task 6: Full Verification & End-to-End `--port sim` Check

**Files:**
- Verify all modified/created files; fix any edge cases found.

- [ ] **Step 1: Run full Python test suite**

Run: `pytest tests/ -v`
Expected: All tests PASS (including `tests/test_framework.py`, `tests/test_seriallog.py`, `tests/test_term_features.py`, `tests/test_dashboard_term.py`).

- [ ] **Step 2: Run frontend JS unit tests and rebuild check**

Run: `node --test dashboard/src/lib/termUtils.test.mjs && npm --prefix dashboard run build`
Expected: All tests PASS and clean build.

- [ ] **Step 3: Live end-to-end smoke check against `--port sim`**

Start `python3 -m soartest dash --port sim --no-browser --no-build --http 8799`, exercise `/api/state`, `/api/discover`, `/api/send`, `/api/tag`, `/api/pause`, `/api/resume`, verify `debug_log/<session>/` contains `all.log`, `terminal.log`, and `components/*.log`, then cleanly stop the server and remove temporary smoke-test logs.

- [ ] **Step 4: Check `git log` and `git status`**

Run: `git status && git log --oneline -n 8`
Expected: Clean working tree on `Javier/expanded-term` with one clear commit per feature.

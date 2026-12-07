# Expanded Browser Terminal & Per-Component Logging Design

**Branch:** `Javier/expanded-term`  
**Date:** 2026-12-06  
**Target Platform:** Windows (native Python 3.9+ via `sts.cmd` / `./sts` + browser Svelte 5 dashboard), tested on Linux with `--port sim` and `pytest`.

---

## 1. Intent & Why

SOAR engineers currently split bench debugging between two tools:
- `UART-SerialTerminal` (a C++ Windows CLI terminal with SOAR error/status colorization, `h` command auto-discovery, `:pause`/`:resume` port handle release for CubeIDE flashing, and a roadmap of power-user features).
- `test-automation` (`./sts`), whose browser dashboard already provides automated tests, live sensor **Plots**, and a **Profiler** view, but has only a barebones `Term.svelte` serial console and a single monolithic `debug_log/<stamp>_dash_<port>.log` file.

This work upgrades the browser Terminal in `test-automation` with the core capabilities and README directives from `UART-SerialTerminal` (excluding Vim mode and the AndreyOS joke), while reusing the dashboard's existing **Plots** and **Profiler** views and adding structured per-suite and per-component log files.

---

## 2. Goals, Non-Goals, and Anti-Goals

### Goals
- Bring `UART-SerialTerminal`'s core features into the browser terminal:
  - SOAR telemetry colorization (`ERR_*`, `HAL_ERROR`, `HAL_TIMEOUT`, `FAIL`/`FAILED`/`CRITICAL`, `WARN`/`WARNING`/`HAL_BUSY`, `OK`/`HAL_OK`/`SUCCESS`/`PASS`, and `0x...` hex tokens).
  - Auto-discovery of board commands by scraping `h` output (merged with `soartest.yaml` commands and `sts` test commands).
  - `:control` commands (`:p`/`:pause`, `:r`/`:resume`, `:e`/`:echo`, `:c`/`:cls`/`:clear`, `:h`/`:help`, plus `:tag`, `:decode`, `:discover`).
  - True COM-port pause/release so CubeIDE can flash without closing `./sts`.
- Implement the `UART-SerialTerminal` README additions:
  - Deduplicate consecutive identical commands in history.
  - `fzf`-style fuzzy history search (`Ctrl+R` / dedicated search box).
  - Separate typing / history / tools panel rather than interleaving input with the RX stream.
  - Improved Tab completion: autocomplete to longest common prefix (branching point), then Tab to cycle through candidates.
  - Intercept live `profile` UART output, parse via existing `soartest/profiler.py`, and stream directly into the existing `Profiler.svelte` view (with option to hide raw profiler spam in the terminal).
  - Reuse existing `Plots.svelte` for live sensor plotting.
  - Tagging commands and results (UI badges, filtering, and persisted in logs).
  - Hex / struct decoder (click hex tokens or paste bytes; decode LE/BE primitives, ASCII, bits, and custom struct formats).
- Upgrade `debug_log/` to create per-session folders containing both **suite-level logs** (`all.log`, `terminal.log`, `tests.log`, `sensors.log`, `profiler.log`, `proto.log`) and **per-component logs** (`components/<name>.log`).
- Commit incrementally—one clean, tested commit per feature—so any regression can be traced to the exact addition.

### Non-Goals
- **Vim mode / Vim terminal** (explicitly held off by the user).
- **AndreyOS integration** (README joke).
- Rewriting `sts term` CLI into a full TUI (it remains lightweight and benefits automatically from backwards-compatible `seriallog.py`).
- Replacing or duplicating `Plots.svelte` or `Profiler.svelte`.

### Anti-Goals
- Adding heavy external Python or npm dependencies that break `sts.cmd`'s zero-setup Windows install.
- Breaking existing `sts run`, `sts term`, `sts dash`, or `tests/test_framework.py` behavior.
- Blocking or slowing down high-rate UART RX bursts (the existing ring-buffer + throttled `app.tick` performance model in `store.svelte.js` must be preserved).

---

## 3. Constraints

- **Windows-first runtime:** Must work with Python 3.9+ stdlib on Windows (`sts.cmd` / Git Bash `./sts`) and build cleanly with `npm run build` (`webbuild.py`). File names and paths must be Windows-safe (no `:`, `*`, `?`, `<`, `>`, `|` in component log names).
- **Zero new dependencies:** Python stdlib + existing `pyserial`/`pyyaml`/`pytest`; frontend Svelte 5 + Vite with no new npm packages.
- **Backwards compatibility:** `SerialLog` must keep `.path`, `.tx()`, `.rx()`, `.note()`, `.close()` so all existing callers and tests continue working.
- **Incremental commits:** Each discrete feature gets its own commit on `Javier/expanded-term` with passing `pytest` (and `npm run build` for frontend commits).

---

## 4. Approaches Considered

### Approach A: Modular Split-Pane Terminal inside the Existing Dashboard *(Selected)*
- Keep `App.svelte`'s clean single-page layout (`Tests`, `Sensors`, `Profiler`, `Terminal`), reusing `Plots.svelte` and `Profiler.svelte` directly.
- Upgrade `Term.svelte` into a split-pane workspace (colorized output pane + dedicated input bar + collapsible tabbed side panel for Fuzzy History, Tags, and Hex/Struct Decoder) with an **Expand** height toggle.
- Add focused backend modules (`soartest/seriallog.py` session/component router + `soartest/term_features.py`) and thin HTTP/SSE endpoints in `soartest/dashboard_server.py`.
- **Trade-offs:** Minimal disruption, zero new dependencies, clean separation of concerns, easy incremental commits.

### Approach B: Top-Level Mode Switcher (`Dashboard` | `Terminal`)
- Same backend as Approach A, but adds a mode toggle in `App.svelte` switching between the stacked dashboard and a full-viewport terminal workspace that reparents/docks `Plots` and `Profiler`.
- **Trade-offs:** More default vertical space for the terminal, but adds navigation/mount complexity in `App.svelte` and hides Tests when in Terminal mode.

**Why Approach A was chosen:** The user wants to expand directly on what has been built so far, reusing the existing Plots and Profiler views with minimal friction.

---

## 5. Detailed Design

### 5.1 Per-Session & Per-Component Logging (`soartest/seriallog.py`)
- When `open_log(cfg, tag, port)` is called, create a session directory:
  `debug_log/<YYYY-MM-DD_HH-MM-SS>_<tag>_<safe_port>/`
- Inside the session directory:
  - `all.log` — full chronological UART transcript (`self.path` points here for backwards compatibility).
  - Suite-level channel logs (lazily opened on first write so unused channels don't leave empty files):
    - `terminal.log` — manual terminal TX/RX and `:tag` markers.
    - `tests.log` — `sts run` / dashboard test execution traffic.
    - `sensors.log` — live sensor polling traffic.
    - `profiler.log` — `profile` / `ProfilerTask` output.
    - `proto.log` — protocol UART traffic (when logged through the session).
  - `components/<component>.log` — per-hardware/firmware component logs (lazily opened on first write).
- **Routing rules (builder call):**
  - `SerialLog` maintains a thread-safe `channel` context (default `"terminal"`, temporarily set via a context manager `with log.channel("tests"):` / `with log.channel("sensors", component=dev):` / `with log.channel("profiler"):` by `Board` and `ProtoLink`).
  - Component detection for RX/TX lines checks, in order:
    1. Explicit `component` from the active context manager (e.g. `baro`, `imu`, `nor` during sensor polling or a device test).
    2. Explicit bracketed firmware prefix like `[IMU]`, `[BARO]`, `[BQ]`, `[FS]`, `[FLASH]`, `[CAN]`, `[GPS]`, `[RADIO]` (excluding generic log levels like `[INFO]`, `[WARN]`, `[ERROR]`, `[DEBUG]`, `[SYSTEM]`).
    3. Known device names and `soartest.yaml` command group names matched as word/prefix tokens (e.g., `bq_cells` -> `bq`, `fs_test` -> `fs`, `baro1` -> `baro`, `imu.read` -> `imu`, `nor.id` -> `nor`).
    4. Active terminal command stickiness: when a user sends a command belonging to component `X`, subsequent RX lines received within a short window (e.g. 1.5 s) that don't match another component are also routed to `components/X.log`.
  - All component filenames are sanitized (`[a-z0-9_-]`) for Windows compatibility.
- Expose session folder and active log files in `GET /api/state` (`log_dir`, `log_file`, `log_files`).

### 5.2 Backend Terminal Features (`soartest/term_features.py` & `soartest/dashboard_server.py`)
1. **Command Auto-Discovery (`scrape_soar_commands`):**
   - Port the `h` output parser from `UART-SerialTerminal` (parses `cmd - description` lines and `SOAR_PRINT("...")` string literals, validating command token characters `[A-Za-z0-9_.-]`).
   - Run a silent best-effort `h` probe once after `Board.connect()` (skipped if `sim` doesn't need delay, bounded to ~250 ms) and also re-scrape whenever the user sends `h` or calls `POST /api/discover`.
   - Merge discovered board commands with:
     - configured `soartest.yaml` command `send` strings,
     - `sts` test names and device commands (`help`, `devices`, `list`, `profile`, `stop profiling`),
     - terminal `:control` commands.
   - Return sorted unique list in `GET /api/state` as `commands`.
2. **Streaming Profiler Interceptor (`ProfilerInterceptor`):**
   - Inspects every RX line in `Board`'s transport listener.
   - Tracks state from `Task Name, Task State` (`profiler.HEADER`) through `Free Heap (bytes), Min Ever Free Heap (bytes)` (`profiler.HEAP_HEADER`) and the following heap numbers row.
   - When a complete table finishes, calls `profiler.parse(buf)` and publishes `{"type": "profiler", **res}` over SSE (also writing those lines to `profiler.log`).
   - Marks intercepted lines with `"profiler": True` on the SSE `"line"` event so `Term.svelte` can optionally hide them when "Hide profiler spam" is enabled.
3. **COM Port Pause / Release (`POST /api/pause`, `POST /api/resume`):**
   - *(Builder call)* Releases and reopens the **debug UART** handle only (leaving `ProtoLink` untouched, and keeping the active `SerialLog` session open across pause/resume so the log stays continuous).
   - `Board.pause_port()` pauses active sensor polling (remembering prior state), closes the underlying `SerialTransport` handle, sets `port_paused = True`, and logs `# port paused`.
   - `Board.resume_port()` reopens the `SerialTransport` immediately (so post-flash boot output isn't missed), restores listeners/log and prior polling state, clears `port_paused`, and triggers a non-blocking `h` command re-scrape.
   - For `sim` transport, toggles a paused flag cleanly so it's testable without hardware.
4. **Tagging (`POST /api/tag`) & Line IDs:**
   - *(Builder call)* Every SSE `"line"` event carries a monotonic integer `id` assigned by `Board` (preventing timestamp collisions on Windows `time.time()`).
   - Accepts `{label, line_id?, line?, dir?, t?, component?}`. Clicking a line attaches the tag to that `line_id`; typing `:tag <label>` attaches to the most recent line (or creates a standalone bookmark if empty), and `:tag <label> <note>` creates a standalone timestamped bookmark.
   - Writes `# TAG [<label>] <line>` to `all.log`, `terminal.log`, and `components/<component>.log` (if applicable).
   - Stored in memory for the current `sts dash` session (returned in `GET /api/state` as `tags`) and broadcast as `{"type": "tag", ...}` over SSE. Filtering by tag in the toolbar shows all lines/bookmarks carrying that tag.

### 5.3 Frontend Terminal & Profiler Integration (`dashboard/src/`)
1. **Shared Store & API (`store.svelte.js`, `api.js`):**
   - Add API methods: `pause()`, `resume()`, `discover()`, `tag(payload)`.
   - Handle new SSE events:
     - `profiler`: store latest intercepted profiler report in `app.profiler` (with counter/timestamp) so `Profiler.svelte` reacts automatically and updates both its Table and CPU/Heap graphs!
     - `tag`: append to `app.tags`.
2. **Terminal Utilities (`dashboard/src/lib/termUtils.js`):**
   - `tokenizeTelemetry(text)`: strips ANSI sequences and splits a line into styled segments (`err`, `warn`, `ok`, `hex`, `plain`) matching `UART-SerialTerminal`'s regex rules (`ERR_*`, `HAL_ERROR`, `HAL_TIMEOUT`, `FAIL`/`FAILED`/`CRITICAL`; `WARN`/`WARNING`/`HAL_BUSY`; `OK`/`HAL_OK`/`SUCCESS`/`PASS`; `0x[0-9a-fA-F]+`).
   - `longestCommonPrefix(matches)` and Tab-cycling helper for command completion.
   - `fuzzyScore(query, target)` returning `{score, indices}` for `fzf`-style subsequence matching and character highlighting.
   - `pushHistory(history, cmd)` that collapses consecutive duplicate commands (only skips if `history[0] === cmd`, preserving earlier non-consecutive occurrences). *(Builder call: persisted in browser `localStorage`, capped at 500 entries, so fuzzy history survives page reloads without extra backend files.)*
   - `decodeHexBytes(input)` and `decodeStruct(bytes, fmt)` supporting `<`/`>` endianness and `bBhHiIfd` struct specifiers (plus `s` ASCII), returning typed fields, bit breakdowns, and errors for malformed/short input.
3. **Tabbed Side Panel Components:**
   - `TermHistory.svelte`: `fzf`-style search box (focused on `Ctrl+R`), match highlighting, keyboard navigation (`↑`/`↓`/`Enter`/`Esc`), click-to-fill or double-click-to-send.
   - `HexDecoder.svelte`: hex input box (auto-populated when clicking any cyan `0x...` token in the terminal or running `:decode <hex>`),Endianness toggle (LE/BE), primitive table (`u8`, `i8`, `u16`, `i16`, `u32`, `i32`, `f32`, ASCII, binary bits), and custom struct format input (e.g. `<HffB`).
4. **Upgraded `Term.svelte`:**
   - **Toolbar**: Filter input, tag filter dropdown, "Hide profiler" toggle, Display Pause (`Freeze`), Port Release (`Pause Port` / `Resume Port`), Local Echo toggle, Clear, Save CSV, Expand height toggle, Side Panel toggle (`History` | `Tags` | `Decoder`).
   - **Output Pane**: Colorized lines using `tokenizeTelemetry`, clickable hex tokens -> opens Decoder, hover/click quick-tag button on any line, tag pills, local-echo suppression when echo is off.
   - **Dedicated Input Bar**:
     - Tab completion: first Tab completes to longest common prefix; repeated Tabs cycle through matches; displays candidate pills above the input.
     - `↑`/`↓` walks deduplicated history; `Ctrl+R` opens/focuses Fuzzy History; `Ctrl+L` clears view.
     - Intercepts `:control` commands client-side (`:p`/`:pause`, `:r`/`:resume`, `:e`/`:echo`, `:c`/`:cls`/`:clear`, `:h`/`:help`, `:tag <label>`, `:decode <hex>`, `:discover`) and prints local system feedback without sending them over UART.

---

## 6. Incremental Commit Plan (High-Level)

1. `docs`: Commit this design spec.
2. `seriallog`: Session folder + suite-level & per-component log routing + unit tests.
3. `backend`: `term_features.py` (command discovery, profiler interceptor, port pause/resume, tags) + `dashboard_server.py` endpoints + unit tests.
4. `frontend-utils`: `termUtils.js` (colorizer, LCP Tab completion, fuzzy search, history dedup, hex/struct decoder) + `api.js` / `store.svelte.js` wiring + live Profiler SSE integration in `Profiler.svelte`.
5. `frontend-ui`: `TermHistory.svelte`, `HexDecoder.svelte`, and upgraded split-pane `Term.svelte` + `npm run build`.
6. `verify`: End-to-end verification against `--port sim`, full `pytest` suite, and clean `dist/` build.

---

## 7. Left to the Builder

- Exact CSS styling details (matching the existing `app.css` custom properties `--panel`, `--line`, `--mono`, `--ok`, `--bad`, `--accent`, `--muted`).
- Exact heuristic list of default firmware component prefixes beyond `soartest.yaml` devices/command groups.
- Unit test structure in `tests/` (new `tests/test_term_features.py` alongside `tests/test_framework.py`).

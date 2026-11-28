"""`sts setup-profiler`: wire the SoarOS ProfilerTask into a board, the same way
on every SOAR board (what the SoarOS README describes, without a hardware timer).

Steps (each skipped when already done, so it is safe to run again):
  1. SoarOS/Profiler: fixed ProfilerTask.cpp/.hpp + RunTimeStatsTimer.c
  2. Core/Inc/FreeRTOSConfig.h: profiler block in USER CODE BEGIN Defines
  3. Components/SystemDefines.hpp: TASK_PROFILER_* constants
  4. main_system.cpp: start ProfilerTask
  5. DebugTask.cpp: "profile" / "stop profiling" commands
  6. .cproject: don't exclude SoarOS/Profiler from the build

`check()` reports the state without changing anything (printed by `./sts`).
Line endings of each edited file are kept (CRLF stays CRLF).
"""
from __future__ import annotations

import os
import re
from pathlib import Path

FIRMWARE = Path(__file__).parent / "firmware" / "profiler"
FILES = ("ProfilerTask.cpp", "ProfilerTask.hpp", "RunTimeStatsTimer.c")
OLD_MARKER = "std::vector<TaskProfile>"            # the original ProfilerTask (buffer overflow, see notes)
CURRENT_MARKER = "WaitForPrintRoom"     # the version that waits for print-queue room

CONFIG_BLOCK = """/* SoarOS profiler (SoarOS/Profiler/ProfilerTask, debug commands "profile" / "stop profiling").
   The run-time counter is SoarOS/Profiler/RunTimeStatsTimer.c: the Cortex-M7 DWT cycle
   counter scaled to 20 kHz, so no hardware timer or CubeMX change is needed. */
#define configGENERATE_RUN_TIME_STATS 1 // 1 = enable profiling, 0 = disable profiling

#if (configGENERATE_RUN_TIME_STATS == 1)
#define configUSE_TRACE_FACILITY  1
#define configUSE_STATS_FORMATTING_FUNCTIONS  1
#define portCONFIGURE_TIMER_FOR_RUN_TIME_STATS()  StartStatsTimer()
#define portGET_RUN_TIME_COUNTER_VALUE()  GetStatsTimerCount()
#define INCLUDE_uxTaskGetStackHighWaterMark 1
#define INCLUDE_xTaskGetHandle  1
#if defined(__ICCARM__) || defined(__CC_ARM) || defined(__GNUC__)
void StartStatsTimer(void);
uint32_t GetStatsTimerCount(void);
#endif
#endif
"""

DEFINES_BLOCK = """
// PROFILER TASK (SoarOS/Profiler): lowest priority above idle so it never delays real work
constexpr uint8_t TASK_PROFILER_PRIORITY = 1;              // Priority of the profiler task
constexpr uint8_t TASK_PROFILER_QUEUE_DEPTH_OBJS = 10;     // Size of the profiler task queue
constexpr uint16_t TASK_PROFILER_STACK_DEPTH_WORDS = 512;  // Size of the profiler task stack
"""


class Board:
    def __init__(self, root: Path):
        self.root = Path(root)
        comp = self.root / "Components"
        self.prof_dir = self.root / "SoarOS" / "Profiler" if (self.root / "SoarOS").is_dir() else comp / "Profiler"
        self.config = self.root / "Core" / "Inc" / "FreeRTOSConfig.h"
        self.defines = comp / "SystemDefines.hpp"
        self.main = comp / "main_system.cpp"
        dts = sorted(p for p in comp.rglob("DebugTask.cpp") if "soar-test" not in p.parts) if comp.is_dir() else []
        self.debug = dts[0] if dts else None
        self.cproject = self.root / ".cproject"

    def include_for(self, src: Path) -> str:
        return Path(os.path.relpath(self.prof_dir / "ProfilerTask.hpp", src.parent)).as_posix()


# ---- file helpers (keep line endings) ------------------------------------------
def _read(p: Path) -> tuple[str, bool]:
    raw = p.read_bytes().decode("utf-8", errors="replace")
    return raw.replace("\r\n", "\n"), "\r\n" in raw


def _write(p: Path, text: str, crlf: bool) -> None:
    p.write_bytes((text.replace("\n", "\r\n") if crlf else text).encode("utf-8"))


def _add_include(text: str, line: str) -> str:
    incs = list(re.finditer(r"^#include[^\n]*\n", text, re.M))
    at = incs[-1].end() if incs else 0
    return text[:at] + line + "\n" + text[at:]


# ---- checks ------------------------------------------------------------------------
def check(root: Path) -> list[tuple[str, bool, str]]:
    b = Board(root)
    out = []
    files_ok = all((b.prof_dir / f).is_file() for f in FILES)
    fixed = files_ok and CURRENT_MARKER in (b.prof_dir / "ProfilerTask.cpp").read_text(errors="replace")
    out.append(("profiler sources", fixed, str(b.prof_dir.relative_to(b.root))))
    cfg = b.config.read_text(errors="replace") if b.config.is_file() else ""
    out.append(("FreeRTOSConfig.h", bool(re.search(r"#define\s+configGENERATE_RUN_TIME_STATS\s+1", cfg))
                and "GetStatsTimerCount" in cfg, "run-time stats on"))
    d = b.defines.read_text(errors="replace") if b.defines.is_file() else ""
    out.append(("SystemDefines.hpp", "TASK_PROFILER_PRIORITY" in d, "task constants"))
    m = b.main.read_text(errors="replace") if b.main.is_file() else ""
    out.append(("main_system.cpp", bool(re.search(r"^\s*ProfilerTask::Inst\(\)\.InitTask\(\)", m, re.M)), "starts the task"))
    dt = b.debug.read_text(errors="replace") if b.debug else ""
    out.append(("DebugTask.cpp", '"profile"' in dt, "profile / stop profiling"))
    cp = b.cproject.read_text(errors="replace") if b.cproject.is_file() else ""
    out.append((".cproject", not _excluded(cp), "SoarOS/Profiler compiled"))
    return out


def _excluded(cproject: str) -> bool:
    if re.search(r'excluding="[^"]*SoarOS/Profiler', cproject):
        return True
    return bool(re.search(r'<entry excluding="([^"]*\|)?Profiler(\|[^"]*)?"[^>]*name="SoarOS"', cproject))


def ready(root: Path) -> bool:
    return all(ok for _, ok, _ in check(root))


# ---- apply -------------------------------------------------------------------------
def apply(root: Path, say=print) -> list[str]:
    b = Board(root)
    done: list[str] = []
    for need, path in (("FreeRTOSConfig.h", b.config), ("SystemDefines.hpp", b.defines),
                       ("main_system.cpp", b.main)):
        if not path.is_file():
            raise SystemExit(f"setup-profiler: {need} not found at {path} - is this a SOAR board repo?")
    if b.debug is None:
        raise SystemExit("setup-profiler: no Components/**/DebugTask.cpp found")

    # 1. sources
    b.prof_dir.mkdir(parents=True, exist_ok=True)
    for f in FILES:
        dst = b.prof_dir / f
        new = (FIRMWARE / f).read_text(encoding="utf-8")
        if dst.is_file():
            cur, crlf = _read(dst)
            if cur == new:
                continue
            if f == "ProfilerTask.cpp" and CURRENT_MARKER in cur:
                continue                                  # already the current version (maybe edited): keep
            if f == "ProfilerTask.hpp" and "PROFILER_MAX_TASKS" in cur:
                continue
        else:
            crlf = os.name == "nt"
        _write(dst, new, crlf)
        done.append(f"{dst.relative_to(b.root)}")

    # 2. FreeRTOSConfig.h
    text, crlf = _read(b.config)
    if "GetStatsTimerCount" not in text:
        if re.search(r"#define\s+configGENERATE_RUN_TIME_STATS", text):
            raise SystemExit("setup-profiler: FreeRTOSConfig.h already defines configGENERATE_RUN_TIME_STATS "
                             "with another timer - remove that block first")
        end = "/* USER CODE END Defines */"
        if end not in text:
            raise SystemExit("setup-profiler: no 'USER CODE END Defines' in FreeRTOSConfig.h")
        text = text.replace(end, CONFIG_BLOCK + end, 1)
        _write(b.config, text, crlf)
        done.append(str(b.config.relative_to(b.root)))

    # 3. SystemDefines.hpp
    text, crlf = _read(b.defines)
    if "TASK_PROFILER_PRIORITY" not in text:
        i = text.rfind("#endif")
        text = (text[:i] + DEFINES_BLOCK + "\n" + text[i:]) if i >= 0 else text + DEFINES_BLOCK
        _write(b.defines, text, crlf)
        done.append(str(b.defines.relative_to(b.root)))

    # 4. main_system.cpp
    text, crlf = _read(b.main)
    if not re.search(r"^\s*ProfilerTask::Inst\(\)\.InitTask\(\)", text, re.M):
        inits = [m for m in re.finditer(r"^([ \t]*)\w+::Inst\(\)\.InitTask\(\);[^\n]*\n", text, re.M)]
        if not inits:
            raise SystemExit("setup-profiler: no Task::Inst().InitTask(); calls found in main_system.cpp")
        last = inits[-1]
        ind = last.group(1)
        block = (f"#if (configGENERATE_RUN_TIME_STATS == 1)\n{ind}ProfilerTask::Inst().InitTask();\n#endif\n")
        text = text[:last.end()] + block + text[last.end():]
        if "ProfilerTask.hpp" not in text:
            text = _add_include(text, f'#include "{b.include_for(b.main)}"')
        _write(b.main, text, crlf)
        done.append(str(b.main.relative_to(b.root)))

    # 5. DebugTask.cpp
    text, crlf = _read(b.debug)
    if '"profile"' not in text:
        m = re.search(r'^([ \t]*)else\s+if\s*\(\s*strcmp\s*\(\s*msg\s*,\s*"sysinfo"\s*\)\s*==\s*0\s*\)', text, re.M)
        if not m:
            raise SystemExit(f'setup-profiler: no `else if (strcmp(msg, "sysinfo") == 0)` in {b.debug.name}; '
                             'add the profile commands by hand (see the SoarOS README)')
        ind = m.group(1)
        block = (f"#if (configGENERATE_RUN_TIME_STATS == 1)  // SoarOS profiler: task table every 2 s\n"
                 f"{ind}else if (strcmp(msg, \"profile\") == 0) {{\n{ind}    profileSystem = true;\n"
                 f"{ind}}} else if (strcmp(msg, \"stop profiling\") == 0) {{\n{ind}    profileSystem = false;\n"
                 f"{ind}}}\n#endif\n")
        text = text[:m.start()] + block + text[m.start():]
        if "ProfilerTask.hpp" not in text:
            text = _add_include(text, f'#include "{b.include_for(b.debug)}"')
        _write(b.debug, text, crlf)
        done.append(str(b.debug.relative_to(b.root)))

    # 6. .cproject
    if b.cproject.is_file():
        raw = b.cproject.read_bytes().decode("utf-8", errors="replace")
        if _excluded(raw):
            new = re.sub(r"\|SoarOS/Profiler(?=[|\"])", "", raw)
            new = re.sub(r'(?<=excluding=")SoarOS/Profiler\|', "", new)
            new = new.replace('excluding="SoarOS/Profiler" ', "")

            def fix_soaros(mm):
                parts = [p for p in mm.group(1).split("|") if p != "Profiler"]
                return f'<entry excluding="{"|".join(parts)}" ' if parts else "<entry "
            new = re.sub(r'<entry excluding="([^"]*)" (?=[^>]*name="SoarOS")', fix_soaros, new)
            b.cproject.write_bytes(new.encode("utf-8"))
            done.append(".cproject")
    for f in done:
        say(f"  updated {f}")
    return done

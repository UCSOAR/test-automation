"""Read the SoarOS ProfilerTask table (SoarOS/Profiler/ProfilerTask.cpp).

`profile` makes the board print this every 2 s until `stop profiling`:

    <ESC>[2J<ESC>[HTask Name, Task State, Task Priority, Stack High Water Mark (words), Task CPU Usage

    IDLE, Ready, 0, 108, 88%
    Tmr Svc, Blocked, 2, 236, <1%

    Free Heap (bytes), Min Ever Free Heap (bytes)
    19296, 18640

CPU % is FreeRTOS run-time stats: share of CPU time since boot.
"""
from __future__ import annotations

import re
import time

START = "profile"
STOP = "stop profiling"
HEADER = "Task Name, Task State"
HEAP_HEADER = "Free Heap (bytes), Min Ever Free Heap (bytes)"
STACK_LOW = 256          # bytes never used: under this a task is close to overflowing its stack
WORD = 4                 # StackType_t on Cortex-M is 4 bytes
_ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
_HEAP = re.compile(r"^\s*(\d+)\s*,\s*(\d+)\s*$")


def _cpu(text: str):
    t = text.strip().rstrip("%")
    if t.startswith("<"):
        return 0.0                     # "<1%"
    try:
        return float(t)
    except ValueError:
        return None                    # "?" (no run-time stats for this task)


def parse(lines: list[str]) -> dict:
    """Last complete table in `lines` -> {ok, tasks, summary, error, stack_low}."""
    tasks: list[dict] = []
    summary: dict = {}
    result = None
    in_table, want_heap = False, False
    for raw in lines:
        line = _ANSI.sub("", raw).strip()
        if line.startswith(HEADER):
            tasks, summary, in_table, want_heap = [], {}, True, False
            continue
        if line.startswith(HEAP_HEADER):
            in_table, want_heap = False, True
            continue
        if want_heap:
            m = _HEAP.match(line)
            if m:
                summary = {"heap_free": int(m.group(1)), "heap_min": int(m.group(2))}
                if tasks:
                    result = (tasks, summary)
                want_heap = False
            continue
        if in_table and line:
            parts = [p.strip() for p in line.rsplit(",", 4)]
            if len(parts) != 5:
                continue
            name, state, prio, stack, cpu = parts
            try:
                words = int(stack)
                prio_i = int(prio)
            except ValueError:
                continue
            tasks.append({"task": name, "state": state, "prio": prio_i, "stack_free": words * WORD,
                          "stack_words": words, "cpu": _cpu(cpu), "cpu_text": cpu})
    if result is None:
        return {"ok": False, "tasks": [], "summary": {}, "stack_low": STACK_LOW,
                "error": "no profiler table (is ProfilerTask in this firmware? try 'profile' in the terminal)"}
    tasks, summary = result
    tasks = sorted(tasks, key=lambda t: -(t["cpu"] if t["cpu"] is not None else -1))
    low = min(tasks, key=lambda t: t["stack_free"])
    idle = next((t["cpu"] for t in tasks if t["task"] == "IDLE"), None)
    summary.update({"min_stack_free": low["stack_free"], "min_stack_task": low["task"], "idle": idle})
    return {"ok": True, "tasks": tasks, "summary": summary, "error": "", "stack_low": STACK_LOW}


def run(dut, timeout_s: float = 6.0) -> dict:
    """`profile`, read one complete table, `stop profiling`. Call with the port lock held."""
    dut.t.drain()
    dut.t.write_line(START)
    lines: list[str] = []
    out = None
    try:
        deadline = time.monotonic() + timeout_s      # the table comes within 2 s
        while time.monotonic() < deadline:
            line = dut.t.readline(min(0.5, max(0.01, deadline - time.monotonic())))
            if line is None:
                continue
            lines.append(line)
            if "unknown command: profile" in line:
                break
            if _HEAP.match(_ANSI.sub("", line).strip()) and any(HEAP_HEADER in l for l in lines):
                out = parse(lines)
                if out["ok"]:
                    break
    finally:
        dut.t.write_line(STOP)
    if out is None or not out["ok"]:
        out = parse(lines)
        if any("unknown command: profile" in l for l in lines):
            out["error"] = "the board doesn't know 'profile': flash firmware with the SoarOS ProfilerTask"
    out["t"] = time.time()
    return out

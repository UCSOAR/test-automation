"""Parse the board's `prof` report (Components/Profiler/SoarProfiler.cpp).

    PROF begin tasks=12 window_ms=500
    PROF task=DebugTask state=running prio=2 cpu=0.4 stack_free=1320
    PROF summary idle=91.3 heap_free=19296 heap_min=18640 min_stack_free=212 min_stack_task=CANTask
    PROF end
"""
from __future__ import annotations

import time

COMMAND = "prof"
STACK_LOW = 256          # bytes of stack never used: below this a task is close to overflowing


def _fields(line: str) -> dict:
    out = {}
    for tok in line.split()[1:]:
        k, sep, v = tok.partition("=")
        if not sep:
            continue
        try:
            out[k] = float(v) if "." in v else int(v)
        except ValueError:
            out[k] = v
    return out


def parse(lines: list[str]) -> dict:
    """-> {ok, tasks: [{task, state, prio, cpu, stack_free}], summary: {...}, error}"""
    tasks, summary, begin, ended, error = [], {}, {}, False, ""
    for raw in lines:
        i = raw.find("PROF ")
        if i < 0:
            continue
        line = raw[i:].strip()
        parts = line.split()
        kind = parts[1].partition("=")[0] if len(parts) > 1 else ""   # begin / task / summary / end / error
        if kind == "begin":
            tasks, summary, begin = [], {}, _fields(line)
        elif kind == "task":
            f = _fields(line)
            f["task"] = str(f.get("task", "?"))
            tasks.append(f)
        elif kind == "summary":
            summary = _fields(line)
        elif kind == "end":
            ended = True
        elif kind == "error":
            error = line[len("PROF error"):].strip() or "error"
    tasks.sort(key=lambda t: -float(t.get("cpu", 0)))
    ok = ended and not error and bool(tasks)
    if not ok and not error:
        error = "incomplete report" if tasks else "no PROF report (is the profiler in this firmware?)"
    return {"ok": ok, "tasks": tasks, "summary": summary, "window_ms": begin.get("window_ms"),
            "error": "" if ok else error, "stack_low": STACK_LOW}


def run(dut, timeout_s: float = 5.0) -> dict:
    """Send `prof` and collect the report (call with the port lock held)."""
    dut.t.drain()
    dut.t.write_line(COMMAND)
    lines: list[str] = []
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        line = dut.t.readline(deadline - time.monotonic())
        if line is None:
            continue
        lines.append(line)
        if "PROF end" in line or "PROF error" in line or "unknown command" in line:
            break
    out = parse(lines)
    if not out["ok"] and any("unknown command" in l for l in lines):
        out["error"] = "the board doesn't know 'prof' (flash firmware with Components/Profiler)"
    out["t"] = time.time()
    return out

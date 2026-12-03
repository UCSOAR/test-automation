"""Host-side UART tests for the debug port. They need nothing in the firmware
except the usual DebugTask reply to an unknown command
("Debug, unknown command: <what you sent>"), so they work on every SOAR board.

  uart.debug_echo     random tokens come back character for character
  uart.debug_burst    many commands in a row: none lost, round-trip time measured
  uart.debug_reply    the reply to sysinfo arrives complete, measures bytes/s vs baud
"""
from __future__ import annotations

import random
import re
import string
import time

from .dut import RunResult, TestDesc

UNKNOWN = "unknown command:"
TOKEN_CHARS = string.ascii_letters + string.digits


def _token(n: int, prefix: str = "echo_") -> str:
    """A made-up command the board must reject and echo back: the prefix says in the
    terminal which test sent it, the random tail catches dropped or swapped characters.
    n <= 13 so it fits the 16-byte debug receive buffer."""
    return prefix + "".join(random.choice(TOKEN_CHARS) for _ in range(max(1, n - len(prefix))))


def _roundtrip(dut, token: str, timeout_s: float = 1.0) -> tuple[bool, float, str]:
    """Send token, wait for the unknown-command echo. -> (echoed exactly, ms, what came back)."""
    dut.t.drain()
    dut.t.write_line(token)                 # may wait for the pacing gap first
    t0 = time.monotonic()                   # so time the round trip from here
    deadline = t0 + timeout_s
    seen = ""
    while time.monotonic() < deadline:
        line = dut.t.readline(deadline - time.monotonic())
        if line is None:
            continue
        if UNKNOWN in line:
            seen = line.split(UNKNOWN, 1)[1].strip()
            return seen == token, (time.monotonic() - t0) * 1000, seen
    return False, (time.monotonic() - t0) * 1000, seen


def echo(dut, cfg) -> RunResult:
    n, bad, ms = 10, [], []
    for i in range(n):
        tok = _token(6 + i % 8)                     # 6..13 chars: fits a 16-byte debug buffer
        ok, t, seen = _roundtrip(dut, tok)
        ms.append(t)
        if not ok:
            bad.append(f"sent {tok!r}, got {seen!r}" if seen else f"sent {tok!r}, no reply")
    vals = {"sent": n, "echoed": n - len(bad), "avg_ms": round(sum(ms) / n, 1), "max_ms": round(max(ms), 1)}
    return RunResult("uart.debug_echo", "FAIL" if bad else "PASS", int(sum(ms)), "; ".join(bad[:3]), vals)


def burst(dut, cfg) -> RunResult:
    n, lost, ms = 30, 0, []
    t0 = time.monotonic()
    for _ in range(n):
        ok, t, _ = _roundtrip(dut, _token(10, "burst_"))
        ms.append(t)
        lost += 0 if ok else 1
    total = time.monotonic() - t0
    ms.sort()
    vals = {"sent": n, "lost": lost, "per_s": round(n / total, 1), "median_ms": round(ms[n // 2], 1),
            "max_ms": round(ms[-1], 1)}
    return RunResult("uart.debug_burst", "FAIL" if lost else "PASS", int(total * 1000),
                     f"{lost} of {n} commands got no correct reply" if lost else "", vals)


def reply(dut, cfg) -> RunResult:
    """sysinfo's multi-line reply arrives whole; how fast the board can talk back."""
    dut.t.drain()
    dut.t.write_line("sysinfo")
    t0 = time.monotonic()
    lines, last = [], t0
    deadline = t0 + 2.0
    while time.monotonic() < deadline:
        line = dut.t.readline(0.25 if lines else deadline - time.monotonic())
        if line is None:
            if lines:
                break                                # quiet: reply finished
            continue
        lines.append(line)
        last = time.monotonic()
    text = "\n".join(lines)
    nbytes = sum(len(l) + 2 for l in lines)
    dur = max(1e-3, last - t0)
    baud = getattr(dut.t, "baud", 0)
    vals = {"lines": len(lines), "bytes": nbytes, "bytes_per_s": round(nbytes / dur)}
    if baud:
        vals["pct_of_baud"] = round(100 * nbytes / dur / (baud / 10), 1)
    problems = []
    if not re.search(r"Heap", text):
        problems.append("no sysinfo reply" if not lines else "reply incomplete (no heap line)")
    if UNKNOWN in text:
        problems.append("board doesn't know sysinfo")
    return RunResult("uart.debug_reply", "FAIL" if problems else "PASS", int(dur * 1000), "; ".join(problems), vals)


def as_tests(cfg: dict) -> list[TestDesc]:
    out = []
    for name, fn, help_ in (
            ("uart.debug_echo", echo, "10 random tokens echoed back exactly by the debug task"),
            ("uart.debug_burst", burst, "30 commands in a row: none lost, round-trip time"),
            ("uart.debug_reply", reply, "sysinfo reply arrives whole; bytes/s vs the baud rate")):
        t = TestDesc(name, help=help_, timeout=20000)
        t.host = fn
        out.append(t)
    return out

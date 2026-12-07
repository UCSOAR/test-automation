"""Terminal backend helpers: SOAR command discovery and streaming profiler interception."""
from __future__ import annotations

import re
import time
from typing import Iterable

from . import commands as cmd_mod
from . import profiler as prof_mod

_PRINT_RE = re.compile(r'SOAR_PRINT\(\s*"([^"]*)"\s*\)')
_VALID_CMD_RE = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.-]*$")

BUILTIN_COMMANDS = (
    "help",
    "devices",
    "list",
    "profile",
    "stop profiling",
    ":p",
    ":pause",
    ":r",
    ":resume",
    ":e",
    ":echo",
    ":c",
    ":cls",
    ":clear",
    ":h",
    ":help",
    ":tag",
    ":decode",
    ":discover",
)


def scrape_soar_commands(text: str) -> set[str]:
    """Extract SOAR command names from rendered `h` output or SOAR_PRINT(...) literals."""
    found: set[str] = set()

    def learn(block: str) -> None:
        for raw_line in block.splitlines():
            line = prof_mod._ANSI.sub("", raw_line)
            if "-" in line:
                line = line.split("-", 1)[0]
            token = line.strip()
            if not token:
                continue
            if _VALID_CMD_RE.match(token):
                found.add(token)

    literals = _PRINT_RE.findall(text)
    if literals:
        for lit in literals:
            expanded = lit.replace(r"\n", "\n").replace(r"\r", "\r")
            learn(expanded)
    else:
        learn(text)
    return found


def collect_commands(cfg: dict, tests: Iterable, discovered: Iterable[str] | None = None) -> list[str]:
    """Merge discovered board commands, soartest.yaml commands, board tests, and built-ins."""
    out: set[str] = set(BUILTIN_COMMANDS)
    if discovered:
        for c in discovered:
            if c and str(c).strip():
                out.add(str(c).strip())
    for spec in cmd_mod.parse(cfg.get("commands")):
        if spec.send:
            out.add(spec.send)
    for t in tests or []:
        name = getattr(t, "name", None)
        if name:
            out.add(str(name))
    return sorted(out)


class ProfilerInterceptor:
    """Streaming detector for SoarOS ProfilerTask tables on the debug UART.

    Feeds lines one at a time and returns `(is_profiler_line, parsed_report_or_none)`.
    If a table is interrupted before the `Free Heap` row, resets automatically so
    normal terminal lines are never swallowed.
    """

    def __init__(self) -> None:
        self._buf: list[str] = []
        self._in_table = False
        self._want_heap = False

    def reset(self) -> None:
        self._buf.clear()
        self._in_table = False
        self._want_heap = False

    def _looks_like_task_row(self, clean: str) -> bool:
        parts = [p.strip() for p in clean.rsplit(",", 4)]
        if len(parts) != 5:
            return False
        try:
            int(parts[2])
            int(parts[3])
        except ValueError:
            return False
        return True

    def feed(self, line: str) -> tuple[bool, dict | None]:
        clean = prof_mod._ANSI.sub("", line).strip()

        if clean.startswith(prof_mod.HEADER):
            self._buf = [line]
            self._in_table = True
            self._want_heap = False
            return True, None

        if self._in_table:
            if not clean:
                self._buf.append(line)
                return True, None
            if clean.startswith(prof_mod.HEAP_HEADER):
                self._buf.append(line)
                self._in_table = False
                self._want_heap = True
                return True, None
            if self._looks_like_task_row(clean):
                self._buf.append(line)
                return True, None
            # Interrupted by an unrelated line -> abort table and don't swallow this line
            self.reset()
            return False, None

        if self._want_heap:
            if not clean:
                self._buf.append(line)
                return True, None
            if prof_mod._HEAP.match(clean):
                self._buf.append(line)
                rep = prof_mod.parse(self._buf)
                rep["t"] = time.time()
                self.reset()
                return True, rep if rep.get("ok") else None
            self.reset()
            return False, None

        return False, None

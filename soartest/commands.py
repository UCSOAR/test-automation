"""Command tests: send the board's own debug commands, check the reply.

Configured in soartest.yaml under `commands:`. Blocks nest as deep as you
like; a key is a command, a block, or a setting:

    commands:
      not: "unknown command"            # every command: this must NOT appear
      system:
        sysinfo: "Current System Heap Use"     # shorthand: expected reply
        blinkled: "LED blink"
        unknown:                               # a negative test
          send: "bogus123"
          expect: "unknown command"
          not: []                              # don't inherit the root `not`
      valves:
        manual: true                           # whole block is gated
        openMEV: {}
        closeMEV: {}

Each leaf becomes a test named cmd.<block>.<name>, e.g. cmd.system.sysinfo.
Settings set on a block apply to everything under it (except send/expect/help).
"""
from __future__ import annotations

import re
import time
from dataclasses import dataclass, field

from .dut import F_DESTRUCTIVE, F_MANUAL, F_SLOW, RunResult, TestDesc

SETTINGS = {"send", "expect", "not", "timeout_ms", "manual", "destructive", "slow",
            "reboots", "help", "wait_ms"}
INHERITED = {"not", "timeout_ms", "manual", "destructive", "slow", "wait_ms"}
DEFAULT_TIMEOUT_MS = 500


@dataclass
class CommandSpec:
    name: str                       # cmd.system.sysinfo
    send: str                       # line written to the board
    expect: list = field(default_factory=list)   # regexes that must appear
    reject: list = field(default_factory=list)   # regexes that must not appear
    timeout_ms: int = DEFAULT_TIMEOUT_MS
    flags: int = 0
    reboots: bool = False           # board resets: wait for it to answer again
    wait_ms: int = 0                # extra settle time after the reply
    help: str = ""


def _list(v) -> list[str]:
    if v is None or v == "":
        return []
    return [str(x) for x in v] if isinstance(v, (list, tuple)) else [str(v)]


def _is_leaf(val) -> bool:
    if val is None or isinstance(val, (str, list, int, float)):
        return True
    return isinstance(val, dict) and not any(k not in SETTINGS for k in val)


def parse(tree: dict | None, prefix: str = "cmd", inherited: dict | None = None) -> list[CommandSpec]:
    tree = tree or {}
    here = dict(inherited or {})
    for k in INHERITED:
        if k in tree:
            here[k] = tree[k]
    out: list[CommandSpec] = []
    for key, val in tree.items():
        if key in SETTINGS:
            continue
        name = f"{prefix}.{key}"
        if not _is_leaf(val):
            out += parse(val, name, here)
            continue
        cfg = dict(here)
        if isinstance(val, dict):
            cfg.update(val)
        else:
            cfg["expect"] = val
        flags = ((F_MANUAL if cfg.get("manual") else 0) | (F_DESTRUCTIVE if cfg.get("destructive") else 0)
                 | (F_SLOW if cfg.get("slow") else 0))
        out.append(CommandSpec(
            name=name, send=str(cfg.get("send", key)), expect=_list(cfg.get("expect")),
            reject=_list(cfg.get("not")), timeout_ms=int(cfg.get("timeout_ms", DEFAULT_TIMEOUT_MS)),
            flags=flags, reboots=bool(cfg.get("reboots")), wait_ms=int(cfg.get("wait_ms", 0)),
            help=str(cfg.get("help", ""))))
    return out


def as_tests(cfg: dict) -> list[TestDesc]:
    tests = []
    for c in parse(cfg.get("commands")):
        bits = [f'send "{c.send}"']
        if c.expect:
            bits.append("expect " + ", ".join(f"/{e}/" for e in c.expect))
        if c.reject:
            bits.append("not " + ", ".join(f"/{e}/" for e in c.reject))
        if c.reboots:
            bits.append("reboots")
        t = TestDesc(c.name, help=c.help or " · ".join(bits), timeout=c.timeout_ms, flags=c.flags)
        t.command = c
        tests.append(t)
    return tests


def run(dut, c: CommandSpec, boot_wait_s: float = 3.0) -> RunResult:
    """Send one command, collect the reply lines, judge them."""
    pats = [re.compile(e, re.I) for e in c.expect]
    rejs = [re.compile(e, re.I) for e in c.reject]
    dut.t.drain()
    t0 = time.monotonic()
    dut.t.write_line(c.send)
    deadline = t0 + c.timeout_ms / 1000
    lines: list[str] = []
    quiet_until = None
    while True:
        now = time.monotonic()
        stop = min(deadline, quiet_until) if quiet_until else deadline
        if now >= stop:
            break
        line = dut.t.readline(stop - now)
        if line is None:
            continue
        if line.startswith("@"):
            continue                       # machine-protocol chatter, not a reply
        lines.append(line)
        text = "\n".join(lines)
        if pats and all(p.search(text) for p in pats) and not quiet_until:
            quiet_until = time.monotonic() + 0.15   # grab trailing lines, then stop
    ms = int((time.monotonic() - t0) * 1000)
    text = "\n".join(lines)

    problems = [f"no reply matching /{p.pattern}/" for p in pats if not p.search(text)]
    problems += [f"reply contains /{r.pattern}/" for r in rejs if r.search(text)]

    if c.reboots:
        try:
            dut.hello(wait_s=boot_wait_s + 2.0, retries=6)
        except Exception as e:                       # noqa: BLE001
            problems.append(f"board did not come back after reset ({e.__class__.__name__})")
    if c.wait_ms:
        time.sleep(c.wait_ms / 1000)

    values = {"lines": len(lines), "reply": text[:400]}
    return RunResult(c.name, "FAIL" if problems else "PASS", ms, "; ".join(problems), values, [], {"send": c.send})

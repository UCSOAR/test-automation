r"""Command tests: send the board's own debug commands, check the reply.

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

Numbers in the reply can be pulled out and checked:

    baro:
      send: baro1
      expect: "Baro07 read"
      values: {pressure: 'Pressure: (-?\d+)', temp: 'Temperature: (-?\d+)'}
      check: "pressure in [30000,110000]; temp != 0"     # same syntax as test limits
      sim: ["Debug Baro07 read", "Pressure: 88400", "Temperature: 2250"]   # simulator reply

`commands:` can also be a file name, and can pull in shared driver packs with
`use:` (see soartest/packs.py and packs/).
"""
from __future__ import annotations

import re
import time
from dataclasses import dataclass, field

from .dut import F_DESTRUCTIVE, F_MANUAL, F_SLOW, RunResult, TestDesc

SETTINGS = {"send", "expect", "not", "timeout_ms", "manual", "destructive", "slow",
            "reboots", "help", "wait_ms", "values", "check", "sim", "live", "then"}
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
    values: dict = field(default_factory=dict)   # name -> regex with one (number) group
    check: str = ""                 # expectation over the values: "pressure in [3e4,1.1e5]"
    sim: list = field(default_factory=list)      # what the simulator replies
    live: bool = False              # dashboard polls it as a live sensor (read-only commands only)
    then: str = ""                  # line sent after the reply (e.g. turn a stream off again)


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
            help=str(cfg.get("help", "")), values=dict(cfg.get("values") or {}),
            check=str(cfg.get("check") or ""), sim=_sim_lines(cfg.get("sim")),
            live=bool(cfg.get("live")), then=str(cfg.get("then") or "")))
    return out


def _sim_lines(v) -> list[str]:
    if v is None:
        return []
    if isinstance(v, str):
        return v.split("\n")
    return [str(x) for x in v]


_PLAIN = re.compile(r"[\\^$.|?*+()\[\]{}]")


def sim_replies(cfg: dict | None) -> dict[str, list[str]]:
    """send -> reply lines for the simulator, from the configured commands.
    Uses `sim:` if given, else the expected text when it is plain (no regex)."""
    out: dict[str, list[str]] = {}
    for c in parse((cfg or {}).get("commands")):
        if c.sim:
            out[c.send] = c.sim
        elif c.expect and not c.values and all(not _PLAIN.search(e) for e in c.expect):
            out[c.send] = list(c.expect)
        else:
            out.setdefault(c.send, [])
        if c.then:
            out.setdefault(c.then, [])                   # follow-up line: silent in the sim
    return out


def as_tests(cfg: dict) -> list[TestDesc]:
    tests = []
    for c in parse(cfg.get("commands")):
        bits = [f'send "{c.send}"']
        if c.expect:
            bits.append("expect " + ", ".join(f"/{e}/" for e in c.expect))
        if c.reject:
            bits.append("not " + ", ".join(f"/{e}/" for e in c.reject))
        if c.check:
            bits.append(f"check {c.check}")
        if c.reboots:
            bits.append("reboots")
        t = TestDesc(c.name, help=c.help or " · ".join(bits), timeout=c.timeout_ms, flags=c.flags)
        t.command = c
        tests.append(t)
    return tests


def run(dut, c: CommandSpec, boot_wait_s: float = 3.0) -> RunResult:
    """Send one command, collect the reply lines, judge them."""
    pats = [re.compile(e, re.I) for e in c.expect]
    vpats = {k: re.compile(v, re.I) for k, v in c.values.items()}
    rejs = [re.compile(e, re.I) for e in c.reject]
    dut.t.drain()
    t0 = time.monotonic()
    dut.t.write_line(c.send)
    deadline = t0 + c.timeout_ms / 1000
    lines: list[str] = []
    quiet_until = None
    unknown = re.compile(r"unknown command:\s*" + re.escape(c.send) + r"\s*$", re.I)
    rejected = False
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
        if unknown.search(line) and not any(p.search(line) for p in pats):
            rejected = True                 # the board doesn't have this command: no point waiting
            break
        text = "\n".join(lines)
        want = pats + list(vpats.values())
        if want and all(p.search(text) for p in want) and not quiet_until:
            quiet_until = time.monotonic() + 0.15   # grab trailing lines, then stop
    ms = int((time.monotonic() - t0) * 1000)
    if c.then:
        dut.t.write_line(c.then)
    text = "\n".join(lines)

    if rejected:
        values = {"lines": len(lines), "reply": text[:400]}
        return RunResult(c.name, "FAIL", ms, f"the board doesn't know '{c.send}' - the firmware on it is "
                         f"older than the source (rebuild and flash)", values, [], {"send": c.send})

    problems = [f"no reply matching /{p.pattern}/" for p in pats if not p.search(text)]
    problems += [f"reply contains /{r.pattern}/" for r in rejs if r.search(text)]
    vals: dict = {}
    for k, p in vpats.items():
        m = p.search(text)
        if not m:
            problems.append(f"no value '{k}' (/{p.pattern}/)")
            continue
        raw = m.group(1) if m.groups() else m.group(0)
        try:
            vals[k] = float(raw) if any(ch in raw for ch in ".eE") else int(raw, 0)
        except ValueError:
            vals[k] = raw
    if c.check and len(vals) == len(vpats):
        from .expect import check as check_expect
        problems += [f"check failed: {f}" for f in check_expect(c.check, vals)]

    if c.reboots:
        try:
            dut.hello(wait_s=boot_wait_s + 2.0, retries=6)
        except Exception as e:                       # noqa: BLE001
            problems.append(f"board did not come back after reset ({e.__class__.__name__})")
    if c.wait_ms:
        time.sleep(c.wait_ms / 1000)

    values = {**vals, "lines": len(lines), "reply": text[:400]}
    return RunResult(c.name, "FAIL" if problems else "PASS", ms, "; ".join(problems), values, [], {"send": c.send})

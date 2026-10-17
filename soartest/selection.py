"""Turn discovered tests + devices + config into concrete cases.

A generic test (sensor.read) becomes one case per device: sensor.read[imu],
sensor.read[baro], ... Patterns in soartest.yaml / on the command line match
any of: the case ("sensor.read[imu]" or "imu.read"), the test ("sensor.read"),
the suite ("sensor"), or the device ("imu"). Globs work ("*.whoami", "flash.*").
"""
from __future__ import annotations

from dataclasses import dataclass, field
from fnmatch import fnmatchcase

from .dut import F_DESTRUCTIVE, F_DEV_EXPECT, F_MANUAL, F_SLOW, Device, TestDesc


@dataclass
class Case:
    desc: TestDesc
    dev: Device | None = None
    args: dict = field(default_factory=dict)
    expect: str = ""
    skip_reason: str | None = None

    @property
    def name(self) -> str:
        return f"{self.desc.name}[{self.dev.name}]" if self.dev else self.desc.name

    def keys(self) -> list[str]:
        parts = self.desc.name.split(".")
        k = [self.name] + [".".join(parts[:i]) for i in range(1, len(parts) + 1)]   # cmd, cmd.system, ...
        if self.dev:
            k.append(self.dev.name)
            k.append(f"{self.dev.name}.{parts[-1]}")   # imu.read
        if self.desc.command is not None or getattr(self.desc, "proto", None) is not None:
            k.append(parts[-1])                    # "sysinfo", "open_mev"
        return k


def _glob(text: str, pattern: str) -> bool:
    return text == pattern or fnmatchcase(text, pattern.replace("[", "[[]"))


def _match(case: Case, pattern: str) -> bool:
    return any(_glob(k, pattern) for k in case.keys())


def _join(*parts: str) -> str:
    return "; ".join(p for p in parts if p and p.strip())


def expand(tests: list[TestDesc]) -> list[Case]:
    out = []
    for d in tests:
        if d.cls:
            out += [Case(d, dev) for dev in d.devices]
        else:
            out.append(Case(d))
    return out


def build_cases(tests: list[TestDesc], cfg: dict, only: list[str] | None = None) -> list[Case]:
    s = cfg["suites"]
    include = only or s.get("include") or ["*"]
    exclude = s.get("exclude") or []
    overrides = cfg.get("overrides") or {}
    cases = []
    for c in expand(tests):
        if not any(_match(c, p) for p in include) or any(_match(c, p) for p in exclude):
            continue

        ov: dict = {}
        for pat, o in overrides.items():          # file order: later / more specific wins
            if _match(c, pat):
                o = o or {}
                ov = {**ov, **o, "args": {**ov.get("args", {}), **(o.get("args") or {})}}

        dev_expect = c.dev.expect if (c.dev and c.desc.flags & F_DEV_EXPECT) else ""
        expect = ov["expect"] if "expect" in ov else _join(c.desc.expect, dev_expect)
        expect = _join(expect, ov.get("expect+", ""))

        skip = None
        named = bool(only) and any(p in (c.name, c.desc.name, f"{c.dev.name}.{c.desc.name.split('.')[-1]}" if c.dev else "") for p in only)
        if c.desc.flags & F_DESTRUCTIVE and not s.get("destructive") and not named:
            skip = "destructive (enable with --destructive or suites.destructive)"
        elif c.desc.flags & F_SLOW and not s.get("slow") and not named:
            skip = "slow (enable with --slow or suites.slow)"
        elif c.desc.flags & F_MANUAL and not s.get("manual") and not named:
            skip = "manual setup required (enable with --manual or suites.manual)"

        c.args, c.expect, c.skip_reason = dict(ov.get("args") or {}), expect, skip
        cases.append(c)
    return cases

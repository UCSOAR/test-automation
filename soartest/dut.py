"""Device-under-test client for the STS line protocol (see target/sts.h)."""
from __future__ import annotations

import json
import time
from dataclasses import dataclass, field

from .transport import Transport

F_DESTRUCTIVE, F_SLOW, F_MANUAL, F_HOST, F_DEV_EXPECT = 1, 2, 4, 8, 16
FLAG_NAMES = {F_DESTRUCTIVE: "destructive", F_SLOW: "slow", F_MANUAL: "manual", F_HOST: "host"}


class DutError(RuntimeError):
    pass


@dataclass
class Device:
    """One row of the board's STS_SENSORS / STS_FLASHES table."""
    cls: str            # "sensor" | "flash"
    name: str           # "imu"
    part: str = ""      # "LSM6DSO"
    expect: str = ""    # sensor.read checks this too


@dataclass
class TestDesc:
    __test__ = False  # not a pytest class
    name: str
    args: str = ""
    expect: str = ""
    help: str = ""
    timeout: int = 1000
    flags: int = 0
    cls: str = ""                                   # "" = one-off, else device class
    devices: list = field(default_factory=list)     # filled from @D lines
    command: object = None                          # CommandSpec for cmd.* tests
    proto: object = None                            # ProtoSpec for proto.* tests
    host: object = None                             # callable(dut, cfg) -> RunResult: host-side test (uart.debug_*)

    @property
    def suite(self) -> str:
        return self.name.split(".", 1)[0]

    @property
    def flag_names(self) -> list[str]:
        return [n for f, n in FLAG_NAMES.items() if self.flags & f]

    def arg_defaults(self) -> dict[str, str]:
        """'samples:u32=8, addr:u32=0x10' -> {'samples': '8', 'addr': '0x10'}"""
        out = {}
        for part in filter(None, (p.strip() for p in self.args.split(","))):
            key, _, rest = part.partition(":")
            _, _, default = rest.partition("=")
            out[key.strip()] = default.strip()
        return out


@dataclass
class RunResult:
    name: str
    status: str
    ms: int = 0
    msg: str = ""
    values: dict = field(default_factory=dict)
    logs: list = field(default_factory=list)
    args: dict = field(default_factory=dict)


class Dut:
    def __init__(self, transport: Transport, cmd_timeout: float = 2.0) -> None:
        self.t = transport
        self.cmd_timeout = cmd_timeout
        self.info: dict = {}
        self.devices: list[Device] = []
        self.shell = True               # False: board answers, but has no sts.c test shell

    # -- low level ---------------------------------------------------------
    def _next(self, deadline: float) -> tuple[str, dict] | None:
        while True:
            left = deadline - time.monotonic()
            if left <= 0:
                return None
            line = self.t.readline(left)
            if line is None:
                return None
            if len(line) >= 3 and line[0] == "@" and line[2] == " ":
                try:
                    return line[1], json.loads(line[3:])
                except json.JSONDecodeError:
                    self.t.noise.append(line)
            elif line:
                self.t.noise.append(line)   # firmware logs, boot banner, ...

    # -- commands ----------------------------------------------------------
    def hello(self, wait_s: float = 2.0, retries: int = 3) -> dict:
        """Handshake with the on-target test shell (sts.c). A board that answers but
        has no test shell (only its normal DebugTask) is still usable: board command
        tests (cmd.*) and protobuf tests (proto.*) run, on-target tests are skipped."""
        seen = len(self.t.noise)
        for _ in range(retries):
            self.t.drain()
            self.t.write_line("sts hello")
            deadline = time.monotonic() + wait_s / retries
            while (m := self._next(deadline)) is not None:
                if m[0] == "H":
                    self.info = m[1]
                    return self.info
            if any("sts hello" in n for n in self.t.noise[seen:]):
                break                                    # DebugTask rejected it: no need to retry
        fresh = self.t.noise[seen:]
        if fresh:                                        # alive, just no test shell
            self.shell = False
            self.info = {"board": "no test shell (DebugTask only)", "fw": "?", "proto": 0, "n": 0,
                         "shell": False}
            return self.info
        tail = "\n  ".join(self.t.noise[-5:]) or "(nothing)"
        raise DutError(f"no reply from the board on {getattr(self.t, 'port', '?')} (wrong port, baud, "
                       f"or the board isn't running?). Last lines:\n  {tail}")

    def list_tests(self) -> list[TestDesc]:
        if not self.shell:
            self.devices = []
            return []
        self.t.write_line("sts list")
        deadline = time.monotonic() + self.cmd_timeout
        tests, devices = [], []
        while (m := self._next(deadline)) is not None:
            kind, obj = m
            if kind == "T":
                tests.append(TestDesc(obj["name"], obj.get("args", ""), obj.get("expect", ""),
                                      obj.get("help", ""), obj.get("timeout", 1000), obj.get("flags", 0),
                                      obj.get("class", "")))
            elif kind == "D":
                devices.append(Device(obj["class"], obj["name"], obj.get("part", ""), obj.get("expect", "")))
            elif kind == "E":
                if obj.get("n") != len(tests) or obj.get("nd", len(devices)) != len(devices):
                    raise DutError(f"list truncated: got {len(tests)}/{obj.get('n')} tests, "
                                   f"{len(devices)}/{obj.get('nd')} devices (UART overrun?)")
                for t in tests:
                    t.devices = [d for d in devices if d.cls == t.cls] if t.cls else []
                self.devices = devices
                return sorted(tests, key=lambda t: t.name)
        raise DutError("timeout waiting for test list")

    def run(self, name: str, args: dict | None = None, timeout_ms: int = 1000) -> RunResult:
        args = {k: v for k, v in (args or {}).items() if v is not None}
        argstr = " ".join(f"{k}={_fmt(v)}" for k, v in args.items())
        self.t.drain()                      # drop late output from a previous timeout
        self.t.write_line(f"sts run {name} {argstr}".rstrip())
        deadline = time.monotonic() + timeout_ms / 1000 + 1.0   # +1 s link margin
        values, logs = {}, []
        while (m := self._next(deadline)) is not None:
            kind, obj = m
            if kind == "V":
                values[obj["k"]] = obj["v"]
            elif kind == "L":
                logs.append(obj.get("m", ""))
            elif kind == "R":
                return RunResult(obj.get("name", name), obj["status"], obj.get("ms", 0),
                                 obj.get("msg", ""), values, logs, args)
        return RunResult(name, "TIMEOUT", timeout_ms, f"no @R within {timeout_ms} ms (+1 s)", values, logs, args)

    def close(self) -> None:
        self.t.close()


def _fmt(v) -> str:
    if isinstance(v, bool):
        return "1" if v else "0"
    if isinstance(v, (bytes, bytearray)):
        return v.hex()
    s = str(v)
    if " " in s:
        raise ValueError(f"arg values cannot contain spaces: {s!r}")
    return s

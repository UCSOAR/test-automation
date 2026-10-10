"""Host-side hooks: run Python around a device test (CAN adapter, scopes, PSUs...).

A hook is a generator. Code before `yield` runs before the board executes the
test (you may edit ctx.args); `yield` returns the RunResult; code after it
can assert extra things.

    from soartest.hooks import hook

    @hook("can.tx")
    def frame_reaches_bus(ctx):
        bus = ctx.can()                    # skips test if can.enabled is false
        result = yield                     # <- board runs can.tx here
        msg = bus.recv(timeout=1.0)
        ctx.require(msg is not None, "no frame on the bus")
        ctx.require(msg.arbitration_id == int(ctx.args["id"], 0), "wrong id")

Register extra hook files via `hooks: [path/to/file.py]` in soartest.yaml.
"""
from __future__ import annotations

import importlib.util
import threading
import time
from fnmatch import fnmatch
from pathlib import Path

import pytest

_HOOKS: list[tuple[str, callable]] = []


def hook(pattern: str):
    def deco(fn):
        _HOOKS.append((pattern, fn))
        return fn
    return deco


def hooks_for(name: str):
    return [fn for pat, fn in _HOOKS if fnmatch(name, pat)]


def load_hook_files(paths: list[str], root: str) -> None:
    for p in paths or []:
        path = (Path(root) / p).resolve()
        spec = importlib.util.spec_from_file_location(f"soartest_user_hooks_{path.stem}", path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)


class HookCtx:
    def __init__(self, dut, case, cfg, args: dict, session: dict):
        self.dut, self.case, self.cfg, self.args = dut, case, cfg, args
        self._session = session

    def require(self, cond, msg: str) -> None:
        if not cond:
            pytest.fail(f"[hook] {msg}", pytrace=False)

    def skip(self, why: str) -> None:
        pytest.skip(why)

    def can(self):
        """Session-shared python-can Bus from the `can:` config section."""
        c = self.cfg["can"]
        if not c.get("enabled"):
            self.skip("host CAN adapter disabled (can.enabled: false)")
        if "can_bus" not in self._session:
            try:
                import can
            except ImportError:
                self.skip("python-can not installed (pip install soartest[can])")
            self._session["can_bus"] = can.Bus(interface=c["interface"], channel=c["channel"],
                                               bitrate=c.get("bitrate", 500000))
        bus = self._session["can_bus"]
        while bus.recv(timeout=0) is not None:   # flush stale frames
            pass
        return bus


# --------------------------------------------------------------------------
# Built-in hooks for the stock suites
# --------------------------------------------------------------------------
@hook("uart.echo")
def _uart_echo(ctx):
    sent = str(ctx.args["data"]).lower().removeprefix("0x")
    result = yield
    ctx.require(result.values.get("echo") == sent,
                f"echo mismatch: sent {sent}, got {result.values.get('echo')}")


@hook("can.tx")
def _can_tx(ctx):
    bus = ctx.can()
    want_id = int(str(ctx.args["id"]), 0)
    want = bytes.fromhex(str(ctx.args["data"]))
    yield
    deadline = time.monotonic() + 1.0
    while time.monotonic() < deadline:
        msg = bus.recv(timeout=0.1)
        if msg and msg.arbitration_id == want_id:
            ctx.require(bytes(msg.data) == want, f"payload {bytes(msg.data).hex()} != {want.hex()}")
            return
    ctx.require(False, f"frame 0x{want_id:X} never seen on {ctx.cfg['can']['channel']}")


@hook("can.rx")
def _can_rx(ctx):
    bus = ctx.can()                      # skips first if adapter disabled
    import can
    frame = can.Message(arbitration_id=0x2A0, data=bytes([0x55, 0xAA]), is_extended_id=False)
    threading.Timer(0.2, lambda: bus.send(frame)).start()   # send while board waits
    result = yield
    ctx.require(result.values.get("id") == 0x2A0, f"board saw id {result.values.get('id')}")
    ctx.require(result.values.get("data") == "55aa", f"board saw data {result.values.get('data')}")

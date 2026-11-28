"""pytest plugin: one pytest case per discovered on-target test."""
from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

import pytest

from .dut import Dut
from .expect import check
from .hooks import HookCtx, hooks_for
from .selection import Case


class SoarPlugin:
    def __init__(self, cfg: dict, dut: Dut, cases: list[Case], proto=None):
        self.cfg, self.board, self.cases = cfg, dut, cases
        self.proto = proto                      # ProtoLink for proto.* tests (or None)
        self.session_state: dict = {}
        self.records: list[dict] = []
        self.outcomes: dict[str, str] = {}      # case name -> PASS / FAIL / SKIP (from pytest)

    # ---- collection ------------------------------------------------------
    def pytest_configure(self, config):
        for suite in sorted({c.desc.suite for c in self.cases}):
            config.addinivalue_line("markers", f"{suite}: SOAR '{suite}' suite")

    def pytest_generate_tests(self, metafunc):
        if "case" in metafunc.fixturenames:
            metafunc.parametrize(
                "case",
                [pytest.param(c, id=c.name, marks=[getattr(pytest.mark, c.desc.suite)]) for c in self.cases],
            )

    @pytest.fixture(scope="session")
    def dut(self) -> Dut:
        """Use in your own scenario tests: dut.run('sensor.read', {'dev': 'baro', 'samples': 4})."""
        return self.board

    @pytest.fixture(scope="session")
    def soar(self) -> "SoarPlugin":
        return self

    # ---- execution -------------------------------------------------------
    def execute(self, case: Case, record_property=None) -> None:
        if case.skip_reason:
            pytest.skip(case.skip_reason)
        if case.desc.command is not None:
            return self._execute_command(case)
        if case.desc.proto is not None:
            return self._execute_proto(case)
        if case.desc.host is not None:
            return self._execute_host(case)

        args = {**case.desc.arg_defaults(), **case.args}
        if case.dev:
            args["dev"] = case.dev.name
        ctx = HookCtx(self.board, case, self.cfg, args, self.session_state)
        gens = []
        for h in hooks_for(case.name):
            g = h(ctx)
            try:
                next(g)
                gens.append(g)
            except StopIteration:
                pass

        res = self.board.run(case.desc.name, ctx.args, case.desc.timeout)
        values = {**res.values, "status": res.status}
        self.records.append({"name": case.name, "test": case.desc.name,
                             "dev": case.dev.name if case.dev else None, "status": res.status, "ms": res.ms, "msg": res.msg,
                             "args": res.args, "values": res.values, "expect": case.expect})
        if record_property:
            for k, v in res.values.items():
                record_property(k, v)

        report = _describe(case, res)
        checks_status = "status" in case.expect
        if not checks_status:
            if res.status == "SKIP":
                pytest.skip(f"board skipped: {res.msg}")
            if res.status != "PASS":
                pytest.fail(f"board returned {res.status}: {res.msg}\n{report}", pytrace=False)

        fails = check(case.expect, values)
        if fails:
            pytest.fail("\n".join(["expectation failed:", *[f"  x {f}" for f in fails], report]), pytrace=False)

        for g in gens:
            try:
                g.send(res)
            except StopIteration:
                pass

    def _execute_command(self, case: Case) -> None:
        from .commands import run as run_command
        c = case.desc.command
        res = run_command(self.board, c, float(self.cfg["target"].get("boot_wait_s", 2.0)))
        self.records.append({"name": case.name, "test": case.desc.name, "dev": None, "status": res.status,
                             "ms": res.ms, "msg": res.msg, "args": res.args, "values": res.values,
                             "expect": case.desc.help})
        if res.status != "PASS":
            reply = "\n".join(f"    | {l}" for l in res.values["reply"].splitlines()) or "    | (no reply)"
            pytest.fail(f"command check failed: {res.msg}\n  sent:   {c.send!r}\n"
                        f"  wanted: {case.desc.help}\n  reply ({res.ms} ms):\n{reply}", pytrace=False)

    def _execute_host(self, case: Case) -> None:
        res = case.desc.host(self.board, self.cfg)
        self.records.append({"name": case.name, "test": case.desc.name, "dev": None, "status": res.status,
                             "ms": res.ms, "msg": res.msg, "args": res.args, "values": res.values,
                             "expect": case.desc.help})
        if res.status != "PASS":
            vals = " ".join(f"{k}={v}" for k, v in res.values.items())
            pytest.fail(f"{case.name}: {res.msg}\n  {vals}", pytrace=False)

    def _execute_proto(self, case: Case) -> None:
        s = case.desc.proto
        if self.proto is None:
            pytest.skip("no protocol UART: set proto.port in soartest.yaml (or --proto-port)")
        from .proto import ProtoError
        try:
            ex = self.proto.send(s.short)
        except ProtoError as e:
            pytest.fail(f"cannot build the message: {e}", pytrace=False)
        self.records.append({"name": case.name, "test": case.desc.name, "dev": None, "status": ex["status"],
                             "ms": ex["ms"], "msg": "; ".join(f"{c['want']}: {c['detail']}" for c in ex["checks"]
                                                              if c["status"] == "fail"),
                             "args": {"send": s.send}, "values": {"wire": ex["sent"]["parts"].get("wire", "")},
                             "expect": case.desc.help})
        from .protolink import summary
        lines = [f"  sent:   {ex['sent']['wrapper']} {summary(ex['sent']['fields'])}",
                 f"  wire:   {ex['sent']['parts'].get('wire', '')}"]
        for c in ex["checks"]:
            mark = {"pass": "ok", "fail": "x ", "manual": "? ", "unchecked": "- "}[c["status"]]
            lines.append(f"  {mark} {c['what']}: {c['want']}  ({c['detail']})")
        lines += [f"  debug | {l}" for l in (ex["debug"] or [])[-6:]]
        lines += [f"  frame | {f['kind']} {f['text']}" for f in ex["frames"] if not f["kind"].startswith(
            ("ControlMessage.sys_state", "TelemetryMessage"))][-6:]
        if ex["status"] == "FAIL":
            pytest.fail("proto check failed:\n" + "\n".join(lines), pytrace=False)
        if ex["status"] == "SKIP":
            pytest.skip("nothing could be checked automatically (connect the debug UART too)")

    def pytest_runtest_logreport(self, report):
        if "[" not in report.nodeid:
            return
        name = report.nodeid.split("[", 1)[1].rsplit("]", 1)[0]
        if report.when == "call" or report.outcome != "passed":
            st = "PASS" if report.passed else "SKIP" if report.skipped else "FAIL"
            if self.outcomes.get(name) != "FAIL":
                self.outcomes[name] = st

    # ---- reporting -------------------------------------------------------
    def pytest_sessionfinish(self, session, exitstatus):
        out = Path(self.cfg["_root"]) / self.cfg.get("report_dir", "test-reports")
        out.mkdir(parents=True, exist_ok=True)
        doc = {"time": dt.datetime.now().isoformat(timespec="seconds"), "board": self.board.info,
               "profile": self.cfg.get("_profile"), "port": getattr(self.board.t, "port", "?"),
               "results": self.records}
        (out / "last_run.json").write_text(json.dumps(doc, indent=2))
        bus = self.session_state.get("can_bus")
        if bus is not None:
            bus.shutdown()


def _describe(case: Case, res) -> str:
    args = " ".join(f"{k}={v}" for k, v in res.args.items()) or "-"
    vals = " ".join(f"{k}={v}" for k, v in res.values.items()) or "-"
    lines = [f"  test:   {case.name}  ({case.desc.help})", f"  args:   {args}",
             f"  values: {vals}", f"  expect: {case.expect or '-'}"]
    if res.logs:
        lines.append("  logs:   " + " | ".join(res.logs[-5:]))
    return "\n".join(lines)

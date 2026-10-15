"""Self-tests for soar-test (no hardware): `pytest tests/` in the submodule."""
import shutil

import pytest

from soartest import config, expect
from soartest.dut import Device, Dut, TestDesc
from soartest.selection import build_cases
from soartest.transport import open_transport


@pytest.mark.parametrize("expr,vals,ok", [
    ("id==0x6C", {"id": 0x6C}, True),
    ("id in {0x6C,0x47}", {"id": 0x47}, True),
    ("p in [1,2]", {"p": 2.5}, False),
    ("sw~^ROM", {"sw": "ROM 4.04"}, True),
    ("a>=1; b<2", {"a": 1, "b": 3}, False),
    ("missing==1", {}, False),
])
def test_expect(expr, vals, ok):
    assert (expect.check(expr, vals) == []) is ok


def test_arg_defaults():
    d = TestDesc("x.y", args="a:u32=8, b:hex=dead, c:str")
    assert d.arg_defaults() == {"a": "8", "b": "dead", "c": ""}


def _tests():
    imu, baro = Device("sensor", "imu", expect="acc_norm>9"), Device("sensor", "baro", expect="p>1")
    nor = Device("flash", "nor")
    return [TestDesc("flash.rw", flags=1, cls="flash", devices=[nor]),
            TestDesc("sensor.read", flags=16, cls="sensor", devices=[imu, baro]),
            TestDesc("sensor.whoami", expect="id_match==1", cls="sensor", devices=[imu, baro]),
            TestDesc("uart.echo")]


def test_selection_expands_devices_and_gates():
    cfg = config.load(cli={})
    cases = {c.name: c for c in build_cases(_tests(), cfg)}
    assert set(cases) == {"flash.rw[nor]", "sensor.read[imu]", "sensor.read[baro]",
                          "sensor.whoami[imu]", "sensor.whoami[baro]", "uart.echo"}
    assert cases["flash.rw[nor]"].skip_reason and not cases["uart.echo"].skip_reason
    assert cases["sensor.read[imu]"].expect == "acc_norm>9"          # device expect applied
    assert cases["sensor.whoami[imu]"].expect == "id_match==1"       # ...only where flagged
    assert not build_cases(_tests(), cfg, ["flash.rw"])[0].skip_reason


@pytest.mark.parametrize("pattern,want", [
    ("imu", {"sensor.read[imu]", "sensor.whoami[imu]"}),
    ("sensor.read", {"sensor.read[imu]", "sensor.read[baro]"}),
    ("sensor.read[baro]", {"sensor.read[baro]"}),
    ("*.whoami", {"sensor.whoami[imu]", "sensor.whoami[baro]"}),
    ("flash", {"flash.rw[nor]"}),
    ("imu.read", {"sensor.read[imu]"}),
    ("baro.*", {"sensor.read[baro]", "sensor.whoami[baro]"}),
])
def test_selection_patterns(pattern, want):
    assert {c.name for c in build_cases(_tests(), config.load(cli={}), [pattern])} == want


def test_overrides_per_device():
    cfg = config.load(cli={})
    cfg["overrides"] = {"sensor.read": {"args": {"samples": 4}}, "baro": {"expect+": "p<2"}}
    cases = {c.name: c for c in build_cases(_tests(), cfg)}
    assert cases["sensor.read[imu]"].args == {"samples": 4}
    assert cases["sensor.read[baro]"].expect == "p>1; p<2"


@pytest.fixture(params=["sim", "sim-c"])
def sim_port(request):
    if request.param == "sim-c" and not (shutil.which("make") and (shutil.which("cc") or shutil.which("gcc"))):
        pytest.skip("no C toolchain")
    return request.param


def test_python_sim_matches_c_suites():
    """The pure-Python sim must advertise exactly what the C suites do."""
    if not (shutil.which("make") and (shutil.which("cc") or shutil.which("gcc"))):
        pytest.skip("no C toolchain")
    py, c = Dut(open_transport("sim", 0)), Dut(open_transport("sim-c", 0))
    try:
        py.hello(); c.hello()
        assert [vars(t) for t in py.list_tests()] == [vars(t) for t in c.list_tests()]
        assert py.devices == c.devices
    finally:
        py.close(); c.close()


def test_sim_end_to_end(sim_port):
    dut = Dut(open_transport(sim_port, 0))
    try:
        assert dut.hello()["proto"] == 1
        names = {t.name for t in dut.list_tests()}
        assert {"uart.echo", "flash.rw", "sensor.read", "can.loopback"} <= names
        assert {d.name for d in dut.devices} >= {"imu", "baro", "nor"}
        r = dut.run("flash.rw", {"dev": "nor", "len": 512}, 3000)
        assert r.status == "PASS" and r.values["mismatch"] == 0
        r = dut.run("flash.write", {"dev": "nor", "data": "deadbeef"}, 3000)
        assert r.values["read_back"] == "deadbeef"
        r = dut.run("sensor.read", {"dev": "baro", "samples": 4})
        assert 80000 < r.values["pressure_pa"] < 95000
        w = dut.run("sensor.write", {"dev": "imu"})
        assert w.values["match"] == 1 and w.values["restored"] == 1
        assert dut.run("sensor.read", {"dev": "radio"}).status == "SKIP"   # no sample fn
        assert dut.run("sensor.read").status == "ERROR"                     # dev= required
        assert dut.run("uart.loopback").status == "SKIP"        # weak driver default
        assert dut.run("nope").status == "ERROR"
    finally:
        dut.close()


def test_commands_parse_blocks_and_inheritance():
    from soartest.commands import parse
    tree = {"not": "unknown", "timeout_ms": 300,
            "system": {"sysinfo": "Heap", "neg": {"send": "bogus", "expect": "unknown", "not": []}},
            "valves": {"manual": True, "open": {}, "deep": {"inner": {"send": "x y"}}}}
    c = {x.name: x for x in parse(tree)}
    assert set(c) == {"cmd.system.sysinfo", "cmd.system.neg", "cmd.valves.open", "cmd.valves.deep.inner"}
    assert c["cmd.system.sysinfo"].expect == ["Heap"] and c["cmd.system.sysinfo"].reject == ["unknown"]
    assert c["cmd.system.sysinfo"].send == "sysinfo" and c["cmd.system.sysinfo"].timeout_ms == 300
    assert c["cmd.system.neg"].reject == [] and c["cmd.system.neg"].send == "bogus"
    assert c["cmd.valves.deep.inner"].flags & 4 and c["cmd.valves.deep.inner"].send == "x y"


@pytest.mark.parametrize("port", ["sim", "sim-c"])
def test_commands_against_sim(port, sim_port_ok=None):
    if port == "sim-c" and not (shutil.which("make") and (shutil.which("cc") or shutil.which("gcc"))):
        pytest.skip("no C toolchain")
    from soartest.commands import parse, run
    dut = Dut(open_transport(port, 0))
    try:
        dut.hello()
        cmds = {c.name: c for c in parse({"not": "unknown command", "sysinfo": "Heap Use", "tct": "Thermocouple",
                                          "bad": {"send": "zzz", "expect": "unknown command", "not": []},
                                          "wrong": {"send": "zzz"}, "silent": {"send": "o"},
                                          "sysreset": {"expect": "reset requested", "reboots": True}})}
        assert run(dut, cmds["cmd.sysinfo"]).status == "PASS"
        assert run(dut, cmds["cmd.tct"]).status == "PASS"
        assert run(dut, cmds["cmd.bad"]).status == "PASS"
        assert run(dut, cmds["cmd.wrong"]).status == "FAIL"           # rejected by board
        assert run(dut, cmds["cmd.silent"]).status == "PASS"
        assert run(dut, cmds["cmd.sysreset"], boot_wait_s=0.5).status == "PASS"
        assert dut.run("sensor.whoami", {"dev": "imu"}).status == "PASS"   # shell still works after
    finally:
        dut.close()


@pytest.mark.parametrize("port", ["sim", "sim-c"])
def test_device_test_alias(port):
    if port == "sim-c" and not (shutil.which("make") and (shutil.which("cc") or shutil.which("gcc"))):
        pytest.skip("no C toolchain")
    import time
    dut = Dut(open_transport(port, 0))
    try:
        dut.hello()
        r = dut.run("imu.read", {"samples": 2})                    # machine alias
        assert r.status == "PASS" and "acc_norm" in r.values
        dut.t.drain(); dut.t.write_line("baro.whoami")             # typed alias (Termite)
        time.sleep(0.3)
        lines = []
        while (l := dut.t.readline(0.2)) is not None:
            lines.append(l)
        assert any("sensor.whoami[baro]" in l and "PASS" in l for l in lines), lines
    finally:
        dut.close()


def test_builtin_profiles_without_yaml(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)                 # no soartest.yaml anywhere up the tree here
    cfg = config.load(profile="smoke", cli={})
    assert "sensor.whoami" in cfg["suites"]["include"]


def test_dashboard_backend(tmp_path, monkeypatch):
    """Drive the `sts dash` API against the simulator, end to end."""
    import json, threading, time, urllib.request
    from http.server import ThreadingHTTPServer
    from soartest import dashboard_server as ds

    monkeypatch.chdir(tmp_path)
    cfg = config.load(cli={"target.port": "sim"})
    hub = ds.Hub()
    board = ds.Board(cfg, hub)
    board.connect()
    assert board.dut is not None, board.error
    threading.Thread(target=board.poll_loop, daemon=True).start()
    srv = ThreadingHTTPServer(("127.0.0.1", 0), ds.make_handler(board, hub))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"

    def get(p):
        return json.load(urllib.request.urlopen(base + p))

    def post(p, b):
        r = urllib.request.Request(base + p, data=json.dumps(b).encode(), headers={"Content-Type": "application/json"})
        return json.load(urllib.request.urlopen(r))

    try:
        st = get("/api/state")
        assert st["connected"] and any(c["name"] == "sensor.read[imu]" for c in st["cases"])
        post("/api/poll", {"enabled": True, "rate_hz": 10, "devices": ["imu"]})
        time.sleep(0.6)
        post("/api/poll", {"enabled": False})
        assert len(get("/api/readings?dev=imu")) >= 2
        post("/api/run", {"patterns": ["imu.whoami"]})
        for _ in range(50):
            time.sleep(0.05)
            if not board.running and board.last_results:
                break
        assert [r["status"] for r in board.last_results] == ["PASS"]
        post("/api/config", {"overrides": {"sensor.whoami[imu]": {"expect": "id==0x00"}}})
        assert (tmp_path / "soartest.dashboard.yaml").is_file()
        assert config.load(cli={})["overrides"]["sensor.whoami[imu]"]["expect"] == "id==0x00"
        board.last_results = []
        post("/api/run", {"patterns": ["imu.whoami"]})
        for _ in range(50):
            time.sleep(0.05)
            if not board.running and board.last_results:
                break
        assert board.last_results[0]["status"] == "FAIL"          # saved override took effect
    finally:
        srv.shutdown()
        board.dut.close()

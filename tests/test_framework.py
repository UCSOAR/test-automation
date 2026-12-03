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
        assert get("/api/proto")["connected"]                       # --port sim => simulated protocol UART
        pv = post("/api/proto/preview", {"text": "PBB_CLOSE_MEV"})
        assert pv["expect"]["debug"] == ["Received PBB Command Message"]
        ex = post("/api/proto/send", {"text": "PBB_CLOSE_MEV corrupt=crc"})
        assert ex["status"] == "PASS" and any(f["kind"] == "ControlMessage.nack" for f in ex["frames"])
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


# ---- protobuf (SoarProto) ------------------------------------------------------
def test_proto_codec_roundtrip():
    from soartest.proto import Codec, Schema, cobs_decode, cobs_encode, crc16_xmodem, unframe
    assert crc16_xmodem(b"123456789") == 0x31C3                       # CRC-16/XMODEM check value
    assert cobs_encode(b"\x11\x22\x00\x33") == b"\x03\x11\x22\x02\x33"
    for blob in (bytes(i % 256 for i in range(600)), b"\x01" * 254, b"\x01" * 255, b"", b"\x00\x00"):
        assert cobs_decode(cobs_encode(blob)) == blob
    c = Codec(Schema.load())
    o = c.build("PBB_OPEN_MEV")
    assert o.wrapper == "CommandMessage" and o.fields["pbb_command"] == {"command_enum": "PBB_OPEN_MEV"}
    assert o.fields["source"] == "NODE_DMB" and o.fields["target"] == "NODE_PBB"
    f = unframe(o.wire[:-1])
    assert f.msg_id == 3 and not f.error and f.payload == o.payload
    assert "CRC" in unframe(c.build("PBB_OPEN_MEV corrupt=crc").wire[:-1]).error
    j = c.build('ControlMessage {"ping": {"ping_ack_id": 7}} source=NODE_RCU')
    assert j.fields["ping"] == {"ping_ack_id": 7} and j.fields["source"] == "NODE_RCU"
    neg = c.build("TelemetryMessage baro.baro_pressure=-5")
    assert c.s.decode("TelemetryMessage", neg.payload)["baro"]["baro_pressure"] == -5


@pytest.mark.parametrize("name", ["valves.open_mev", "valves.close_mev", "robustness.bad_crc", "robustness.bad_cobs",
                                  "robustness.too_short", "robustness.wrong_source", "robustness.ping"])
def test_proto_template_messages_against_sim(name, tmp_path, monkeypatch):
    from soartest.protolink import open_proto
    monkeypatch.chdir(tmp_path)
    shutil.copy(config.TEMPLATE, tmp_path / "soartest.yaml")
    cfg = config.load(cli={"target.port": "sim"})
    t = open_transport("sim", 0)
    link = open_proto(cfg, t)
    try:
        ex = link.send(name)
        assert ex["status"] == "PASS", ex["checks"]
    finally:
        link.close()
        t.close()


def test_proto_wrong_expectation_fails(tmp_path, monkeypatch):
    from soartest.protolink import open_proto
    monkeypatch.chdir(tmp_path)
    (tmp_path / "soartest.yaml").write_text(
        "proto:\n  messages:\n    wants_ack: {send: PBB_OPEN_MEV, reply: ack}\n")
    cfg = config.load(cli={"target.port": "sim"})
    t = open_transport("sim", 0)
    link = open_proto(cfg, t)
    try:
        ex = link.send("wants_ack")
        assert ex["status"] == "FAIL"                     # PBB never ACKs: the check must catch it
    finally:
        link.close()
        t.close()


def test_sim_served_over_tcp(tmp_path, monkeypatch):
    import socket, threading, time
    from soartest.simport import serve_sim
    monkeypatch.chdir(tmp_path)
    cfg = config.load(cli={"target.port": "sim"})
    port = 7600 + (int(time.time()) % 300)
    threading.Thread(target=serve_sim, args=(cfg, {k: "" for k in "gry dbx"}), kwargs={"tcp": port},
                     daemon=True).start()
    for _ in range(50):
        try:
            s = socket.create_connection(("127.0.0.1", port))
            break
        except OSError:
            time.sleep(0.05)
    s.settimeout(1)
    s.sendall(b"imu.read\r\n")
    got = b""
    deadline = time.time() + 2
    while b"PASS" not in got and time.time() < deadline:
        got += s.recv(4096)
    s.close()
    assert b"sensor.read[imu]" in got and b"PASS" in got


# ---- command packs ---------------------------------------------------------------
def test_packs_expand_and_run_on_sim(tmp_path, monkeypatch):
    """A board file that only names packs + its own command names gets full tests,
    and the simulator answers them (values parsed and checked)."""
    from soartest.commands import parse, run as run_command
    monkeypatch.chdir(tmp_path)
    (tmp_path / "test").mkdir()
    (tmp_path / "test" / "commands.yaml").write_text(
        "not: unknown command\n"
        "use:\n  - system\n"
        "  - {pack: baro_ms56xx, as: baro11, with: {cmd: baro2, label: Baro11, pressure_check: 'pressure in [80000,95000]'}}\n"
        "  - {pack: flash_mx66, skip: [clear]}\n"
        "extra:\n  hello: {send: hi, expect: x}\n")
    (tmp_path / "soartest.yaml").write_text("commands: test/commands.yaml\n")
    cfg = config.load(cli={"target.port": "sim"})
    specs = {c.name: c for c in parse(cfg["commands"])}
    assert {"cmd.system.sysinfo", "cmd.baro11.read", "cmd.flash.selftest", "cmd.extra.hello"} <= set(specs)
    assert "cmd.flash.clear" not in specs
    assert specs["cmd.baro11.read"].send == "baro2"
    dut = Dut(open_transport("sim", 0, cfg))
    try:
        r = run_command(dut, specs["cmd.baro11.read"])
        assert r.status == "PASS" and r.values["pressure"] == 88400, r.msg
        r = run_command(dut, specs["cmd.system.sysinfo"])
        assert r.status == "PASS" and r.values["heap"] > 1024, r.msg
    finally:
        dut.t.close()


def test_board_without_test_shell_runs_command_tests():
    """A board with only its DebugTask (no sts.c) still runs cmd.* tests."""
    from soartest.commands import CommandSpec, run as run_command
    from soartest.transport import Transport

    class DebugOnly(Transport):
        port = "fake"

        def _write(self, s):
            self._rx("Current System Free Heap: 1000 Bytes" if s == "sysinfo" else f"Debug, unknown command: {s}")

    dut = Dut(DebugOnly())
    info = dut.hello(wait_s=3)
    assert dut.shell is False and info["n"] == 0 and dut.list_tests() == []
    r = run_command(dut, CommandSpec("cmd.sysinfo", "sysinfo", expect=["Free Heap"], reject=["unknown command"]))
    assert r.status == "PASS", r.msg


# ---- profiler ----------------------------------------------------------------------
FIRMWARE_PROF = [   # what SoarOS/Profiler/ProfilerTask.cpp prints (after the transport splits lines)
    "\x1b[2J\x1b[HTask Name, Task State, Task Priority, Stack High Water Mark (words), Task CPU Usage",
    "",
    "IDLE, Ready, 0, 108, 90%",
    "Tmr Svc, Blocked, 2, 236, <1%",
    "CANTask, Blocked, 2, 30, 5%",
    "ProfilerTask, Executing, 1, 300, ?",
    "",
    "Free Heap (bytes), Min Ever Free Heap (bytes)",
    "19296, 512",
]


def test_profiler_parse():
    from soartest import profiler
    r = profiler.parse(["noise", *FIRMWARE_PROF])
    assert r["ok"], r
    assert [t["task"] for t in r["tasks"]] == ["IDLE", "CANTask", "Tmr Svc", "ProfilerTask"]   # busiest first
    tmr = next(t for t in r["tasks"] if t["task"] == "Tmr Svc")                                  # space in the name
    assert tmr == {"task": "Tmr Svc", "state": "Blocked", "prio": 2, "stack_free": 944, "stack_words": 236,
                   "cpu": 0.0, "cpu_text": "<1%"}
    assert r["summary"] == {"heap_free": 19296, "heap_min": 512, "min_stack_free": 120,
                            "min_stack_task": "CANTask", "idle": 90.0}
    assert not profiler.parse(FIRMWARE_PROF[:-1])["ok"]                     # heap numbers missing
    assert not profiler.parse(["Debug, unknown command: profile"])["ok"]


def test_profiler_pack(tmp_path, monkeypatch):
    """`profile`, values from the table, then `stop profiling`; a too-low heap fails the check."""
    from soartest.commands import parse, run as run_command
    monkeypatch.chdir(tmp_path)
    (tmp_path / "soartest.yaml").write_text("commands:\n  use: [profiler]\n")
    cfg = config.load(cli={"target.port": "sim"})
    spec = {c.name: c for c in parse(cfg["commands"])}["cmd.system.profile"]
    assert spec.send == "profile" and spec.then == "stop profiling"
    dut = Dut(open_transport("sim", 0, cfg))
    sent = []
    dut.t.listeners.append(lambda d, line: sent.append(line) if d == ">" else None)
    try:
        r = run_command(dut, spec)
        assert r.status == "PASS" and r.values["heap_min"] == 18640, r.msg
        assert sent[-1] == "stop profiling"
    finally:
        dut.t.close()
    low_heap = {"commands": {"x": {"send": "profile", "sim": FIRMWARE_PROF}}}      # heap_min 512 < 1024
    dut = Dut(open_transport("sim", 0, low_heap))
    try:
        r = run_command(dut, spec)
        assert r.status == "FAIL" and "heap_min" in r.msg, r.msg
    finally:
        dut.t.close()


def test_profiler_run_on_sim(tmp_path, monkeypatch):
    from soartest import profiler
    monkeypatch.chdir(tmp_path)
    (tmp_path / "soartest.yaml").write_text("commands:\n  use: [profiler]\n")
    cfg = config.load(cli={"target.port": "sim"})
    dut = Dut(open_transport("sim", 0, cfg))
    try:
        r = profiler.run(dut, timeout_s=3)
        assert r["ok"] and r["summary"]["min_stack_task"] == "CANTask" and r["summary"]["min_stack_free"] == 212
    finally:
        dut.t.close()


# ---- auto-configuration from DebugTask.cpp ------------------------------------------
DEBUGTASK_CPP = r'''
#include "DebugTask.hpp"
void DebugTask::HandleDebugMessage(const char *msg)
{
    if (strncmp(msg, "rsc ", 4) == 0) { FlightTask::Inst().SendCommand(Command(CONTROL_ACTION, 1)); }
    else if (strcmp(msg, "sysreset") == 0) { SOAR_ASSERT(false, "System reset requested"); }
    else if (strcmp(msg, "sysinfo") == 0) { SOAR_PRINT("Current System Free Heap: %d Bytes\n", 1); }
    else if (strcmp(msg, "ptc") == 0) { SOAR_PRINT("Debug 'Pressure Transducer' Sample (PSI)\n"); }
    else if (strcmp(msg, "vopen") == 0) { GPIO::Vent::Open(); }
    // else if (strcmp(msg, "commented") == 0) { }
    else if (strcmp(msg, "fclear") == 0) { SOAR_PRINT("erasing flash\n"); }
    else if (strcmp(msg, "gps_start") == 0) { while (1) { osDelay(1000); } }
    else if (strcmp(msg, "dumpy") == 0) { SOAR_PRINT("here it come\n"); }
    else if (strcmp(msg, "quiet") == 0) { x = 1; }
    else { SOAR_PRINT("Debug, unknown command: %s\n", msg); }
}
'''


def test_autoconfig_from_debugtask():
    import re
    from soartest.autoconfig import generate
    tree, notes = generate(DEBUGTASK_CPP)
    assert tree["use"] == ["system"]                                # sysinfo + sysreset -> system pack
    d = tree["debug"]
    assert set(d) == {"ptc", "vopen", "fclear", "quiet"}           # commented / looping / dump / args left out
    assert re.search(d["ptc"], "Debug 'Pressure Transducer' Sample (PSI)")   # regex chars escaped
    assert d["vopen"] == {"manual": True}                          # GPIO, prints nothing
    assert d["fclear"] == {"expect": "erasing flash", "destructive": True}
    assert d["quiet"] == {}                                         # pass if not rejected
    assert any("rsc" in n for n in notes) and any("gps_start" in n for n in notes)


def test_autoconfig_merges_under_board_file(tmp_path, monkeypatch):
    from soartest.commands import parse
    monkeypatch.chdir(tmp_path)
    (tmp_path / "Components").mkdir()
    (tmp_path / "Components" / "DebugTask.cpp").write_text(DEBUGTASK_CPP)
    (tmp_path / "soartest.yaml").write_text(
        "commands:\n  auto: {skip: [quiet]}\n  mine:\n    ptc: 'Pressure Transducer'\n")
    cfg = config.load(cli={"target.port": "sim"})
    specs = {c.name: c for c in parse(cfg["commands"])}
    assert "cmd.mine.ptc" in specs and "cmd.debug.ptc" not in specs      # own entry wins, no duplicate
    assert "cmd.debug.quiet" not in specs and "cmd.debug.vopen" in specs and "cmd.system.sysinfo" in specs
    assert (tmp_path / "test" / "commands.auto.yaml").is_file()


def test_setup_profiler_on_a_board(tmp_path):
    from soartest import profiler_setup as ps
    r = tmp_path
    (r / "Core" / "Inc").mkdir(parents=True)
    (r / "Components").mkdir()
    (r / "SoarOS").mkdir()
    (r / "Core" / "Inc" / "FreeRTOSConfig.h").write_bytes(
        b"#define X 1\r\n/* USER CODE BEGIN Defines */\r\n/* USER CODE END Defines */\r\n")
    (r / "Components" / "SystemDefines.hpp").write_text("#ifndef A\n#define A\nconstexpr int x = 1;\n#endif\n")
    (r / "Components" / "main_system.cpp").write_text(
        '#include "DebugTask.hpp"\nvoid run_main() {\n\tDebugTask::Inst().InitTask();\n\t//Foo::Inst().InitTask();\n}\n')
    (r / "Components" / "DebugTask.cpp").write_text(DEBUGTASK_CPP)
    (r / ".cproject").write_text('<entry excluding="a|SoarOS/Profiler" kind="sourcePath" name=""/>\n'
                                 '<entry excluding="Profiler" kind="sourcePath" name="SoarOS"/>\n')
    assert not ps.ready(r)
    assert len(ps.apply(r, say=lambda *a: None)) == 8
    assert ps.ready(r) and ps.apply(r, say=lambda *a: None) == []      # second run changes nothing
    cfg = (r / "Core" / "Inc" / "FreeRTOSConfig.h").read_bytes()
    assert b"GetStatsTimerCount" in cfg and b"\n" not in cfg.replace(b"\r\n", b"")   # CRLF kept
    main = (r / "Components" / "main_system.cpp").read_text()
    assert main.index("ProfilerTask::Inst().InitTask()") > main.index("DebugTask::Inst().InitTask()")
    assert '#include "../SoarOS/Profiler/ProfilerTask.hpp"' in main
    dbg = (r / "Components" / "DebugTask.cpp").read_text()
    assert dbg.index('"profile"') < dbg.index('"sysinfo"') and "ProfilerTask.hpp" in dbg
    assert (r / ".cproject").read_text() == ('<entry excluding="a" kind="sourcePath" name=""/>\n'
                                             '<entry kind="sourcePath" name="SoarOS"/>\n')
    assert (r / "SoarOS" / "Profiler" / "RunTimeStatsTimer.c").is_file()


# ---- UART link tests and pacing ---------------------------------------------------
def test_uart_debug_tests_on_sim():
    from soartest import uart_tests
    dut = Dut(open_transport("sim", 0))
    try:
        dut.hello()
        for fn in (uart_tests.echo, uart_tests.burst, uart_tests.reply):
            r = fn(dut, {})
            assert r.status == "PASS", (r.name, r.msg, r.values)
        assert {t.name for t in uart_tests.as_tests({})} == {"uart.debug_echo", "uart.debug_burst", "uart.debug_reply"}
    finally:
        dut.t.close()


def test_uart_echo_catches_corruption():
    from soartest import uart_tests
    from soartest.transport import Transport

    class Garbling(Transport):                       # flips one character of every echo
        port = "fake"

        def _write(self, s):
            self._rx("Debug, unknown command: " + (s[:-1] + "#" if s.startswith("echo_") else s))

    r = uart_tests.echo(Dut(Garbling()), {})
    assert r.status == "FAIL" and r.values["echoed"] == 0


def test_tx_pacing_and_throughput():
    import time
    from soartest.transport import Transport

    class Wire(Transport):
        port = "fake"

        def _write(self, s):
            pass

    t = Wire()
    t.baud, t.tx_gap_s = 115200, 0.03
    stamps = []
    t.listeners.append(lambda d, line: stamps.append(time.monotonic()) if d == ">" else None)
    for _ in range(5):
        t.write_line("sysinfo")
    gaps = [b - a for a, b in zip(stamps, stamps[1:])]
    assert min(gaps) >= 0.029                       # never faster than the gap
    th = t.throughput(5.0)
    assert th["tx_lines"] == 5 and th["tx_bytes"] == 5 * 9 and th["capacity_bps"] == 11520


def test_bootstrap_sets_up_a_new_board_repo(tmp_path, monkeypatch):
    """First launch in a repo with only soar-test cloned: config, commands file,
    launchers, .cproject exclusion and .gitignore appear once; a second run changes nothing."""
    from soartest import bootstrap
    root = tmp_path / "NewBoard"
    (root / "Components" / "Debug").mkdir(parents=True)
    (root / "Components" / "Debug" / "DebugTask.cpp").write_text(
        'void DebugTask::HandleDebugMessage(const char* msg) {\n'
        '  if (strcmp(msg, "sysinfo") == 0) { SOAR_PRINT("Heap\\n"); }\n}\n')
    (root / ".git").mkdir()
    (root / ".cproject").write_text(
        '<entry excluding="Drivers/x" flags="VALUE_WORKSPACE_PATH" kind="sourcePath" name=""/>\n'
        '<entry flags="VALUE_WORKSPACE_PATH" kind="sourcePath" name="Core"/>\n')
    monkeypatch.setattr(bootstrap, "SOAR_TEST", root / "soar-test")
    (root / "soar-test").mkdir()
    done = bootstrap.ensure(root, say=lambda m: None)
    for f in ("soartest.yaml", "test/commands.yaml", "sts", "sts.cmd", "sim", "sim.cmd", ".cproject", ".gitignore"):
        assert f in done, f
    cp = (root / ".cproject").read_text()
    assert 'excluding="soar-test|Drivers/x"' in cp and 'name="Core"' in cp and cp.count("soar-test") == 1
    assert "auto: true" in (root / "test" / "commands.yaml").read_text()
    assert "debug_log/" in (root / ".gitignore").read_text()
    assert bootstrap.board_root(root / "soar-test") == root
    assert bootstrap.ensure(root, say=lambda m: None) == []


def test_uninstall_undoes_bootstrap_exactly(tmp_path, monkeypatch):
    """Files written by the first launch are removed again; an edited one is kept."""
    from soartest import bootstrap
    root = tmp_path / "Board"
    (root / "Components").mkdir(parents=True)
    (root / ".git").mkdir()
    (root / ".gitignore").write_text("Debug/\n")
    cproject = '<entry excluding="Drivers/x" kind="sourcePath" name=""/>\n'
    (root / ".cproject").write_text(cproject)
    monkeypatch.setattr(bootstrap, "SOAR_TEST", root / "soar-test")
    (root / "soar-test").mkdir()
    bootstrap.ensure(root, say=lambda m: None)
    (root / "sim").write_text("# my own sim launcher\n")          # edited by the user: kept
    done, kept = bootstrap.remove(root, say=lambda m: None)
    assert kept == ["sim"]
    assert (root / ".gitignore").read_text() == "Debug/\n"
    assert (root / ".cproject").read_text() == cproject
    assert not (root / "soartest.yaml").exists() and not (root / "test").exists()
    assert not (root / "sts").exists() and not (root / "sts.cmd").exists()


def test_profiler_fenced_and_uninstalled(tmp_path):
    """Inserted firmware code is fenced as auto-generated and uninstall takes it all out."""
    from soartest import profiler_setup as ps
    root = tmp_path / "Board"
    (root / "Core" / "Inc").mkdir(parents=True)
    (root / "Components" / "Debug").mkdir(parents=True)
    (root / "SoarOS").mkdir()
    files = {
        "Core/Inc/FreeRTOSConfig.h": "#define X 1\n/* USER CODE END Defines */\n",
        "Components/SystemDefines.hpp": "#ifndef A\n#define A\n#endif\n",
        "Components/main_system.cpp": '#include "a.hpp"\nvoid run_main() {\n    A::Inst().InitTask();\n}\n',
        "Components/Debug/DebugTask.cpp": '#include "b.hpp"\nvoid f(const char* msg) {\n    if (0) {}\n'
                                          '    else if (strcmp(msg, "sysinfo") == 0) {}\n}\n',
    }
    for rel, text in files.items():
        (root / rel).write_text(text)
    ps.apply(root, say=lambda m: None)
    assert ps.ready(root)
    for rel in files:
        assert ps.BEGIN in (root / rel).read_text()
    assert ps.HEADER_MARK in (root / "SoarOS" / "Profiler" / "ProfilerTask.cpp").read_text()
    ps.uninstall(root, say=lambda m: None)
    for rel, text in files.items():
        assert (root / rel).read_text() == text, rel
    assert not any((root / "SoarOS" / "Profiler").iterdir())

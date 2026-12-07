"""Tests for per-session suite and component logging in soartest.seriallog."""
from pathlib import Path

from soartest.seriallog import SerialLog, open_log


def test_session_dir_and_backwards_compat(tmp_path):
    log = SerialLog(tmp_path, "dash", "COM12")
    try:
        assert log.session_dir.is_dir()
        assert log.session_dir.parent == tmp_path
        assert log.path == log.session_dir / "all.log"
        log.tx("sysinfo")
        log.rx("Heap: 19296")
        log.note("manual note")
    finally:
        log.close()

    text = log.path.read_text(encoding="utf-8")
    assert "> sysinfo" in text
    assert "< Heap: 19296" in text
    assert "# manual note" in text
    assert "# closed" in text


def test_lazy_channel_logs(tmp_path):
    log = SerialLog(tmp_path, "dash", "sim")
    try:
        with log.channel("tests"):
            log.tx("sts run sensor.read dev=baro")
            log.rx("@R PASS")
        # Only all.log and tests.log should exist (no empty sensors.log / profiler.log)
        assert (log.session_dir / "all.log").is_file()
        assert (log.session_dir / "tests.log").is_file()
        assert not (log.session_dir / "sensors.log").exists()
        assert not (log.session_dir / "profiler.log").exists()
        assert "@R PASS" in (log.session_dir / "tests.log").read_text(encoding="utf-8")
    finally:
        log.close()


def test_component_routing_prefix_and_sticky(tmp_path):
    log = SerialLog(tmp_path, "dash", "COM12", known_components={"imu", "bq", "baro"})
    try:
        with log.channel("terminal"):
            comp1 = log.rx("[IMU] ax=0.01 ay=0.02 az=9.81")
            assert comp1 == "imu"
            comp_tx = log.tx("bq_cells")
            assert comp_tx == "bq"
            # Sticky follow-up RX line within window should also route to bq
            comp_rx = log.rx("Cell 1: 3700 mV | Cell 2: 3705 mV")
            assert comp_rx == "bq"
    finally:
        log.close()

    assert "ax=0.01" in (log.session_dir / "components" / "imu.log").read_text(encoding="utf-8")
    bq_text = (log.session_dir / "components" / "bq.log").read_text(encoding="utf-8")
    assert "> bq_cells" in bq_text
    assert "< Cell 1: 3700 mV" in bq_text


def test_ignore_severity_prefixes_and_sanitize_windows_names(tmp_path):
    log = SerialLog(tmp_path, "dash", "COM12")
    try:
        for sev in ("INFO", "WARN", "WARNING", "ERROR", "DEBUG", "SYSTEM", "PASS", "FAIL", "OK"):
            assert log.rx(f"[{sev}] something happened") is None
        comp = log.rx("[COM12:err*?] voltage drop")
        assert comp == "com12_err"
        assert (log.session_dir / "components" / "com12_err.log").is_file()
    finally:
        log.close()

    comp_dir = log.session_dir / "components"
    names = {p.name for p in comp_dir.iterdir()}
    assert names == {"com12_err.log"}


def test_tag_writes_to_all_terminal_and_component(tmp_path):
    log = SerialLog(tmp_path, "dash", "COM12", known_components={"bq"})
    try:
        log.tag("boot-ok", "Cell 1: 3700 mV", component="bq")
        files = log.active_files()
        assert "all.log" in files
        assert "terminal.log" in files
        assert "components/bq.log" in files
    finally:
        log.close()

    for rel in ("all.log", "terminal.log", "components/bq.log"):
        content = (log.session_dir / rel).read_text(encoding="utf-8")
        assert "# TAG [boot-ok] Cell 1: 3700 mV" in content


def test_open_log_extracts_known_components_from_cfg(tmp_path):
    cfg = {
        "_root": str(tmp_path),
        "debug_log": "debug_log",
        "commands": {"valves": {"openMEV": {}}, "baro07": {"read": {"send": "baro1"}}},
    }
    log = open_log(cfg, "dash", "sim")
    assert log is not None
    try:
        assert "valves" in log.known_components
        assert "baro07" in log.known_components
    finally:
        log.close()

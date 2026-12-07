"""Tests for soartest.term_features (command discovery + streaming profiler interceptor)."""
from soartest.dut import TestDesc
from soartest.term_features import (
    ProfilerInterceptor,
    collect_commands,
    scrape_soar_commands,
)


def test_scrape_soar_commands_rendered_and_source():
    rendered = (
        "\n-- DEBUG COMMANDS --\n"
        "sysinfo  - System information\n"
        "bq_cells   - BQ76942: read cell voltages\n"
        "imu.read - Read IMU sample\n"
        "bad command - ignore spaces\n"
        "h        - Show this help\n"
    )
    cmds = scrape_soar_commands(rendered)
    assert {"sysinfo", "bq_cells", "imu.read", "h"} <= cmds
    assert "bad command" not in cmds
    assert "-- DEBUG COMMANDS --" not in cmds

    source = 'SOAR_PRINT("fs_test - run fs\\nfs_log - log data\\n")'
    cmds_src = scrape_soar_commands(source)
    assert cmds_src == {"fs_test", "fs_log"}


def test_collect_commands_merges_and_sorts():
    cfg = {
        "commands": {
            "system": {"sysinfo": "Heap", "blinkled": {"send": "led_blink"}},
        }
    }
    tests = [TestDesc("sensor.read"), TestDesc("flash.id")]
    merged = collect_commands(cfg, tests, {"bq_cells", "bq_stack"})
    assert merged == sorted(set(merged))
    for expected in (
        "bq_cells", "bq_stack", "sysinfo", "led_blink",
        "sensor.read", "flash.id",
        "help", "devices", "list", "profile", "stop profiling",
        ":p", ":r", ":e", ":c", ":h", ":tag", ":decode", ":discover",
    ):
        assert expected in merged


def test_profiler_interceptor_complete_table():
    ic = ProfilerInterceptor()
    lines = [
        "\x1b[2J\x1b[HTask Name, Task State, Task Priority, Stack High Water Mark (words), Task CPU Usage",
        "",
        "IDLE, Ready, 0, 108, 88%",
        "Tmr Svc, Blocked, 2, 236, <1%",
        "",
        "Free Heap (bytes), Min Ever Free Heap (bytes)",
        "19296, 18640",
    ]
    report = None
    for line in lines:
        is_prof, rep = ic.feed(line)
        assert is_prof is True
        if rep is not None:
            report = rep

    assert report is not None and report["ok"] is True
    assert report["summary"]["heap_free"] == 19296
    assert report["summary"]["heap_min"] == 18640
    assert len(report["tasks"]) == 2

    # Subsequent normal line is NOT swallowed
    is_prof, rep = ic.feed("[INFO] normal telemetry")
    assert is_prof is False
    assert rep is None


def test_profiler_interceptor_aborts_on_interrupted_stream():
    ic = ProfilerInterceptor()
    assert ic.feed("Task Name, Task State, Task Priority, Stack High Water Mark (words), Task CPU Usage") == (True, None)
    assert ic.feed("IDLE, Ready, 0, 108, 88%") == (True, None)
    # Two unrelated non-profiler lines abort the incomplete table
    is_prof1, rep1 = ic.feed("[ERROR] board rebooting")
    is_prof2, rep2 = ic.feed("[BOOT] SOAR firmware v2")
    assert rep1 is None and rep2 is None
    assert is_prof1 is False and is_prof2 is False
    # Still clean for normal traffic afterward
    assert ic.feed("normal line") == (False, None)

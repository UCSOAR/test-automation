"""Multi-step scenarios (tests_dir: hil in soartest.yaml). Uses the same
`dut` fixture; each dut.run() call is one on-target test."""


def test_flash_survives_power_cycle_pattern(dut):
    w = dut.run("flash.rw", {"dev": "nor", "addr": 0xFF1000, "len": 1024, "seed": 0x3C}, 5000)
    assert w.status == "PASS" and w.values["mismatch"] == 0


def test_baro_stable_over_time(dut):
    readings = [dut.run("sensor.read", {"dev": "baro", "samples": 8}).values["pressure_pa"] for _ in range(5)]
    assert max(readings) - min(readings) < 100, readings

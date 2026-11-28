"""Load soartest.yaml (searched upward from cwd), merge defaults, apply profile + CLI."""
from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

import yaml

CONFIG_NAME = "soartest.yaml"
DASH_NAME = "soartest.dashboard.yaml"     # written by `sts dash`; sections here replace soartest.yaml's
DASH_KEYS = ("suites", "profiles", "overrides", "commands", "dashboard", "proto_messages", "run", "connection")
TEMPLATE = Path(__file__).parent / "templates" / CONFIG_NAME

DEFAULTS: dict[str, Any] = {
    "board": "soar",
    # tx_gap_ms: least time between lines sent to the board; rx_quiet_ms: wait until the
    # board has been quiet this long before sending (up to 300 ms). Real ports only.
    "target": {"port": "auto", "baud": 115200, "boot_wait_s": 2.0, "tx_gap_ms": 50, "rx_quiet_ms": 20},
    "can": {"enabled": False, "interface": "virtual", "channel": "vcan0", "bitrate": 500000},
    "suites": {"include": ["*"], "exclude": [], "destructive": False, "slow": False, "manual": False},
    "profiles": {                   # built in, so `-p smoke` works with no soartest.yaml
        "smoke": {"include": ["sensor.whoami", "flash.id", "uart.echo", "sys.*"]},
        "sensors": {"include": ["sensor"]},
        "bench": {"include": ["*"], "destructive": True},
    },
    "overrides": {},
    "auto_profiler": True,          # ./sts adds the SoarOS profiler to the firmware if it's missing
    "commands": {"auto": True},     # tests from the board's DebugTask.cpp (autoconfig.py)
    "hooks": [],
    "tests_dir": None,
    "report_dir": "test-reports",
    "debug_log": "debug_log",       # folder for timestamped UART logs; false = off
    # protocol UART (SoarProto frames). port: null = sim when target.port is sim, else off
    "proto": {"port": None, "baud": 57600, "schema": None, "as": "NODE_DMB", "to": "NODE_PBB",
              "wait_ms": 600, "messages": {}},
    # set from the dashboard: what "Run all tests" includes, and the last ports used
    "run": {"destructive": False, "manual": False, "slow": False},
    "connection": {},
    "dashboard": {"rate_hz": 2, "samples": 1, "devices": [], "history": 600, "alarms": {}},
}


def _merge(base: dict, over: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in (over or {}).items():
        out[k] = _merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


def find_config(start: Path | None = None) -> Path | None:
    p = (start or Path.cwd()).resolve()
    for d in [p, *p.parents]:
        if (d / CONFIG_NAME).is_file():
            return d / CONFIG_NAME
    return None


def load(path: str | None = None, profile: str | None = None, cli: dict | None = None) -> dict:
    cfg_path = Path(path) if path else find_config()
    user = yaml.safe_load(cfg_path.read_text()) if cfg_path else {}
    cfg = _merge(DEFAULTS, user or {})
    cfg["_root"] = str(cfg_path.parent if cfg_path else Path.cwd())
    cfg["_path"] = str(cfg_path) if cfg_path else None

    dash = Path(cfg["_root"]) / DASH_NAME           # saved from the dashboard: whole sections win
    if dash.is_file():
        saved = yaml.safe_load(dash.read_text()) or {}
        for k in DASH_KEYS:
            if k in saved:
                cfg[k] = _merge(DEFAULTS[k], saved[k]) if k in ("suites", "dashboard", "run") else saved[k]
    cfg["_dash_path"] = str(dash)

    if profile:
        if profile not in cfg["profiles"]:
            raise SystemExit(f"unknown profile '{profile}'. known: {', '.join(cfg['profiles']) or '-'}")
        cfg["suites"] = _merge(DEFAULTS["suites"], cfg["profiles"][profile])
    cfg["_profile"] = profile

    if "proto_messages" in (saved if dash.is_file() else {}):  # dashboard edits of proto.messages
        cfg["proto"]["messages"] = saved["proto_messages"]
    conn = cfg.get("connection") or {}                 # ports picked in the dashboard (CLI still wins)
    if conn.get("port"):
        cfg["target"]["port"] = conn["port"]
    if conn.get("proto_port") is not None:
        cfg["proto"]["port"] = conn["proto_port"]

    for k, v in (cli or {}).items():          # dotted keys: {"target.port": "sim"}
        if v is None:
            continue
        node = cfg
        *parents, leaf = k.split(".")
        for p in parents:
            node = node.setdefault(p, {})
        node[leaf] = v
    from .packs import load_commands             # `commands:` may be a file and may `use:` packs
    cfg["_commands_src"] = cfg["commands"] if isinstance(cfg["commands"], str) else None
    cfg["commands"] = load_commands(cfg["commands"], cfg["_root"])
    if cfg["proto"].get("port") in (None, "") and str(cfg["target"]["port"]).startswith("sim"):
        cfg["proto"]["port"] = "sim"
    return cfg


def save_dashboard(cfg: dict, sections: dict) -> Path:
    """Write the dashboard-managed sections to soartest.dashboard.yaml (atomic)."""
    path = Path(cfg.get("_dash_path") or Path(cfg["_root"]) / DASH_NAME)
    current = yaml.safe_load(path.read_text()) if path.is_file() else {}
    current = current or {}
    for k, v in sections.items():
        if k in DASH_KEYS:
            current[k] = v
    tmp = path.with_suffix(".tmp")
    tmp.write_text("# Saved by `sts dash`. Sections here replace the same sections in soartest.yaml.\n"
                   + yaml.safe_dump(current, sort_keys=False, allow_unicode=True))
    tmp.replace(path)
    return path

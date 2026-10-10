"""Load soartest.yaml (searched upward from cwd), merge defaults, apply profile + CLI."""
from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

import yaml

CONFIG_NAME = "soartest.yaml"
TEMPLATE = Path(__file__).parent / "templates" / CONFIG_NAME

DEFAULTS: dict[str, Any] = {
    "board": "soar",
    "target": {"port": "auto", "baud": 115200, "boot_wait_s": 2.0},
    "can": {"enabled": False, "interface": "virtual", "channel": "vcan0", "bitrate": 500000},
    "suites": {"include": ["*"], "exclude": [], "destructive": False, "slow": False, "manual": False},
    "profiles": {                   # built in, so `-p smoke` works with no soartest.yaml
        "smoke": {"include": ["sensor.whoami", "flash.id", "uart.echo", "sys.*"]},
        "sensors": {"include": ["sensor"]},
        "bench": {"include": ["*"], "destructive": True},
    },
    "overrides": {},
    "commands": {},
    "hooks": [],
    "tests_dir": None,
    "report_dir": "test-reports",
    "debug_log": "debug_log",       # folder for timestamped UART logs; false = off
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

    if profile:
        if profile not in cfg["profiles"]:
            raise SystemExit(f"unknown profile '{profile}'. known: {', '.join(cfg['profiles']) or '-'}")
        cfg["suites"] = _merge(DEFAULTS["suites"], cfg["profiles"][profile])
    cfg["_profile"] = profile

    for k, v in (cli or {}).items():          # dotted keys: {"target.port": "sim"}
        if v is None:
            continue
        node = cfg
        *parents, leaf = k.split(".")
        for p in parents:
            node = node.setdefault(p, {})
        node[leaf] = v
    return cfg

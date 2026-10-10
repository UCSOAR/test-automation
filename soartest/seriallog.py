"""Timestamped log of everything on the debug UART.

    2026-10-10 14:55:02.123 > run sensor.read dev=baro
    2026-10-10 14:55:02.141 < sensor.read[baro] ........... PASS  (12 ms)
    2026-10-10 14:55:02.142 <     pressure_pa    = 88406.5234
    2026-10-10 14:55:09.870 # closed

  >  sent to the board        <  received from the board        #  note from the tool

One file per session in debug_log/ (next to soartest.yaml), named
<date>_<time>_<command>_<port>.log.
"""
from __future__ import annotations

import datetime as dt
import re
import threading
from pathlib import Path


def _stamp() -> str:
    now = dt.datetime.now()
    return now.strftime("%Y-%m-%d %H:%M:%S.") + f"{now.microsecond // 1000:03d}"


class SerialLog:
    def __init__(self, folder: str | Path, tag: str, port: str):
        self.dir = Path(folder)
        self.dir.mkdir(parents=True, exist_ok=True)
        safe_port = re.sub(r"[^A-Za-z0-9_-]+", "-", str(port)).strip("-") or "port"
        name = f"{dt.datetime.now():%Y-%m-%d_%H-%M-%S}_{tag}_{safe_port}.log"
        self.path = self.dir / name
        self._f = open(self.path, "a", encoding="utf-8", buffering=1)   # line-buffered
        self._lock = threading.Lock()
        self.note(f"opened {port} ({tag})")

    def _w(self, mark: str, text: str) -> None:
        with self._lock:
            if not self._f.closed:
                self._f.write(f"{_stamp()} {mark} {text}\n")

    def tx(self, line: str) -> None:
        self._w(">", line)

    def rx(self, line: str) -> None:
        self._w("<", line)

    def note(self, text: str) -> None:
        self._w("#", text)

    def close(self) -> None:
        self.note("closed")
        with self._lock:
            self._f.close()


def open_log(cfg: dict, tag: str, port: str) -> SerialLog | None:
    """Honour `debug_log:` in soartest.yaml (folder name, or false to disable)."""
    folder = cfg.get("debug_log", "debug_log")
    if not folder:
        return None
    return SerialLog(Path(cfg["_root"]) / folder, tag, port)

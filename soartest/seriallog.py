"""Timestamped per-session, per-suite, and per-component logs of debug UART traffic.

Each session writes to a folder inside `debug_log/`:

    debug_log/<YYYY-MM-DD_HH-MM-SS>_<tag>_<port>/
        all.log                 full chronological transcript (`SerialLog.path`)
        terminal.log            interactive terminal commands / replies / tags
        tests.log               automated test runs
        sensors.log             live sensor polling
        profiler.log            SoarOS ProfilerTask output
        proto.log               protocol UART traffic
        components/<name>.log   per-component / per-subsystem logs (lazy)

    >  sent to the board        <  received from the board        #  note / tag
"""
from __future__ import annotations

import contextlib
import datetime as dt
import re
import threading
import time
from pathlib import Path
from typing import Iterable, Iterator

VALID_CHANNELS = frozenset({"terminal", "tests", "sensors", "profiler", "proto"})
_SEVERITY_TAGS = frozenset({
    "INFO", "WARN", "WARNING", "ERROR", "ERR", "DEBUG", "DBG",
    "SYSTEM", "PASS", "FAIL", "FAILED", "OK", "BOOT", "TERMINAL", "TAG",
})
_DEFAULT_COMPONENTS = frozenset({
    "imu", "baro", "highg", "mag", "radio", "nor", "flash",
    "bq", "fs", "gps", "can", "uart", "sys", "proto", "adc", "pwm", "spi", "i2c",
})
_BRACKET_RE = re.compile(r"^\s*\[([^\[\]]{1,40})\]")
_TOKEN_RE = re.compile(r"[A-Za-z][A-Za-z0-9_.-]*")
_ANSI_RE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
_SAFE_RE = re.compile(r"[^a-z0-9_-]+")
_HAS_ALPHA_RE = re.compile(r"[A-Za-z]")
_WIN_RESERVED = frozenset({
    "con", "prn", "aux", "nul",
    *(f"com{i}" for i in range(1, 10)),
    *(f"lpt{i}" for i in range(1, 10)),
})
_STICKY_WINDOW_S = 1.5


def _stamp() -> str:
    now = dt.datetime.now()
    return now.strftime("%Y-%m-%d %H:%M:%S.") + f"{now.microsecond // 1000:03d}"


def _sanitize_name(name: str) -> str:
    cleaned = _SAFE_RE.sub("_", name.strip().lower()).strip("_-")[:48].strip("_-")
    if cleaned in _WIN_RESERVED:
        cleaned = f"comp_{cleaned}"
    return cleaned


class SerialLog:
    def __init__(
        self,
        folder: str | Path,
        tag: str,
        port: str,
        known_components: Iterable[str] | None = None,
    ) -> None:
        self.dir = Path(folder)
        safe_port = re.sub(r"[^A-Za-z0-9_-]+", "-", str(port)).strip("-") or "port"
        safe_tag = re.sub(r"[^A-Za-z0-9_-]+", "-", str(tag)).strip("-") or "log"
        base = f"{dt.datetime.now():%Y-%m-%d_%H-%M-%S}_{safe_tag}_{safe_port}"
        session = self.dir / base
        # Avoid collision if two sessions open within the same second
        n = 1
        while session.exists():
            n += 1
            session = self.dir / f"{base}_{n}"
        self.session_dir = session
        self.session_dir.mkdir(parents=True, exist_ok=True)
        self.path = self.session_dir / "all.log"

        self._lock = threading.RLock()
        self._closed = False
        self._files: dict[str, object] = {}
        self._f = open(self.path, "a", encoding="utf-8", buffering=1)  # line-buffered
        self._files["all.log"] = self._f

        self._ctx_stack: list[tuple[str | None, str | None]] = []
        self._sticky_component: str | None = None
        self._sticky_until: float = 0.0

        comps = set(_DEFAULT_COMPONENTS)
        if known_components:
            for c in known_components:
                s = _sanitize_name(str(c))
                if s:
                    comps.add(s)
        self.known_components: set[str] = comps

        self.note(f"opened {port} ({tag})")

    def add_known_components(self, names: Iterable[str]) -> None:
        with self._lock:
            for n in names:
                s = _sanitize_name(str(n))
                if s:
                    self.known_components.add(s)

    def _current_ctx(self) -> tuple[str | None, str | None]:
        with self._lock:
            return self._ctx_stack[-1] if self._ctx_stack else (None, None)

    def current_channel(self) -> str | None:
        ch, _ = self._current_ctx()
        return ch

    @contextlib.contextmanager
    def channel(self, name: str, component: str | None = None) -> Iterator[None]:
        entry = (name if name in VALID_CHANNELS else None, component)
        with self._lock:
            self._ctx_stack.append(entry)
        try:
            yield
        finally:
            with self._lock:
                if self._ctx_stack:
                    self._ctx_stack.pop()

    def _open_rel(self, rel: str):
        f = self._files.get(rel)
        if f is not None and not f.closed:
            return f
        target = self.session_dir / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        f = open(target, "a", encoding="utf-8", buffering=1)
        self._files[rel] = f
        return f

    def detect_component(self, line: str, explicit: str | None = None, *, is_tx: bool = False) -> str | None:
        if explicit:
            s = _sanitize_name(explicit)
            return s or None

        clean = _ANSI_RE.sub("", line).strip()
        if not clean:
            return None

        # 1. Explicit bracketed firmware prefix like [IMU], [BQ76942], [COM12:err*?]
        #    Ignore severity levels and numeric-only/timestamp brackets like [12:34:56.789].
        m = _BRACKET_RE.match(clean)
        if m:
            raw = m.group(1).strip()
            if raw.upper() not in _SEVERITY_TAGS and _HAS_ALPHA_RE.search(raw):
                s = _sanitize_name(raw)
                if s:
                    return s

        with self._lock:
            known = set(self.known_components)
            sticky_comp = self._sticky_component
            sticky_until = self._sticky_until

        # 2. Match known components / prefixes from first few tokens
        tokens = _TOKEN_RE.findall(clean)[:4]
        for tok in tokens:
            low = tok.lower()
            if low in known:
                return low
            # Split compound names like bq_cells, fs_test, imu.read, baro1
            head = re.split(r"[_.-]", low, maxsplit=1)[0]
            if head in known:
                return head
            # Strip trailing digits (e.g. baro1 -> baro, bq76942 -> bq)
            alpha = re.sub(r"\d+$", "", head)
            if alpha and alpha in known:
                return alpha

        # 3. For RX lines with no explicit match, use recent TX component stickiness
        if not is_tx and sticky_comp and time.monotonic() <= sticky_until:
            return sticky_comp
        return None

    def _w(
        self,
        mark: str,
        text: str,
        channel: str | None = None,
        component: str | None = None,
        *,
        is_tx: bool = False,
        detect: bool = False,
    ) -> str | None:
        ctx_ch, ctx_comp = self._current_ctx()
        ch = channel if channel in VALID_CHANNELS else (ctx_ch or ("terminal" if detect else None))
        explicit_comp = component or ctx_comp
        comp = self.detect_component(text, explicit_comp, is_tx=is_tx) if detect else (
            _sanitize_name(explicit_comp) if explicit_comp else None
        )
        with self._lock:
            if is_tx:
                if comp:
                    self._sticky_component = comp
                    self._sticky_until = time.monotonic() + _STICKY_WINDOW_S
                else:
                    self._sticky_component = None
                    self._sticky_until = 0.0

            formatted = f"{_stamp()} {mark} {text}\n"
            if self._closed:
                return comp
            if not self._f.closed:
                self._f.write(formatted)
            if ch:
                self._open_rel(f"{ch}.log").write(formatted)
            if comp:
                self._open_rel(f"components/{comp}.log").write(formatted)
        return comp

    def tx(self, line: str, channel: str | None = None, component: str | None = None) -> str | None:
        return self._w(">", line, channel=channel, component=component, is_tx=True, detect=True)

    def rx(self, line: str, channel: str | None = None, component: str | None = None) -> str | None:
        return self._w("<", line, channel=channel, component=component, is_tx=False, detect=True)

    def note(self, text: str, channel: str | None = None, component: str | None = None) -> None:
        self._w("#", text, channel=channel, component=component, detect=False)

    def tag(self, label: str, line: str = "", component: str | None = None) -> None:
        clean_label = label.strip() or "tag"
        body = f"TAG [{clean_label}] {line}".rstrip()
        comp = component or self.detect_component(line)
        self._w("#", body, channel="terminal", component=comp, detect=False)

    def mirror_channel(self, channel: str, mark: str, text: str) -> None:
        """Write a line to a specific suite channel log without duplicating it in all.log."""
        if channel not in VALID_CHANNELS:
            return
        formatted = f"{_stamp()} {mark} {text}\n"
        with self._lock:
            if not self._closed:
                self._open_rel(f"{channel}.log").write(formatted)

    def active_files(self) -> list[str]:
        with self._lock:
            return sorted(self._files.keys())

    def close(self) -> None:
        with self._lock:
            if self._closed:
                return
            self.note("closed")
            self._closed = True
            for f in list(self._files.values()):
                try:
                    if not f.closed:
                        f.close()
                except OSError:
                    pass


def _extract_cfg_components(cfg: dict) -> set[str]:
    comps: set[str] = set()
    cmds = cfg.get("commands")
    if isinstance(cmds, dict):
        for k, v in cmds.items():
            if k not in ("auto", "use", "not", "timeout_ms", "manual", "destructive", "slow", "wait_ms") and isinstance(v, dict):
                comps.add(str(k))
    return comps


def open_log(
    cfg: dict,
    tag: str,
    port: str,
    known_components: Iterable[str] | None = None,
) -> SerialLog | None:
    """Honour `debug_log:` in soartest.yaml (folder name, or false to disable)."""
    folder = cfg.get("debug_log", "debug_log")
    if not folder:
        return None
    comps = _extract_cfg_components(cfg)
    if known_components:
        comps.update(known_components)
    return SerialLog(Path(cfg["_root"]) / folder, tag, port, known_components=comps)

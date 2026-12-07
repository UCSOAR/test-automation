"""Line transports: real serial port, or the host simulator subprocess."""
from __future__ import annotations

import os
import queue
import subprocess
import threading
import time
from collections import deque
from pathlib import Path

PKG_ROOT = Path(__file__).resolve().parent.parent
SIM_DIR = PKG_ROOT / "target" / "host"
SIM_BIN = SIM_DIR / "build" / ("sts_host.exe" if os.name == "nt" else "sts_host")
ST_VIDS = {0x0483}  # STMicroelectronics (ST-Link VCP, USB CDC on STM32)


class Transport:
    def __init__(self) -> None:
        self._q: "queue.Queue[str]" = queue.Queue()
        self.noise: list[str] = []          # non-protocol lines (firmware logs)
        self.log = None                     # SerialLog: every line in/out, timestamped
        self.listeners: list = []           # callables(direction, line) - the dashboard taps here
        self.baud = 0                       # 0 = no real wire (simulator)
        # pacing (real ports only): the board's debug task reads one line at a time into a
        # small buffer, so never send faster than it can take them
        self.tx_gap_s = 0.0                 # least time between two lines we send
        self.rx_quiet_s = 0.0               # wait for the board to stop printing first ...
        self.rx_quiet_max_s = 0.0           # ... but not longer than this
        self._last_tx = 0.0
        self._last_rx = 0.0
        self._tx_lock = threading.Lock()
        self.counts = {"tx_bytes": 0, "rx_bytes": 0, "tx_lines": 0, "rx_lines": 0}
        self._recent: deque = deque()       # (time, direction, bytes) for the last few seconds

    def _count(self, d: str, nbytes: int) -> None:
        now = time.monotonic()
        k = "tx" if d == ">" else "rx"
        self.counts[k + "_bytes"] += nbytes
        self.counts[k + "_lines"] += 1
        self._recent.append((now, k, nbytes))
        while self._recent and now - self._recent[0][0] > 5.0:
            self._recent.popleft()

    def throughput(self, window_s: float = 2.0) -> dict:
        """Bytes per second each way over the last window, and how much of the baud rate that is."""
        now = time.monotonic()
        tx = sum(b for t, k, b in list(self._recent) if k == "tx" and now - t <= window_s) / window_s
        rx = sum(b for t, k, b in list(self._recent) if k == "rx" and now - t <= window_s) / window_s
        cap = self.baud / 10 if self.baud else 0          # 8N1: 10 bits per byte
        return {"tx_bps": round(tx), "rx_bps": round(rx), "baud": self.baud,
                "capacity_bps": cap, "tx_pct": round(100 * tx / cap, 1) if cap else None,
                "rx_pct": round(100 * rx / cap, 1) if cap else None,
                "tx_gap_ms": round(self.tx_gap_s * 1000), **self.counts}

    def _pace(self, nbytes: int) -> None:
        if not self.baud:
            return
        wire = nbytes * 10 / self.baud                    # time the line itself takes on the wire
        quiet_until = time.monotonic() + self.rx_quiet_max_s
        while time.monotonic() - self._last_rx < self.rx_quiet_s and time.monotonic() < quiet_until:
            time.sleep(0.005)                             # the board is still printing
        wait = self._last_tx + max(self.tx_gap_s, wire) - time.monotonic()
        if wait > 0:
            time.sleep(wait)

    def _notify(self, d: str, line: str) -> None:
        for fn in list(self.listeners):
            try:
                fn(d, line)
            except Exception:               # a listener must never break the link
                pass

    def _rx(self, line: str) -> None:
        self._last_rx = time.monotonic()
        self._count("<", len(line.encode("utf-8", "replace")) + 2)
        if self.log:
            self.log.rx(line)
        self._notify("<", line)
        self._q.put(line)

    def _pump(self, readline) -> None:
        buf = b""
        idle = 0
        while True:
            try:
                chunk = readline()
            except Exception:
                break
            if chunk is None:
                break
            if not chunk:
                # Firmware prints without a newline (e.g. "PROTO-INFO: Received PBB Command
                # Message") would sit in the buffer forever: flush them after ~150 ms of quiet.
                idle += 1
                if buf and idle >= 3:
                    self._rx(buf.decode("utf-8", "replace").rstrip())
                    buf = b""
                continue
            idle = 0
            buf += chunk
            while b"\n" in buf:
                line, buf = buf.split(b"\n", 1)
                self._rx(line.decode("utf-8", "replace").rstrip())

    def readline(self, timeout: float) -> str | None:
        try:
            return self._q.get(timeout=timeout)
        except queue.Empty:
            return None

    def drain(self) -> None:
        while not self._q.empty():
            self._q.get_nowait()

    def write_line(self, s: str) -> None:
        with self._tx_lock:                 # dashboard, poller and terminal share the port
            self._pace(len(s) + 2)
            if self.log:
                self.log.tx(s)
            self._notify(">", s)
            self._write(s)
            self._last_tx = time.monotonic()
            self._count(">", len(s.encode("utf-8", "replace")) + 2)

    def _write(self, s: str) -> None:
        raise NotImplementedError

    def close(self) -> None:
        if self.log:
            self.log.close()
            self.log = None


class SerialTransport(Transport):
    def __init__(self, port: str, baud: int) -> None:
        super().__init__()
        import serial  # pyserial
        self.port = port
        # serial_for_url: COM7, /dev/ttyACM0, or socket://host:port (e.g. `sts sim --tcp`)
        self.ser = serial.serial_for_url(port, baud, timeout=0.05)
        self.ser.reset_input_buffer()
        self.baud = int(baud)
        self.tx_gap_s, self.rx_quiet_s, self.rx_quiet_max_s = 0.05, 0.02, 0.3
        self._pump_thread = threading.Thread(target=self._pump, args=(self._read,), daemon=True)
        self._pump_thread.start()

    def _read(self):
        if not self.ser.is_open:
            return None
        return self.ser.read(256)

    def _write(self, s: str) -> None:
        self.ser.write((s + "\r\n").encode())

    def close(self) -> None:
        self.ser.close()
        super().close()


class PySimTransport(Transport):
    """`--port sim`: in-process simulated board. Pure Python, runs anywhere."""

    def __init__(self, replies: dict | None = None) -> None:
        super().__init__()
        from .sim import SimBoard
        self.port = "sim"
        self.board = SimBoard(replies)
        self.board.emit = self._rx          # unsolicited lines, e.g. proto debug prints
        self._q.put("[boot] SOAR test firmware (python sim)")

    def _write(self, s: str) -> None:
        for out in self.board.handle(s):
            self._rx(out)


class SimTransport(Transport):
    """`--port sim-c`: runs target/host/build/sts_host (real sts.c + suites +
    mock drivers). Needs make + a C compiler; used in CI to test the C side."""

    def __init__(self) -> None:
        super().__init__()
        ensure_sim_built()
        self.port = "sim-c"
        self.proc = subprocess.Popen([str(SIM_BIN)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, bufsize=0)
        threading.Thread(target=self._pump, args=(self._read,), daemon=True).start()

    def _read(self):
        b = self.proc.stdout.read(256)          # raw pipe: returns what's available
        return b if b else None

    def _write(self, s: str) -> None:
        self.proc.stdin.write((s + "\n").encode())
        self.proc.stdin.flush()

    def close(self) -> None:
        try:
            self.proc.stdin.close()
            self.proc.wait(timeout=2)
        except Exception:
            self.proc.kill()
        super().close()


def ensure_sim_built(force: bool = False) -> Path:
    srcs = list((PKG_ROOT / "target").rglob("*.[ch]"))
    stale = not SIM_BIN.exists() or any(p.stat().st_mtime > SIM_BIN.stat().st_mtime for p in srcs)
    if force or stale:
        import shutil
        make = shutil.which("make") or shutil.which("mingw32-make")
        if not make or not (shutil.which("cc") or shutil.which("gcc")):
            raise SystemExit("--port sim-c needs make + a C compiler on PATH. "
                             "Use --port sim (pure Python) instead.")
        r = subprocess.run([make, "-s", "-C", str(SIM_DIR), f"OUT=build/{SIM_BIN.name}",
                            "CC=" + ("cc" if shutil.which("cc") else "gcc")],
                           capture_output=True, text=True)
        if r.returncode:
            raise SystemExit(f"failed to build host simulator:\n{r.stdout}{r.stderr}")
    return SIM_BIN


def autodetect_port() -> str:
    from serial.tools import list_ports
    ports = [p for p in list_ports.comports() if p.vid in ST_VIDS]
    if not ports:
        all_ports = ", ".join(p.device for p in list_ports.comports()) or "none"
        raise SystemExit(f"no ST-Link/STM32 serial port found (seen: {all_ports}). "
                         f"Set target.port in soartest.yaml or pass --port.")
    return sorted(ports, key=lambda p: p.device)[0].device


def open_transport(port: str, baud: int, cfg: dict | None = None) -> Transport:
    """cfg (optional): the simulator answers this board's configured debug commands."""
    if port == "sim":
        from .commands import sim_replies
        return PySimTransport(sim_replies(cfg) if cfg else None)
    if port == "sim-c":
        return SimTransport()
    if port == "auto":
        port = autodetect_port()
    if port.startswith("tcp:"):                       # tcp:7000 -> socket://localhost:7000
        port = "socket://localhost:" + port[4:]
    t = SerialTransport(port, baud)
    tc = (cfg or {}).get("target") or {}
    if "tx_gap_ms" in tc:
        t.tx_gap_s = max(0.0, float(tc["tx_gap_ms"]) / 1000)
    if "rx_quiet_ms" in tc:
        t.rx_quiet_s = max(0.0, float(tc["rx_quiet_ms"]) / 1000)
    return t

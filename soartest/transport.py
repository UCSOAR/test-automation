"""Line transports: real serial port, or the host simulator subprocess."""
from __future__ import annotations

import os
import queue
import subprocess
import threading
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

    def _notify(self, d: str, line: str) -> None:
        for fn in list(self.listeners):
            try:
                fn(d, line)
            except Exception:               # a listener must never break the link
                pass

    def _rx(self, line: str) -> None:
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
        if self.log:
            self.log.tx(s)
        self._notify(">", s)
        self._write(s)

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
        threading.Thread(target=self._pump, args=(self._read,), daemon=True).start()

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
    return SerialTransport(port, baud)

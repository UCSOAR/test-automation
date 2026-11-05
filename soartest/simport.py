"""`sts sim`: run the simulated board so a normal serial terminal can talk to it.

  sts sim                          type into this window (a built-in Termite)
  sts sim --com COM11              serve it on a COM port. With a com0com virtual pair
                                   COM10<->COM11, open COM10 in Termite (115200, append CR-LF)
  sts sim --tcp 7000               serve it on TCP: PuTTY "Raw" to localhost:7000, or
                                   sts run --port tcp:7000 / sts dash --port tcp:7000
  ... --proto-com COM13            also serve the protocol UART (SoarProto frames, binary):
                                   sts proto --proto-port COM12  (the other end of that pair)

The simulated board is the same one `--port sim` uses (soartest/sim.py +
sim_proto.py): test shell, DebugTask commands, MEV, protobuf UART.
"""
from __future__ import annotations

import socket
import threading

from .seriallog import open_log
from .sim import SimBoard


class _LineIn:
    """Bytes from a terminal -> lines (CR, LF or CRLF; backspace edits)."""

    def __init__(self, on_line) -> None:
        self.buf = bytearray()
        self.on_line = on_line

    def feed(self, data: bytes) -> None:
        for b in data:
            if b in (13, 10):
                if self.buf:
                    self.on_line(self.buf.decode("utf-8", "replace"))
                self.buf.clear()
            elif b in (8, 127):
                if self.buf:
                    self.buf.pop()
            else:
                self.buf.append(b)


class _Hub:
    def __init__(self) -> None:
        self.writers: list = []
        self.lock = threading.Lock()

    def send(self, data: bytes) -> None:
        with self.lock:
            ws = list(self.writers)
        for w in ws:
            try:
                w(data)
            except Exception:              # noqa: BLE001 - a dropped client must not stop the sim
                with self.lock:
                    if w in self.writers:
                        self.writers.remove(w)


def _serve_serial(port: str, baud: int, hub: _Hub, on_bytes, label: str, C: dict) -> None:
    import serial
    ser = serial.serial_for_url(port, baud, timeout=0.05)
    hub.writers.append(ser.write)
    print(f"  {label}: serving on {C['b']}{port}{C['x']} @ {baud}")

    def pump():
        while ser.is_open:
            try:
                b = ser.read(256)
            except Exception:              # noqa: BLE001
                break
            if b:
                on_bytes(b)
    threading.Thread(target=pump, daemon=True).start()


def _serve_tcp(port: int, hub: _Hub, on_bytes_factory, label: str, C: dict, greet: bytes = b"") -> None:
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind(("127.0.0.1", port))
    srv.listen(4)
    print(f"  {label}: serving on {C['b']}tcp localhost:{port}{C['x']}  (pyserial: socket://localhost:{port})")

    def client(conn):
        hub.writers.append(conn.sendall)
        if greet:
            conn.sendall(greet)
        feed = on_bytes_factory()
        try:
            while True:
                b = conn.recv(256)
                if not b:
                    break
                feed(b)
        except OSError:
            pass
        finally:
            with hub.lock:
                if conn.sendall in hub.writers:
                    hub.writers.remove(conn.sendall)
            conn.close()

    def accept():
        while True:
            conn, _ = srv.accept()
            threading.Thread(target=client, args=(conn,), daemon=True).start()
    threading.Thread(target=accept, daemon=True).start()


def serve_sim(cfg: dict, C: dict, com: str | None = None, tcp: int | None = None,
              proto_com: str | None = None, proto_tcp: int | None = None) -> int:
    from .commands import sim_replies
    board = SimBoard(sim_replies(cfg))
    log = open_log(cfg, "sim", com or (f"tcp{tcp}" if tcp else "console"))
    dbg = _Hub()
    baud = int(cfg["target"].get("baud", 115200))

    def out(line: str) -> None:
        if log:
            log.rx(line)
        dbg.send((line + "\r\n").encode())

    board.emit = out

    def on_line(line: str) -> None:
        if log:
            log.tx(line)
        for o in board.handle(line):
            out(o)

    if com or tcp or proto_com or proto_tcp:
        print(f"{C['b']}simulated SOAR board{C['x']} - Ctrl+C to stop")
        if com:
            _serve_serial(com, baud, dbg, _LineIn(on_line).feed, "debug UART", C)
        if tcp:
            _serve_tcp(tcp, dbg, lambda: _LineIn(on_line).feed, "debug UART", C,
                       b"[boot] SOAR test firmware (python sim)\r\n")
        if proto_com or proto_tcp:
            pbb = board.proto_port()
            phub = _Hub()
            pbb.attach(phub.send)
            pb = int((cfg.get("proto") or {}).get("baud", 57600))
            if proto_com:
                _serve_serial(proto_com, pb, phub, pbb.feed, "protocol UART", C)
            if proto_tcp:
                _serve_tcp(proto_tcp, phub, lambda: pbb.feed, "protocol UART", C)
        if com:
            dbg.send(b"[boot] SOAR test firmware (python sim)\r\n")
        if log:
            print(f"{C['d']}  log: {log.path}{C['x']}")
        print(f"{C['d']}  try: help, devices, imu.read, run flash, sysinfo, openMEV{C['x']}")
        try:
            threading.Event().wait()
        except KeyboardInterrupt:
            pass
        finally:
            if log:
                log.close()
        return 0

    # no ports: a terminal right here
    print(f"{C['b']}simulated SOAR board{C['x']} (python) - type like you would in Termite. "
          f"'exit' to quit.\n{C['d']}try: help, devices, imu.read, baro.read, run flash, sysinfo{C['x']}")
    if log:
        print(f"{C['d']}log: {log.path}{C['x']}")
    dbg.writers.append(lambda b: print(b.decode().rstrip("\r\n"), flush=True))
    try:
        while True:
            try:
                line = input()
            except EOFError:
                break
            if line.strip().lower() in ("exit", "quit"):
                break
            if line.strip():
                on_line(line)
    except KeyboardInterrupt:
        pass
    finally:
        if log:
            log.close()
    return 0

"""`sts dash`: local web dashboard backend (stdlib only - no extra installs).

One process owns the serial port. The browser talks to it over:

  GET  /api/state            board, devices, test cases, config, poll settings
  GET  /api/events           Server-Sent Events: reading | line | test | run | state
  GET  /api/readings?dev=imu recent readings kept in memory
  POST /api/poll             {enabled, rate_hz, samples, devices}
  POST /api/run              {patterns, destructive, slow, manual, profile, all}
  POST /api/stop             stop a running test batch after the current case
  POST /api/send             {line}  raw line to the board (terminal)
  POST /api/config           {suites, profiles, overrides, commands, dashboard} -> saved
  POST /api/reconnect        {port?, proto_port?}  connect, and remember the ports
  GET  /api/ports            serial ports on this PC (+ sim)
  POST /api/profile          SoarOS ProfilerTask table (profile / stop profiling): CPU % and stack per task
  GET  /api/proto            protocol UART: port, catalogue (named messages + expectations), recent frames
  POST /api/proto/preview    {text} -> encoded message + bytes + what should happen (nothing sent)
  POST /api/proto/send       {text} -> one exchange: sent, observed on both UARTs, checks
  POST /api/proto/connect    {port}  reopen the protocol UART (COM8, sim, none)

Static files (the built Svelte app) are served from dashboard/dist.
"""
from __future__ import annotations

import csv
import datetime as dt
import json
import queue
import threading
import time
import webbrowser
from collections import deque
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from . import config as config_mod
from .commands import as_tests as command_tests
from .proto import ProtoError
from .protolink import as_tests as proto_tests, open_proto
from .uart_tests import as_tests as uart_tests
from .dut import FLAG_NAMES, Dut
from .seriallog import open_log
from .selection import build_cases
from .term_features import ProfilerInterceptor, collect_commands, scrape_soar_commands
from .transport import SerialTransport, open_transport

DIST = Path(__file__).resolve().parent.parent / "dashboard" / "dist"
MIME = {".html": "text/html; charset=utf-8", ".js": "text/javascript", ".css": "text/css",
        ".svg": "image/svg+xml", ".json": "application/json", ".ico": "image/x-icon", ".png": "image/png"}


class Hub:
    """Fan-out of events to every open browser tab."""

    def __init__(self) -> None:
        self.subs: list[queue.Queue] = []
        self.lock = threading.Lock()

    def subscribe(self) -> queue.Queue:
        q: queue.Queue = queue.Queue(maxsize=5000)
        with self.lock:
            self.subs.append(q)
        return q

    def unsubscribe(self, q: queue.Queue) -> None:
        with self.lock:
            if q in self.subs:
                self.subs.remove(q)

    def publish(self, ev: dict) -> None:
        with self.lock:
            subs = list(self.subs)
        for q in subs:
            try:
                q.put_nowait(ev)
            except queue.Full:              # a stalled tab drops events, never blocks the board
                pass


class Board:
    def __init__(self, cfg: dict, hub: Hub) -> None:
        self.cfg, self.hub = cfg, hub
        self.lock = threading.RLock()       # one user of the serial port at a time
        self.dut: Dut | None = None
        self.error = ""
        self.tests: list = []
        self.history: dict[str, deque] = {}
        self.poll = dict(enabled=False, **{k: cfg["dashboard"][k] for k in ("rate_hz", "samples", "devices")})
        self.running = False
        self.stop_flag = threading.Event()
        self.last_results: list[dict] = []
        self.csv_path: Path | None = None
        self._csv = None
        self.proto = None                   # ProtoLink (protocol UART) or None
        self.proto_error = ""
        self._line_seq = 0
        self._tag_seq = 0
        self._seq_lock = threading.Lock()
        self.port_paused = False
        self._poll_was_enabled = False
        self.discovered_commands: set[str] = set()
        self.tags: list[dict] = []
        self._prof_ic = ProfilerInterceptor()
        self._scraping_h_until = 0.0
        self._profiling_api = False

    def _on_uart_line(self, d: str, line: str) -> None:
        with self._seq_lock:
            self._line_seq += 1
            line_id = self._line_seq
            now = time.time()
        is_prof = False
        prof_rep = None
        log = self.dut.t.log if self.dut else None
        if d == "<":
            is_prof, prof_rep = self._prof_ic.feed(line)
            if is_prof and log and log.current_channel() != "profiler":
                log.mirror_channel("profiler", "<", line)
            if time.monotonic() <= self._scraping_h_until:
                found = scrape_soar_commands(line)
                added = False
                with self._seq_lock:
                    if found - self.discovered_commands:
                        self.discovered_commands.update(found)
                        added = True
                if added:
                    self.hub.publish({"type": "state"})
        comp = log.detect_component(line, is_tx=(d == ">")) if log else None
        self.hub.publish({
            "type": "line",
            "id": line_id,
            "dir": d,
            "text": line,
            "t": now,
            "component": comp,
            "profiler": is_prof,
        })
        if prof_rep is not None and not self._profiling_api:
            self.hub.publish({"type": "profiler", **prof_rep})

    # ---- connection --------------------------------------------------------
    def connect(self, port: str | None = None) -> None:
        with self.lock:
            if self.dut:
                self.dut.close()
                self.dut = None
            self.port_paused = False
            self._poll_was_enabled = False
            self._prof_ic.reset()
            self.discovered_commands.clear()
            if port:
                self.cfg["target"]["port"] = port
            try:
                t = open_transport(str(self.cfg["target"]["port"]), int(self.cfg["target"]["baud"]), self.cfg)
                t.log = open_log(self.cfg, "dash", t.port)
                t.listeners.append(self._on_uart_line)
                dut = Dut(t)
                dut.hello(wait_s=float(self.cfg["target"].get("boot_wait_s", 2.0)) + 1.0)
                self.tests = dut.list_tests()
                self.dut, self.error = dut, ""
                if t.log:
                    t.log.add_known_components(d.name for d in self.all_devices())
            except BaseException as e:      # SystemExit from autodetect included
                self.error = str(e) or e.__class__.__name__
            if self.dut:
                # Only poll sensors this board really has (a list left over from another
                # board or the simulator would send commands it doesn't know).
                have = [d.name for d in self.all_devices() if d.cls == "sensor"]
                saved = [d for d in (self.cfg["dashboard"].get("devices") or []) if d in have]
                self.poll["devices"] = saved or have
            self.connect_proto()
        self.hub.publish({"type": "state"})
        if self.dut and isinstance(self.dut.t, SerialTransport):
            threading.Thread(target=self._discover_quiet, daemon=True).start()

    def _discover_quiet(self) -> None:
        try:
            self.discover_commands(wait_s=0.25)
        except Exception:  # noqa: BLE001
            pass

    def cmd_sensors(self) -> dict:
        """Debug commands marked `live: true` that report numbers (`values:`) act as live
        sensors, so boards without the sts.c shell still get cards and charts.
        One command can feed several sensors: values named `baro07.pressure`,
        `mag.x`, ... become sensors baro07, mag, ... (debug "sensors" on DAQ).
        Returns {sensor name: (CommandSpec, value prefix or None)}.
        Gated commands (destructive / manual / slow) are never polled."""
        from .commands import parse
        out = {}
        for c in parse(self.cfg.get("commands")):
            if not (c.live and c.values) or c.flags or c.reboots:
                continue
            prefixes = sorted({k.split(".", 1)[0] for k in c.values if "." in k})
            if prefixes:
                for pre in prefixes:
                    out[pre] = (c, pre)
                continue
            parts = c.name.split(".")[1:]                       # cmd.baro07.read -> baro07
            name = parts[-2] if parts[-1] == "read" and len(parts) > 1 else parts[-1]
            out[name] = (c, None)
        return out

    def all_devices(self) -> list:
        from .dut import Device
        devs = list(self.dut.devices) if self.dut else []
        have = {d.name for d in devs}
        for name, (c, pre) in self.cmd_sensors().items():
            if name not in have:
                devs.append(Device("sensor", name, f"debug command '{c.send}'", c.check))
        return devs

    def connect_proto(self, port: str | None = None) -> None:
        if self.proto:
            self.proto.close()
            self.proto = None
        if port is not None:
            self.cfg["proto"]["port"] = port
        try:
            self.proto = open_proto(self.cfg, self.dut.t if self.dut else None)
            self.proto_error = "" if self.proto else "proto.port not set (soartest.yaml or the Proto tab)"
        except BaseException as e:          # noqa: BLE001
            self.proto_error = str(e) or e.__class__.__name__
        if self.proto:
            self.proto.listeners.append(lambda ev: self.hub.publish(ev))

    def proto_state(self) -> dict:
        p = self.proto
        out = {"connected": bool(p), "error": self.proto_error, "port": self.cfg["proto"].get("port"),
               "baud": self.cfg["proto"].get("baud"), "as": self.cfg["proto"].get("as"), "to": self.cfg["proto"].get("to")}
        if p:
            out.update(catalogue=p.catalogue(), enums=p.codec.enum_values(), wrappers=list(p.codec.ids),
                       nodes=list(p.codec.s.enums["Node"].values) if "Node" in p.codec.s.enums else [],
                       schema=sorted({str(Path(f).parent) for f in p.codec.s.files}),
                       log_file=str(p.log.path) if p.log else None, recent=list(p.recent)[-150:])
        return out

    # ---- state -------------------------------------------------------------
    def cases(self):
        tests = sorted(self.tests + command_tests(self.cfg) + proto_tests(self.cfg) + uart_tests(self.cfg), key=lambda t: t.name)
        return build_cases(tests, self.cfg)

    def state(self) -> dict:
        d = self.dut
        cases = []
        if d:
            for c in self.cases():
                cases.append({"name": c.name, "test": c.desc.name, "suite": c.desc.suite,
                              "dev": c.dev.name if c.dev else None, "help": c.desc.help,
                              "args": c.desc.args, "arg_defaults": c.desc.arg_defaults(),
                              "override_args": c.args, "expect": c.expect,
                              "flags": [n for f, n in FLAG_NAMES.items() if c.desc.flags & f],
                              "gated": c.skip_reason,
                              "kind": "command" if c.desc.command else "proto" if c.desc.proto else "board"})
        keep = ("suites", "profiles", "overrides", "commands", "dashboard", "run")
        with self._seq_lock:
            disc_snap = set(self.discovered_commands)
        return {
            "connected": bool(d), "error": self.error,
            "port": getattr(d.t, "port", self.cfg["target"]["port"]) if d else self.cfg["target"]["port"],
            "port_paused": self.port_paused,
            "board": d.info if d else {},
            "devices": [vars(x) for x in self.all_devices()] if d else [],
            "cases": cases, "poll": self.poll, "running": self.running,
            "config": {**{k: self.cfg.get(k) for k in keep}, "proto_messages": self.cfg["proto"].get("messages") or {}},
            "config_file": self.cfg.get("_path"), "dash_file": self.cfg.get("_dash_path"),
            "log_file": str(d.t.log.path) if d and d.t.log else None,
            "log_dir": str(d.t.log.session_dir) if d and d.t.log else None,
            "log_files": d.t.log.active_files() if d and d.t.log else [],
            "csv_file": str(self.csv_path) if self.csv_path else None,
            "commands": collect_commands(self.cfg, self.tests, disc_snap),
            "tags": list(self.tags[-200:]),
            "last_results": self.last_results,
            "proto": {"connected": bool(self.proto), "port": self.cfg["proto"].get("port"), "error": self.proto_error},
        }

    # ---- live readings -----------------------------------------------------
    def _csv_row(self, ts: float, dev: str, values: dict) -> None:
        if self._csv is None:
            folder = Path(self.cfg["_root"]) / (self.cfg.get("debug_log") or "debug_log")
            folder.mkdir(parents=True, exist_ok=True)
            self.csv_path = folder / f"{dt.datetime.now():%Y-%m-%d_%H-%M-%S}_readings.csv"
            f = open(self.csv_path, "a", newline="", encoding="utf-8")
            self._csv = (f, csv.writer(f))
            self._csv[1].writerow(["time", "device", "channel", "value"])
        stamp = dt.datetime.fromtimestamp(ts).isoformat(timespec="milliseconds")
        for k, v in values.items():
            self._csv[1].writerow([stamp, dev, k, v])
        self._csv[0].flush()

    def poll_loop(self) -> None:
        i = 0
        while True:
            p = self.poll
            if not (p["enabled"] and self.dut and not self.port_paused and not self.running and p["devices"]):
                time.sleep(0.1)
                continue
            devs = p["devices"]
            cmds = self.cmd_sensors()
            # one poll unit per board query: a command feeding several sensors runs once
            units: list = []
            board_devs = {x.name for x in self.dut.devices}
            for d in devs:
                if d not in cmds and (d not in board_devs or not self.dut.shell):
                    continue                     # not on this board: never send it
                key = cmds[d][0].name if d in cmds and not any(x.name == d for x in self.dut.devices) else d
                if key not in units:
                    units.append(key)
            if not units:
                time.sleep(0.2)
                continue
            unit = units[i % len(units)]
            i += 1
            t0 = time.monotonic()
            with self.lock:
                if not self.dut or self.port_paused:
                    continue
                log = self.dut.t.log
                if unit.startswith("cmd."):
                    from .commands import run as run_command
                    spec = next(c for c, _ in cmds.values() if c.name == unit)
                    comp = spec.name.split(".")[1] if "." in spec.name else None
                    ctx = log.channel("sensors", component=comp) if log else None
                    if ctx:
                        ctx.__enter__()
                    try:
                        r = run_command(self.dut, spec)
                    finally:
                        if ctx:
                            ctx.__exit__(None, None, None)
                    vals = {k: v for k, v in r.values.items() if k not in ("reply", "lines")}
                    readings = []
                    for d in devs:
                        if d not in cmds or cmds[d][0].name != unit:
                            continue
                        pre = cmds[d][1]
                        if pre:
                            dv = {k.split(".", 1)[1]: v for k, v in vals.items() if k.startswith(pre + ".")}
                            probs = [x for x in r.msg.split("; ") if x and f"{pre}." in x]
                        else:
                            dv, probs = vals, [x for x in r.msg.split("; ") if x]
                        readings.append((d, "PASS" if dv and not probs else "FAIL",
                                         "; ".join(probs) or ("" if dv else "no reading"), dv))
                else:
                    ctx = log.channel("sensors", component=unit) if log else None
                    if ctx:
                        ctx.__enter__()
                    try:
                        r = self.dut.run("sensor.read", {"dev": unit, "samples": int(p["samples"])}, 1000)
                    finally:
                        if ctx:
                            ctx.__exit__(None, None, None)
                    readings = [(unit, r.status, r.msg, r.values)]
            ts = time.time()
            for dev, status, msg, values in readings:
                ev = {"type": "reading", "dev": dev, "t": ts, "status": status, "msg": msg, "values": values}
                if status == "SKIP" and dev in p["devices"]:      # e.g. radio: no sample() -> stop polling it
                    p["devices"] = [d for d in p["devices"] if d != dev]
                    self.hub.publish({"type": "state"})
                self.history.setdefault(dev, deque(maxlen=int(self.cfg["dashboard"].get("history", 600)))).append(ev)
                if status == "PASS" and values:
                    self._csv_row(ts, dev, values)
                self.hub.publish(ev)
            # rate_hz is per device: a full sweep of all devices takes 1/rate_hz seconds
            period = 1.0 / max(0.2, min(50.0, float(p["rate_hz"]))) / max(1, len(units))
            # never fill the link: above 60 % of the baud rate either way, back off
            tp = self.dut.t.throughput() if self.dut else {}
            busiest = max(tp.get("rx_pct") or 0, tp.get("tx_pct") or 0)
            if busiest > 60:
                period *= busiest / 30
            time.sleep(max(0.01, period - (time.monotonic() - t0)))   # never spin: leave the port breathing room

    # ---- tests -------------------------------------------------------------
    def run_tests(self, body: dict) -> None:
        import pytest  # noqa: F401  (outcome exceptions)
        from _pytest.outcomes import OutcomeException, Skipped

        from .plugin import SoarPlugin

        cfg = dict(self.cfg)
        if body.get("profile"):
            cfg["suites"] = config_mod._merge(config_mod.DEFAULTS["suites"], cfg["profiles"][body["profile"]])
        else:
            cfg["suites"] = dict(cfg["suites"])
        if body.get("all"):                        # "Run all": every test, not just the profile
            cfg["suites"]["include"], cfg["suites"]["exclude"] = ["*"], []
        for g in ("destructive", "slow", "manual"):
            if body.get(g):
                cfg["suites"][g] = True
        tests = sorted(self.tests + command_tests(cfg) + proto_tests(cfg) + uart_tests(cfg), key=lambda t: t.name)
        cases = build_cases(tests, cfg, body.get("patterns") or None)
        plugin = SoarPlugin(cfg, self.dut, cases, self.proto)

        self.running, self.stop_flag = True, threading.Event()
        self.hub.publish({"type": "run", "phase": "start", "total": len(cases), "t": time.time()})
        results, counts = [], {"PASS": 0, "FAIL": 0, "SKIP": 0}
        try:
            for c in cases:
                if self.stop_flag.is_set():
                    break
                self.hub.publish({"type": "test", "name": c.name, "status": "RUNNING"})
                t0 = time.monotonic()
                status, msg = "PASS", ""
                with self.lock:
                    n_before = len(plugin.records)
                    log = self.dut.t.log if self.dut else None
                    comp = c.dev.name if c.dev else None
                    ctx = log.channel("tests", component=comp) if log else None
                    if ctx:
                        ctx.__enter__()
                    try:
                        plugin.execute(c)
                    except Skipped as e:
                        status, msg = "SKIP", str(e.msg if hasattr(e, "msg") else e)
                    except OutcomeException as e:
                        status, msg = "FAIL", str(e.msg if hasattr(e, "msg") else e)
                    except Exception as e:  # noqa: BLE001
                        status, msg = "ERROR", f"{e.__class__.__name__}: {e}"
                    finally:
                        if ctx:
                            ctx.__exit__(None, None, None)
                rec = plugin.records[n_before] if len(plugin.records) > n_before else {}
                res = {"name": c.name, "status": status, "msg": msg, "ms": rec.get("ms", int((time.monotonic() - t0) * 1000)),
                       "values": rec.get("values", {}), "expect": c.expect, "t": time.time()}
                results.append(res)
                counts["PASS" if status == "PASS" else "SKIP" if status == "SKIP" else "FAIL"] += 1
                self.hub.publish({"type": "test", **res})
        finally:
            self.running = False
            self.last_results = results
            out = Path(cfg["_root"]) / cfg.get("report_dir", "test-reports")
            out.mkdir(parents=True, exist_ok=True)
            (out / "last_run.json").write_text(json.dumps(
                {"time": dt.datetime.now().isoformat(timespec="seconds"), "board": self.dut.info if self.dut else {},
                 "source": "dashboard", "results": results}, indent=2))
            self.hub.publish({"type": "run", "phase": "done", "counts": counts, "stopped": self.stop_flag.is_set(),
                              "t": time.time()})

    def send(self, line: str) -> None:
        with self.lock:
            if not self.dut:
                raise RuntimeError("board not connected")
            if self.port_paused:
                raise RuntimeError("port is paused (run :r or Resume Port)")
            if line.strip() == "h":
                self._scraping_h_until = time.monotonic() + 1.0
            log = self.dut.t.log
            if log:
                with log.channel("terminal"):
                    self.dut.t.write_line(line)
            else:
                self.dut.t.write_line(line)

    def pause_port(self) -> None:
        with self.lock:
            if not self.dut:
                raise RuntimeError("board not connected")
            if self.port_paused:
                return
            self._poll_was_enabled = bool(self.poll["enabled"])
            self.poll["enabled"] = False
            if isinstance(self.dut.t, SerialTransport):
                if self.dut.t.ser.is_open:
                    self.dut.t.ser.close()
                th = getattr(self.dut.t, "_pump_thread", None)
                if th is not None and th.is_alive():
                    th.join(timeout=0.5)
            self.port_paused = True
            if self.dut.t.log:
                self.dut.t.log.note("port paused (handle released)", channel="terminal")
        self.hub.publish({"type": "state"})

    def resume_port(self) -> None:
        reopened_serial = False
        with self.lock:
            if not self.dut:
                raise RuntimeError("board not connected")
            if not self.port_paused:
                return
            if isinstance(self.dut.t, SerialTransport):
                if not self.dut.t.ser.is_open:
                    self.dut.t.ser.open()
                self.dut.t.ser.reset_input_buffer()
                th = threading.Thread(target=self.dut.t._pump, args=(self.dut.t._read,), daemon=True)
                self.dut.t._pump_thread = th
                th.start()
                reopened_serial = True
            self.port_paused = False
            self._prof_ic.reset()
            if self._poll_was_enabled:
                self.poll["enabled"] = True
            if self.dut.t.log:
                self.dut.t.log.note("port resumed", channel="terminal")
        self.hub.publish({"type": "state"})
        if reopened_serial:
            def _after_resume() -> None:
                time.sleep(0.3)
                self._discover_quiet()
            threading.Thread(target=_after_resume, daemon=True).start()

    def discover_commands(self, wait_s: float = 0.25) -> dict:
        with self.lock:
            if not self.dut:
                raise RuntimeError("board not connected")
            if self.port_paused:
                raise RuntimeError("port is paused (run :r or Resume Port)")
            before = len(self.discovered_commands)
            self.dut.t.drain()
            self._scraping_h_until = time.monotonic() + wait_s + 0.25
            log = self.dut.t.log
            if log:
                with log.channel("terminal"):
                    self.dut.t.write_line("h")
            else:
                self.dut.t.write_line("h")
            deadline = time.monotonic() + wait_s
            lines: list[str] = []
            while time.monotonic() < deadline:
                rem = max(0.01, min(0.05, deadline - time.monotonic()))
                ln = self.dut.t.readline(rem)
                if ln is None:
                    if lines:
                        break
                    continue
                lines.append(ln)
            found = scrape_soar_commands("\n".join(lines))
            with self._seq_lock:
                before = len(self.discovered_commands)
                self.discovered_commands.update(found)
                added = len(self.discovered_commands) - before
                disc_snap = set(self.discovered_commands)
            cmds = collect_commands(self.cfg, self.tests, disc_snap)
        self.hub.publish({"type": "state"})
        return {"ok": True, "commands": cmds, "added": added}

    def add_tag(
        self,
        label: str,
        line_id: int | None = None,
        line: str = "",
        component: str | None = None,
    ) -> dict:
        clean_label = str(label or "").strip()
        if not clean_label:
            raise ValueError("tag label is required")
        with self._seq_lock:
            self._tag_seq += 1
            tid = self._tag_seq
        log = self.dut.t.log if self.dut else None
        resolved_comp = component or (log.detect_component(line) if log and line else None)
        entry = {
            "id": tid,
            "label": clean_label,
            "line_id": line_id,
            "line": str(line or ""),
            "component": resolved_comp,
            "t": time.time(),
        }
        self.tags.append(entry)
        if len(self.tags) > 500:
            self.tags = self.tags[-500:]
        if log:
            log.tag(clean_label, entry["line"], component=resolved_comp)
        self.hub.publish({"type": "tag", **entry})
        return entry

    def save_config(self, body: dict) -> str:
        path = config_mod.save_dashboard(self.cfg, body)
        fresh = config_mod.load(self.cfg.get("_path"), None, {"target.port": self.cfg["target"]["port"]})
        self.cfg.update({k: fresh[k] for k in config_mod.DASH_KEYS if k in fresh})
        self.cfg["proto"]["messages"] = fresh["proto"]["messages"]
        if self.proto:
            from .protolink import parse as parse_proto
            self.proto.specs = {x.short: x for x in parse_proto(self.cfg["proto"]["messages"])}
        for k in ("rate_hz", "samples", "devices"):
            if k in (body.get("dashboard") or {}):
                self.poll[k] = body["dashboard"][k]
        self.hub.publish({"type": "state"})
        return str(path)


def list_ports() -> list[dict]:
    out = []
    try:
        from serial.tools import list_ports as lp
        for p in sorted(lp.comports(), key=lambda p: p.device):
            out.append({"device": p.device, "description": p.description or "",
                        "st": p.vid == 0x0483})          # ST-Link / STM32 USB
    except Exception:                                    # noqa: BLE001 - no pyserial: sim only
        pass
    out.append({"device": "sim", "description": "simulated board (no hardware)", "st": False})
    return out


def _is_runner_traffic(ev: dict) -> bool:
    """The runner's own protocol lines (sts ... / @X {...}) - noisy, hidden unless ?raw=1."""
    if ev.get("type") != "line":
        return False
    t = ev.get("text", "")
    return t.startswith("@") if ev.get("dir") == "<" else t.startswith("sts ")


def make_handler(board: Board, hub: Hub):
    class H(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *a):          # quiet console
            pass

        def _json(self, obj, code=200):
            data = json.dumps(obj, default=str).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)

        def _body(self) -> dict:
            n = int(self.headers.get("Content-Length") or 0)
            return json.loads(self.rfile.read(n) or b"{}") if n else {}

        def do_GET(self):  # noqa: N802
            u = urlparse(self.path)
            if u.path == "/api/state":
                return self._json(board.state())
            if u.path == "/api/readings":
                dev = parse_qs(u.query).get("dev", [""])[0]
                return self._json(list(board.history.get(dev, [])))
            if u.path == "/api/ports":
                return self._json(list_ports())
            if u.path == "/api/proto":
                return self._json(board.proto_state())
            if u.path == "/api/events":
                return self._sse(parse_qs(u.query).get("raw", ["0"])[0] == "1")
            return self._static(u.path)

        def do_POST(self):  # noqa: N802
            u = urlparse(self.path)
            try:
                b = self._body()
            except json.JSONDecodeError:
                return self._json({"error": "body must be JSON"}, 400)
            if u.path == "/api/poll":
                for k in ("enabled", "rate_hz", "samples", "devices"):
                    if k in b:
                        board.poll[k] = b[k]
                hub.publish({"type": "state"})
                return self._json(board.poll)
            if u.path == "/api/run":
                if board.running:
                    return self._json({"error": "a run is already in progress"}, 409)
                if not board.dut:
                    return self._json({"error": "board not connected"}, 409)
                if board.port_paused:
                    return self._json({"error": "port is paused (run :r or Resume Port)"}, 409)
                threading.Thread(target=board.run_tests, args=(b,), daemon=True).start()
                return self._json({"ok": True})
            if u.path == "/api/stop":
                board.stop_flag.set()
                return self._json({"ok": True})
            if u.path == "/api/send":
                try:
                    board.send(str(b.get("line", "")))
                except RuntimeError as e:
                    return self._json({"error": str(e)}, 409)
                return self._json({"ok": True})
            if u.path == "/api/pause":
                try:
                    board.pause_port()
                except Exception as e:  # noqa: BLE001
                    return self._json({"error": str(e)}, 409)
                return self._json({"ok": True, "port_paused": True})
            if u.path == "/api/resume":
                try:
                    board.resume_port()
                except Exception as e:  # noqa: BLE001
                    return self._json({"error": str(e)}, 409)
                return self._json({"ok": True, "port_paused": False})
            if u.path == "/api/discover":
                try:
                    return self._json(board.discover_commands())
                except RuntimeError as e:
                    return self._json({"error": str(e)}, 409)
            if u.path == "/api/tag":
                try:
                    entry = board.add_tag(
                        label=b.get("label", ""),
                        line_id=b.get("line_id"),
                        line=b.get("line", ""),
                        component=b.get("component"),
                    )
                except ValueError as e:
                    return self._json({"error": str(e)}, 400)
                return self._json({"ok": True, "tag": entry})
            if u.path == "/api/config":
                try:
                    return self._json({"ok": True, "saved_to": board.save_config(b)})
                except Exception as e:  # noqa: BLE001
                    return self._json({"error": str(e)}, 400)
            if u.path == "/api/profile":
                if not board.dut:
                    return self._json({"error": "board not connected"}, 409)
                if board.port_paused:
                    return self._json({"error": "port is paused (run :r or Resume Port)"}, 409)
                if board.running:
                    return self._json({"error": "tests are running"}, 409)
                from . import profiler
                with board.lock:
                    board._profiling_api = True
                    try:
                        log = board.dut.t.log
                        if log:
                            with log.channel("profiler"):
                                res = profiler.run(board.dut)
                        else:
                            res = profiler.run(board.dut)
                    finally:
                        board._profiling_api = False
                return self._json(res)
            if u.path.startswith("/api/proto/"):
                return self._proto(u.path.rsplit("/", 1)[1], b)
            if u.path == "/api/reconnect":
                def go():
                    if "proto_port" in b:
                        board.cfg["proto"]["port"] = b["proto_port"] or "none"
                    board.connect(b.get("port"))
                    if str(board.cfg["target"]["port"]).startswith("sim"):
                        return                           # trying the sim never replaces the real board's port
                    try:                                 # next start opens the same ports
                        config_mod.save_dashboard(board.cfg, {"connection": {
                            "port": board.cfg["target"]["port"], "proto_port": board.cfg["proto"].get("port")}})
                    except Exception:                    # noqa: BLE001 - remembering is best effort
                        pass
                threading.Thread(target=go, daemon=True).start()
                return self._json({"ok": True})
            return self._json({"error": "not found"}, 404)

        def _proto(self, action: str, b: dict):
            if action == "connect":
                with board.lock:
                    board.connect_proto(str(b.get("port") or "none"))
                hub.publish({"type": "state"})
                return self._json(board.proto_state())
            if not board.proto:
                return self._json({"error": board.proto_error or "protocol UART not open"}, 409)
            text = str(b.get("text", "")).strip()
            if not text:
                return self._json({"error": "nothing to send"}, 400)
            try:
                if action == "preview":
                    return self._json(board.proto.preview(text))
                if action == "send":
                    ex = board.proto.send(text)
                    hub.publish({"type": "exchange", **ex})
                    return self._json(ex)
            except (ProtoError, ValueError) as e:
                return self._json({"error": str(e)}, 400)
            return self._json({"error": "not found"}, 404)

        def _sse(self, raw: bool = False):
            q = hub.subscribe()
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Connection", "keep-alive")
            self.end_headers()
            try:
                self.wfile.write(b": connected\n\n")
                self.wfile.flush()
                while True:
                    try:
                        ev = q.get(timeout=15)
                    except queue.Empty:
                        self.wfile.write(b": keepalive\n\n")
                        self.wfile.flush()
                        continue
                    # Batch: send everything already queued in one write (one flush per burst).
                    chunk = []
                    while ev is not None:
                        if raw or not _is_runner_traffic(ev):
                            chunk.append(f"data: {json.dumps(ev, default=str)}\n\n")
                        try:
                            ev = q.get_nowait() if len(chunk) < 200 else None
                        except queue.Empty:
                            ev = None
                    if chunk:
                        self.wfile.write("".join(chunk).encode())
                        self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError, OSError):
                pass
            finally:
                hub.unsubscribe(q)

        def _static(self, path: str):
            if not (DIST / "index.html").is_file():
                msg = (b"<h1>soar-test dashboard not built yet</h1><p>Run once:</p>"
                       b"<pre>cd dashboard\nnpm install\nnpm run build</pre><p>then reload this page. "
                       b"The API is already running at <a href='/api/state'>/api/state</a>.</p>")
                self.send_response(200)
                self.send_header("Content-Type", "text/html")
                self.send_header("Content-Length", str(len(msg)))
                self.end_headers()
                return self.wfile.write(msg)
            rel = path.lstrip("/") or "index.html"
            f = (DIST / rel).resolve()
            if not str(f).startswith(str(DIST.resolve())) or not f.is_file():
                f = DIST / "index.html"                          # SPA fallback
            data = f.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", MIME.get(f.suffix, "application/octet-stream"))
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

    return H


class _Server(ThreadingHTTPServer):
    """No SO_REUSEADDR: on Windows it lets two processes share one port, so a second
    dashboard (./sim next to ./sts) would silently split the page's requests between them."""
    allow_reuse_address = False

    def server_bind(self):
        import socket
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):            # Windows
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


def serve(cfg: dict, host: str = "127.0.0.1", port: int = 8765, open_browser: bool = True) -> int:
    hub = Hub()
    board = Board(cfg, hub)
    board.connect()
    threading.Thread(target=board.poll_loop, daemon=True).start()

    def link_stats():                        # UART throughput for the terminal, once a second
        while True:
            time.sleep(1.0)
            d = board.dut
            if d is not None:
                try:
                    hub.publish({"type": "link", **d.t.throughput()})
                except Exception:            # noqa: BLE001 - stats are best effort
                    pass
    threading.Thread(target=link_stats, daemon=True).start()
    srv = None
    for p in range(port, port + 10):         # ./sts and ./sim at once: the second takes the next port
        try:
            srv = _Server((host, p), make_handler(board, hub))
            break
        except OSError:
            continue
    if srv is None:
        raise SystemExit(f"ports {port}-{port + 9} are all in use: close other soar-test windows")
    if p != port:
        print(f"port {port} is used by another soar-test window, using {p}")
    port = p
    srv.daemon_threads = True
    url = f"http://{host}:{port}/"
    print(f"soar-test dashboard on {url}  (Ctrl+C to stop)")
    if board.error:
        print(f"  board: not connected - {board.error}")
    else:
        print(f"  board: {board.dut.info.get('board')} via {board.dut.t.port}")
    if open_browser:
        threading.Timer(0.5, lambda: webbrowser.open(url)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()
        if board.proto:
            board.proto.close()
        if board.dut:
            board.dut.close()
    return 0

"""Protobuf terminal + proto.* tests: send a SoarProto frame on the protocol UART,
watch both UARTs, and compare with what the firmware is supposed to do.

soartest.yaml:

    proto:
      port: COM7            # protocol UART (PBB: USART1 "Conduit_DMB" @ 57600). sim | none
      baud: 57600
      schema: Components/SoarProtocol/SoarProto     # *.proto folder; bundled copy if missing
      as: NODE_DMB          # we pretend to be the DMB (PBB only obeys the DMB)
      to: NODE_PBB
      wait_ms: 600          # how long to watch for the reaction
      messages:             # named messages -> proto terminal buttons + tests proto.<name>
        valves:
          destructive: true                 # moves hardware: gated like flash erase
          open_mev:  PBB_OPEN_MEV           # shorthand: just what to send
          close_mev:
            send: PBB_CLOSE_MEV
            debug: "Received PBB Command Message"   # must appear on the debug UART
            reply: none                             # no ACK/NACK frame (PBB doesn't ACK)
            effect: "MEV servo closes"              # shown, checked by a human
        robustness:
          bad_crc: {send: PBB_CLOSE_MEV, corrupt: crc}

Any expectation you leave out is predicted from the firmware (see predict()).
"""
from __future__ import annotations

import re
import threading
import time
from collections import deque
from dataclasses import dataclass, field

from .dut import F_DESTRUCTIVE, F_MANUAL, F_SLOW, TestDesc
from .proto import Codec, Outgoing, ProtoError, Splitter, load_schema, summary

SETTINGS = {"send", "as", "to", "corrupt", "debug", "debug_not", "reply", "effect", "wait_ms",
            "destructive", "manual", "slow", "help"}
INHERITED = {"as", "to", "wait_ms", "destructive", "manual", "slow"}
CHATTER = ("ControlMessage.sys_state", "TelemetryMessage")     # periodic traffic, not a reply


# ============================================================ catalogue ====
@dataclass
class ProtoSpec:
    name: str                       # proto.valves.open_mev
    send: str
    me: str | None = None
    to: str | None = None
    corrupt: str = ""
    debug: list | None = None       # None = predict from firmware
    debug_not: list | None = None
    reply: list | None = None
    effect: str | None = None
    wait_ms: int | None = None
    flags: int = 0
    help: str = ""

    @property
    def short(self) -> str:
        return self.name.removeprefix("proto.")


def _list(v):
    if v is None:
        return None
    return [str(x) for x in v] if isinstance(v, (list, tuple)) else [str(v)]


def _is_leaf(v) -> bool:
    return not isinstance(v, dict) or "send" in v or all(k in SETTINGS for k in v)


def parse(tree: dict | None, prefix: str = "proto", inherited: dict | None = None) -> list[ProtoSpec]:
    here = dict(inherited or {})
    for k in INHERITED:
        if k in (tree or {}):
            here[k] = tree[k]
    out = []
    for key, val in (tree or {}).items():
        if key in SETTINGS:
            continue
        name = f"{prefix}.{key}"
        if not _is_leaf(val):
            out += parse(val, name, here)
            continue
        c = dict(here)
        c.update(val if isinstance(val, dict) else {"send": val if val else key})
        flags = ((F_MANUAL if c.get("manual") else 0) | (F_DESTRUCTIVE if c.get("destructive") else 0)
                 | (F_SLOW if c.get("slow") else 0))
        out.append(ProtoSpec(name, str(c.get("send", key)), c.get("as"), c.get("to"), str(c.get("corrupt") or ""),
                             _list(c.get("debug")), _list(c.get("debug_not")), _list(c.get("reply")),
                             c.get("effect"), c.get("wait_ms"), flags, str(c.get("help", ""))))
    return out


def as_tests(cfg: dict) -> list[TestDesc]:
    tests = []
    for s in parse((cfg.get("proto") or {}).get("messages")):
        extra = "".join(f" {k}={v}" for k, v in (("as", s.me), ("to", s.to), ("corrupt", s.corrupt)) if v)
        t = TestDesc(s.name, help=s.help or f'send "{s.send}"{extra}',
                     timeout=int(s.wait_ms or (cfg.get("proto") or {}).get("wait_ms", 600)), flags=s.flags)
        t.proto = s
        tests.append(t)
    return tests


# ============================================================ prediction ===
def predict(out: Outgoing) -> dict:
    """What PlumbingBayBoard's firmware does with this frame (ProtocolTask.cpp,
    PBBProtocolTask.cpp, MEV.cpp). Returns {debug, debug_not, reply, effect}."""
    nack = {"debug_not": [], "reply": ["nack"]}
    if out.parts.get("raw"):
        return {"debug": [], "debug_not": [], "reply": [], "effect": "raw bytes: no prediction"}
    if out.corrupt == "short":
        return {"debug": [], "debug_not": [], "reply": ["none"], "effect": "shorter than 4 bytes: dropped silently"}
    if out.corrupt == "cobs":
        return {**nack, "debug": ["COBS Decode Failed"], "effect": "rejected: COBS decode fails, NACK sent"}
    if out.corrupt == "crc":
        return {**nack, "debug": ["Message Checksum Invalid"], "effect": "rejected: checksum wrong, NACK sent"}
    f = out.fields
    if out.wrapper != "CommandMessage":
        return {"debug": [], "debug_not": [], "reply": ["none"],
                "effect": f"ignored: PBBProtocolTask's {out.wrapper or 'message'} handler is empty"}
    if f.get("source") != "NODE_DMB" or f.get("target") != "NODE_PBB":
        return {"debug": [], "debug_not": ["Received PBB Command"], "reply": ["none"],
                "effect": f"ignored: PBB only obeys source=NODE_DMB target=NODE_PBB "
                          f"(this is {f.get('source')} -> {f.get('target')})"}
    if "pbb_command" not in f:
        other = next((k for k in f if k.endswith("_command")), "no command")
        return {"debug": [], "debug_not": ["Received PBB Command"], "reply": ["none"],
                "effect": f"ignored: not a pbb_command ({other})"}
    cmd = f["pbb_command"].get("command_enum", "PBB_NONE")
    eff = {"PBB_OPEN_MEV": "MEV servo OPENS (TIM8 CH4, CCR4=109). Note: MEV.cpp prints 'closed' here - labels are swapped",
           "PBB_CLOSE_MEV": "MEV servo CLOSES (TIM8 CH4, CCR4=50). Note: MEV.cpp prints 'opened' here - labels are swapped"
           }.get(cmd, f"{cmd}: accepted, no action in the switch")
    return {"debug": ["Received PBB Command Message"], "debug_not": [], "reply": ["none"],
            "effect": eff + ". No ACK frame: PBB never ACKs commands"}


def expectations(spec: ProtoSpec | None, out: Outgoing) -> dict:
    p = predict(out)
    if spec:
        for k in ("debug", "debug_not", "reply"):
            if getattr(spec, k) is not None:
                p[k] = getattr(spec, k)
        if spec.effect is not None:
            p["effect"] = spec.effect
        p["source"] = "soartest.yaml" if any(getattr(spec, k) is not None for k in ("debug", "reply")) else "firmware"
    else:
        p["source"] = "firmware"
    return p


def judge(exp: dict, frames: list[dict], debug: list[str] | None) -> list[dict]:
    checks = []
    text = "\n".join(debug or [])
    for want in exp.get("debug") or []:
        if debug is None:
            checks.append({"what": "debug UART shows", "want": want, "status": "unchecked",
                           "detail": "debug UART not connected"})
        else:
            hit = re.search(want, text, re.I) or want.lower() in text.lower()
            checks.append({"what": "debug UART shows", "want": want, "status": "pass" if hit else "fail",
                           "detail": "seen" if hit else "not seen"})
    for want in exp.get("debug_not") or []:
        if debug is not None:
            hit = want.lower() in text.lower()
            checks.append({"what": "debug UART does not show", "want": want,
                           "status": "fail" if hit else "pass", "detail": "seen!" if hit else "not seen"})
    replies = [f for f in frames if not f["kind"].startswith(CHATTER)]
    for want in exp.get("reply") or []:
        w = want.lower()
        if w == "none":
            ok = not replies
            checks.append({"what": "reply frame", "want": "none", "status": "pass" if ok else "fail",
                           "detail": "no reply" if ok else ", ".join(f["kind"] for f in replies)})
            continue
        kind = {"ack": "ControlMessage.ack", "nack": "ControlMessage.nack"}.get(w, want)
        hit = [f for f in frames if f["kind"].lower().startswith(kind.lower())]
        checks.append({"what": "reply frame", "want": kind, "status": "pass" if hit else "fail",
                       "detail": summary(hit[0]["fields"]) if hit else
                       ("got " + ", ".join(f["kind"] for f in replies) if replies else "nothing")})
    if exp.get("effect"):
        checks.append({"what": "board does", "want": exp["effect"], "status": "manual", "detail": "check by eye"})
    return checks


def verdict(checks: list[dict]) -> str:
    if any(c["status"] == "fail" for c in checks):
        return "FAIL"
    if any(c["status"] == "pass" for c in checks):
        return "PASS"
    return "SKIP"


# ============================================================ ports ========
class SerialBytes:
    def __init__(self, url: str, baud: int) -> None:
        import serial
        self.name = url
        self.ser = serial.serial_for_url(url, baud, timeout=0.05)
        self.cb = None
        threading.Thread(target=self._pump, daemon=True).start()

    def _pump(self) -> None:
        while self.ser.is_open:
            try:
                b = self.ser.read(256)
            except Exception:              # noqa: BLE001
                break
            if b and self.cb:
                self.cb(b)

    def write(self, b: bytes) -> None:
        self.ser.write(b)

    def close(self) -> None:
        self.ser.close()


class SimBytes:
    def __init__(self, board) -> None:
        self.name = "sim"
        self.pbb = board.proto_port()
        self.cb = None
        self.pbb.attach(self._in)

    def _in(self, b: bytes) -> None:
        if self.cb:
            self.cb(b)

    def write(self, b: bytes) -> None:
        threading.Thread(target=self.pbb.feed, args=(b,), daemon=True).start()   # like a real wire: async

    def close(self) -> None:
        self.pbb.detach(self._in)


# ============================================================ link =========
class ProtoLink:
    """One protocol UART. Decodes everything it hears; send() runs one exchange."""

    def __init__(self, cfg: dict, port, debug_transport=None, log=None) -> None:
        pc = cfg.get("proto") or {}
        self.cfg, self.port, self.dbg, self.log = cfg, port, debug_transport, log
        self.codec = Codec(load_schema(cfg), pc.get("as", "NODE_DMB"), pc.get("to", "NODE_PBB"))
        self.wait_ms = int(pc.get("wait_ms", 600))
        self.specs = {s.short: s for s in parse(pc.get("messages"))}
        self.split = Splitter()
        self.listeners: list = []                 # callables(event dict)
        self.recent: deque = deque(maxlen=300)
        self._capture: list | None = None
        self.lock = threading.Lock()
        port.cb = self._bytes

    @property
    def name(self) -> str:
        return self.port.name

    def _emit(self, ev: dict) -> None:
        self.recent.append(ev)
        if self._capture is not None:
            self._capture.append(ev)
        for fn in list(self.listeners):
            try:
                fn(ev)
            except Exception:                     # noqa: BLE001
                pass

    def _bytes(self, b: bytes) -> None:
        for raw in self.split.feed(b):
            d = self.codec.decode_frame(raw)
            ev = {"type": "frame", "dir": "<", "t": time.time(), **d, "text": summary(d["fields"])}
            if self.log:
                self.log.rx(f"{d['kind']} {ev['text']} {'!' + d['error'] if d['error'] else ''}| {d['wire']}")
            self._emit(ev)

    def preview(self, text: str) -> dict:
        """Encode without sending: what goes on the wire and what should happen."""
        spec, out = self._build(text, dry=True)
        return {"sent": out.as_dict(), "expect": expectations(spec, out), "name": spec.short if spec else ""}

    def _build(self, text: str, dry: bool = False):
        spec = self.find(text)
        src = spec.send if spec else text
        if spec and spec.corrupt and "corrupt=" not in src:
            src += f" corrupt={spec.corrupt}"
        seq = self.codec.seq
        out = self.codec.build(src, spec.me if spec else None, spec.to if spec else None)
        if dry:
            self.codec.seq = seq                  # a preview must not use up a sequence number
        return spec, out

    def find(self, text: str) -> ProtoSpec | None:
        """'valves.open_mev', or just 'open_mev' when that leaf name is unique."""
        t = text.strip()
        if t in self.specs:
            return self.specs[t]
        hits = [s for k, s in self.specs.items() if k.rsplit(".", 1)[-1] == t]
        return hits[0] if len(hits) == 1 else None

    def send(self, text: str) -> dict:
        with self.lock:
            spec, out = self._build(text)
            exp = expectations(spec, out)
            wait = (spec.wait_ms if spec and spec.wait_ms else self.wait_ms) / 1000
            dbg_lines: list[str] | None = [] if self.dbg else None
            tap = (lambda d, line: dbg_lines.append(line) if d == "<" else None)
            if self.dbg:
                self.dbg.listeners.append(tap)
            self._capture = []
            t0 = time.monotonic()
            if self.log:
                bad = f" (corrupt={out.corrupt})" if out.corrupt else ""
                self.log.tx(f"{out.wrapper} {summary(out.fields)}{bad} | {out.parts.get('wire')}")
            self._emit({"type": "frame", "dir": ">", "t": time.time(), "kind": out.wrapper or "raw",
                        "fields": out.fields, "wire": out.parts.get("wire", ""), "error": "",
                        "text": summary(out.fields), "corrupt": out.corrupt})
            self.port.write(out.wire)
            needs_full = any(r.lower() == "none" for r in exp.get("reply") or []) or exp.get("debug_not")
            while time.monotonic() - t0 < wait:
                time.sleep(0.02)
                if not needs_full and self._satisfied(exp, dbg_lines):
                    time.sleep(0.05)
                    break
            frames = [e for e in self._capture if e["dir"] == "<"]
            self._capture = None
            if self.dbg:
                self.dbg.listeners.remove(tap)
            # the runner's own machine-protocol lines are not reactions
            dbg = None if dbg_lines is None else [l for l in dbg_lines if not l.startswith("@")]
            checks = judge(exp, frames, dbg)
            return {"name": spec.short if spec else "", "sent": out.as_dict(), "expect": exp,
                    "frames": frames, "debug": dbg, "checks": checks, "status": verdict(checks),
                    "ms": int((time.monotonic() - t0) * 1000), "t": time.time()}

    def _satisfied(self, exp: dict, dbg_lines) -> bool:
        frames = [e for e in (self._capture or []) if e["dir"] == "<"]
        checks = [c for c in judge(exp, frames, dbg_lines) if c["status"] != "manual"]
        return bool(checks) and all(c["status"] == "pass" for c in checks)

    def catalogue(self) -> list[dict]:
        out = []
        for s in self.specs.values():
            try:
                p = self.preview(s.short)
                out.append({"name": s.short, "send": s.send, "corrupt": s.corrupt, "help": s.help,
                            "flags": s.flags, "expect": p["expect"], "kind": p["sent"]["wrapper"]})
            except ProtoError as e:
                out.append({"name": s.short, "send": s.send, "error": str(e)})
        return out

    def close(self) -> None:
        try:
            self.port.close()
        finally:
            if self.log:
                self.log.close()


def open_proto(cfg: dict, debug_transport=None) -> ProtoLink | None:
    """proto.port: none/'' -> None, 'sim' -> simulated PBB, else a serial port or pyserial URL."""
    from .seriallog import open_log
    pc = cfg.get("proto") or {}
    port = str(pc.get("port") or "none")
    if port.lower() in ("none", "off", "false", ""):
        return None
    if port == "sim":
        board = getattr(debug_transport, "board", None)
        if board is None:
            from .sim import SimBoard
            from .commands import sim_replies
            board = SimBoard(sim_replies(cfg))
            if debug_transport is not None:
                board.emit = debug_transport._rx
        p = SimBytes(board)
    else:
        p = SerialBytes(port, int(pc.get("baud", 57600)))
    return ProtoLink(cfg, p, debug_transport, open_log(cfg, "proto", p.name))

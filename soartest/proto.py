"""SoarProto on the wire: read the .proto files, build messages, frame them,
decode what comes back. Pure Python (no protoc, no pip packages).

A frame on the protocol UART (USART1 "Conduit_DMB" on PlumbingBayBoard, 57600 8N1)
is exactly what SoarProto/ProtocolTask.cpp builds:

    COBS( [msg id: 1 byte] [protobuf payload] [CRC16-XMODEM over id+payload, little endian] )  0x00

msg id is Proto::MessageID: 2 = ControlMessage, 3 = CommandMessage, 4 = TelemetryMessage.

Text you can type (terminal, dashboard, soartest.yaml `proto.messages.*.send`):

    PBB_OPEN_MEV                                 any enum value: the message is found for you
    pbb_command=PBB_CLOSE_MEV                    a sub-message by its first enum field
    CommandMessage dmb_command.command_enum=RSC_GOTO_TEST source=NODE_RCU
    ControlMessage {"ping": {"ping_ack_id": 7}}  JSON works too
    SYS_RESET corrupt=crc                        break the frame on purpose (crc | cobs | short)
    hex 03 08 04 10 05 00                        raw bytes, sent exactly as typed

source / target / message_id / source_sequence_num are filled in from `proto.as`,
`proto.to`, the wrapper type and a running counter unless you give them.
"""
from __future__ import annotations

import json
import re
import shlex
from dataclasses import dataclass, field
from pathlib import Path

BUNDLED = Path(__file__).parent / "soarproto"
SCALARS = {"int32", "int64", "uint32", "uint64", "sint32", "sint64", "bool", "fixed32", "fixed64",
           "sfixed32", "sfixed64", "float", "double", "string", "bytes"}
VARINT = {"int32", "int64", "uint32", "uint64", "sint32", "sint64", "bool"}
WRAPPERS = {"MSG_CONTROL": "ControlMessage", "MSG_COMMAND": "CommandMessage", "MSG_TELEMETRY": "TelemetryMessage"}


class ProtoError(ValueError):
    pass


# ============================================================ schema =======
@dataclass
class Enum:
    name: str
    values: dict = field(default_factory=dict)      # NAME -> number

    def name_of(self, n: int):
        for k, v in self.values.items():
            if v == n:
                return k
        return n


@dataclass
class Field:
    name: str
    num: int
    type: str
    label: str = ""                  # "" | optional | repeated
    oneof: str = ""
    msg: "Message | None" = None     # resolved type
    enum: Enum | None = None


@dataclass
class Message:
    name: str
    fields: list = field(default_factory=list)
    parent: "Message | None" = None

    def f(self, name: str) -> Field | None:
        return next((x for x in self.fields if x.name == name), None)

    def by_num(self, n: int) -> Field | None:
        return next((x for x in self.fields if x.num == n), None)

    @property
    def oneofs(self) -> dict:
        out: dict = {}
        for x in self.fields:
            if x.oneof:
                out.setdefault(x.oneof, []).append(x.name)
        return out


_TOK = re.compile(r'"(?:[^"\\]|\\.)*"|[A-Za-z_][\w.]*|-?\d+|[{}=;\[\]<>(),]')


class Schema:
    def __init__(self) -> None:
        self.messages: dict[str, Message] = {}   # "DMBCommand", "Battery"
        self.enums: dict[str, Enum] = {}         # "Node", "DMBCommand.Command"
        self.files: list[str] = []

    # ---- parsing (proto3 subset used by SoarProto) ------------------------
    @classmethod
    def load(cls, folder: str | Path | None = None) -> "Schema":
        s = cls()
        d = Path(folder) if folder else BUNDLED
        files = sorted(d.glob("*.proto"))
        if not files:
            raise ProtoError(f"no .proto files in {d}")
        for p in files:
            s._parse(p.read_text(encoding="utf-8", errors="replace"))
            s.files.append(str(p))
        s._resolve()
        return s

    def _parse(self, text: str) -> None:
        text = re.sub(r"/\*.*?\*/", " ", text, flags=re.S)
        text = re.sub(r"//[^\n]*", " ", text)
        toks = _TOK.findall(text)
        i = 0

        def block(parent: Message | None, prefix: str, oneof: str = "") -> None:
            nonlocal i
            while i < len(toks):
                t = toks[i]
                if t == "}":
                    i += 1
                    return
                if t in ("syntax", "package", "import", "option"):
                    while toks[i] != ";":
                        i += 1
                    i += 1
                elif t == "message":
                    name = toks[i + 1]
                    m = Message(prefix + name, parent=parent)
                    self.messages[m.name] = m
                    i += 3                                   # message X {
                    block(m, m.name + ".")
                elif t == "enum":
                    e = Enum(prefix + toks[i + 1])
                    i += 3
                    while toks[i] != "}":
                        if toks[i] == "option":
                            while toks[i] != ";":
                                i += 1
                            i += 1
                            continue
                        e.values[toks[i]] = int(toks[i + 2])  # NAME = N ;
                        i += 3
                        while toks[i] != ";":
                            i += 1
                        i += 1
                    i += 1
                    self.enums[e.name] = e
                elif t == "oneof":
                    name = toks[i + 1]
                    i += 3
                    block(parent, prefix, name)
                elif t in ("reserved",):
                    while toks[i] != ";":
                        i += 1
                    i += 1
                elif t == ";":
                    i += 1
                else:                                        # [label] type name = num [opts] ;
                    label = ""
                    if t in ("optional", "repeated", "required"):
                        label, i = t, i + 1
                    typ, name, num = toks[i], toks[i + 1], int(toks[i + 3])
                    i += 4
                    while toks[i] != ";":
                        i += 1
                    i += 1
                    if parent is not None:
                        parent.fields.append(Field(name, num, typ, label, oneof))

        block(None, "")

    def _lookup(self, typ: str, scope: Message | None):
        typ = typ.lstrip(".").removeprefix("Proto.")
        m = scope
        while m is not None:
            k = f"{m.name}.{typ}"
            if k in self.messages:
                return self.messages[k]
            if k in self.enums:
                return self.enums[k]
            m = m.parent
        return self.messages.get(typ) or self.enums.get(typ)

    def _resolve(self) -> None:
        for m in self.messages.values():
            for f in m.fields:
                if f.type in SCALARS:
                    continue
                t = self._lookup(f.type, m)
                if t is None:
                    raise ProtoError(f"{m.name}.{f.name}: unknown type {f.type}")
                if isinstance(t, Enum):
                    f.enum = t
                else:
                    f.msg = t

    def message(self, name: str) -> Message:
        m = self.messages.get(name.removeprefix("Proto."))
        if not m:
            raise ProtoError(f"unknown message {name!r}. known: {', '.join(sorted(self.messages))}")
        return m

    # ---- wire format -------------------------------------------------------
    def encode(self, msg: Message | str, data: dict) -> bytes:
        msg = self.message(msg) if isinstance(msg, str) else msg
        out = bytearray()
        for key in data:
            if not msg.f(key):
                raise ProtoError(f"{msg.name} has no field {key!r}. fields: {', '.join(x.name for x in msg.fields)}")
        for f in sorted(msg.fields, key=lambda x: x.num):
            if f.name not in data:
                continue
            vals = data[f.name] if f.label == "repeated" else [data[f.name]]
            for v in vals:
                out += self._enc_field(f, v, explicit=bool(f.oneof or f.label))
        return bytes(out)

    def _enc_field(self, f: Field, v, explicit: bool) -> bytes:
        if f.msg is not None:
            if not isinstance(v, dict):
                v = self._scalar_to_msg(f, v)
            body = self.encode(f.msg, v)
            return _key(f.num, 2) + _varint(len(body)) + body
        if f.enum is not None:
            n = self.enum_value(f.enum, v, f.name)
            return b"" if n == 0 and not explicit else _key(f.num, 0) + _varint(n)
        t = f.type
        if t in VARINT:
            n = _to_int(v, t)
            if n == 0 and not explicit:
                return b""
            if t.startswith("sint"):
                n = (n << 1) ^ (n >> 63)
            return _key(f.num, 0) + _varint(n & 0xFFFFFFFFFFFFFFFF)
        import struct
        if t in ("fixed32", "sfixed32", "float"):
            b = struct.pack("<f" if t == "float" else "<i" if t == "sfixed32" else "<I",
                            float(v) if t == "float" else _to_int(v, t))
            return _key(f.num, 5) + b
        if t in ("fixed64", "sfixed64", "double"):
            b = struct.pack("<d" if t == "double" else "<q" if t == "sfixed64" else "<Q",
                            float(v) if t == "double" else _to_int(v, t))
            return _key(f.num, 1) + b
        b = v.encode() if isinstance(v, str) and t == "string" else bytes.fromhex(v) if isinstance(v, str) else bytes(v)
        return _key(f.num, 2) + _varint(len(b)) + b

    def _scalar_to_msg(self, f: Field, v) -> dict:
        """pbb_command=PBB_OPEN_MEV -> {command_enum: PBB_OPEN_MEV}: fill the first enum field."""
        first = next((x for x in f.msg.fields if x.enum is not None), None) or (f.msg.fields[0] if f.msg.fields else None)
        if not first:
            raise ProtoError(f"{f.name} is an empty message")
        return {first.name: v}

    @staticmethod
    def enum_value(e: Enum, v, where: str = "") -> int:
        if isinstance(v, bool):
            return int(v)
        if isinstance(v, int):
            return v
        s = str(v).strip()
        if re.fullmatch(r"-?(0x)?[0-9a-fA-F]+", s) and not s.isalpha():
            return int(s, 0)
        if s in e.values:
            return e.values[s]
        raise ProtoError(f"{where or e.name}: {s!r} is not one of {', '.join(e.values)}")

    def decode(self, msg: Message | str, data: bytes) -> dict:
        msg = self.message(msg) if isinstance(msg, str) else msg
        out: dict = {}
        i = 0
        while i < len(data):
            k, i = _read_varint(data, i)
            num, wt = k >> 3, k & 7
            if wt == 0:
                raw, i = _read_varint(data, i)
            elif wt == 1:
                raw, i = data[i:i + 8], i + 8
            elif wt == 5:
                raw, i = data[i:i + 4], i + 4
            elif wt == 2:
                n, i = _read_varint(data, i)
                raw, i = data[i:i + n], i + n
                if i > len(data):
                    raise ProtoError("truncated length-delimited field")
            else:
                raise ProtoError(f"unsupported wire type {wt} at field {num}")
            f = msg.by_num(num)
            val = self._dec_value(f, wt, raw) if f else (raw.hex(" ") if isinstance(raw, bytes) else raw)
            name = f.name if f else f"#{num}"
            if f and f.label == "repeated":
                out.setdefault(name, []).append(val)
            else:
                out[name] = val
        return out

    def _dec_value(self, f: Field, wt: int, raw):
        import struct
        if f.msg is not None:
            return self.decode(f.msg, raw)
        if f.enum is not None:
            return f.enum.name_of(raw)
        t = f.type
        if t == "bool":
            return bool(raw)
        if t in ("int32", "int64"):
            return raw - (1 << 64) if raw >= 1 << 63 else raw
        if t.startswith("sint"):
            return (raw >> 1) ^ -(raw & 1)
        if t in ("uint32", "uint64"):
            return raw
        if t == "float":
            return round(struct.unpack("<f", raw)[0], 6)
        if t == "double":
            return struct.unpack("<d", raw)[0]
        if t in ("fixed32", "sfixed32", "fixed64", "sfixed64"):
            return struct.unpack({"fixed32": "<I", "sfixed32": "<i", "fixed64": "<Q", "sfixed64": "<q"}[t], raw)[0]
        if t == "string":
            return raw.decode("utf-8", "replace")
        return raw.hex(" ")


def _key(num: int, wt: int) -> bytes:
    return _varint((num << 3) | wt)


def _varint(n: int) -> bytes:
    out = bytearray()
    while True:
        b = n & 0x7F
        n >>= 7
        if n:
            out.append(b | 0x80)
        else:
            out.append(b)
            return bytes(out)


def _read_varint(data: bytes, i: int) -> tuple[int, int]:
    n = shift = 0
    while True:
        if i >= len(data):
            raise ProtoError("truncated varint")
        b = data[i]
        i += 1
        n |= (b & 0x7F) << shift
        if not b & 0x80:
            return n, i
        shift += 7


def _to_int(v, t: str) -> int:
    if isinstance(v, bool):
        return int(v)
    if isinstance(v, str):
        if v.lower() in ("true", "false"):
            return int(v.lower() == "true")
        return int(v, 0)
    return int(v)


# ============================================================ framing ======
def crc16_xmodem(data: bytes) -> int:
    """etl::crc16_xmodem (Utils::getCRC16): poly 0x1021, init 0, no reflection."""
    crc = 0
    for b in data:
        crc ^= b << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021) if crc & 0x8000 else crc << 1
            crc &= 0xFFFF
    return crc


def cobs_encode(data: bytes) -> bytes:
    out = bytearray([0])
    code_i, code = 0, 1
    for b in data:
        if b == 0:
            out[code_i] = code
            code_i, code = len(out), 1
            out.append(0)
        else:
            out.append(b)
            code += 1
            if code == 0xFF:
                out[code_i] = code
                code_i, code = len(out), 1
                out.append(0)
    out[code_i] = code
    return bytes(out)


def cobs_decode(data: bytes) -> bytes:
    out = bytearray()
    i = 0
    while i < len(data):
        code = data[i]
        if code == 0:
            raise ProtoError("COBS: zero byte inside frame")
        i += 1
        if i + code - 1 > len(data):
            raise ProtoError("COBS: frame shorter than its length code")
        out += data[i:i + code - 1]
        i += code - 1
        if code < 0xFF and i < len(data):
            out.append(0)
    return bytes(out)


MIN_FRAME = 4          # PROTOCOL_MINIMUM_MESSAGE_LENGTH: shorter frames are dropped silently


def frame(msg_id: int, payload: bytes, corrupt: str = "") -> tuple[bytes, dict]:
    """-> (bytes on the wire, the parts for display)."""
    body = bytes([msg_id]) + payload
    crc = crc16_xmodem(body)
    if corrupt == "crc":
        crc ^= 0xA5A5
    pre = body + bytes([crc & 0xFF, crc >> 8])
    enc = cobs_encode(pre)
    if corrupt == "cobs":
        enc = bytes([min(0xFE, len(enc) + 3)]) + enc[1:]      # length code points past the end
    if corrupt == "short":
        enc = enc[:2]
    wire = enc + b"\x00"
    return wire, {"id": msg_id, "payload": payload.hex(" "), "crc": f"{crc:04X}",
                  "pre_cobs": pre.hex(" "), "wire": wire.hex(" "), "len": len(wire), "corrupt": corrupt}


@dataclass
class Frame:
    raw: bytes                       # without the 0x00 delimiter
    msg_id: int | None = None
    payload: bytes = b""
    error: str = ""                  # COBS / CRC / short


def unframe(raw: bytes) -> Frame:
    f = Frame(raw)
    if len(raw) < MIN_FRAME:
        f.error = f"short frame ({len(raw)} bytes)"
        return f
    try:
        dec = cobs_decode(raw)
    except ProtoError as e:
        f.error = str(e)
        return f
    if len(dec) < 3:
        f.error = "decoded frame too short"
        return f
    body, crc = dec[:-2], dec[-2] | dec[-1] << 8
    if crc16_xmodem(body) != crc:
        f.error = f"CRC mismatch (got {crc:04X}, want {crc16_xmodem(body):04X})"
    f.msg_id, f.payload = body[0], body[1:]
    return f


class Splitter:
    """Bytes in, complete frames out (split on 0x00)."""

    def __init__(self) -> None:
        self.buf = bytearray()

    def feed(self, data: bytes) -> list[bytes]:
        out = []
        for b in data:
            if b == 0:
                if self.buf:
                    out.append(bytes(self.buf))
                self.buf.clear()
            else:
                self.buf.append(b)
                if len(self.buf) > 1024:          # garbage / wrong baud: don't grow forever
                    self.buf.clear()
        return out


# ============================================================ codec ========
@dataclass
class Outgoing:
    text: str
    wrapper: str = ""
    msg_id: int = 0
    fields: dict = field(default_factory=dict)
    payload: bytes = b""
    wire: bytes = b""
    parts: dict = field(default_factory=dict)
    corrupt: str = ""

    def as_dict(self) -> dict:
        return {"text": self.text, "wrapper": self.wrapper, "msg_id": self.msg_id, "fields": self.fields,
                "parts": self.parts, "corrupt": self.corrupt}


class Codec:
    def __init__(self, schema: Schema, me: str = "NODE_DMB", target: str = "NODE_PBB") -> None:
        self.s, self.me, self.target = schema, me, target
        self.seq = 0
        ids = self.s.enums.get("MessageID")
        self.ids = {name: (ids.values[k] if ids and k in ids.values else n)
                    for n, (k, name) in enumerate(WRAPPERS.items(), start=2)}     # wrapper -> id
        self.by_id = {v: k for k, v in self.ids.items()}
        self._index = self._enum_index()

    def _enum_index(self) -> dict:
        """ENUM_VALUE -> [(wrapper, 'oneof_field.enum_field')] for one-word sends."""
        idx: dict = {}
        for w in self.ids:
            m = self.s.messages.get(w)
            for f in (m.fields if m else []):
                if f.oneof and f.msg:
                    for sub in f.msg.fields:
                        if sub.enum:
                            for v in sub.enum.values:
                                idx.setdefault(v, []).append((w, f"{f.name}.{sub.name}"))
        return idx

    def enum_values(self) -> list[str]:
        return sorted(self._index)

    def build(self, text: str, me: str | None = None, target: str | None = None, seq: int | None = None) -> Outgoing:
        text = text.strip()
        o = Outgoing(text)
        if text.lower().startswith("hex "):
            o.wire = bytes.fromhex(text[4:].replace(",", " "))
            o.parts = {"wire": o.wire.hex(" "), "len": len(o.wire), "raw": True}
            return o
        js = None
        if "{" in text:
            j = text.index("{")
            try:
                js, end = json.JSONDecoder().raw_decode(text[j:])
            except json.JSONDecodeError as e:
                raise ProtoError(f"JSON part: {e}") from None
            text = text[:j] + " " + text[j + end:]
        toks = shlex.split(text)
        data: dict = {}
        for t in toks:
            if "=" in t:
                k, v = t.split("=", 1)
                if k == "corrupt":
                    o.corrupt = v
                    continue
                if k in ("seq", "sequence"):
                    k = "source_sequence_num"
                _set_path(data, k, v)
            elif t in self.ids:
                o.wrapper = t
            elif t in self._index:
                hits = self._index[t]
                if len(hits) > 1 and not o.wrapper:
                    raise ProtoError(f"{t} is ambiguous: " + ", ".join(f"{w}.{p}" for w, p in hits))
                w, path = next(((w, p) for w, p in hits if not o.wrapper or w == o.wrapper), hits[0])
                o.wrapper = o.wrapper or w
                _set_path(data, path, t)
            else:
                raise ProtoError(f"don't know {t!r}. Try an enum value (e.g. PBB_OPEN_MEV), a message "
                                 f"({', '.join(self.ids)}), field=value, or 'hex ..'")
        if js:
            data = _deep_merge(data, js)
        if not o.wrapper:                                        # infer from the first field
            top = next(iter(data), None)
            o.wrapper = next((w for w in self.ids if top and self.s.messages.get(w) and self.s.message(w).f(top)), "")
        if not o.wrapper:
            raise ProtoError("which message? start with CommandMessage / ControlMessage / TelemetryMessage, "
                             "or an enum value like PBB_OPEN_MEV")
        m = self.s.message(o.wrapper)
        full = {}
        if m.f("source"):
            full["source"] = data.pop("source", me or self.me)
        if m.f("target"):
            full["target"] = data.pop("target", target or self.target)
        if m.f("message_id"):
            mid = m.f("message_id")
            default = next(k for k, v in WRAPPERS.items() if v == o.wrapper)
            full["message_id"] = data.pop("message_id", default if mid.enum else self.ids[o.wrapper])
        if not m.f("source_sequence_num"):
            data.pop("source_sequence_num", None)          # e.g. TelemetryMessage has no sequence number
        else:
            if "source_sequence_num" in data:
                full["source_sequence_num"] = int(str(data.pop("source_sequence_num")), 0)
            else:
                self.seq = self.seq + 1 if seq is None else seq
                full["source_sequence_num"] = self.seq
        full.update(data)
        o.fields = full
        o.msg_id = self.ids[o.wrapper]
        o.payload = self.s.encode(m, full)
        o.wire, o.parts = frame(o.msg_id, o.payload, o.corrupt)
        o.fields = self.s.decode(m, o.payload)                    # normalised view (names, defaults dropped)
        return o

    def decode_frame(self, raw: bytes) -> dict:
        f = unframe(raw)
        d = {"wire": (raw + b"\x00").hex(" "), "len": len(raw) + 1, "msg_id": f.msg_id, "error": f.error,
             "wrapper": self.by_id.get(f.msg_id, ""), "fields": {}, "kind": ""}
        if f.msg_id is not None and not f.error or (f.error.startswith("CRC") and f.payload):
            w = self.by_id.get(f.msg_id)
            if w:
                try:
                    d["fields"] = self.s.decode(w, f.payload)
                except ProtoError as e:
                    d["error"] = (d["error"] + "; " if d["error"] else "") + str(e)
            elif not d["error"]:
                d["error"] = f"unknown message id {f.msg_id}"
        d["kind"] = self.kind(d)
        return d

    def kind(self, d: dict) -> str:
        """Short label for a decoded frame: 'ControlMessage.nack', 'TelemetryMessage.presspbb'."""
        if not d.get("wrapper"):
            return "?"
        m = self.s.messages.get(d["wrapper"])
        oneof = [n for n in (m.oneofs.get("message", []) if m else []) if n in d.get("fields", {})]
        return f"{d['wrapper']}.{oneof[0]}" if oneof else d["wrapper"]


def summary(fields: dict) -> str:
    """{source: NODE_PBB, nack: {..}} -> 'source=NODE_PBB nack{acking_msg_id=MSG_UNKNOWN}'"""
    parts = []
    for k, v in fields.items():
        parts.append(f"{k}{{{summary(v)}}}" if isinstance(v, dict) else f"{k}={v}")
    return " ".join(parts)


def _set_path(d: dict, path: str, v) -> None:
    *ps, leaf = path.split(".")
    for p in ps:
        d = d.setdefault(p, {})
    d[leaf] = _auto(v)


def _auto(v):
    if isinstance(v, str):
        if v.lower() in ("true", "false"):
            return v.lower() == "true"
        if re.fullmatch(r"-?\d+|0x[0-9a-fA-F]+", v):
            return int(v, 0)
    return v


def _deep_merge(a: dict, b: dict) -> dict:
    out = dict(a)
    for k, v in b.items():
        out[k] = _deep_merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


def load_schema(cfg: dict | None) -> Schema:
    """proto.schema (folder of .proto, relative to soartest.yaml) or the bundled copy."""
    p = (cfg or {}).get("proto", {}).get("schema")
    if p:
        d = Path(p)
        if not d.is_absolute():
            d = Path(cfg["_root"]) / d
        if list(d.glob("*.proto")):
            return Schema.load(d)
    return Schema.load(BUNDLED)

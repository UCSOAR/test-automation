"""Pure-Python simulated SOAR board (no compiler needed - works on Windows).

Speaks the STS wire protocol (target/sts.h) and mirrors the stock suites and
the device tables in target/host/mock_drivers.c. tests/test_framework.py
checks this against the C build whenever a C compiler is available.
"""
from __future__ import annotations

import json
import math
import random
import time
import zlib

F_DESTRUCTIVE, F_SLOW, F_MANUAL, F_HOST, F_DEV_EXPECT = 1, 2, 4, 8, 16


def _n(a):
    return random.uniform(-a, a)


def _int(v, default=0):
    try:
        return int(str(v), 0)
    except (TypeError, ValueError):
        return default


def _given(a, k):
    return k in a and a[k] not in ("", "auto")


# ---- device tables (same as target/host/mock_drivers.c) --------------------
def _imu():
    ax, ay, az = _n(.05), _n(.05), 9.81 + _n(.05)
    return [ax, ay, az, math.sqrt(ax * ax + ay * ay + az * az), math.sqrt(3e-5 + _n(1e-5))]


SENSORS = [
    dict(name="imu", part="LSM6DSO", regs={0x0F: 0x6C}, id_reg=0x0F, id_value=0x6C, write_reg=0x10,
         sample=_imu, channels="ax,ay,az,acc_norm,gyro_norm", expect="acc_norm in [9.0,10.6]; gyro_norm<0.15"),
    dict(name="baro", part="BMP390", regs={0xD0: 0x58}, id_reg=0xD0, id_value=0x58, write_reg=0x1C,
         sample=lambda: [88400 + _n(15), 22.5 + _n(.1)], channels="pressure_pa,temp_c",
         expect="pressure_pa in [30000,110000]; temp_c in [-20,60]"),
    dict(name="highg", part="ADXL375", regs={0x00: 0xE5}, id_reg=0x00, id_value=0xE5, write_reg=0x2C,
         sample=lambda: [1.0 + _n(.05)], channels="acc_norm_g", expect="acc_norm_g in [0.6,1.4]"),
    dict(name="mag", part="LIS3MDL", regs={0x0F: 0x3D}, id_reg=0x0F, id_value=0x3D, write_reg=0x20,
         sample=lambda: [54.8 + _n(.3)], channels="field_ut", expect="field_ut in [20,80]"),
    dict(name="radio", part="SX1276", regs={0x42: 0x12}, id_reg=0x42, id_value=0x12, write_reg=0x06,
         sample=None, channels="", expect=""),
]
FLASHES = [dict(name="nor", part="W25Q128JV", jedec=0xEF4018, sector=4096, test_addr=0xFF0000)]
_NOR = bytearray(b"\xff" * (16 << 20))


class _Skip(Exception):
    pass


# ---- sensor tests ------------------------------------------------------------
def s_whoami(a, s):
    i = s["regs"].get(s["id_reg"], 0)
    return {"id": i, "expected": s["id_value"], "id_match": int(i == s["id_value"])}


def s_read(a, s):
    if not s["sample"]:
        raise _Skip("sample not set in STS_SENSORS")
    names = [c for c in s["channels"].split(",") if c]
    n = _int(a.get("samples", 8), 8)
    n = n if 1 <= n <= 256 else 8
    acc = [0.0] * len(names)
    for _ in range(n):
        for k, v in enumerate(s["sample"]()):
            if k < len(acc):
                acc[k] += v
    return {nm: round(v / n, 4) for nm, v in zip(names, acc)}


def s_reg(a, s):
    reg = _int(a["reg"]) if _given(a, "reg") else s["id_reg"]
    ln = _int(a.get("len", 1), 1)
    ln = ln if 1 <= ln <= 16 else 1
    vals = [s["regs"].get((reg + i) & 0xFF, 0) for i in range(ln)]
    return {"reg": reg, "value": vals[0]} if ln == 1 else {"reg": reg, "bytes": bytes(vals).hex()}


def s_write(a, s):
    if not _given(a, "reg") and not s["write_reg"]:
        raise _Skip("no write_reg set for this sensor (or pass reg=0x..)")
    reg = _int(a["reg"]) if _given(a, "reg") else s["write_reg"]
    val = _int(a.get("val", "0x5A")) & 0xFF
    old = s["regs"].get(reg, 0)
    s["regs"][reg] = val
    back = s["regs"][reg]
    s["regs"][reg] = old
    return {"reg": reg, "wrote": val, "read_back": back, "match": int(back == val),
            "restored": int(s["regs"][reg] == old)}


# ---- flash tests -------------------------------------------------------------
def _addr(a, f):
    return _int(a["addr"]) if _given(a, "addr") else f["test_addr"]


def _erase(a0):
    _NOR[a0:a0 + 4096] = b"\xff" * 4096


def f_id(a, f):
    return {"jedec": 0xEF4018, "expected": f["jedec"], "id_match": int(f["jedec"] == 0xEF4018)}


def f_read(a, f):
    addr, ln = _addr(a, f), _int(a.get("len", 256), 256)
    ln = ln if 1 <= ln <= 65536 else 256
    d = bytes(_NOR[addr:addr + ln])
    return {"addr": addr, "bytes": ln, "first": d[:16].hex(), "crc": zlib.crc32(d), "blank": int(all(b == 0xFF for b in d))}


def f_erase(a, f):
    s0 = _addr(a, f) - _addr(a, f) % f["sector"]
    _erase(s0)
    return {"sector": s0, "blank_errors": sum(b != 0xFF for b in _NOR[s0:s0 + f["sector"]])}


def f_write(a, f):
    addr = _addr(a, f)
    data = bytes.fromhex(str(a.get("data", "a55a0ff0c33c9669")).removeprefix("0x"))[:64]
    if not data:
        return "FAIL", {}, "data must be hex bytes, e.g. data=deadbeef"
    if _int(a.get("erase", 1), 1):
        _erase(addr - addr % f["sector"])
    for i, b in enumerate(data):
        _NOR[addr + i] &= b
    back = bytes(_NOR[addr:addr + len(data)])
    return {"addr": addr, "read_back": back.hex(), "mismatch": sum(x != y for x, y in zip(back, data))}


def f_rw(a, f):
    addr, ln, seed = _addr(a, f), _int(a.get("len", 4096), 4096), _int(a.get("seed", "0xA5")) & 0xFF
    ln = ln if 1 <= ln <= 65536 else 4096
    s0 = addr - addr % f["sector"]
    while s0 < addr + ln:
        _erase(s0)
        s0 += f["sector"]
    blank = sum(b != 0xFF for b in _NOR[addr:addr + ln])
    pat = bytes((((i * 7) & 0xFF) ^ seed) for i in range(ln))
    for i, b in enumerate(pat):
        _NOR[addr + i] &= b
    rd = bytes(_NOR[addr:addr + ln])
    return {"blank_errors": blank, "mismatch": sum(x != y for x, y in zip(rd, pat)), "crc": zlib.crc32(rd),
            "crc_match": int(zlib.crc32(rd) == zlib.crc32(pat))}


def f_speed(a, f):
    return {"write_kbps": 410, "read_kbps": 5200}


# ---- one-off tests -----------------------------------------------------------
def _uart_echo(a, _):
    data = bytes.fromhex(str(a.get("data", "deadbeef00ff55aa")).removeprefix("0x"))[:64]
    if not data:
        return "FAIL", {}, "empty payload"
    return {"len": len(data), "echo": data.hex()}


def _loopback(a, _):
    raise _Skip("driver not bound")


# name, args, expect, help, timeout, flags, class, fn
TESTS = [
    ("sensor.whoami", "", "id_match==1", "Read the ID register and compare to id_value", 100, 0, "sensor", s_whoami),
    ("sensor.read", "samples:u32=8", "", "Average N samples of every channel, check the sensor's expect",
     1000, F_DEV_EXPECT, "sensor", s_read),
    ("sensor.reg", "reg:u32=auto, len:u32=1", "", "Peek raw register(s); reg defaults to the ID register",
     100, 0, "sensor", s_reg),
    ("sensor.write", "reg:u32=auto, val:u32=0x5A", "match==1; restored==1",
     "Write a register, read it back, then restore the old value", 200, 0, "sensor", s_write),
    ("flash.id", "", "id_match==1", "Read JEDEC ID and compare to jedec", 100, 0, "flash", f_id),
    ("flash.read", "addr:u32=auto, len:u32=256", "bytes>=1", "Read a block (safe): CRC, first bytes, blank or not",
     500, 0, "flash", f_read),
    ("flash.erase", "addr:u32=auto", "blank_errors==0", "Erase one sector and check it reads back 0xFF",
     3000, F_DESTRUCTIVE, "flash", f_erase),
    ("flash.write", "addr:u32=auto, data:hex=a55a0ff0c33c9669, erase:u32=1", "mismatch==0",
     "Write the bytes you give, read them back (erase=0 skips the sector erase)", 3000, F_DESTRUCTIVE, "flash", f_write),
    ("flash.rw", "addr:u32=auto, len:u32=4096, seed:u32=0xA5", "blank_errors==0; mismatch==0; crc_match==1",
     "Full round trip: erase, check blank, write pattern, verify, CRC", 5000, F_DESTRUCTIVE, "flash", f_rw),
    ("flash.speed", "addr:u32=auto, kib:u32=64", "write_kbps>=100; read_kbps>=1000",
     "Write/read throughput (logging budget)", 20000, F_DESTRUCTIVE | F_SLOW, "flash", f_speed),
    ("uart.echo", "data:hex=deadbeef00ff55aa", "len>=1", "Echo a hex payload back over the debug UART", 200, 0, "", _uart_echo),
    ("uart.loopback", "port:u32=2, len:u32=32", "mismatch==0", "TX->RX loopback on a peripheral UART (jumper required)",
     500, F_MANUAL, "", _loopback),
    ("gps.nmea", "window_ms:u32=2000", "sentences>=5; bad_cksum==0",
     "Count valid NMEA sentences in a window (UART + baud check)", 3000, 0, "",
     lambda a, _: {"sentences": _int(a.get("window_ms", 2000), 2000) // 1000 * 6, "bad_cksum": 0}),
    ("radio.tx", "data:hex=534f41522d5354", "tx_done==1", "Transmit one packet, wait for TxDone IRQ", 2000, 0, "",
     lambda a, _: {"tx_done": 1}),
    ("can.loopback", "id:u32=0x123, data:hex=0102030405060708", "rx_match==1",
     "Internal loopback mode (no transceiver/bus needed)", 200, 0, "", lambda a, _: {"rx_match": 1}),
    ("can.tx", "id:u32=0x321, data:hex=cafe0001", "sent==1", "Board -> bus. Host hook asserts the frame arrived",
     500, F_HOST, "", lambda a, _: {"sent": 1}),
    ("can.rx", "timeout_ms:u32=1000", "got==1", "Bus -> board. Host hook sends a frame, board reports it",
     1500, F_HOST, "", lambda a, _: {"got": 1, "id": 0x2A0, "data": "55aa"}),
    ("sys.info", "", "sysclk_hz>=16000000", "Clock, UID, reset cause", 100, 0, "",
     lambda a, _: {"sysclk_hz": 168000000, "uid0": 0x00360027, "reset_cause": 1}),
    ("sys.heap", "", "heap_free>=4096", "FreeRTOS free heap", 100, 0, "", lambda a, _: {"heap_free": 23456}),
]


class SimBoard:
    """Takes command lines, returns output lines. Lines starting "sts " get the
    machine protocol; anything else gets the readable Termite-style shell."""

    def __init__(self, replies: dict | None = None):
        # replies: debug command -> lines, from the board's commands config (packs `sim:`).
        # Without it the sim answers like PlumbingBayBoard's DebugTask.
        self.replies = replies or {}
        self.tests = {t[0]: t for t in TESTS}
        self.devs = {"sensor": SENSORS, "flash": FLASHES}
        self.mev_open = False
        self.emit = None                # set by the transport: push unsolicited lines (proto debug prints)
        self.pbb = None                 # SimPBB: the protobuf UART side, created on demand

    def proto_port(self):
        """The simulated protocol UART (USART1 'Conduit_DMB') of this same board."""
        if self.pbb is None:
            from .sim_proto import SimPBB
            self.pbb = SimPBB(self)
        return self.pbb

    def handle(self, line: str) -> list[str]:
        line = line.strip()
        if not line:
            return []
        if not line.startswith("sts "):
            return self._human(line)
        cmd = line[4:].split()
        if cmd == ["hello"]:
            return ["@H " + json.dumps({"proto": 1, "fw": "dev", "board": "soar-sim", "n": len(TESTS)})]
        if cmd == ["list"]:
            out = ["@T " + json.dumps({"name": n, "args": ar, "expect": ex, "help": h, "class": cl,
                                       "timeout": to, "flags": fl})
                   for n, ar, ex, h, to, fl, cl, _ in TESTS]
            devs = [("sensor", s) for s in SENSORS] + [("flash", f) for f in FLASHES]
            out += ["@D " + json.dumps({"class": c, "name": d["name"], "part": d["part"],
                                        "expect": d.get("expect", "") if c == "sensor" else ""}) for c, d in devs]
            return out + ["@E " + json.dumps({"n": len(TESTS), "nd": len(devs)})]
        if cmd and cmd[0] == "run":
            if len(cmd) < 2:
                return [self._err("", "missing test name")]
            name = cmd[1]
            args = dict(kv.split("=", 1) for kv in cmd[2:] if "=" in kv)
            alias = self._alias(name) if name not in self.tests else None
            if alias:                                     # sts run imu.read
                name = alias[0]
                args.setdefault("dev", alias[1])
            t = self.tests.get(name)
            if not t:
                return [self._err(name, "unknown test")]
            cls, dev = t[6], None
            if cls:
                if "dev" not in args:
                    return [self._err(name, "dev= required")]
                dev = next((d for d in self.devs[cls] if d["name"] == args["dev"]), None)
                if dev is None:
                    return [self._err(name, "unknown dev")]
            args.pop("dev", None)
            t0 = time.monotonic()
            try:
                res = t[7](args, dev)
                st, vals, msg = res if isinstance(res, tuple) else ("PASS", res, "")
            except _Skip as e:
                st, vals, msg = "SKIP", {}, str(e)
            ms = int((time.monotonic() - t0) * 1000)
            return (["@V " + json.dumps({"k": k, "v": v}) for k, v in vals.items()] +
                    ["@R " + json.dumps({"name": name, "dev": dev["name"] if dev else "", "status": st,
                                         "ms": ms, "msg": msg})])
        return [self._err("", "unknown command")]

    @staticmethod
    def _err(name, msg):
        return "@R " + json.dumps({"name": name, "status": "ERROR", "ms": 0, "msg": msg})

    # ---- human (Termite) mode: mirrors target/sts.c --------------------------
    GATE = F_DESTRUCTIVE | F_SLOW | F_MANUAL | F_HOST

    def _exec(self, t, args, dev):
        try:
            res = t[7](dict(args), dev)
            return res if isinstance(res, tuple) else ("PASS", res, "")
        except _Skip as e:
            return "SKIP", {}, str(e)

    def _one(self, t, dev, args, out):
        from .expect import check
        st, vals, msg = self._exec(t, args, dev)
        why, missing = {}, []
        if st == "PASS":
            exp = "; ".join(x for x in (t[2], dev.get("expect", "") if dev and t[5] & F_DEV_EXPECT else "") if x)
            for f in check(exp, vals):
                k = f.split(" ", 1)[0].rstrip(":")
                (why.__setitem__(k, f.split("expected ", 1)[-1]) if k in vals else missing.append(k))
            if why or missing:
                st = "FAIL"
        title = f"{t[0]}[{dev['name']}]" if dev else t[0]
        out.append(f"{title} {'.' * max(2, 28 - len(title))} {st:<5} (0 ms)" + (f"  {msg}" if msg else ""))
        for k, v in vals.items():
            r = (f'"{v}"' if isinstance(v, str) else f"{v:.4f}" if isinstance(v, float)
                 else f"{v} (0x{v:X})" if v > 9 else str(v))
            out.append(f"    {k:<14} = {r:<22}  x expected {why[k]}" if k in why else f"    {k:<14} = {r}")
        if missing:
            out.append(f"    x not reported: {', '.join(missing)}")
        return st

    def _alias(self, name: str):
        """imu.read -> ("sensor.read", "imu")"""
        dev, dot, action = name.partition(".")
        for cls, devs in self.devs.items():
            if dot and dev in [d["name"] for d in devs] and f"{cls}.{action}" in self.tests:
                return f"{cls}.{action}", dev
        return None

    def _human(self, line: str) -> list[str]:
        verb, _, rest = line.partition(" ")
        al = self._alias(verb)
        if al:                                   # "imu.read samples=4" -> run sensor.read dev=imu
            verb, rest = "run", f"{al[0]} dev={al[1]} {rest}".strip()
        rest = rest.strip()
        first = rest.split(" ", 1)[0] if rest else ""
        out: list[str] = []
        if verb in ("help", "?"):
            t = self.tests.get(first) or (self.tests.get(self._alias(first)[0]) if self._alias(first) else None)
            if not t:
                return ["", "SOAR test shell (python sim)",
                        "  list [suite] | devices | help <test>",
                        "  run <test> [dev=<name>] [k=v ...] | run <device> | run <suite> | run all [force=1]", ""]
            out += [f"{t[0]} - {t[3]}", f"  inputs : {t[1] or '(none)'}", f"  expect : {t[2] or '(none)'}"]
            if t[6]:
                out.append("  devices: " + " ".join(d["name"] for d in self.devs[t[6]]))
            return out
        if verb in ("devices", "dev"):
            out.append("sensors:")
            for d in SENSORS:
                out.append(f"  {d['name']:<8} {d['part']:<12} id 0x{d['id_value']:02X} @ reg 0x{d['id_reg']:02X}"
                           f"   channels: {d['channels'] or '-'}")
            out.append("flash:")
            for f in FLASHES:
                out.append(f"  {f['name']:<8} {f['part']:<12} jedec 0x{f['jedec']:06X}   scratch @ 0x{f['test_addr']:06X}")
            return out
        if verb in ("list", "ls"):
            for t in TESTS:
                if first and not t[0].startswith(first + "."):
                    continue
                out.append(f"  {t[0]:<16} {t[3]}")
                if t[6]:
                    out.append("                   on: " + " ".join(d["name"] for d in self.devs[t[6]]))
            return out
        if verb != "run":
            if verb not in self.tests:
                return self._debugtask(line)
            verb, rest = "run", line
        toks = rest.split()
        if not toks:
            return ["usage: run <test|device|suite|all> [k=v ...]"]
        target, kv = toks[0], dict(x.split("=", 1) for x in toks[1:] if "=" in x)
        force, devname = kv.pop("force", "0") == "1", kv.pop("dev", None)
        tally = {"PASS": 0, "FAIL": 0, "SKIP": 0, "gated": 0}

        def on(t, only=None):
            devs = self.devs[t[6]] if t[6] else [None]
            for d in devs:
                if only is None or (d and d["name"] == only):
                    st = self._one(t, d, kv, out)
                    tally["PASS" if st == "PASS" else "SKIP" if st == "SKIP" else "FAIL"] += 1

        if target in self.tests:
            t = self.tests[target]
            if t[6] and devname and devname not in [d["name"] for d in self.devs[t[6]]]:
                return [f"no {t[6]} called '{devname}'"]
            on(t, devname)
            if sum(tally.values()) > 1:
                out.append(f"---- {tally['PASS']} passed, {tally['FAIL']} failed, {tally['SKIP']} skipped ----")
            return out
        cls = next((c for c, ds in self.devs.items() if target in [d["name"] for d in ds]), None)
        group = [t for t in TESTS if (t[6] == cls if cls else (target == "all" or t[0].startswith(target + ".")))]
        if not group:
            return [f"nothing called '{target}' - try 'list' or 'devices'"]
        for t in group:
            if t[5] & self.GATE and not force:
                tally["gated"] += 1
                continue
            on(t, target if cls else None)
        out.append(f"---- {tally['PASS']} passed, {tally['FAIL']} failed, {tally['SKIP']} skipped, "
                   f"{tally['gated']} gated (force=1 to include) ----")
        return out

    # ---- PlumbingBayBoard DebugTask emulation (Components/SoarDebug) ---------
    # On the real board, lines the test shell doesn't know fall through to
    # DebugTask::HandleDebugMessage(); the sim answers the same way.
    def _debugtask(self, msg: str) -> list[str]:
        if self.replies:
            if msg in self.replies:
                out = list(self.replies[msg])
                if "System reset requested" in " ".join(out):
                    out.append("[boot] SOAR test firmware (python sim)")
                return out
            return [f"Debug, unknown command: {msg}"]
        if msg == "sysreset":
            return ["ASSERT: System reset requested", "[boot] SOAR test firmware (python sim)"]
        if msg == "sysinfo":
            return ["", "\t-- Avionics Core System Info --", "Current System Heap Use: 23456 Bytes",
                    "Lowest Ever Heap Size\t: 21012 Bytes", "Debug Task Runtime  \t: 51234 ms", ""]
        if msg == "blinkled":
            return ["Debug 'LED blink' command requested"]
        if msg == "ptc":
            return ["Debug 'Pressure Transducer' Sample and Output Received", "PT1: 14.7 psi"]
        if msg == "tct":
            return ["Debug 'Thermocouple' Sampling Temperature Reading", "TC1: 22.5 C  TC2: 22.8 C"]
        if msg in ("openMEV", "closeMEV"):            # MEV.cpp prints these labels swapped
            self.mev_open = msg == "openMEV"
            return ["closed" if self.mev_open else "opened"]
        if msg in ("s", "i", "o", "e"):
            return []                                  # silent on the real board too
        return [f"Debug, unknown command: {msg}"]

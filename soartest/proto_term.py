"""`sts proto`: a terminal that wraps what you type in SoarProto, sends it on the
protocol UART and shows: the message, the bytes, what the firmware should do,
and what actually came back on both UARTs.

    proto> PBB_OPEN_MEV
    proto> open_mev                  (a named message from soartest.yaml proto.messages)
    proto> CommandMessage pbb_command=PBB_CLOSE_MEV source=NODE_RCU
    proto> SYS_RESET corrupt=crc
    proto> list | enums | chatter | help | exit
"""
from __future__ import annotations

import threading

from .proto import ProtoError, summary
from .protolink import CHATTER, open_proto
from .seriallog import open_log
from .transport import open_transport

HELP = """type a message to send, e.g.
  PBB_OPEN_MEV                                  enum value: message filled in for you
  open_mev                                      named message from soartest.yaml (see: list)
  CommandMessage pbb_command=PBB_CLOSE_MEV      field=value, dotted paths ok
  ControlMessage {"ping": {"ping_ack_id": 7}}   JSON
  PBB_CLOSE_MEV source=NODE_RCU                 override source / target / seq
  PBB_CLOSE_MEV corrupt=crc                     break it on purpose: crc | cobs | short
  hex 03 08 04 00                               raw bytes
commands: list  enums  chatter (toggle periodic frames)  help  exit"""


def show_exchange(ex: dict, C: dict) -> None:
    s = ex["sent"]
    p = s["parts"]
    print(f"{C['b']}sent{C['x']}     {s['wrapper'] or 'raw'} {summary(s['fields'])}")
    if not p.get("raw"):
        print(f"{C['d']}  protobuf  {p['payload']}")
        print(f"  frame     id={p['id']:02X} | payload | crc={p['crc']} -> COBS -> 00"
              f"{'   (corrupt=' + s['corrupt'] + ')' if s['corrupt'] else ''}{C['x']}")
    print(f"{C['d']}  wire      {p['wire']}  ({p['len']} bytes){C['x']}")
    print(f"{C['b']}observed{C['x']} ({ex['ms']} ms)")
    for line in ex["debug"] or []:
        print(f"  debug  < {line}")
    if ex["debug"] is None:
        print(f"{C['d']}  debug  (debug UART not open){C['x']}")
    replies = [f for f in ex["frames"] if not f["kind"].startswith(CHATTER)]
    for f in replies:
        err = f"  !{f['error']}" if f["error"] else ""
        print(f"  frame  < {f['kind']} {f['text']}{err}")
    n_chat = len(ex["frames"]) - len(replies)
    if not replies:
        print(f"{C['d']}  frame  (no reply frame{f'; {n_chat} periodic frames ignored' if n_chat else ''}){C['x']}")
    print(f"{C['b']}expected{C['x']} (from {ex['expect'].get('source', 'firmware')})")
    for c in ex["checks"]:
        col, mark = {"pass": (C["g"], "PASS"), "fail": (C["r"], "FAIL"), "manual": (C["y"], "LOOK"),
                     "unchecked": (C["d"], "----")}[c["status"]]
        print(f"  {col}{mark}{C['x']}  {c['what']}: {c['want']}  {C['d']}({c['detail']}){C['x']}")
    col = C["g"] if ex["status"] == "PASS" else C["r"] if ex["status"] == "FAIL" else C["y"]
    print(f"{col}{ex['status']}{C['x']}\n")


def run_terminal(cfg: dict, C: dict, debug: bool = True, chatter: bool = False) -> int:
    dbg = None
    if debug:
        try:
            dbg = open_transport(str(cfg["target"]["port"]), int(cfg["target"]["baud"]), cfg)
            dbg.log = open_log(cfg, "proto-debug", dbg.port)
        except BaseException as e:                    # noqa: BLE001 - still useful without it
            print(f"{C['y']}debug UART not opened ({e}); debug-line checks are skipped{C['x']}")
    try:
        link = open_proto(cfg, dbg)
    except Exception as e:                            # noqa: BLE001
        print(f"{C['r']}cannot open protocol UART: {e}{C['x']}")
        return 2
    if link is None:
        print(f"{C['r']}proto.port is not set. Put it in soartest.yaml (proto: {{port: COM7}}) "
              f"or pass --proto-port COM7 (or --port sim).{C['x']}")
        return 2
    state = {"chatter": chatter, "busy": False}

    def on_frame(ev: dict) -> None:
        if ev["dir"] != "<" or state["busy"]:
            return
        if ev["kind"].startswith(CHATTER) and not state["chatter"]:
            return
        print(f"{C['d']}  ~ {ev['kind']} {ev['text']}{C['x']}", flush=True)

    link.listeners.append(on_frame)
    print(f"{C['b']}protocol UART {link.name}{C['x']} as {link.codec.me} -> {link.codec.target}"
          f"   debug UART: {dbg.port if dbg else 'off'}   schema: {len(link.codec.s.messages)} messages")
    if link.log:
        print(f"{C['d']}log: {link.log.path}{C['x']}")
    print(f"{C['d']}'help' for examples, 'list' for named messages, 'exit' to quit{C['x']}")
    lock = threading.Lock()
    try:
        while True:
            try:
                line = input("proto> ").strip()
            except EOFError:
                break
            if not line:
                continue
            low = line.lower()
            if low in ("exit", "quit", "q"):
                break
            if low in ("help", "?"):
                print(HELP)
                continue
            if low == "chatter":
                state["chatter"] = not state["chatter"]
                print(f"periodic frames {'shown' if state['chatter'] else 'hidden'}")
                continue
            if low == "enums":
                print("  " + "  ".join(link.codec.enum_values()))
                continue
            if low == "list":
                for m in link.catalogue():
                    if "error" in m:
                        print(f"  {m['name']:<22} {C['r']}{m['error']}{C['x']}")
                        continue
                    e = m["expect"]
                    print(f"  {C['b']}{m['name']:<22}{C['x']} {m['send']}{' corrupt=' + m['corrupt'] if m['corrupt'] else ''}")
                    print(f"  {'':<22} {C['d']}-> {e.get('effect', '')}{C['x']}")
                if not link.specs:
                    print("  (none - add proto.messages to soartest.yaml)")
                continue
            try:
                with lock:
                    state["busy"] = True
                    ex = link.send(line)
            except ProtoError as e:
                print(f"{C['r']}{e}{C['x']}")
                continue
            finally:
                state["busy"] = False
            show_exchange(ex, C)
    except KeyboardInterrupt:
        pass
    finally:
        link.close()
        if dbg:
            dbg.close()
    return 0

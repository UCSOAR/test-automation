"""Simulated protocol UART of PlumbingBayBoard (USART1, "Conduit_DMB").

Behaves like SoarProto/ProtocolTask.cpp + PBBProtocolTask.cpp + MEV.cpp:

  * frames shorter than 4 bytes are dropped silently
  * bad COBS  -> debug "PROTO-INFO: COBS Decode Failed: ..."  + NACK
  * bad CRC   -> debug "PROTO-INFO: Message Checksum Invalid!" + NACK
  * CommandMessage from NODE_DMB to NODE_PBB with a pbb_command
              -> debug "PROTO-INFO: Received PBB Command Message" (no newline, as in the
                 firmware) and the MEV moves. MEV.cpp prints "closed" when opening and
                 "opened" when closing - the sim copies that. No ACK is sent.
  * anything else (other source/target, Control/Telemetry messages) -> ignored
  * every second: ControlMessage sys_state=SYS_NORMAL_OPERATION (FlightTask),
    TelemetryMessage presspbb and temppbb (PT / thermocouple tasks)
"""
from __future__ import annotations

import random
import threading
import time

from .proto import Codec, ProtoError, Schema, Splitter, cobs_decode, crc16_xmodem

NACK = "ControlMessage target=NODE_RCU seq=0 " \
       '{"nack": {"acking_msg_source": "NODE_UNKNOWN", "acking_msg_id": "MSG_UNKNOWN"}}'


class SimPBB:
    def __init__(self, board, period_s: float = 1.0) -> None:
        self.board = board
        self.codec = Codec(Schema.load(), me="NODE_PBB", target="NODE_DMB")
        self.split = Splitter()
        self.outs: list = []                    # callables(bytes) - whoever listens on the UART
        self.period_s = period_s
        self.lock = threading.Lock()
        self._thread = None
        self.mev_ccr = 50

    # ---- UART side ---------------------------------------------------------
    def attach(self, cb) -> None:
        self.outs.append(cb)
        if self._thread is None and self.period_s:
            self._thread = threading.Thread(target=self._periodic, daemon=True)
            self._thread.start()

    def detach(self, cb) -> None:
        if cb in self.outs:
            self.outs.remove(cb)

    def feed(self, data: bytes) -> None:
        for raw in self.split.feed(data):
            self._handle(raw)

    def _tx(self, text: str) -> None:
        wire = self.codec.build(text).wire
        for cb in list(self.outs):
            try:
                cb(wire)
            except Exception:                   # noqa: BLE001
                pass

    def _debug(self, line: str) -> None:
        emit = getattr(self.board, "emit", None)
        if emit:
            emit(line)

    # ---- firmware behaviour ------------------------------------------------
    def _handle(self, raw: bytes) -> None:
        if len(raw) < 4:                        # PROTOCOL_MINIMUM_MESSAGE_LENGTH
            return
        try:
            dec = cobs_decode(raw)
        except ProtoError:
            self._debug(f"PROTO-INFO: COBS Decode Failed: 2 {len(raw)}")
            return self._tx(NACK)
        if len(dec) < 3 or crc16_xmodem(dec[:-2]) != (dec[-2] | dec[-1] << 8):
            self._debug("PROTO-INFO: Message Checksum Invalid!")
            return self._tx(NACK)
        msg_id, payload = dec[0], dec[1:-2]
        wrapper = self.codec.by_id.get(msg_id)
        if not wrapper:
            return self._debug(f"PROTO-INFO: Unsupported Message ID [{msg_id}] received")
        if wrapper != "CommandMessage":
            return                                  # Control / Telemetry handlers are empty on PBB
        try:
            m = self.codec.s.decode("CommandMessage", payload)
        except ProtoError:
            return
        if m.get("source") != "NODE_DMB" or m.get("target") != "NODE_PBB" or "pbb_command" not in m:
            return
        cmd = m["pbb_command"].get("command_enum", "PBB_NONE")
        text = "PROTO-INFO: Received PBB Command Message"      # firmware prints no newline here
        if cmd == "PBB_OPEN_MEV":
            self._set_mev(True)
            text += "closed"                                    # MEV::OpenMEV() prints "closed"
        elif cmd == "PBB_CLOSE_MEV":
            self._set_mev(False)
            text += "opened"                                    # MEV::CloseMEV() prints "opened"
        self._debug(text)

    def _set_mev(self, is_open: bool) -> None:
        self.board.mev_open = is_open
        self.mev_ccr = 109 if is_open else 50

    def _periodic(self) -> None:
        while True:
            time.sleep(self.period_s)
            if not self.outs:
                continue
            try:
                self._chatter()
            except Exception:                  # noqa: BLE001 - never kill the sim thread
                pass

    def _chatter(self) -> None:
        self._tx("ControlMessage seq=0 " '{"sys_state": {"sys_state": "SYS_NORMAL_OPERATION"}}')
        self._tx("TelemetryMessage seq=0 "
                 f'{{"presspbb": {{"ib_pressure": {int(14 + random.random() * 2)}, '
                 f'"lower_pv_pressure": {int(15 + random.random() * 2)}}}}}')
        self._tx("TelemetryMessage seq=0 "
                 f'{{"temppbb": {{"ib_temperature": {2250 + random.randint(-20, 20)}, '
                 f'"pv_temperature": {2280 + random.randint(-20, 20)}}}}}')

"""Tests for expanded terminal features in soartest.dashboard_server."""
import queue

import pytest

from soartest import config as config_mod
from soartest.dashboard_server import Board, Hub


def _make_board(tmp_path):
    cfg = config_mod.load(cli={"target.port": "sim"})
    cfg["_root"] = str(tmp_path)
    cfg["debug_log"] = "debug_log"
    hub = Hub()
    board = Board(cfg, hub)
    board.connect("sim")
    return board, hub


def _drain(q: queue.Queue) -> list[dict]:
    out = []
    while True:
        try:
            out.append(q.get_nowait())
        except queue.Empty:
            return out


def test_monotonic_line_ids_and_state_fields(tmp_path):
    board, hub = _make_board(tmp_path)
    q = hub.subscribe()
    try:
        st = board.state()
        assert st["connected"] is True
        assert st["port_paused"] is False
        assert st["log_dir"] is not None
        assert isinstance(st["log_files"], list)
        assert isinstance(st["commands"], list) and "top" in st["commands"] and "topq" in st["commands"]
        assert st["tags"] == []

        board.send("help")
        board.send("devices")
        events = [e for e in _drain(q) if e.get("type") == "line"]
        assert len(events) >= 2
        ids = [e["id"] for e in events]
        assert ids == sorted(ids) and len(set(ids)) == len(ids)
    finally:
        hub.unsubscribe(q)
        if board.dut:
            board.dut.close()


def test_pause_and_resume_port(tmp_path):
    board, hub = _make_board(tmp_path)
    try:
        board.poll["enabled"] = True
        log_path_before = board.dut.t.log.path

        board.pause_port()
        assert board.port_paused is True
        assert board.poll["enabled"] is False
        assert board.dut.t.log is not None and board.dut.t.log.path == log_path_before

        with pytest.raises(RuntimeError, match="paused"):
            board.send("help")

        board.resume_port()
        assert board.port_paused is False
        assert board.poll["enabled"] is True
        # Sending works again after resume
        board.send("help")
    finally:
        if board.dut:
            board.dut.close()


def test_live_profiler_interception_on_rx(tmp_path):
    board, hub = _make_board(tmp_path)
    q = hub.subscribe()
    try:
        lines = [
            "\x1b[2J\x1b[HTask Name, Task State, Task Priority, Stack High Water Mark (words), Task CPU Usage",
            "",
            "IDLE, Ready, 0, 108, 88%",
            "DebugTask, Running, 3, 412, 12%",
            "",
            "Free Heap (bytes), Min Ever Free Heap (bytes)",
            "20480, 19000",
        ]
        for line in lines:
            board.dut.t._rx(line)

        events = _drain(q)
        prof_events = [e for e in events if e.get("type") == "profiler"]
        line_events = [e for e in events if e.get("type") == "line"]
        assert len(prof_events) == 1
        assert prof_events[0]["ok"] is True
        assert prof_events[0]["summary"]["heap_free"] == 20480
        assert all(e.get("profiler") is True for e in line_events)
        assert (board.dut.t.log.session_dir / "profiler.log").is_file()
    finally:
        hub.unsubscribe(q)
        if board.dut:
            board.dut.close()


def test_tag_creation_and_logging(tmp_path):
    board, hub = _make_board(tmp_path)
    q = hub.subscribe()
    try:
        tag = board.add_tag("check1", line_id=3, line="Cell 1: 3700 mV", component="bq")
        assert tag["label"] == "check1"
        assert tag["line_id"] == 3
        assert tag["component"] == "bq"
        assert len(board.tags) == 1

        events = [e for e in _drain(q) if e.get("type") == "tag"]
        assert len(events) == 1 and events[0]["label"] == "check1"

        sdir = board.dut.t.log.session_dir
        assert "# TAG [check1] Cell 1: 3700 mV" in (sdir / "all.log").read_text(encoding="utf-8")
        assert "# TAG [check1] Cell 1: 3700 mV" in (sdir / "terminal.log").read_text(encoding="utf-8")
        assert "# TAG [check1] Cell 1: 3700 mV" in (sdir / "components" / "bq.log").read_text(encoding="utf-8")
    finally:
        hub.unsubscribe(q)
        if board.dut:
            board.dut.close()


def test_discover_commands(tmp_path):
    board, _ = _make_board(tmp_path)
    try:
        # Teach sim board a custom `h` reply
        board.dut.t.board.replies["h"] = [
            "bq_cells - read cell voltages",
            "fs_test  - run flash fs test",
        ]
        res = board.discover_commands()
        assert "bq_cells" in res["commands"]
        assert "fs_test" in res["commands"]
        assert "bq_cells" in board.state()["commands"]
    finally:
        if board.dut:
            board.dut.close()


def test_profiler_log_not_duplicated_and_api_run_guarded_when_paused(tmp_path):
    import json, threading, urllib.request, urllib.error
    from soartest.dashboard_server import _Server, make_handler

    board, hub = _make_board(tmp_path)
    srv = _Server(("127.0.0.1", 0), make_handler(board, hub))
    port = srv.server_address[1]
    th = threading.Thread(target=srv.serve_forever, daemon=True)
    th.start()
    try:
        # Inside profiler channel, profiler RX lines should be written ONCE to profiler.log
        with board.dut.t.log.channel("profiler"):
            board.dut.t._rx("Task Name, Task State, Task Priority, Stack High Water Mark (words), Task CPU Usage")
            board.dut.t._rx("IDLE, Ready, 0, 108, 88%")
            board.dut.t._rx("Free Heap (bytes), Min Ever Free Heap (bytes)")
            board.dut.t._rx("19296, 18640")
        prof_lines = (board.dut.t.log.session_dir / "profiler.log").read_text(encoding="utf-8").splitlines()
        assert sum(1 for l in prof_lines if "19296, 18640" in l) == 1

        # POST /api/run while paused must return 409
        board.pause_port()
        req = urllib.request.Request(
            f"http://127.0.0.1:{port}/api/run",
            data=json.dumps({"patterns": ["sys.info"]}).encode(),
            method="POST",
            headers={"Content-Type": "application/json"},
        )
        with pytest.raises(urllib.error.HTTPError) as exc:
            urllib.request.urlopen(req, timeout=5)
        assert exc.value.code == 409
    finally:
        srv.shutdown()
        srv.server_close()
        if board.dut:
            board.dut.close()

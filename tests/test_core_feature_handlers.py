"""Contract tests for feature handlers delegated by the core bus dispatcher."""
from __future__ import annotations

import sys
import types


def test_files_bus_messages_keep_payload_and_response_order():
    from noah.core import _process_bus_message

    class Bus:
        def __init__(self):
            self.sent = []

        def send(self, message):
            self.sent.append(message)

    class Core:
        def __init__(self):
            self.calls = []

        def _files_action(self, msg_type, message):
            self.calls.append((msg_type, message))
            return {"items": [{"name": "notes.txt"}], "status": {"indexed": 3}}

        def _stats_payload(self):
            return {"type": "stats.updated", "files": 3}

    bus = Bus()
    core = Core()

    search = {"type": "files.search", "query": "notes"}
    _process_bus_message(core, bus, search)
    assert core.calls[-1] == ("files.search", search)
    assert bus.sent == [{"type": "files.results", "items": [{"name": "notes.txt"}],
                         "status": {"indexed": 3}}]

    bus.sent.clear()
    status = {"type": "files.status"}
    _process_bus_message(core, bus, status)
    assert core.calls[-1] == ("files.status", status)
    assert bus.sent == [{"type": "files.status", "status": {"indexed": 3}}]

    bus.sent.clear()
    rescan = {"type": "files.rescan"}
    _process_bus_message(core, bus, rescan)
    assert core.calls[-1] == ("files.rescan", rescan)
    assert bus.sent == [
        {"type": "files.results", "items": [{"name": "notes.txt"}],
         "status": {"indexed": 3}},
        {"type": "files.status", "status": {"indexed": 3}},
        {"type": "stats.updated", "files": 3},
    ]


def test_clipboard_bus_handler_records_text_and_closes_store(monkeypatch, tmp_path):
    from noah.core import _process_bus_message

    events = []

    class ClipStore:
        def __init__(self, path):
            events.append(("open", path))

        def add(self, text):
            events.append(("add", text))

        def close(self):
            events.append(("close",))

    cliplog = types.ModuleType("noah.cliplog")
    cliplog.ClipStore = ClipStore
    monkeypatch.setitem(sys.modules, "noah.cliplog", cliplog)

    class Core:
        _cliplog_path = tmp_path / "cliplog.db"

    class Bus:
        def send(self, _message):
            raise AssertionError("clipboard notifications are not bus responses")

    _process_bus_message(Core(), Bus(), {"type": "clip.copied", "text": " copied text "})
    assert events == [
        ("open", str(tmp_path / "cliplog.db")),
        ("add", " copied text "),
        ("close",),
    ]


def test_file_search_result_preserves_optional_request_correlation():
    from types import SimpleNamespace
    from noah.core_handlers.files import handle_files

    replies = []
    core = SimpleNamespace(_files_action=lambda *_: {"items": [], "status": {}})
    handle_files(core, SimpleNamespace(send=replies.append),
                 {"type": "files.search", "query": "notes", "request_id": "files-1"})
    assert replies == [{"type": "files.results", "items": [], "status": {}, "request_id": "files-1"}]

from __future__ import annotations

from noah.core_chat_stream import make_chat_delta_callback


def test_chat_delta_callback_forwards_chunks_and_tool_reset_with_trace_ids():
    class Bus:
        def __init__(self):
            self.packets = []

        def send(self, packet):
            self.packets.append(packet)

    class Profiler:
        def __init__(self):
            self.marks = []

        def mark(self, name):
            self.marks.append(name)

    bus = Bus()
    profiler = Profiler()
    callback = make_chat_delta_callback(
        bus,
        "request-7",
        "session-3",
        latency_profiler_getter=lambda: profiler,
    )

    assert profiler.marks == ["llm_start"]
    callback("first")
    callback("")
    callback(" second")
    callback(None)

    assert profiler.marks == ["llm_start", "llm_first_token"]
    assert bus.packets == [
        {
            "type": "chat.delta",
            "text": "first",
            "rid": "request-7",
            "session": "session-3",
        },
        {
            "type": "chat.delta",
            "text": " second",
            "rid": "request-7",
            "session": "session-3",
        },
        {
            "type": "chat.delta",
            "text": "",
            "reset": True,
            "rid": "request-7",
            "session": "session-3",
        },
    ]


def test_chat_delta_callback_tolerates_profiler_and_bus_failures():
    class BrokenBus:
        def send(self, _packet):
            raise RuntimeError("bus is closed")

    def broken_profiler():
        raise RuntimeError("profiler unavailable")

    callback = make_chat_delta_callback(
        BrokenBus(), "request", "session",
        latency_profiler_getter=broken_profiler,
    )
    callback("partial")
    callback(None)


def test_answer_cache_distinguishes_earlier_turns_with_same_last_reply(monkeypatch):
    import hashlib
    from types import SimpleNamespace
    from noah.core_chat_prepare import prepare_chat_turn

    monkeypatch.setattr("noah.personas.active_slug", lambda: "fixture")
    cache = {}
    core = SimpleNamespace(_profile="test", _router=SimpleNamespace(),
                           _active_language=lambda: "ru", _answer_cache_get=cache.get)

    def prepare(choice):
        messages = [
            {"role": "user", "content": choice},
            {"role": "assistant", "content": "Понял."},
            {"role": "user", "content": "Что я выбрал?"},
        ]
        return prepare_chat_turn(core, messages, "test", "owner", False, False,
                                 bus=None, quick_reply=lambda *_a, **_kw: None,
                                 app_data_dir=lambda: None, hashlib_module=hashlib)

    first = prepare("Синий")
    cache[first.cache_key] = "Синий"
    assert prepare("Синий").early_response["content"] == "Синий"
    second = prepare("Зелёный")
    assert second.cache_key != first.cache_key and second.early_response is None


def test_memory_exchange_rolls_back_question_and_index_if_answer_write_fails(tmp_path, monkeypatch):
    import sqlite3
    import pytest
    from noah.memory import Memory

    mem = Memory(tmp_path / "chat.db", "fixture")
    original = mem._insert_message

    def insert(role, *args):
        if role == "assistant":
            raise sqlite3.OperationalError("synthetic write failure")
        original(role, *args)

    try:
        with monkeypatch.context() as failure:
            failure.setattr(mem, "_insert_message", insert)
            with pytest.raises(sqlite3.OperationalError):
                mem.add_exchange("персики", "ответ", brain="main")
        assert mem.stats()["messages"] == mem.stats()["indexed_messages"] == 0
        mem.add_exchange("персики", "ответ", brain="main")
        assert mem.stats()["messages"] == mem.stats()["indexed_messages"] == 2
    finally:
        mem.close()

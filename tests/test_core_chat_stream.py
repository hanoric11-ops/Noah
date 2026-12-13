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

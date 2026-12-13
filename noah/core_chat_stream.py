"""Streaming delta publication for model-backed chat turns."""
from __future__ import annotations

from collections.abc import Callable
from typing import Any


def make_chat_delta_callback(
    bus: Any,
    bus_rid: str | None,
    bus_session: str | None,
    *,
    latency_profiler_getter: Callable[[], Any] | None = None,
) -> Callable[[str | None], None]:
    """Create the Router callback that forwards deltas and tool-loop resets."""
    try:
        if latency_profiler_getter is None:
            from noah.voice_director import get_latency_profiler

            latency_profiler_getter = get_latency_profiler
        latency_profiler = latency_profiler_getter()
        latency_profiler.mark("llm_start")
    except Exception:
        latency_profiler = None

    first_token_marked = False

    def on_delta(chunk: str | None) -> None:
        nonlocal first_token_marked
        if chunk and not first_token_marked and latency_profiler is not None:
            first_token_marked = True
            try:
                latency_profiler.mark("llm_first_token")
            except Exception:
                pass
        if bus is None:
            return
        try:
            if chunk is None:
                # A tool call replaces the partial answer in the chat panel.
                packet: dict[str, Any] = {"type": "chat.delta", "text": "", "reset": True}
            elif chunk:
                packet = {"type": "chat.delta", "text": str(chunk)}
            else:
                return
            if bus_rid:
                packet["rid"] = str(bus_rid)
            if bus_session:
                packet["session"] = str(bus_session)
            bus.send(packet)
        except Exception:
            pass

    return on_delta

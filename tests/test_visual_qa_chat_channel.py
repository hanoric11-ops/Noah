import threading

from noah.remote import _RemoteState


class _ImmediateReplyBus:
    connected = True

    def __init__(self, state):
        self.state = state
        self.messages = []

    def send(self, message):
        self.messages.append(dict(message))
        if message.get("type") == "chat.user":
            pending = self.state._pending[str(message["rid"])]
            pending["msg"] = {"type": "chat.assistant", "rid": message["rid"], "text": "ok", "ok": True}
            pending["done"].set()
        return True


def _state():
    state = object.__new__(_RemoteState)
    state._pending = {}
    state._lock = threading.Lock()
    state._profile = {}
    state.bus = _ImmediateReplyBus(state)
    return state


def test_visual_qa_chat_channel_is_explicit_and_other_channels_default_to_mobile():
    state = _state()
    assert state.ask_chat("hello", "visual-1", channel="visual_qa")["ok"]
    assert state.bus.messages[-1]["channel"] == "visual_qa"

    state2 = _state()
    assert state2.ask_chat("hello", "mobile-1")["ok"]
    assert state2.bus.messages[-1]["channel"] == "mobile"
    assert state2.ask_chat("hello", "forced-1", channel="arbitrary")["ok"]
    assert state2.bus.messages[-1]["channel"] == "mobile"

"""Lifecycle smoke tests for the extracted core service runtime."""
from __future__ import annotations

import queue
import socket
from types import SimpleNamespace


def test_serve_forever_runs_and_cleans_up_service_loop(monkeypatch):
    import noah.backup as backup
    import noah.bgops as bgops
    import noah.bus as bus_module
    from noah import core

    events = []
    monkeypatch.setenv("PYTEST_CURRENT_TEST", "core-service-lifecycle")
    monkeypatch.setattr(backup, "resolve_backup_root", lambda: "backup-root")
    monkeypatch.setattr(backup, "apply_pending", lambda *_args: None)
    monkeypatch.setattr(backup, "ensure_version_backup", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(backup, "mark_boot_healthy", lambda *_args: None)

    class _Inbox:
        def __init__(self):
            self._messages = [{"type": "test.message"}]

        def put(self, message):
            self._messages.append(message)

        def get(self, timeout):
            if self._messages:
                return self._messages.pop(0)
            raise KeyboardInterrupt

    class _Core:
        def __init__(self, port):
            events.append(("core.created", port))
            self._config = {
                "brains": {
                    "route_mode": "cloud_first",
                    "local": {"preload_on_start": False},
                },
                "voice": {"wake_enabled": False},
                "files": {"index_enabled": False},
                "remote": {"enabled": False},
            }
            self._router = None
            self._supervisor = None
            self._syswatch = None
            self._tasks = None
            self._screenwatcher = None
            self._fileindex = None

        def _on_bus_early(self, message):
            events.append(("core.early", message))

        def _poll_due_reminders(self, bus):
            events.append(("core.reminders", bus))

        def stop(self):
            events.append(("core.stop",))

    class _BusClient:
        def __init__(self, url, *, origin, on_message):
            self.url = url
            self.on_message = on_message
            events.append(("bus.created", url, origin))

        def start(self):
            events.append(("bus.start",))

        def send(self, message):
            events.append(("bus.send", message))

        def stop(self):
            events.append(("bus.stop",))

    class _VoiceService:
        def __init__(self, _config, _send, *, local_dispatch):
            self.local_dispatch = local_dispatch
            events.append(("voice.created",))

        def shutdown(self):
            events.append(("voice.shutdown",))

    class _BgOps:
        def start(self):
            events.append(("bgops.start",))

    monkeypatch.setattr(bus_module, "BusClient", _BusClient)
    monkeypatch.setattr(bgops, "get_bgops", lambda **_kwargs: _BgOps())
    monkeypatch.setattr(core, "NoahCore", _Core)
    monkeypatch.setattr(core, "VoiceService", _VoiceService)
    monkeypatch.setattr(core, "load_config", lambda: {"backup": {"keep": 2}})
    monkeypatch.setattr(core, "journal_log", lambda *args, **_kwargs: events.append(("log", *args[:2])))
    monkeypatch.setattr(core, "_chat_model_label", lambda _core: "test-model")
    monkeypatch.setattr(
        core,
        "_core_info_payload",
        lambda _core, **_kwargs: {"type": "core.info"},
    )
    monkeypatch.setattr(
        core,
        "_dispatch_bus_message",
        lambda _core, _bus, message: events.append(("bus.dispatch", message)),
    )
    monkeypatch.setattr(core, "queue", SimpleNamespace(Queue=_Inbox, Empty=queue.Empty))
    monkeypatch.setattr(
        core,
        "time",
        SimpleNamespace(time=lambda: 100.0, sleep=lambda _seconds: None),
    )

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        port = listener.getsockname()[1]
        result = core.serve_forever(port)

    assert result == 0
    assert ("core.created", port) in events
    assert ("bgops.start",) in events
    assert ("bus.start",) in events
    assert ("bus.send", {"type": "core.info"}) in events
    assert ("bus.dispatch", {"type": "test.message"}) in events
    assert any(event[0] == "core.reminders" for event in events)
    assert ("voice.shutdown",) in events
    assert ("core.stop",) in events
    assert ("bus.stop",) in events

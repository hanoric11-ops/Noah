from __future__ import annotations


def test_visual_qa_chat_bypasses_unconfirmed_offline_shortcuts(tmp_path, monkeypatch):
    import sys
    from pathlib import Path

    tests_dir = str(Path(__file__).resolve().parent)
    if tests_dir not in sys.path:
        sys.path.insert(0, tests_dir)
    from test_ui_and_core_fixes import _make_core
    from noah import offline_commands

    core, _bus, _cfgmod = _make_core(tmp_path, monkeypatch)
    offline_calls = []
    monkeypatch.setattr(
        offline_commands,
        "match_and_execute_offline",
        lambda *_args, **_kwargs: offline_calls.append(True),
    )

    def fake_chat(messages, tools=None, role="main", on_delta=None, **_kwargs):
        return "Проверка завершена.", []

    core._router.chat = fake_chat
    try:
        reply = core._do_chat(
            [{"role": "user", "content": "turn the system volume down"}],
            bypass_cache=True,
            origin_channel="visual_qa",
        )
        assert not offline_calls
        assert "Проверка завершена" in str(reply.get("content", ""))
    finally:
        core.stop()


def test_visual_qa_core_denies_non_object_model_tool_arguments(tmp_path, monkeypatch):
    import sys
    from pathlib import Path

    tests_dir = str(Path(__file__).resolve().parent)
    if tests_dir not in sys.path:
        sys.path.insert(0, tests_dir)
    from test_ui_and_core_fixes import _make_core

    core, _bus, _cfgmod = _make_core(tmp_path, monkeypatch)
    core._tools_schema = [{
        "type": "function",
        "function": {"name": "models_status", "parameters": {"type": "object"}},
    }]
    executed = []
    core._action_execute = lambda name, args: executed.append((name, args)) or "unexpected"
    core._request_confirm_via_bus = lambda *_args, **_kwargs: (_ for _ in ()).throw(
        AssertionError("malformed tool args must be rejected before confirmation")
    )
    calls = 0

    def fake_chat(messages, tools=None, role="main", on_delta=None, **_kwargs):
        nonlocal calls
        calls += 1
        if calls == 1:
            return "", [{"id": "bad-args", "name": "models_status", "args": []}]
        return "Некорректные параметры отклонены.", []

    core._router.chat = fake_chat
    try:
        core._do_chat(
            [{"role": "user", "content": "Check the model status"}],
            bypass_cache=True,
            origin_channel="visual_qa",
        )
        assert not executed
    finally:
        core.stop()


def test_visual_qa_explicit_install_policy_is_not_overridden_by_legacy_risk(tmp_path, monkeypatch):
    import sys
    from pathlib import Path

    tests_dir = str(Path(__file__).resolve().parent)
    if tests_dir not in sys.path:
        sys.path.insert(0, tests_dir)
    from test_ui_and_core_fixes import _make_core

    core, _bus, _cfgmod = _make_core(tmp_path, monkeypatch)
    core._tools_schema = [{
        "type": "function",
        "function": {"name": "models_install", "parameters": {"type": "object"}},
    }]
    executed: list[tuple[str, dict]] = []
    core._action_execute = lambda name, args: executed.append((name, dict(args))) or "install queued"
    core._request_confirm_via_bus = lambda *_args, **_kwargs: (_ for _ in ()).throw(
        AssertionError("owner-approved installation must follow the Visual QA policy")
    )
    calls = 0

    def fake_chat(messages, tools=None, role="main", on_delta=None, **_kwargs):
        nonlocal calls
        calls += 1
        if calls == 1:
            return "", [{"id": "install-1", "name": "models_install", "args": {"model_id": "small-test"}}]
        return "Установка модели передана локальному Noah.", []

    core._router.chat = fake_chat
    try:
        reply = core._do_chat(
            [{"role": "user", "content": "Install the approved test model"}],
            bypass_cache=True,
            origin_channel="visual_qa",
        )
        assert executed == [("models_install", {"model_id": "small-test"})]
        assert "Установка модели" in str(reply.get("content", ""))
    finally:
        core.stop()

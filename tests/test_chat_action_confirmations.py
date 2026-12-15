from __future__ import annotations

from types import SimpleNamespace

import pytest

from noah.core_chat_tools import run_tool_rounds


class _Router:
    def __init__(self) -> None:
        self.messages: list[dict] = []

    def chat(self, *, messages, **kwargs):
        self.messages = messages
        return "Ожидаю подтверждение." if any(
            item.get("role") == "tool" for item in messages
        ) else "Готово.", []


@pytest.mark.parametrize(
    ("approval", "expected_execution", "expected_tool_text"),
    [
        (None, False, "требует подтверждения"),
        (False, False, "отклонил действие"),
        (True, True, "Приложение создано по результатам теста."),
    ],
)
def test_appgen_confirm_action_never_executes_without_approval(
    monkeypatch: pytest.MonkeyPatch,
    approval: bool | None,
    expected_execution: bool,
    expected_tool_text: str,
) -> None:
    from noah import actions

    monkeypatch.setattr(actions, "effective_risk", lambda *_args, **_kwargs: "confirm")
    executed: list[tuple[str, dict]] = []
    router = _Router()
    core = SimpleNamespace(
        _config={},
        _router=router,
        _action_execute=lambda name, args: (
            executed.append((name, dict(args)))
            or "Приложение создано по результатам теста."
        ),
        _request_confirm_via_bus=lambda _name, _args: approval,
    )
    trace: list[dict] = []
    args = {"name": "Budget planner", "description": "A small budgeting app"}
    result = run_tool_rounds(
        core,
        messages=[{"role": "user", "content": "Create a mobile app"}],
        tools=[],
        text_response="Создаю приложение.",
        tcs=[{"id": "call-1", "name": "appgen_generate", "args": args}],
        _allowed_names=None,
        scope_profile="default",
        scope_tier="owner",
        bus=None,
        _cancel_ev=None,
        _chat_kw={},
        _on_delta=lambda _delta: None,
        _trace_tools=trace,
        journal_log=lambda *_args, **_kwargs: None,
    )

    assert bool(executed) is expected_execution
    if expected_execution:
        assert executed == [("appgen_generate", args)]
    else:
        assert executed == []
    tool_messages = [item for item in router.messages if item.get("role") == "tool"]
    assert len(tool_messages) == 1
    assert expected_tool_text in tool_messages[0]["content"]

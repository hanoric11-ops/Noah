from __future__ import annotations

from types import SimpleNamespace

import pytest

from noah.actions import get_tools_schema
from noah.core_chat_prompt import build_chat_prompt
from noah.core_chat_routing import select_tools_for_query


class _Memory:
    def context(self, *, limit: int, session: str | None = None) -> list[dict[str, str]]:
        return []


class _ScopedMemory:
    def get_context_history(self, scope: object, *, limit: int) -> list[dict[str, str]]:
        return []


class _Core:
    def __init__(self, language: str = "ru") -> None:
        self._config = {
            "memory": {"context_messages": 12},
            "brains": {"local": {"fast": False}},
            "profiles": {"data": {}},
        }
        self._memory = _Memory()
        self._personal = None
        self._profile = "default"
        self._language = language

    def _extract_attachments_context(self, attachments: list, *, question: str) -> tuple[str, list[str]]:
        return "", []

    def _mind_context(self, query: str) -> None:
        return None

    def _skills_context(self, query: str) -> str:
        return ""

    def _profile_user_name(self) -> str:
        return "OWNER_NAME_SHOULD_NOT_LEAK"

    def _active_language(self) -> str:
        return self._language


def _system_text(prompt: object) -> str:
    messages = getattr(prompt, "messages")
    return "\n".join(
        str(message.get("content", ""))
        for message in messages
        if message.get("role") == "system"
    )


@pytest.mark.parametrize(
    ("query", "language", "expected", "expected_tools"),
    [
        ("Собери сайт-портфолио", "ru", "Перед созданием", {"appgen_generate"}),
        ("Create a mobile app for budgeting", "en", "For app creation", {"appgen_generate"}),
        ("Generate an image of a cat", "en", "For creative work", {"studio_generate_image"}),
        ("Проверь этот Python-код", "ru", "Для программирования", {"code_agent", "sandbox_python"}),
    ],
)
def test_task_guidance_reaches_real_chat_system_prompt(
    query: str,
    language: str,
    expected: str,
    expected_tools: set[str],
) -> None:
    prompt = build_chat_prompt(
        _Core(language),
        {"channel": "chat"},
        query,
        scope=None,
        scoped_mgr=None,
        is_default_owner=True,
        active_mind=None,
        pinned_sid=None,
    )

    system_text = _system_text(prompt)
    assert expected in system_text
    assert prompt.messages[0]["role"] == "system"

    selected = select_tools_for_query(get_tools_schema(), query)
    selected_names = {
        (tool.get("function") or {}).get("name")
        for tool in selected or []
    }
    assert expected_tools.issubset(selected_names)


def test_informational_product_question_gets_no_task_specific_guidance() -> None:
    prompt = build_chat_prompt(
        _Core("en"),
        {"channel": "chat"},
        "What is Studio?",
        scope=None,
        scoped_mgr=None,
        is_default_owner=True,
        active_mind=None,
        pinned_sid=None,
    )

    system_text = _system_text(prompt)
    assert "What is Studio?" not in system_text
    assert "For creative work" not in system_text
    assert "For app creation" not in system_text
    assert "For programming" not in system_text


def test_unverified_scope_gets_task_guidance_without_owner_identity() -> None:
    prompt = build_chat_prompt(
        _Core("en"),
        {"channel": "chat"},
        "Fix this bug in my code",
        scope=SimpleNamespace(tier="unverified", can_read_long_term=False, profile="guest"),
        scoped_mgr=_ScopedMemory(),
        is_default_owner=False,
        active_mind=None,
        pinned_sid=None,
    )

    system_text = _system_text(prompt)
    assert "For programming" in system_text
    assert "unverified" in system_text
    assert "OWNER_NAME_SHOULD_NOT_LEAK" not in system_text

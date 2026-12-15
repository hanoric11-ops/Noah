from __future__ import annotations

import hashlib
import re
import time
from types import SimpleNamespace

import pytest

from noah.actions import get_tools_schema
from noah.context_manager import ContextCompressor
from noah.core_chat_prepare import ChatPreparation
from noah.core_chat_prompt import build_chat_prompt
from noah.core_chat_routing import detect_task_profile, select_tools_for_query
from noah.core_chat_runtime import run_chat_turn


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


def _build_prompt(core: _Core, query: str, *, scope: object = None, scoped_mgr: object = None, is_default_owner: bool = True):
    return build_chat_prompt(
        core,
        {"channel": "chat"},
        query,
        scope=scope,
        scoped_mgr=scoped_mgr,
        is_default_owner=is_default_owner,
        active_mind=None,
        pinned_sid=None,
    )


@pytest.mark.parametrize(
    ("query", "language", "expected", "expected_tools"),
    [
        ("Собери сайт-портфолио", "ru", "Создание приложений", {"appgen_generate"}),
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
    prompt = _build_prompt(_Core(language), query)

    system_text = _system_text(prompt)
    assert expected in system_text
    assert prompt.messages[0]["role"] == "system"

    selected = select_tools_for_query(get_tools_schema(), query)
    selected_names = {
        (tool.get("function") or {}).get("name")
        for tool in selected or []
    }
    assert expected_tools.issubset(selected_names)


def test_compound_app_and_studio_request_reaches_prompt_with_both_guidances() -> None:
    query = "Build a bakery website with a custom logo"
    prompt = _build_prompt(_Core("en"), query)
    system_text = _system_text(prompt)

    assert "For app creation" in system_text
    assert "For creative work" in system_text
    selected = select_tools_for_query(get_tools_schema(), query)
    selected_names = {
        (tool.get("function") or {}).get("name")
        for tool in selected or []
    }
    assert {"appgen_generate", "studio_generate_image"}.issubset(selected_names)
    assert "code_agent" not in selected_names


def test_compound_app_and_code_request_reaches_prompt_with_both_guidances() -> None:
    query = "Build a website with a Python script for data import"
    prompt = _build_prompt(_Core("en"), query)
    system_text = _system_text(prompt)

    assert "For app creation" in system_text
    assert "For programming" in system_text
    selected = select_tools_for_query(get_tools_schema(), query)
    selected_names = {
        (tool.get("function") or {}).get("name")
        for tool in selected or []
    }
    assert {"appgen_generate", "code_agent"}.issubset(selected_names)
    assert "studio_generate_image" not in selected_names


def test_informational_product_question_gets_no_task_specific_guidance() -> None:
    prompt = _build_prompt(_Core("en"), "What is Studio?")

    system_text = _system_text(prompt)
    assert "What is Studio?" not in system_text
    assert "For creative work" not in system_text
    assert "For app creation" not in system_text
    assert "For programming" not in system_text


def test_unverified_scope_gets_task_guidance_without_owner_identity() -> None:
    prompt = _build_prompt(
        _Core("en"),
        "Fix this bug in my code",
        scope=SimpleNamespace(tier="unverified", can_read_long_term=False, profile="guest"),
        scoped_mgr=_ScopedMemory(),
        is_default_owner=False,
    )

    system_text = _system_text(prompt)
    assert "For programming" not in system_text
    assert "restricted set of tools" in system_text
    assert "unverified" in system_text
    assert "OWNER_NAME_SHOULD_NOT_LEAK" not in system_text


@pytest.mark.parametrize(
    ("language", "restricted_text"),
    [("en", "restricted set of tools"), ("ru", "ограниченные инструменты")],
)
def test_unverified_scope_guidance_is_localized(language: str, restricted_text: str) -> None:
    prompt = _build_prompt(
        _Core(language),
        "Generate an image of a cat",
        scope=SimpleNamespace(tier="unverified", can_read_long_term=False, profile="guest"),
        scoped_mgr=_ScopedMemory(),
        is_default_owner=False,
    )
    assert restricted_text in _system_text(prompt)


@pytest.mark.parametrize(
    ("query", "language", "scope_tier", "expected"),
    [
        ("Create a mobile app for budgeting", "en", "owner", "after system approval"),
        ("Generate an image of a cat", "en", "owner", "resource-heavy generation"),
        ("Проверь этот Python-код", "ru", "owner", "обязательного подтверждения"),
        ("Create a mobile app", "ru", "unverified", "ограниченные инструменты"),
    ],
)
def test_task_guidance_survives_context_compression(
    query: str,
    language: str,
    scope_tier: str,
    expected: str,
) -> None:
    core = _Core(language)
    core._config["brains"]["local"].update({"num_ctx": 1024, "num_predict": 1024})
    core._context_compressor = ContextCompressor()
    scope = (
        SimpleNamespace(tier=scope_tier, can_read_long_term=False, profile="guest")
        if scope_tier == "unverified"
        else None
    )
    scoped_mgr = _ScopedMemory() if scope is not None else None

    prompt = _build_prompt(
        core,
        query,
        scope=scope,
        scoped_mgr=scoped_mgr,
        is_default_owner=scope is None,
    )

    guidance_blocks = [
        str(message.get("content", ""))
        for message in prompt.messages
        if message.get("role") == "system" and expected in str(message.get("content", ""))
    ]
    assert guidance_blocks


def test_compound_task_guidance_blocks_survive_context_compression() -> None:
    core = _Core("en")
    core._config["brains"]["local"].update({"num_ctx": 1024, "num_predict": 1024})
    core._context_compressor = ContextCompressor()

    prompt = _build_prompt(core, "Build a bakery website with a custom logo")

    guidance_blocks = [
        str(message.get("content", ""))
        for message in prompt.messages
        if message.get("role") == "system"
    ]
    assert any("For app creation" in block for block in guidance_blocks)
    assert any("For creative work" in block for block in guidance_blocks)


class _RecordingRouter:
    routes = None

    def __init__(self) -> None:
        self.call: dict = {}

    def chat(self, messages, tools=None, task_profile=None, **kwargs):
        self.call = {
            "messages": messages,
            "tools": tools,
            "task_profile": task_profile,
            **kwargs,
        }
        return "Test answer", [], "test-provider"

    def info(self) -> dict[str, str]:
        return {"chat_model": "test-model"}


@pytest.mark.parametrize(
    ("query", "language", "expected_profile", "expected_guidance", "required_tools", "forbidden_tools", "scope_tier", "is_default_owner"),
    [
        (
            "Create a mobile app for budgeting", "en", "appgen", "For app creation",
            {"appgen_generate"}, {"studio_generate_image", "code_agent"}, "owner", True,
        ),
        (
            "Generate an image of a cat", "en", "studio", "For creative work",
            {"studio_generate_image"}, {"appgen_generate", "code_agent"}, "owner", True,
        ),
        (
            "Build a bakery website with a custom logo", "en", "appgen", "For app creation",
            {"appgen_generate", "studio_generate_image"}, {"code_agent"}, "owner", True,
        ),
        (
            "Build a website with a Python script for data import", "en", "appgen", "For app creation",
            {"appgen_generate", "code_agent"}, {"studio_generate_image"}, "owner", True,
        ),
        (
            "Проверь этот Python-код", "ru", "code", "Для программирования",
            {"code_agent", "sandbox_python"}, {"appgen_generate", "studio_generate_image"}, "owner", True,
        ),
        (
            "What is Studio?", "en", "chat", None,
            set(), {"appgen_generate", "studio_generate_image", "code_agent"}, "owner", True,
        ),
        (
            "Generate an image of a cat", "en", "studio", "restricted set of tools",
            set(), {"appgen_generate", "studio_generate_image", "studio_video"}, "unverified", False,
        ),
        (
            "Create a mobile app for budgeting", "en", "appgen", "restricted set of tools",
            set(), {"appgen_generate", "studio_generate_image", "code_agent"}, "verified", False,
        ),
    ],
)
def test_runtime_passes_prompt_profile_and_real_selected_tools(
    monkeypatch: pytest.MonkeyPatch,
    query: str,
    language: str,
    expected_profile: str,
    expected_guidance: str | None,
    required_tools: set[str],
    forbidden_tools: set[str],
    scope_tier: str,
    is_default_owner: bool,
) -> None:
    from noah import core_chat_runtime

    core = _Core(language)
    router = _RecordingRouter()
    core._config["helix"] = {"trace_enabled": False}
    core._router = router
    core._tools_schema = get_tools_schema()
    core._select_tools_for_query = select_tools_for_query
    core._detect_task_profile = detect_task_profile
    core._bus = None
    core._chat_cancel_event = None
    core._journal_file = ""

    scope = (
        SimpleNamespace(
            tier=scope_tier,
            can_read_long_term=scope_tier == "verified",
            profile="guest",
        )
        if scope_tier != "owner"
        else None
    )
    scoped_mgr = _ScopedMemory() if scope is not None else None
    prompt = _build_prompt(
        core,
        query,
        scope=scope,
        scoped_mgr=scoped_mgr,
        is_default_owner=is_default_owner,
    )
    monkeypatch.setattr(
        core_chat_runtime,
        "prepare_chat_turn",
        lambda _self, messages, *_args, **_kwargs: ChatPreparation(
            messages=messages,
            query_user=query.lower(),
            want_lang=language,
            cache_key="",
        ),
    )
    monkeypatch.setattr(
        core_chat_runtime,
        "run_tool_rounds",
        lambda _self, _messages, _tools, text, calls, **_kwargs: SimpleNamespace(
            cancelled_response=None,
            text_response=text,
            tool_calls=calls,
        ),
    )
    monkeypatch.setattr(
        core_chat_runtime,
        "repair_chat_response",
        lambda text, *_args, **_kwargs: text,
    )

    result = run_chat_turn(
        core,
        prompt.messages,
        scope_profile="default" if is_default_owner else "guest",
        scope_tier=scope_tier,
        quick_reply=lambda *_args, **_kwargs: None,
        needs_russian_retry=lambda *_args, **_kwargs: False,
        user_asked_cjk=lambda *_args, **_kwargs: False,
        cjk_regex=re.compile(r"(?!)"),
        app_data_dir=lambda: ".",
        journal_log=lambda *_args, **_kwargs: None,
        hashlib_module=hashlib,
        time_module=time,
    )

    assert result["content"] == "Test answer"
    assert router.call["task_profile"] == expected_profile
    system = "\n".join(
        str(item.get("content", ""))
        for item in router.call["messages"]
        if item.get("role") == "system"
    )
    if expected_guidance:
        assert expected_guidance in system
        if "logo" in query.lower():
            assert "For creative work" in system
        if "python" in query.lower() and expected_profile == "appgen":
            assert "For programming" in system
    else:
        assert all(
            instruction not in system
            for instruction in ("For app creation", "For creative work", "For programming")
        )
    names = {
        (tool.get("function") or {}).get("name")
        for tool in router.call["tools"]
    }
    assert required_tools.issubset(names)
    assert forbidden_tools.isdisjoint(names)
    if scope_tier == "unverified":
        assert "unverified" in system
        assert names.issubset({"web_search", "get_weather", "list_skills"})
    elif scope_tier == "verified":
        assert names.issubset({"web_search", "get_weather", "list_skills", "job_search"})

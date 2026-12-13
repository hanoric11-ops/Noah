"""Tests for chat response-language repair and guard behavior."""
from __future__ import annotations


def test_repair_chat_response_retries_with_original_chat_options():
    from noah.core_chat_language import CJK_RE, repair_chat_response

    calls = []
    deltas = []
    chat_kwargs = {"task_profile": "chat", "temperature": 0.2}

    def _chat(**kwargs):
        calls.append(kwargs)
        return ("Сегодня солнечно.", [])

    result = repair_chat_response(
        "The weather is sunny today.",
        "какая погода?",
        "ru",
        router_chat=_chat,
        chat_kwargs=chat_kwargs,
        on_delta=deltas.append,
        cancel_event=None,
        needs_russian_retry_fn=lambda *_args: True,
        user_asked_cjk_fn=lambda _text: False,
        cjk_regex=CJK_RE,
    )

    assert result == "Сегодня солнечно."
    assert deltas == [None]
    assert len(calls) == 1
    assert calls[0]["tools"] is None
    assert calls[0]["role"] == "main"
    assert calls[0]["on_delta"] == deltas.append
    assert calls[0]["task_profile"] == "chat"
    assert calls[0]["temperature"] == 0.2
    assert calls[0]["messages"][1]["content"] == (
        "Вопрос пользователя: какая погода?\n\n"
        "Черновик ответа: The weather is sunny today."
    )


def test_repair_chat_response_keeps_the_full_query_and_long_draft():
    from noah.core_chat_language import CJK_RE, repair_chat_response

    query = "вопрос " * 80
    draft = "draft " * 400
    calls = []

    result = repair_chat_response(
        draft,
        query,
        "ru",
        router_chat=lambda **kwargs: calls.append(kwargs) or ("Исправлено полностью.", []),
        chat_kwargs={},
        on_delta=lambda _chunk: None,
        cancel_event=None,
        needs_russian_retry_fn=lambda *_args: True,
        user_asked_cjk_fn=lambda _text: False,
        cjk_regex=CJK_RE,
    )

    assert result == "Исправлено полностью."
    assert calls[0]["messages"][1]["content"] == (
        f"Вопрос пользователя: {query}\n\nЧерновик ответа: {draft}"
    )


def test_repair_chat_response_cleans_unrequested_cjk_and_respects_language():
    from noah.core_chat_language import CJK_RE, repair_chat_response

    common = {
        "router_chat": lambda **_kwargs: None,
        "chat_kwargs": {},
        "on_delta": lambda _chunk: None,
        "cancel_event": None,
        "needs_russian_retry_fn": lambda *_args: False,
        "cjk_regex": CJK_RE,
    }

    assert repair_chat_response(
        "今日天气很好",
        "расскажи погоду",
        "ru",
        user_asked_cjk_fn=lambda _text: False,
        **common,
    ) == "Готов помочь — уточните запрос по-русски."
    assert repair_chat_response(
        "你好",
        "переведи на китайский",
        "ru",
        user_asked_cjk_fn=lambda _text: True,
        **common,
    ) == "你好"
    assert repair_chat_response(
        "你好",
        "hello",
        "zh",
        user_asked_cjk_fn=lambda _text: False,
        **common,
    ) == "你好"


def test_repair_chat_response_keeps_original_when_retry_fails_or_is_cancelled():
    from threading import Event

    from noah.core_chat_language import CJK_RE, repair_chat_response

    original = "This answer is in English."
    calls = []
    event = Event()
    event.set()

    def _chat_fails(**_kwargs):
        calls.append("called")
        raise RuntimeError("retry unavailable")

    assert repair_chat_response(
        original,
        "что произошло?",
        "ru",
        router_chat=_chat_fails,
        chat_kwargs={},
        on_delta=lambda _chunk: None,
        cancel_event=None,
        needs_russian_retry_fn=lambda *_args: True,
        user_asked_cjk_fn=lambda _text: False,
        cjk_regex=CJK_RE,
    ) == original
    assert repair_chat_response(
        original,
        "что произошло?",
        "ru",
        router_chat=_chat_fails,
        chat_kwargs={},
        on_delta=lambda _chunk: None,
        cancel_event=event,
        needs_russian_retry_fn=lambda *_args: True,
        user_asked_cjk_fn=lambda _text: False,
        cjk_regex=CJK_RE,
    ) == original
    assert calls == ["called"]

"""Tests for user-facing recovery after a model-backed chat error."""
from __future__ import annotations


def test_chat_error_response_logs_and_shows_no_brain_recovery_hint():
    from noah.core_chat_errors import build_chat_error_response

    logged = []
    response = build_chat_error_response(
        RuntimeError("ни один мозг доступен"),
        config={},
        journal_file="journal.log",
        journal_log=lambda *args, **kwargs: logged.append((args, kwargs)),
    )

    assert response["ok"] is False
    assert "[ОШИБКА] Ошибка ядра" in response["content"]
    assert "Включите мозг в настройках" in response["content"]
    assert logged == [(
        ("ядро", "error_router_chat"),
        {
            "detail": "Ошибка ядра при обращении к мозгу: RuntimeError: ни один мозг доступен",
            "level": "e",
        },
    )]


def test_chat_error_response_uses_configured_context_limits():
    from noah.core_chat_errors import build_chat_error_response

    response = build_chat_error_response(
        RuntimeError("Контекст переполнен"),
        config={"brains": {"local": {"num_ctx": 32768, "num_predict": 2048}}},
        journal_file=None,
        journal_log=lambda *_args, **_kwargs: None,
    )

    assert "контекст (num_ctx) = 32768" in response["content"]
    assert "лимит ответа (num_predict) = 2048" in response["content"]
    assert "Контекст переполнен" in response["content"]


def test_chat_error_response_preserves_connection_and_generic_fallbacks():
    from noah.core_chat_errors import build_chat_error_response

    common = {
        "config": {},
        "journal_file": None,
        "journal_log": lambda *_args, **_kwargs: None,
    }
    connection = build_chat_error_response(
        RuntimeError("Connection refused on 127.0.0.1:11434"),
        **common,
    )
    generic = build_chat_error_response(RuntimeError("unexpected failure"), **common)

    assert "локальный мозг (Ollama) не запущен" in connection["content"]
    assert connection["ok"] is False
    assert generic == {
        "role": "assistant",
        "content": "[ОШИБКА] Ошибка ядра при обращении к мозгу: RuntimeError: unexpected failure",
        "ok": False,
    }

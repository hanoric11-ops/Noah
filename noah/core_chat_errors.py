"""User-facing error responses for failed model-backed chat turns."""
from __future__ import annotations

from collections.abc import Callable
from typing import Any


def build_chat_error_response(
    exc: Exception,
    *,
    config: Any,
    journal_file: Any,
    journal_log: Callable[..., Any],
) -> dict:
    """Preserve the chat error message and recovery hints for model failures."""
    error_msg = f"Ошибка ядра при обращении к мозгу: {type(exc).__name__}: {exc}"
    if journal_file:
        journal_log("ядро", "error_router_chat", detail=error_msg, level="e")
    # v0.29.6: хозяин должен видеть ПРИЧИНУ молчания прямо в чате.
    _s = str(exc)
    _low = _s.lower()
    hint = ""
    if "ни один мозг" in _low:
        hint = ("\n\nВключите мозг в настройках: локальный (Ollama) или "
                "облачный провайдер, затем задайте вопрос снова.")
    elif "переполнен" in _low or "context" in _low and "переполн" in _low:
        # v0.32.0: контекст переполнен — автопродолжение не удалось.
        # Показываем причину и рекомендации, чтобы пользователь
        # мог продолжить без потери процесса.
        cur_ctx = 0
        cur_pred = 0
        try:
            cur_ctx = int(config.get("brains", {}).get("local", {}).get("num_ctx", 4096))
            cur_pred = int(config.get("brains", {}).get("local", {}).get("num_predict", 16384))
        except Exception:
            pass
        hint = (
            "\n\n**Контекст переполнен** — модель физически не может "
            "принять весь диалог. Автопродолжение не удалось.\n\n"
            f"Текущие значения: контекст (num_ctx) = {cur_ctx}, "
            f"лимит ответа (num_predict) = {cur_pred}.\n\n"
            "**Что сделать, чтобы продолжить:**\n"
            "1. **Увеличьте контекст** — в Настройки → Локальный мозг → "
            "«Контекст (num_ctx)» поставьте 32768 или 65536.\n"
            "2. **Используйте «Новый диалог»** — очистит контекст, и "
            "Ной продолжит с чистого листа (старые факты остаются в "
            "долговременной памяти).\n"
            "3. **Разбейте задачу** — если пишите книгу или большой код, "
            "давайте Нойу по частям: «напиши следующую главу», "
            "«продолжи код с того места, где оборвался».\n"
            "4. **Включите сжатие контекста** — Ной автоматически "
            "суммирует старые сообщения, но при очень длинном диалоге "
            "может не хватить места — новый диалог решает это."
        )
    elif any(k in _low for k in ("connection", "refused", "отказано",
                                 "max retries", "timed out", "timeout",
                                 "11434", "failed to establish")):
        hint = ("\n\nПохоже, локальный мозг (Ollama) не запущен. "
                "Откройте программу Ollama и проверьте модель командой "
                "`ollama list` (нужна qwen3.5:9b), затем задайте вопрос снова.")
    return {"role": "assistant", "content": f"[ОШИБКА] {error_msg[:500]}{hint}", "ok": False}

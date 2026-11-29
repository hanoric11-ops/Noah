"""Адаптация мобильного ассистента под железо и привычки (v0.33.18).

Адаптация под устройство (телефон/планшет/десктоп) и привычки
пользователя на обоих платформах:

- **device_profile(user_agent)** — определяет класс устройства
  (phone / tablet / desktop) и производит адаптивную конфигурацию:
  режим ответов (краткий для телефона), быстрые действия, лимит
  длины ответа, голосовой ввод, глубина контекста памяти.
- **usage_record()** — запись привычек телефонного использования
  (действия, вопросы, время) в Разум: отчёты-размышления, которые
  учитываются в саморазвитии и контексте (общая память ПК + телефон).

Все адаптивные настройки — честные: если функция не определена
признаков — дефолт десктопа.
"""
from __future__ import annotations

import time
from collections import Counter

# Признаки телефона в User-Agent
_PHONE_HINTS = ("mobile", "iphone", "windows phone", "phone")
# Планшет: iPad, Android без слова Mobile, Kindle
_TABLET_HINTS = ("ipad", "tablet", "kindle", "silk")


def device_profile(user_agent: str = "", screen_width: int = 0) -> dict:
    """Профиль устройства и адаптивная конфигурация ассистента.

    Возвращает dict:
      device   — phone / tablet / desktop
      concise  — краткий режим ответов (для телефона)
      max_chars — лимит длины ответа
      voice    — доступность голосового ввода (клиентский Web Speech API)
      quick    — быстрые действия (один тап)
      context  — глубина контекста диалога
    """
    ua = str(user_agent or "").lower()
    width = int(screen_width or 0)

    # планшет: явные признаки (ipad/kindle/android без mobile)
    if any(h in ua for h in _TABLET_HINTS):
        device = "tablet"
    elif "android" in ua and "mobile" not in ua:
        device = "tablet"
    # телефон: явные признаки
    elif any(h in ua for h in _PHONE_HINTS):
        device = "phone"
    # без признаков — по ширине экрана (десктоп обычно широкий)
    elif width and width >= 768:
        device = "desktop"
    elif width and width < 768:
        device = "phone"
    else:
        device = "desktop"

    if device == "phone":
        return {"device": device, "concise": True, "max_chars": 900,
                "voice": True, "context": 8,
                "quick": ["напомнить", "погода", "поиск", "действия", "моя память"]}
    if device == "tablet":
        return {"device": device, "concise": False, "max_chars": 1600,
                "voice": True, "context": 12,
                "quick": ["напомнить", "погода", "поиск", "действия", "моя память"]}
    return {"device": device, "concise": False, "max_chars": 4000,
            "voice": False, "context": 16,
            "quick": ["напомнить", "погода", "поиск", "действия", "моя память"]}


class UsageTracker:
    """Сбор привычек телефонного использования → общая память (Разум).

    Собирает события (действие, вопрос, быстрая команда) и разово
    записывает размышление-отчёт в Разум — привычки видны и на ПК
    и на телефоне, и учитываются в саморазвитии.
    """

    def __init__(self, mind):
        self._mind = mind
        self._events: list[dict] = []
        self._lock = __import__("threading").Lock()
        self._flushed_at = 0.0

    def record(self, kind: str, detail: str = "", source: str = "mobile") -> None:
        """Записать одно использование (действие/вопрос/команда)."""
        with self._lock:
            self._events.append({
                "kind": str(kind or ""), "detail": str(detail or "")[:120],
                "source": str(source or "mobile"), "ts": time.time(),
            })

    def _flush_if_due(self, force: bool = False) -> dict:
        """Разово сбросить агрегированные привычки в Разум."""
        with self._lock:
            if not self._events:
                return {}
            events = self._events
            self._events = []
        now = time.time()
        if not force and (now - self._flushed_at) < 300:
            # временно вернули — до 5 минут держим в буфере
            self._events = self._events + events
            return {}
        self._flushed_at = now

        kinds = Counter(e["kind"] for e in events)
        details = Counter(e["detail"] for e in events if e["detail"])
        total = len(events)
        lines = [f"Мобильное использование ({total} событий):"]
        if kinds:
            lines.append(" типы: " + ", ".join(f"{k}×{v}" for k, v in kinds.most_common(5)))
        if details:
            lines.append(" часто: " + ", ".join(f"«{d}»×{c}" for d, c in details.most_common(3)))
        report = " ".join(lines)

        # записываем размышление-отчёт в общую память (видно и на ПК)
        try:
            if self._mind is not None:
                self._mind.knowledge.add_reflection(
                    kind="mobile_usage", title="Мобильное использование",
                    body=report[:2000])
                # и факт о привычках (для контекста)
                self._mind.knowledge.remember(
                    f"Привычки на телефоне: {report}", topic="мобильные привычки",
                    kind="привычка", importance=2, source="самосовершенствование")
        except Exception:
            pass
        return {"ok": True, "total": total, "report": report}

    def stats(self) -> dict:
        with self._lock:
            return {"buffered": len(self._events)}

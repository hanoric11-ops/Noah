"""Стоп-слова и извлечение семантических триплетов (чистые текстовые утилиты).

Вынесено из ``noah.mind.knowledge``: ``noah.mind.memory`` использует
``extract_knowledge_triplets`` при консолидации, а knowledge зависит от
memory — прямой импорт замыкал цикл. Модуль ничего не импортирует из
``noah.mind``, поэтому остаётся листом в графе импортов.
"""
from __future__ import annotations

import re

_STOP = {
    "что", "как", "где", "кто", "это", "или", "для", "при", "про", "без",
    "над", "под", "меня", "мне", "мой", "моя", "моё", "мои", "ваш", "его",
    "просто", "привет", "пока", "да", "нет", "очень", "тут", "там", "если",
    "the", "and", "for", "with", "that", "this", "what", "how",
}

# Паттерны извлечения фактов и связей (src, relation, dst)
_TRIPLET_PATTERNS: tuple[tuple[re.Pattern[str], str, str], ...] = (
    (re.compile(r"(?:меня\s+зовут|моё\s+имя|мое\s+имя)\s+([А-ЯЁA-Z][а-яёa-zA-Z0-9_-]{1,30})", re.IGNORECASE),
     "Пользователь", "зовут"),
    (re.compile(r"(?:я\s+живу\s+в|мой\s+город(?:\s*[—:-])?)\s+([А-ЯЁA-Z][а-яёa-zA-Z0-9\s-]{2,35})", re.IGNORECASE),
     "Пользователь", "живёт_в"),
    (re.compile(r"(?:я\s+ищу\s+работу|ищу\s+позицию|целевая\s+роль|хочу\s+работать)\s+(?:как\s+|на\s+позицию\s+)?([а-яёa-zA-Z0-9+#./\s-]{2,60})", re.IGNORECASE),
     "Пользователь", "ищет_работу"),
    (re.compile(r"(?:я\s+работаю|моя\s+профессия|я\s+по\s+специальности)\s+([а-яёa-zA-Z0-9+#./\s-]{2,50})", re.IGNORECASE),
     "Пользователь", "работает"),
    (re.compile(r"(?:я\s+люблю|мне\s+нравится|я\s+предпочитаю)\s+([а-яёa-zA-Z0-9\s,.-]{2,60})", re.IGNORECASE),
     "Пользователь", "предпочитает"),
    (re.compile(r"(?:моя\s+привычка|у\s+меня\s+(?:есть\s+)?привычка|я\s+привык(?:ла)?|я\s+обычно|я\s+всегда|по\s+утрам\s+я|по\s+вечерам\s+я|каждый\s+день\s+я)\s*(?:—|-|:|это)?\s*([а-яёa-zA-Z0-9\s,.:-]{3,75})", re.IGNORECASE),
     "Пользователь", "привычка"),
    (re.compile(r"(?:я\s+знаю|я\s+использую|владею|изучаю)\s+([а-яёa-zA-Z0-9+#.,/\s-]{2,60})", re.IGNORECASE),
     "Пользователь", "использует"),
)

_ENTITY_LINK_RE = re.compile(
    r"([А-ЯЁA-Z][а-яёa-zA-Z0-9_.-]{1,40})\s+"
    r"(использует|работает\s+на|содержит|управляет|связан\s+с|зависит\s+от|включает|uses|runs\s+on|depends\s+on)\s+"
    r"([А-ЯЁA-Zа-яёa-z0-9_.-]{2,45})",
    re.IGNORECASE,
)


def extract_knowledge_triplets(text: str) -> list[tuple[str, str, str]]:
    """Извлечь семантические триплеты (src, relation, dst) из текста."""
    triplets: list[tuple[str, str, str]] = []
    seen: set[tuple[str, str, str]] = set()
    clean = str(text or "").strip()
    if not clean:
        return triplets

    for sent in re.split(r"[.!?\n;]+", clean):
        s = sent.strip()
        if len(s) < 4:
            continue
        for pat, src, rel in _TRIPLET_PATTERNS:
            m = pat.search(s)
            if m:
                dst = m.group(1).strip(" .,:;\"'«»")[:60]
                if dst and dst.lower() not in _STOP:
                    key = (src, rel, dst)
                    if key not in seen:
                        seen.add(key)
                        triplets.append(key)
        for m in _ENTITY_LINK_RE.finditer(s):
            src = m.group(1).strip(" .,:;\"'«»")[:50]
            rel = re.sub(r"\s+", "_", m.group(2).strip().lower())[:40]
            dst = m.group(3).strip(" .,:;\"'«»")[:50]
            if src and dst and src.lower() != dst.lower():
                key = (src, rel, dst)
                if key not in seen:
                    seen.add(key)
                    triplets.append(key)
    return triplets

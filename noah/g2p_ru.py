"""Встроенный русскоязычный G2P для Kokoro — без внешних зависимостей.

Заменяет скачиваемый с HF ru_g2p.py, который требовал ruaccent + phonemizer
(espeak-ng как системную зависимость) + misaki + espeak-data — слишком
тяжёлая цепочка для Windows.

Правила: текст → IPA в vocab Kokoro (114 символов). Без ruaccent — ударения
не расставляются явно, но Kokoro восстанавливает просодику из вектора стиля.
Согласные определяют мягкость по следующей букве, ё всегда ударный.
"""

import json
import re
from pathlib import Path

# ── Символы pause / punct в vocab Kokoro ──────────────────────────────
_PUNCT = {
    ".": ".", ",": ",", "!": "!", "?": "?", ";": ";", ":": ":",
    "—": "—", "…": "…", "«": "“", "»": "”",
    "\"": "\"", "'": "'", "(": "(", ")": ")",
}

# ── Алфавит: буква → список возможных IPA (зависит от мягкости) ───────
# index 0 = жёсткий, index 1 = мягкий
_CONSONANTS = {
    "б": ["b", "bʲ"],
    "в": ["v", "vʲ"],
    "г": ["ɡ", "ɟ"],
    "д": ["d", "ɟ"],
    "ж": ["ʒ", "ʒ"],
    "з": ["z", "ɕ"],
    "к": ["k", "c"],
    "л": ["l", "ʎ"],
    "м": ["m", "mʲ"],
    "н": ["n", "ɲ"],
    "п": ["p", "pʲ"],
    "р": ["ɾ", "ɾ"],
    "с": ["s", "ɕ"],
    "т": ["t", "ʈ"],
    "ф": ["f", "fʲ"],
    "х": ["x", "χ"],
    "ц": ["ʦ", "ʦ"],
}

# Согласные с фиксированной мягкостью
_ALWAYS_HARD = {"ш": "ʃ", "щ": "ɕː", "ж": "ʒ", "р": "ɾ", "ц": "ʦ"}
_ALWAYS_SOFT = {"ч": "ʧ", "щ": "ɕː"}

# Ъзuals: полная форма (ударная) и Reduced (неударная)
_VOWELS_STRESSED = {
    "а": "ɑ", "о": "ɔ", "у": "u", "э": "e",
    "и": "i", "е": "e", "я": "a", "ё": "o", "ю": "u",
}
_VOWELS_UNSTRESSED = {
    "а": "ə", "о": "ə", "у": "ə", "э": "ə",
    "и": "ɪ", "е": "ɪ", "я": "ɪ", "ю": "ə", "ы": "ɨ",
}

# Буквы, считающиеся «мягкими» (после них согласные мягкие)
_SOFT_VOWELS = set("еёюия")
_HARD_VOWELS = set("аоуыэ")

# ё всегда ударная
_STRESSED_FIXED = {"ё", "Ё"}


class RuG2P:
    """Текст → (IPA-строка в vocab Kokoro, множество неизвестных символов)."""

    def __init__(self, vocab_path: str | Path | None = None):
        self.vocab: set[str] | None = None
        if vocab_path:
            cfg = json.loads(Path(vocab_path).read_text(encoding="utf-8"))
            self.vocab = set(cfg.get("vocab", {}).keys())

    # ── Основной вход ───────────────────────────────────────────────
    def phonemize(self, text: str) -> tuple[str, set]:
        text = text.lower()
        # Удаляем diacritics (комбинируемые акценты) — у нас нет ruaccent
        text = _strip_diacritics(text)

        # Разбиваем на токен: буквы + пунктуация
        tokens = _tokenize(text)

        ipa_parts: list[str] = []
        for tok in tokens:
            if tok in _PUNCT:
                ipa_parts.append(_PUNCT[tok])
                continue
            if tok == " ":
                ipa_parts.append(" ")
                continue
            # Преобразуем слово
            ipa_parts.append(self._word_to_ipa(tok))

        ipa = "".join(ipa_parts)
        oov = {c for c in ipa if self.vocab and c not in self.vocab and c != " "}
        return ipa, oov

    # ── Слово → IPA ────────────────────────────────────────────────
    def _word_to_ipa(self, word: str) -> str:
        if not word:
            return ""

        chars = list(word)
        n = len(chars)
        out: list[str] = []

        # Проходим по буквам, учитывая мягкость по следующей букве
        for i, ch in enumerate(chars):
            # ё → всегда o (ударная)
            if ch in _STRESSED_FIXED:
                out.append("o")
                continue

            # й → j
            if ch == "й":
                out.append("j")
                continue

            # ь → мягкость предыдущей согласной (уже обработана в контексте)
            if ch == "ь":
                continue

            # ъ → жёсткость предыдущей согласной
            if ch == "ъ":
                continue

            # Согласные
            if ch in _CONSONANTS:
                # Определяем мягкость: мягкая если следующая буква — мягкий гласный или ь
                soft = self._is_soft_context(chars, i)
                ipa = _CONSONANTS[ch][1] if soft else _CONSONANTS[ch][0]
                out.append(ipa)
                continue

            # ы → ɨ
            if ch == "ы":
                out.append("ɨ")
                continue

            # Гласные — simplified: используем полную форму (без ударений)
            # Kokoro восстановит просодику из вектора стиля
            if ch in _VOWELS_STRESSED:
                out.append(_VOWELS_STRESSED[ch])
                continue

            # Неизвестная буква — пропускаем
            continue

        return "".join(out)

    @staticmethod
    def _is_soft_context(chars: list[str], i: int) -> bool:
        """Определяет, должна ли согласная быть мягкой."""
        # Следующая буква
        if i + 1 < len(chars):
            nxt = chars[i + 1]
            if nxt in _SOFT_VOWELS:
                return True
            if nxt == "ь":
                return True
            if nxt in _HARD_VOWELS:
                return False
        return False

    # Совместимость с HF ru_g2p
    __call__ = phonemize

    def accentuate(self, text: str) -> str:
        """Пустой метод — без ruaccent не можем ставить ударения."""
        return text

    def phonemize_accented(self, accent_text: str) -> tuple[str, set]:
        """Пустой метод — без ruaccent."""
        return self.phonemize(accent_text)


# ── Вспомогательные функции ─────────────────────────────────────────

def _strip_diacritics(text: str) -> str:
    """Удаляет комбинируемые символы акцента (U+0301 и подобные)."""
    import unicodedata
    return "".join(c for c in unicodedata.normalize("NFD", text) if not unicodedata.combining(c))


def _tokenize(text: str) -> list[str]:
    """Разбивает текст на токены: буквы, пробелы, пунктуация."""
    tokens: list[str] = []
    buf: list[str] = []
    for ch in text:
        if ch.isalpha() or ch in "ёйьъЫ":
            buf.append(ch)
        elif ch == " ":
            if buf:
                tokens.append("".join(buf))
                buf = []
            tokens.append(" ")
        else:
            if buf:
                tokens.append("".join(buf))
                buf = []
            tokens.append(ch)
    if buf:
        tokens.append("".join(buf))
    return tokens

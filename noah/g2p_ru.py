"""Встроенный русскоязычный G2P (текст → IPA) — без внешних зависимостей.

v0.36.4: работает с единственным ртом Ной — Blue TTS v3 (text_is_phonemes).
Раньше обслуживал Kokoro; G2P и словарь символов IPA остались те же.

v0.30.7: замена скачиваемого ru_g2p.py (требовал ruaccent + phonemizer
+ espeak-ng + misaki). Без внешних пакетов.

Правила русской фонетики:
- Редукция гласных (akanye): неударные а/о → ə (полная) / ɐ (предоторичная)
- Ударные гласные — полная форма
- Согласные: мягкость по следующей букве
- ё всегда ударная
- ы → ɨ (не сливается с и)
- Шипящие: ш→ʃ, щ→ɕː, ж→ʒ, ч→ʧ, ц→ʦ

v0.30.8: знак ударения «+» (ставит noah/accents.py и словарь
voice.accents из config.json) теперь РЕАЛЬНО работает: «догов+ор»
читается с ударением на «о», как задумано. Раньше G2P молча выбрасывал
«+» и пользовательские ударения не действовали.
"""

import json
import unicodedata
from pathlib import Path

# ── Символы pause / punct в словаре синтезатора ───────────────────────
_PUNCT = {
    ".": ".", ",": ",", "!": "!", "?": "?", ";": ";", ":": ":",
    "—": "—", "…": "…", "«": "“", "»": "”",
    '"': '"', "'": "'", "(": "(", ")": ")",
}

# ── Согласные: [жёсткий IPA, мягкий IPA] ──────────────────────────────
# ВАЖНО: мягкий звук з = zʲ, с = sʲ. Не ɕ — это звук «щ» (только для щ).
_CONSONANTS = {
    "б": ("b", "bʲ"),
    "в": ("v", "vʲ"),
    "г": ("ɡ", "ɟ"),
    "д": ("d", "ɟ"),
    "ж": ("ʒ", "ʒʲ"),
    "з": ("z", "zʲ"),
    "к": ("k", "c"),
    "л": ("l", "ʎ"),
    "м": ("m", "mʲ"),
    "н": ("n", "ɲ"),
    "п": ("p", "pʲ"),
    "р": ("ɾ", "ɾʲ"),
    "с": ("s", "sʲ"),
    "т": ("t", "ʈ"),
    "ф": ("f", "fʲ"),
    "х": ("x", "χ"),
    "ц": ("ʦ", "ʦʲ"),
    "ш": ("ʃ", "ʃ"),
    "щ": ("ɕː", "ɕː"),
    "ч": ("ʧ", "ʧ"),
    "дж": ("ʤ", "ʤ"),
}

# Буквы мягкости
_SOFT_VOWELS = set("еёюия")
_HARD_VOWELS = set("аоуыэ")

# Ударные гласные → IPA
_VOWEL_STRESSED = {
    "а": "ɑ", "о": "ɔ", "у": "u", "э": "e",
    "и": "i", "е": "e", "я": "a", "ё": "o",
    "ю": "u", "ы": "ɨ",
}

# Неударные гласные → IPA (редукция)
# а/о → ə (полная редукция), но предоторичная → ɐ
_VOWEL_UNSTRESSED = {
    "а": "ə", "о": "ə", "у": "ə", "э": "ə",
    "и": "ɪ", "е": "ɪ", "я": "ɪ", "ю": "ə",
    "ы": "ɨ",
}

# Ударные гласные в начале слова (предоторичные) → ɐ
_VOWEL_PRETONIC = {
    "а": "ɐ", "о": "ɐ",
}


class RuG2P:
    """Текст → (IPA-строка в словаре синтезатора, множество неизвестных)."""

    def __init__(self, vocab_path: str | Path | None = None):
        self.vocab: set[str] | None = None
        if vocab_path:
            cfg = json.loads(Path(vocab_path).read_text(encoding="utf-8"))
            if isinstance(cfg, dict):
                raw_v = cfg.get("char_to_id") or cfg.get("vocab") or cfg.get("char_map") or {}
                if isinstance(raw_v, dict):
                    self.vocab = set(raw_v.keys())

    def phonemize(self, text: str) -> tuple[str, set]:
        text = text.lower()
        text = _strip_diacritics(text)

        # Разбиваем на слова и пунктуацию
        tokens = _tokenize(text)

        # v0.30.8: знак «+» перед гласной = ударение (apply_accents и
        # словарь voice.accents). Токенизатор разрезает слово знаком «+»
        # («догов+ор» → «догов», «+», «ор»), поэтому склеиваем куски в одно
        # слово и запоминаем позицию ударной гласной внутри него.
        ipa_parts: list[str] = []
        buf = ""
        stress_pos: int | None = None

        def _flush() -> None:
            nonlocal buf, stress_pos
            if buf:
                ipa_parts.append(self._word_to_ipa(buf, stress_pos))
            buf, stress_pos = "", None

        for tok in tokens:
            if tok == "+":
                if stress_pos is None:
                    stress_pos = len(buf)
                continue
            if tok == " ":
                _flush()
                ipa_parts.append(" ")
                continue
            if tok in _PUNCT:
                _flush()
                ipa_parts.append(_PUNCT[tok])
                continue
            buf += tok
        _flush()

        ipa = "".join(ipa_parts)
        oov = {c for c in ipa if self.vocab and c not in self.vocab and c != " "}
        return ipa, oov

    def _word_to_ipa(self, word: str, forced_stress: int | None = None) -> str:
        if not word:
            return ""

        chars = list(word)
        n = len(chars)
        out: list[str] = []

        # Шаг 1: определить ударную гласную.
        # v0.30.8: если в слове был «+» — ударная гласная стоит на позиции
        # forced_stress; если там вдруг не гласная — обычная эвристика.
        if forced_stress is not None and 0 <= forced_stress < n \
                and (chars[forced_stress] in _VOWEL_STRESSED
                     or chars[forced_stress] in _STRESSED_FIXED):
            stress_idx = forced_stress
        else:
            stress_idx = self._guess_stress(chars)

        # Шаг 2: пройти по буквам
        for i, ch in enumerate(chars):
            if ch in _STRESSED_FIXED:
                out.append("o")  # ё всегда ударная
                continue

            if ch == "й":
                out.append("j")
                continue

            if ch == "ь":
                # Мягкость предыдущей согласной уже обработана в контексте
                continue

            if ch == "ъ":
                continue

            # Двухбуквенная «дж»
            if ch == "д" and i + 1 < n and chars[i + 1] == "ж":
                soft = self._is_soft(chars, i)
                out.append(_CONSONANTS["дж"][1] if soft else _CONSONANTS["дж"][0])
                i += 1  # skip ж
                continue

            # Согласные
            if ch in _CONSONANTS:
                soft = self._is_soft(chars, i)
                ipa = _CONSONANTS[ch][1] if soft else _CONSONANTS[ch][0]
                out.append(ipa)
                continue

            # Гласные
            if ch in _VOWEL_STRESSED:
                if stress_idx is not None and i == stress_idx:
                    # Ударная гласная — ставим stress mark ˈ перед ней
                    # ˈ (vocab 156) — знак ударения в словаре синтезатора
                    out.append("ˈ")
                    out.append(_VOWEL_STRESSED[ch])
                elif i == 0:
                    # Преддоторичная позиция в начале слова
                    out.append(_VOWEL_PRETONIC.get(ch, _VOWEL_UNSTRESSED.get(ch, "ə")))
                else:
                    out.append(_VOWEL_UNSTRESSED.get(ch, "ə"))
                continue

            # Неизвестная буква
            continue

        return "".join(out)

    @staticmethod
    def _guess_stress(chars: list[str]) -> int | None:
        """Heuristic ударения: распределённый выбор, ближе к реальному.

        Без ruaccent точное ударение невозможно, но "последняя гласная"
        часто бывает неверной. Используем смешанную стратегию:
        - Для 1 гласной: эта гласная.
        - Для 2 гласных: первая (предоторичная) — статистика: ударение
          в двуслоговых словах чаще на первом слоге.
        - Для 3+ гласных: предпоследняя гласная (index n-2).
        - ё всегда на месте (обрабатывается в _STRESSED_FIXED).
        """
        vowels = [(i, c) for i, c in enumerate(chars)
                  if c in _VOWEL_STRESSED or c in _STRESSED_FIXED]
        if not vowels:
            return None
        n = len(vowels)
        if n <= 1:
            return vowels[0][0]
        if n == 2:
            return vowels[0][0]
        return vowels[-2][0]

    @staticmethod
    def _is_soft(chars: list[str], i: int) -> bool:
        """Определяет мягкость согласной по следующей букве."""
        if i + 1 < len(chars):
            nxt = chars[i + 1]
            if nxt in _SOFT_VOWELS:
                return True
            if nxt == "ь":
                return True
            if nxt in _HARD_VOWELS:
                return False
        return False

    __call__ = phonemize

    def accentuate(self, text: str) -> str:
        return text

    def phonemize_accented(self, accent_text: str) -> tuple[str, set]:
        return self.phonemize(accent_text)


_STRESSED_FIXED = {"ё"}


def _strip_diacritics(text: str) -> str:
    return "".join(
        c for c in unicodedata.normalize("NFD", text)
        if not unicodedata.combining(c)
    )


def _tokenize(text: str) -> list[str]:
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

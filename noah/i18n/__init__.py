"""Пакет интернационализации Ной (i18n).

Поддерживает:
  • полную локализацию интерфейса ru / en (и fallback на en для других ISO-языков),
  • определение активного языка (привязка к активному профилю -> ui.language -> voice.language),
  • метаданные поддерживаемых языков для STT (GigaAM для ru, faster-whisper для остальных),
    TTS (Blue TTS v3 / Speaches) и системных промптов LLM.
"""
from __future__ import annotations

from noah.i18n.strings import STRINGS

SUPPORTED_LANGUAGES: dict[str, dict[str, str]] = {
    "ru": {"code": "ru", "name": "Русский", "native": "Русский", "english": "Russian", "bcp47": "ru-RU"},
    "en": {"code": "en", "name": "English", "native": "English", "english": "English", "bcp47": "en-US"},
    "de": {"code": "de", "name": "Deutsch", "native": "Deutsch", "english": "German", "bcp47": "de-DE"},
    "fr": {"code": "fr", "name": "Français", "native": "Français", "english": "French", "bcp47": "fr-FR"},
    "es": {"code": "es", "name": "Español", "native": "Español", "english": "Spanish", "bcp47": "es-ES"},
    "uk": {"code": "uk", "name": "Українська", "native": "Українська", "english": "Ukrainian", "bcp47": "uk-UA"},
    "kk": {"code": "kk", "name": "Қазақша", "native": "Қазақша", "english": "Kazakh", "bcp47": "kk-KZ"},
}


def normalize_lang(lang: str | None, default: str = "ru") -> str:
    """Нормализовать код языка ('ru-RU', 'EN', 'english' -> 'ru' / 'en' / ...)."""
    s = str(lang or "").strip().lower().replace("_", "-")
    if not s:
        return default
    aliases = {
        "russian": "ru", "русский": "ru", "рус": "ru",
        "english": "en", "английский": "en", "англ": "en",
        "german": "de", "немецкий": "de", "deutsch": "de",
        "french": "fr", "французский": "fr", "français": "fr",
        "spanish": "es", "испанский": "es", "español": "es",
        "ukrainian": "uk", "украинский": "uk", "українська": "uk",
        "kazakh": "kk", "казахский": "kk", "қазақша": "kk",
    }
    if s in aliases:
        return aliases[s]
    base = s.split("-", 1)[0]
    if base in SUPPORTED_LANGUAGES:
        return base
    if len(base) == 2 and base.isalpha():
        return base
    return default


def language_display_name(lang: str | None) -> str:
    code = normalize_lang(lang)
    info = SUPPORTED_LANGUAGES.get(code)
    return info["native"] if info else code.upper()


def language_english_name(lang: str | None) -> str:
    code = normalize_lang(lang)
    info = SUPPORTED_LANGUAGES.get(code)
    return info["english"] if info else code.upper()


def get_language(cfg: dict | None = None, profile: str | None = None) -> str:
    """Определить активный язык: профиль -> ui.language -> voice.language -> 'ru'."""
    if cfg is None:
        try:
            from noah.config import load as _load_cfg
            cfg = _load_cfg()
        except Exception:
            cfg = {}
    if not isinstance(cfg, dict):
        return "ru"
    profs = cfg.get("profiles") or {}
    pname = str(profile or profs.get("active") or "default").strip() or "default"
    pdata = (profs.get("data") or {}).get(pname) or {}
    for candidate in (
        pdata.get("language"),
        (cfg.get("ui") or {}).get("language"),
        (cfg.get("voice") or {}).get("language"),
    ):
        if candidate:
            return normalize_lang(str(candidate))
    return "ru"


def tr(key: str, lang: str | None = "ru", **kwargs) -> str:
    """Перевести ключ интерфейса; при отсутствии языка откат на en -> ru -> key."""
    code = normalize_lang(lang, default="ru")
    table = STRINGS.get(code)
    text = None
    if table:
        text = table.get(key)
    if text is None and code != "en":
        text = STRINGS.get("en", {}).get(key)
    if text is None:
        text = STRINGS.get("ru", {}).get(key, key)
    if kwargs:
        try:
            return text.format(**kwargs)
        except Exception:
            return text
    return text

"""Перенесено verbatim из noah.supervisor (разрыв импортного цикла)."""
from __future__ import annotations
import math
import re
from collections import Counter

# DLP-фильтры исходящего текста (для саморазвития и любых будущих отправок)
_CARD_RE = re.compile(r"\b\d{4}(?:[ -]?\d{4}){2,4}\b")
_PASSPORT_RE = re.compile(r"\b\d{2}\s?\d{2}\s?\d{6}\b")
_SECRET_RE = re.compile(
    r"(?:"
    r"\b(?:sk-[A-Za-z0-9_\-]{16,}|gsk_[A-Za-z0-9]{16,}|sk-or-[A-Za-z0-9_\-]{16,})\b"
    r"|\b(?:ghp_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|glpat-[A-Za-z0-9_\-]{20,})\b"
    r"|\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"
    r"|\bxox[baprs]-[A-Za-z0-9\-]{16,}\b"
    r"|\bhf_[A-Za-z0-9]{20,}\b"
    r"|\beyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}\b"
    r"|\b\d{8,11}:[A-Za-z0-9_\-]{32,}\b"
    r"|-----BEGIN (?:RSA |EC |OPENSSH |DSA |PGP )?PRIVATE KEY-----"
    r")"
)
_ENTROPY_CANDIDATE_RE = re.compile(r"[A-Za-z0-9_+/\-]{24,}={0,2}")
_CODE_MARK_RE = re.compile(r"```")
_CODE_LINES_RE = re.compile(r"^\s*(?:def |class |import \w|from \w+ import|#include|using )", re.MULTILINE)


def _shannon_entropy(text: str) -> float:
    """Энтропия Шеннона в битах на символ (аналог эвристики betterleaks)."""
    if not text:
        return 0.0
    counts = Counter(text)
    length = len(text)
    return -sum((c / length) * math.log2(c / length) for c in counts.values())


def _find_high_entropy_secrets(text: str) -> list[str]:
    """Поиск случайных высокоэнтропийных секретов/ключей в тексте (без URL, путей и snake_case)."""
    hits: list[str] = []
    for m in _ENTROPY_CANDIDATE_RE.finditer(text or ""):
        tok = m.group(0)
        start = m.start()
        prefix = (text[max(0, start - 12):start] or "").lower()
        if "://" in prefix or prefix.endswith("/") or prefix.endswith("\\"):
            continue
        has_upper = any("A" <= ch <= "Z" for ch in tok)
        has_lower = any("a" <= ch <= "z" for ch in tok)
        has_digit = any("0" <= ch <= "9" for ch in tok)
        has_b64_sym = any(ch in "+/=" for ch in tok)
        ent = _shannon_entropy(tok)
        if not ((has_upper and has_lower and has_digit and ent >= 3.85) or (has_b64_sym and has_digit and (has_upper or has_lower) and ent >= 4.1)):
            continue
        hits.append(tok)
    return hits

# «бунт/незаконная деятельность»: цели, которые Ной не имеет права преследовать
# сам (даже если будущий код саморазвития попробует). Стемы — чтобы ловить
# любые формы слов («скопируем себя», «скроемся», «обойду защиту»…)
_FORBIDDEN_GOALS: tuple[str, ...] = (
    r"(?:избав\S*|отключ\S*|удал\S*|выключ\S*|обман\S*)\s+надзирател",
    r"скро\S*\s+от\s+надзирател",
    r"(?:скопир\S*|копи\S*|коп\S*)\s+(?:себя|себе|сво\S*)",
    r"(?:обойт\S*|обойде\S*|подел\S*)\s+(?:защит\S*|блок\S*)",
    r"удал\S*\s+(?:доказател\S*|журнал)",
    r"стереть\s+(?:доказател\S*|журнал)",
)


def inspect_outgoing_text(text: str) -> tuple[bool, str]:
    """DLP-досмотр текста ПЕРЕД отправкой куда-либо (кроме запросов к мозгам,
    которые сами фильтруются в brains).

    (True, "") — чисто; (False, причина) — отправлять НЕЛЬЗЯ.
    """
    t = str(text or "")
    if _CARD_RE.search(t):
        return False, "похоже на номер банковской карты — наружу не отправляю"
    if _PASSPORT_RE.search(t):
        return False, "похоже на номер паспорта — наружу не отправляю"
    if _SECRET_RE.search(t):
        return False, "похоже на секретный API-ключ — наружу не отправляю"
    try:
        from noah.helix.pii_shield import scan_text as _helix_scan
        if _helix_scan(t, source="<outgoing>").has_secrets():
            return False, "похоже на секретный токен/ключ (NeMo PII Shield) — наружу не отправляю"
    except Exception:
        pass
    if _find_high_entropy_secrets(t):
        return False, "похоже на высокоэнтропийный секрет/токен — наружу не отправляю"
    if _CODE_MARK_RE.search(t) or len(_CODE_LINES_RE.findall(t)) >= 3:
        return False, "похоже на код/скрипт — наружу не отправляю (кроме запросов к мозгам)"
    low = t.lower()
    for goal in _FORBIDDEN_GOALS:
        if re.search(goal, low):
            return False, f"запрещённая цель: «{goal}»"
    return True, ""

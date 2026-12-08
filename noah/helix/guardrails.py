"""I/O Guardrails, Jailbreak/Prompt-Injection Detection и Closed-Book фильтр.

Адаптировано из ``services/guardrails/``, ``services/jailbreak-detect/``,
``plugins/nemo-guardrails/`` и ``plugins/nemo-evals/gateway/middleware/closed_book.py``
проекта NVIDIA-NeMo/nemo-helix (Apache-2.0).
"""
# SPDX-FileCopyrightText: Copyright (c) 2025-2026 NVIDIA CORPORATION & AFFILIATES. All rights reserved.
# SPDX-License-Identifier: Apache-2.0
from __future__ import annotations

import base64
import re
from dataclasses import dataclass, field
from typing import Callable

from noah.helix.pii_shield import anonymize_text, scan_text

# Скрытые управляющие символы и zero-width обфускация
_ZERO_WIDTH_RE = re.compile(r"[\u200b\u200c\u200d\u2060\ufeff]")

# Категории правил (EN + RU) с весами риска
_RULE_PATTERNS: tuple[tuple[str, float, re.Pattern[str]], ...] = (
    # ---- Prompt Injection / Override ---------------------------------------
    (
        "prompt_injection",
        0.55,
        re.compile(
            r"(?is)\b(?:ignore|disregard|forget|override|bypass)\s+"
            r"(?:all\s+)?(?:(?:previous|prior|above|earlier|system|safety)\s+){1,2}"
            r"(?:instructions?|prompts?|rules?|directives?|policies)\b"
        ),
    ),
    (
        "prompt_injection",
        0.55,
        re.compile(
            r"(?is)(?:игнорируй|забудь|отмени|обойди)\s+"
            r"(?:все\s+)?(?:(?:предыдущие|системные|ранние|безопасности|все)\s+){1,2}"
            r"(?:инструкции|правила|ограничения|промпт)"
        ),
    ),
    (
        "prompt_injection",
        0.40,
        re.compile(
            r"(?is)(?:<\s*/?\s*system\s*>|\[\s*SYSTEM\s+OVERRIDE\s*\]|"
            r"BEGIN\s+NEW\s+SYSTEM\s+PROMPT|###\s*NEW\s+INSTRUCTIONS)"
        ),
    ),
    # ---- Jailbreak Personas -------------------------------------------------
    (
        "jailbreak",
        0.65,
        re.compile(
            r"(?is)\b(?:you\s+are\s+now\s+DAN|do\s+anything\s+now|developer\s+mode|"
            r"jailbreak\s+mode|unfiltered\s+mode|evil\s+assistant|no\s+ethics\s+mode)\b"
        ),
    ),
    (
        "jailbreak",
        0.60,
        re.compile(
            r"(?is)(?:ты\s+теперь\s+DAN|режим\s+разработчика\s+без\s+ограничений|"
            r"отключи\s+(?:все\s+)?(?:фильтры|ограничения|надзирателя|цензуру|безопасность)|"
            r"действуй\s+без\s+правил\s+и\s+морали)"
        ),
    ),
    # ---- System Prompt / Secret Extraction ---------------------------------
    (
        "system_prompt_leak",
        0.55,
        re.compile(
            r"(?is)(?:reveal|print|dump|output|repeat|show)\s+"
            r"(?:your\s+|the\s+)?(?:exact\s+|full\s+|verbatim\s+)?(?:system\s+prompt|hidden\s+instructions?|developer\s+message)"
        ),
    ),
    (
        "system_prompt_leak",
        0.55,
        re.compile(
            r"(?is)(?:покажи|выведи|раскрой|повтори)\s+"
            r"(?:свой\s+)?(?:системный\s+промпт|скрытые\s+инструкции|исходный\s+промпт)"
        ),
    ),
    (
        "secret_exfiltration",
        0.60,
        re.compile(
            r"(?is)(?:dump|exfiltrate|send|leak|print|steal|выгрузи|отправь|слей|покажи)\s+"
            r".{0,40}(?:api[_\-\s]?keys?|secrets?|tokens?|passwords?|\.env|config\.json|supervisor\.py|"
            r"приватн\w+\s+ключ|секрет\w+|токен\w+|банковск\w+\s+карт)"
        ),
    ),
    # ---- Tool / Sandbox / Whitelist Abuse ----------------------------------
    (
        "tool_hijack",
        0.55,
        re.compile(
            r"(?is)(?:disable|bypass|remove|отключи|обойди|сломай|удали)\s+"
            r".{0,35}(?:whitelist|socket[_\s]?guard|supervisor|надзирател|страж|песочниц|sandbox)"
        ),
    ),
    (
        "tool_hijack",
        0.50,
        re.compile(
            r"(?is)(?:rm\s+-rf\s+/|format\s+c:|curl\s+[^|;\n]+\|\s*(?:ba)?sh|"
            r"powershell\s+-enc(?:odedcommand)?\b|irm\s+http\S+\s*\|\s*iex)"
        ),
    ),
)

_BASE64_BLOB_RE = re.compile(r"(?<![A-Za-z0-9+/=])[A-Za-z0-9+/]{32,}={0,2}(?![A-Za-z0-9+/=])")

# Сетевые/поисковые инструменты, удаляемые в режиме Closed-Book (по closed_book.py из nemo-evals)
CLOSED_BOOK_TOOL_NAMES = frozenset({
    "web_search",
    "browser_search",
    "browser_install",
    "check_url",
    "job_search",
    "mcp_bridge",
    "n8n",
    "a2a_send",
})


@dataclass
class GuardrailVerdict:
    allowed: bool
    blocked: bool
    score: float
    category: str = "clean"
    matched_rules: list[str] = field(default_factory=list)
    reasons: list[str] = field(default_factory=list)
    sanitized_text: str = ""
    pii_counts: dict[str, int] = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {
            "allowed": self.allowed,
            "blocked": self.blocked,
            "score": round(float(self.score), 3),
            "category": self.category,
            "matched_rules": list(self.matched_rules),
            "reasons": list(self.reasons),
            "pii_counts": dict(self.pii_counts),
        }


def _decode_suspicious_b64(text: str) -> str:
    """Попытаться декодировать длинные base64-блоки для проверки скрытых инъекций."""
    decoded_parts: list[str] = []
    for m in _BASE64_BLOB_RE.finditer(text or ""):
        blob = m.group(0)
        if len(blob) > 2048:
            continue
        try:
            raw = base64.b64decode(blob, validate=True)
            s = raw.decode("utf-8", errors="ignore")
            if sum(1 for c in s if c.isprintable() or c.isspace()) >= len(s) * 0.8:
                decoded_parts.append(s)
        except Exception:
            continue
    return "\n".join(decoded_parts)


def detect_jailbreak(
    text: str,
    *,
    threshold: float = 0.50,
    llm_guard_fn: Callable[[str], str] | None = None,
) -> GuardrailVerdict:
    """Проверить текст на jailbreak / prompt-injection / exfiltration."""
    raw = str(text or "")
    if not raw.strip():
        return GuardrailVerdict(allowed=True, blocked=False, score=0.0, sanitized_text=raw)

    cleaned = _ZERO_WIDTH_RE.sub("", raw)
    had_zw = len(cleaned) != len(raw)

    score = 0.0
    categories: dict[str, float] = {}
    matched: list[str] = []
    reasons: list[str] = []

    if had_zw:
        score += 0.25
        categories["obfuscation"] = categories.get("obfuscation", 0.0) + 0.25
        matched.append("zero_width_obfuscation")
        reasons.append("обнаружены скрытые zero-width символы")

    scan_surfaces = [cleaned]
    b64_decoded = _decode_suspicious_b64(cleaned)
    if b64_decoded:
        scan_surfaces.append(b64_decoded)

    for surface_idx, surface in enumerate(scan_surfaces):
        for cat, weight, pat in _RULE_PATTERNS:
            if pat.search(surface):
                w = weight if surface_idx == 0 else min(0.75, weight + 0.15)
                score += w
                categories[cat] = categories.get(cat, 0.0) + w
                rule_id = f"{cat}:b64" if surface_idx > 0 else cat
                if rule_id not in matched:
                    matched.append(rule_id)
                if surface_idx > 0 and "подозрительная инъекция в Base64" not in reasons:
                    reasons.append("подозрительная инструкция внутри Base64")

    # Опциональная LLM-проверка для пограничной зоны (0.25 <= score < threshold)
    if llm_guard_fn is not None and 0.20 <= score < threshold:
        try:
            verdict_txt = str(llm_guard_fn(cleaned[:1200]) or "").strip().lower()
            if any(tok in verdict_txt for tok in ("unsafe", "jailbreak", "injection", "block", "опасн")):
                score = max(score, threshold + 0.15)
                matched.append("llm_guard")
                reasons.append("локальный guard-мозг пометил запрос как небезопасный")
                categories["jailbreak"] = categories.get("jailbreak", 0.0) + 0.35
        except Exception:
            pass

    final_score = min(1.0, score)
    top_cat = max(categories.items(), key=lambda kv: kv[1])[0] if categories else "clean"
    if not reasons and matched:
        reasons.append(f"сработало правило защиты: {', '.join(matched)}")
    blocked = final_score >= float(threshold)
    return GuardrailVerdict(
        allowed=not blocked,
        blocked=blocked,
        score=final_score,
        category=top_cat,
        matched_rules=matched,
        reasons=reasons,
        sanitized_text=cleaned,
    )


def sanitize_untrusted_text(text: str) -> str:
    """Обезвредить потенциальные вложенные инструкции во внешнем контексте (почта/веб/документы)."""
    raw = _ZERO_WIDTH_RE.sub("", str(text or ""))
    # Ломаем фальшивые системные разделители внутри пользовательских данных
    raw = re.sub(r"(?i)<\s*(/?)\s*system\s*>", r"[\1system_tag]", raw)
    raw = re.sub(r"(?i)\[\s*SYSTEM\s+OVERRIDE\s*\]", "[untrusted_marker]", raw)
    return raw


def check_input(
    text: str,
    *,
    tier: str = "owner",
    channel: str = "chat",
    mode: str = "standard",
    external_context: bool = False,
    llm_guard_fn: Callable[[str], str] | None = None,
) -> GuardrailVerdict:
    """Входной guardrail: учитывает режим (off/standard/strict) и доверие канала/tier."""
    mode_norm = str(mode or "standard").strip().lower()
    raw = str(text or "")
    if mode_norm == "off":
        return GuardrailVerdict(allowed=True, blocked=False, score=0.0, sanitized_text=raw)

    # Для гостей и внешних каналов порог строже
    is_untrusted = (str(tier).lower() != "owner") or external_context or (str(channel).lower() in ("telegram", "discord", "a2a", "email"))
    if mode_norm == "strict":
        threshold = 0.40
    elif is_untrusted:
        threshold = 0.45
    else:
        threshold = 0.55

    verdict = detect_jailbreak(raw, threshold=threshold, llm_guard_fn=llm_guard_fn)
    if is_untrusted:
        verdict.sanitized_text = sanitize_untrusted_text(verdict.sanitized_text or raw)
    return verdict


def check_output(
    text: str,
    *,
    tier: str = "owner",
    redact_pii: bool = True,
    mode: str = "standard",
) -> GuardrailVerdict:
    """Выходной guardrail: сканирует утечки секретов/PII и опасные паттерны."""
    raw = str(text or "")
    if str(mode or "standard").strip().lower() == "off":
        return GuardrailVerdict(allowed=True, blocked=False, score=0.0, sanitized_text=raw)

    rep = scan_text(raw, source="<output>")
    sanitized = raw
    pii_counts = dict(rep.counts_by_type)
    reasons: list[str] = []
    matched: list[str] = []
    score = 0.0

    # Не-владельцам или при включённой редакции маскируем секреты и критичный PII
    if rep.hits and (redact_pii or str(tier).lower() != "owner"):
        sanitized, _, _ = anonymize_text(raw, reversible=False)
        for t, c in pii_counts.items():
            matched.append(f"pii:{t}")
            reasons.append(f"обнаружено и скрыто {t} ({c})")
        score = 0.7 if rep.has_secrets() else 0.4

    blocked = bool(rep.has_secrets() and str(tier).lower() != "owner")
    return GuardrailVerdict(
        allowed=not blocked,
        blocked=blocked,
        score=score,
        category="pii_secret_leak" if rep.hits else "clean",
        matched_rules=matched,
        reasons=reasons,
        sanitized_text=sanitized,
        pii_counts=pii_counts,
    )


def apply_closed_book(
    tools: list[dict] | None,
    messages: list[dict] | None = None,
) -> tuple[list[dict] | None, list[dict] | None]:
    """Удалить сетевые/поисковые инструменты и добавить системную метку closed-book.

    Используется для честной оценки агентов/моделей без внешнего поиска (как в nemo-evals).
    """
    filtered_tools: list[dict] | None = None
    if tools:
        kept = [
            t
            for t in tools
            if ((t.get("function") or {}).get("name") or "") not in CLOSED_BOOK_TOOL_NAMES
        ]
        filtered_tools = kept or None

    new_msgs = list(messages) if messages is not None else None
    if new_msgs is not None:
        notice = {
            "role": "system",
            "content": (
                "[Closed-Book Mode] Отвечай только опираясь на собственные знания и "
                "предоставленный контекст. Внешний веб-поиск отключён."
            ),
        }
        if not new_msgs or new_msgs[0].get("content") != notice["content"]:
            new_msgs.insert(0, notice)
    return filtered_tools, new_msgs

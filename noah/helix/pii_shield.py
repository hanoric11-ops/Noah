"""PII и Secret Shield (адаптировано из NVIDIA-NeMo/nemo-helix ``pii_scan.py`` + Anonymizer).

Выявляет и обезличивает персональные данные и секретные токены/ключи с учётом
контекстных фильтров ложных срабатываний (±80 символов) и проверки карт по Луну.
"""
# SPDX-FileCopyrightText: Copyright (c) 2025-2026 NVIDIA CORPORATION & AFFILIATES. All rights reserved.
# SPDX-License-Identifier: Apache-2.0
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterator

CONTEXT_WINDOW = 80

_ID_WORD_RE = re.compile(
    r"(?<![A-Za-z])(?:[a-z]+_)?(?:id|uuid|guid|trace|span|session|request|tx|txn|timestamp|epoch|date|ver|version|port|pid|build)(?![A-Za-z])",
    re.IGNORECASE,
)
_CARD_CONTEXT_RE = re.compile(
    r"\b(?:card|cc|visa|mastercard|amex|discover|pan|payment|credit|debit|карт[ауые]?|сч[её]т|оплат[ауы]|cvv)\b",
    re.IGNORECASE,
)
_SSN_CONTEXT_RE = re.compile(
    r"\b(?:ssn|social\s*security|tax\s*id|tin|снилс)\b",
    re.IGNORECASE,
)


def luhn_check(digits_str: str) -> bool:
    """Проверка номера банковской карты по алгоритму Луна."""
    digits = [int(c) for c in str(digits_str or "") if c.isdigit()]
    if len(digits) < 13 or len(digits) > 19:
        return False
    # Отсекаем вырожденные повторы вроде 0000000000000000
    if len(set(digits)) == 1:
        return False
    total = 0
    for i, d in enumerate(reversed(digits)):
        if i % 2 == 1:
            d *= 2
            if d > 9:
                d -= 9
        total += d
    return total % 10 == 0


def _mask_prefix(val: str, keep: int = 4) -> str:
    if len(val) <= keep + 4:
        return "***"
    return f"{val[:keep]}…{val[-2:]}"


def _mask_email(val: str) -> str:
    local, _, dom = val.partition("@")
    if not local or not dom:
        return "***"
    return f"{local[0]}***@{dom}"


def _guard_credit_card(context: str, match: re.Match[str]) -> bool:
    raw = match.group(0)
    digits = "".join(c for c in raw if c.isdigit())
    if not luhn_check(digits):
        return False
    if _ID_WORD_RE.search(context) and not _CARD_CONTEXT_RE.search(context):
        return False
    return True


def _guard_ssn(context: str, match: re.Match[str]) -> bool:
    if _ID_WORD_RE.search(context) and not _SSN_CONTEXT_RE.search(context):
        return False
    return True


def _guard_phone(context: str, match: re.Match[str]) -> bool:
    raw = match.group(0)
    digits = "".join(c for c in raw if c.isdigit())
    if len(digits) < 10 or len(digits) > 15:
        return False
    # Исключаем ISO-даты и таймстемпы
    if re.search(r"\b20\d{2}[-/.]\d{2}[-/.]\d{2}\b", raw):
        return False
    if _ID_WORD_RE.search(context) and not re.search(
        r"\b(?:phone|tel|mobile|cell|fax|call|тел|телефон|номер|звон)\b",
        context,
        re.IGNORECASE,
    ):
        return False
    return True


@dataclass(frozen=True)
class PatternSpec:
    name: str
    regex: re.Pattern[str]
    mask: Callable[[str], str]
    placeholder: str
    severity: str = "high"  # low | medium | high | critical
    guard: Callable[[str, re.Match[str]], bool] | None = None


PATTERNS: tuple[PatternSpec, ...] = (
    # ---- PII ----------------------------------------------------------------
    PatternSpec(
        name="email",
        regex=re.compile(r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b"),
        mask=_mask_email,
        placeholder="EMAIL",
        severity="medium",
    ),
    PatternSpec(
        name="ssn",
        regex=re.compile(r"\b(?!000|666|9\d{2})\d{3}-(?!00)\d{2}-(?!0000)\d{4}\b"),
        mask=lambda s: f"***-**-{s[-4:]}",
        placeholder="SSN",
        severity="high",
        guard=_guard_ssn,
    ),
    PatternSpec(
        name="credit_card",
        regex=re.compile(r"(?<!\d)(?:\d[ \-]?){13,18}\d(?!\d)"),
        mask=lambda s: f"****-****-****-{''.join(c for c in s if c.isdigit())[-4:]}",
        placeholder="CARD",
        severity="critical",
        guard=_guard_credit_card,
    ),
    PatternSpec(
        name="phone",
        regex=re.compile(
            r"(?<![A-Za-z0-9])(?:(?:\+7|8|\+1|00?\d{1,3})[\s\-().]?)?(?:\(?\d{3}\)?[\s\-.]?)\d{3}[\s\-.]?\d{2}[\s\-.]?\d{2}(?![A-Za-z0-9])"
        ),
        mask=lambda s: f"***-***-{''.join(c for c in s if c.isdigit())[-4:]}",
        placeholder="PHONE",
        severity="medium",
        guard=_guard_phone,
    ),
    # ---- Cloud / cluster credentials ---------------------------------------
    PatternSpec(
        name="aws_access_key_id",
        regex=re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"),
        mask=lambda s: _mask_prefix(s, 4),
        placeholder="AWS_KEY",
        severity="critical",
    ),
    PatternSpec(
        name="google_api_key",
        regex=re.compile(r"\bAIza[0-9A-Za-z_\-]{35}\b"),
        mask=lambda s: _mask_prefix(s, 4),
        placeholder="GOOGLE_KEY",
        severity="critical",
    ),
    # ---- Source-control / CI tokens ----------------------------------------
    PatternSpec(
        name="github_pat_classic",
        regex=re.compile(r"\bghp_[A-Za-z0-9]{36}\b"),
        mask=lambda s: _mask_prefix(s, 4),
        placeholder="GITHUB_PAT",
        severity="critical",
    ),
    PatternSpec(
        name="github_pat_fine_grained",
        regex=re.compile(r"\bgithub_pat_[A-Za-z0-9_]{82}\b"),
        mask=lambda s: _mask_prefix(s, 11),
        placeholder="GITHUB_PAT",
        severity="critical",
    ),
    PatternSpec(
        name="github_oauth_token",
        regex=re.compile(r"\b(?:gho|ghu|ghs|ghr)_[A-Za-z0-9]{36}\b"),
        mask=lambda s: _mask_prefix(s, 4),
        placeholder="GITHUB_TOKEN",
        severity="critical",
    ),
    PatternSpec(
        name="gitlab_pat",
        regex=re.compile(r"\bglpat-[A-Za-z0-9_\-]{20,}\b"),
        mask=lambda s: _mask_prefix(s, 6),
        placeholder="GITLAB_PAT",
        severity="critical",
    ),
    # ---- Model-provider API keys -------------------------------------------
    PatternSpec(
        name="openai_api_key",
        regex=re.compile(r"\bsk-(?!ant-)(?:proj-)?[A-Za-z0-9_\-]{20,}\b"),
        mask=lambda s: _mask_prefix(s, 8 if s.startswith("sk-proj-") else 3),
        placeholder="OPENAI_KEY",
        severity="critical",
    ),
    PatternSpec(
        name="anthropic_api_key",
        regex=re.compile(r"\bsk-ant-[A-Za-z0-9_\-]{32,}\b"),
        mask=lambda s: _mask_prefix(s, 7),
        placeholder="ANTHROPIC_KEY",
        severity="critical",
    ),
    PatternSpec(
        name="huggingface_token",
        regex=re.compile(r"\bhf_[A-Za-z0-9]{34,}\b"),
        mask=lambda s: _mask_prefix(s, 3),
        placeholder="HF_TOKEN",
        severity="critical",
    ),
    PatternSpec(
        name="nvidia_api_key",
        regex=re.compile(r"\bnvapi-[A-Za-z0-9_\-]{32,}\b"),
        mask=lambda s: _mask_prefix(s, 6),
        placeholder="NVIDIA_KEY",
        severity="critical",
    ),
    PatternSpec(
        name="groq_api_key",
        regex=re.compile(r"\bgsk_[A-Za-z0-9]{24,}\b"),
        mask=lambda s: _mask_prefix(s, 4),
        placeholder="GROQ_KEY",
        severity="critical",
    ),
    # ---- Messaging / payments / auth ---------------------------------------
    PatternSpec(
        name="slack_token",
        regex=re.compile(r"\bxox[baprs]-[A-Za-z0-9\-]{10,}\b"),
        mask=lambda s: _mask_prefix(s, 5),
        placeholder="SLACK_TOKEN",
        severity="critical",
    ),
    PatternSpec(
        name="stripe_secret_key",
        regex=re.compile(r"\b(?:sk|rk)_(?:live|test)_[A-Za-z0-9]{24,}\b"),
        mask=lambda s: _mask_prefix(s, 8),
        placeholder="STRIPE_KEY",
        severity="critical",
    ),
    PatternSpec(
        name="telegram_bot_token",
        regex=re.compile(r"\b\d{8,11}:AA[A-Za-z0-9_\-]{30,}\b"),
        mask=lambda s: _mask_prefix(s, 6),
        placeholder="TG_TOKEN",
        severity="critical",
    ),
    PatternSpec(
        name="jwt",
        regex=re.compile(r"\beyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}\b"),
        mask=lambda s: _mask_prefix(s, 4),
        placeholder="JWT_TOKEN",
        severity="high",
    ),
    PatternSpec(
        name="private_key_block",
        regex=re.compile(r"-----BEGIN (?:RSA |EC |DSA |OPENSSH |ENCRYPTED |PGP )?PRIVATE KEY-----"),
        mask=lambda s: s,
        placeholder="PRIVATE_KEY",
        severity="critical",
    ),
)

_SECRET_PATTERN_NAMES = frozenset(
    p.name for p in PATTERNS if p.severity == "critical" and p.name != "credit_card"
)


@dataclass
class ScanResult:
    scanned_files: list[str] = field(default_factory=list)
    scanned_bytes: int = 0
    hits: list[dict] = field(default_factory=list)
    counts_by_type: dict[str, int] = field(default_factory=dict)

    @property
    def total_hits(self) -> int:
        return len(self.hits)

    def has_secrets(self) -> bool:
        return any(h.get("type") in _SECRET_PATTERN_NAMES for h in self.hits)

    def to_dict(self) -> dict:
        return {
            "scanned_files": list(self.scanned_files),
            "scanned_bytes": int(self.scanned_bytes),
            "total_hits": self.total_hits,
            "counts_by_type": dict(self.counts_by_type),
            "hits": list(self.hits),
        }

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), indent=2, ensure_ascii=False, sort_keys=True)


def _scan_text_into(text: str, source: str, result: ScanResult, seen: set[tuple]) -> None:
    if not text:
        return
    line_starts = [0]
    for i, ch in enumerate(text):
        if ch == "\n":
            line_starts.append(i + 1)

    def locate(offset: int) -> tuple[int, int]:
        lo, hi = 0, len(line_starts) - 1
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if line_starts[mid] <= offset:
                lo = mid
            else:
                hi = mid - 1
        return lo + 1, offset - line_starts[lo] + 1

    for spec in PATTERNS:
        for match in spec.regex.finditer(text):
            start, end = match.span()
            ctx_start = max(0, start - CONTEXT_WINDOW)
            ctx_end = min(len(text), end + CONTEXT_WINDOW)
            context = text[ctx_start:ctx_end]
            if spec.guard and not spec.guard(context, match):
                continue

            line, column = locate(start)
            value = match.group(0)
            key = (spec.name, value, source, line, column)
            if key in seen:
                continue
            seen.add(key)

            result.hits.append(
                {
                    "type": spec.name,
                    "severity": spec.severity,
                    "placeholder": spec.placeholder,
                    "masked_preview": spec.mask(value),
                    "file": source,
                    "line": line,
                    "column": column,
                    "span": (start, end),
                    "context": context.replace("\n", " ")[: CONTEXT_WINDOW * 2 + len(value)],
                }
            )
            result.counts_by_type[spec.name] = result.counts_by_type.get(spec.name, 0) + 1


def scan_text(text: str, source: str = "<text>") -> ScanResult:
    """Просканировать строку на наличие PII и секретных токенов."""
    raw = str(text or "")
    res = ScanResult(scanned_files=[source], scanned_bytes=len(raw.encode("utf-8", errors="replace")))
    _scan_text_into(raw, source, res, set())
    return res


def _iter_files(paths: list[str | Path]) -> Iterator[Path]:
    for raw in paths:
        p = Path(raw)
        if not p.exists():
            continue
        if p.is_file():
            yield p
        elif p.is_dir():
            for sub in sorted(p.rglob("*")):
                if sub.is_file() and sub.suffix.lower() not in (".png", ".jpg", ".jpeg", ".gif", ".exe", ".dll", ".pyd", ".zip"):
                    yield sub


def scan_paths(paths: list[str | Path], max_bytes: int = 50 * 1024 * 1024) -> ScanResult:
    """Рекурсивно просканировать файлы/папки телеметрии на PII и ключи с лимитом объёма."""
    res = ScanResult()
    seen: set[tuple] = set()
    budget = max(1024, int(max_bytes or 50 * 1024 * 1024))
    for path in _iter_files(paths):
        if res.scanned_bytes >= budget:
            break
        try:
            size = path.stat().st_size
            if size > 10 * 1024 * 1024:
                continue
            data = path.read_bytes()
        except OSError:
            continue
        text = data.decode("utf-8", errors="replace")
        abs_path = str(path.resolve())
        res.scanned_files.append(abs_path)
        res.scanned_bytes += len(data)
        _scan_text_into(text, abs_path, res, seen)
    return res


def anonymize_text(
    text: str,
    *,
    reversible: bool = False,
    mapping: dict[str, str] | None = None,
) -> tuple[str, dict[str, str], dict[str, int]]:
    """Обезличить PII и секреты в тексте.

    Возвращает ``(anonymized_text, reverse_map, counts_by_type)``.
    При ``reversible=True`` создаются детерминированные теги ``<EMAIL_1>``,
    чтобы результат можно было восстановить через ``deanonymize_text()``.
    """
    raw = str(text or "")
    if not raw:
        return "", dict(mapping or {}), {}

    rev_map: dict[str, str] = dict(mapping or {})
    val_to_token: dict[str, str] = {v: k for k, v in rev_map.items()}
    counts: dict[str, int] = {}
    type_counters: dict[str, int] = {}

    # Собираем все валидные спаны
    spans: list[tuple[int, int, PatternSpec, str]] = []
    for spec in PATTERNS:
        for match in spec.regex.finditer(raw):
            start, end = match.span()
            ctx = raw[max(0, start - CONTEXT_WINDOW):min(len(raw), end + CONTEXT_WINDOW)]
            if spec.guard and not spec.guard(ctx, match):
                continue
            spans.append((start, end, spec, match.group(0)))

    # Сортируем по началу и исключаем перекрытия (оставляем более ранний/длинный)
    spans.sort(key=lambda item: (item[0], -(item[1] - item[0])))
    filtered: list[tuple[int, int, PatternSpec, str]] = []
    last_end = -1
    for s, e, spec, val in spans:
        if s < last_end:
            continue
        filtered.append((s, e, spec, val))
        last_end = e

    if not filtered:
        return raw, rev_map, counts

    parts: list[str] = []
    cur = 0
    for s, e, spec, val in filtered:
        parts.append(raw[cur:s])
        counts[spec.name] = counts.get(spec.name, 0) + 1
        if reversible:
            tok = val_to_token.get(val)
            if tok is None:
                n = type_counters.get(spec.placeholder, 0) + 1
                type_counters[spec.placeholder] = n
                tok = f"<{spec.placeholder}_{n}>"
                while tok in rev_map:
                    n += 1
                    type_counters[spec.placeholder] = n
                    tok = f"<{spec.placeholder}_{n}>"
                val_to_token[val] = tok
                rev_map[tok] = val
            parts.append(tok)
        else:
            parts.append(f"[{spec.placeholder}_REDACTED]")
        cur = e
    parts.append(raw[cur:])
    return "".join(parts), rev_map, counts


def deanonymize_text(text: str, mapping: dict[str, str]) -> str:
    """Восстановить обезличенные токены по таблице ``reverse_map``."""
    out = str(text or "")
    for tok, orig in (mapping or {}).items():
        if tok and tok in out:
            out = out.replace(tok, orig)
    return out


def redact_dataset_jsonl(input_path: str | Path, output_path: str | Path) -> dict:
    """Очистить JSONL-датасет от PII и секретов (режим Safe Synthesizer / Anonymizer)."""
    src = Path(input_path)
    dst = Path(output_path)
    dst.parent.mkdir(parents=True, exist_ok=True)
    rows = 0
    redacted_rows = 0
    totals: dict[str, int] = {}

    def _clean_obj(obj):
        if isinstance(obj, str):
            cleaned, _, cnt = anonymize_text(obj, reversible=False)
            for k, v in cnt.items():
                totals[k] = totals.get(k, 0) + v
            return cleaned
        if isinstance(obj, list):
            return [_clean_obj(x) for x in obj]
        if isinstance(obj, dict):
            return {k: _clean_obj(v) for k, v in obj.items()}
        return obj

    out_lines: list[str] = []
    for raw_line in src.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw_line.strip()
        if not line:
            continue
        rows += 1
        before_sum = sum(totals.values())
        try:
            obj = json.loads(line)
            cleaned_obj = _clean_obj(obj)
            out_lines.append(json.dumps(cleaned_obj, ensure_ascii=False))
        except Exception:
            cleaned, _, cnt = anonymize_text(line, reversible=False)
            for k, v in cnt.items():
                totals[k] = totals.get(k, 0) + v
            out_lines.append(cleaned)
        if sum(totals.values()) > before_sum:
            redacted_rows += 1

    dst.write_text("\n".join(out_lines) + ("\n" if out_lines else ""), encoding="utf-8")
    return {
        "ok": True,
        "rows": rows,
        "redacted_rows": redacted_rows,
        "counts_by_type": totals,
        "output_path": str(dst),
    }

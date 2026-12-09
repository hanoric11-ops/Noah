"""Контекстный менеджер и прокси-сжатие длинного контекста.

Задача: удерживать диалог, системные блоки (память/граф/навыки/персонаж)
и историю в рамках окна ``num_ctx`` локальной модели (VRAM 5–6 ГБ,
обычно ``num_ctx`` = 4096–8192), не обрывая длинные задачи и не теряя
ключевые факты.

Работает полностью локально на stdlib без тяжёлых токенайзеров:
  • честная оценка токенов с учётом кириллицы/латиницы/кода;
  • дедупликация повторяющихся ``system``-сообщений;
  • экстрактивное сжатие длинных фрагментов по релевантности к запросу;
  • иерархическое сворачивание старых ходов истории в ``rolling_summary``.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass


_CYR_RE = re.compile(r"[а-яА-ЯёЁ]")
_WORD_RE = re.compile(r"[а-яёa-z0-9]{3,}", re.IGNORECASE)
_IMPORTANT_LINE_RE = re.compile(
    r"(?:error|exception|traceback|ошибк|warning|итог|результат|вывод|"
    r"def\s+\w+|class\s+\w+|https?://|[A-Za-z]:\\|/\w+/\w+|\d+%|\d{2,})",
    re.IGNORECASE,
)


def estimate_tokens(text: str) -> int:
    """Оценка числа токенов (кириллица плотнее латиницы в BPE)."""
    s = str(text or "")
    if not s:
        return 0
    cyr = len(_CYR_RE.findall(s))
    other = len(s) - cyr
    # Для Qwen/Llama BPE: русский ~2.1–2.4 симв/токен, латиница/код ~3.5 симв/токен
    est = cyr / 2.2 + other / 3.5
    return max(1, int(math.ceil(est)))


def estimate_messages_tokens(messages: list[dict]) -> int:
    """Суммарная оценка токенов списка сообщений (включая role/структурный overhead)."""
    total = 0
    for m in messages or []:
        total += 6 + estimate_tokens(str((m or {}).get("content", "") or ""))
    return total


def _query_stems(query: str) -> set[str]:
    stems: set[str] = set()
    for w in _WORD_RE.findall(str(query or "").lower()):
        stems.add(w[:4] if len(w) >= 5 else w)
    return stems


def compress_text(text: str, max_chars: int, query: str = "") -> str:
    """Экстрактивное сжатие длинного текста без потери ключевых фактов.

    Сохраняет начало, наиболее релевантные запросу / информативные строки
    (ошибки, пути, числа, код) и концовку.
    """
    s = str(text or "").strip()
    limit = max(80, int(max_chars))
    if len(s) <= limit:
        return s

    # Разбиваем на логические строки или предложения
    parts = [p.strip() for p in re.split(r"\n+|(?<=[.!?])\s+", s) if p.strip()]
    if len(parts) <= 2:
        head = max(40, int(limit * 0.6))
        tail = max(20, limit - head - 28)
        omitted = max(0, len(s) - head - tail)
        return f"{s[:head].rstrip()}\n[… сжато {omitted} симв. …]\n{s[-tail:].lstrip()}"

    stems = _query_stems(query)
    scored: list[tuple[int, float, str]] = []
    n = len(parts)
    for idx, part in enumerate(parts):
        score = 0.0
        if idx == 0:
            score += 5.0
        elif idx == n - 1:
            score += 3.5
        if stems:
            low = part.lower()
            hits = sum(1 for st in stems if st in low)
            score += hits * 2.5
        if _IMPORTANT_LINE_RE.search(part):
            score += 1.5
        # Небольшой бонус за умеренную информативную длину
        if 20 <= len(part) <= 260:
            score += 0.5
        scored.append((idx, score, part))

    # Отбираем фрагменты по убыванию важности в бюджет, затем восстанавливаем порядок
    scored.sort(key=lambda t: t[1], reverse=True)
    chosen: list[tuple[int, str]] = []
    used = 0
    marker_reserve = 32
    for idx, _sc, part in scored:
        frag = part if len(part) <= limit // 2 else part[: max(60, limit // 2 - 3)] + "…"
        cost = len(frag) + (1 if chosen else 0)
        if used + cost + marker_reserve > limit:
            if not chosen:
                chosen.append((idx, frag[: max(40, limit - marker_reserve)]))
            continue
        chosen.append((idx, frag))
        used += cost

    chosen.sort(key=lambda t: t[0])
    out_parts: list[str] = []
    prev_idx = -1
    for idx, frag in chosen:
        if prev_idx != -1 and idx > prev_idx + 1:
            out_parts.append("[…]")
        out_parts.append(frag)
        prev_idx = idx
    res = "\n".join(out_parts)
    if len(res) > limit:
        res = res[: max(40, limit - 1)].rstrip() + "…"
    return res


def summarize_turns(msgs: list[dict], max_lines: int = 30,
                    max_chars: int = 1800, query: str = "") -> str:
    """Свернуть старые ходы диалога в структурированную сводку."""
    if not msgs:
        return ""
    header = "Сжатый итог предыдущего диалога (детали — в долговременной памяти Ной):"
    lines = [header]
    total = len(header)
    limit_lines = max(4, int(max_lines))
    per_turn_chars = max(70, min(180, int(max_chars / max(1, min(len(msgs), limit_lines)))))

    for i, m in enumerate(msgs):
        if i >= limit_lines or total >= max_chars - 60:
            remaining = len(msgs) - i
            if remaining > 0:
                lines.append(f"... и ещё {remaining} предыдущих сообщений")
            break
        role = str((m or {}).get("role", "?") or "?")
        label = {"user": "пользователь", "assistant": "Ной", "tool": "инструмент"}.get(role, role)
        raw = str((m or {}).get("content", "") or "").strip()
        if not raw:
            continue
        compact = compress_text(re.sub(r"\s+", " ", raw), per_turn_chars, query=query)
        compact = compact.replace("\n", " ")
        line = f"- {label}: {compact}"
        lines.append(line)
        total += len(line) + 1
    return "\n".join(lines)


@dataclass
class ContextBudget:
    num_ctx: int = 4096
    reserve_output: int = 1024
    tools_overhead: int = 256

    @property
    def input_tokens(self) -> int:
        avail = self.num_ctx - self.reserve_output - self.tools_overhead
        return max(512, avail)

    @classmethod
    def from_config(cls, cfg: dict | None, tools_count: int = 0) -> "ContextBudget":
        local = ((cfg or {}).get("brains") or {}).get("local") or {}
        try:
            num_ctx = max(1024, int(local.get("num_ctx", 4096) or 4096))
        except Exception:
            num_ctx = 4096
        try:
            raw_pred = int(local.get("num_predict", 1024) or 1024)
        except Exception:
            raw_pred = 1024
        # Резерв ответа ограничен 35% окна, чтобы устаревший num_predict=16384
        # не занулял входной бюджет при num_ctx=4096.
        reserve_out = min(max(256, raw_pred), max(512, int(num_ctx * 0.35)))
        tools_oh = min(1400, max(0, int(tools_count)) * 18) if tools_count else 0
        return cls(num_ctx=num_ctx, reserve_output=reserve_out, tools_overhead=tools_oh)


class ContextCompressor:
    """Прокси-компрессор сообщений перед отправкой в локальный/облачный мозг."""

    def __init__(self, keep_recent: int = 4):
        self.keep_recent = max(2, int(keep_recent))

    def prepare(self, messages: list[dict], *, num_ctx: int = 4096,
                num_predict: int = 1024, tools_count: int = 0,
                query: str = "") -> tuple[list[dict], dict]:
        budget = ContextBudget.from_config(
            {"brains": {"local": {"num_ctx": num_ctx, "num_predict": num_predict}}},
            tools_count=tools_count,
        )
        return self.prepare_with_budget(messages, budget=budget, query=query)

    def prepare_with_budget(self, messages: list[dict], *, budget: ContextBudget,
                            query: str = "") -> tuple[list[dict], dict]:
        msgs = [dict(m) for m in (messages or []) if isinstance(m, dict)]
        raw_tokens = estimate_messages_tokens(msgs)
        limit = budget.input_tokens

        # 1. Дедупликация одинаковых system-сообщений
        deduped: list[dict] = []
        seen_sys: set[str] = set()
        for m in msgs:
            role = m.get("role", "user")
            content = str(m.get("content", "") or "")
            if role == "system":
                norm = content.strip()
                if not norm or norm in seen_sys:
                    continue
                seen_sys.add(norm)
            deduped.append(m)

        if not query:
            for m in reversed(deduped):
                if m.get("role") == "user" and str(m.get("content", "")).strip():
                    query = str(m.get("content", "")).strip()
                    break

        cur_tokens = estimate_messages_tokens(deduped)
        if cur_tokens <= limit:
            return deduped, {
                "raw_tokens": raw_tokens,
                "final_tokens": cur_tokens,
                "budget": limit,
                "compressed": cur_tokens < raw_tokens,
                "dropped_turns": 0,
            }

        # Разделяем system-заголовки, историю и последний user-запрос
        sys_msgs = [m for m in deduped if m.get("role") == "system"]
        conv_msgs = [m for m in deduped if m.get("role") != "system"]

        # 2. Сжимаем слишком длинные системные блоки (кроме очень коротких)
        max_sys_chars = max(350, int(limit * 0.8))
        for m in sys_msgs:
            c = str(m.get("content", "") or "")
            if len(c) > max_sys_chars:
                m["content"] = compress_text(c, max_sys_chars, query=query)

        # 3. Если есть длинные старые сообщения в истории — сжимаем экстрактивно
        if len(conv_msgs) > 1:
            old_part = conv_msgs[:-self.keep_recent] if len(conv_msgs) > self.keep_recent else []
            recent_part = conv_msgs[-self.keep_recent:] if len(conv_msgs) > self.keep_recent else conv_msgs
        else:
            old_part = []
            recent_part = conv_msgs

        for m in old_part:
            c = str(m.get("content", "") or "")
            if len(c) > 360:
                m["content"] = compress_text(c, 320, query=query)

        candidate = sys_msgs + old_part + recent_part
        cur_tokens = estimate_messages_tokens(candidate)
        dropped_turns = 0

        # 4. Если всё ещё превышает бюджет — сворачиваем старые ходы в rolling_summary
        if cur_tokens > limit and old_part:
            summary_text = summarize_turns(old_part, max_lines=24, max_chars=900, query=query)
            dropped_turns = len(old_part)
            summary_msg = {"role": "system", "content": summary_text}
            candidate = sys_msgs + [summary_msg] + recent_part
            cur_tokens = estimate_messages_tokens(candidate)

        # 5. Если всё ещё тесно — сдвигаем окно недавних реплик (оставляя минимум последний запрос
        # и не оставляя осиротевших tool-сообщений без предшествующего assistant(tool_calls))
        while cur_tokens > limit and len(recent_part) > 1:
            popped = recent_part.pop(0)
            dropped_turns += 1
            candidate = [m for m in candidate if m is not popped]
            while len(recent_part) > 1 and recent_part[0].get("role") == "tool":
                orphan = recent_part.pop(0)
                dropped_turns += 1
                candidate = [m for m in candidate if m is not orphan]
            cur_tokens = estimate_messages_tokens(candidate)

        # 6. Крайний случай: единственный запрос или system-блоки сами больше окна
        if cur_tokens > limit and sys_msgs:
            for m in sys_msgs:
                c = str(m.get("content", "") or "")
                if len(c) > 300:
                    m["content"] = compress_text(c, 260, query=query)
            cur_tokens = estimate_messages_tokens(candidate)

        if cur_tokens > limit and old_part:
            # Если всё ещё тесно, сжимаем или убираем промежуточную сводку старых ходов
            candidate = [
                m for m in candidate
                if not (
                    m.get("role") == "system"
                    and m not in sys_msgs
                )
            ]
            cur_tokens = estimate_messages_tokens(candidate)

        if cur_tokens > limit and recent_part:
            last = recent_part[-1]
            avail_chars = max(240, int((limit - estimate_messages_tokens(candidate[:-1])) * 2.2))
            c = str(last.get("content", "") or "")
            if len(c) > avail_chars:
                last["content"] = compress_text(c, avail_chars, query=query)
            cur_tokens = estimate_messages_tokens(candidate)

        return candidate, {
            "raw_tokens": raw_tokens,
            "final_tokens": cur_tokens,
            "budget": limit,
            "compressed": True,
            "dropped_turns": dropped_turns,
        }

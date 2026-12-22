"""Сворачиваемый таймлайн мыслей (noah://trace/<id>) и Smart UI-карточки в чате (clean-room, Блок 11).

Примечание по рендеру в PySide6: QTextBrowser не сворачивает HTML5 <details>/<summary>,
поэтому сворачивание/раскрытие шагов реализовано через нативный безопасный якорь
`noah://trace/<id>`, обрабатываемый сигналом `anchorClicked`.
"""
from __future__ import annotations

import html
import re
from typing import Any
from urllib.parse import quote


def build_thought_timeline(trace: dict[str, Any] | None, trace_id: str) -> dict[str, Any] | None:
    """Преобразовать сырую трассировку `_do_chat` в компактный объект таймлайна."""
    if not isinstance(trace, dict):
        return None
    tools = [t for t in (trace.get("tools") or []) if isinstance(t, dict) and t.get("name")]
    elapsed_ms = round(float(trace.get("elapsed_ms") or 0.0), 1)
    model = str(trace.get("model") or "").strip()
    provider = str(trace.get("provider") or "").strip()
    profile = str(trace.get("profile") or "").strip()
    if not tools and elapsed_ms <= 0.0 and not model:
        return None
    ok_cnt = sum(1 for t in tools if t.get("ok", True))
    return {
        "trace_id": str(trace_id),
        "tools": [
            {
                "name": str(t.get("name") or ""),
                "ok": bool(t.get("ok", True)),
                "error": str(t.get("error") or "")[:140],
            }
            for t in tools[:16]
        ],
        "steps_count": len(tools),
        "ok_count": ok_cnt,
        "elapsed_ms": elapsed_ms,
        "model": model,
        "provider": provider,
        "profile": profile,
    }


def render_thought_timeline_html(
    timeline: dict[str, Any] | None,
    *,
    expanded: bool = False,
) -> str:
    """Сформировать безопасный HTML блок хода мыслей для QTextBrowser."""
    if not isinstance(timeline, dict) or not timeline.get("trace_id"):
        return ""
    tid = html.escape(str(timeline["trace_id"]), quote=True)
    steps_n = int(timeline.get("steps_count") or 0)
    ok_n = int(timeline.get("ok_count") or 0)
    ms = float(timeline.get("elapsed_ms") or 0.0)
    time_txt = f"{ms / 1000.0:.2f} с" if ms >= 1000 else f"{ms:.0f} мс"

    arrow = "▾" if expanded else "▸"
    verb = "Скрыть ход мыслей" if expanded else "Ход мыслей и шаги"
    meta_bits = []
    if steps_n > 0:
        meta_bits.append(f"действий: {ok_n}/{steps_n}")
    if ms > 0:
        meta_bits.append(time_txt)
    if timeline.get("model"):
        meta_bits.append(str(timeline["model"])[:32])
    summary = " · ".join(meta_bits) if meta_bits else "трассировка"

    header = (
        f'<div style="margin:6px 0 4px 0; padding:6px 10px; '
        f'background:rgba(168, 111, 208,0.10); border:1px solid rgba(216, 175, 244,0.28); '
        f'border-radius:8px; font-size:11px;">'
        f'<a href="noah://trace/{tid}" style="color:#e4c5fb; text-decoration:none; font-weight:700;">'
        f'{arrow} {verb}</a> '
        f'<span style="color:#b5a4c0;">({html.escape(summary)})</span>'
    )
    if not expanded:
        return header + "</div>"

    rows: list[str] = ['<div style="margin-top:6px; padding-top:5px; border-top:1px solid rgba(255,255,255,0.08);">']
    if timeline.get("profile") or timeline.get("provider"):
        prof_s = html.escape(str(timeline.get("profile") or "chat"))
        prov_s = html.escape(str(timeline.get("provider") or "local"))
        rows.append(
            f'<div style="color:#b5a4c0; font-size:11px; margin-bottom:3px;">'
            f'Маршрут: {prov_s} · профиль задачи: {prof_s}</div>'
        )
    for idx, st in enumerate(timeline.get("tools") or [], 1):
        ok = bool(st.get("ok", True))
        icon = '<span style="color:#10B981;">✓</span>' if ok else '<span style="color:#F87171;">✗</span>'
        name = html.escape(str(st.get("name") or ""))
        err = f' — <span style="color:#FCA5A5;">{html.escape(str(st.get("error") or ""))}</span>' if st.get("error") else ""
        rows.append(f'<div style="color:#e9dbf1; font-size:11px; margin:2px 0;">{idx}. {icon} <code>{name}</code>{err}</div>')
    if not timeline.get("tools"):
        rows.append('<div style="color:#b5a4c0; font-size:11px;">Прямой ответ модели без вызова внешних инструментов.</div>')
    rows.append("</div>")
    return header + "".join(rows) + "</div>"


_FILE_PATH_RE = re.compile(
    r"(?<![A-Za-z0-9_:/])((?:[A-Za-z]:\\|data/|docs/|noah/|tests/)?[A-Za-z0-9_.\-/\\]{2,90}\.(?:py|md|txt|json|pdf|docx|xlsx|png|jpg|html|svg))\b"
)


def extract_smart_cards(
    text: str,
    trace: dict[str, Any] | None = None,
    *,
    max_cards: int = 3,
) -> list[dict[str, str]]:
    """Извлечь из ответа и трассировки безопасные интерактивные Smart-карточки."""
    cards: list[dict[str, str]] = []
    seen_urls: set[str] = set()
    raw = str(text or "")

    # 1. Карточки навигации по инструментам трассировки
    if isinstance(trace, dict):
        tool_names = {str(t.get("name") or "") for t in (trace.get("tools") or []) if isinstance(t, dict)}
        if tool_names & {"workflow_builder", "workflow_kanban"}:
            url = "noah://nav/automation"
            if url not in seen_urls:
                seen_urls.add(url)
                cards.append({
                    "kind": "nav",
                    "badge": "⚙",
                    "title": "Открыть Авто и Канбан",
                    "subtitle": "Перейти к сценариям и доске",
                    "url": url,
                })
        if tool_names & {"daily_digest", "knowledge_graph", "mind"}:
            url = "noah://nav/memory"
            if url not in seen_urls:
                seen_urls.add(url)
                cards.append({
                    "kind": "nav",
                    "badge": "🧠",
                    "title": "Открыть Память и дайджест",
                    "subtitle": "Просмотр фактов «Что Ной знает»",
                    "url": url,
                })
        if tool_names & {"park_resume"}:
            url = "noah://nav/home"
            if url not in seen_urls:
                seen_urls.add(url)
                cards.append({
                    "kind": "nav",
                    "badge": "🅿",
                    "title": "Командный центр",
                    "subtitle": "Задачи, заметки и Park & Resume",
                    "url": url,
                })

    # 2. Карточки локальных файлов, упомянутых в ответе
    for m in _FILE_PATH_RE.finditer(raw):
        fpath = m.group(1).strip()
        if fpath.startswith("http") or ".." in fpath:
            continue
        url = f"noah://open/{quote(fpath, safe='')}"
        if url in seen_urls:
            continue
        seen_urls.add(url)
        cards.append({
            "kind": "file",
            "badge": "📄",
            "title": fpath.rsplit("/", 1)[-1].rsplit("\\", 1)[-1][:42],
            "subtitle": fpath[:70],
            "url": url,
        })
        if len(cards) >= max_cards:
            break

    return cards[:max_cards]


def render_smart_cards_html(cards: list[dict[str, str]] | None) -> str:
    """Рендер Smart-карточек в компактный безопасный HTML для QTextBrowser."""
    if not cards:
        return ""
    items: list[str] = []
    for c in cards[:4]:
        if not isinstance(c, dict) or not c.get("url"):
            continue
        badge = html.escape(str(c.get("badge") or "✦"))
        title = html.escape(str(c.get("title") or "Действие"))
        sub = html.escape(str(c.get("subtitle") or ""))
        url = html.escape(str(c.get("url") or ""), quote=True)
        items.append(
            f'<div style="margin:4px 0 0 0; padding:6px 10px; '
            f'background:rgba(45,212,191,0.08); border:1px solid rgba(45,212,191,0.28); '
            f'border-radius:8px; font-size:11px;">'
            f'<a href="{url}" style="color:#e4c5fb; text-decoration:none; font-weight:700;">'
            f'{badge} {title}</a>'
            + (f' <span style="color:#b5a4c0;">— {sub}</span>' if sub else "")
            + "</div>"
        )
    return "".join(items)

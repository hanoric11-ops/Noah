"""Генератор самодостаточных интерактивных HTML-артефактов для Ноя.

Вдохновлено шаблоном интерактивных отчётов dev-3.0 (Apache-2.0): единая
оффлайн-HTML-оболочка без внешних зависимостей для отчётов ``bug_hunters``,
аудитов безопасности, код-ревью и сводок. Поддерживает:
  • переключение светлой/тёмной темы и масштаба шрифта (``A−`` / ``A+``);
  • KPI-карточки с быстрым фильтром по серьёзности;
  • сортируемые по клику и фильтруемые таблицы находок;
  • сворачиваемые разделы (код/дифф/детали) с подсветкой строк;
  • инлайн-комментирование выделенного текста и копирование ревью-замечаний;
  • экспорт артефакта и исходников в безопасный ZIP (``safe_zip_write``).
"""
from __future__ import annotations

import html
import json
import time
import zipfile
from pathlib import Path
from typing import Any

from noah.atomic_io import atomic_write_text
from noah.paths import app_data_dir, safe_zip_write


def artifacts_dir() -> Path:
    """Каталог для сохранённых HTML/ZIP-артефактов Ноя."""
    d = Path(app_data_dir()) / "artifacts"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _safe_json_for_script(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False).replace("</", "<\\/")


def _esc(val: Any) -> str:
    return html.escape(str(val if val is not None else ""), quote=True)


_SEVERITY_LABELS = {
    "critical": ("Критично", "sev-crit"),
    "high": ("Высокий", "sev-high"),
    "medium": ("Средний", "sev-med"),
    "low": ("Низкий", "sev-low"),
    "info": ("Инфо", "sev-info"),
}


def build_html_artifact(
    *,
    title: str,
    subtitle: str = "",
    badge: str = "Отчёт Ноя",
    kpis: list[dict[str, Any]] | None = None,
    findings: list[dict[str, Any]] | None = None,
    sections: list[dict[str, Any]] | None = None,
    source_code: str = "",
    source_label: str = "Проверяемый код / Diff",
    out_path: str | Path | None = None,
    default_theme: str = "dark",
) -> Path:
    """Собрать самодостаточный интерактивный HTML-файл и атомарно записать его на диск."""
    kpis = list(kpis or [])
    findings = list(findings or [])
    sections = list(sections or [])

    stamp = time.strftime("%Y%m%d_%H%M%S")
    if out_path is None:
        target = artifacts_dir() / f"artifact_{stamp}.html"
    else:
        target = Path(out_path)

    kpi_html_parts: list[str] = []
    for k in kpis:
        lbl = _esc(k.get("label", ""))
        val = _esc(k.get("value", ""))
        sub = _esc(k.get("sub", ""))
        sev_filter = _esc(k.get("filter_severity", ""))
        tone = _esc(k.get("tone", ""))
        cls = "kpi-card" + (f" tone-{tone}" if tone else "") + (" clickable" if sev_filter else "")
        data_attr = f' data-filter-sev="{sev_filter}"' if sev_filter else ""
        sub_html = f'<div class="kpi-sub">{sub}</div>' if sub else ""
        kpi_html_parts.append(
            f'<div class="{cls}"{data_attr}>'
            f'<div class="kpi-label">{lbl}</div>'
            f'<div class="kpi-val">{val}</div>'
            f"{sub_html}</div>"
        )

    rows_html_parts: list[str] = []
    for idx, f in enumerate(findings, 1):
        sev_raw = str(f.get("severity") or "info").lower().strip()
        sev_title, sev_cls = _SEVERITY_LABELS.get(sev_raw, (sev_raw.upper() or "Инфо", "sev-info"))
        file_ref = _esc(f.get("file") or "—")
        line_num = f.get("line")
        loc = f"{file_ref}:{int(line_num)}" if isinstance(line_num, int) and line_num > 0 else file_ref
        cat = _esc(f.get("category") or f.get("hunter") or "Проверка")
        msg = _esc(f.get("title") or f.get("message") or "")
        detail = _esc(f.get("detail") or f.get("recommendation") or "")
        votes = int(f.get("votes") or 1)
        search_blob = _esc(f"{sev_title} {loc} {cat} {msg} {detail}".lower())
        rows_html_parts.append(
            f'<tr class="finding-row" data-sev="{_esc(sev_raw)}" data-search="{search_blob}">'
            f'<td class="col-num">{idx}</td>'
            f'<td data-sort="{_esc(sev_raw)}"><span class="sev-pill {sev_cls}">{_esc(sev_title)}</span></td>'
            f'<td class="col-loc" data-sort="{loc}"><code>{loc}</code></td>'
            f'<td>{_esc(cat)}</td>'
            f'<td><div class="f-title">{msg}</div>'
            + (f'<div class="f-detail">{detail}</div>' if detail else "")
            + "</td>"
            f'<td class="col-votes" data-sort="{votes}">{votes}</td>'
            "</tr>"
        )

    sections_html_parts: list[str] = []
    for idx, sec in enumerate(sections):
        stitle = _esc(sec.get("title") or f"Раздел {idx + 1}")
        sbody = str(sec.get("text") or "")
        is_code = bool(sec.get("is_code"))
        opened = " open" if sec.get("open", idx == 0) else ""
        body_inner = (
            f'<pre class="code-block"><code>{_esc(sbody)}</code></pre>'
            if is_code
            else f'<div class="sec-text">{_esc(sbody).replace(chr(10), "<br>")}</div>'
        )
        sections_html_parts.append(
            f'<details class="card-section"{opened}>'
            f'<summary class="sec-summary">{stitle}</summary>'
            f'<div class="sec-body">{body_inner}</div>'
            "</details>"
        )

    source_block_html = ""
    if source_code:
        numbered_lines = []
        for lno, raw_line in enumerate(source_code.splitlines(), 1):
            numbered_lines.append(
                f'<div class="src-line" data-line="{lno}">'
                f'<span class="ln">{lno}</span>'
                f'<span class="lc">{_esc(raw_line) or " "}</span>'
                "</div>"
            )
        source_block_html = (
            '<details class="card-section" open>'
            f'<summary class="sec-summary">{_esc(source_label)} ({len(source_code.splitlines())} строк)</summary>'
            f'<div class="sec-body src-wrap" id="source-viewer">{"".join(numbered_lines)}</div>'
            "</details>"
        )

    theme_cls = "theme-light" if str(default_theme).lower() == "light" else "theme-dark"
    generated_at = time.strftime("%Y-%m-%d %H:%M:%S")

    findings_block = (
        '<section class="card">'
        '<div class="table-toolbar">'
        '<input id="filter-input" type="search" placeholder="Фильтр по файлу, описанию, категории…" />'
        '<div class="sev-chips" id="sev-chips">'
        '<button type="button" class="chip active" data-sev="all">Все</button>'
        '<button type="button" class="chip" data-sev="critical">Критично</button>'
        '<button type="button" class="chip" data-sev="high">Высокий</button>'
        '<button type="button" class="chip" data-sev="medium">Средний</button>'
        '<button type="button" class="chip" data-sev="low">Низкий</button>'
        "</div>"
        "</div>"
        '<div class="table-scroll">'
        '<table id="findings-table">'
        "<thead><tr>"
        '<th data-col="0" data-num="1">#</th>'
        '<th data-col="1">Уровень</th>'
        '<th data-col="2">Место</th>'
        '<th data-col="3">Источник</th>'
        '<th data-col="4">Описание</th>'
        '<th data-col="5" data-num="1">Голоса</th>'
        "</tr></thead>"
        f'<tbody>{"".join(rows_html_parts)}</tbody>'
        "</table></div>"
        "</section>"
        if findings
        else '<section class="card empty-note">Находок по фильтрам нет — всё чисто.</section>'
    )

    doc = f"""<!DOCTYPE html>
<html lang="ru">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>{_esc(title)}</title>
<style>
:root {{
  --bg: #0f1219; --surface: #171c26; --surface-2: #1e2533; --border: #2a3346;
  --text: #e6ebf5; --muted: #98a4bd; --accent: #5b8cff; --accent-2: #34d399;
  --crit: #f87171; --high: #fb923c; --med: #facc15; --low: #60a5fa; --info: #94a3b8;
  --font-scale: 1;
}}
body.theme-light {{
  --bg: #f4f6fb; --surface: #ffffff; --surface-2: #eef2f9; --border: #d5deec;
  --text: #151b26; --muted: #5a667d; --accent: #2f6bff; --accent-2: #059669;
  --crit: #dc2626; --high: #ea580c; --med: #ca8a04; --low: #2563eb; --info: #64748b;
}}
* {{ box-sizing: border-box; }}
body {{
  margin: 0; font-family: "Segoe UI", system-ui, -apple-system, sans-serif;
  background: var(--bg); color: var(--text);
  font-size: calc(14px * var(--font-scale)); line-height: 1.5;
}}
.topbar {{
  position: sticky; top: 0; z-index: 20;
  display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 10px;
  padding: 12px 20px; background: var(--surface); border-bottom: 1px solid var(--border);
}}
.title-wrap {{ display: flex; flex-direction: column; gap: 2px; }}
.badge {{
  display: inline-block; width: fit-content; font-size: 11px; font-weight: 600;
  padding: 2px 8px; border-radius: 999px; background: var(--surface-2);
  color: var(--accent); border: 1px solid var(--border);
}}
h1 {{ margin: 2px 0 0; font-size: 1.25em; font-weight: 700; }}
.subtitle {{ color: var(--muted); font-size: 0.88em; }}
.controls {{ display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }}
.btn {{
  border: 1px solid var(--border); background: var(--surface-2); color: var(--text);
  padding: 6px 10px; border-radius: 8px; cursor: pointer; font-size: 0.85em;
}}
.btn:hover {{ border-color: var(--accent); }}
.btn.primary {{ background: var(--accent); color: #fff; border-color: var(--accent); }}
.container {{ max-width: 1240px; margin: 0 auto; padding: 18px 20px 64px; display: flex; flex-direction: column; gap: 16px; }}
.kpi-grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(175px, 1fr)); gap: 10px; }}
.kpi-card {{
  background: var(--surface); border: 1px solid var(--border); border-radius: 10px; padding: 12px 14px;
}}
.kpi-card.clickable {{ cursor: pointer; }}
.kpi-card.clickable:hover {{ border-color: var(--accent); }}
.kpi-label {{ color: var(--muted); font-size: 0.82em; }}
.kpi-val {{ font-size: 1.5em; font-weight: 700; margin-top: 2px; }}
.kpi-sub {{ color: var(--muted); font-size: 0.78em; margin-top: 2px; }}
.tone-crit .kpi-val {{ color: var(--crit); }}
.tone-ok .kpi-val {{ color: var(--accent-2); }}
.tone-warn .kpi-val {{ color: var(--high); }}
.card, .card-section {{
  background: var(--surface); border: 1px solid var(--border); border-radius: 10px; overflow: hidden;
}}
.empty-note {{ padding: 18px; color: var(--muted); text-align: center; }}
.table-toolbar {{
  display: flex; flex-wrap: wrap; gap: 10px; align-items: center; justify-content: space-between;
  padding: 12px 14px; border-bottom: 1px solid var(--border);
}}
#filter-input {{
  flex: 1 1 260px; min-width: 200px; padding: 7px 10px; border-radius: 8px;
  border: 1px solid var(--border); background: var(--bg); color: var(--text);
}}
.sev-chips {{ display: flex; flex-wrap: wrap; gap: 6px; }}
.chip {{
  padding: 4px 10px; border-radius: 999px; border: 1px solid var(--border);
  background: var(--surface-2); color: var(--text); cursor: pointer; font-size: 0.82em;
}}
.chip.active {{ background: var(--accent); color: #fff; border-color: var(--accent); }}
.table-scroll {{ overflow-x: auto; }}
table {{ width: 100%; border-collapse: collapse; }}
th, td {{ padding: 9px 12px; text-align: left; border-bottom: 1px solid var(--border); vertical-align: top; }}
th {{ background: var(--surface-2); cursor: pointer; user-select: none; font-size: 0.84em; color: var(--muted); }}
th:hover {{ color: var(--text); }}
.col-num, .col-votes {{ width: 64px; text-align: center; color: var(--muted); }}
.col-loc code {{ font-family: "Cascadia Code", Consolas, monospace; font-size: 0.86em; color: var(--accent); }}
.f-title {{ font-weight: 600; }}
.f-detail {{ color: var(--muted); font-size: 0.88em; margin-top: 3px; }}
.sev-pill {{
  display: inline-block; padding: 2px 8px; border-radius: 999px; font-size: 0.78em; font-weight: 600;
}}
.sev-crit {{ background: rgba(248,113,113,0.18); color: var(--crit); }}
.sev-high {{ background: rgba(251,146,60,0.18); color: var(--high); }}
.sev-med {{ background: rgba(250,204,21,0.18); color: var(--med); }}
.sev-low {{ background: rgba(96,165,250,0.18); color: var(--low); }}
.sev-info {{ background: rgba(148,163,184,0.18); color: var(--info); }}
.sec-summary {{
  padding: 12px 14px; font-weight: 600; cursor: pointer; background: var(--surface-2);
  border-bottom: 1px solid var(--border);
}}
.sec-body {{ padding: 14px; }}
.code-block, .src-wrap {{
  margin: 0; font-family: "Cascadia Code", Consolas, monospace; font-size: 0.88em;
  overflow-x: auto; background: var(--bg); padding: 10px; border-radius: 8px; border: 1px solid var(--border);
}}
.src-line {{ display: flex; gap: 12px; white-space: pre; }}
.src-line:hover {{ background: var(--surface-2); }}
.ln {{ min-width: 40px; text-align: right; color: var(--muted); user-select: none; }}
.review-tray {{
  background: var(--surface); border: 1px solid var(--border); border-radius: 10px; padding: 14px;
}}
.review-header {{ display: flex; justify-content: space-between; align-items: center; gap: 8px; flex-wrap: wrap; }}
.review-list {{ margin: 10px 0 0; padding: 0; list-style: none; display: flex; flex-direction: column; gap: 8px; }}
.review-item {{
  background: var(--bg); border: 1px solid var(--border); border-radius: 8px; padding: 8px 10px;
  display: flex; justify-content: space-between; gap: 10px; align-items: flex-start;
}}
.review-quote {{ color: var(--accent); font-size: 0.84em; font-family: monospace; }}
.sel-popover {{
  position: fixed; z-index: 50; display: none; padding: 6px 10px; border-radius: 8px;
  background: var(--accent); color: #fff; font-size: 12px; font-weight: 600;
  cursor: pointer; box-shadow: 0 6px 20px rgba(0,0,0,0.35); border: none;
}}
.footer-meta {{ color: var(--muted); font-size: 0.8em; text-align: right; }}
</style>
</head>
<body class="{theme_cls}">
<header class="topbar">
  <div class="title-wrap">
    <span class="badge">{_esc(badge)}</span>
    <h1>{_esc(title)}</h1>
    {f'<div class="subtitle">{_esc(subtitle)}</div>' if subtitle else ''}
  </div>
  <div class="controls">
    <button type="button" class="btn" id="btn-font-dec" title="Уменьшить шрифт">A−</button>
    <button type="button" class="btn" id="btn-font-inc" title="Увеличить шрифт">A+</button>
    <button type="button" class="btn" id="btn-theme" title="Светлая / тёмная тема">🌙 / ☀️</button>
    <button type="button" class="btn primary" id="btn-copy-review" title="Скопировать все замечания для отправки Ною">📋 Копировать ревью</button>
  </div>
</header>

<main class="container">
  {f'<section class="kpi-grid">{"".join(kpi_html_parts)}</section>' if kpi_html_parts else ''}
  {findings_block}
  {"".join(sections_html_parts)}
  {source_block_html}
  <section class="review-tray">
    <div class="review-header">
      <strong>💬 Замечания по отчёту (выделите любой текст мышью, чтобы добавить)</strong>
      <span id="review-count" class="subtitle">0 замечаний</span>
    </div>
    <ul id="review-list" class="review-list"></ul>
  </section>
  <div class="footer-meta">Сформировано Ноем · {_esc(generated_at)}</div>
</main>

<button type="button" id="sel-popover" class="sel-popover">💬 Комментировать выделение</button>

<script>
(function() {{
  let fontScale = 1.0;
  const body = document.body;
  document.getElementById('btn-theme').addEventListener('click', () => {{
    body.classList.toggle('theme-light');
    body.classList.toggle('theme-dark');
  }});
  document.getElementById('btn-font-dec').addEventListener('click', () => {{
    fontScale = Math.max(0.8, +(fontScale - 0.1).toFixed(2));
    document.documentElement.style.setProperty('--font-scale', fontScale);
  }});
  document.getElementById('btn-font-inc').addEventListener('click', () => {{
    fontScale = Math.min(1.6, +(fontScale + 0.1).toFixed(2));
    document.documentElement.style.setProperty('--font-scale', fontScale);
  }});

  let activeSev = 'all';
  const filterInput = document.getElementById('filter-input');
  const rows = Array.from(document.querySelectorAll('#findings-table tbody tr'));
  function applyFilters() {{
    const q = (filterInput ? filterInput.value : '').trim().toLowerCase();
    for (const r of rows) {{
      const sevOk = (activeSev === 'all') || (r.dataset.sev === activeSev);
      const qOk = !q || (r.dataset.search || '').includes(q);
      r.style.display = (sevOk && qOk) ? '' : 'none';
    }}
  }}
  if (filterInput) filterInput.addEventListener('input', applyFilters);
  document.querySelectorAll('#sev-chips .chip').forEach(ch => {{
    ch.addEventListener('click', () => {{
      document.querySelectorAll('#sev-chips .chip').forEach(c => c.classList.remove('active'));
      ch.classList.add('active');
      activeSev = ch.dataset.sev || 'all';
      applyFilters();
    }});
  }});
  document.querySelectorAll('.kpi-card[data-filter-sev]').forEach(card => {{
    card.addEventListener('click', () => {{
      const sev = card.dataset.filterSev || 'all';
      const chip = document.querySelector('#sev-chips .chip[data-sev="' + sev + '"]');
      if (chip) chip.click();
    }});
  }});

  const table = document.getElementById('findings-table');
  if (table) {{
    let sortDir = 1;
    table.querySelectorAll('th[data-col]').forEach(th => {{
      th.addEventListener('click', () => {{
        const col = Number(th.dataset.col);
        const isNum = th.dataset.num === '1';
        sortDir = -sortDir;
        const tbody = table.querySelector('tbody');
        const sorted = rows.slice().sort((a, b) => {{
          const ca = a.children[col], cb = b.children[col];
          const va = (ca.dataset.sort || ca.textContent || '').trim();
          const vb = (cb.dataset.sort || cb.textContent || '').trim();
          if (isNum) return (Number(va) - Number(vb)) * sortDir;
          return va.localeCompare(vb, 'ru') * sortDir;
        }});
        sorted.forEach(r => tbody.appendChild(r));
      }});
    }});
  }}

  const comments = [];
  const reviewList = document.getElementById('review-list');
  const reviewCount = document.getElementById('review-count');
  const pop = document.getElementById('sel-popover');
  let pendingQuote = '';

  function renderComments() {{
    reviewCount.textContent = comments.length + ' замечаний';
    reviewList.innerHTML = '';
    comments.forEach((item, idx) => {{
      const li = document.createElement('li');
      li.className = 'review-item';
      const left = document.createElement('div');
      const q = document.createElement('div');
      q.className = 'review-quote';
      q.textContent = '«' + item.quote + '»';
      const note = document.createElement('div');
      note.textContent = item.note;
      left.appendChild(q);
      left.appendChild(note);
      const del = document.createElement('button');
      del.type = 'button';
      del.className = 'btn';
      del.textContent = '✕';
      del.addEventListener('click', () => {{ comments.splice(idx, 1); renderComments(); }});
      li.appendChild(left);
      li.appendChild(del);
      reviewList.appendChild(li);
    }});
  }}

  document.addEventListener('mouseup', (ev) => {{
    if (ev.target === pop) return;
    const sel = window.getSelection ? window.getSelection() : null;
    const txt = sel ? sel.toString().trim() : '';
    if (txt.length >= 3) {{
      pendingQuote = txt.slice(0, 220);
      pop.style.left = Math.min(window.innerWidth - 220, Math.max(12, ev.clientX)) + 'px';
      pop.style.top = Math.max(12, ev.clientY - 38) + 'px';
      pop.style.display = 'block';
    }} else {{
      pop.style.display = 'none';
    }}
  }});

  pop.addEventListener('click', () => {{
    pop.style.display = 'none';
    if (!pendingQuote) return;
    const note = window.prompt('Замечание к фрагменту:\\n«' + pendingQuote + '»', '');
    if (note && note.trim()) {{
      comments.push({{ quote: pendingQuote, note: note.trim() }});
      renderComments();
    }}
  }});

  document.getElementById('btn-copy-review').addEventListener('click', async () => {{
    const lines = comments.map((c, i) => (i + 1) + '. [' + c.quote + '] -> ' + c.note);
    const out = lines.length ? 'Замечания по отчёту:\\n' + lines.join('\\n') : 'Замечаний пока нет.';
    try {{
      await navigator.clipboard.writeText(out);
      alert('Скопировано в буфер обмена (' + comments.length + ')');
    }} catch (e) {{
      window.prompt('Скопируйте замечания:', out);
    }}
  }});
}})();
</script>
</body>
</html>
"""
    return atomic_write_text(target, doc, encoding="utf-8")


def build_bug_hunters_artifact(result: dict[str, Any], out_path: str | Path | None = None) -> Path:
    """Собрать интерактивный HTML-отчёт для результатов ``run_bug_hunters``."""
    findings = list(result.get("findings") or [])
    crit = sum(1 for f in findings if str(f.get("severity") or "").lower() == "critical")
    high = sum(1 for f in findings if str(f.get("severity") or "").lower() == "high")
    med = sum(1 for f in findings if str(f.get("severity") or "").lower() == "medium")
    hunters_count = int(result.get("hunters_count") or len(result.get("hunters") or []))

    kpis = [
        {"label": "Охотников", "value": hunters_count, "sub": "параллельный read-only поиск"},
        {"label": "Всего находок", "value": len(findings), "filter_severity": "all"},
        {
            "label": "Критичные",
            "value": crit,
            "tone": "crit" if crit else "ok",
            "filter_severity": "critical",
        },
        {
            "label": "Высокий риск",
            "value": high,
            "tone": "warn" if high else "ok",
            "filter_severity": "high",
        },
        {"label": "Средний риск", "value": med, "filter_severity": "medium"},
    ]
    sections = []
    for h in result.get("hunters") or []:
        sections.append({
            "title": f"Охотник #{h.get('seed', '?')} · {h.get('area_name', '')} ({h.get('style_name', '')})",
            "text": str(h.get("notes") or f"Найдено находок: {h.get('findings_count', 0)}"),
            "open": False,
        })
    target_label = str(result.get("target") or "код")
    return build_html_artifact(
        title=f"Охота за багами: {target_label}",
        subtitle=str(result.get("summary_line") or f"Объединённый отчёт {hunters_count} независимых проходов"),
        badge="Bug Hunters · Read-Only",
        kpis=kpis,
        findings=findings,
        sections=sections,
        source_code=str(result.get("source_code") or ""),
        source_label=f"Исходник / Diff ({target_label})",
        out_path=out_path,
    )


def build_security_audit_artifact(report: dict[str, Any], out_path: str | Path | None = None) -> Path:
    """Собрать интерактивный HTML-артефакт по отчёту аудита безопасности Ноя."""
    findings = []
    for item in report.get("findings") or []:
        if isinstance(item, dict):
            findings.append(item)
        else:
            findings.append({"severity": "medium", "title": str(item), "category": "Аудит"})
    score = report.get("score", "—")
    kpis = [
        {"label": "Оценка", "value": score, "tone": "ok" if isinstance(score, int) and score >= 80 else "warn"},
        {"label": "Находок", "value": len(findings), "filter_severity": "all"},
    ]
    return build_html_artifact(
        title=str(report.get("title") or "Аудит безопасности Ноя"),
        subtitle=str(report.get("summary") or ""),
        badge="Security Audit",
        kpis=kpis,
        findings=findings,
        sections=[{"title": "Сводка", "text": str(report.get("summary") or "Готово."), "open": True}],
        out_path=out_path,
    )


def export_artifact_zip(html_path: str | Path, extra_files: list[str | Path] | None = None) -> Path:
    """Упаковать HTML-артефакт (и опциональные файлы) в безопасный ZIP-архив."""
    src = Path(html_path)
    zip_path = src.with_suffix(".zip")
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        if src.is_file():
            safe_zip_write(zf, src, arcname=src.name)
        for ep in extra_files or []:
            p = Path(ep)
            if p.is_file():
                safe_zip_write(zf, p, arcname=p.name)
    return zip_path

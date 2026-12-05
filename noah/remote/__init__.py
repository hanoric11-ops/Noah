"""Мобильный ассистент Ноя (t3code — интеграция «пульт с телефона»).

Полноценный ассистент на телефоне, не просто пульт: общая память с ПК,
адаптация под железо и привычки, самосовершенствование.

Локальный HTTP-сервер (без внешних зависимостей) + шины Ноя:
- диалог с Ноем (чат идёт в шины ядра — как от панели, DLP + надзиратель);
- общая память: факты и размышления Разума — одна база для ПК и телефона;
- адаптация под железо: профиль устройства (телефон/планшет/десктоп),
  краткий режим ответов, лимит длины, голосовой ввод (Web Speech API);
- быстрые команды (один тап) и список действий;
- привычки: использование телефона (вопросы, действия) записывается в
  Разум — отчёты-размышления и факты о привычках (видны на ПК и
  телефоне, учитываются в саморазвитии).

Безопасность:
- сервер слушает локальную сеть (0.0.0.0 на заданном порту);
- токен-аутентификация (токен шины, data/noah.token);
- действия с риском confirm требуют явного confirmed (тап — подтверждение);
- чат проходит через ядро — DLP-фильтры и надзиратель применяются.

Запуск: RemoteServer(port=...) — start()/stop(). В build: python -m noah.remote.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

from noah import __version__
from noah.bus import BusClient
from noah.actions import REGISTRY
from noah.paths import app_data_dir
from noah.remote.adaptive import UsageTracker, device_profile

DEFAULT_PORT = 8800
CHAT_WAIT_S = 30.0
MAX_SHARE_BYTES = 25 * 1024 * 1024
MAX_SHARE_FILES = 100
_FORBIDDEN_SHARE_EXTS = {
    ".exe", ".bat", ".cmd", ".ps1", ".vbs", ".js", ".jse", ".wsf",
    ".scr", ".msi", ".dll", ".sys", ".com", ".pif", ".sh", ".hta",
}


def _share_dir() -> Path:
    d = Path(app_data_dir()) / "share"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _office_dir() -> Path:
    d = Path(app_data_dir()) / "office"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _safe_office_path(raw_name: str) -> Path | None:
    """Безопасный путь офисного документа (внутри data/office/ или Documents)."""
    txt = str(raw_name or "").strip()
    if not txt:
        return None
    if os.path.isabs(txt):
        try:
            from noah.actions.office import _safe_path
            return _safe_path(txt)
        except Exception:
            return None
    name = os.path.basename(txt.replace("\\", "/")).strip()
    if not name or name in (".", "..") or name.startswith("."):
        return None
    ext = os.path.splitext(name)[1].lower()
    if ext not in (".csv", ".xlsx", ".docx", ".md", ".txt"):
        return None
    return _office_dir() / name


def list_office_files() -> list[dict]:
    """Список таблиц и документов в data/office/."""
    odir = _office_dir()
    items = []
    for entry in sorted(odir.iterdir(), key=lambda p: p.name.lower()):
        if not entry.is_file() or entry.name.startswith("."):
            continue
        ext = entry.suffix.lower()
        if ext not in (".csv", ".xlsx", ".docx", ".md", ".txt"):
            continue
        st = entry.stat()
        kind = "sheet" if ext in (".csv", ".xlsx") else "doc"
        items.append({"name": entry.name, "path": str(entry), "kind": kind, "size": int(st.st_size)})
    return items


def read_office_document(raw_path: str) -> dict:
    """Прочитать таблицу (.csv/.xlsx) как rows или документ (.docx/.md/.txt) как text."""
    p = _safe_office_path(raw_path)
    if p is None:
        return {"ok": False, "message": "Недопустимый путь/формат (разрешены: .csv, .xlsx, .docx, .md, .txt)."}
    if not p.is_file():
        return {"ok": False, "message": f"Файл «{p.name}» не найден."}
    ext = p.suffix.lower()
    if ext == ".csv":
        import csv
        with p.open("r", encoding="utf-8-sig", newline="") as f:
            rows = list(csv.reader(f))
        return {"ok": True, "kind": "sheet", "name": p.name, "path": str(p), "rows": rows or [["" for _ in range(5)] for _ in range(6)]}
    if ext == ".xlsx":
        try:
            import openpyxl
            wb = openpyxl.load_workbook(str(p), data_only=False)
            ws = wb.active
            rows = [[("" if c is None else str(c)) for c in row] for row in ws.iter_rows(values_only=True)]
            wb.close()
            return {"ok": True, "kind": "sheet", "name": p.name, "path": str(p), "rows": rows or [["" for _ in range(5)] for _ in range(6)]}
        except Exception as exc:
            return {"ok": False, "message": f"Ошибка чтения xlsx: {exc}"}
    if ext == ".docx":
        try:
            from noah.actions.office import read_office
            txt = str(read_office(str(p), max_chars=25000) or "")
            return {"ok": True, "kind": "doc", "name": p.name, "path": str(p), "text": txt}
        except Exception as exc:
            return {"ok": False, "message": f"Ошибка чтения docx: {exc}"}
    return {"ok": True, "kind": "doc", "name": p.name, "path": str(p), "text": p.read_text(encoding="utf-8", errors="replace")}


def save_office_document(raw_path: str, *, rows: list | None = None, text: str | None = None) -> dict:
    """Сохранить таблицу (.csv/.xlsx) или документ (.docx/.md/.txt)."""
    p = _safe_office_path(raw_path)
    if p is None:
        return {"ok": False, "message": "Недопустимый путь/формат (разрешены: .csv, .xlsx, .docx, .md, .txt)."}
    p.parent.mkdir(parents=True, exist_ok=True)
    ext = p.suffix.lower()
    if ext == ".csv":
        import csv
        grid = rows if isinstance(rows, list) else []
        with p.open("w", encoding="utf-8", newline="") as f:
            csv.writer(f).writerows([[str(c or "") for c in r] for r in grid])
        return {"ok": True, "name": p.name, "path": str(p), "message": f"Таблица «{p.name}» сохранена."}
    if ext == ".xlsx":
        try:
            import openpyxl
            wb = openpyxl.Workbook()
            ws = wb.active
            for r in (rows if isinstance(rows, list) else []):
                ws.append([("" if c is None else c) for c in r])
            wb.save(str(p))
            return {"ok": True, "name": p.name, "path": str(p), "message": f"Excel «{p.name}» сохранён."}
        except Exception as exc:
            return {"ok": False, "message": f"Ошибка записи xlsx: {exc}"}
    if ext == ".docx":
        try:
            from noah.actions.office import write_word
            msg = write_word(str(p), str(text or ""))
            return {"ok": True, "name": p.name, "path": str(p), "message": msg}
        except Exception as exc:
            return {"ok": False, "message": f"Ошибка записи docx: {exc}"}
    p.write_text(str(text or ""), encoding="utf-8")
    return {"ok": True, "name": p.name, "path": str(p), "message": f"Документ «{p.name}» сохранён."}


def _safe_share_name(raw_name: str) -> tuple[bool, str, str]:
    """Нормализовать имя файла для локального LAN-обмена (PairDrop)."""
    name = os.path.basename(str(raw_name or "").replace("\\", "/")).strip()
    if not name or name in (".", "..") or name.startswith("."):
        return False, "", "Недопустимое имя файла."
    # Разрешаем только безопасные символы и кириллицу/латиницу
    cleaned = re.sub(r"[^A-Za-zА-Яа-яЁё0-9._\-\s()]", "_", name).strip()
    if not cleaned or cleaned in (".", ".."):
        return False, "", "Имя файла пустое после нормализации."
    ext = os.path.splitext(cleaned)[1].lower()
    if ext in _FORBIDDEN_SHARE_EXTS:
        return False, "", f"Расширение «{ext}» запрещено политикой LAN-обмена."
    return True, cleaned[:120], ""


def list_shared_files() -> list[dict]:
    """Список файлов в локальной папке LAN-обмена data/share/."""
    sdir = _share_dir()
    items = []
    for entry in sorted(sdir.iterdir(), key=lambda p: p.name.lower()):
        if not entry.is_file() or entry.name.startswith("."):
            continue
        try:
            st = entry.stat()
            h = hashlib.sha256()
            with entry.open("rb") as fh:
                for chunk in iter(lambda: fh.read(65536), b""):
                    h.update(chunk)
            items.append({
                "name": entry.name,
                "size": int(st.st_size),
                "mtime": round(float(st.st_mtime), 2),
                "sha256": h.hexdigest()[:16],
            })
        except OSError:
            continue
    return items


class _RemoteState:
    """Состояние мобильного ассистента: шина + ожидание ответа + привычки."""

    def __init__(self, bus_url: str, token: str):
        self.bus = BusClient(bus_url, "remote", on_message=self._on_bus)
        self._pending: dict[str, dict] = {}
        self._lock = threading.Lock()
        self._ready = threading.Event()
        self._token = token
        # привычки телефонного использования → общая память (Разум)
        self.usage = UsageTracker(mind=None)
        self._profile = device_profile()  # дефолтный профиль устройства

    def set_device_profile(self, profile: dict) -> None:
        self._profile = profile

    def start(self) -> None:
        self.bus.start()
        # дожидаемся подключения к шине (с тайм-аутом)
        for _ in range(50):
            if self.bus.connected:
                break
            time.sleep(0.1)
        self._ready.set()

    def stop(self) -> None:
        self.bus.stop()

    def _on_bus(self, msg: dict) -> None:
        mtype = str(msg.get("type", ""))
        if mtype in ("chat.assistant", "chat.status"):
            rid = str(msg.get("rid", ""))
            with self._lock:
                pend = self._pending.get(rid)
            if pend is not None:
                pend["msg"] = msg
                pend["done"].set()

    def send_mind(self, action: str, **kw) -> dict:
        """Команда в Разум через шины (общая память ПК + телефон)."""
        self.bus.send({"type": "mind", "content": {"action": action, **kw}})
        return {"status": "sent"}

    def record_usage(self, kind: str, detail: str = "") -> dict:
        """Записать привычку телефонного использования и сбросить в Разум."""
        self.usage.record(kind, detail)
        st = self.usage._flush_if_due(force=True)
        if st.get("ok"):
            report = st.get("report", "")
            # отчёт привычек в общую память (видно и на ПК)
            self.send_mind("reflection_add", kind="mobile_usage",
                           title="Мобильное использование", body=report)
            self.send_mind("remember_mobile",
                           content=f"Привычки на телефоне: {report}",
                           topic="мобильные привычки", kind="привычка",
                           importance=2, source="самосовершенствование")
            return st
        return {"ok": False, "buffered": self.usage.stats()["buffered"]}

    def ask_chat(self, text: str, rid: str) -> dict:
        """Отправить чат и подождать ответа (с тайм-аутом)."""
        done = threading.Event()
        with self._lock:
            self._pending[rid] = {"done": done, "msg": None}
        # channel=mobile — ядро подставляет краткий режим (адаптация)
        self.bus.send({"type": "chat.user", "text": text, "rid": rid,
                       "channel": "mobile"})
        if done.wait(CHAT_WAIT_S):
            with self._lock:
                p = self._pending.pop(rid, {})
            m = p.get("msg") or {}
            if m.get("type") == "chat.assistant":
                answer = str(m.get("text", ""))
                # адаптация под железо: обрезка длинных ответов для телефона
                max_chars = int(self._profile.get("max_chars", 900))
                if self._profile.get("concise") and len(answer) > max_chars:
                    answer = answer[:max_chars].rstrip() + "…"
                return {"ok": True, "answer": answer,
                        "brain": m.get("brain", ""),
                        "device": self._profile.get("device", "")}
            return {"ok": True, "answer": ""}
        with self._lock:
            self._pending.pop(rid, None)
        return {"ok": False, "answer": "Ной не ответил за 30 с — проверьте, "
                                      "что ядро работает."}

    def run_action(self, name: str, args: dict, confirmed: bool) -> str:
        """Выполнить действие из registry."""
        act = REGISTRY.get(str(name))
        if act is None:
            return f"Неизвестное действие: {name}"
        if act.risk_for(args or {}) == "confirm" and not confirmed:
            return (f"Действие «{name}» требует подтверждения — нажмите "
                    "подтверждение на телефоне (confirmed).")
        try:
            return str(act.func(**(args or {})))
        except TypeError as e:
            return f"Неверные параметры для «{name}»: {e}"
        except Exception as e:
            return f"Ошибка выполнения «{name}»: {e}"


def _html_page(token: str) -> str:
    """Мобильный / веб-ассистент Ноя: чат + личности + превью Appgen + память + голос."""
    return f"""<!DOCTYPE html>
<html lang="ru">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, maximum-scale=1">
<title>Ассистент Ной</title>
<style>
:root{{--bg:#0f1420;--fg:#e8ecf4;--acc:#4dabf7;--card:#1a2233;--ok:#34d399}}
*{{box-sizing:border-box}}
body{{margin:0 auto;font-family:system-ui,Segoe UI,Arial,sans-serif;background:var(--bg);color:var(--fg);padding:12px;max-width:720px}}
h1{{font-size:18px;color:var(--acc);margin:4px 0}}
#status{{font-size:12px;opacity:.8;margin:4px 0 10px}}
.tabs{{display:flex;gap:6px;flex-wrap:wrap;margin-bottom:10px}}
.tabs button{{padding:7px 12px;border-radius:10px;border:1px solid rgba(255,255,255,.1);background:var(--card);color:var(--fg);cursor:pointer;font-size:13px}}
.tabs button.active{{background:var(--acc);color:#08111f;border-color:var(--acc);font-weight:600}}
.card{{background:var(--card);border-radius:12px;padding:12px;margin-bottom:12px}}
.row{{display:flex;gap:8px;margin-top:8px;flex-wrap:wrap;align-items:center}}
#chat input{{flex:1;padding:12px;border-radius:22px;border:0;background:#0b1119;color:var(--fg);font-size:16px;min-width:160px}}
#chat button{{padding:12px 18px;border:0;border-radius:22px;background:var(--acc);color:#08111f;cursor:pointer;font-size:16px}}
#mic{{background:transparent;color:var(--acc);font-size:20px;border:0;cursor:pointer}}
#log{{margin-top:10px;font-size:15px;line-height:1.5;word-break:break-word;max-height:46vh;overflow-y:auto}}
#log .me{{color:var(--acc);text-align:right;margin:4px 0}}
#log .noah{{color:var(--fg);margin:4px 0}}
#log .sys{{opacity:.6;font-size:12px;text-align:center}}
#quick{{display:flex;flex-wrap:wrap;gap:8px}}
#quick button,.pill{{padding:8px 14px;border:0;border-radius:18px;background:#0b1119;color:var(--fg);cursor:pointer;font-size:13px}}
#memory{{font-size:13px;opacity:.85}}
select{{padding:8px 10px;border-radius:8px;border:1px solid rgba(255,255,255,.12);background:#0b1119;color:var(--fg);font-size:13px}}
iframe.preview{{width:100%;height:340px;border:1px solid rgba(255,255,255,.1);border-radius:10px;background:#090d16;margin-top:8px}}
.act{{display:flex;justify-content:space-between;align-items:center;gap:8px;padding:10px 0;border-bottom:1px solid rgba(255,255,255,.06)}}
.act b{{font-size:13px;font-weight:600}}
.act span{{font-size:11px;opacity:.7}}
.act button{{padding:6px 12px;border:0;border-radius:8px;background:var(--acc);color:#08111f;cursor:pointer;font-size:12px}}
.act button.danger{{background:#e03131;color:#fff}}
.hidden{{display:none}}
</style>
</head>
<body>
<h1>🧠 Ассистент Ной</h1>
<div id="status">подключение…</div>

<div class="tabs">
  <button id="tab-btn-chat" class="active" onclick="showTab('chat-tab', this)">Диалог</button>
  <button id="tab-btn-office" onclick="showTab('office-tab', this)">Офис (Univer)</button>
  <button id="tab-btn-apps" onclick="showTab('apps-tab', this)">Студия (Appgen)</button>
  <button id="tab-btn-share" onclick="showTab('share-tab', this)">Файлы (PairDrop)</button>
  <button id="tab-btn-actions" onclick="showTab('actions-tab', this)">Действия</button>
</div>

<div id="chat-tab">
  <div class="card" id="chat">
    <b>Диалог</b>
    <div id="log"><span style="opacity:.6">общая память с ПК — задайте вопрос…</span></div>
    <div class="row">
      <input id="q" type="text" placeholder="Спросите…" autocomplete="off">
      <button id="mic" title="Голосовой ввод">🎤</button>
      <button onclick="send()">Отпр.</button>
    </div>
  </div>

  <div class="card">
    <b>Личность (SillyTavern)</b>
    <div class="row">
      <select id="personaSel"><option value="">По умолчанию (обычный Ной)</option></select>
      <button class="pill" onclick="applyPersona()">Применить</button>
      <button class="pill" onclick="resetPersona()">Сбросить</button>
    </div>
  </div>

  <div class="card">
    <b>Быстрые команды</b>
    <div id="quick" style="margin-top:8px"></div>
  </div>

  <div class="card">
    <b>Общая память</b>
    <div id="memory" style="margin-top:6px">загрузка…</div>
  </div>
</div>

<div id="office-tab" class="hidden">
  <div class="card">
    <b>Локальный веб-офис Univer (Таблицы + Документы оффлайн)</b>
    <div class="row">
      <select id="offSel"><option value="">Выберите файл…</option></select>
      <input id="offNewName" type="text" placeholder="budget.csv или notes.md" style="flex:1;min-width:140px;padding:7px;border-radius:8px;border:1px solid rgba(255,255,255,.15);background:#0b1119;color:var(--fg)">
      <button class="pill" onclick="officeCreate()">+ Создать</button>
      <button class="pill" onclick="officeSave()">💾 Сохранить</button>
    </div>
    <div id="offNote" style="font-size:12px;opacity:.75;margin:6px 0">Поддерживаются формулы =SUM(A1:A5), =AVG(...), =MIN(...), =MAX(...) и файлы .csv/.xlsx/.docx/.md/.txt.</div>
    <div id="offSheetWrap" class="hidden" style="overflow:auto;max-height:52vh">
      <div class="row" style="margin-bottom:6px">
        <button class="pill" onclick="officeAddRow()">+ Строка</button>
        <button class="pill" onclick="officeAddCol()">+ Столбец</button>
      </div>
      <table id="offGrid" style="border-collapse:collapse;width:100%;font-size:13px"></table>
    </div>
    <textarea id="offDoc" class="hidden" rows="12" style="width:100%;background:#0b1119;color:var(--fg);border:1px solid rgba(255,255,255,.15);border-radius:8px;padding:10px;font-family:monospace"></textarea>
  </div>
</div>

<div id="apps-tab" class="hidden">
  <div class="card">
    <b>Живое превью приложений (Appgen + Onlook)</b>
    <div class="row">
      <select id="appSel"><option value="">Выберите приложение…</option></select>
      <button class="pill" onclick="openAppPreview()">Обновить превью</button>
      <button class="pill" onclick="styleAppTheme('ocean')">Тема Ocean</button>
      <button class="pill" onclick="styleAppTheme('light')">Светлая</button>
      <button class="pill" onclick="styleAppTheme('dark')">Тёмная</button>
    </div>
    <div id="appNote" style="font-size:12px;opacity:.75;margin-top:6px">Выберите сгенерированное веб-приложение для предпросмотра.</div>
    <iframe id="appFrame" class="preview hidden" title="Appgen Live Preview"></iframe>
  </div>
</div>

<div id="share-tab" class="hidden">
  <div class="card">
    <b>LAN-обмен файлами (PairDrop без облака)</b>
    <div class="row">
      <input id="shareFile" type="file" style="font-size:13px">
      <button class="pill" onclick="uploadSharedFile()">Отправить на Ной</button>
      <button class="pill" onclick="loadSharedFiles()">↻ Обновить</button>
    </div>
    <div id="shareNote" style="font-size:12px;opacity:.75;margin-top:6px">Файлы хранятся только локально в data/share/ (до 25 МБ).</div>
    <div id="shareList" style="margin-top:8px"><span style="opacity:.7">загрузка…</span></div>
  </div>
</div>

<div id="actions-tab" class="hidden">
  <div class="card">
    <b>Действия</b>
    <div id="actions" style="margin-top:8px"><span style="opacity:.7">загрузка…</span></div>
  </div>
</div>

<script>
const TOKEN = {json.dumps(token)};
const rid = () => 'm' + Date.now() + '_' + Math.random().toString(36).slice(2, 8);
let profile = {{device: 'desktop'}};

function showTab(tabId, btn) {{
  ['chat-tab', 'office-tab', 'apps-tab', 'share-tab', 'actions-tab'].forEach(id => {{
    const el = document.getElementById(id);
    if (el) el.classList.toggle('hidden', id !== tabId);
  }});
  document.querySelectorAll('.tabs button').forEach(b => b.classList.remove('active'));
  if (btn) btn.classList.add('active');
  if (tabId === 'office-tab') officeLoadList();
  if (tabId === 'apps-tab') loadApps();
  if (tabId === 'share-tab') loadSharedFiles();
}}

// Локальный веб-офис Univer (таблицы с формулами + документы)
let _offCurPath = '';
let _offCurKind = '';
let _offRows = [['Товар', 'Цена', 'Кол-во', 'Сумма'], ['Сервер', '12000', '1', '=B2*C2'], ['Итого', '', '', '=SUM(D2:D2)']];

function _colName(idx) {{
  let s = '', n = idx;
  while (n >= 0) {{ s = String.fromCharCode(65 + (n % 26)) + s; n = Math.floor(n / 26) - 1; }}
  return s;
}}
function _cellRefToRC(ref) {{
  const m = /^([A-Z]+)(\d+)$/i.exec(ref.trim());
  if (!m) return null;
  let col = 0;
  for (const ch of m[1].toUpperCase()) col = col * 26 + (ch.charCodeAt(0) - 64);
  return [parseInt(m[2], 10) - 1, col - 1];
}}
function _evalFormula(raw, depth = 0) {{
  const s = String(raw ?? '').trim();
  if (!s.startsWith('=') || depth > 5) return s;
  const expr = s.slice(1).trim();
  const rangeVals = (rng) => {{
    const [a, b] = rng.split(':').map(_cellRefToRC);
    if (!a || !b) return [];
    const vals = [];
    for (let r = Math.min(a[0], b[0]); r <= Math.max(a[0], b[0]); r++) {{
      for (let c = Math.min(a[1], b[1]); c <= Math.max(a[1], b[1]); c++) {{
        const v = parseFloat(_evalFormula((_offRows[r] || [])[c] ?? '', depth + 1));
        if (!isNaN(v)) vals.push(v);
      }}
    }}
    return vals;
  }};
  const fnM = /^(SUM|AVG|MIN|MAX)\(([^)]+)\)$/i.exec(expr);
  if (fnM) {{
    const vals = rangeVals(fnM[2]);
    if (!vals.length) return '0';
    const op = fnM[1].toUpperCase();
    if (op === 'SUM') return String(vals.reduce((a, b) => a + b, 0));
    if (op === 'AVG') return String((vals.reduce((a, b) => a + b, 0) / vals.length).toFixed(2));
    if (op === 'MIN') return String(Math.min(...vals));
    if (op === 'MAX') return String(Math.max(...vals));
  }}
  const arith = expr.replace(/\b([A-Z]+\d+)\b/gi, (_, ref) => {{
    const rc = _cellRefToRC(ref);
    if (!rc) return '0';
    const v = parseFloat(_evalFormula((_offRows[rc[0]] || [])[rc[1]] ?? '0', depth + 1));
    return isNaN(v) ? '0' : String(v);
  }});
  if (/^[0-9+\-*/().\s]+$/.test(arith)) {{
    try {{ return String(Function('"use strict";return (' + arith + ')')()); }} catch (e) {{}}
  }}
  return s;
}}
function _renderGrid() {{
  const tbl = document.getElementById('offGrid');
  tbl.innerHTML = '';
  const maxCols = Math.max(4, ..._offRows.map(r => r.length));
  const thead = document.createElement('tr');
  thead.innerHTML = '<th style="border:1px solid #30363d;padding:4px;background:#161b22">#</th>';
  for (let c = 0; c < maxCols; c++) {{
    const th = document.createElement('th');
    th.style.cssText = 'border:1px solid #30363d;padding:4px 8px;background:#161b22';
    th.textContent = _colName(c);
    thead.appendChild(th);
  }}
  tbl.appendChild(thead);
  _offRows.forEach((row, r) => {{
    const tr = document.createElement('tr');
    const rth = document.createElement('th');
    rth.style.cssText = 'border:1px solid #30363d;padding:4px 6px;background:#161b22';
    rth.textContent = String(r + 1);
    tr.appendChild(rth);
    for (let c = 0; c < maxCols; c++) {{
      const td = document.createElement('td');
      td.style.cssText = 'border:1px solid #30363d;padding:0;min-width:90px';
      const inp = document.createElement('input');
      const rawVal = String(row[c] ?? '');
      inp.value = rawVal.startsWith('=') ? _evalFormula(rawVal) : rawVal;
      inp.title = rawVal;
      inp.style.cssText = 'width:100%;border:0;background:transparent;color:var(--fg);padding:5px 6px;font-size:13px';
      inp.onfocus = () => {{ inp.value = String((_offRows[r] || [])[c] ?? ''); }};
      inp.onblur = () => {{
        if (!_offRows[r]) _offRows[r] = [];
        _offRows[r][c] = inp.value;
        _renderGrid();
      }};
      td.appendChild(inp);
      tr.appendChild(td);
    }}
    tbl.appendChild(tr);
  }});
}}
async function officeLoadList() {{
  const r = await fetch('/api/office/list', {{headers: {{'X-Noah-Token': TOKEN}}}});
  const d = await r.json();
  const sel = document.getElementById('offSel');
  sel.innerHTML = '<option value="">Выберите файл…</option>';
  (d.files || []).forEach(f => {{
    const o = document.createElement('option');
    o.value = f.name;
    o.textContent = f.name + ' [' + f.kind + ']';
    if (f.name === _offCurPath) o.selected = true;
    sel.appendChild(o);
  }});
  sel.onchange = () => {{ if (sel.value) officeOpen(sel.value); }};
}}
async function officeOpen(name) {{
  const r = await fetch('/api/office/open?path=' + encodeURIComponent(name), {{headers: {{'X-Noah-Token': TOKEN}}}});
  const d = await r.json();
  if (!d.ok) {{ document.getElementById('offNote').textContent = d.message || 'Ошибка'; return; }}
  _offCurPath = d.name;
  _offCurKind = d.kind;
  document.getElementById('offSheetWrap').classList.toggle('hidden', d.kind !== 'sheet');
  document.getElementById('offDoc').classList.toggle('hidden', d.kind !== 'doc');
  if (d.kind === 'sheet') {{
    _offRows = d.rows || [['']];
    _renderGrid();
  }} else {{
    document.getElementById('offDoc').value = d.text || '';
  }}
  document.getElementById('offNote').textContent = 'Открыт: ' + d.name;
}}
function officeCreate() {{
  const nm = (document.getElementById('offNewName').value || '').trim() || 'sheet1.csv';
  _offCurPath = nm;
  const isSheet = nm.endsWith('.csv') || nm.endsWith('.xlsx');
  _offCurKind = isSheet ? 'sheet' : 'doc';
  document.getElementById('offSheetWrap').classList.toggle('hidden', !isSheet);
  document.getElementById('offDoc').classList.toggle('hidden', isSheet);
  if (isSheet) {{
    _offRows = [['Колонка A', 'Колонка B', 'Сумма'], ['10', '20', '=SUM(A2:B2)']];
    _renderGrid();
  }} else {{
    document.getElementById('offDoc').value = '# ' + nm + '\n\n';
  }}
  document.getElementById('offNote').textContent = 'Новый файл: ' + nm + ' (нажмите Сохранить)';
}}
function officeAddRow() {{ _offRows.push(new Array(_offRows[0]?.length || 4).fill('')); _renderGrid(); }}
function officeAddCol() {{ _offRows.forEach(r => r.push('')); _renderGrid(); }}
async function officeSave() {{
  const target = _offCurPath || (document.getElementById('offNewName').value || '').trim() || 'sheet1.csv';
  const payload = _offCurKind === 'doc'
    ? {{path: target, text: document.getElementById('offDoc').value}}
    : {{path: target, rows: _offRows}};
  const d = await api('/api/office/save', payload);
  document.getElementById('offNote').textContent = d.message || (d.ok ? 'Сохранено' : 'Ошибка');
  officeLoadList();
}}

async function api(path, body) {{
  const r = await fetch(path, {{
    method: 'POST',
    headers: {{'Content-Type': 'application/json', 'X-Noah-Token': TOKEN}},
    body: JSON.stringify(body || {{}})
  }});
  return r.json();
}}

function addLog(text, cls) {{
  const d = document.createElement('div');
  d.className = cls;
  d.textContent = text;
  const log = document.getElementById('log');
  if (log.firstChild && log.firstChild.style && log.firstChild.style.opacity === '0.6') log.innerHTML = '';
  log.appendChild(d);
  log.scrollTop = log.scrollHeight;
}}

async function send(text) {{
  const q = document.getElementById('q');
  const t = (text || q.value).trim();
  if (!t) return;
  q.value = '';
  addLog('Я: ' + t, 'me');
  const r = await api('/api/chat', {{text: t, rid: rid()}});
  addLog(r.answer || '(нет ответа)', r.ok ? 'noah' : 'sys');
}}

document.getElementById('q').addEventListener('keydown', e => {{
  if (e.key === 'Enter') send();
}});

// голосовой ввод (Web Speech API — на телефоне, без нагрузки на ПК)
const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
if (SR) {{
  const rec = new SR();
  rec.lang = 'ru-RU';
  rec.interimResults = false;
  rec.onresult = e => {{
    const t = e.results[0][0].transcript;
    document.getElementById('q').value = t;
    send(t);
  }};
  document.getElementById('mic').onclick = () => {{
    if (rec.starting) return;
    try {{ rec.start(); }} catch (e) {{}}
  }};
}} else {{
  document.getElementById('mic').style.opacity = '.3';
}}

// адаптация под железо (UA + ширина экрана)
(async function() {{
  const r = await fetch('/api/hardware?ua=' + encodeURIComponent(navigator.userAgent) + '&width=' + window.innerWidth,
      {{headers: {{'X-Noah-Token': TOKEN}}}});
  const d = await r.json();
  profile = d.profile || profile;
  document.getElementById('status').textContent =
    '📱 ' + profile.device + ' · ' + (profile.concise ? 'краткий режим' : 'полный режим');
}})();

// быстрые команды
(async function() {{
  const r = await fetch('/api/quick', {{headers: {{'X-Noah-Token': TOKEN}}}});
  const d = await r.json();
  const box = document.getElementById('quick');
  (d.quick || []).forEach(q => {{
    const b = document.createElement('button');
    b.textContent = q;
    b.onclick = () => send(q);
    box.appendChild(b);
  }});
}})();

// личности SillyTavern
async function loadPersonas() {{
  const r = await fetch('/api/personas', {{headers: {{'X-Noah-Token': TOKEN}}}});
  const d = await r.json();
  const sel = document.getElementById('personaSel');
  sel.innerHTML = '<option value="">По умолчанию (обычный Ной)</option>';
  (d.items || []).forEach(it => {{
    const o = document.createElement('option');
    o.value = it.slug;
    o.textContent = it.name || it.slug;
    if (d.active && it.slug === d.active) o.selected = true;
    sel.appendChild(o);
  }});
}}
async function applyPersona() {{
  const slug = document.getElementById('personaSel').value;
  const r = await api('/api/persona', {{action: slug ? 'set' : 'off', slug}});
  addLog('🎭 ' + (r.message || 'обновлено'), 'sys');
}}
async function resetPersona() {{
  document.getElementById('personaSel').value = '';
  const r = await api('/api/persona', {{action: 'off'}});
  addLog('🎭 ' + (r.message || 'личность сброшена'), 'sys');
}}
loadPersonas();

// приложения Appgen (живое превью + темы)
async function loadApps() {{
  const r = await fetch('/api/apps', {{headers: {{'X-Noah-Token': TOKEN}}}});
  const d = await r.json();
  const sel = document.getElementById('appSel');
  const cur = sel.value;
  sel.innerHTML = '<option value="">Выберите приложение…</option>';
  (d.apps || []).forEach(a => {{
    const o = document.createElement('option');
    o.value = a.slug;
    o.textContent = a.slug + ' (' + a.kind + ')';
    if (a.slug === cur) o.selected = true;
    sel.appendChild(o);
  }});
}}
function openAppPreview() {{
  const slug = document.getElementById('appSel').value;
  const fr = document.getElementById('appFrame');
  const note = document.getElementById('appNote');
  if (!slug) {{
    fr.classList.add('hidden');
    note.textContent = 'Выберите приложение из списка.';
    return;
  }}
  fr.src = '/app/' + encodeURIComponent(slug) + '/index.html?token=' + encodeURIComponent(TOKEN) + '&t=' + Date.now();
  fr.classList.remove('hidden');
  note.textContent = 'Превью: ' + slug;
}}
async function styleAppTheme(theme) {{
  const slug = document.getElementById('appSel').value;
  if (!slug) return;
  const res = await api('/api/action', {{name: 'appgen_style', args: {{slug, theme}}, confirmed: true}});
  document.getElementById('appNote').textContent = res.result || '';
  openAppPreview();
}}

// общая память
(async function() {{
  const r = await fetch('/api/memory', {{headers: {{'X-Noah-Token': TOKEN}}}});
  const d = await r.json();
  const mem = d.memory || {{}};
  document.getElementById('memory').textContent =
    mem.note || ('Фактов: ' + mem.facts + ' · размышлений: ' + mem.reflections +
                 ' (общая база с ПК)');
}})();

// LAN-обмен файлами (PairDrop)
async function loadSharedFiles() {{
  const r = await fetch('/api/share', {{headers: {{'X-Noah-Token': TOKEN}}}});
  const d = await r.json();
  const box = document.getElementById('shareList');
  box.innerHTML = '';
  const items = d.files || [];
  if (!items.length) {{
    box.innerHTML = '<span style="opacity:.7">Общая папка пуста.</span>';
    return;
  }}
  items.forEach(f => {{
    const row = document.createElement('div');
    row.className = 'act';
    const meta = document.createElement('div');
    meta.innerHTML = '<b></b><br><span></span>';
    meta.querySelector('b').textContent = f.name;
    meta.querySelector('span').textContent = (f.size / 1024).toFixed(1) + ' КБ';
    const btns = document.createElement('div');
    btns.style.display = 'flex';
    btns.style.gap = '6px';
    const dl = document.createElement('button');
    dl.textContent = 'Скачать';
    dl.onclick = async () => {{
      const resp = await fetch('/api/share/' + encodeURIComponent(f.name), {{
        headers: {{'X-Noah-Token': TOKEN}}
      }});
      if (!resp.ok) return;
      const blob = await resp.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = f.name;
      a.click();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    }};
    const del = document.createElement('button');
    del.textContent = 'Удалить';
    del.className = 'danger';
    del.onclick = async () => {{
      await api('/api/share/delete', {{name: f.name}});
      loadSharedFiles();
    }};
    btns.appendChild(dl);
    btns.appendChild(del);
    row.appendChild(meta);
    row.appendChild(btns);
    box.appendChild(row);
  }});
}}
async function uploadSharedFile() {{
  const inp = document.getElementById('shareFile');
  const note = document.getElementById('shareNote');
  if (!inp.files || !inp.files.length) {{
    note.textContent = 'Выберите файл для отправки.';
    return;
  }}
  const f = inp.files[0];
  if (f.size > 25 * 1024 * 1024) {{
    note.textContent = 'Файл больше 25 МБ — лимит LAN-обмена.';
    return;
  }}
  const reader = new FileReader();
  reader.onload = async () => {{
    const dataUrl = String(reader.result || '');
    const b64 = dataUrl.includes(',') ? dataUrl.split(',')[1] : '';
    const r = await api('/api/share/upload', {{name: f.name, content_b64: b64}});
    note.textContent = r.message || (r.ok ? 'Загружено' : 'Ошибка');
    if (r.ok) {{ inp.value = ''; loadSharedFiles(); }}
  }};
  reader.readAsDataURL(f);
}}

// действия
(async function() {{
  const r = await fetch('/api/actions', {{headers: {{'X-Noah-Token': TOKEN}}}});
  const d = await r.json();
  const box = document.getElementById('actions');
  box.innerHTML = '';
  (d.actions || []).forEach(a => {{
    const row = document.createElement('div');
    row.className = 'act';
    const meta = document.createElement('div');
    meta.innerHTML = '<b></b><br><span></span>';
    meta.querySelector('b').textContent = a.name;
    meta.querySelector('span').textContent = a.risk;
    const btn = document.createElement('button');
    btn.textContent = a.risk === 'confirm' ? 'Запустить' : 'Выполнить';
    if (a.risk === 'confirm') btn.className = 'danger';
    btn.onclick = async () => {{
      btn.textContent = '…';
      const res = await api('/api/action', {{name: a.name, args: a.args, confirmed: true}});
      btn.textContent = a.risk === 'confirm' ? 'Запустить' : 'Выполнить';
      addLog('🔧 ' + a.name + ': ' + (res.result || ''), 'sys');
    }};
    row.appendChild(meta);
    row.appendChild(btn);
    box.appendChild(row);
  }});
}})();
</script>
</body>
</html>
"""


class _Handler(BaseHTTPRequestHandler):
    server_version = "NoahRemote/" + __version__
    state: _RemoteState = None  # type: ignore[assignment]

    def _token_ok(self, parsed, *, allow_app_cookie: bool = False) -> bool:
        # hmac.compare_digest — защита от timing-attack (пункт 6: сверка
        # защиты). Поддерживаются X-Noah-Token, Authorization: Bearer <tok>,
        # URL-параметр ?token= и (только для /app/) HttpOnly cookie.
        import hmac
        tok = self.headers.get("X-Noah-Token") or ""
        if tok:
            return hmac.compare_digest(tok, self.state._token)
        auth = str(self.headers.get("Authorization") or "").strip()
        if auth.lower().startswith("bearer "):
            btok = auth[7:].strip()
            if btok:
                return hmac.compare_digest(btok, self.state._token)
        q = parse_qs(parsed.query)
        qtok = q.get("token", [""])[0]
        if qtok:
            return hmac.compare_digest(qtok, self.state._token)
        if allow_app_cookie:
            raw_cookie = self.headers.get("Cookie") or ""
            for part in raw_cookie.split(";"):
                k, _, v = part.strip().partition("=")
                if k == "noah_tok" and v:
                    return hmac.compare_digest(v, self.state._token)
        return False

    def _json(self, code: int, payload: dict) -> None:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _html(self, code: int, html: str) -> None:
        data = html.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):  # noqa: N802
        parsed = urlparse(self.path)
        if parsed.path == "/":
            if not self._token_ok(parsed):
                self._json(401, {"error": "токен обязателен"})
                return
            self._html(200, _html_page(self.state._token))
            return
        if parsed.path == "/office":
            if not self._token_ok(parsed):
                self._json(401, {"error": "токен"})
                return
            self._html(200, _html_page(self.state._token).replace(
                "showTab('chat-tab'", "showTab('office-tab'"
            ))
            return
        if parsed.path == "/api/office/list":
            if not self._token_ok(parsed):
                self._json(401, {"error": "токен"})
                return
            self._json(200, {"ok": True, "files": list_office_files()})
            return
        if parsed.path == "/api/office/open":
            if not self._token_ok(parsed):
                self._json(401, {"error": "токен"})
                return
            q = parse_qs(parsed.query)
            raw_p = q.get("path", [""])[0]
            self._json(200, read_office_document(raw_p))
            return
        if parsed.path.startswith("/api/webhook/"):
            if not self._token_ok(parsed):
                self._json(401, {"error": "токен"})
                return
            rule_id = unquote(parsed.path[len("/api/webhook/"):]).strip("/")
            from noah.actions.n8n import trigger_local_rule
            res = trigger_local_rule(rule_id, payload={"method": "GET"})
            self._json(200, res)
            return
        if parsed.path == "/api/status":
            if not self._token_ok(parsed):
                self._json(401, {"error": "токен"})
                return
            self._json(200, {"ok": True, "version": __version__,
                             "core": self.state.bus.connected,
                             "actions": len(REGISTRY),
                             "device": self.state._profile.get("device")})
            return
        if parsed.path == "/api/hardware":
            """Адаптация под железо: UA + ширина экрана → профиль устройства."""
            if not self._token_ok(parsed):
                self._json(401, {"error": "токен"})
                return
            q = parse_qs(parsed.query)
            ua = q.get("ua", [""])[0]
            width = int(q.get("width", ["0"])[0] or 0)
            profile = device_profile(ua, width)
            self.state.set_device_profile(profile)
            self._json(200, {"ok": True, "profile": profile})
            return
        if parsed.path == "/api/memory":
            """Общая память: факты/размышления/диалоги — одна база для ПК и телефона."""
            if not self._token_ok(parsed):
                self._json(401, {"error": "токен"})
                return
            mem = {"facts": 0, "reflections": 0, "note": ""}
            try:
                from noah.mind.memory import KnowledgeStore
                from noah.paths import app_data_dir
                import os as _os
                db = _os.path.join(str(app_data_dir()), "mind", "memory.db")
                if _os.path.isfile(db):
                    store = KnowledgeStore(db)
                    st = store.stats()
                    mem["facts"] = int(st.get("notes", 0))
                    mem["reflections"] = int(st.get("reflections", 0))
                    store.close()
            except Exception as exc:
                mem["note"] = f"разум недоступен: {exc}"
            self._json(200, {"ok": True, "memory": mem})
            return
        if parsed.path == "/api/quick":
            """Быстрые команды для телефона (один тап)."""
            if not self._token_ok(parsed):
                self._json(401, {"error": "токен"})
                return
            self._json(200, {"ok": True,
                             "quick": self.state._profile.get("quick", []),
                             "device": self.state._profile.get("device")})
            return
        if parsed.path == "/api/actions":
            if not self._token_ok(parsed):
                self._json(401, {"error": "токен"})
                return
            items = [{"name": a.name, "risk": a.risk_for({}),
                      "args": {}} for a in sorted(REGISTRY.values(),
                                                  key=lambda x: (x.risk_for({}), x.name))]
            self._json(200, {"ok": True, "actions": items})
            return
        if parsed.path == "/api/personas":
            if not self._token_ok(parsed):
                self._json(401, {"error": "токен"})
                return
            try:
                from noah import personas as _personas_mod
                self._json(200, {
                    "ok": True,
                    "items": _personas_mod.list_personas(),
                    "active": _personas_mod.active_slug(),
                })
            except Exception as exc:
                self._json(200, {"ok": False, "items": [], "active": "", "error": str(exc)})
            return
        if parsed.path == "/api/apps":
            if not self._token_ok(parsed):
                self._json(401, {"error": "токен"})
                return
            try:
                import os as _os
                from noah.actions.appgen import _app_kind, _apps_dir
                ad = _apps_dir()
                apps = []
                if _os.path.isdir(ad):
                    for slug in sorted(_os.listdir(ad)):
                        full = _os.path.join(ad, slug)
                        if _os.path.isdir(full):
                            apps.append({"slug": slug, "kind": _app_kind(full)})
                self._json(200, {"ok": True, "apps": apps})
            except Exception as exc:
                self._json(200, {"ok": False, "apps": [], "error": str(exc)})
            return
        if parsed.path.startswith("/app/"):
            if not self._token_ok(parsed, allow_app_cookie=True):
                self._json(401, {"error": "токен"})
                return
            import os as _os
            from noah.actions.appgen import _apps_dir, _safe_app_file, _slug
            tail = parsed.path[len("/app/"):]
            parts = tail.split("/", 1)
            raw_slug = unquote(parts[0] or "")
            rel = unquote(parts[1]) if len(parts) > 1 and parts[1] else "index.html"
            app_dir = _os.path.join(_apps_dir(), _slug(raw_slug))
            target = _safe_app_file(app_dir, rel) if _os.path.isdir(app_dir) else None
            if not target or not _os.path.isfile(target):
                self._json(404, {"error": "файл приложения не найден"})
                return
            ext = _os.path.splitext(target)[1].lower()
            ctype = {
                ".html": "text/html; charset=utf-8",
                ".css": "text/css; charset=utf-8",
                ".js": "application/javascript; charset=utf-8",
                ".svg": "image/svg+xml",
                ".json": "application/json; charset=utf-8",
            }.get(ext, "text/plain; charset=utf-8")
            raw_bytes = open(target, "rb").read()
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            if rel == "index.html":
                self.send_header("Set-Cookie", f"noah_tok={self.state._token}; HttpOnly; SameSite=Strict; Path=/app/")
            self.send_header("Content-Length", str(len(raw_bytes)))
            self.end_headers()
            self.wfile.write(raw_bytes)
            return
        if parsed.path == "/v1/models":
            if not self._token_ok(parsed):
                self._json(401, {"error": "токен"})
                return
            models = [{"id": "noah-local", "object": "model", "created": int(time.time()), "owned_by": "noah"}]
            try:
                from noah.brains import Router
                info = Router().info()
                mname = str(info.get("chat_model") or info.get("local_model") or "").strip()
                if mname and mname != "noah-local":
                    models.append({"id": mname, "object": "model", "created": int(time.time()), "owned_by": "local"})
            except Exception:
                pass
            self._json(200, {"object": "list", "data": models})
            return
        if parsed.path == "/api/share":
            if not self._token_ok(parsed):
                self._json(401, {"error": "токен"})
                return
            self._json(200, {"ok": True, "files": list_shared_files()})
            return
        if parsed.path.startswith("/api/share/"):
            if not self._token_ok(parsed):
                self._json(401, {"error": "токен"})
                return
            raw_name = unquote(parsed.path[len("/api/share/"):])
            ok_name, clean_name, err = _safe_share_name(raw_name)
            if not ok_name or "/" in raw_name or "\\" in raw_name or ".." in raw_name:
                self._json(404, {"error": err or "файл не найден"})
                return
            target = _share_dir() / clean_name
            if not target.is_file():
                self._json(404, {"error": "файл не найден"})
                return
            raw_bytes = target.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Content-Disposition", f'attachment; filename="{clean_name}"')
            self.send_header("Content-Length", str(len(raw_bytes)))
            self.end_headers()
            self.wfile.write(raw_bytes)
            return
        self._json(404, {"error": "нет такого пути"})

    def do_POST(self):  # noqa: N802
        parsed = urlparse(self.path)
        if not self._token_ok(parsed):
            self._json(401, {"error": "токен"})
            return
        try:
            n = int(self.headers.get("Content-Length", 0) or 0)
            body = json.loads(self.rfile.read(n) or "{}")
        except Exception:
            self._json(400, {"error": "плохой JSON"})
            return
        if parsed.path == "/api/office/save":
            raw_p = str(body.get("path") or body.get("name") or "")
            res = save_office_document(
                raw_p,
                rows=body.get("rows"),
                text=body.get("text"),
            )
            self._json(200 if res.get("ok") else 400, res)
            return
        if parsed.path.startswith("/api/webhook/"):
            rule_id = unquote(parsed.path[len("/api/webhook/"):]).strip("/")
            from noah.actions.n8n import trigger_local_rule
            res = trigger_local_rule(rule_id, payload=body if isinstance(body, dict) else {})
            self._json(200, res)
            return
        if parsed.path == "/api/chat":
            text = str(body.get("text", "") or "").strip()
            if not text:
                self._json(400, {"ok": False, "answer": "пустой текст"})
                return
            # привычка: вопрос с телефона
            self.state.record_usage("chat", text[:60])
            r = self.state.ask_chat(text, str(body.get("rid") or "r"))
            self._json(200, r)
            return
        if parsed.path == "/api/action":
            name = str(body.get("name", "") or "")
            args = body.get("args") or {}
            confirmed = bool(body.get("confirmed", False))
            result = self.state.run_action(name, args, confirmed)
            self.state.record_usage("action", name)
            self._json(200, {"ok": True, "result": result})
            return
        if parsed.path == "/api/usage":
            """Сброс привычек телефонного использования → общая память."""
            kind = str(body.get("kind", "mobile") or "mobile")
            detail = str(body.get("detail", "") or "")
            st = self.state.record_usage(kind, detail)
            self._json(200, st)
            return
        if parsed.path == "/api/persona":
            from noah import personas as _personas_mod
            act = str(body.get("action", "off") or "off").strip().lower()
            slug = str(body.get("slug", "") or "").strip()
            if act == "set" and slug:
                ok = _personas_mod.set_active(slug)
                if ok and self.state.bus.connected:
                    self.state.bus.send({"type": "persona.set", "slug": slug})
                msg = f"Личность «{slug}» включена." if ok else f"Личность «{slug}» не найдена."
            else:
                _personas_mod.off()
                ok = True
                if self.state.bus.connected:
                    self.state.bus.send({"type": "persona.off"})
                msg = "Личность сброшена (обычный Ной)."
            self._json(200, {"ok": ok, "active": _personas_mod.active_slug(), "message": msg})
            return
        if parsed.path == "/v1/chat/completions":
            msgs = body.get("messages")
            if not isinstance(msgs, list) or not msgs:
                self._json(400, {"error": {"message": "messages array required"}})
                return
            user_msgs = [str(m.get("content") or "").strip() for m in msgs if isinstance(m, dict) and m.get("role") == "user"]
            prompt = user_msgs[-1] if user_msgs else ""
            if not prompt:
                self._json(400, {"error": {"message": "empty user message"}})
                return
            req_id = "chatcmpl-" + str(int(time.time() * 1000))
            self.state.record_usage("openai_api", prompt[:60])
            r = self.state.ask_chat(prompt, req_id)
            if not r.get("ok"):
                self._json(504, {"error": {"message": r.get("answer") or "core timeout"}})
                return
            ans = str(r.get("answer") or "")
            self._json(200, {
                "id": req_id,
                "object": "chat.completion",
                "created": int(time.time()),
                "model": str(body.get("model") or r.get("brain") or "noah-local"),
                "choices": [{
                    "index": 0,
                    "message": {"role": "assistant", "content": ans},
                    "finish_reason": "stop",
                }],
                "usage": {
                    "prompt_tokens": max(1, len(prompt) // 4),
                    "completion_tokens": max(1, len(ans) // 4),
                    "total_tokens": max(2, (len(prompt) + len(ans)) // 4),
                },
            })
            return
        if parsed.path == "/api/share/upload":
            raw_name = str(body.get("name") or "")
            ok_name, clean_name, err = _safe_share_name(raw_name)
            if not ok_name:
                self._json(400, {"ok": False, "message": err})
                return
            if len(list_shared_files()) >= MAX_SHARE_FILES:
                self._json(400, {"ok": False, "message": f"Лимит папки обмена ({MAX_SHARE_FILES} файлов)."})
                return
            if "content_b64" in body and body.get("content_b64") is not None:
                try:
                    raw = base64.b64decode(str(body.get("content_b64") or ""), validate=True)
                except Exception:
                    self._json(400, {"ok": False, "message": "Некорректный base64."})
                    return
            elif "text" in body:
                raw = str(body.get("text") or "").encode("utf-8")
            else:
                self._json(400, {"ok": False, "message": "Нужен content_b64 или text."})
                return
            if len(raw) > MAX_SHARE_BYTES:
                self._json(413, {"ok": False, "message": "Файл больше 25 МБ."})
                return
            target = _share_dir() / clean_name
            target.write_bytes(raw)
            self._json(200, {
                "ok": True,
                "name": clean_name,
                "size": len(raw),
                "message": f"Файл «{clean_name}» ({len(raw)} Б) сохранён локально.",
            })
            return
        if parsed.path == "/api/share/delete":
            raw_name = str(body.get("name") or "")
            ok_name, clean_name, err = _safe_share_name(raw_name)
            if not ok_name:
                self._json(400, {"ok": False, "message": err})
                return
            target = _share_dir() / clean_name
            if not target.is_file():
                self._json(404, {"ok": False, "message": "Файл не найден."})
                return
            target.unlink()
            self._json(200, {"ok": True, "name": clean_name, "message": f"Удалён «{clean_name}»."})
            return
        self._json(404, {"error": "нет такого пути"})

    def do_DELETE(self):  # noqa: N802
        parsed = urlparse(self.path)
        if not self._token_ok(parsed):
            self._json(401, {"error": "токен"})
            return
        if parsed.path.startswith("/api/share/"):
            raw_name = unquote(parsed.path[len("/api/share/"):])
            ok_name, clean_name, err = _safe_share_name(raw_name)
            if not ok_name or "/" in raw_name or "\\" in raw_name or ".." in raw_name:
                self._json(404, {"ok": False, "message": err or "файл не найден"})
                return
            target = _share_dir() / clean_name
            if not target.is_file():
                self._json(404, {"ok": False, "message": "файл не найден"})
                return
            target.unlink()
            self._json(200, {"ok": True, "name": clean_name})
            return
        self._json(404, {"error": "нет такого пути"})

    def log_message(self, *a):  # тихо — пульт локальный
        pass


class RemoteServer:
    """Пульт с телефона: локальный HTTP-сервер + шины Ноя."""

    def __init__(self, port: int = DEFAULT_PORT, bus_url: str = "ws://127.0.0.1:8765",
                 token: str = ""):
        self.port = int(port)
        self._http: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None
        self.state = _RemoteState(bus_url, token)
        _Handler.state = self.state

    def start(self) -> str:
        if self._http is not None:
            return f"Пульт уже запущен на порту {self.port}"
        self.state.start()
        try:
            self._http = ThreadingHTTPServer(("0.0.0.0", self.port), _Handler)
        except OSError as exc:
            self.state.stop()
            return f"Пульт: не удалось запустить порт {self.port} — {exc}"
        self._thread = threading.Thread(target=self._http.serve_forever,
                                        daemon=True, name="noah-remote")
        self._thread.start()
        return (f"Пульт запущен: http://<IP-Ноя>:{self.port}/ "
                f"(токен: data/noah.token). Мобильная страница открыта на телефоне.")

    def stop(self) -> None:
        if self._http is not None:
            self._http.shutdown()
            self._http = None
        self.state.stop()


def main() -> None:
    import argparse
    from noah.config import load as _load_cfg
    from noah.hub import _TOKEN

    ap = argparse.ArgumentParser(description="Пульт с телефона — локальный web-пульт Ноя")
    ap.add_argument("--port", type=int, default=0)
    args = ap.parse_args()
    cfg = (_load_cfg() or {}).get("remote", {}) or {}
    port = args.port or int(cfg.get("port") or DEFAULT_PORT)
    server = RemoteServer(port=port, token=_TOKEN)
    print(server.start())
    try:
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        server.stop()
        print("\nПульт остановлен.")


if __name__ == "__main__":
    main()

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

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from noah import __version__
from noah.bus import BusClient
from noah.actions import REGISTRY
from noah.remote.adaptive import UsageTracker, device_profile

DEFAULT_PORT = 8800
CHAT_WAIT_S = 30.0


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
  <button id="tab-btn-apps" onclick="showTab('apps-tab', this)">Студия (Appgen)</button>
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
  ['chat-tab', 'apps-tab', 'actions-tab'].forEach(id => {{
    const el = document.getElementById(id);
    if (el) el.classList.toggle('hidden', id !== tabId);
  }});
  document.querySelectorAll('.tabs button').forEach(b => b.classList.remove('active'));
  if (btn) btn.classList.add('active');
  if (tabId === 'apps-tab') loadApps();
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
        # защиты). Токен из header приоритетнее (URL — для обратной
        # совместимости, но deprecated). Cookie допускается только для /app/.
        import hmac
        tok = self.headers.get("X-Noah-Token") or ""
        if tok:
            return hmac.compare_digest(tok, self.state._token)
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
            from urllib.parse import unquote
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

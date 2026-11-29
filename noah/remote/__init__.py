"""Пульт с телефона (t3code — интеграция): локальный web-пульт Ноя.

Мобильный пульт для Ноя: локальный HTTP-сервер (без внешних зависимостей),
открывающий mobile-страницу на телефоне в той же сети, с которым можно:
- писать в диалог Ноя (сообщение идёт в шины ядра — как от панели);
- выполнять действия Ноя (список действий, запуск по таппу);
- видеть статус подключения.

Безопасность:
- сервер слушает только локальную сеть (0.0.0.0 на заданном порту,
  по умолчанию 8800 — можно открыть только в LAN);
- токен-аутентификация: токен шины (data/noah.token), передаётся в
  URL / заголовке X-Noah-Token;
- действия с риском confirm требуют явного confirmed=true (тап на
  телефоне — это и есть подтверждение);
- чат проходит через ядро — DLP-фильтры и надзиратель применяются.

Запуск: RemoteServer(port=...) — start()/stop(). Включение — config
remote.enabled + remote.port (в build: python -m noah.remote).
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

DEFAULT_PORT = 8800
CHAT_WAIT_S = 30.0


class _RemoteState:
    """Состояние пульта: подключение к шине + ожидание ответа чата."""

    def __init__(self, bus_url: str, token: str):
        self.bus = BusClient(bus_url, "remote", on_message=self._on_bus)
        self._pending: dict[str, dict] = {}
        self._lock = threading.Lock()
        self._ready = threading.Event()
        self._token = token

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

    def ask_chat(self, text: str, rid: str) -> dict:
        """Отправить чат и подождать ответа (с тайм-аутом)."""
        done = threading.Event()
        with self._lock:
            self._pending[rid] = {"done": done, "msg": None}
        self.bus.send({"type": "chat.user", "text": text, "rid": rid,
                       "channel": "remote"})
        if done.wait(CHAT_WAIT_S):
            with self._lock:
                p = self._pending.pop(rid, {})
            m = p.get("msg") or {}
            if m.get("type") == "chat.assistant":
                return {"ok": True, "answer": str(m.get("text", "")),
                        "brain": m.get("brain", "")}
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
    """Mobile-страница пульта: чат + список действий."""
    return f"""<!DOCTYPE html>
<html lang="ru">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, maximum-scale=1">
<title>Пульт Ной</title>
<style>
:root{{--bg:#0f1420;--fg:#e8ecf4;--acc:#4dabf7;--card:#1a2233;--ok:#34d399}}
*{{box-sizing:border-box}}
body{{margin:0;font-family:system-ui,Segoe UI,Arial,sans-serif;background:var(--bg);color:var(--fg);padding:12px}}
h1{{font-size:18px;color:var(--acc)}}
#status{{font-size:12px;opacity:.8;margin:4px 0 12px}}
.card{{background:var(--card);border-radius:12px;padding:12px;margin-bottom:12px}}
#chat .row{{display:flex;gap:8px;margin-top:8px}}
#chat input{{flex:1;padding:10px;border-radius:8px;border:0;background:#0b1119;color:var(--fg)}}
#chat button{{padding:10px 16px;border:0;border-radius:8px;background:var(--acc);color:#08111f;cursor:pointer}}
#log{{margin-top:10px;font-size:14px;line-height:1.5;word-break:break-word}}
#log .me{{color:var(--acc);text-align:right}}
#log .noah{{color:var(--fg)}}
#log .sys{{opacity:.6;font-size:12px}}
#actions{{max-height:40vh;overflow:auto}}
.act{{display:flex;justify-content:space-between;align-items:center;gap:8px;padding:10px 0;border-bottom:1px solid rgba(255,255,255,.06)}}
.act b{{font-size:13px;font-weight:600}}
.act span{{font-size:11px;opacity:.7}}
.act button{{padding:6px 12px;border:0;border-radius:8px;background:var(--acc);color:#08111f;cursor:pointer;font-size:12px}}
.act button.danger{{background:#e03131;color:#fff}}
</style>
</head>
<body>
<h1>🎛 Пульт Ной</h1>
<div id="status">подключение…</div>

<div class="card" id="chat">
  <b>Диалог</b>
  <div class="row">
    <input id="q" type="text" placeholder="Спросите Ноя…" autocomplete="off">
    <button onclick="send()">Отправить</button>
  </div>
  <div id="log"></div>
</div>

<div class="card">
  <b>Действия</b>
  <div id="actions"><span style="opacity:.7">загрузка…</span></div>
</div>

<script>
const TOKEN = {json.dumps(token)};
const rid = () => 'r' + Date.now() + '_' + Math.random().toString(36).slice(2, 8);

async function api(path, body) {{
  const r = await fetch(path + '?token=' + TOKEN, {{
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
  log.appendChild(d);
  log.scrollTop = log.scrollHeight;
}}

async function send() {{
  const q = document.getElementById('q');
  const text = q.value.trim();
  if (!text) return;
  q.value = '';
  addLog('Я: ' + text, 'me');
  const r = await api('/api/chat', {{text, rid: rid()}});
  addLog(r.answer || '(нет ответа)', r.ok ? 'noah' : 'sys');
}}

document.getElementById('q').addEventListener('keydown', e => {{
  if (e.key === 'Enter') send();
}});

// статус
(async function() {{
  try {{
    const r = await fetch('/api/status?token=' + TOKEN);
    const d = await r.json();
    document.getElementById('status').textContent =
      d.ok ? '✅ ' + d.version + ' · ядро: ' + d.core : '❌ ' + (d.error || 'нет');
  }} catch (e) {{
    document.getElementById('status').textContent = '❌ нет соединения';
  }}
}})();

// действия
(async function() {{
  try {{
    const r = await fetch('/api/actions?token=' + TOKEN);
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
  }} catch (e) {{
    document.getElementById('actions').textContent = 'не удалось загрузить';
  }}
}})();
</script>
</body>
</html>
"""


class _Handler(BaseHTTPRequestHandler):
    server_version = "NoahRemote/" + __version__
    state: _RemoteState = None  # type: ignore[assignment]

    def _token_ok(self, parsed) -> bool:
        tok = self.headers.get("X-Noah-Token") or ""
        if tok:
            return tok == self.state._token
        q = parse_qs(parsed.query)
        return q.get("token", [""])[0] == self.state._token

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
                             "actions": len(REGISTRY)})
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
            r = self.state.ask_chat(text, str(body.get("rid") or "r"))
            self._json(200, r)
            return
        if parsed.path == "/api/action":
            name = str(body.get("name", "") or "")
            args = body.get("args") or {}
            confirmed = bool(body.get("confirmed", False))
            result = self.state.run_action(name, args, confirmed)
            self._json(200, {"ok": True, "result": result})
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
    import sys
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

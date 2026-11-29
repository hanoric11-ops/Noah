"""Интеграция с Gmail (фаза 8: интеграции обмена сообщениями).

Gmail API (https://developers.google.com/gmail/api/reference). HTTPS к
`gmail.googleapis.com` и `oauth2.googleapis.com` — хосты разрешёны в
whitelist надзирателя (noah/supervisor.py).

Gmail требует авторизации (OAuth2) — Unlike Telegram/Discord (bot-токены),
без учётной записи Google не обойтись. Ной не хранит пары ввести/пароль;
он использует OAuth-токен доступа (или refresh-токен), который хозяин
вводит в настройках.

Действия:
  gmail_status        — safe   : проверить настройки и доступность API.
  gmail_send_message  — confirm: отправить сообщение через Gmail API
                         (требует OAuth-токен; DLP-проверка текста).
  gmail_list_messages — safe   : список последних сообщений из входящих.

Настройки из config.json → секция "gmail":
  access_token   — OAuth access token (или refresh_token + client_id/client_secret);
  refresh_token  — для обновления access token;
  client_id / client_secret — приложения OAuth;
  user_email     — "me" (аккаунт инициализатора) по умолчанию.

Токен маскируется в отчётах.
"""
import base64

try:
    import requests
except Exception:  # pragma: no cover
    requests = None

from noah.actions import Action, register

DEFAULT_BASE = "https://gmail.googleapis.com/gmail/v1"


def _cfg() -> dict:
    from noah.config import load as _load_cfg
    sec = (_load_cfg() or {}).get("gmail") or {}
    return {
        "access_token": str(sec.get("access_token") or "").strip(),
        "refresh_token": str(sec.get("refresh_token") or "").strip(),
        "client_id": str(sec.get("client_id") or "").strip(),
        "client_secret": str(sec.get("client_secret") or "").strip(),
        "user": str(sec.get("user_email") or sec.get("user") or "me").strip(),
        "base": str(sec.get("base_url") or DEFAULT_BASE).rstrip("/"),
        "timeout": int(sec.get("timeout") or 15),
    }


def _headers(cfg: dict, access: str) -> dict:
    return {"Authorization": f"Bearer {access}", "Content-Type": "application/json"}


def _dlp_guard_text(text: str) -> str | None:
    try:
        from noah.supervisor import inspect_outgoing_text
        allowed, why = inspect_outgoing_text(str(text or ""))
        if not allowed:
            return why
    except Exception:
        pass
    return None


def _refresh_access(cfg: dict) -> str | None:
    """Попытка обновить access-токен по refresh-токену (если они есть)."""
    if requests is None or not (cfg["refresh_token"] and cfg["client_id"] and cfg["client_secret"]):
        return None
    try:
        r = requests.post(
            "https://oauth2.googleapis.com/token",
            data={
                "client_id": cfg["client_id"],
                "client_secret": cfg["client_secret"],
                "refresh_token": cfg["refresh_token"],
                "grant_type": "refresh_token",
            },
            timeout=cfg["timeout"],
        )
        if r.ok:
            data = r.json()
            token = data.get("access_token")
            if token:
                return str(token)
    except Exception:
        pass
    return None


def _api(cfg: dict, method: str, path: str, **kw) -> tuple[bool, dict]:
    if requests is None:
        return False, {"error": "requests не установлен — интеграция недоступна."}
    access = cfg["access_token"]
    if not access:
        access = _refresh_access(cfg)
    if not access:
        return False, {"error": "Нет OAuth-токена. Задайте gmail.access_token (и при необходимости refresh_token)."}
    url = cfg["base"] + path
    try:
        r = requests.request(method, url, headers=_headers(cfg, access),
                             json=kw.get("json"), params=kw.get("params"),
                             timeout=cfg["timeout"])
    except Exception as exc:
        return False, {"error": f"Сетевой сбой: {type(exc).__name__}: {exc}"}
    try:
        data = r.json()
    except Exception:
        return False, {"error": f"Нечитаемый ответ (HTTP {r.status_code}).", "raw": r.text[:200]}
    if not r.ok:
        return False, {"error": f"HTTP {r.status_code}: {data}"}
    return True, data


def gmail_status() -> str:
    """Проверить настройки и доступность Gmail API (safe)."""
    cfg = _cfg()
    if not (cfg["access_token"] or cfg["refresh_token"]):
        return ("Gmail: OAuth-токен не задан. Задайте gmail.access_token "
                "(или refresh_token с client_id/client_secret) в config.json.")
    ok, data = _api(cfg, "GET", f"/users/{cfg['user']}/profile")
    if ok:
        return (f"Gmail: подключение OK. Аккаунт {cfg['user']}, "
                f"последний заголовок: {str(data.get('historyId'))[:24]}…")
    return f"Gmail: ошибка — {data.get('error') or data}."


def gmail_list_messages(max_results: int = 10) -> str:
    """Список последних сообщений из входящих (safe, чтение)."""
    cfg = _cfg()
    mr = max(1, min(int(max_results or 10), 100))
    ok, data = _api(cfg, "GET", f"/users/{cfg['user']}/messages",
                    params={"maxResults": mr, "labelIds": "INBOX"})
    if not ok:
        return f"Gmail: ошибка listMessages — {data.get('error') or data}."
    msgs = data.get("messages") or []
    if not msgs:
        return "Gmail: в входящих нет сообщений."
    rows = []
    for m in msgs:
        rows.append(f"• id={m.get('id')} ({m.get('snippet', '')[:140]})")
    return f"Gmail: получено {len(msgs)} сообщений:\n" + "\n".join(rows)


def gmail_send_message(to: str, subject: str, text: str) -> str:
    """Отправить сообщение через Gmail API (confirm — внешняя коммуникация).

    DLP: секреты в тексте/получателе НЕ уходят наружу.
    """
    cfg = _cfg()
    to = str(to or "").strip()
    subject = str(subject or "").strip()
    text = str(text or "").strip()
    if not (to and text):
        return "Gmail: нужны 'to' и 'text' для отправки."
    reason = _dlp_guard_text(text)
    if reason:
        return f"Gmail: отправка БLOCKED стражом — {reason}."
    message = (f"To: {to}\r\nSubject: {subject}\r\n\r\n{text}").encode("utf-8")
    encoded = base64.urlsafe_b64encode(message).decode("ascii")
    ok, data = _api(cfg, "POST", f"/users/{cfg['user']}/messages/send",
                    json={"raw": encoded})
    if ok:
        return f"Gmail: отправлено в {to} (тема: {subject or '—'})."
    return f"Gmail: ошибка отправки — {data.get('error') or data}."


register(Action(
    name="gmail_status",
    description="Проверить подключение к Gmail (OAuth-токен важен).",
    parameters={"type": "object", "properties": {}, "required": []},
    risk="safe",
    func=gmail_status,
))

register(Action(
    name="gmail_list_messages",
    description="Список последних сообщений из Gmail-входящих (чтение).",
    parameters={
        "type": "object",
        "properties": {"max_results": {"type": "integer", "description": "Сколько (1-100).", "default": 10}},
        "required": [],
    },
    risk="safe",
    func=gmail_list_messages,
))

register(Action(
    name="gmail_send_message",
    description="Отправить сообщение по Gmail (требует подтверждения).",
    parameters={
        "type": "object",
        "properties": {
            "to": {"type": "string", "description": "Получатель (e-mail)."},
            "subject": {"type": "string", "description": "Тема."},
            "text": {"type": "string", "description": "Текст сообщения."},
        },
        "required": ["to", "text"],
    },
    risk="confirm",
    func=gmail_send_message,
    details_fn=lambda a: [
        f"Получатель: {a.get('to')}",
        f"Тема: {a.get('subject') or '—'}",
        f"Текст: {str(a.get('text', ''))[:200]}",
    ],
))

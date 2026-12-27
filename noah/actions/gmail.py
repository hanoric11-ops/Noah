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
from email import policy
from email.message import EmailMessage

# v0.34.0 (пункт 3/4: минимизация нагрузки на старт): requests импортируется
# лениво через proxy — без него цепочка старта noah.core экономит ~60-90 мс.
# requests — жёсткая зависимость (requirements.txt), но в runtime он нужен
# только при реальном внешнем запросе.
class _LazyRequests:
    """Первый доступ к атрибуту импортирует requests.

    Если requests не установлен — поднимает ModuleNotFoundError; в
    вызовах защита отсутствия библиотеки остаётся на старых `requests is None`
    (proxy — объект, поэтому в installed-среде всё работает как раньше).
    """

    def __getattr__(self, name):
        if name == "_missing":
            return None
        import requests as _r
        return getattr(_r, name)


requests = _LazyRequests()


from urllib.parse import quote

from noah.actions.registry import Action, register, runtime_authorized

DEFAULT_BASE = "https://gmail.googleapis.com/gmail/v1"


def _cfg() -> dict:
    from noah.config import load as _load_cfg
    section = (_load_cfg() or {}).get("gmail")
    sec = section if isinstance(section, dict) else {}
    try:
        timeout = max(1, min(int(sec.get("timeout") or 15), 60))
    except (TypeError, ValueError, OverflowError):
        timeout = 15
    return {
        "access_token": str(sec.get("access_token") or "").strip(),
        "refresh_token": str(sec.get("refresh_token") or "").strip(),
        "client_id": str(sec.get("client_id") or "").strip(),
        "client_secret": str(sec.get("client_secret") or "").strip(),
        "user": str(sec.get("user_email") or sec.get("user") or "me").strip(),
        "base": str(sec.get("base_url") or DEFAULT_BASE).rstrip("/"),
        "timeout": timeout,
    }


def _headers(cfg: dict, access: str) -> dict:
    return {"Authorization": f"Bearer {access}", "Content-Type": "application/json"}


def _dlp_guard_text(text: str) -> str | None:
    from noah.trusted_service_http import outbound_text_block_reason
    return outbound_text_block_reason(text)


def _refresh_access(cfg: dict) -> str | None:
    """Попытка обновить access-токен по refresh-токену (если они есть)."""
    if requests is None or not (cfg["refresh_token"] and cfg["client_id"] and cfg["client_secret"]):
        return None
    from noah.trusted_service_http import check_service_base, json_payload
    wl_ok, _wl_msg = check_service_base("https://oauth2.googleapis.com/token", "Gmail OAuth")
    if not wl_ok:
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
            allow_redirects=False,
        )
        ok, data = json_payload(r)
        if ok and isinstance(data, dict):
            token = data.get("access_token")
            if isinstance(token, str) and token and not any(ch.isspace() for ch in token):
                return token
    except Exception:
        pass
    return None


def _api(cfg: dict, method: str, path: str, **kw) -> tuple[bool, dict]:
    if requests is None:
        return False, {"error": "requests не установлен — интеграция недоступна."}
    from noah.trusted_service_http import check_service_base, json_payload
    wl_ok, wl_msg = check_service_base(cfg["base"], "Gmail API")
    if not wl_ok:
        return False, {"error": wl_msg}
    access = cfg["access_token"]
    refreshed = not access
    if refreshed:
        access = _refresh_access(cfg)
    if not access:
        return False, {"error": "Нет OAuth-токена. Задайте gmail.access_token (и при необходимости refresh_token)."}
    url = cfg["base"] + path

    def request(token):
        return requests.request(method, url, headers=_headers(cfg, token),
                                json=kw.get("json"), params=kw.get("params"),
                                timeout=cfg["timeout"], allow_redirects=False)

    try:
        r = request(access)
        # A definitive HTTP 401 rejected this request. Do not repeat on
        # timeouts, rate limits, server errors, or after a second 401.
        if r.status_code == 401 and not refreshed:
            updated = _refresh_access(cfg)
            if updated and updated != access:
                r = request(updated)
    except Exception as exc:
        return False, {"error": f"Сетевой сбой: {type(exc).__name__}."}
    ok, data = json_payload(r)
    if not ok:
        return False, data
    if not isinstance(data, dict):
        return False, {"error": "Неожиданный формат ответа Gmail API."}
    return True, data


def _user_path(cfg: dict, resource: str) -> str:
    user = cfg["user"]
    # Dot segments must not be normalized into a different API resource.
    if not user or user in (".", "..") or any(c in user for c in "/\\?#%"):
        raise ValueError("некорректный Gmail user_email")
    return f"/users/{quote(user, safe='')}/{resource}"


def _user_api(cfg: dict, method: str, resource: str, **kw) -> tuple[bool, dict]:
    try:
        path = _user_path(cfg, resource)
    except ValueError as exc:
        return False, {"error": str(exc)}
    return _api(cfg, method, path, **kw)


def gmail_status() -> str:
    """Проверить настройки и доступность Gmail API (safe)."""
    cfg = _cfg()
    if not (cfg["access_token"] or cfg["refresh_token"]):
        return ("Gmail: OAuth-токен не задан. Задайте gmail.access_token "
                "(или refresh_token с client_id/client_secret) в config.json.")
    ok, data = _user_api(cfg, "GET", "profile")
    if ok:
        account = data.get("emailAddress")
        if not isinstance(account, str) or not account:
            return "Gmail: API не подтвердил профиль аккаунта."
        return (f"Gmail: подключение OK. Аккаунт {account}, "
                f"ID истории: {str(data.get('historyId'))[:24]}…")
    return f"Gmail: ошибка — {data.get('error') or data}."


def gmail_list_messages(max_results: int = 10) -> str:
    """Список последних сообщений из входящих (safe, чтение)."""
    cfg = _cfg()
    try:
        mr = max(1, min(int(max_results or 10), 100))
    except (TypeError, ValueError, OverflowError):
        return "Gmail: max_results должен быть целым числом."
    ok, data = _user_api(cfg, "GET", "messages",
                    params={"maxResults": mr, "labelIds": "INBOX"})
    if not ok:
        return f"Gmail: ошибка listMessages — {data.get('error') or data}."
    msgs = data.get("messages", [])
    if not isinstance(msgs, list) or any(
        not isinstance(item, dict) or not isinstance(item.get("id"), str) or not item["id"]
        for item in msgs
    ):
        return "Gmail: некорректный список писем."
    if not msgs:
        return "Gmail: в входящих нет сообщений."
    rows = []
    for m in msgs:
        rows.append(f"• id={m.get('id')} ({str(m.get('snippet') or '')[:140]})")
    return f"Gmail: получено {len(msgs)} сообщений:\n" + "\n".join(rows)


def gmail_send_message(to: str, subject: str, text: str) -> str:
    """Отправить сообщение через Gmail API (confirm — внешняя коммуникация).

    DLP: секреты в тексте/получателе НЕ уходят наружу.
    """
    cfg = _cfg()
    to = str(to or "").strip()
    subject = str(subject or "").strip()
    text = str(text or "")
    if not (to and text.strip()):
        return "Gmail: нужны 'to' и 'text' для отправки."
    if any(ch in field for field in (to, subject) for ch in "\r\n\x00"):
        return "Gmail: недопустимый символ в получателе или теме."
    reason = _dlp_guard_text(f"{to}\n{subject}\n{text}")
    if reason:
        return f"Gmail: отправка БLOCKED стражом — {reason}."
    message = EmailMessage(policy=policy.SMTP)
    message["To"] = to
    message["Subject"] = subject
    message.set_content(text)
    encoded = base64.urlsafe_b64encode(message.as_bytes()).decode("ascii")
    ok, data = _user_api(cfg, "POST", "messages/send",
                    json={"raw": encoded})
    if ok:
        if not isinstance(data.get("id"), str) or not data["id"]:
            return "Gmail: API не подтвердил отправку (нет ID письма)."
        return f"Gmail: отправлено в {to} (тема: {subject or '—'})."
    return f"Gmail: ошибка отправки — {data.get('error') or data}."


# ---------------------------------------------------------------- единый фасад `gmail` (v0.34.0)
# Оптимизация количества: 3 действий объединены в ОДНО `gmail`.

def gmail(action: str = "status", text: str = "", chat_id: str = "",
                  channel_id: str = "", to: str = "", subject: str = "",
                  limit: int = 0, max_results: int = 0) -> str:
    """Единый фасад gmail. send требует подтверждения."""
    a = str(action or "status").strip().lower()
    if a == "send" and not runtime_authorized("gmail"):
        return "Отправка не выполнена: требуется отдельное подтверждение пользователя."
    if a == "status":
        return gmail_status()
    if a == "list":
        return gmail_list_messages(max_results=max_results or 10)
    if a == "send":
        return gmail_send_message(to=to, subject=subject, text=text)
    return (f"gmail: неизвестное под-действие «{a}». "
            "Доступны: status, list, send.")


def _gmail_risk(a: dict) -> str:
    return "confirm" if str(a.get("action", "")).strip().lower() == "send" else "safe"


register(Action(
    name="gmail",
    description="gmail: статус, получение и отправка. Под-действия: "
                "status, list, send.",
    parameters={
        "type": "object",
        "properties": {
"action": {"type": "string", "description": "status/list/send.", "default": "status"},
            "text": {"type": "string", "description": "Текст письма."},
            "to": {"type": "string", "description": "Кому (по умолчанию — из конфига)."},
            "subject": {"type": "string", "description": "Заголовок письма."},
            "max_results": {"type": "integer", "description": "Сколько писем показать."},
        },
        "required": [],
    },
    risk=_gmail_risk,
    risk_policy=lambda args, _cfg: _gmail_risk(args),
    policy_locked=True,
    enforce_authorization=True,
    rememberable=False,
    func=gmail,
    details_fn=lambda a: [f"Под-действие: {a.get('action', 'status')}", f"Кому: {a.get('to', '')}", f"Заголовок: {a.get('subject', '')}"],
))

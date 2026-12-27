"""Интеграция с Discord (фаза 8: интеграции обмена сообщениями).

Бот по Discord Bot API (https://discord.com/developers/docs/reference).
HTTPS к `discord.com` / `api.discord.com` — хосты разрешёны в whitelist
надзирателя (noah/supervisor.py).

Действия:
  discord_status        — safe   : проверить токен бота (GET /users/@me).
  discord_get_messages — safe   : получить последние сообщения канала
                           (чтение; с указанием limit).
  discord_send_message  — confirm: отправить текст в канал/чатик.
                          Внешняя коммуникация — подтверждение + DLP.

Настройки из config.json → секция "discord":
  bot_token  — токен бота (из Developer Portal);
  channel_id — канал по умолчанию (число);
  base_url   — опционально, default https://discord.com/api/v10.

Токен маскируется в отчётах, не печатается полным текстом.
"""
import re

from noah.actions.registry import Action, register, runtime_authorized

DEFAULT_BASE = "https://discord.com/api/v10"


def _cfg() -> dict:
    from noah.config import load as _load_cfg
    snapshot = _load_cfg() or {}
    section = snapshot.get("discord")
    sec = section if isinstance(section, dict) else {}
    token = str(sec.get("bot_token", snapshot.get("discord_bot_token")) or "").strip()
    channel = str(sec.get("channel_id", snapshot.get("discord_channel_id")) or "").strip()
    base = str(sec.get("base_url") or DEFAULT_BASE).rstrip("/")
    try:
        timeout = min(60, max(1, int(sec.get("timeout") or 15)))
    except (TypeError, ValueError, OverflowError):
        timeout = 15
    return {"token": token, "channel": channel, "base": base, "timeout": timeout}


def _id(value) -> bool:
    return isinstance(value, str) and re.fullmatch(r"[1-9][0-9]{0,19}", value) is not None


def _headers(cfg: dict) -> dict:
    return {"Authorization": f"Bot {cfg['token']}", "Content-Type": "application/json"}


def _dlp_guard_text(text: str) -> str | None:
    from noah.trusted_service_http import outbound_text_block_reason
    return outbound_text_block_reason(text)


def _api(cfg: dict, method: str, path: str, **kw) -> tuple[bool, list | dict]:
    try:
        import requests
    except ImportError:
        return False, {"error": "requests не установлен — интеграция недоступна."}
    if not cfg["token"]:
        return False, {"error": "Нет токена Discord-бота. Задайте discord.bot_token в config.json."}
    url = cfg["base"] + path
    from noah.trusted_service_http import check_service_base, json_payload
    wl_ok, wl_msg = check_service_base(cfg["base"], "Discord Bot API")
    if not wl_ok:
        return False, {"error": wl_msg}
    try:
        r = requests.request(method, url, headers=_headers(cfg),
                             json=kw.get("json"), params=kw.get("params"),
                             timeout=cfg["timeout"], allow_redirects=False)
    except Exception as exc:
        return False, {"error": f"Сетевой сбой: {type(exc).__name__}."}
    ok, data = json_payload(r)
    if not ok:
        return False, data
    if not isinstance(data, (list, dict)):
        return False, {"error": "Неожиданный формат ответа Discord API."}
    return True, data


def discord_status() -> str:
    """Проверить подключение бота: GET /users/@me (safe)."""
    cfg = _cfg()
    if not cfg["token"]:
        return "Discord: токен бота не задан. Добавьте discord.bot_token в config.json."
    ok, data = _api(cfg, "GET", "/users/@me")
    if ok and isinstance(data, dict) and _id(data.get("id")) and isinstance(data.get("username"), str):
        u = data
        return (f"Discord: подключение OK. Бот {u.get('username')} "
                f"({u.get('discriminator')}), id={u.get('id')}. "
                f"Канал по умолчанию: {cfg['channel'] or 'не задан'}.")
    return "Discord: некорректный профиль бота." if ok else f"Discord: ошибка подключения — {data['error']}."


def discord_get_messages(channel_id: str | None = None, limit: int = 20) -> str:
    """Получить последние сообщения канала (safe, чтение).

    GET /channels/{id}/messages?limit=N. Дата — обратная: самые новые
    первыми.
    """
    cfg = _cfg()
    if not cfg["token"]:
        return "Discord: токен бота не задан. Добавьте discord.bot_token в config.json."
    target = str(channel_id or cfg["channel"] or "").strip()
    if not target:
        return "Discord: нет channel_id (ни в аргументе, ни в конфиге)."
    if not _id(target):
        return "Discord: некорректный channel_id."
    try:
        limit = max(1, min(int(limit or 20), 100))
    except (TypeError, ValueError, OverflowError):
        return "Discord: limit должен быть целым числом."
    ok, data = _api(cfg, "GET", f"/channels/{target}/messages", params={"limit": limit})
    if not ok:
        return f"Discord: ошибка getMessages — {data.get('error') or data}."
    if not isinstance(data, list) or any(
        not isinstance(m, dict) or not _id(m.get("id"))
        or not isinstance(m.get("author"), dict)
        or not isinstance(m.get("content"), str)
        for m in data
    ):
        return "Discord: некорректный список сообщений."
    msgs = data
    if not msgs:
        return "Discord: в канале нет сообщений."
    rows = []
    for m in msgs:
        who = (m.get("author") or {}).get("username") or "?"
        text = (m.get("content") or "").replace("\n", " ")
        rows.append(f"• [{m.get('id')}] {who}: {text[:160]}")
    return f"Discord: получено {len(msgs)} сообщений из {target}:\n" + "\n".join(rows)


def discord_send_message(text: str, channel_id: str | None = None) -> str:
    """Отправить текст в канал/чатик (confirm — внешняя коммуникация).

    DLP: секреты в тексте НЕ уходят наружу.
    """
    cfg = _cfg()
    if not cfg["token"]:
        return "Discord: токен бота не задан. Добавьте discord.bot_token в config.json."
    text = str(text or "")
    if not text.strip():
        return "Discord: текст пуст — ничего не отправлено."
    try:
        if len(text.encode("utf-16-le")) > 4000:
            return "Discord: сообщение превышает лимит 2000 единиц UTF-16 — ничего не отправлено."
    except UnicodeEncodeError:
        return "Discord: недопустимый Unicode в сообщении."
    reason = _dlp_guard_text(text)
    if reason:
        return f"Discord: отправка БLOCKED стражом — {reason}."
    target = str(channel_id or cfg["channel"] or "").strip()
    if not target:
        return "Discord: нет channel_id (ни в аргументе, ни в конфиге)."
    if not _id(target):
        return "Discord: некорректный channel_id."
    ok, data = _api(cfg, "POST", f"/channels/{target}/messages",
                    json={"content": text, "allowed_mentions": {"parse": []}})
    if ok:
        if not isinstance(data, dict) or not _id(data.get("id")) or data.get("channel_id") != target:
            return "Discord: API не подтвердил отправку в выбранный канал."
        return f"Discord: отправлено в {target} (длина {len(text)})."
    return f"Discord: ошибка отправки — {data.get('error') or data}."


# ---------------------------------------------------------------- единый фасад `discord` (v0.34.0)
# Оптимизация количества: 3 действий объединены в ОДНО `discord`.

def discord(action: str = "status", text: str = "", chat_id: str = "",
                  channel_id: str = "", to: str = "", subject: str = "",
                  limit: int = 0, max_results: int = 0) -> str:
    """Единый фасад discord. send требует подтверждения."""
    a = str(action or "status").strip().lower()
    if a == "send" and not runtime_authorized("discord"):
        return "Отправка не выполнена: требуется отдельное подтверждение пользователя."
    if a == "status":
        return discord_status()
    if a == "messages":
        return discord_get_messages(channel_id=channel_id, limit=limit or 20)
    if a == "send":
        return discord_send_message(text, channel_id=channel_id)
    return (f"discord: неизвестное под-действие «{a}». "
            "Доступны: status, messages, send.")


def _discord_risk(a: dict) -> str:
    return "confirm" if str(a.get("action", "")).strip().lower() == "send" else "safe"


register(Action(
    name="discord",
    description="discord: статус, получение и отправка. Под-действия: "
                "status, messages, send.",
    parameters={
        "type": "object",
        "properties": {
            "action": {"type": "string", "description": "status/messages/send.", "default": "status"},
            "text": {"type": "string", "description": "Текст сообщения."},
            "channel_id": {"type": "string", "description": "Канал (по умолчанию — из конфига)."},
            "limit": {"type": "integer", "description": "Лимит сообщений."},
        },
        "required": [],
    },
    risk=_discord_risk,
    risk_policy=lambda args, _cfg: _discord_risk(args),
    policy_locked=True,
    enforce_authorization=True,
    rememberable=False,
    func=discord,
    details_fn=lambda a: [f"Под-действие: {a.get('action', 'status')}", f"Текст: {str(a.get('text', ''))[:200]}", f"Канал: {a.get('channel_id', '')}"],
))

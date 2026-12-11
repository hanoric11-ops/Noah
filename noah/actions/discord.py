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


from noah.actions.registry import Action, register

DEFAULT_BASE = "https://discord.com/api/v10"


def _cfg() -> dict:
    from noah.config import load as _load_cfg
    sec = (_load_cfg() or {}).get("discord") or {}
    token = str(sec.get("bot_token") or (_load_cfg() or {}).get("discord_bot_token") or "").strip()
    channel = str(sec.get("channel_id") or (_load_cfg() or {}).get("discord_channel_id") or "").strip()
    base = str(sec.get("base_url") or DEFAULT_BASE).rstrip("/")
    timeout = int(sec.get("timeout") or 15)
    return {"token": token, "channel": channel, "base": base, "timeout": timeout}


def _headers(cfg: dict) -> dict:
    return {"Authorization": f"Bot {cfg['token']}", "Content-Type": "application/json"}


def _dlp_guard_text(text: str) -> str | None:
    try:
        from noah.supervisor import inspect_outgoing_text
        allowed, why = inspect_outgoing_text(str(text or ""))
        if not allowed:
            return why
    except Exception:
        pass
    return None


def _api(cfg: dict, method: str, path: str, **kw) -> tuple[int, dict]:
    if requests is None:
        return False, {"error": "requests не установлен — интеграция недоступна."}
    if not cfg["token"]:
        return False, {"error": "Нет токена Discord-бота. Задайте discord.bot_token в config.json."}
    url = cfg["base"] + path
    try:
        from noah.supervisor import guard_outbound_url
        wl_ok, wl_msg = guard_outbound_url(cfg["base"], service="Discord Bot API")
        if not wl_ok:
            return False, {"error": wl_msg}
    except ImportError:
        pass
    try:
        r = requests.request(method, url, headers=_headers(cfg),
                             json=kw.get("json"), params=kw.get("params"),
                             timeout=cfg["timeout"])
    except Exception as exc:
        try:
            from noah.supervisor import find_whitelist_block_in_exception
            blk = find_whitelist_block_in_exception(exc)
            if blk is not None:
                return False, {"error": str(blk)}
        except Exception:
            pass
        return False, {"error": f"Сетевой сбой: {type(exc).__name__}: {exc}"}
    try:
        data = r.json()
    except Exception:
        return False, {"error": f"Нечитаемый ответ (HTTP {r.status_code}).", "raw": r.text[:200]}
    if not r.ok:
        return False, {"error": f"HTTP {r.status_code}: {data}"}
    return True, data


def discord_status() -> str:
    """Проверить подключение бота: GET /users/@me (safe)."""
    cfg = _cfg()
    if not cfg["token"]:
        return "Discord: токен бота не задан. Добавьте discord.bot_token в config.json."
    ok, data = _api(cfg, "GET", "/users/@me")
    if ok:
        u = data or {}
        return (f"Discord: подключение OK. Бот {u.get('username')} "
                f"({u.get('discriminator')}), id={u.get('id')}. "
                f"Канал по умолчанию: {cfg['channel'] or 'не задан'}.")
    return f"Discord: ошибка подключения — {data.get('error') or data}."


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
    limit = max(1, min(int(limit or 20), 100))
    ok, data = _api(cfg, "GET", f"/channels/{target}/messages", params={"limit": limit})
    if not ok:
        return f"Discord: ошибка getMessages — {data.get('error') or data}."
    msgs = data if isinstance(data, list) else []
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
    text = str(text or "").strip()
    if not text:
        return "Discord: текст пуст — ничего не отправлено."
    reason = _dlp_guard_text(text)
    if reason:
        return f"Discord: отправка БLOCKED стражом — {reason}."
    target = str(channel_id or cfg["channel"] or "").strip()
    if not target:
        return "Discord: нет channel_id (ни в аргументе, ни в конфиге)."
    ok, data = _api(cfg, "POST", f"/channels/{target}/messages", json={"content": text})
    if ok:
        return f"Discord: отправлено в {target} (длина {len(text)})."
    return f"Discord: ошибка отправки — {data.get('error') or data}."


# ---------------------------------------------------------------- единый фасад `discord` (v0.34.0)
# Оптимизация количества: 3 действий объединены в ОДНО `discord`.

def discord(action: str = "status", text: str = "", chat_id: str = "",
                  channel_id: str = "", to: str = "", subject: str = "",
                  limit: int = 0, max_results: int = 0) -> str:
    """Единый фасад discord. send требует подтверждения."""
    a = str(action or "status").strip().lower()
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
    func=discord,
    details_fn=lambda a: [f"Под-действие: {a.get('action', 'status')}", f"Текст: {str(a.get('text', ''))[:200]}", f"Канал: {a.get('channel_id', '')}"],
))

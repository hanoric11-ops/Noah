"""Интеграция с Telegram (фаза 8: интеграции обмена сообщениями).

Бот по Bot API (https://core.telegram.org/bots/api). Ной общается с
Telegram через HTTPS к `api.telegram.org` — хост разрешён в whitelist
надзирателя (noah/supervisor.py), поэтому socket-guard пропускает трафик.

Действия:
  telegram_status      — safe   : проверить токен бота подключения.
  telegram_get_updates — safe   : получить последние сообщения боту
                          (polling, offset-based; читает, не меняет).
  telegram_send_message — confirm: отправить текст в чат. Это внешняя
                          коммуникация — требует подтверждения пользователя
                          (и проверка DLP: секреты в наружу не уйдут).

Настройки читаются из config.json → секция "telegram":
  bot_token  — токен бота от BotFather;
  chat_id    — чат по умолчанию (число или @username);
  base_url   — опционально, default https://api.telegram.org.

Без токена — честный пропуск с инструкцией, не ошибка. Токен никогда не
печатается в лог (маскируется).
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


from noah.actions.registry import Action, register, runtime_authorized
from noah.tg_config import DEFAULT_BASE, tg_cfg as _cfg


def _mask_token(token: str) -> str:
    """Показать токен только сному (для лога/отчёта) — без полного секрета."""
    if not token:
        return "<нет>"
    if len(token) <= 10:
        return "***"
    return token[:4] + "…" + token[-4:] + " (маска)"


def _dlp_guard_text(text: str) -> str | None:
    from noah.trusted_service_http import outbound_text_block_reason
    return outbound_text_block_reason(text)


def _api(cfg: dict, method: str, path: str, **kw) -> tuple[bool, dict]:
    """Низкоуровневый запрос к Telegram Bot API. Возвращает (ok, data)."""
    if requests is None:
        return False, {"error": "requests не установлен — интеграция недоступна."}
    if not cfg["token"]:
        return False, {"error": "Нет токена бота. Задайте telegram.bot_token в config.json."}
    url = cfg["base"] + path
    from noah.trusted_service_http import check_service_base, json_payload
    wl_ok, wl_msg = check_service_base(cfg["base"], "Telegram Bot API")
    if not wl_ok:
        return False, {"error": wl_msg}
    try:
        r = requests.request(method, url, params=kw.get("params") or None,
                             json=kw.get("json"), timeout=cfg["timeout"], allow_redirects=False)
    except Exception as exc:
        return False, {"error": f"Сетевой сбой: {type(exc).__name__}."}
    ok, data = json_payload(r)
    if not ok:
        return False, data
    if not isinstance(data, dict) or data.get("ok") is not True:
        return False, {"error": "Telegram API не подтвердил операцию."}
    return True, data


def telegram_status() -> str:
    """Проверить подключение бота: getMe (safe)."""
    cfg = _cfg()
    if not cfg["token"]:
        return "Telegram: токен бота не задан. Добавьте telegram.bot_token в config.json."
    ok, data = _api(cfg, "GET", "/bot<token>/getMe".replace("<token>", cfg["token"]))
    if ok:
        u = data.get("result")
        if not isinstance(u, dict):
            return "Telegram: API вернул некорректные сведения о боте."
        return (f"Telegram: подключение OK. Бот @{u.get('username')} "
                f"({u.get('first_name')}), id={u.get('id')}. "
                f"Чат по умолчанию: {cfg['chat_id'] or 'не задан'}.")
    return f"Telegram: ошибка подключения — {data.get('error') or data}."


def parse_telegram_updates(result: object, *, offset: int = 0) -> list[dict] | None:
    if not isinstance(result, list):
        return None
    unique = {}
    for entry in result:
        if not isinstance(entry, dict):
            continue
        uid = entry.get("update_id")
        if type(uid) is int and uid > 0 and uid >= offset:
            unique.setdefault(uid, entry)
    return [unique[uid] for uid in sorted(unique)]


def telegram_message(update: dict) -> tuple[dict, dict, dict]:
    message = update.get("message") or update.get("edited_message")
    message = message if isinstance(message, dict) else {}
    sender, chat = message.get("from"), message.get("chat")
    return message, sender if isinstance(sender, dict) else {}, chat if isinstance(chat, dict) else {}


def telegram_get_updates(limit: int = 20, offset: int | None = None) -> str:
    """Получить последние сообщения бота (safe, чтение).

    Polling по Bot API: GET getUpdates с offset (следующее число после
    обработанного update_id). Возвращает человекочитаемый список.
    """
    cfg = _cfg()
    if not cfg["token"]:
        return "Telegram: токен бота не задан. Добавьте telegram.bot_token в config.json."
    try:
        limit = max(1, min(int(limit or 20), 100))
        cursor = max(0, int(offset or 0))
    except (TypeError, ValueError, OverflowError):
        return "Telegram: limit и offset должны быть целыми числами."
    params: dict = {"limit": limit, "timeout": 0}
    if cursor:
        params["offset"] = cursor
    ok, data = _api(cfg, "GET", f"/bot{cfg['token']}/getUpdates", params=params)
    if not ok:
        return f"Telegram: ошибка getUpdates — {data.get('error') or data}."
    updates = parse_telegram_updates(data.get("result"), offset=cursor)
    if updates is None:
        return "Telegram: API вернул некорректный список обновлений."
    if not updates:
        return "Telegram: новых сообщений нет."
    rows = []
    for upd in updates:
        msg, sender, _ = telegram_message(upd)
        who = sender.get("username") or sender.get("first_name") or "?"
        text = str(msg.get("text") or msg.get("caption") or "").replace("\n", " ")
        rows.append(f"• [{upd.get('update_id')}] {who}: {text[:160]}")
    return f"Telegram: получено {len(updates)} обновлений:\n" + "\n".join(rows)


def split_telegram_text(text: str, max_len: int = 4000) -> list[str]:
    """Split plain text losslessly, budgeting conservatively in UTF-16 units."""
    s = str(text or "")
    limit = max(32, min(4096, int(max_len or 4000)))
    chunks = []
    start = 0
    while start < len(s):
        end = start
        units = 0
        preferred = start
        while end < len(s):
            char = s[end]
            units += 2 if ord(char) > 0xffff else 1
            if units > limit:
                break
            end += 1
            if char.isspace() and units >= limit // 2:
                preferred = end
        if end < len(s) and preferred > start:
            end = preferred
        chunks.append(s[start:end])
        start = end
    return chunks


def telegram_send_message(text: str, chat_id: str | None = None) -> str:
    """Отправить текст в чат (confirm — внешняя коммуникация).

    Перед отправкой текст проверяется DLP-стражом: секреты (карты/ключи)
    в наружу НЕ уйдут. Длинные ответы автоматически режутся на части <= 4000 симв.
    """
    cfg = _cfg()
    if not cfg["token"]:
        return "Telegram: токен бота не задан. Добавьте telegram.bot_token в config.json."
    text = str(text or "").strip()
    if not text:
        return "Telegram: текст пуст — ничего не отправлено."
    reason = _dlp_guard_text(text)
    if reason:
        return f"Telegram: отправка БLOCKED стражом — {reason}."
    target = str(chat_id or cfg["chat_id"] or "").strip()
    if not target:
        return "Telegram: нет chat_id (ни в аргументе, ни в конфиге)."
    parts = split_telegram_text(text, max_len=4000)
    sent_parts = 0
    for part in parts:
        ok, data = _api(cfg, "POST", f"/bot{cfg['token']}/sendMessage",
                        json={"chat_id": target, "text": part})
        if not ok:
            err = data.get("error") or data
            if sent_parts > 0:
                return f"Telegram: отправлено {sent_parts}/{len(parts)} частей, ошибка далее — {err}."
            return f"Telegram: ошибка отправки — {err}."
        sent_parts += 1
    if len(parts) > 1:
        return f"Telegram: отправлено в {target} ({len(parts)} частей, длина {len(text)})."
    return f"Telegram: отправлено в {target} (длина {len(text)})."


# ---------------------------------------------------------------- единый фасад `telegram` (v0.34.0)
# Оптимизация количества: 3 действий объединены в ОДНО `telegram`.

def telegram(action: str = "status", text: str = "", chat_id: str = "",
                  channel_id: str = "", to: str = "", subject: str = "",
                  limit: int = 0, max_results: int = 0, offset: int = 0,
                  file_path: str = "", as_photo: bool = False) -> str:
    """Единый фасад telegram. send и send_file требуют подтверждения."""
    a = str(action or "status").strip().lower()
    if a in ("send", "send_file") and not runtime_authorized("telegram"):
        return "Отправка не выполнена: требуется отдельное подтверждение пользователя."
    if a == "status":
        return telegram_status()
    if a == "updates":
        return telegram_get_updates(limit=limit or 20, offset=offset or None)
    if a == "send":
        return telegram_send_message(text, chat_id=chat_id)
    if a == "send_file":
        from noah.remote.telegram_bridge import send_telegram_file
        _ok, msg = send_telegram_file(
            file_path, chat_id=chat_id, caption=text, as_photo=bool(as_photo),
        )
        return msg
    return (f"telegram: неизвестное под-действие «{a}». "
            "Доступны: status, updates, send, send_file.")


def _telegram_risk(a: dict) -> str:
    return "confirm" if str(a.get("action", "")).strip().lower() in ("send", "send_file") else "safe"


register(Action(
    name="telegram",
    description="telegram: статус, получение, отправка текста и файлов. Под-действия: "
                "status, updates, send, send_file.",
    parameters={
        "type": "object",
        "properties": {
            "action": {"type": "string", "description": "status/updates/send/send_file.", "default": "status"},
            "text": {"type": "string", "description": "Текст сообщения или подпись к файлу."},
            "chat_id": {"type": "string", "description": "Чат (по умолчанию — из конфига)."},
            "file_path": {"type": "string", "description": "Путь к отправляемому файлу (для send_file)."},
            "as_photo": {"type": "boolean", "description": "Отправить как фото (для send_file).", "default": False},
            "limit": {"type": "integer", "description": "Лимит списка."},
        },
        "required": [],
    },
    risk=_telegram_risk,
    risk_policy=lambda args, _cfg: _telegram_risk(args),
    policy_locked=True,
    enforce_authorization=True,
    rememberable=False,
    func=telegram,
    details_fn=lambda a: [
        f"Под-действие: {a.get('action', 'status')}",
        f"Текст: {str(a.get('text', ''))[:200]}",
        f"Чат: {a.get('chat_id', '')}",
        f"Файл: {a.get('file_path', '')}",
    ],
))

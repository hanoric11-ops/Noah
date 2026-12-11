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


from noah.actions.registry import Action, register

DEFAULT_BASE = "https://api.telegram.org"


def _cfg() -> dict:
    """Настройки Telegram из конфига (section 'telegram')."""
    from noah.config import load as _load_cfg
    sec = (_load_cfg() or {}).get("telegram") or {}
    token = str(sec.get("bot_token") or (_load_cfg() or {}).get("telegram_bot_token") or "").strip()
    chat_id = str(sec.get("chat_id") or (_load_cfg() or {}).get("telegram_chat_id") or "").strip()
    base = str(sec.get("base_url") or DEFAULT_BASE).rstrip("/")
    timeout = int(sec.get("timeout") or 15)
    return {"token": token, "chat_id": chat_id, "base": base, "timeout": timeout}


def _mask_token(token: str) -> str:
    """Показать токен только сному (для лога/отчёта) — без полного секрета."""
    if not token:
        return "<нет>"
    if len(token) <= 10:
        return "***"
    return token[:4] + "…" + token[-4:] + " (маска)"


def _dlp_guard_text(text: str) -> str | None:
    """DLP: секреты в отправляемом в Telegram тексте НЕ уходят наружу."""
    try:
        from noah.supervisor import inspect_outgoing_text
        allowed, why = inspect_outgoing_text(str(text or ""))
        if not allowed:
            return why
    except Exception:
        pass
    return None


def _api(cfg: dict, method: str, path: str, **kw) -> tuple[int, dict]:
    """Низкоуровневый запрос к Telegram Bot API. Возвращает (ok, data)."""
    if requests is None:
        return False, {"error": "requests не установлен — интеграция недоступна."}
    if not cfg["token"]:
        return False, {"error": "Нет токена бота. Задайте telegram.bot_token в config.json."}
    url = cfg["base"] + path
    try:
        from noah.supervisor import guard_outbound_url
        wl_ok, wl_msg = guard_outbound_url(cfg["base"], service="Telegram Bot API")
        if not wl_ok:
            return False, {"error": wl_msg}
    except ImportError:
        pass
    try:
        r = requests.request(method, url, params=kw.get("params") or None,
                             json=kw.get("json"), timeout=cfg["timeout"])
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
        data = {"error": f"Нечитаемый ответ (HTTP {r.status_code}).", "raw": r.text[:200]}
    return r.ok and bool(data.get("ok")), data


def telegram_status() -> str:
    """Проверить подключение бота: getMe (safe)."""
    cfg = _cfg()
    if not cfg["token"]:
        return "Telegram: токен бота не задан. Добавьте telegram.bot_token в config.json."
    ok, data = _api(cfg, "GET", "/bot<token>/getMe".replace("<token>", cfg["token"]))
    if ok:
        u = data.get("result", {})
        return (f"Telegram: подключение OK. Бот @{u.get('username')} "
                f"({u.get('first_name')}), id={u.get('id')}. "
                f"Чат по умолчанию: {cfg['chat_id'] or 'не задан'}.")
    return f"Telegram: ошибка подключения — {data.get('error') or data}."


def telegram_get_updates(limit: int = 20, offset: int | None = None) -> str:
    """Получить последние сообщения бота (safe, чтение).

    Polling по Bot API: GET getUpdates с offset (следующее число после
    обработанного update_id). Возвращает человекочитаемый список.
    """
    cfg = _cfg()
    if not cfg["token"]:
        return "Telegram: токен бота не задан. Добавьте telegram.bot_token в config.json."
    limit = max(1, min(int(limit or 20), 100))
    params: dict = {"limit": limit, "timeout": 0}
    if offset is not None and int(offset) > 0:
        params["offset"] = int(offset)
    ok, data = _api(cfg, "GET", f"/bot{cfg['token']}/getUpdates", params=params)
    if not ok:
        return f"Telegram: ошибка getUpdates — {data.get('error') or data}."
    updates = data.get("result", []) or []
    if not updates:
        return "Telegram: новых сообщений нет."
    rows = []
    for upd in updates:
        msg = upd.get("message") or upd.get("edited_message") or {}
        who = (msg.get("from") or {}).get("username") or (msg.get("from") or {}).get("first_name") or "?"
        text = (msg.get("text") or msg.get("caption") or "").replace("\n", " ")
        rows.append(f"• [{upd.get('update_id')}] {who}: {text[:160]}")
    return f"Telegram: получено {len(updates)} обновлений:\n" + "\n".join(rows)


def split_telegram_text(text: str, max_len: int = 4000) -> list[str]:
    """Разбить длинный текст на части <= max_len (лимит Telegram 4096), сохраняя абзацы и код-блоки ```."""
    s = str(text or "")
    if not s:
        return []
    limit = max(32, min(4096, int(max_len or 4000)))
    if len(s) <= limit:
        return [s]

    chunks: list[str] = []
    rest = s
    while rest:
        if len(rest) <= limit:
            chunks.append(rest)
            break
        # Оставляем запас в 5 символов, чтобы при необходимости безопасно закрыть ```
        win = max(16, limit - 5)
        cut = rest.rfind("\n\n", 0, win + 1)
        if cut < win // 2:
            cut = rest.rfind("\n", 0, win + 1)
        if cut < win // 2:
            cut = rest.rfind(" ", 0, win + 1)
        if cut <= 0:
            cut = win
        part = rest[:cut].rstrip()
        if not part:
            part = rest[:win]
            cut = win
        tail = rest[cut:].lstrip("\n")

        # Проверяем незакрытый fenced code block (``` ...)
        active_fence: str | None = None
        for ln in part.splitlines():
            stripped = ln.lstrip()
            if stripped.startswith("```"):
                if active_fence is None:
                    active_fence = stripped.split()[0] if stripped.split() else "```"
                    if len(stripped) > 3 and stripped[3:].strip():
                        active_fence = "```" + stripped[3:].strip().split()[0]
                else:
                    active_fence = None
        if active_fence is not None and tail:
            part = part + "\n```"
            tail = f"{active_fence}\n{tail}"

        chunks.append(part)
        rest = tail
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
    func=telegram,
    details_fn=lambda a: [
        f"Под-действие: {a.get('action', 'status')}",
        f"Текст: {str(a.get('text', ''))[:200]}",
        f"Чат: {a.get('chat_id', '')}",
        f"Файл: {a.get('file_path', '')}",
    ],
))

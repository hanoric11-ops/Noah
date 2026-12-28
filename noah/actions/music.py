"""Действия Блока 2 (clean-room): музыкальные сервисы, диктовка и перевод экрана."""
from __future__ import annotations

from urllib.parse import quote, quote_plus

from noah.actions.registry import Action, register

_MUSIC_SERVICES: dict[str, str] = {
    "yandex": "https://music.yandex.ru/search?text={q}",
    "vk": "https://vk.com/audio?q={q}",
    "youtube_music": "https://music.youtube.com/search?q={q}",
    "spotify": "https://open.spotify.com/search/{q}",
    "soundcloud": "https://soundcloud.com/search?q={q}",
}

_SERVICE_ALIASES = {
    "yandex": "yandex",
    "яндекс": "yandex",
    "яндекс музыка": "yandex",
    "яндекс.музыка": "yandex",
    "vk": "vk",
    "вк": "vk",
    "вконтакте": "vk",
    "youtube": "youtube_music",
    "youtube_music": "youtube_music",
    "ytm": "youtube_music",
    "ютуб": "youtube_music",
    "ютуб музыка": "youtube_music",
    "spotify": "spotify",
    "спотифай": "spotify",
    "soundcloud": "soundcloud",
    "саундклауд": "soundcloud",
}


def music_now_playing() -> str:
    """Узнать, какой трек сейчас играет в системном плеере."""
    from noah.media_control import get_media_status

    st = get_media_status(force=True)
    title = str(st.get("title") or "").strip()
    artist = str(st.get("artist") or "").strip()
    app_name = str(st.get("source_app") or "").strip()
    if title and artist:
        state = "Играет" if st.get("playing") else "На паузе"
        suffix = f" ({app_name})" if app_name else ""
        return f"{state}: {artist} — {title}{suffix}"
    if title:
        state = "Играет" if st.get("playing") else "На паузе"
        return f"{state}: {title}"
    return str(st.get("status_text") or "Сейчас ничего не играет.")


def music_control(command: str = "play_pause", volume: int | None = None) -> str:
    """Управление воспроизведением музыки (play_pause, next, prev, stop, mute, volume)."""
    import math
    from noah.media_control import normalize_media_command, send_media_command

    cmd_low = str(command or "play_pause").strip().lower()
    notes: list[str] = []
    volume_only = cmd_low in ("volume_only", "громкость")
    mute = cmd_low in ("mute", "тишина", "без звука")
    if not (volume_only or mute or normalize_media_command(cmd_low)):
        return "Ошибка управления музыкой: неизвестная медиа-команда."
    if mute:
        from noah.actions.system import set_volume
        return set_volume(0)

    if volume is not None:
        try:
            if isinstance(volume, bool):
                return f"Некорректная громкость: {volume!r}"
            vol_num = float(volume)
            if not math.isfinite(vol_num):
                return f"Некорректная громкость: {volume!r}"
            vol_int = int(round(vol_num))
        except (TypeError, ValueError, OverflowError):
            return f"Некорректная громкость: {volume!r}"
        from noah.actions.system import set_volume
        notes.append(set_volume(vol_int))

    if volume_only:
        return " ".join(notes) if notes else "Укажите уровень громкости (0–100)."

    res = send_media_command(cmd_low)
    if not res.get("ok"):
        err = str(res.get("error") or "не удалось выполнить команду плеера")
        return f"{'; '.join(notes + [err])}" if notes else f"Ошибка управления музыкой: {err}"

    media = res.get("media") or {}
    track = ""
    if media.get("title") and media.get("artist"):
        track = f" — {media['artist']} — {media['title']}"
    elif media.get("title"):
        track = f" — {media['title']}"
    notes.append(f"Команда «{res.get('command')}» выполнена{track}.")
    return " ".join(notes)


def music_search_play(query: str = "", service: str = "yandex") -> str:
    """Найти и открыть музыку в браузере (Яндекс.Музыка, VK, YouTube Music, Spotify, SoundCloud)."""
    q = str(query or "").strip()
    if not q:
        return "Укажите название трека, исполнителя или подборки для поиска."

    svc_key = _SERVICE_ALIASES.get(str(service or "yandex").strip().lower(), "yandex")
    tmpl = _MUSIC_SERVICES[svc_key]
    url = tmpl.format(q=quote(q, safe="") if svc_key == "spotify" else quote_plus(q))

    from noah.actions.system import open_url
    res = open_url(url)
    return f"[{svc_key}] {res}"


def voice_dictation(mode: str = "status", target: str = "active_window", text: str = "") -> str:
    """Управление голосовой диктовкой текста (status, start, stop, toggle, format_text, paste_text)."""
    from noah.dictation import clean_dictation_text, get_dictation_manager, insert_text_into_active_window

    m = str(mode or "status").strip().lower()
    mgr = get_dictation_manager()

    if m == "format_text":
        cleaned = clean_dictation_text(text)
        return cleaned or "Пустой текст."
    if m == "paste_text":
        cleaned = clean_dictation_text(text)
        res = insert_text_into_active_window(
            cleaned,
            paste_mode="clipboard_only" if target == "clipboard" else "clipboard_paste",
        )
        return str(res.get("message") or ("Готово." if res.get("ok") else "Не удалось вставить."))
    if m == "start":
        res = mgr.start(target=target)
        return str(res.get("message") or res.get("error") or "Не удалось запустить диктовку.")
    if m == "stop":
        res = mgr.stop()
        return str(res.get("message") or res.get("error") or "Диктовка остановлена.")
    if m == "toggle":
        res = mgr.toggle(target=target)
        return str(res.get("message") or res.get("error") or "Переключено.")

    st = mgr.status()
    state = "включена" if st.get("active") else "в режиме ожидания"
    return f"Голосовая диктовка: {state} (цель: {st.get('target')}, записей: {st.get('history_count')})."


def translate_screen_action(target_lang: str = "ru", image_path: str = "") -> str:
    """Сделать снимок экрана, распознать текст (OCR) и перевести на нужный язык."""
    import os
    from noah.screen_translator import translate_screen

    router = None
    if not os.environ.get("PYTEST_CURRENT_TEST"):
        try:
            from noah import config as cfgmod
            from noah.brains import Router
            cfg = cfgmod.load() or {}
            brains_cfg = cfg.get("brains") if isinstance(cfg, dict) else None
            if isinstance(brains_cfg, dict) and brains_cfg:
                router = Router(
                    brains_cfg=brains_cfg,
                    privacy_cfg=cfg.get("privacy") if isinstance(cfg, dict) else None,
                )
        except Exception:
            router = None

    res = translate_screen(
        target_lang=target_lang,
        image_path=image_path or None,
        router=router,
    )
    if res.get("ok"):
        return f"Перевод ({res['target_lang']}):\n{res['translated_text']}"
    src = str(res.get("source_text") or "").strip()
    err = str(res.get("error") or "Не удалось перевести экран.")
    if src:
        return f"Распознанный текст с экрана ({err}):\n{src[:2000]}"
    return err


register(Action(
    name="music_now_playing",
    description="Показать текущий трек и статус системного медиаплеера",
    parameters={"type": "object", "properties": {}, "required": []},
    risk="safe",
    func=music_now_playing,
))

register(Action(
    name="music_control",
    description="Управлять воспроизведением музыки (пауза/старт, следующий/предыдущий трек, стоп, громкость)",
    parameters={
        "type": "object",
        "properties": {
            "command": {
                "type": "string",
                "enum": ["play_pause", "play", "pause", "next", "prev", "stop", "mute", "volume_only"],
                "description": "Команда плееру",
            },
            "volume": {
                "type": "integer",
                "description": "Необязательный уровень громкости 0–100",
            },
        },
        "required": [],
    },
    risk="safe",
    func=music_control,
))

register(Action(
    name="music_search_play",
    description="Найти и открыть трек, исполнителя или плейлист в музыкальном сервисе (Яндекс.Музыка, VK, YouTube Music, Spotify, SoundCloud)",
    parameters={
        "type": "object",
        "properties": {
            "query": {"type": "string", "description": "Что найти (трек, артист, настроение)"},
            "service": {
                "type": "string",
                "enum": ["yandex", "vk", "youtube_music", "spotify", "soundcloud"],
                "description": "Музыкальный сервис",
            },
        },
        "required": ["query"],
    },
    risk="safe",
    func=music_search_play,
))

register(Action(
    name="voice_dictation",
    description="Голосовой ввод текста (диктовка): старт/стоп микрофона, очистка пунктуации и вставка в активное окно",
    parameters={
        "type": "object",
        "properties": {
            "mode": {
                "type": "string",
                "enum": ["status", "start", "stop", "toggle", "format_text", "paste_text"],
            },
            "target": {"type": "string", "enum": ["active_window", "clipboard", "chat"]},
            "text": {"type": "string", "description": "Текст для форматирования или вставки"},
        },
        "required": [],
    },
    risk=lambda args: "confirm" if str((args or {}).get("mode") or "") == "paste_text" else "safe",
    func=voice_dictation,
))

def app_volume_mixer(
    action: str = "list",
    app_name: str = "",
    level: int | None = None,
    muted: bool | None = None,
) -> str:
    """По-приложенческий микшер громкости: list | set | mute | unmute."""
    from noah.media_control import list_app_audio_sessions, set_app_volume

    act = str(action or "list").strip().lower()
    if act == "list":
        sessions = list_app_audio_sessions()
        if not sessions:
            return "Активных аудиопотоков приложений сейчас не найдено."
        lines = ["🔊 Активные аудио-сессии приложений:"]
        for s in sessions[:20]:
            m_tag = " [MUTE]" if s.get("muted") else ""
            lines.append(f"• {s.get('name')} — {s.get('volume_pct')}%{m_tag}")
        return "\n".join(lines)

    if act == "mute":
        res = set_app_volume(app_name, level_pct=level, muted=True)
    elif act == "unmute":
        res = set_app_volume(app_name, level_pct=level, muted=False)
    elif act == "set":
        res = set_app_volume(app_name, level_pct=level, muted=muted)
    else:
        return "Неизвестное действие микшера. Используйте: list, set, mute или unmute."

    if not res.get("ok"):
        return str(res.get("error") or "Не удалось изменить громкость приложения.")
    matched = ", ".join(res.get("matched") or [app_name])
    parts = [f"Микшер ({matched})"]
    if res.get("level") is not None:
        parts.append(f"громкость {res['level']}%")
    if res.get("muted") is True:
        parts.append("звук выключен")
    elif res.get("muted") is False:
        parts.append("звук включён")
    return ": ".join(parts) + "."


def set_brightness_action(level: int | None = None, delta: int | None = None) -> str:
    """Установить или сдвинуть яркость экрана (0–100%)."""
    import math
    from noah.media_control import adjust_brightness, get_brightness, set_brightness

    if delta is not None and level is None:
        try:
            if isinstance(delta, bool):
                return f"Некорректное смещение яркости: {delta!r}"
            d_num = float(delta)
            if not math.isfinite(d_num):
                return f"Некорректное смещение яркости: {delta!r}"
            d_int = int(round(d_num))
        except (TypeError, ValueError, OverflowError):
            return f"Некорректное смещение яркости: {delta!r}"
        res = adjust_brightness(d_int)
    elif level is not None:
        try:
            if isinstance(level, bool):
                return f"Некорректный уровень яркости: {level!r}"
            l_num = float(level)
            if not math.isfinite(l_num):
                return f"Некорректный уровень яркости: {level!r}"
            l_int = int(round(l_num))
        except (TypeError, ValueError, OverflowError):
            return f"Некорректный уровень яркости: {level!r}"
        res = set_brightness(l_int)
    else:
        cur = get_brightness()
        return (
            f"Текущая яркость экрана: {cur.get('level')}%."
            if cur.get("ok")
            else str(cur.get("error") or "Яркость экрана недоступна.")
        )
    if res.get("ok"):
        return str(res.get("message") or f"Яркость установлена на {res.get('level')}%.")
    return str(res.get("error") or "Не удалось изменить яркость экрана.")


register(Action(
    name="app_volume_mixer",
    description="Микшер громкости по отдельным приложениям (список потоков, громкость, mute/unmute для браузера, игры или плеера)",
    parameters={
        "type": "object",
        "properties": {
            "action": {"type": "string", "enum": ["list", "set", "mute", "unmute"], "description": "Действие микшера"},
            "app_name": {"type": "string", "description": "Имя приложения/процесса (например Chrome, Spotify, Telegram)"},
            "level": {"type": "integer", "description": "Уровень громкости 0–100"},
            "muted": {"type": "boolean", "description": "true — выключить звук, false — включить"},
        },
        "required": [],
    },
    risk="safe",
    func=app_volume_mixer,
))

register(Action(
    name="set_brightness",
    description="Узнать, установить или отрегулировать яркость экрана компьютера/ноутбука (0–100%)",
    parameters={
        "type": "object",
        "properties": {
            "level": {"type": "integer", "description": "Точная яркость 0–100"},
            "delta": {"type": "integer", "description": "Относительный сдвиг яркости (например +10 или -15)"},
        },
        "required": [],
    },
    risk="safe",
    func=set_brightness_action,
))

register(Action(
    name="translate_screen",
    description="Распознать текст с экрана (OCR) и перевести на выбранный язык",
    parameters={
        "type": "object",
        "properties": {
            "target_lang": {"type": "string", "description": "Целевой язык (ru, en, de, es, fr, zh, ja)"},
            "image_path": {"type": "string", "description": "Необязательный путь к изображению вместо снимка экрана"},
        },
        "required": [],
    },
    risk="safe",
    func=translate_screen_action,
))

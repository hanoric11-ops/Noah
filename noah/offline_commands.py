"""Детерминированная оффлайн-грамматика быстрых команд Ноя (clean-room, Блок 9).

Обрабатывает однозначные короткие команды управления компьютером и таймером
напрямую (1–5 мс, без вызова LLM и без сетевого трафика), сохраняя полную
защиту: сложные/разговорные запросы, запросы с вложениями и активной
карточкой личности всегда уходят в основной мозг.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime
from typing import Callable


@dataclass
class OfflineCommandResult:
    matched: bool
    reply: str
    action: str
    hud: dict | None = None
    ok: bool = True


_COMPLEX_PREFIXES = (
    "как ", "почему ", "зачем ", "объясни", "расскажи", "напиши", "придумай",
    "переведи текст", "составь", "проанализируй", "что ты думаешь",
)

_RU_DAYS = ("понедельник", "вторник", "среда", "четверг", "пятница", "суббота", "воскресенье")
_RU_MONTHS = (
    "", "января", "февраля", "марта", "апреля", "мая", "июня",
    "июля", "августа", "сентября", "октября", "ноября", "декабря",
)


def _norm(text: str) -> str:
    raw = str(text or "").strip().lower().replace("ё", "е")
    if not raw:
        return ""
    cleaned = re.sub(r"[,!?;:—–.\"'«»]+", " ", raw)
    return re.sub(r"\s+", " ", cleaned).strip()


def _is_guarded_query(norm: str, raw: str) -> bool:
    if not norm or len(norm) > 68:
        return True
    if "```" in raw or "http://" in raw or "https://" in raw:
        return True
    if any(norm.startswith(p) for p in _COMPLEX_PREFIXES):
        return True
    return False


def match_and_execute_offline(
    text: str,
    *,
    has_attachments: bool = False,
    persona_slug: str = "",
    now_dt: datetime | None = None,
    volume_setter: Callable[[int], str] | None = None,
    volume_adjuster: Callable[[int], dict] | None = None,
    brightness_setter: Callable[[int], dict] | None = None,
    brightness_adjuster: Callable[[int], dict] | None = None,
    media_sender: Callable[[str], dict] | None = None,
    media_status_fn: Callable[[], dict] | None = None,
    app_volume_fn: Callable[..., dict] | None = None,
    park_fn: Callable[[str], dict] | None = None,
    resume_fn: Callable[[], dict] | None = None,
    battery_fn: Callable[[], dict | None] | None = None,
    keep_awake_fn: Callable[..., dict] | None = None,
    timer_fn: Callable[..., dict] | None = None,
) -> OfflineCommandResult | None:
    """Распознать и мгновенно выполнить однозначную локальную команду без LLM."""
    if has_attachments or persona_slug:
        return None
    raw = str(text or "").strip()
    norm = _norm(raw)
    if _is_guarded_query(norm, raw):
        return None

    # ── 1. Время и дата ──────────────────────────────────────────────────
    if norm in ("который час", "сколько времени", "сколько время", "время сейчас", "текущее время", "what time is it"):
        dt = now_dt or datetime.now()
        t_str = dt.strftime("%H:%M")
        return OfflineCommandResult(
            matched=True,
            reply=f"Сейчас {t_str}.",
            action="offline_time",
            hud={"badge": "🕒", "title": t_str, "text": "Текущее время"},
        )

    if norm in ("какая дата", "какое сегодня число", "какой сегодня день", "сегодняшняя дата", "what date is it"):
        dt = now_dt or datetime.now()
        wday = _RU_DAYS[dt.weekday()]
        mname = _RU_MONTHS[dt.month]
        d_str = f"{dt.day} {mname} {dt.year} ({wday})"
        return OfflineCommandResult(
            matched=True,
            reply=f"Сегодня {d_str}.",
            action="offline_date",
            hud={"badge": "📅", "title": f"{dt.day} {mname}", "text": wday.capitalize()},
        )

    # ── 2. Батарея / заряд ───────────────────────────────────────────────
    if norm in ("заряд батареи", "сколько заряд", "сколько заряда", "батарея", "уровень заряда"):
        batt = None
        if battery_fn is not None:
            batt = battery_fn()
        else:
            try:
                import psutil
                b = psutil.sensors_battery()
                if b is not None:
                    batt = {"percent": int(round(b.percent)), "plugged": bool(b.power_plugged)}
            except Exception:
                batt = None
        if not batt:
            return OfflineCommandResult(matched=True, reply="Датчик батареи недоступен (стационарный ПК или нет доступа).", action="offline_battery")
        pct = int(batt.get("percent", 0))
        plugged = bool(batt.get("plugged"))
        plug_txt = "от сети" if plugged else "от батареи"
        return OfflineCommandResult(
            matched=True,
            reply=f"Заряд батареи: {pct}% ({plug_txt}).",
            action="offline_battery",
            hud={"badge": "🔋" if plugged else "🪫", "title": f"Заряд {pct}%", "text": plug_txt},
        )

    # ── 3. Точная громкость / шаг громкости ─────────────────────────────
    m_vol = re.fullmatch(r"(?:поставь |сделай |установи )?(?:громкость|звук)(?: на)? (\d{1,3})\s*%?", norm)
    if m_vol:
        lvl = max(0, min(100, int(m_vol.group(1))))
        if volume_setter is None:
            from noah.actions.system import set_volume as volume_setter
        msg = volume_setter(lvl)
        ok = not str(msg).lower().startswith(("ошибка", "не удалось"))
        return OfflineCommandResult(
            matched=True,
            reply=str(msg),
            action="offline_volume_set",
            hud={"badge": "🔊", "title": f"Громкость {lvl}%", "text": "Установлено оффлайн"},
            ok=ok,
        )

    if norm in ("сделай тише", "потише", "тише", "убавь звук", "убавь громкость"):
        if volume_adjuster is None:
            from noah.media_control import adjust_volume as volume_adjuster
        res = volume_adjuster(-10)
        lvl = res.get("level", "?")
        return OfflineCommandResult(
            matched=True,
            reply=f"Убавил громкость до {lvl}%." if res.get("ok") else str(res.get("message") or res.get("error") or "Не удалось изменить громкость."),
            action="offline_volume_down",
            hud={"badge": "🔉", "title": f"Громкость {lvl}%", "text": "-10%"},
            ok=bool(res.get("ok")),
        )

    if norm in ("сделай громче", "погромче", "громче", "прибавь звук", "прибавь громкость"):
        if volume_adjuster is None:
            from noah.media_control import adjust_volume as volume_adjuster
        res = volume_adjuster(10)
        lvl = res.get("level", "?")
        return OfflineCommandResult(
            matched=True,
            reply=f"Прибавил громкость до {lvl}%." if res.get("ok") else str(res.get("message") or res.get("error") or "Не удалось изменить громкость."),
            action="offline_volume_up",
            hud={"badge": "🔊", "title": f"Громкость {lvl}%", "text": "+10%"},
            ok=bool(res.get("ok")),
        )

    if norm in ("выключи звук", "без звука", "заглуши звук", "mute"):
        if media_sender is None:
            from noah.media_control import send_media_command as media_sender
        res = media_sender("mute")
        return OfflineCommandResult(
            matched=True,
            reply="Переключил системный звук (mute)." if res.get("ok") else str(res.get("error") or "Не удалось переключить mute."),
            action="offline_mute",
            hud={"badge": "🔇", "title": "Звук выкл/вкл", "text": "Mute"},
            ok=bool(res.get("ok")),
        )

    # ── 4. Яркость экрана ────────────────────────────────────────────────
    m_br = re.fullmatch(r"(?:поставь |сделай |установи )?яркость(?: экрана)?(?: на)? (\d{1,3})\s*%?", norm)
    if m_br:
        lvl = max(5, min(100, int(m_br.group(1))))
        if brightness_setter is None:
            from noah.media_control import set_brightness as brightness_setter
        res = brightness_setter(lvl)
        return OfflineCommandResult(
            matched=True,
            reply=str(res.get("message") or f"Яркость {lvl}%.") if res.get("ok") else str(res.get("error") or "Яркость недоступна."),
            action="offline_brightness_set",
            hud={"badge": "☀", "title": f"Яркость {lvl}%", "text": "Экран"},
            ok=bool(res.get("ok")),
        )

    if norm in ("ярче", "прибавь яркость", "сделай ярче", "увеличь яркость"):
        if brightness_adjuster is None:
            from noah.media_control import adjust_brightness as brightness_adjuster
        res = brightness_adjuster(10)
        lvl = res.get("level", "?")
        return OfflineCommandResult(
            matched=True,
            reply=f"Яркость экрана: {lvl}%." if res.get("ok") else str(res.get("error") or "Яркость недоступна."),
            action="offline_brightness_up",
            hud={"badge": "☀", "title": f"Яркость {lvl}%", "text": "+10%"},
            ok=bool(res.get("ok")),
        )

    if norm in ("темнее", "убавь яркость", "сделай темнее", "понизь яркость"):
        if brightness_adjuster is None:
            from noah.media_control import adjust_brightness as brightness_adjuster
        res = brightness_adjuster(-10)
        lvl = res.get("level", "?")
        return OfflineCommandResult(
            matched=True,
            reply=f"Яркость экрана: {lvl}%." if res.get("ok") else str(res.get("error") or "Яркость недоступна."),
            action="offline_brightness_down",
            hud={"badge": "🌙", "title": f"Яркость {lvl}%", "text": "-10%"},
            ok=bool(res.get("ok")),
        )

    # ── 5. Медиа-плеер ───────────────────────────────────────────────────
    media_aliases = {
        "пауза": ("play_pause", "Переключил воспроизведение (пауза/старт)."),
        "поставь на паузу": ("pause", "Поставил музыку на паузу."),
        "продолжи музыку": ("play", "Возобновил воспроизведение."),
        "продолжи трек": ("play", "Возобновил воспроизведение."),
        "следующий трек": ("next", "Переключил на следующий трек."),
        "дальше трек": ("next", "Переключил на следующий трек."),
        "предыдущий трек": ("prev", "Вернул предыдущий трек."),
    }
    if norm in media_aliases:
        cmd, msg = media_aliases[norm]
        if media_sender is None:
            from noah.media_control import send_media_command as media_sender
        res = media_sender(cmd)
        return OfflineCommandResult(
            matched=True,
            reply=msg if res.get("ok") else str(res.get("error") or msg),
            action=f"offline_media_{cmd}",
            hud={"badge": "♪", "title": msg[:34], "text": "Медиа"},
            ok=bool(res.get("ok")),
        )

    if norm in ("что сейчас играет", "какой трек играет", "что играет"):
        if media_status_fn is None:
            from noah.media_control import get_media_status as media_status_fn
        st = media_status_fn()
        title = str(st.get("title") or "").strip()
        artist = str(st.get("artist") or "").strip()
        if title:
            full = f"{artist} — {title}" if artist else title
            return OfflineCommandResult(matched=True, reply=f"Сейчас в плеере: {full}.", action="offline_now_playing")
        return OfflineCommandResult(matched=True, reply="Сейчас ничего не воспроизводится.", action="offline_now_playing")

    # ── 6. По-приложенческий микшер ──────────────────────────────────────
    m_app_mute = re.fullmatch(r"(?:заглуши|выключи звук в|выключи звук) ([a-zа-я0-9._-]{2,28})", norm)
    if m_app_mute and m_app_mute.group(1) not in ("звук", "микрофон", "все", "ноутбук", "компьютер"):
        app_target = m_app_mute.group(1)
        if app_volume_fn is None:
            from noah.media_control import set_app_volume as app_volume_fn
        res = app_volume_fn(app_target, muted=True)
        if res.get("ok"):
            matched = ", ".join(res.get("matched") or [app_target])
            return OfflineCommandResult(
                matched=True,
                reply=f"Выключил звук для {matched}.",
                action="offline_app_mute",
                hud={"badge": "🔇", "title": matched[:28], "text": "Звук приложения выкл"},
            )
        return OfflineCommandResult(matched=True, reply=str(res.get("error") or f"Приложение {app_target} не найдено."), action="offline_app_mute", ok=False)

    m_app_vol = re.fullmatch(r"громкость ([a-zа-я0-9._-]{2,28}) (\d{1,3})\s*%?", norm)
    if m_app_vol:
        app_target = m_app_vol.group(1)
        lvl = max(0, min(100, int(m_app_vol.group(2))))
        if app_volume_fn is None:
            from noah.media_control import set_app_volume as app_volume_fn
        res = app_volume_fn(app_target, level_pct=lvl)
        if res.get("ok"):
            matched = ", ".join(res.get("matched") or [app_target])
            return OfflineCommandResult(
                matched=True,
                reply=f"Громкость {matched}: {lvl}%.",
                action="offline_app_volume",
                hud={"badge": "🔊", "title": f"{matched[:20]} {lvl}%", "text": "Микшер приложений"},
            )
        return OfflineCommandResult(matched=True, reply=str(res.get("error") or f"Приложение {app_target} не найдено."), action="offline_app_volume", ok=False)

    # ── 7. Park & Resume (отложить / вернуть задачу) ─────────────────────
    m_park = re.fullmatch(r"(?:запаркуй|отложи)(?: задачу)? (.{2,60})", norm)
    if m_park and park_fn is not None:
        res = park_fn(m_park.group(1).strip())
        if res.get("ok"):
            item = res.get("item") or {}
            return OfflineCommandResult(
                matched=True,
                reply=f"Запарковал задачу «{item.get('title', m_park.group(1))}». Когда вернётесь — скажите «верни отложенное».",
                action="offline_park_task",
                hud={"badge": "🅿", "title": "Задача отложена", "text": str(item.get("title") or "")[:40]},
            )
        return OfflineCommandResult(matched=True, reply=str(res.get("error") or "Не удалось отложить задачу."), action="offline_park_task", ok=False)

    if norm in ("верни отложенное", "верни задачу", "возобнови отложенное", "что я отложил") and resume_fn is not None:
        res = resume_fn()
        if res.get("ok"):
            return OfflineCommandResult(
                matched=True,
                reply=str(res.get("summary") or f"Возвращаю задачу: {(res.get('item') or {}).get('title', '')}"),
                action="offline_resume_task",
                hud={"badge": "▶", "title": "Возврат к задаче", "text": str((res.get("item") or {}).get("title") or "")[:40]},
            )
        return OfflineCommandResult(matched=True, reply=str(res.get("error") or "Отложенных задач пока нет."), action="offline_resume_task")

    # ── 8. Кофе-режим (Keep Awake) и быстрый таймер ──────────────────────
    if norm in ("не спи", "не усыпляй пк", "не усыпляй экран", "кофе режим", "включи кофе", "включи кофе режим", "keep awake"):
        if keep_awake_fn is None:
            from noah.island_tools import get_keep_awake_controller
            ctrl = get_keep_awake_controller()
            res = ctrl.enable(duration_min=0, keep_display=True)
        else:
            res = keep_awake_fn(True)
        return OfflineCommandResult(
            matched=True,
            reply=str(res.get("summary") or "Кофе-режим включён — экран и ПК не уснут."),
            action="offline_keep_awake_on",
            hud=({"badge": "☕", "title": "Не спать: ВКЛ", "text": "Кофе-режим активен"}
                 if res.get("ok", True) else
                 {"badge": "⚠", "title": "Не спать: ошибка", "text": str(res.get("error") or res.get("summary") or "Недоступно")}),
            ok=bool(res.get("ok", True)),
        )

    if norm in ("выключи кофе", "выключи кофе режим", "можно спать", "разреши сон", "отключи не спать"):
        if keep_awake_fn is None:
            from noah.island_tools import get_keep_awake_controller
            ctrl = get_keep_awake_controller()
            res = ctrl.disable()
        else:
            res = keep_awake_fn(False)
        return OfflineCommandResult(
            matched=True,
            reply=str(res.get("summary") or "Кофе-режим выключен."),
            action="offline_keep_awake_off",
            hud=({"badge": "🌙", "title": "Не спать: ВЫКЛ", "text": "Обычный режим сна"}
                 if res.get("ok", True) else
                 {"badge": "⚠", "title": "Не спать: ошибка", "text": str(res.get("error") or res.get("summary") or "Недоступно")}),
            ok=bool(res.get("ok", True)),
        )

    m_tmr = re.fullmatch(r"(?:поставь |запусти |включи )?таймер(?: на)? (\d{1,3})\s*(?:мин|минут|минуту|минуты|m)", norm)
    if m_tmr:
        mins = max(1, min(360, int(m_tmr.group(1))))
        if timer_fn is None:
            from noah.island_tools import get_timer_manager
            tm = get_timer_manager().start_timer(minutes=mins, label=f"Таймер {mins}м")
        else:
            tm = timer_fn(mins, f"Таймер {mins}м")
        return OfflineCommandResult(
            matched=True,
            reply=f"Запустил таймер на {mins} мин ({tm.get('remaining_str', '')}).",
            action="offline_timer_start",
            hud={"badge": "⏱", "title": f"Таймер {mins} мин", "text": str(tm.get("label") or "Островок")},
        )

    # ── 9. Сейф секретов, 3D CAD пресеты и поиск навыков ────────────────
    if norm in ("секреты", "список секретов", "среды сейфа", "покажи сейф", "ключи в сейфе", "vault list"):
        try:
            from noah.secrets_vault import get_vault
            v = get_vault()
            env_rows = v.list_envs()
            envs = [str(e.get("env") or "") for e in env_rows]
            total = sum(int(e.get("count") or 0) for e in env_rows)
            return OfflineCommandResult(
                matched=True,
                reply=f"Среды сейфа: {', '.join(envs)}. Сохранено секретов: {total}.",
                action="offline_vault_list",
                hud={"badge": "🔐", "title": f"Сейф: {total} ключей", "text": f"Среды: {', '.join(envs[:4])}"},
            )
        except Exception as exc:
            return OfflineCommandResult(matched=True, reply=f"Ошибка сейфа: {exc}", action="offline_vault_list", ok=False)

    if norm in ("3d пресеты", "3d модели", "cad пресеты", "пресеты 3d"):
        from noah.cad3d import CAD_PRESETS
        names = ", ".join(sorted(CAD_PRESETS.keys()))
        return OfflineCommandResult(
            matched=True,
            reply=f"Доступны встроенные 3D CAD-пресеты (STL/OBJ/GLB/SVG): {names}.",
            action="offline_cad_presets",
            hud={"badge": "🧊", "title": f"3D CAD ({len(CAD_PRESETS)})", "text": names[:48]},
        )

    m_fskill = re.fullmatch(r"(?:найди|подбери|поищи) навык(?:и)? (?:для |под )?(.{2,80})", norm)
    if m_fskill:
        q_task = m_fskill.group(1).strip()
        try:
            from noah.skill_finder import find_skills_for_task
            res = find_skills_for_task(q_task, top_k=4)
            bps = res.get("blueprints") or []
            inst = res.get("installed") or []
            parts: list[str] = []
            for m in inst[:2]:
                parts.append(f"{m['name']} (встроенный)")
            for m in bps[:2]:
                parts.append(f"{m['slug']} (к установке)")
            if parts:
                top_s = "; ".join(parts)
                return OfflineCommandResult(
                    matched=True,
                    reply=f"Подобрал навыки под «{q_task}»: {top_s}.",
                    action="offline_find_skills",
                    hud={"badge": "🧩", "title": "Навыки найдены", "text": top_s[:48]},
                )
            return OfflineCommandResult(matched=True, reply=f"Готовые навыки под «{q_task}» не нашлись — могу создать через skill_forge.", action="offline_find_skills")
        except Exception as exc:
            return OfflineCommandResult(matched=True, reply=f"Ошибка поиска навыков: {exc}", action="offline_find_skills", ok=False)

    return None

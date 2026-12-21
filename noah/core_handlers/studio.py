"""Bus handler for creative studio requests."""
from __future__ import annotations

from typing import Any


def handle_studio(core: Any, bus: Any, message: dict) -> None:
    """Handle a Studio request and preserve progress/result bus payloads."""
    msg_type = str(message.get("type", ""))
    if msg_type == "studio.action":
        act = str(message.get("action", "status") or "status").strip().lower()
        out_msg = ""
        out_ok = True
        gallery = None
        engines = None
        def _sprog(pct: int, note: str = "") -> None:
            bus.send({"type": "studio.progress", "pct": int(pct), "note": str(note or "")})
        def _studio_msg_ok(txt: str) -> bool:
            low = str(txt or "").lower()
            bad_markers = (
                "не доступен", "недоступен", "отклонил", "нет ни одной",
                "пустой промпт", "пустой запрос", "ошибка", "не найден",
                "не установлен", "не удалось", "завершилась с ошибкой",
                "не завершилась", "пустой ответ", "отсутствуют ноды",
                "истекло", "не подтверждён", "не сохранён локально",
            )
            return not any(m in low for m in bad_markers)
        if act == "status":
            from noah.actions.studio import discover_studio_engines, studio_gallery_data, studio_status
            out_msg = studio_status()
            engines = discover_studio_engines()
            gallery = studio_gallery_data(limit=24)
        elif act == "collect":
            from noah.actions.studio import studio_collect_result, studio_gallery_data
            out_msg = studio_collect_result(str(message.get("prompt_id") or ""))
            out_ok = "Файл:" in out_msg and _studio_msg_ok(out_msg)
            gallery = studio_gallery_data(limit=24)
        elif act == "image":
            from noah.actions.studio import studio_gallery_data, studio_generate_image
            _sprog(15, "Отправляю задание на генерацию изображения…")
            out_msg = studio_generate_image(
                prompt=str(message.get("prompt", "") or ""),
                steps=int(message.get("steps", 20) or 20),
                width=int(message.get("width", 512) or 512),
                height=int(message.get("height", 512) or 512),
                style=str(message.get("style", "") or ""),
            )
            step_ok = _studio_msg_ok(out_msg)
            out_ok = True if "не доступен" in out_msg.lower() else step_ok
            _sprog(100 if step_ok else 0, "Готово" if step_ok else "")
            gallery = studio_gallery_data(limit=24)
        elif act == "video":
            from noah.actions.studio import studio_gallery_data, studio_video
            _sprog(15, "Запускаю генерацию видео…")
            out_msg = studio_video(
                prompt=str(message.get("prompt", "") or ""),
                frames=int(message.get("frames", 16) or 16),
                style=str(message.get("style", "") or ""),
            )
            step_ok = _studio_msg_ok(out_msg)
            out_ok = True if "не доступен" in out_msg.lower() else step_ok
            _sprog(100 if step_ok else 0, "Готово" if step_ok else "")
            gallery = studio_gallery_data(limit=24)
        elif act == "movie":
            from noah.actions.studio import studio_gallery_data, studio_movie
            _sprog(15, "Собираю фильм по сценарию…")
            out_msg = studio_movie(
                prompt=str(message.get("prompt", "") or ""),
                script=str(message.get("script", "") or ""),
            )
            step_ok = _studio_msg_ok(out_msg)
            out_ok = True if "не доступен" in out_msg.lower() else step_ok
            _sprog(100 if step_ok else 0, "Готово" if step_ok else "")
            gallery = studio_gallery_data(limit=24)
        elif act == "text":
            from noah.actions.studio import studio_text
            _sprog(20, "Генерирую текст…")
            out_msg = studio_text(
                prompt=str(message.get("prompt", "") or ""),
                max_words=int(message.get("max_words", 600) or 600),
            )
            out_ok = _studio_msg_ok(out_msg)
            _sprog(100 if out_ok else 0, "Готово" if out_ok else "")
        elif act == "book":
            from noah.actions.studio import generate_book_structured, studio_gallery_data
            res_b = generate_book_structured(
                title=str(message.get("title", "") or ""),
                topic=str(message.get("prompt", "") or message.get("topic", "") or ""),
                chapters=int(message.get("chapters", 3) or 3),
                fmt=str(message.get("fmt", "md") or "md"),
                progress_cb=_sprog,
            )
            out_ok = bool(res_b.get("ok", True)) if isinstance(res_b, dict) else False
            msg_b = str(res_b.get("message") or res_b) if isinstance(res_b, dict) else str(res_b)
            prev_b = str(res_b.get("preview") or "").strip() if isinstance(res_b, dict) else ""
            out_msg = f"{msg_b}\n\n{prev_b}" if prev_b else msg_b
            gallery = studio_gallery_data(limit=24)
        elif act == "engine":
            from noah.actions.studio import (
                discover_studio_engines,
                studio_engine_control,
                studio_engine_install,
            )
            sub = str(message.get("sub", "status") or "status").strip().lower()
            eng = str(message.get("engine", "comfyui") or "comfyui").strip().lower()
            if sub == "install":
                _sprog(20, f"Устанавливаю движок {eng} (git clone + зависимости)…")
                res = studio_engine_install(engine=eng, target_dir=str(message.get("path", "") or ""))
            else:
                _sprog(25, f"Проверяю и запускаю движок {eng}…")
                res = studio_engine_control(engine=eng, command=sub)
            out_ok = bool(res.get("ok", True)) if isinstance(res, dict) else True
            out_msg = str((res.get("message") if isinstance(res, dict) else res) or "")
            if out_ok:
                _sprog(100, "Готово")
            engines = discover_studio_engines()
        elif act == "open":
            from noah.actions.files import open_path
            p = str(message.get("path", "") or "").strip()
            out_msg = open_path(p) if p else "Путь файла не указан."
        bus.send({"type": "studio.result", "ok": out_ok, "action": act,
                  "message": out_msg, "gallery": gallery, "engines": engines})
        return

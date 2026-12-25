"""Feature handlers for the translator bus domain."""
from __future__ import annotations

from typing import Any


def handle_translator(
    core: Any,
    bus: Any,
    message: dict[str, Any],
    msg_type: str,
) -> None:
    """Handle the selected domain messages without importing noah.core."""
    if msg_type == "translator.action":
        from noah.screen_translator import (
            _capture_region,
            clear_translation_history,
            translate_screen,
            translate_text,
            translation_history,
        )
        act = str(message.get("action") or "capture_translate").strip().lower()
        target_lang = str(message.get("target_lang") or "ru")
        if act == "history":
            bus.send({"type": "translator.result", "ok": True, "action": act, "history": translation_history()})
            return
        if act == "clear_history":
            clear_translation_history()
            bus.send({"type": "translator.result", "ok": True, "action": act, "history": []})
            return
        if act == "translate_text":
            tr = translate_text(str(message.get("text") or ""), target_lang=target_lang, router=getattr(core, "_router", None))
            bus.send({"type": "translator.result", "action": act, **tr})
            return
        if act != "capture_translate":
            bus.send({"type": "translator.result", "ok": False, "action": act, "error": "Неизвестное действие переводчика."})
            return
        raw_region = message.get("region")
        region = _capture_region(raw_region)
        if raw_region is not None and region is None:
            bus.send({"type": "translator.result", "ok": False, "action": act,
                      "error": "Некорректная область экрана; снимок не сделан."})
            return
        res = translate_screen(
            target_lang=target_lang,
            region=region,
            image_path=message.get("image_path"),
            router=getattr(core, "_router", None),
            config=getattr(core, "_config", None),
        )
        bus.send({"type": "translator.result", "action": act, **res})
        return

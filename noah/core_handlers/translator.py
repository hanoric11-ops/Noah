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
        raw_region = message.get("region")
        region = None
        if isinstance(raw_region, (list, tuple)) and len(raw_region) == 4 and not any(isinstance(x, bool) for x in raw_region):
            try:
                import math as _math
                nums = [float(x) for x in raw_region]
                if all(_math.isfinite(x) for x in nums) and nums[2] > 0 and nums[3] > 0:
                    region = [int(round(x)) for x in nums]
            except (TypeError, ValueError, OverflowError):
                region = None
        res = translate_screen(
            target_lang=target_lang,
            region=region,
            image_path=message.get("image_path"),
            router=getattr(core, "_router", None),
            config=getattr(core, "_config", None),
        )
        bus.send({"type": "translator.result", "action": act, **res})
        return

"""Feature handlers for the game coach bus domain."""
from __future__ import annotations

from typing import Any


def handle_game_coach(
    core: Any,
    bus: Any,
    message: dict[str, Any],
    msg_type: str,
) -> None:
    """Handle the selected domain messages without importing noah.core."""
    if msg_type == "game_coach.action":
        from noah import DATA_DIR as _data_dir
        from noah.game_coach import GameCoachEngine

        act = str(message.get("action") or "coach").strip().lower()
        eng = GameCoachEngine(_data_dir)
        if act == "detect":
            det = eng.detect_active_game()
            bus.send({"type": "game_coach.result", "ok": True, "action": act, **det})
            return
        if act in ("summary", "status"):
            sum_d = eng.session_summary()
            bus.send({"type": "game_coach.result", "ok": True, "action": act, **sum_d})
            return
        res = eng.coach_from_screen(
            question=str(message.get("question") or ""),
            image_path=str(message.get("image_path") or ""),
            ocr_text=message.get("ocr_text"),
            router=getattr(core, "_router", None),
            game_hint=str(message.get("game_hint") or ""),
        )
        bus.send({"type": "game_coach.result", "action": act, **res})
        return

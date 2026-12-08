"""Действия Блока 5: Игровой коуч (screen coaching) и Быстрая палитра команд."""
from __future__ import annotations

import json

from noah import DATA_DIR
from noah.actions import Action, register


def game_coach(
    action: str = "coach",
    question: str = "",
    game_hint: str = "",
    image_path: str = "",
) -> str:
    """Игровой Companion & Screen Coaching: распознаёт игру, анализирует экран и даёт подсказку."""
    from noah.game_coach import GameCoachEngine

    eng = GameCoachEngine(DATA_DIR)
    act = (action or "coach").strip().lower()
    if act == "detect":
        return json.dumps(eng.detect_active_game(), ensure_ascii=False, indent=2)
    if act in ("summary", "status"):
        return json.dumps(eng.session_summary(), ensure_ascii=False, indent=2)
    res = eng.coach_from_screen(
        question=question,
        image_path=image_path,
        game_hint=game_hint,
    )
    return str(res.get("advice") or json.dumps(res, ensure_ascii=False))


def quick_command(query: str = "") -> str:
    """Поиск по палитре команд Ноя или быстрое вычисление выражения (= 24*60)."""
    from noah.quick_palette import RecentPaletteStore, search_palette_commands

    recent = RecentPaletteStore(DATA_DIR).load()
    items = search_palette_commands(query, recent_ids=recent, limit=8)
    return json.dumps(items, ensure_ascii=False, indent=2)


register(
    Action(
        name="game_coach",
        description="Игровой Companion и Screen Coaching: распознавание игры, OCR экрана и честные тактические/крафтовые подсказки",
        parameters={
            "type": "object",
            "properties": {
                "action": {"type": "string", "description": "coach, detect, summary"},
                "question": {"type": "string", "description": "Вопрос игрока о ситуации на экране"},
                "game_hint": {"type": "string", "description": "Название игры (если нужно указать явно)"},
                "image_path": {"type": "string", "description": "Путь к снимку экрана (необязательно)"},
            },
            "required": [],
        },
        risk="safe",
        func=game_coach,
    )
)

register(
    Action(
        name="quick_command",
        description="Быстрая палитра команд Ноя: поиск действий/разделов панели и безопасный калькулятор выражений",
        parameters={
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Запрос команды или выражение (= 1920*1080)"},
            },
            "required": [],
        },
        risk="safe",
        func=quick_command,
    )
)

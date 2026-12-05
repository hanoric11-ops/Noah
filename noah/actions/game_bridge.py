"""Действия игрового моста Ноя (v0.37 шаг 7: №29 Airi game bridge)."""
from __future__ import annotations

import json

from noah.actions import Action, register
from noah.game_bridge import ALLOWED_GAME_COMMANDS, get_bridge


def game_status() -> str:
    """Текущее состояние игрового моста и игрока (safe)."""
    return json.dumps(get_bridge().status(), ensure_ascii=False, indent=2)


def game_connect(game: str = "minecraft", host: str = "127.0.0.1", port: int = 25575) -> str:
    """Подключить игровой мост к локальному игровому клиенту/боту (confirm)."""
    ok, msg = get_bridge().connect(game=game, host=host, port=port)
    return msg if ok else f"Ошибка подключения игрового моста: {msg}"


def game_command(command: str, args: dict | None = None) -> str:
    """Отправить разрешённую игровую команду боту (confirm, с DLP-проверкой)."""
    ok, msg, _item = get_bridge().enqueue_command(command=command, args=args)
    return msg if ok else f"Ошибка игровой команды: {msg}"


def game_disconnect() -> str:
    """Отключить игровой мост (safe)."""
    _ok, msg = get_bridge().disconnect()
    return msg


register(Action(
    name="game_status",
    description="Показать статус игрового моста (Airi) и телеметрию персонажа.",
    parameters={"type": "object", "properties": {}, "required": []},
    risk="safe",
    func=game_status,
))

register(Action(
    name="game_connect",
    description=(
        "Подключить игровой мост к локальному игровому боту (Minecraft и т.п.). "
        "Вызывай ТОЛЬКО когда пользователь явно просит подключиться к игре."
    ),
    parameters={
        "type": "object",
        "properties": {
            "game": {"type": "string", "description": "Игра (например minecraft).", "default": "minecraft"},
            "host": {"type": "string", "description": "Хост бота (обычно 127.0.0.1).", "default": "127.0.0.1"},
            "port": {"type": "integer", "description": "Порт бота (1..65535).", "default": 25575},
        },
        "required": [],
    },
    risk="confirm",
    func=game_connect,
    details_fn=lambda a: [f"Игровой мост: {a.get('game', 'minecraft')} @ {a.get('host', '127.0.0.1')}:{a.get('port', 25575)}"],
))

register(Action(
    name="game_command",
    description=f"Отправить команду игровому боту ({', '.join(ALLOWED_GAME_COMMANDS)}).",
    parameters={
        "type": "object",
        "properties": {
            "command": {"type": "string", "enum": list(ALLOWED_GAME_COMMANDS)},
            "args": {"type": "object", "description": "Параметры команды (без секретов и личных данных)."},
        },
        "required": ["command"],
    },
    risk="confirm",
    func=game_command,
    details_fn=lambda a: [f"Команда боту: {a.get('command', '?')}"],
))

register(Action(
    name="game_disconnect",
    description="Отключить игровой мост Ноя.",
    parameters={"type": "object", "properties": {}, "required": []},
    risk="safe",
    func=game_disconnect,
))

"""Игровой мост Ноя (v0.37 шаг 7: Airi-стиль, Minecraft/локальные игры).

Позволяет Ною безопасно взаимодействовать с локальными игровыми ботами
(например, Mineflayer / локальный игровой клиент по WebSocket на 127.0.0.1)
без нарушения приватности и правил надзирателя:
  • принимаются только локальные хосты (127.0.0.1 / localhost / ::1) или
    адреса из белого списка ``supervisor.ALLOWED_HOSTS``;
  • разрешён только фиксированный словарь команд (никакого eval/shell);
  • текстовые реплики в игровой чат (``say``) проходят DLP-проверку
    ``supervisor.inspect_outgoing_text``, чтобы секреты/карты не утекли.
"""
from __future__ import annotations

import json
import threading
import time
from pathlib import Path
from typing import Any

from noah.paths import app_data_dir

ALLOWED_GAME_COMMANDS = ("status", "look", "move", "follow", "gather", "craft", "say", "stop")


def _is_host_permitted(host: str) -> bool:
    h = str(host or "").strip().lower()
    if h in ("127.0.0.1", "localhost", "::1"):
        return True
    try:
        from noah.supervisor import ALLOWED_HOSTS
        allowed = [a.lower() for a, _ in ALLOWED_HOSTS]
        return any(h == a or h.endswith("." + a) for a in allowed)
    except Exception:
        return False


class GameBridge:
    """Менеджер безопасного игрового моста и состояния игрового бота."""

    def __init__(self, data_dir: str | Path | None = None) -> None:
        self._dir = Path(data_dir) if data_dir else Path(app_data_dir())
        self._file = self._dir / "game_bridge.json"
        self._lock = threading.Lock()

    def _load(self) -> dict[str, Any]:
        default = {
            "connected": False,
            "game": "",
            "host": "127.0.0.1",
            "port": 25575,
            "player": {"world": "", "health": 20, "pos": [0, 64, 0], "inventory": []},
            "queue": [],
            "updated_at": 0.0,
        }
        try:
            if self._file.is_file():
                raw = json.loads(self._file.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    default.update(raw)
        except Exception:
            pass
        return default

    def _save(self, data: dict[str, Any]) -> None:
        self._dir.mkdir(parents=True, exist_ok=True)
        data["updated_at"] = round(time.time(), 2)
        self._file.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

    def status(self) -> dict[str, Any]:
        with self._lock:
            return self._load()

    def connect(self, game: str = "minecraft", host: str = "127.0.0.1", port: int = 25575) -> tuple[bool, str]:
        g = str(game or "minecraft").strip().lower()[:32]
        h = str(host or "127.0.0.1").strip()
        if not g:
            return False, "Укажите название игры (например minecraft)."
        if not _is_host_permitted(h):
            return False, f"Надзиратель запретил подключение игрового моста к внешнему адресу «{h}»."
        try:
            p = int(port)
            if not (1 <= p <= 65535):
                raise ValueError
        except (TypeError, ValueError):
            return False, "Некорректный порт игрового моста (1..65535)."
        with self._lock:
            st = self._load()
            st["connected"] = True
            st["game"] = g
            st["host"] = h
            st["port"] = p
            self._save(st)
        return True, f"Игровой мост подключён: {g} ({h}:{p})."

    def disconnect(self) -> tuple[bool, str]:
        with self._lock:
            st = self._load()
            st["connected"] = False
            self._save(st)
        return True, "Игровой мост отключён."

    def update_state(self, state: dict[str, Any]) -> dict[str, Any]:
        """Обновить телеметрию игрока из игры (здоровье, координаты, инвентарь)."""
        with self._lock:
            st = self._load()
            pl = dict(st.get("player") or {})
            if "world" in state:
                pl["world"] = str(state["world"])[:64]
            if "health" in state:
                try:
                    pl["health"] = max(0, min(100, int(state["health"])))
                except (TypeError, ValueError):
                    pass
            if "pos" in state and isinstance(state["pos"], (list, tuple)) and len(state["pos"]) == 3:
                try:
                    pl["pos"] = [round(float(x), 2) for x in state["pos"]]
                except (TypeError, ValueError):
                    pass
            if "inventory" in state and isinstance(state["inventory"], list):
                pl["inventory"] = [str(x)[:48] for x in state["inventory"][:24]]
            st["player"] = pl
            st["connected"] = True
            self._save(st)
            return st

    def enqueue_command(self, command: str, args: dict[str, Any] | None = None) -> tuple[bool, str, dict | None]:
        cmd = str(command or "").strip().lower()
        if cmd not in ALLOWED_GAME_COMMANDS:
            return False, f"Команда «{cmd}» не разрешена (доступны: {', '.join(ALLOWED_GAME_COMMANDS)}).", None
        clean_args: dict[str, Any] = {}
        for k, v in (args or {}).items():
            sk = str(k)[:32]
            sv = str(v)[:180] if not isinstance(v, (int, float, bool)) else v
            if isinstance(sv, str):
                try:
                    from noah.supervisor import inspect_outgoing_text
                    ok_dlp, reason = inspect_outgoing_text(sv)
                    if not ok_dlp:
                        return False, f"Команда отклонена DLP/надзирателем: {reason}", None
                except Exception:
                    pass
            clean_args[sk] = sv

        with self._lock:
            st = self._load()
            if not st.get("connected"):
                return False, "Игровой мост не подключён. Сначала вызовите game_connect.", None
            item = {"command": cmd, "args": clean_args, "ts": round(time.time(), 2)}
            q = list(st.get("queue") or [])[-19:]
            q.append(item)
            st["queue"] = q
            self._save(st)
        return True, f"Игровая команда «{cmd}» поставлена в очередь ({st['game']}).", item


_BRIDGE: GameBridge | None = None


def get_bridge() -> GameBridge:
    global _BRIDGE
    if _BRIDGE is None or str(_BRIDGE._dir) != str(app_data_dir()):
        _BRIDGE = GameBridge()
    return _BRIDGE

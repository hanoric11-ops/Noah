"""Публичный API и ленивый composition root действий Noah.

Контракт Action и хранилище находятся в :mod:`noah.actions.registry`.
Встроенные реализации загружаются только при первом запросе реестра/схемы
инструментов, чтобы лёгкие импорты (например, одного vision helper) не тянули
весь каталог плагинов. ``REGISTRY`` остаётся совместимой mapping-точкой входа.
"""
from __future__ import annotations

import importlib
from typing import Any

from . import registry as _registry
from .registry import Action, register

__all__ = [
    "Action",
    "REGISTRY",
    "effective_risk",
    "execute",
    "get_tools_schema",
    "load_builtin_actions",
    "register",
]

_BUILTINS_LOADED = False
_BUILTINS_LOADING = False


def load_builtin_actions() -> None:
    """Загрузить встроенные action-плагины один раз (идемпотентно)."""
    global _BUILTINS_LOADED, _BUILTINS_LOADING
    if _BUILTINS_LOADED or _BUILTINS_LOADING:
        return
    _BUILTINS_LOADING = True
    try:
        importlib.import_module(".builtins", __name__)
    except Exception:
        # Не сохраняем ложный loaded-флаг: повторный вызов сможет сообщить сбой.
        raise
    else:
        _BUILTINS_LOADED = True
    finally:
        _BUILTINS_LOADING = False


def _ensure_builtin_actions() -> None:
    load_builtin_actions()


def effective_risk(name: str, args: dict | None = None, cfg: dict | None = None) -> str:
    _ensure_builtin_actions()
    return _registry.effective_risk(name, args=args, cfg=cfg)


def get_tools_schema() -> list[dict]:
    _ensure_builtin_actions()
    return _registry.get_tools_schema()


def execute(
    name: str,
    args: dict,
    *,
    confirmed: bool = False,
) -> str:
    _ensure_builtin_actions()
    return _registry.execute(name, args, confirmed=confirmed)


def __getattr__(name: str) -> Any:
    # Compatibility for existing callers using ``from noah.actions import REGISTRY``.
    # The first access loads plugins, then returns the canonical mutable registry.
    if name == "REGISTRY":
        _ensure_builtin_actions()
        return _registry.REGISTRY
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")

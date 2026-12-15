"""Операции llama-server, регистрируемые сервером при импорте.

Разрыв импортного цикла ``noah.brains.llamacpp <-> noah.llama_server``:
провайдер больше не импортирует сервер напрямую — ``llama_server``
регистрирует ``is_up``/``ensure_for_config`` в ``OPS`` при своём импорте,
а до этого (и под pytest) ленивый старт честно возвращает ``False``.
"""
from __future__ import annotations

OPS: dict = {}


def is_up(*args, **kwargs) -> bool:
    fn = OPS.get("is_up")
    return bool(fn and fn(*args, **kwargs))


def ensure_for_config() -> dict:
    fn = OPS.get("ensure_for_config")
    try:
        return dict(fn()) if fn else {}
    except Exception:
        return {}

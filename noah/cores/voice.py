"""Voice I/O core/service.

Responsibilities: wake word, STT, TTS, and voice command routing.
Runs as an in-process lifecycle service owned by the main core.
"""
from __future__ import annotations

from typing import Any

from .base import CoreDescriptor


def _health() -> dict[str, Any]:
    try:
        from noah.core_voice_runtime import VoiceService  # noqa: F401

        return {"ok": True, "importable": True}
    except Exception as exc:
        return {"ok": False, "importable": False, "error": f"{type(exc).__name__}: {exc}"}


DESCRIPTOR = CoreDescriptor(
    name="voice",
    role="voice-io",
    description=(
        "Голосовое ядро: wake-word, распознавание/синтез речи и голосовые команды "
        "(in-process сервис, управляется основным ядром)."
    ),
    process_isolated=False,
    entrypoint="noah.core_voice_runtime:VoiceService",
    protocol="in-process Python API + audio devices",
    owns=("wake-word", "stt", "tts", "voice-commands"),
    health=_health,
)

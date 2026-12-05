"""Действие voice_studio (Этап 3: эмоции, многоголосые диалоги и Qwen3-TTS клон)."""
from __future__ import annotations

import json

from noah.actions import Action, register
from noah.voice_director import EMOTION_PRESETS, Qwen3TTSStudio, get_latency_profiler, parse_speech_script
from noah.voice_engine import BLUE_VOICES


def voice_studio(
    action: str = "status",
    script: str = "",
    dialogue_mode: bool = False,
    auto_emotion: bool = False,
    name: str = "",
    ref_wav: str = "",
    ref_text: str = "",
    profile_name: str = "",
) -> str:
    """Управление голосовым режиссёром (Blue TTS v3 + опционально Qwen3-TTS)."""
    act = str(action or "status").strip().lower()
    studio = Qwen3TTSStudio()

    if act == "status":
        st = studio.status()
        st["emotions"] = sorted(EMOTION_PRESETS.keys())
        st["blue_voices"] = sorted(BLUE_VOICES.keys())
        st["synthesizers"] = studio.list_synthesizers()
        st["latency"] = get_latency_profiler().summary()
        return json.dumps(st, ensure_ascii=False, indent=2)

    if act == "setup_check":
        return json.dumps(studio.check_qwen3_setup(), ensure_ascii=False, indent=2)

    if act == "latency_report":
        return json.dumps({
            "summary": get_latency_profiler().summary(),
            "report": get_latency_profiler().format_report(),
        }, ensure_ascii=False, indent=2)

    if act == "synthesizers":
        return json.dumps(studio.list_synthesizers(), ensure_ascii=False, indent=2)

    if act == "parse_dialogue":
        segs = parse_speech_script(
            script,
            dialogue_mode=bool(dialogue_mode),
            auto_emotion=bool(auto_emotion),
        )
        return json.dumps([s.to_dict() for s in segs], ensure_ascii=False, indent=2)

    if act == "list_clones":
        return json.dumps(studio.list_profiles(), ensure_ascii=False, indent=2)

    if act == "register_clone":
        ok, msg = studio.register_profile(name=name, ref_wav=ref_wav, ref_text=ref_text)
        return msg if ok else f"Ошибка регистрации голоса: {msg}"

    if act == "synthesize":
        res = studio.synthesize_or_fallback(script, profile_name=profile_name)
        return json.dumps(res, ensure_ascii=False, indent=2)

    return (
        f"Неизвестное под-действие voice_studio: «{act}». "
        "Доступно: status, setup_check, latency_report, synthesizers, parse_dialogue, list_clones, register_clone, synthesize."
    )


def _voice_studio_risk(args: dict) -> str:
    act = str((args or {}).get("action", "status")).strip().lower()
    if act in ("status", "setup_check", "latency_report", "parse_dialogue", "list_clones", "synthesizers"):
        return "safe"
    return "confirm"


register(Action(
    name="voice_studio",
    description=(
        "Голосовая студия (Этап 3 + Этап 5.2): эмоции (fish-speech), многоголосые диалоги "
        "(vibevoice) поверх Blue TTS v3, проверка Qwen3-TTS / qwentts.cpp и замеры задержек."
    ),
    parameters={
        "type": "object",
        "properties": {
            "action": {"type": "string", "enum": ["status", "setup_check", "latency_report", "synthesizers", "parse_dialogue", "list_clones", "register_clone", "synthesize"]},
            "script": {"type": "string", "description": "Текст с маркерами [joy]/[calm]/[speaker: adam] или диалог."},
            "dialogue_mode": {"type": "boolean", "default": False},
            "auto_emotion": {"type": "boolean", "default": False},
            "name": {"type": "string", "description": "Имя профиля клона (register_clone)."},
            "ref_wav": {"type": "string", "description": "Путь к референсному WAV (>= 1.5 с)."},
            "ref_text": {"type": "string", "description": "Расшифровка референсного WAV."},
            "profile_name": {"type": "string", "description": "Профиль клона для synthesize."},
        },
        "required": ["action"],
    },
    risk=_voice_studio_risk,
    func=voice_studio,
    details_fn=lambda a: [f"Голосовая студия: {a.get('action', 'status')}"],
))

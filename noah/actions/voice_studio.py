"""Действие voice_studio — эмоции, многоголосые диалоги и Qwen3-TTS (клонирование, CustomVoice, VoiceDesign)."""
from __future__ import annotations

import json

from noah.actions.registry import Action, register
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
    mode: str = "auto",
    speaker: str = "",
    instruct: str = "",
    language: str = "Russian",
    model_variant: str = "0.6b",
    dry_run: bool = False,
    x_vector_only: bool = False,
) -> str:
    """Управление голосовым режиссёром (Blue TTS v3 + QwenLM/Qwen3-TTS)."""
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

    if act == "speakers":
        return json.dumps({
            "custom_speakers": list(studio.CUSTOM_SPEAKERS),
            "languages": list(studio.SUPPORTED_LANGUAGES),
            "models": dict(studio.MODEL_IDS),
        }, ensure_ascii=False, indent=2)

    if act == "install":
        return json.dumps(studio.install_backend(dry_run=bool(dry_run)), ensure_ascii=False, indent=2)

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
        ok, msg = studio.register_profile(
            name=name,
            ref_wav=ref_wav,
            ref_text=ref_text,
            language=language,
            x_vector_only=bool(x_vector_only),
        )
        return msg if ok else f"Ошибка регистрации голоса: {msg}"

    if act == "synthesize":
        res = studio.synthesize_or_fallback(
            script,
            profile_name=profile_name,
            mode=mode,
            speaker=speaker,
            instruct=instruct,
            language=language,
            model_variant=model_variant,
        )
        return json.dumps(res, ensure_ascii=False, indent=2)

    return (
        f"Неизвестное под-действие voice_studio: «{act}». "
        "Доступно: status, setup_check, speakers, install, latency_report, synthesizers, parse_dialogue, list_clones, register_clone, synthesize."
    )


def _voice_studio_risk(args: dict) -> str:
    act = str((args or {}).get("action", "status")).strip().lower()
    if act in ("status", "setup_check", "speakers", "latency_report", "parse_dialogue", "list_clones", "synthesizers"):
        return "safe"
    if act == "install" and bool((args or {}).get("dry_run", False)):
        return "safe"
    return "confirm"


register(Action(
    name="voice_studio",
    description=(
        "Голосовая студия: эмоции, многоголосые диалоги поверх Blue TTS v3, "
        "Qwen3-TTS (клонирование, 9 дикторов CustomVoice, VoiceDesign, установка) и замеры задержек."
    ),
    parameters={
        "type": "object",
        "properties": {
            "action": {
                "type": "string",
                "enum": [
                    "status", "setup_check", "speakers", "install",
                    "latency_report", "synthesizers", "parse_dialogue",
                    "list_clones", "register_clone", "synthesize",
                ],
            },
            "script": {"type": "string", "description": "Текст с маркерами [joy]/[calm]/[speaker: adam] или диалог."},
            "dialogue_mode": {"type": "boolean", "default": False},
            "auto_emotion": {"type": "boolean", "default": False},
            "name": {"type": "string", "description": "Имя профиля клона (register_clone)."},
            "ref_wav": {"type": "string", "description": "Путь к референсному WAV (>= 1.5 с)."},
            "ref_text": {"type": "string", "description": "Расшифровка референсного WAV."},
            "profile_name": {"type": "string", "description": "Профиль клона для synthesize."},
            "mode": {"type": "string", "default": "auto", "description": "auto, clone, custom_voice или voice_design."},
            "speaker": {"type": "string", "default": "", "description": "Диктор Qwen3-TTS CustomVoice (Vivian, Ryan, Sohee...)."},
            "instruct": {"type": "string", "default": "", "description": "Инструкция стиля/эмоции или описание голоса для VoiceDesign."},
            "language": {"type": "string", "default": "Russian", "description": "Язык синтеза Qwen3-TTS (Russian, English, ...)."},
            "model_variant": {"type": "string", "default": "0.6b", "description": "Вариант весов: 0.6b или 1.7b."},
            "dry_run": {"type": "boolean", "default": False},
            "x_vector_only": {"type": "boolean", "default": False},
        },
        "required": ["action"],
    },
    risk=_voice_studio_risk,
    func=voice_studio,
    details_fn=lambda a: [f"Голосовая студия: {a.get('action', 'status')}"],
))

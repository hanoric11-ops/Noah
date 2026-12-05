"""Голосовой режиссёр Ноя (Этап 3): эмоции, многоголосость и студийное клонирование.

Работает поверх единственного основного движка Blue TTS v3 (``BlueMouth``)
и опционального студийного бэкенда Qwen3-TTS 0.6B (если установлен локально
и помещается в бюджет VRAM 5–6 ГБ):
  • **Эмоции и интонация** (паттерн ``fish-speech``): парсинг маркеров
    ``[joy]``, ``[calm]``, ``[excited]``, ``[serious]``, ``[sad]``, ``[whisper]``,
    ``(радостно)``, ``(спокойно)``, ``(серьёзно)``, ``[pause=N]`` с подбором
    ``speed_mul``, ``cfg_scale`` и ``silence_s`` + вырезанием тегов из текста;
  • **Многоголосость / диалоги** (паттерн ``vibevoice``): разбор реплик с
    ``[speaker: <voice>]`` или форматом ``Имя: текст`` и автоматическим подбором
    разных голосов ``BLUE_VOICES``;
  • **Qwen3-TTS 0.6B клонирование голоса**: реестр голосовых профилей
    (3+ секунды референсного WAV + транскрипт) в ``data/voice_clones.json`` с
    честным статусом доступности и автоматическим фолбэком на Blue TTS v3.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import time
import wave
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from noah import BASE_DIR
from noah.voice_engine import BLUE_VOICES

# Эмоция -> (speed_mul, cfg_scale, silence_s)
EMOTION_PRESETS: dict[str, tuple[float, float, float]] = {
    "neutral": (1.00, 4.0, 0.10),
    "joy":     (1.06, 4.3, 0.09),
    "calm":    (0.92, 3.8, 0.16),
    "excited": (1.12, 4.5, 0.07),
    "serious": (0.95, 4.2, 0.14),
    "sad":     (0.86, 3.6, 0.22),
    "whisper": (0.88, 3.4, 0.18),
}

_EMOTION_ALIASES: dict[str, str] = {
    "neutral": "neutral", "нейтрально": "neutral", "обычно": "neutral",
    "joy": "joy", "happy": "joy", "cheerful": "joy", "радостно": "joy", "весело": "joy", "улыбкой": "joy",
    "calm": "calm", "soft": "calm", "спокойно": "calm", "мягко": "calm", "тихо": "calm",
    "excited": "excited", "энергично": "excited", "взволнованно": "excited", "бодро": "excited",
    "serious": "serious", "strict": "serious", "серьёзно": "serious", "серьезно": "serious", "деловой": "serious",
    "sad": "sad", "грустно": "sad", "печально": "sad",
    "whisper": "whisper", "шёпотом": "whisper", "шепотом": "whisper",
}

_DEFAULT_SPEAKER_VOICES: dict[str, str] = {
    "ной": "maya",
    "noah": "maya",
    "майя": "maya",
    "maya": "maya",
    "ноа": "noa",
    "noa": "noa",
    "адам": "adam",
    "adam": "adam",
    "дэниел": "daniel",
    "daniel": "daniel",
    "дэвид": "david",
    "david": "david",
    "лилия": "lily",
    "лили": "lily",
    "lily": "lily",
    "эмма": "emma",
    "emma": "emma",
    "сара": "sara",
    "sara": "sara",
    "собеседник": "adam",
    "пользователь": "adam",
    "ведущий": "maya",
    "гость": "daniel",
    "хозяин": "adam",
}

_TAG_RE = re.compile(
    r"\[(?:speaker\s*:\s*([a-zA-Zа-яА-ЯёЁ0-9_-]+)|([a-zA-Zа-яА-ЯёЁ_-]+)|pause\s*=\s*([0-9]+(?:[.,][0-9]+)?))\]"
    r"|\((радостно|спокойно|серь[её]зно|взволнованно|грустно|ш[её]потом|бодро|нейтрально)\)",
    re.IGNORECASE,
)
_LINE_SPEAKER_RE = re.compile(r"^\s*([А-ЯA-Z][А-Яа-яЁёA-Za-z0-9_-]{1,20})\s*:\s+(.+)$")


@dataclass
class SpeechSegment:
    text: str
    voice: str = "maya"
    emotion: str = "neutral"
    speed_mul: float = 1.0
    cfg_scale: float = 4.0
    silence_s: float = 0.10
    pause_before_s: float = 0.0
    speaker_label: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def strip_voice_markers(text: str) -> str:
    """Убрать из текста теги эмоций, пауз и спикеров перед G2P."""
    raw = str(text or "")
    cleaned = _TAG_RE.sub(" ", raw)
    cleaned = re.sub(r"\s{2,}", " ", cleaned).strip()
    return cleaned


def resolve_voice_for_speaker(speaker: str, *, default_voice: str = "maya",
                              speaker_map: dict[str, str] | None = None) -> str:
    """Подобрать ID голоса Blue TTS для имени спикера."""
    key = str(speaker or "").strip().lower()
    if speaker_map:
        for k, v in speaker_map.items():
            if str(k).strip().lower() == key and str(v).strip().lower() in BLUE_VOICES:
                return str(v).strip().lower()
    if key in BLUE_VOICES:
        return key
    if key in _DEFAULT_SPEAKER_VOICES and _DEFAULT_SPEAKER_VOICES[key] in BLUE_VOICES:
        return _DEFAULT_SPEAKER_VOICES[key]
    return default_voice if default_voice in BLUE_VOICES else "maya"


def parse_speech_script(
    text: str,
    *,
    default_voice: str = "maya",
    dialogue_mode: bool = False,
    speaker_map: dict[str, str] | None = None,
) -> list[SpeechSegment]:
    """Разобрать текст с эмоциональными маркерами и репликами спикеров в сегменты.

    Поддерживает:
      • теги ``[joy]``, ``[calm]``, ``[excited]``, ``[serious]``, ``[sad]``, ``[whisper]``;
      • русские ремарки ``(радостно)``, ``(серьёзно)``, ``(спокойно)`` и др.;
      • паузы ``[pause=0.4]``;
      • переключение голосов ``[speaker: adam]`` или строки ``Адам: Привет!`` при
        ``dialogue_mode=True`` или наличии явных тегов/2+ разных спикеров.
    """
    src = str(text or "").strip()
    if not src:
        return []

    base_voice = default_voice if default_voice in BLUE_VOICES else "maya"
    lines = [ln.strip() for ln in src.splitlines() if ln.strip()]

    # Проверяем, похож ли текст на многоголосый диалог формата "Имя: реплика"
    matched_speakers = 0
    distinct_speakers: set[str] = set()
    for ln in lines:
        m = _LINE_SPEAKER_RE.match(ln)
        if m:
            lbl = m.group(1).strip().lower()
            if lbl in _DEFAULT_SPEAKER_VOICES or lbl in BLUE_VOICES or (speaker_map and lbl in {k.lower() for k in speaker_map}):
                matched_speakers += 1
                distinct_speakers.add(lbl)
    use_line_speakers = dialogue_mode or (matched_speakers >= 2 and len(distinct_speakers) >= 2)

    segments: list[SpeechSegment] = []
    cur_voice = base_voice
    cur_speaker = ""
    cur_emotion = "neutral"
    pending_pause = 0.0

    def _emit(chunk_text: str) -> None:
        nonlocal pending_pause
        txt = re.sub(r"\s{2,}", " ", chunk_text).strip()
        if not txt:
            return
        spd, cfg, sil = EMOTION_PRESETS.get(cur_emotion, EMOTION_PRESETS["neutral"])
        segments.append(SpeechSegment(
            text=txt,
            voice=cur_voice,
            emotion=cur_emotion,
            speed_mul=spd,
            cfg_scale=cfg,
            silence_s=sil,
            pause_before_s=round(pending_pause, 3),
            speaker_label=cur_speaker,
        ))
        pending_pause = 0.0

    for ln in lines:
        work = ln
        if use_line_speakers:
            m = _LINE_SPEAKER_RE.match(work)
            if m:
                lbl = m.group(1).strip()
                cur_speaker = lbl
                cur_voice = resolve_voice_for_speaker(lbl, default_voice=base_voice, speaker_map=speaker_map)
                work = m.group(2).strip()

        pos = 0
        for m in _TAG_RE.finditer(work):
            if m.start() > pos:
                _emit(work[pos:m.start()])
            sp_name = m.group(1)
            raw_emo = m.group(2) or m.group(4)
            raw_pause = m.group(3)
            if sp_name:
                cur_speaker = sp_name.strip()
                cur_voice = resolve_voice_for_speaker(cur_speaker, default_voice=base_voice, speaker_map=speaker_map)
            elif raw_pause:
                try:
                    pending_pause = max(0.0, min(3.0, float(raw_pause.replace(",", "."))))
                except ValueError:
                    pass
            elif raw_emo:
                emo = _EMOTION_ALIASES.get(raw_emo.strip().lower())
                if emo:
                    cur_emotion = emo
                else:
                    # Неизвестный [тег] сохранять не нужно, но если это не эмоция — пропускаем
                    pass
            pos = m.end()
        if pos < len(work):
            _emit(work[pos:])

    return segments


# ---------------------------------------------------------------------------
# Qwen3-TTS 0.6B — студийное клонирование голоса (опционально)
# ---------------------------------------------------------------------------

@dataclass
class VoiceCloneProfile:
    name: str
    ref_wav: str
    ref_text: str
    language: str = "Russian"
    created_at: float = field(default_factory=time.time)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class Qwen3TTSStudio:
    """Адаптер студийного клонирования голоса (Qwen3-TTS 0.6B / qwentts.cpp).

    Не заменяет Blue TTS v3, а дополняет его опциональным 3-секундным
    клонированием голоса при установленной библиотеке ``qwen_tts`` ИЛИ
    нативном офлайн-бинарнике ``qwentts.cpp`` (``qwentts-cli``) и достаточном
    бюджете памяти (VRAM <= 5–6 ГБ). При отсутствии весов/бинарника работает
    честно через метаданные и предлагает фолбэк на Blue TTS v3.
    """

    MODEL_ID = "Qwen/Qwen3-TTS-12Hz-0.6B-Base"
    ESTIMATED_VRAM_GB = 2.0

    def __init__(self, data_dir: str | Path | None = None) -> None:
        if data_dir is None:
            from noah.paths import app_data_dir
            data_dir = app_data_dir()
        self._data_dir = Path(data_dir)
        self._store_path = self._data_dir / "voice_clones.json"

    def _find_qwentts_bin(self) -> str | None:
        env = str(os.environ.get("NOAH_QWENTTS_BIN", "") or "").strip()
        if env and Path(env).is_file():
            return str(Path(env))
        for d in (self._data_dir / "bin", BASE_DIR / "bin", BASE_DIR / "runtime"):
            for nm in ("qwentts-cli.exe", "qwentts-cli", "qwentts.exe", "qwentts"):
                cand = d / nm
                if cand.is_file():
                    return str(cand)
        for nm in ("qwentts-cli", "qwentts"):
            found = shutil.which(nm)
            if found:
                return found
        return None

    def _find_gguf_model(self) -> str | None:
        for md in (self._data_dir / "models", BASE_DIR / "models"):
            if not md.is_dir():
                continue
            for f in sorted(md.iterdir()):
                if f.is_file() and "qwen3-tts" in f.name.lower() and f.suffix.lower() in (".gguf", ".bin"):
                    return str(f)
        return None

    def _load(self) -> dict[str, dict]:
        try:
            raw = json.loads(self._store_path.read_text(encoding="utf-8"))
            return raw if isinstance(raw, dict) else {}
        except Exception:
            return {}

    def _save(self, data: dict[str, dict]) -> None:
        self._store_path.parent.mkdir(parents=True, exist_ok=True)
        self._store_path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

    def status(self) -> dict[str, Any]:
        backend_installed = False
        try:
            import importlib.util
            backend_installed = importlib.util.find_spec("qwen_tts") is not None
        except Exception:
            backend_installed = False

        cpp_bin = self._find_qwentts_bin()
        gguf_model = self._find_gguf_model()
        cpp_ready = bool(cpp_bin and gguf_model)

        vram_ok = True
        vram_note = "проверка не требуется"
        try:
            from noah.ipw import recommend_model
            rec = recommend_model(self.MODEL_ID, budget_gb=5.5)
            vram_ok = bool(rec.get("ok", True))
            vram_note = str(rec.get("reason", ""))
        except Exception:
            pass

        return {
            "primary_engine": "Blue TTS v3 (ONNX)",
            "studio_backend": "Qwen3-TTS 0.6B (Python + qwentts.cpp)",
            "model_id": self.MODEL_ID,
            "backend_installed": backend_installed,
            "cpp_binary": cpp_bin or "",
            "cpp_model": gguf_model or "",
            "cpp_ready": cpp_ready,
            "vram_budget_ok": vram_ok,
            "vram_note": vram_note,
            "profiles_count": len(self._load()),
        }

    def list_synthesizers(self) -> list[dict[str, Any]]:
        """Решётка синтезаторов речи (для настроек и voice_studio)."""
        st = self.status()
        return [
            {
                "id": "blue_v3",
                "name": "Blue TTS v3 (ONNX)",
                "role": "primary",
                "ready": True,
                "note": "Основной офлайн-синтезатор русского языка (44.1 кГц).",
            },
            {
                "id": "qwen3_tts",
                "name": "Qwen3-TTS 0.6B (qwentts.cpp)",
                "role": "studio_clone",
                "ready": bool((st["backend_installed"] or st["cpp_ready"]) and st["vram_budget_ok"]),
                "note": (
                    "Готов к клонированию голоса." if (st["backend_installed"] or st["cpp_ready"])
                    else "Опционально: нужен пакет qwen_tts или бинарник qwentts-cli + .gguf."
                ),
            },
        ]

    def list_profiles(self) -> list[dict[str, Any]]:
        return list(self._load().values())

    def register_profile(self, name: str, ref_wav: str, ref_text: str,
                         language: str = "Russian") -> tuple[bool, str]:
        slug = re.sub(r"[^a-zA-Z0-9_-]+", "-", str(name or "").strip().lower()).strip("-")
        if not slug or len(slug) > 40:
            return False, "Некорректное имя профиля голоса (латиница/цифры/дефис, 1..40)."
        wav_path = Path(str(ref_wav or "").strip()).expanduser()
        if not wav_path.is_file() or wav_path.suffix.lower() != ".wav":
            return False, f"Референсный WAV-файл не найден или имеет неверный формат: {ref_wav}"
        try:
            with wave.open(str(wav_path), "rb") as w:
                dur = w.getnframes() / float(max(1, w.getframerate()))
            if dur < 1.5:
                return False, f"Слишком короткий образец голоса ({dur:.1f} с; нужно >= 1.5 с, лучше 3–10 с)."
        except Exception as exc:
            return False, f"Не удалось прочитать WAV: {exc}"

        transcript = str(ref_text or "").strip()
        if len(transcript) < 3:
            return False, "Укажите текст-расшифровку референсного аудио (ref_text)."

        data = self._load()
        prof = VoiceCloneProfile(
            name=slug,
            ref_wav=str(wav_path.resolve()),
            ref_text=transcript,
            language=str(language or "Russian"),
        )
        data[slug] = prof.to_dict()
        self._save(data)
        return True, f"Голосовой профиль «{slug}» сохранён ({wav_path.name})."

    def synthesize_or_fallback(
        self,
        text: str,
        *,
        profile_name: str = "",
        out_path: str | Path | None = None,
        fallback_voice: str = "maya",
    ) -> dict[str, Any]:
        """Синтезировать речь через Qwen3-TTS (если установлен) или вернуть fallback-маршрут на Blue TTS."""
        clean = strip_voice_markers(text)
        if not clean:
            return {"ok": False, "error": "Пустой текст для синтеза."}

        st = self.status()
        profiles = self._load()
        prof = profiles.get(str(profile_name or "").strip().lower()) if profile_name else None

        # 1) Нативный офлайн-бэкенд qwentts.cpp (без PyTorch, лёгкий по VRAM)
        if st.get("cpp_ready") and st.get("vram_budget_ok"):
            try:
                target = Path(out_path) if out_path else (
                    self._data_dir / f"qwen3_{prof['name'] if prof else 'base'}.wav"
                )
                target.parent.mkdir(parents=True, exist_ok=True)
                argv = [
                    str(st["cpp_binary"]),
                    "-m", str(st["cpp_model"]),
                    "-t", clean,
                    "-o", str(target),
                ]
                if prof is not None:
                    argv.extend(["--ref-audio", str(prof["ref_wav"]),
                                 "--ref-text", str(prof["ref_text"])])
                proc = subprocess.run(argv, capture_output=True, text=True, timeout=60, shell=False)
                if proc.returncode == 0 and target.is_file():
                    return {
                        "ok": True,
                        "engine": "qwentts.cpp",
                        "wav_path": str(target),
                        "profile": prof["name"] if prof else "",
                    }
            except Exception:
                pass

        # 2) Python-пакет qwen_tts (если установлен)
        if st["backend_installed"] and prof is not None and st.get("vram_budget_ok"):
            try:
                import qwen_tts  # type: ignore  # pragma: no cover
                model_cls = getattr(qwen_tts, "Qwen3TTSModel", None)
                if model_cls is not None:
                    # Попытка локального синтеза через qwen_tts при наличии весов
                    tts = model_cls.from_pretrained(self.MODEL_ID)
                    wav_arr, sr = tts.generate_voice_clone(
                        text=clean,
                        language=prof.get("language", "Russian"),
                        ref_audio=prof["ref_wav"],
                        ref_text=prof["ref_text"],
                    )
                    target = Path(out_path) if out_path else (self._data_dir / f"qwen3_{prof['name']}.wav")
                    target.parent.mkdir(parents=True, exist_ok=True)
                    import soundfile as sf  # type: ignore
                    sf.write(str(target), wav_arr, int(sr))
                    return {"ok": True, "engine": "qwen3-tts", "wav_path": str(target), "profile": prof["name"]}
            except Exception as exc:
                return {
                    "ok": True,
                    "engine": "blue-tts-fallback",
                    "fallback_voice": fallback_voice if fallback_voice in BLUE_VOICES else "maya",
                    "text": clean,
                    "note": f"Qwen3-TTS недоступен ({exc}); используйте Blue TTS v3.",
                }

        return {
            "ok": True,
            "engine": "blue-tts-fallback",
            "fallback_voice": fallback_voice if fallback_voice in BLUE_VOICES else "maya",
            "text": clean,
            "note": (
                "Пакет qwen_tts не установлен или профиль не задан; "
                "используется основной движок Blue TTS v3 с эмоциональными сегментами."
            ),
        }

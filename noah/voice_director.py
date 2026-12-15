"""Голосовой режиссёр Ноя: эмоции, многоголосость и студийное клонирование.

Работает поверх основного движка Blue TTS v3 (``BlueMouth``)
и опционального студийного бэкенда Qwen3-TTS 0.6B (если установлен локально
и помещается в бюджет VRAM):
  • **Эмоции и интонация**: парсинг маркеров
    ``[joy]``, ``[calm]``, ``[excited]``, ``[serious]``, ``[sad]``, ``[whisper]``,
    ``(радостно)``, ``(спокойно)``, ``(серьёзно)``, ``[pause=N]`` с подбором
    ``speed_mul``, ``cfg_scale`` и ``silence_s`` + вырезанием тегов из текста;
  • **Многоголосость / диалоги**: разбор реплик с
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
import sys
import threading
import time
import wave
from dataclasses import asdict, dataclass, field
from collections import deque
from pathlib import Path
from typing import Any

from noah import BASE_DIR, RESOURCE_DIR
from noah.voice_presets import BLUE_VOICES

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

# Соответствие речевых эмоций выражениям 2D/3D-аватара (Stage 5.2 -> 5.1)
EMOTION_TO_AVATAR: dict[str, str] = {
    "neutral": "neutral",
    "joy": "happy",
    "excited": "happy",
    "calm": "neutral",
    "serious": "focused",
    "sad": "neutral",
    "whisper": "alert",
}


def emotion_to_avatar(emotion: str) -> str:
    """Преобразовать речевую эмоцию VoiceDirector в эмоцию аватара."""
    return EMOTION_TO_AVATAR.get(str(emotion or "").strip().lower(), "neutral")


def detect_emotion_hint(text: str) -> str:
    """Лёгкая эвристика интонации для фраз без явных [тегов] эмоций."""
    t = str(text or "").strip()
    if not t:
        return "neutral"
    low = t.lower()
    if any(w in low for w in ("ошибк", "внимание", "опасн", "запрещ", "нельзя", "критич", "предупреж", "error", "warning")):
        return "serious"
    if any(w in low for w in ("поздрав", "отлично", "ура", "замечательно", "рада помочь", "рад помочь", "прекрасно", "успешно")):
        return "joy"
    if t.endswith("!") and len(t) <= 120:
        return "excited"
    if len(t) >= 240:
        return "calm"
    return "neutral"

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
    auto_emotion: bool = False,
) -> list[SpeechSegment]:
    """Разобрать текст с эмоциональными маркерами и репликами спикеров в сегменты.

    Поддерживает:
      • теги ``[joy]``, ``[calm]``, ``[excited]``, ``[serious]``, ``[sad]``, ``[whisper]``;
      • русские ремарки ``(радостно)``, ``(серьёзно)``, ``(спокойно)`` и др.;
      • паузы ``[pause=0.4]``;
      • переключение голосов ``[speaker: adam]`` или строки ``Адам: Привет!`` при
        ``dialogue_mode=True`` или наличии явных тегов/2+ разных спикеров;
      • ``auto_emotion=True`` — мягкая авто-разметка нейтральных сегментов по тексту.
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
    has_explicit_emotion = False
    pending_pause = 0.0

    def _emit(chunk_text: str) -> None:
        nonlocal pending_pause
        txt = re.sub(r"\s{2,}", " ", chunk_text).strip()
        if not txt:
            return
        eff_emo = cur_emotion
        if auto_emotion and not has_explicit_emotion and eff_emo == "neutral":
            eff_emo = detect_emotion_hint(txt)
        spd, cfg, sil = EMOTION_PRESETS.get(eff_emo, EMOTION_PRESETS["neutral"])
        segments.append(SpeechSegment(
            text=txt,
            voice=cur_voice,
            emotion=eff_emo,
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
                    has_explicit_emotion = True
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
    x_vector_only: bool = False
    created_at: float = field(default_factory=time.time)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class Qwen3TTSStudio:
    """Адаптер студийного синтеза, дизайна и клонирования голоса (QwenLM/Qwen3-TTS + qwentts.cpp).

    Не заменяет Blue TTS v3, а дополняет его опциональными режимами Qwen3-TTS:
      - CustomVoice (9 официальных тембров + управление эмоцией через ``instruct``);
      - VoiceDesign (синтез нового голоса по текстовому описанию ``instruct``);
      - Base 3s Voice Clone (клонирование по WAV >= 1.5 с + ``x_vector_only_mode``).
    """

    MODEL_ID = "Qwen/Qwen3-TTS-12Hz-0.6B-Base"
    MODEL_IDS: dict[str, str] = {
        "base_0.6b": "Qwen/Qwen3-TTS-12Hz-0.6B-Base",
        "custom_0.6b": "Qwen/Qwen3-TTS-12Hz-0.6B-CustomVoice",
        "base_1.7b": "Qwen/Qwen3-TTS-12Hz-1.7B-Base",
        "custom_1.7b": "Qwen/Qwen3-TTS-12Hz-1.7B-CustomVoice",
        "voice_design_1.7b": "Qwen/Qwen3-TTS-12Hz-1.7B-VoiceDesign",
    }
    CUSTOM_SPEAKERS: tuple[dict[str, str], ...] = (
        {"id": "Vivian", "language": "Chinese", "description": "Яркий, выразительный молодой женский голос"},
        {"id": "Serena", "language": "Chinese", "description": "Тёплый, мягкий женский голос"},
        {"id": "Uncle_Fu", "language": "Chinese", "description": "Спокойный зрелый мужской тембр"},
        {"id": "Dylan", "language": "Chinese", "description": "Молодой естественный мужской голос"},
        {"id": "Eric", "language": "Chinese", "description": "Живой мужской голос с лёгкой хрипотцой"},
        {"id": "Ryan", "language": "English", "description": "Динамичный мужской голос с чётким ритмом"},
        {"id": "Aiden", "language": "English", "description": "Светлый американский мужский голос"},
        {"id": "Ono_Anna", "language": "Japanese", "description": "Лёгкий игривый японский женский голос"},
        {"id": "Sohee", "language": "Korean", "description": "Тёплый эмоциональный корейский женский голос"},
    )
    SUPPORTED_LANGUAGES: tuple[str, ...] = (
        "Russian", "English", "Chinese", "Japanese", "Korean",
        "German", "French", "Portuguese", "Spanish", "Italian", "Auto",
    )
    ESTIMATED_VRAM_GB = 2.0
    _MODEL_CACHE: dict[str, Any] = {}
    _MODEL_CACHE_LOCK = threading.RLock()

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
        for d in (
            self._data_dir / "bin",
            BASE_DIR / "bin",
            RESOURCE_DIR / "bin",
            BASE_DIR / "runtime",
            RESOURCE_DIR / "runtime",
        ):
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
        dirs = [self._data_dir / "models", BASE_DIR / "models", RESOURCE_DIR / "models"]
        try:
            from noah.config import load as _load_cfg
            from noah.modelstore import select_optimal_models_dir
            cfg = _load_cfg()
            cfg_md = str((cfg.get("brains") or {}).get("models_dir") or "").strip()
            if cfg_md:
                dirs.insert(0, Path(cfg_md))
            opt_md = select_optimal_models_dir()
            if opt_md:
                dirs.append(Path(opt_md))
        except Exception:
            pass
        seen: set[str] = set()
        for md in dirs:
            key = str(md)
            if key in seen or not md.is_dir():
                continue
            seen.add(key)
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
        backend_installed = "qwen_tts" in sys.modules
        if not backend_installed:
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
            "studio_backend": "Qwen3-TTS (Python qwen_tts + qwentts.cpp)",
            "model_id": self.MODEL_ID,
            "models": dict(self.MODEL_IDS),
            "custom_speakers": [s["id"] for s in self.CUSTOM_SPEAKERS],
            "languages": list(self.SUPPORTED_LANGUAGES),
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
                "name": "Qwen3-TTS (Clone / CustomVoice / VoiceDesign)",
                "role": "studio_clone",
                "ready": bool((st["backend_installed"] or st["cpp_ready"]) and st["vram_budget_ok"]),
                "note": (
                    "Готов к клонированию голоса, CustomVoice (9 дикторов) и VoiceDesign."
                    if (st["backend_installed"] or st["cpp_ready"])
                    else "Опционально: установите пакет qwen-tts (pip install qwen-tts) или бинарник qwentts-cli + .gguf."
                ),
            },
        ]

    def list_profiles(self) -> list[dict[str, Any]]:
        return list(self._load().values())

    def register_profile(self, name: str, ref_wav: str, ref_text: str = "",
                         language: str = "Russian", x_vector_only: bool = False) -> tuple[bool, str]:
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
        if not x_vector_only and len(transcript) < 3:
            return False, "Укажите текст-расшифровку референсного аудио (ref_text) или включите x_vector_only."

        data = self._load()
        prof = VoiceCloneProfile(
            name=slug,
            ref_wav=str(wav_path.resolve()),
            ref_text=transcript,
            language=str(language or "Russian"),
            x_vector_only=bool(x_vector_only or not transcript),
        )
        data[slug] = prof.to_dict()
        self._save(data)
        try:
            from noah.modelstore import sync_models_to_knowledge
            sync_models_to_knowledge(event="voice_clone", extra=slug)
        except Exception:
            pass
        return True, f"Голосовой профиль «{slug}» сохранён ({wav_path.name})."

    @staticmethod
    def _write_wav_output(target: Path, wav_out: Any, sr: int) -> None:
        arr = wav_out[0] if isinstance(wav_out, (list, tuple)) else wav_out
        if hasattr(arr, "detach"):
            arr = arr.detach().cpu().numpy()
        target.parent.mkdir(parents=True, exist_ok=True)
        try:
            import soundfile as sf  # type: ignore
            sf.write(str(target), arr, int(sr))
            return
        except Exception:
            pass
        import array
        samples = [float(x) for x in (arr.tolist() if hasattr(arr, "tolist") else arr)]
        pcm = array.array("h", [max(-32768, min(32767, int(v * 32767.0))) for v in samples])
        with wave.open(str(target), "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(int(sr or 24000))
            wf.writeframes(pcm.tobytes())

    @classmethod
    def unload_models(cls) -> list[str]:
        """Выгрузить закэшированные модели Qwen3-TTS из ОЗУ и VRAM."""
        with cls._MODEL_CACHE_LOCK:
            if not cls._MODEL_CACHE:
                return []
            unloaded = list(cls._MODEL_CACHE.keys())
            cls._MODEL_CACHE.clear()
        try:
            import gc
            gc.collect()
        except Exception:
            pass
        try:
            import torch  # type: ignore
            if torch.cuda.is_available():
                torch.cuda.empty_cache()
        except Exception:
            pass
        return unloaded

    def _get_python_model(self, model_cls: Any, model_id: str) -> Any:
        with self._MODEL_CACHE_LOCK:
            cached = self._MODEL_CACHE.get(model_id)
            if cached is not None:
                return cached
        kwargs: dict[str, Any] = {}
        try:
            import torch  # type: ignore
            if torch.cuda.is_available():
                kwargs["device_map"] = "cuda:0"
                kwargs["dtype"] = torch.bfloat16 if getattr(torch.cuda, "is_bf16_supported", lambda: False)() else torch.float16
            else:
                kwargs["device_map"] = "cpu"
                kwargs["dtype"] = torch.float32
        except Exception:
            pass
        tts = model_cls.from_pretrained(model_id, **kwargs) if kwargs else model_cls.from_pretrained(model_id)
        with self._MODEL_CACHE_LOCK:
            self._MODEL_CACHE[model_id] = tts
        return tts

    def install_backend(self, dry_run: bool = False) -> dict[str, Any]:
        """Подготовить или установить Python-пакет qwen-tts (QwenLM/Qwen3-TTS)."""
        if getattr(sys, "frozen", False):
            py_exe = shutil.which("python") or shutil.which("py") or shutil.which("python3")
            if not py_exe:
                return {
                    "ok": False,
                    "error": "В frozen-сборке Noah.exe нет системного Python для pip install qwen-tts; используйте qwentts-cli в data/bin/.",
                }
        else:
            py_exe = sys.executable

        cmd = [py_exe, "-m", "pip", "install", "qwen-tts", "soundfile"]
        if dry_run or str(os.environ.get("NOAH_SKIP_AUTO_DOWNLOAD", "")).strip() == "1":
            return {
                "ok": True,
                "dry_run": True,
                "command": cmd,
                "note": "Предпросмотр установки qwen-tts + soundfile (без скачивания).",
            }
        try:
            from noah.supervisor import guard_outbound_url
            wl_ok, wl_msg = guard_outbound_url("https://pypi.org", service="PyPI (Qwen3-TTS)")
            if not wl_ok:
                return {"ok": False, "command": cmd, "error": wl_msg}
        except ImportError:
            pass
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=600, shell=False)
            ok_i = proc.returncode == 0
            tail = ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip().splitlines()[-15:]
            if ok_i:
                try:
                    from noah.modelstore import sync_models_to_knowledge
                    sync_models_to_knowledge(event="voice_backend", extra="qwen-tts")
                except Exception:
                    pass
            return {
                "ok": ok_i,
                "command": cmd,
                "output": "\n".join(tail),
                "backend_installed": bool(ok_i),
            }
        except Exception as exc:
            return {"ok": False, "command": cmd, "error": f"{type(exc).__name__}: {exc}"}

    def synthesize_or_fallback(
        self,
        text: str,
        *,
        profile_name: str = "",
        out_path: str | Path | None = None,
        fallback_voice: str = "maya",
        mode: str = "auto",
        speaker: str = "",
        instruct: str = "",
        language: str = "Russian",
        model_variant: str = "0.6b",
    ) -> dict[str, Any]:
        """Синтезировать речь через Qwen3-TTS (clone / custom_voice / voice_design) или вернуть Blue TTS fallback."""
        clean = strip_voice_markers(text)
        if not clean:
            return {"ok": False, "error": "Пустой текст для синтеза."}

        st = self.status()
        profiles = self._load()
        prof = profiles.get(str(profile_name or "").strip().lower()) if profile_name else None
        req_mode = str(mode or "auto").strip().lower()
        var = "1.7b" if str(model_variant or "").strip().lower().startswith("1.7") else "0.6b"

        # 1) Нативный офлайн-бэкенд qwentts.cpp (без PyTorch, лёгкий по VRAM)
        if req_mode in ("auto", "clone") and st.get("cpp_ready") and st.get("vram_budget_ok"):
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
                                 "--ref-text", str(prof.get("ref_text") or "")])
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

        # 2) Python-пакет qwen_tts (VoiceDesign / CustomVoice / Base VoiceClone)
        want_voice_design = req_mode == "voice_design" or (req_mode == "auto" and bool(instruct) and not speaker and prof is None)
        want_custom = req_mode == "custom_voice" or (req_mode == "auto" and bool(speaker))
        want_clone = prof is not None and req_mode in ("auto", "clone")

        if st["backend_installed"] and st.get("vram_budget_ok") and (want_voice_design or want_custom or want_clone):
            try:
                import qwen_tts  # type: ignore  # pragma: no cover
                model_cls = getattr(qwen_tts, "Qwen3TTSModel", None)
                if model_cls is not None:
                    lang = str(language or (prof.get("language") if prof else "Russian") or "Russian")
                    if want_voice_design:
                        mid = self.MODEL_IDS["voice_design_1.7b"]
                        tts = self._get_python_model(model_cls, mid)
                        wavs, sr = tts.generate_voice_design(
                            text=clean,
                            language=lang,
                            instruct=str(instruct or "Clear, warm, natural studio narrator voice."),
                        )
                        target = Path(out_path) if out_path else (self._data_dir / "qwen3_voice_design.wav")
                        self._write_wav_output(target, wavs, int(sr))
                        return {"ok": True, "engine": "qwen3-tts", "mode": "voice_design", "model_id": mid, "wav_path": str(target)}

                    if want_custom:
                        valid_names = {s["id"].lower(): s["id"] for s in self.CUSTOM_SPEAKERS}
                        sp_name = valid_names.get(str(speaker or "Vivian").strip().lower(), str(speaker or "Vivian"))
                        mid = self.MODEL_IDS[f"custom_{var}"]
                        tts = self._get_python_model(model_cls, mid)
                        wavs, sr = tts.generate_custom_voice(
                            text=clean,
                            language=lang,
                            speaker=sp_name,
                            instruct=str(instruct or ""),
                        )
                        target = Path(out_path) if out_path else (self._data_dir / f"qwen3_{sp_name.lower()}.wav")
                        self._write_wav_output(target, wavs, int(sr))
                        return {"ok": True, "engine": "qwen3-tts", "mode": "custom_voice", "speaker": sp_name, "model_id": mid, "wav_path": str(target)}

                    if want_clone and prof is not None:
                        mid = self.MODEL_IDS[f"base_{var}"]
                        tts = self._get_python_model(model_cls, mid)
                        xvec = bool(prof.get("x_vector_only")) or not bool(prof.get("ref_text"))
                        wavs, sr = tts.generate_voice_clone(
                            text=clean,
                            language=lang,
                            ref_audio=prof["ref_wav"],
                            ref_text=prof.get("ref_text") or "",
                            x_vector_only_mode=xvec,
                        )
                        target = Path(out_path) if out_path else (self._data_dir / f"qwen3_{prof['name']}.wav")
                        self._write_wav_output(target, wavs, int(sr))
                        return {"ok": True, "engine": "qwen3-tts", "mode": "clone", "model_id": mid, "wav_path": str(target), "profile": prof["name"]}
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
                "Пакет qwen_tts не установлен или не задан профиль/диктор; "
                "используется основной движок Blue TTS v3 с эмоциональными сегментами."
            ),
        }

    def check_qwen3_setup(self) -> dict[str, Any]:
        """Мастер 1-клик проверки готовности Qwen3-TTS 0.6B + qwentts.cpp."""
        st = self.status()
        ready = bool((st["backend_installed"] or st["cpp_ready"]) and st["vram_budget_ok"])
        missing: list[str] = []
        if not st["backend_installed"] and not st["cpp_ready"]:
            if not st["cpp_binary"]:
                missing.append("бинарник qwentts-cli в папке data/bin (или пакет qwen_tts)")
            if not st["cpp_model"]:
                missing.append("файл модели Qwen3-TTS-12Hz-0.6B (.gguf) в папке data/models")
        if not st["vram_budget_ok"]:
            missing.append(f"бюджет VRAM: {st['vram_note']}")
        steps = [
            "1. Положите qwentts-cli (из релиза qwentts.cpp на GitHub) в папку data/bin/.",
            "2. Скачайте квантованную модель Qwen3-TTS-12Hz-0.6B (*.gguf) с HuggingFace в data/models/.",
            "3. Либо установите Python-пакет qwen-tts (pip install qwen-tts) при наличии >= 2 ГБ VRAM.",
            "4. В Настройках → Голос выберите профиль клона (WAV от 3 с + расшифровка).",
        ]
        return {
            "ready": ready,
            "status": st,
            "missing": missing,
            "steps": steps,
            "summary": (
                "Qwen3-TTS готов к студийному клонированию голоса."
                if ready else
                "Qwen3-TTS пока не настроен (основной голос Blue TTS v3 работает без него): "
                + ("; ".join(missing) if missing else "требуются файлы модели.")
            ),
        }


class VoiceLatencyProfiler:
    """Профилировщик задержек голосового диалога (Stage 5.2).

    Считает время на каждом этапе:
      speech_end -> stt_done -> llm_start -> llm_first_token -> tts_start -> first_audio
    и хранит историю последних замеров в памяти.
    """

    def __init__(self, maxlen: int = 24) -> None:
        import threading
        self._lock = threading.Lock()
        self._history: deque[dict[str, Any]] = deque(maxlen=max(4, int(maxlen)))
        self._active: dict[str, Any] | None = None

    def begin_turn(self, text_hint: str = "", ts: float | None = None) -> None:
        now = time.perf_counter() if ts is None else float(ts)
        with self._lock:
            self._active = {
                "ts_wall": time.time(),
                "hint": str(text_hint or "")[:80],
                "stages": {"speech_end": now},
            }

    def mark(self, stage: str, *, text_hint: str = "", ts: float | None = None) -> None:
        now = time.perf_counter() if ts is None else float(ts)
        st = str(stage or "").strip()
        if not st:
            return
        with self._lock:
            if self._active is None:
                self._active = {
                    "ts_wall": time.time(),
                    "hint": str(text_hint or "")[:80],
                    "stages": {},
                }
            if text_hint and not self._active.get("hint"):
                self._active["hint"] = str(text_hint)[:80]
            self._active["stages"].setdefault(st, now)
            if st == "first_audio":
                done = self._finalize_locked(self._active)
                self._history.append(done)
                self._active = None

    def _finalize_locked(self, rec: dict[str, Any]) -> dict[str, Any]:
        s = rec.get("stages") or {}

        def _delta(a: str, b: str) -> float | None:
            if a in s and b in s and s[b] >= s[a]:
                return round((s[b] - s[a]) * 1000.0, 1)
            return None

        stt_ms = _delta("speech_end", "stt_done")
        llm_ttft_ms = _delta("llm_start", "llm_first_token") or _delta("stt_done", "llm_first_token")
        tts_synth_ms = _delta("tts_start", "first_audio")
        anchor = "speech_end" if "speech_end" in s else ("stt_done" if "stt_done" in s else ("llm_start" if "llm_start" in s else "tts_start"))
        e2e_ms = _delta(anchor, "first_audio")
        return {
            "ts": rec.get("ts_wall", time.time()),
            "hint": rec.get("hint", ""),
            "stt_ms": stt_ms,
            "llm_ttft_ms": llm_ttft_ms,
            "tts_synth_ms": tts_synth_ms,
            "e2e_first_audio_ms": e2e_ms,
        }

    def summary(self) -> dict[str, Any]:
        with self._lock:
            items = list(self._history)
        if not items:
            return {
                "samples": 0,
                "last": None,
                "avg_stt_ms": None,
                "avg_llm_ttft_ms": None,
                "avg_tts_synth_ms": None,
                "avg_e2e_ms": None,
            }

        def _avg(key: str) -> float | None:
            vals = [float(x[key]) for x in items if x.get(key) is not None]
            return round(sum(vals) / len(vals), 1) if vals else None

        return {
            "samples": len(items),
            "last": items[-1],
            "avg_stt_ms": _avg("stt_ms"),
            "avg_llm_ttft_ms": _avg("llm_ttft_ms"),
            "avg_tts_synth_ms": _avg("tts_synth_ms"),
            "avg_e2e_ms": _avg("e2e_first_audio_ms"),
        }

    def format_report(self) -> str:
        s = self.summary()
        if not s["samples"]:
            return "Замеров задержки голосового ответа пока нет (скажите команду вслух)."
        last = s["last"] or {}
        return (
            f"Замеры голоса ({s['samples']} ходов):\n"
            f"  • Последний ход: E2E={last.get('e2e_first_audio_ms')} мс "
            f"(STT={last.get('stt_ms')} мс, LLM TTFT={last.get('llm_ttft_ms')} мс, TTS={last.get('tts_synth_ms')} мс)\n"
            f"  • Среднее: E2E={s['avg_e2e_ms']} мс, STT={s['avg_stt_ms']} мс, "
            f"LLM TTFT={s['avg_llm_ttft_ms']} мс, TTS={s['avg_tts_synth_ms']} мс"
        )


_LATENCY_PROFILER = VoiceLatencyProfiler()


def get_latency_profiler() -> VoiceLatencyProfiler:
    """Глобальный профилировщик задержек голосового диалога."""
    return _LATENCY_PROFILER

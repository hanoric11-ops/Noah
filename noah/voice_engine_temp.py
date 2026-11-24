"""Собственный голосовой движок Ной (v0.20.0 «Дыхание») — уши и рот.

Зачем (история): сервер Voicebox (чужой бинарник) на видеокарте падал
при загрузке моделей, а Chatterbox в нашем процессе занимал ~10,5 ГБ из
11 ГБ видеопамяти. v0.20.0 развёл голос по двум лёгким движкам:

  • УШИ — faster-whisper (CTranslate2), int8, язык жёстко «ru», БЕЗ
    переноса контекста (condition_on_previous_text=False) и без Silero-VAD
    (свой энергетический VAD в будилке). По умолчанию считается на
    ПРОЦЕССОРЕ: короткая команда распознаётся за 1–3 с, а видеопамять
    остаётся мозгу (бюджет хозяина: ≤5–6 ГБ на всё). Модель качается
    НАПРЯМУЮ (без huggingface-хаба) с зеркалом на случай блокировки.
  • РОТ — Пайпер (piper.exe, официальный open-source, MIT): синтез на
    процессоре В РЕАЛЬНОМ ВРЕМЕНИ (фраза 5 с озвучивается за ~0,3 с),
    ноль видеопамяти. Четыре русских голоса (Дмитрий, Ирина, Руслан,
    Денис). Паузы выверены по замерам песочницы (scripts/piper_pause_probe.py):
    у дефолтных настроек между словами до 237 мс тишины («отдышка»,
    жалоба хозяина 30.10); голос Дмитрий + length_scale 0.95 + тишина
    между предложениями 0.12 с — самая «жидкая» связка (16% тишины
    против 26% у дефолта).

Приватность: всё считается локально, ни байта звука и текста наружу.
Порядок pip-элиминации не нарушен: движок НИКОГДА не вызывает pip —
библиотеки (faster-whisper и колёса к нему) распаковывает скрипт
обновления из комплекта поставки.
"""
from __future__ import annotations

import logging
import re
import subprocess
import threading
import time
import uuid
import wave
import zipfile
from pathlib import Path

log = logging.getLogger("noah.voice_engine")

from noah import journal  # noqa: E402

import faster_whisper
import numpy as np
import os
import torch


class EngineError(RuntimeError):
    """Движок речи не смог (нет библиотек/модели/файла) — честная причина."""


# --------------------------------------------------------------- галлюцинации
# Известные выдумки Whisper на тишине/шуме (русский + английский):
_HALLUCINATION_RE = re.compile(
    r"^(?:продолжение\s+следует|субтитры\s+сделал\w*\s+dimatorzok|субтитры\s+делал\w*"
    r"|приятного\s+просмотра|подписывай\w*\s+на\s+(?:наш\w*\s+)?канал"
    r"|спасибо\s+за\s+просмотр|спасибо\s+что\s+смотрите|до\s+встречи\s+в\s+новых\s+сериях"
    r"|this\s+video|thanks\s+for\s+watching|subscribe\s+to.*channel|amara\.org"
    r"|смотрите\s+также|перевод выполнен|режиссёр(?:ская)?\s+версия)\b",
    re.IGNORECASE)


def is_hallucination(text: str) -> bool:
    """Выдумка Whisper (тишина → «Продолжение следует...»)? — True."""
    t = re.sub(r"[\s.,!?;:()\"'«»\-–—…]+", "", str(text or "")).lower()
    if not t:
        return True
    return bool(_HALLUCINATION_RE.match(str(text or "").strip()))


def split_sentences(text: str, limit: int = 240) -> list[str]:
    """Текст → куски по предложениям (для рта: говорит сразу, не ждёт всего)."""
    t = str(text or "").strip()
    if not t:
        return []
    parts = re.split(r"(?<=[.!?…])\s+|\n+", t)
    out: list[str] = []
    buf = ""
    for p in parts:
        p = p.strip()
        if not p:
            continue
        if buf and len(buf) + len(p) + 1 > limit:
            out.append(buf)
            buf = p
        else:
            buf = f"{buf} {p}".strip()
        if len(buf) >= limit:
            out.append(buf)
            buf = ""
    if buf:
        out.append(buf)
    return out or [t]


# ----------------------------------------------------------------- Пайпер
# Официальные открытые модели rhasspy/piper-voices (MIT). Размер: ~63 МБ.
PIPER_VOICES: dict[str, dict] = {
    "dmitri": {"label": "Дмитрий — спокойный мужской (по умолчанию)",
               "path": "ru/ru_RU/dmitri/medium/ru_RU-dmitri-medium.onnx"},
    "irina": {"label": "Ирина — женский",
              "path": "ru/ru_RU/irina/medium/ru_RU-irina-medium.onnx"},
    "ruslan": {"label": "Руслан — мужской, выразительный",
               "path": "ru/ru_RU/ruslan/medium/ru_RU-ruslan-medium.onnx"},
    "denis": {"label": "Денис — мужской, молодой",
              "path": "ru/ru_RU/denis/medium/ru_RU-denis-medium.onnx"},
}
PIPER_HF = "https://huggingface.co/rhasspy/piper-voices/resolve/main/"
PIPER_HF_MIRROR = "https://hf-mirror.com/rhasspy/piper-voices/resolve/main/"
# Официальный бинарник piper 2023.11.14-2 (Windows, ~21 МБ, MIT):
PIPER_BIN_URL = ("https://github.com/rhasspy/piper/releases/download/"
                 "2023.11.14-2/piper_windows_amd64.zip")
PIPER_BIN_KEY = "piper.bin.win64"
PIPER_BIN_MIN = 20 * 1024 * 1024          # 21 МБ по факту


def _clean_tts_text(text: str) -> str:
    """Чистка текста для синтеза: markdown/символы → чистая речь."""
    t = str(text or "")
    t = t.replace("…", ".")                           # многоточие-символ
    t = re.sub(r"[*_`#>~\[\]{}|]+", " ", t)          # markdown-мусор
    t = re.sub(r"https?://\S+", " ссылка в чате ", t)  # URL не читаем
    t = re.sub(r"\s*\.{3,}\s*", ". ", t)              # «...» → точка
    t = re.sub(r"[ \t]+", " ", t)
    t = re.sub(r"\s*\n+\s*", ". ", t)
    t = re.sub(r"\s+([,.!?;:])", r"\1", t)
    return t.strip(" .,-") or str(text or "").strip()


class PiperMouth:
    """Рот Ной: официальный синтезатор Пайпер на процессоре.

    speak_wav(text, voice) → путь к WAV 22050 Гц моно (играет Speaker).
    Файлы качаются ОДИН раз: бинарник ~21 МБ + голос ~63 МБ (с зеркалом).
    Паузы: voice.piper_length_scale (0.85 — бодрее, паузы между словами
    заметно короче) и voice.piper_sentence_silence (0.05 с между
    предложениями). v0.23.0 «Монолит»: паузы выправлены по просьбе
    хозяина — промежутки между словами у dmitri/irina на дефолтных
    настройках звучали «отдышкой»; конвейер в Speaker убирает и паузы
    на синтез между предложениями.
    """

    def __init__(self, voice: str = "dmitri", length_scale: float = 0.85,
                 sentence_silence: float = 0.05):
        self._voice = str(voice or "dmitri").strip().lower()
        if self._voice not in PIPER_VOICES:
            self._voice = "dmitri"
        self._ls = max(0.5, min(1.5, float(length_scale or 0.85)))
        self._ss = max(0.0, min(1.0, float(sentence_silence or 0.05)))
        self._lock = threading.Lock()
        self._failed: str | None = None
        self._warmed = False

    # ------------------------------------------------------------- статус
    @property
    def voice(self) -> str:
        return self._voice

    def set_voice(self, voice: str) -> None:
        """Сменить голос на лету (панель, Настройки). Неизвестный — игнор."""
        v = str(voice or "").strip().lower()
        if v in PIPER_VOICES:
            self._voice = v

    @property
    def ready(self) -> bool:
        try:
            return self._exe().is_file() and self._voice_onnx().is_file()
        except Exception:                                 # noqa: BLE001
            return False

    @property
    def failed(self) -> str | None:
        return self._failed

    @staticmethod
    def voices_list() -> list[dict]:
        """Список голосов для панели: [{id, label}]."""
        return [{"id": k, "label": v["label"]}
                for k, v in PIPER_VOICES.items()]

    # ------------------------------------------------------------- файлы
    def _root(self) -> Path:
        from noah.paths import speech_root
        return speech_root()

    def _piper_dir(self) -> Path:
        return self._root() / "piper"

    def _exe(self) -> Path:
        name = "piper.exe" if os.name == "nt" else "piper"
        return self._piper_dir() / name

    def _voice_onnx(self, voice: str | None = None) -> Path:
        v = (voice or self._voice).lower()
        return self._root() / "voices" / f"ru_RU-{v}-medium.onnx"

    def _voice_json(self, voice: str | None = None) -> Path:
        v = (voice or self._voice).lower()
        return self._root() / "voices" / f"ru_RU-{v}-medium.onnx.json"

    # ---------------------------------------------------------- установка
    def _log_progress(self, tag: str):
        def _p(frac, note):
            journal.log(tag, f"{int(frac * 100)}%: {str(note)[:120]}")
        return _p

    def ensure(self, voice: str | None = None) -> None:
        """Проверить/докачать бинарник и голос (блокирует, один раз)."""
        v = (voice or self._voice).lower()
        if v not in PIPER_VOICES:
            v = self._voice
        from noah import dlman
        exe = self._exe()
        if not exe.is_file():
            self._ensure_binary(dlman)
        if not self._voice_onnx(v).is_file():
            self._ensure_voice(dlman, v)
        if not self._voice_json(v).is_file():
            self._ensure_voice(dlman, v)          # json докачается там же
        if not exe.is_file():
            self._failed = "Пайпер не установился — подробности в журнале"
            raise EngineError(self._failed)

    def ensure_async(self) -> None:
        """Фоновая докачка при старте — первая фраза не ждёт загрузки."""
        if self.ready:
            self._warmed = True
            return

        def _job():
            try:
                self.ensure()
                self._warmed = True
                journal.log("пайпер", f"голос «{self._voice}» готов "
                                      "(синтез на процессоре)")
            except Exception as e:                        # noqa: BLE001
                self._failed = str(e)[:200]
                journal.log("пайпер", f"не готов (не критично): {self._failed}")

        threading.Thread(target=_job, daemon=True, name="piper-warm").start()

    def _ensure_binary(self, dlman) -> None:
        zdst = self._root() / "piper.zip"
        journal.log("пайпер", "скачиваю синтезатор Пайпер (~21 МБ, один раз)…")
        dlman.download(PIPER_BIN_KEY, PIPER_BIN_URL, zdst,
                       min_size=PIPER_BIN_MIN, progress=self._log_progress("пайпер"))
        pdir = self._piper_dir()
        if not self._exe().is_file():
            journal.log("пайпер", "распаковываю синтезатор…")
            with zipfile.ZipFile(zdst) as z:
                z.extractall(pdir)
        # в архиве корень piper/ — если распаковалось вложенно, поднимаем
        if not self._exe().is_file():
            inner = pdir / "piper"
            if (inner / ("piper.exe" if os.name == "nt" else "piper")).is_file():
                for it in inner.iterdir():
                    tgt = pdir / it.name
                    if tgt.exists():
                        continue
                    try:
                        it.rename(tgt)
                    except Exception:                 # noqa: BLE001
                        pass
        if not self._exe().is_file():
            self._failed = "в архиве Пайпера не нашёлся исполняемый файл"
            raise EngineError(self._failed)
        try:
            zdst.unlink(missing_ok=True)
        except Exception:                                 # noqa: BLE001
            pass
        journal.log("пайпер", f"синтезатор готов: {self._exe().name}")

    def _ensure_voice(self, dlman, voice: str) -> None:
        info = PIPER_VOICES.get(voice) or PIPER_VOICES["dmitri"]
        rel = info["path"]
        onnx, js = self._voice_onnx(voice), self._voice_json(voice)
        label = info["label"].split(" — ")[0]
        journal.log("пайпер", f"качаю голос «{label}» (~63 МБ, один раз)…")
        try:
            dlman.download(f"piper.voice.{voice}", PIPER_HF + rel, onnx,
                           min_size=60 * 1024 * 1024,
                           progress=self._log_progress("пайпер"))
            dlman.download(f"piper.voice.{voice}.json", PIPER_HF + rel + ".json",
                           js, min_size=2000)
        except Exception as _hf:                          # noqa: BLE001
            # зеркало — на случай недоступности huggingface.co
            journal.log("пайпер", f"huggingface недоступен "
                                  f"({str(_hf)[:90]}) — пробую зеркало")
            dlman.download(f"piper.voice.{voice}.mirror",
                           PIPER_HF_MIRROR + rel, onnx,
                           min_size=60 * 1024 * 1024,
                           progress=self._log_progress("пайпер"))
            dlman.download(f"piper.voice.{voice}.mirror.json",
                           PIPER_HF_MIRROR + rel + ".json", js, min_size=2000)

    # ------------------------------------------------------------ синтез
    def speak_wav(self, text: str, voice_name: str | None = None) -> Path:
        """Синтезировать WAV (22050 Гц моно). Блокирующий, из потока Speaker."""
        text = _clean_tts_text(text)
        if not text:
            raise EngineError("Пустой текст — озвучивать нечего.")
        v = str(voice_name or "").strip().lower()
        if v not in PIPER_VOICES:
            v = self._voice
        with self._lock:
            self.ensure(v)
            out = (self._root() / f"noah_piper_{uuid.uuid4().hex[:10]}.wav")
            cmd = [str(self._exe()),
                   "--model", str(self._voice_onnx(v)),
                   "--config", str(self._voice_json(v)),
                   "--output_file", str(out),
                   "--length_scale", f"{self._ls:g}",
                   "--sentence_silence", f"{self._ss:g}"]
            t0 = time.time()
            try:
                kwargs = {}
                if os.name == "nt":
                    kwargs["creationflags"] = 0x08000000      # CREATE_NO_WINDOW
                # v0.23.0: espeak-ng-data указываем ЯВНО и из ASCII-пути —
                # класс падений 0xC0000409 на кириллических путях закрыт дважды
                env = None
                esp = self._piper_dir() / "espeak-ng-data"
                if esp.is_dir():
                    env = dict(os.environ)
                    env["ESPEAK_DATA_PATH"] = str(esp)
                proc = subprocess.run(
                    cmd, input=text.encode("utf-8"), cwd=str(self._piper_dir()),
                    capture_output=True, timeout=120, env=env, **kwargs)
            except subprocess.TimeoutExpired as e:
                raise EngineError("Пайпер не ответил за 120 с") from e
            except FileNotFoundError as e:
                self._failed = "файл Пайпера пропал — скачаю при следующей фразе"
                raise EngineError(self._failed) from e
            if proc.returncode != 0 or not out.is_file() \
                    or out.stat().st_size < 2000:
                err = (proc.stderr or b"").decode("utf-8", "ignore")[:200]
                self._failed = f"Пайпер вернул ошибку: {err or proc.returncode}"
                raise EngineError(self._failed)
            dt = time.time() - t0
            with wave.open(str(out), "rb") as w:
                secs = w.getnframes() / float(w.getframerate() or 1)
            log.info("пайпер: %.1f с аудио за %.1f с (голос %s)",
                     secs, dt, v)
            return out


# ---------------------------------------------------------------------- уши
# Модели ушей качаются НАПРЯМУЮ (без huggingface-hub): 4 файла на модель.
STT_REPOS = {
    "tiny": "Systran/faster-whisper-tiny",
    "base": "Systran/faster-whisper-base",
    "small": "Systran/faster-whisper-small",
    "medium": "Systran/faster-whisper-medium",
    "large-v3": "Systran/faster-whisper-large-v3",
}
STT_HF = "https://huggingface.co/"
STT_HF_MIRROR = "https://hf-mirror.com/"
# размер главного файла (model.bin) — для проверки целостности
STT_MIN_BIN = {"tiny": 30 * 1024 * 1024,
               "base": 100 * 1024 * 1024,
               "small": 400 * 1024 * 1024,
               "medium": 1 * 1024 * 1024 * 1024,
               "large-v3": 2 * 1024 * 1024 * 1024}


class LocalEars:
    """Распознавание речи faster-whisper: по умолчанию CPU (int8), русский.

    transcribe_wav(path) — для кнопки «Говорить» (WAV любой частоты).
    transcribe_pcm(pcm16, rate) — для будилки (моно, мгновенно).

    v0.20.0: устройство по умолчанию — ПРОЦЕССОР (видеопамять остаётся
    мозгу); whisper-small int8 на Ryzen 5 3600 разбирает команду за 1–3 с.
    Модель лежит в data/speech/stt/<модель>/ и качается напрямую
    (с зеркалом) — huggingface-хаб не нужен.
    """

    def __init__(self, model: str = "auto", device: str = "cpu",
                 ram_gb: float = 0.0):
        self._lock = threading.Lock()
        self._model_name = model
        self._device = device
        self._ram_gb = float(ram_gb or 0.0)
        self._m = None                # WhisperModel
        self._ready = False
        self._failed: str | None = None

    # ------------------------------------------------------------- статус
    @property
    def ready(self) -> bool:
        return self._ready

    @property
    def failed(self) -> str | None:
        return self._failed

    def resolve(self) -> tuple[str, str]:
        """(модель, устройство): small при ≥8 ГБ ОЗУ, иначе base; CPU по умолчанию."""
        model = str(self._model_name or "auto").strip().lower()
        device = str(self._device or "cpu").strip().lower()
        # v0.20.0: cuda ТОЛЬКО если хозяин попросил явно (voice.stt_device:
        # cuda) — на GPU ctranslate2 нужны cuDNN-библиотеки, а бюджет
        # видеопамяти отдаём мозгу. auto/cpu → процессор.
        if device not in ("cpu", "cuda"):
            device = "cpu"
        if model == "auto":
            model = "small" if self._ram_gb >= 8 else "base"
        if model not in STT_REPOS:
            model = "small"
        return model, device

    def _stt_dir(self, model: str) -> Path:
        from noah.paths import speech_root
        return speech_root() / "stt" / model

    def _ensure_model(self, model: str) -> Path:
        """Скачать модель напрямую (4 файла), с зеркалом; вернуть папку."""
        d = self._stt_dir(model)
        done = (d / "model.bin").is_file() and (d / "config.json").is_file()
        if done:
            return d
        from noah import dlman
        repo = STT_REPOS[model]
        files = [("config.json", 500), ("tokenizer.json", 500_000),
                 ("vocabulary.txt", 100_000),
                 ("model.bin", STT_MIN_BIN.get(model, 30 * 1024 * 1024))]
        journal.log("уши", f"качаю модель распознавания whisper-{model} "
                           f"(~{STT_MIN_BIN.get(model, 0) // (1024 * 1024)} МБ, один раз)…")
        for base, suffix in ((STT_HF, ""), (STT_HF_MIRROR, ".mirror")):
            try:
                for fname, min_size in files:
                    dst = d / fname
                    if dst.is_file() and dst.stat().st_size >= min_size:
                        continue
                    dlman.download(f"stt.{model}.{fname}{suffix}",
                                   base + repo + "/resolve/main/" + fname,
                                   dst, min_size=min_size,
                                   progress=self._log_progress("уши"))
                return d
            except Exception as e:                        # noqa: BLE001
                if base == STT_HF_MIRROR:
                    self._failed = f"модель whisper-{model} не скачалась: {e}"
                    raise EngineError(self._failed) from e
                journal.log("уши", "huggingface недоступен — пробую зеркало")
        raise EngineError(self._failed or "модель не скачалась")

    def _log_progress(self, tag: str):
        def _p(frac, note):
            journal.log(tag, f"{int(frac * 100)}%: {str(note)[:120]}")
        return _p

    def _get(self):
        if self._failed:
            raise EngineError(self._failed)
        if self._m is not None:
            return self._m
        with self._lock:
            if self._m is not None:
                return self._m
            try:
                WhisperModel = faster_whisper.WhisperModel
            except Exception as e:                        # noqa: BLE001
                self._failed = ("нет библиотеки faster-whisper — библиотеки "
                                "уже внутри Ной_Один_файл_v0.23.0.exe: "
                                f"переустановите Ной из него. {e}")
                raise EngineError(self._failed) from e
            model, device = self.resolve()
            compute = "int8"          # int8 живёт и на Pascal (sm_61), и на CPU
            t0 = time.time()
            journal.log("уши", f"загружаю уши: whisper-{model} "
                               f"({device.upper()}, int8)…")
            try:
                mdir = self._ensure_model(model)
                self._m = WhisperModel(str(mdir), device=device,
                                       compute_type=compute,
                                       cpu_threads=max(4, (_cpu_count() or 4) - 2))
            except Exception as e:                        # noqa: BLE001
                if device == "cuda":
                    journal.log("уши", f"уши не встали на видеокарту "
                                       f"({e}) — пробую процессор")
                    try:
                        device, compute = "cpu", "int8"
                        mdir = self._ensure_model(model)
                        self._m = WhisperModel(str(mdir), device=device,
                                               compute_type=compute)
                    except Exception as e2:               # noqa: BLE001
                        self._failed = f"whisper не загрузился: {e2}"
                        raise EngineError(self._failed) from e2
                else:
                    self._failed = f"whisper не загрузился: {e}"
                    raise EngineError(self._failed) from e
            journal.log("уши", f"уши готовы: whisper-{model} на "
                               f"{device.upper()} "
                               f"({time.time() - t0:.0f} с)")
            self._ready = True
            self._device = device
            return self._m

    def unload(self) -> None:
        with self._lock:
            self._m = None
            self._ready = False

    # ----------------------------------------------------------- распознать
    def _run(self, audio16k, use_vad: bool) -> str:
        m = self._get()
        with self._lock:            # одна транскрипция за раз
            try:
                segments, _info = m.transcribe(
                    audio16k, language="ru", beam_size=1,
                    temperature=0.0,
                    condition_on_previous_text=False,
                    vad_filter=False,        # v0.20.0: свой VAD в будилке;
                                             # Silero требовал бы onnxruntime
                    no_speech_threshold=0.55,
                    log_prob_threshold=-0.9,
                    compression_ratio_threshold=2.4,
                )
                texts = []
                for s in segments:
                    t = (s.text or "").strip()
                    if not t:
                        continue
                    # страховка от галлюцинаций: тихий/бессмысленный сегмент
                    if float(getattr(s, "no_speech_prob", 0.0)) > 0.9 \
                            and float(getattr(s, "avg_logprob", 0.0)) < -1.2:
                        continue
                    texts.append(t)
                text = " ".join(texts).strip()
                if is_hallucination(text):
                    return ""
                return text
            except Exception as e:                        # noqa: BLE001
                raise EngineError(f"распознавание не удалось: {e}") from e

    @staticmethod
    def _wav_to_16k(path: Path):
        """WAV → моно float32 16 кГц (для faster-whisper)."""
        with wave.open(str(path), "rb") as w:
            nch, sw, fr, n = (w.getnchannels(), w.getsampwidth(),
                              w.getframerate(), w.getnframes())
            raw = w.readframes(n)
        if sw != 2:
            raise EngineError(f"WAV не 16-бит ({sw} байт) — не умею")
        a = np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0
        if nch > 1:
            a = a.reshape(-1, nch)[:, 0]
        if fr != 16000:
            n2 = max(1, int(round(len(a) * 16000.0 / float(fr))))
            idx = np.linspace(0, len(a) - 1, n2)
            a = np.interp(idx, np.arange(len(a)), a).astype(np.float32)
        return a

    def transcribe_wav(self, path: Path, language: str = "ru") -> str:
        """Распознать WAV-файл (кнопка «Говорить»)."""
        return self._run(self._wav_to_16k(Path(path)), use_vad=False)

    def transcribe_pcm(self, pcm: "bytes | list[float]",
                        rate: int = 16000) -> str:
        """Распознать моно PCM-сэмплы (будилка). rate — частота записи."""
        if isinstance(pcm, (bytes, bytearray)):
            a = np.frombuffer(bytes(pcm), dtype="<i2").astype(np.float32) / 32768.0
        else:
            a = np.asarray(list(pcm), dtype=np.float32)
        if rate != 16000:
            n2 = max(1, int(round(len(a) * 16000.0 / float(rate))))
            idx = np.linspace(0, len(a) - 1, n2)
            a = np.interp(idx, np.arange(len(a)), a).astype(np.float32)
        return self._run(a, use_vad=False)


def _cpu_count() -> int:
    try:
        return os.cpu_count() or 4
    except Exception:                                     # noqa: BLE001
        return 4


# ------------------------------------------------------------------ движок
class Engine:
    """Один движок речи на весь Ной: уши + рот + статус + анти-эхо."""

    def __init__(self) -> None:
        self.ears: LocalEars | None = None
        self.mouth: PiperMouth | None = None
        self.mouth_busy = threading.Event()   # рот говорит → будилка молчит
        self._built = False
        self._lock = threading.Lock()

    def build(self, cfg: dict) -> None:
        """Создать уши/рот по config (voice.*). Безопасно звать повторно."""
        with self._lock:
            v = cfg.get("voice", {}) if isinstance(cfg.get("voice"), dict) else {}
            if self.ears is None:
                try:
                    from noah import hardware as hw
                    prof = hw.profile()
                except Exception:                             # noqa: BLE001
                    prof = {}
                self.ears = LocalEars(
                    model=str(v.get("stt_model", "auto")),
                    device=str(v.get("stt_device", "cpu")),
                    ram_gb=float(prof.get("ram_gb") or 0.0))
            if self.mouth is None:
                self.mouth = PiperMouth(
                    voice=str(v.get("tts_voice", "dmitri")),
                    length_scale=float(v.get("piper_length_scale", 0.85)),
                    sentence_silence=float(v.get("piper_sentence_silence", 0.05)))
            # докачка голоса в фоне — первая фраза не ждёт 63 МБ
            self.mouth.ensure_async()

    def status_line(self) -> str:
        parts = []
        if self.ears:
            parts.append("уши: " + ("готовы" if self.ears.ready
                                    else (f"нет ({self.ears.failed})" if self.ears.failed
                                          else "загрузятся при первом слушании")))
        if self.mouth:
            vname = {"dmitri": "Дмитрий", "irina": "Ирина",
                     "ruslan": "Руслан", "denis": "Денис"}.get(
                self.mouth.voice, self.mouth.voice)
            parts.append("рот: " + ("Пайпер «%s» готов" % vname if self.mouth.ready
                                    else (f"нет ({self.mouth.failed})" if self.mouth.failed
                                          else f"Пайпер «{vname}» (докачается при старте)")))
        return " · ".join(parts) if parts else "движок не собран"


ENGINE = Engine()

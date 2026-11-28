"""Собственный голосовой движок Ной (v0.27.0 «Уши без галлюцинаций») — уши и рот.

Зачем (история): сервер Voicebox (чужой бинарник) на видеокарте падал
при загрузке моделей, а Chatterbox в нашем процессе занимал ~10,5 ГБ из
11 ГБ видеопамяти. v0.20.0 развёл голос по двум лёгким движкам:

  • УШИ — faster-whisper (CTranslate2), int8, язык жёстко «ru», БЕЗ
    переноса контекста (condition_on_previous_text=False) и без Silero-VAD
    (свой энергетический VAD в будилке). По умолчанию считается на
    ПРОЦЕССОРЕ: короткая команда распознаётся за 1–3 с, а видеопамять
    остаётся мозгу (бюджет хозяина: ≤5–6 ГБ на всё). Модель качается
    НАПРЯМУЮ (без huggingface-хаба) с зеркалом на случай блокировки.
  • РОТ — Kokoro-82M (v0.30.3 «Голос живой»): ONNX Runtime, процессор,
    9.8x быстрее реального времени, ноль видеопамяти. Голоса от студийных
    актёров: Света, Маша, Дима. Звук более естественный, не роботизированный
    (WER 2.5% против 4.4% у Пайпера). RUAccent (MIT) ставит ударения.
    Пайпер (piper.exe) остаётся запасным движком (config voice.tts_engine
    = «piper»).

v0.27.0 «Уши без галлюцинаций» (команда хозяина: «делай голос, и уши что
б были без галлюцинаций и всё было как у станций Алиса, Салют, Сири»):

  • ЕДИНЫЙ ВАЛИДАТОР ТЕКСТА validate_text() — прежде чем хоть слово
    уйдёт в мозг, оно проходит проверку: не выдумка ли Whisper из тишины
    («Продолжение следует», «Субтитры сделал…», «Подписывайтесь на
    канал»), не дребезг ли («Ной. Ной. Ной. …»), не латиница ли вместо
    русской речи, не «слишком много текста из короткого аудио» ли
    (залипание декодера). Не прошло — в мозг не уходит, причина
    честно пишется в журнал.
  • МЕТА-РАСПОЗНАВАНИЕ transcribe_pcm_meta()/transcribe_wav_meta() —
    контракт noah/wake.py: текст + уверенность (no_speech_prob,
    avg_logprob). Раньше будилка звала метод, которого в репозитории
    не было (AttributeError → «распознавание недоступно» → глухие уши).
  • БЫСТРЫЕ УШИ GigaAM-v3 (Сбер, ONNX int8, MIT): команда разбирается
    за 0,1–0,2 с против 2–3 с у whisper (замер 09.11). Whisper остаётся
    запасным движком с подсказкой «Ной.». Файлы GigaAM лежат в
    speech/gigaam/ (v3_ctc.int8.onnx + v3_vocab.txt); их нет — Ной
    честно работает на whisper, молчаливых отказов нет.
  • ТЕЛЕМЕТРИЯ: счётчик EARS_STATS (принято/отброшено и по каким
    причинам) — видно в check_voice.py и в журнале.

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


class EngineError(RuntimeError):
    """Движок речи не смог (нет библиотек/модели/файла) — честная причина."""


# --------------------------------------------------------------- галлюцинации
# Известные выдумки Whisper на тишине/шуме (русский + английский):
# «Продолжение следует», титры, просьбы подписаться, пометки звуков
# ([Музыка]), знаменитая «доставка продуктов» на шуме, английские
# титровые шаблоны. Список расширяется по живым случаям из журнала.
_HALLUCINATION_RE = re.compile(
    r"^(?:продолжение\s+следует|субтитры\s+(?:сделал|делал)\w*(?:\s+\S+)?"
    r"|приятного\s+(?:просмотра|аппетита)|подписыв\w*\s+на\s+(?:наш\w*\s+)?канал"
    r"|спасибо\s+за\s+просмотр|спасибо\s+что\s+смотрите|до\s+встречи\s+в\s+новых\s+сериях"
    r"|this\s+video|thanks\s+for\s+watching|thank\s+you\s+for\s+watching"
    r"|subscribe\s+to|please\s+subscribe|like\s+and\s+subscribe|amara\.org"
    r"|смотрите\s+также|перевод\s+выполнен|переведено\s+фубасом"
    r"|режиссёр(?:ская)?\s+версия|доставка\s+продуктов|коррекция\s+звуковых\s+дорожек"
    r"|в\s+этом\s+видео|моё\s+имя\s+—|bye\s+bye)\b",
    re.IGNORECASE)

# Пометки звуковых событий, которые Whisper печатает вместо речи:
# «[Музыка]», «(аплодисменты)», «>>» и т. п. Фраза ТОЛЬКО из них — шум.
_SOUND_TOKEN_RE = re.compile(r"[\[(<][^\])>]{0,30}[\])>]|>>")


def is_sound_label_only(text: str) -> bool:
    """Текст целиком из пометок звуков («[Музыка] (аплодисменты)») — True."""
    t = _SOUND_TOKEN_RE.sub(" ", str(text or ""))
    return not re.search(r"[а-яёa-z]", t.lower())


def is_hallucination(text: str) -> bool:
    """Выдумка Whisper (тишина → «Продолжение следует...»)? — True."""
    t = re.sub(r"[\s.,!?;:()\"'«»\-–—…]+", "", str(text or "")).lower()
    if not t:
        return True
    return bool(_HALLUCINATION_RE.match(str(text or "").strip()))


# ------------------------------------------------------------ счётчик ушей
# Телеметрия: сколько распознано и сколько отброшено валидатором (и почему).
# Смотреть: check_voice.py → раздел «Уши (статистика)», а также журнал.
EARS_STATS: dict = {"total": 0, "accepted": 0, "rejected": 0, "reasons": {}}
_STATS_LOCK = threading.Lock()


def _ears_stat(reason: str | None) -> None:
    """Отметить одно распознавание: None — принято, иначе причина отброса."""
    with _STATS_LOCK:
        EARS_STATS["total"] += 1
        if reason:
            EARS_STATS["rejected"] += 1
            EARS_STATS["reasons"][reason] = EARS_STATS["reasons"].get(reason, 0) + 1
        else:
            EARS_STATS["accepted"] += 1


def validate_text(text: str, meta: dict | None = None,
                  min_chars: int = 2) -> tuple:
    """ВОРОТА ПЕРЕД МОЗГОМ: (ok, причина, чистый текст).

    Всё, что не похоже на живую русскую речь, отбрасывается ЧЕСТНО —
    с причиной в журнал, как у Алисы/Салют/Сири: лучше «не расслышал»,
    чем выдуманный ответ из тишины.

    Проверки (по порядку):
      1. пусто / одна-две буквы               → «слишком коротко»
      2. выдумки тишины («Продолжение
         следует», «Субтитры сделал…»)         → «галлюцинация тишины»
      3. «[Музыка] (аплодисменты)» без слов    → «метка звука вместо речи»
      4. дребезг/эхо: «Ной. Ной. Ной.»         → «дребезг»
      5. латиница вместо русской речи          → «не русская речь»
      6. слишком много текста из короткого
         аудио (залипание декодера)            → «текст длиннее аудио»
      7. низкая уверенность (если есть мета:
         no_speech_prob/avg_logprob)           → «не похоже на речь»
    """
    t = re.sub(r"\s+", " ", str(text or "")).strip()
    word_re = re.compile(r"[а-яёa-z0-9]+")
    alpha_re = re.compile(r"[а-яёa-z]+")
    cyr_re = re.compile(r"[а-яё]+", re.IGNORECASE)
    words = word_re.findall(t.lower())
    if not words or len("".join(alpha_re.findall(t.lower()))) < max(1, min_chars):
        _ears_stat("слишком коротко")
        return False, "слишком коротко", ""
    if is_hallucination(t):
        _ears_stat("галлюцинация тишины")
        return False, "галлюцинация тишины", ""
    if is_sound_label_only(t):
        _ears_stat("метка звука вместо речи")
        return False, "метка звука вместо речи", ""
    # дребезг/самоэхо: ≥3 одинаковых слов подряд или ≥60% одного слова
    if len(words) >= 3 and len(set(words)) == 1:
        _ears_stat("дребезг/эхо")
        return False, "дребезг/эхо", ""
    if len(words) >= 4:
        top = max(words.count(w) for w in set(words))
        if top / len(words) >= 0.6:
            _ears_stat("дребезг/эхо")
            return False, "дребезг/эхо", ""
    # латиница вместо русской речи: ни одного кириллического слова
    cyr = cyr_re.findall(t)
    if not cyr:
        _ears_stat("не русская речь")
        return False, "не русская речь", ""
    m = meta if isinstance(meta, dict) else None
    if m:
        secs = float(m.get("seconds") or 0.0)
        # заливание декодера: из 2–3 с аудио — сотни символов
        if secs >= 1.0 and len(t) > 40 + 40 * secs:
            _ears_stat("текст длиннее аудио")
            return False, "текст длиннее аудио", ""
        comp = float(m.get("compression_ratio") or 0.0)
        if comp > 2.4 and len(words) >= 4:
            _ears_stat("текст длиннее аудио")
            return False, "текст длиннее аудио", ""
        nsp = float(m.get("no_speech_prob") or 0.0)
        alp = float(m.get("avg_logprob") or -9.0)
        if nsp > 0.9 and alp < -1.2:
            _ears_stat("не похоже на речь (низкая уверенность)")
            return False, "не похоже на речь (низкая уверенность)", ""
    _ears_stat(None)
    return True, "", t


def reject_message(reason: str) -> str:
    """Честная фраза хозяину вместо выдумки (как у Алисы — «повторите»)."""
    return ("Не расслышал — повторите, пожалуйста."
            if reason == "слишком коротко"
            else "Речь не распознал — повторите чуть громче.")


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
# зеркало GitHub-релизов (если github.com недоступен на машине хозяина)
PIPER_BIN_URL_MIRROR = ("https://ghproxy.com/"
                        "https://github.com/rhasspy/piper/releases/download/"
                        "2023.11.14-2/piper_windows_amd64.zip")
PIPER_BIN_MIN = 20 * 1024 * 1024          # 21 МБ по факту


# ---------------------------------------------------------------- Kokoro
# Kokoro-82M: 82 млн параметров, Apache 2.0, 9.8x быстрее реального
# времени на процессоре (zaakirio/kokoro-ru). Голоса от студийных
# актёров с согласия. ONNX-Runtime (не torch) — в проекте уже используется
# для GigaAM, менеджер памяти не растёт. RUAccent (MIT) ставит ударения.
KOKORO_VOICES: dict[str, dict] = {
    "sveta": {"label": "Света — женский, основной (по умолчанию)"},
    "masha": {"label": "Маша — женский, яркий"},
    "dima":  {"label": "Дима — мужской"},
}
KOKORO_HF = "https://huggingface.co/zaakirio/kokoro-ru/resolve/main/"
KOKORO_HF_MIRROR = "https://hf-mirror.com/zaakirio/kokoro-ru/resolve/main/"
# Файлы модели: ONNX (q8 ~138 МБ), config.json (vocab), голоса .bin
KOKORO_MODEL_Q8 = "onnx/model_quantized.onnx"          # 138 МБ, q8
KOKORO_CONFIG = "config.json"                           # vocab для IPA→ids
KOKORO_G2P = "ru_g2p.py"                                # RU G2P модуль
KOKORO_MIN_MODEL = 100 * 1024 * 1024   # 100 МБ (q8 модель)
KOKORO_SAMPLE_RATE = 24000  # Kokoro outputs 24kHz mono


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
        """Проверить/докачать бинарник и голос (блокирует, один раз).

        v0.30.2 «Голоса работают»: если докачка конкретного голоса
        проваливается (нет сети, huggingface недоступен и зеркало тоже),
        выбираем готовый голос из тех, что уже на диске — не роняем
        синтез из-за одного провалившагося файла. Раньше падение
        докачки irina/ruslan/denis гасило озвучку целиком.
        """
        v = (voice or self._voice).lower()
        if v not in PIPER_VOICES:
            v = self._voice
        from noah import dlman
        exe = self._exe()
        if not exe.is_file():
            self._ensure_binary(dlman)
        if not exe.is_file():
            self._failed = "Пайпер не установился — подробности в журнале"
            raise EngineError(self._failed)
        # v0.30.2: пробуем докачать запрошенный голос
        try:
            if not self._voice_onnx(v).is_file():
                self._ensure_voice(dlman, v)
            if not self._voice_json(v).is_file():
                self._ensure_voice(dlman, v)
        except Exception as _ve:                         # noqa: BLE001
            journal.log("пайпер", f"голос «{v}» недоступен "
                                  f"({str(_ve)[:100]}) — ищу готовый")
            # падаем на любой голос, который уже на диске
            for _k in PIPER_VOICES:
                if self._voice_onnx(_k).is_file() and self._voice_json(_k).is_file():
                    v = _k
                    self._voice = v
                    journal.log("пайпер", f"использую голос «{v}» из готовых")
                    break
            else:
                self._failed = f"Нет ни одного голоса Пайпера на диске: {str(_ve)[:120]}"
                raise EngineError(self._failed)

    def ensure_async(self, all_voices: bool = True) -> None:
        """Фоновая докачка при старте — первая фраза не ждёт загрузки.

        v0.30.2 «Голоса работают»: ранее качался ТОЛЬКО стартовый голос.
        При переключении на irina/ruslan/denis первая фраза могла
        падать или долго качать 63 МБ под блоком. Теперь по умолчанию
        фоне докачиваем ВСЕ голоса — переключение работает мгновенно.
        """
        if self.ready and not all_voices:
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
            # v0.30.2: докачиваем остальные голоса — переключение
            # не требует первой загрузки 63 МБ
            if all_voices:
                for v in PIPER_VOICES:
                    if v == self._voice:
                        continue
                    try:
                        from noah import dlman as _dl
                        if not self._voice_onnx(v).is_file():
                            self._ensure_voice(_dl, v)
                        if not self._voice_json(v).is_file():
                            self._ensure_voice(_dl, v)
                        journal.log("пайпер", f"голос «{v}» готов")
                    except Exception as _ve:               # noqa: BLE001
                        journal.log("пайпер", f"голос «{v}» недоступен: "
                                              f"{str(_ve)[:100]}")

        threading.Thread(target=_job, daemon=True, name="piper-warm").start()

    def _ensure_binary(self, dlman) -> None:
        zdst = self._root() / "piper.zip"
        journal.log("пайпер", "скачиваю синтезатор Пайпер (~21 МБ, один раз)…")
        try:
            dlman.download(PIPER_BIN_KEY, PIPER_BIN_URL, zdst,
                           min_size=PIPER_BIN_MIN, progress=self._log_progress("пайпер"))
        except Exception as _be:                         # noqa: BLE001
            journal.log("пайпер", f"github.com недоступен "
                                  f"({str(_be)[:80]}) — пробую зеркало")
            dlman.download(PIPER_BIN_KEY + ".mirror", PIPER_BIN_URL_MIRROR, zdst,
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
            try:
                self.ensure(v)
            except EngineError:
                # v0.30.2: ensure уже tries fallback, но если и он провалился —
                # пробуем default_voice; в крайнем случае пропускаем фразу
                dv = "dmitri"
                if (dv != v and self._voice_onnx(dv).is_file()
                        and self._voice_json(dv).is_file()):
                    v = dv
                    self._voice = dv
                    journal.log("пайпер", "перехожу на голосовой голос «dmitri»")
                else:
                    raise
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


class KokoroMouth:
    """Рот Ной: Kokoro-82M (ONNX Runtime, процессор, не роботизированный).

    v0.30.3 «Голос живой»: заменяем Пайпер (более механиковый звук) на
    Kokoro-82M — 82 млн параметров, Apache 2.0, 9.8x быстрее реального
    времени на процессоре (zaakirio/kokoro-ru). Голоса от студийных
    актёров: Света (женский, основной), Маша (женский, яркий), Дима
    (мужской). Лучше звучит и лучше распознаётся (WER 2.5% против 4.4%
    у Пайпера на русском).

    Интерфейс тот же, что PiperMouth: speak_wav(text, voice) → WAV.
    Файлы качаются ОДИН раз: ONNX-модель (~138 МБ q8) + config.json
    (vocab) + ru_g2p.py (RU G2P) + голоса .bin (~500 КБ каждый).
    Синтез на ONNX Runtime — torch НЕ нужен (уже есть в сборке для GigaAM).

    RUAccent (MIT) ставит ударения и ё — нужен для русского G2P.
    Имя голоса из KOKORO_VOICES; неизвестное — игнор (как в Пайпере).
    """

    def __init__(self, voice: str = "sveta", length_scale: float = 0.85,
                 sentence_silence: float = 0.05):
        self._voice = str(voice or "sveta").strip().lower()
        if self._voice not in KOKORO_VOICES:
            self._voice = "sveta"
        self._ls = max(0.5, min(1.5, float(length_scale or 0.85)))
        self._ss = max(0.0, min(1.0, float(sentence_silence or 0.05)))
        self._lock = threading.Lock()
        self._failed: str | None = None
        self._warmed = False
        self._sess = None           # ONNX session (лениво)
        self._vocab: dict = {}      # IPA char → id (лениво)
        self._g2p = None            # RuG2P (лениво)

    # ------------------------------------------------------------- статус
    @property
    def voice(self) -> str:
        return self._voice

    def set_voice(self, voice: str) -> None:
        """Сменить голос на лету (панель, Настройки). Неизвестный — игнор."""
        v = str(voice or "").strip().lower()
        if v in KOKORO_VOICES:
            self._voice = v

    @property
    def ready(self) -> bool:
        try:
            return (self._model_path().is_file()
                    and self._voice_bin(self._voice).is_file())
        except Exception:                                 # noqa: BLE001
            return False

    @property
    def failed(self) -> str | None:
        return self._failed

    @staticmethod
    def voices_list() -> list[dict]:
        """Список голосов для панели: [{id, label}]."""
        return [{"id": k, "label": v["label"]}
                for k, v in KOKORO_VOICES.items()]

    # ------------------------------------------------------------- файлы
    def _root(self) -> Path:
        from noah.paths import speech_root
        return speech_root()

    def _kokoro_dir(self) -> Path:
        return self._root() / "kokoro"

    def _model_path(self) -> Path:
        return self._kokoro_dir() / "model_quantized.onnx"

    def _config_path(self) -> Path:
        return self._kokoro_dir() / "config.json"

    def _g2p_path(self) -> Path:
        return self._kokoro_dir() / "ru_g2p.py"

    def _voice_bin(self, voice: str | None = None) -> Path:
        v = (voice or self._voice).lower()
        return self._kokoro_dir() / "voices" / f"{v}.bin"

    # ---------------------------------------------------------- установка
    def _log_progress(self, tag: str):
        def _p(frac, note):
            journal.log(tag, f"{int(frac * 100)}%: {str(note)[:120]}")
        return _p

    def _ensure_voice_bin(self, dlman, voice: str) -> None:
        """Скачать .bin голоса (стиль-вектор [510, 256] float32)."""
        dst = self._voice_bin(voice)
        if dst.is_file():
            return
        rel = f"voices/{voice}.bin"
        try:
            dlman.download(f"kokoro.voice.{voice}", KOKORO_HF + rel, dst,
                           min_size=100 * 1024,
                           progress=self._log_progress("kokoro"))
        except Exception as _hf:                          # noqa: BLE001
            journal.log("kokoro", f"huggingface недоступен "
                                  f"({str(_hf)[:90]}) — пробую зеркало")
            dlman.download(f"kokoro.voice.{voice}.mirror",
                           KOKORO_HF_MIRROR + rel, dst,
                           min_size=100 * 1024,
                           progress=self._log_progress("kokoro"))

    def _ensure_g2p(self, dlman) -> None:
        """Скачать ru_g2p.py (RU G2P модуль с RUAccent)."""
        dst = self._g2p_path()
        if dst.is_file():
            return
        try:
            dlman.download("kokoro.g2p", KOKORO_HF + KOKORO_G2P, dst,
                           min_size=2000,
                           progress=self._log_progress("kokoro"))
        except Exception as _hf:                          # noqa: BLE001
            journal.log("kokoro", f"huggingface недоступен "
                                  f"({str(_hf)[:90]}) — пробую зеркало")
            dlman.download("kokoro.g2p.mirror",
                           KOKORO_HF_MIRROR + KOKORO_G2P, dst,
                           min_size=2000,
                           progress=self._log_progress("kokoro"))

    def ensure(self, voice: str | None = None) -> None:
        """Проверить/докачать модель и голос (блокирует, один раз).

        v0.30.3: если докачка Kokoro проваливается, падаем на готовый
        голос из тех, что уже на диске — не роняем синтез.
        """
        v = (voice or self._voice).lower()
        if v not in KOKORO_VOICES:
            v = self._voice
        from noah import dlman
        # модель + config
        try:
            if not self._model_path().is_file():
                dlman.download("kokoro.model", KOKORO_HF + KOKORO_MODEL_Q8,
                               self._model_path(),
                               min_size=KOKORO_MIN_MODEL,
                               progress=self._log_progress("kokoro"))
            if not self._config_path().is_file():
                dlman.download("kokoro.config", KOKORO_HF + KOKORO_CONFIG,
                               self._config_path(),
                               min_size=1000,
                               progress=self._log_progress("kokoro"))
            self._ensure_g2p(dlman)
            # голос
            try:
                if not self._voice_bin(v).is_file():
                    self._ensure_voice_bin(dlman, v)
            except Exception as _ve:                       # noqa: BLE001
                journal.log("kokoro", f"голос «{v}» недоступен "
                                      f"({str(_ve)[:100]}) — ищу готовый")
                for _k in KOKORO_VOICES:
                    if self._voice_bin(_k).is_file():
                        v = _k
                        self._voice = v
                        journal.log("kokoro", f"использую голос «{v}» из готовых")
                        break
                else:
                    self._failed = f"Нет ни одного голоса Kokoro на диске: {str(_ve)[:120]}"
                    raise EngineError(self._failed)
        except EngineError:
            raise
        except Exception as _ke:                          # noqa: BLE001
            self._failed = f"Kokoro недоступен: {str(_ke)[:150]}"
            raise EngineError(self._failed)
        if not self._model_path().is_file():
            self._failed = "Kokoro-модель не скачалась — подробности в журнале"
            raise EngineError(self._failed)

    def ensure_async(self, all_voices: bool = True) -> None:
        """Фоновая докачка при старте — первая фраза не ждёт загрузки.

        v0.30.3: докачиваем ВСЕ голоса Kokoro в фоне — переключение
        работает мгновенно, без паузы на загрузку.
        """
        if self.ready and not all_voices:
            self._warmed = True
            return

        def _job():
            try:
                self.ensure()
                self._warmed = True
                journal.log("kokoro", f"голос «{self._voice}» готов "
                                      "(Kokoro, ONNX, процессор)")
            except Exception as e:                        # noqa: BLE001
                self._failed = str(e)[:200]
                journal.log("kokoro", f"не готов (не критично): {self._failed}")
            if all_voices:
                from noah import dlman as _dl
                for v in KOKORO_VOICES:
                    if v == self._voice:
                        continue
                    try:
                        if not self._voice_bin(v).is_file():
                            self._ensure_voice_bin(_dl, v)
                        journal.log("kokoro", f"голос «{v}» готов")
                    except Exception as _ve:               # noqa: BLE001
                        journal.log("kokoro", f"голос «{v}» недоступен: "
                                              f"{str(_ve)[:100]}")

        threading.Thread(target=_job, daemon=True, name="kokoro-warm").start()

    # ---------------------------------------------------------- G2P и vocab
    def _load_g2p(self):
        """Загрузить RuG2P модуль (скачанный ru_g2p.py) + vocab."""
        if self._g2p is not None and self._vocab:
            return
        g2p_file = self._g2p_path()
        if not g2p_file.is_file():
            self._failed = "ru_g2p.py не скачан — Kokoro G2P недоступен"
            raise EngineError(self._failed)
        # ru_g2p.py нужен в sys.path для импорта
        import sys as _sys
        gdir = str(g2p_file.parent)
        if gdir not in _sys.path:
            _sys.path.insert(0, gdir)
        try:
            import importlib
            mod = importlib.import_module("ru_g2p")
            self._g2p = mod.RuG2P()
        except ImportError as _ie:
            self._failed = (f"ruaccent не установлен — нужен для Kokoro G2P: "
                            f"pip install ruaccent ({str(_ie)[:80]})")
            raise EngineError(self._failed)
        # vocab из config.json
        import json as _json
        with open(self._config_path(), encoding="utf-8") as f:
            cfg = _json.load(f)
        self._vocab = {c: i for c, i in (cfg.get("vocab") or {}).items()}

    def _load_session(self):
        """Загрузить ONNX session (лениво, один раз)."""
        if self._sess is not None:
            return
        mp = self._model_path()
        if not mp.is_file():
            self._failed = "Kokoro ONNX-модель не скачана"
            raise EngineError(self._failed)
        try:
            import onnxruntime as ort
        except ImportError:
            self._failed = "нет onnxruntime — он уже внутри сборки Ной"
            raise EngineError(self._failed)
        so = ort.SessionOptions()
        so.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
        self._sess = ort.InferenceSession(str(mp), sess_options=so,
                                          providers=["CPUExecutionProvider"])

    # ------------------------------------------------------------ синтез
    def speak_wav(self, text: str, voice_name: str | None = None) -> Path:
        """Синтезировать WAV (24000 Гц моно). Блокирующий, из потока Speaker.

        Текст → IPA (RUAccent) → phoneme ids → ONNX Runtime → аудио → WAV.
        """
        text = _clean_tts_text(text)
        if not text:
            raise EngineError("Пустой текст — озвучивать нечего.")
        v = str(voice_name or "").strip().lower()
        if v not in KOKORO_VOICES:
            v = self._voice
        with self._lock:
            try:
                self.ensure(v)
            except EngineError:
                dv = "sveta"
                if (dv != v and self._voice_bin(dv).is_file()):
                    v = dv
                    self._voice = dv
                    journal.log("kokoro", "перехожу на голос «sveta»")
                else:
                    raise
            try:
                self._load_g2p()
                self._load_session()
            except EngineError:
                raise
            # G2P: текст → IPA
            ipa, oov = self._g2p(text)
            if oov:
                journal.log("kokoro", f"неизвестные символы в тексте: {oov[:50]}")
            # IPA → ids через vocab
            ids = [0] + [self._vocab[c] for c in ipa if c in self._vocab] + [0]
            if not ids or len(ids) < 3:
                raise EngineError("G2P вернул пустой телефонный список")
            # загружаем стиль-вектор голоса
            import numpy as np
            vb = self._voice_bin(v)
            style = np.fromfile(str(vb), dtype=np.float32).reshape(510, 256)
            # стиль берём из строки len(ipa)-1 (как в примере zaakirio)
            style_row = style[min(len(ipa) - 1, 509)][None]  # [1, 256]
            speed = float(max(0.5, min(2.0, 1.0 / self._ls)))
            # ONNX inference
            t0 = time.time()
            raw = self._sess.run(None, {
                "input_ids": np.array([ids], dtype=np.int64),
                "style": style_row,
                "speed": np.ones(1, dtype=np.float32) * speed,
            })[0]
            audio = raw.reshape(-1).astype(np.float32)
            out = (self._root() / f"noah_kokoro_{uuid.uuid4().hex[:10]}.wav")
            import wave as _wave
            with _wave.open(str(out), "wb") as w:
                w.setnchannels(1)
                w.setsampwidth(2)
                w.setframerate(KOKORO_SAMPLE_RATE)
                w.writeframes((audio * 32767).astype(np.int16).tobytes())
            dt = time.time() - t0
            secs = len(audio) / float(KOKORO_SAMPLE_RATE)
            log.info("kokoro: %.1f с аудио за %.1f с (голос %s)",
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

# Быстрые уши GigaAM-v3 (Сбер): файлы в speech/gigaam/, качает панель/
# скрипт обновления; их нет — Ной работает на whisper (не молчит).
GIGAAM_DIR_NAME = "gigaam"
GIGAAM_MODEL = "v3_ctc.int8.onnx"
GIGAAM_VOCAB = "v3_vocab.txt"

_NO_META = {"text": "", "no_speech_prob": 1.0, "avg_logprob": -9.0,
            "seconds": 0.0, "engine": "none"}


class LocalEars:
    """Распознавание речи: GigaAM-v3 (быстро) + faster-whisper (запасной).

    v0.27.0 — контракт noah/wake.py: у ушей есть transcribe_pcm_meta()
    и transcribe_wav_meta() → {text, no_speech_prob, avg_logprob, seconds,
    engine}. Раньше будилка звала transcribe_pcm_meta, которого в
    репозитории не было — уши молчали целиком (AttributeError гасился
    как «распознавание недоступно»).

    Порядок выбора:
      • GigaAM-v3 CTC int8 (ONNX Runtime, процессор, 0,07–0,16 с) — если
        файлы модели на диске и voice.stt_gigaam не выключен;
      • faster-whisper-small int8 (процессор, 1–3 с) — запасной и для
        «страховки имени» (подсказка «Ной.»).
    Всё на процессоре: видеопамять остаётся мозгу. Модель whisper лежит
    в speech/stt/<модель>/ и качается напрямую (с зеркалом).
    """

    def __init__(self, model: str = "auto", device: str = "cpu",
                 ram_gb: float = 0.0, use_gigaam: bool = True):
        self._lock = threading.Lock()
        self._model_name = model
        self._device = device
        self._ram_gb = float(ram_gb or 0.0)
        self._m = None                # WhisperModel
        self._ready = False
        self._failed: str | None = None
        self._use_gigaam_enabled = bool(use_gigaam)
        self._gigaam = None           # GigaAMEars (лениво)
        self._gigaam_failed: str | None = None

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

    def _gigaam_dir(self) -> Path:
        from noah.paths import speech_root
        return speech_root() / GIGAAM_DIR_NAME

    def gigaam_present(self) -> bool:
        """Файлы GigaAM уже на диске? (без загрузки в память)"""
        try:
            d = self._gigaam_dir()
            return (d / GIGAAM_MODEL).is_file() and (d / GIGAAM_VOCAB).is_file()
        except Exception:                                 # noqa: BLE001
            return False

    def _use_gigaam(self) -> bool:
        """Быстрые уши включены и возможны? (звал wake.py — теперь есть)"""
        if not self._use_gigaam_enabled:
            return False
        if self._gigaam is not None:
            return True
        if self._gigaam_failed:
            return False
        return self.gigaam_present()

    def _gigaam_obj(self):
        """GigaAMEars лениво; нет модели/библиотеки — None и честная причина."""
        if self._gigaam is not None:
            return self._gigaam
        try:
            from noah.stt_gigaam import GigaAMEars
            g = GigaAMEars(self._gigaam_dir(),
                           threads=max(4, (_cpu_count() or 4) - 2))
            if not g.present():
                self._gigaam_failed = ("файлы GigaAM не найдены в "
                                       f"{self._gigaam_dir()}")
                return None
            self._gigaam = g
            return g
        except Exception as e:                            # noqa: BLE001
            self._gigaam_failed = str(e)[:160]
            return None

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
                                "уже внутри сборки Ной: переустановите Ной "
                                f"из неё. {e}")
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

    # --------------------------------------------------- whisper с метой
    def _whisper_meta(self, audio16k, prompt: str = "") -> dict:
        """whisper → {text, no_speech_prob, avg_logprob, seconds, engine}.

        Уверенность агрегируется по сегментам (вес — длительность), поэтому
        один тихий сегмент не портит картину целой фразы.
        """
        m = self._get()
        with self._lock:            # одна транскрипция за раз
            try:
                segments, _info = m.transcribe(
                    audio16k, language="ru", beam_size=1,
                    temperature=0.0,
                    condition_on_previous_text=False,
                    vad_filter=False,        # свой VAD в будилке;
                                             # Silero требовал бы onnxruntime
                    no_speech_threshold=0.55,
                    log_prob_threshold=-0.9,
                    compression_ratio_threshold=2.4,
                    initial_prompt=(prompt or None) or None,
                )
                texts: list[str] = []
                w_sum = 0.0
                alp_sum = 0.0
                nsp_sum = 0.0
                comp = 0.0
                n_seg = 0
                for s in segments:
                    dur = max(0.1, float(getattr(s, "end", 0.0))
                              - float(getattr(s, "start", 0.0)))
                    t = (getattr(s, "text", "") or "").strip()
                    nsp = float(getattr(s, "no_speech_prob", 0.0))
                    alp = float(getattr(s, "avg_logprob", -9.0))
                    comp = max(comp, float(getattr(s, "compression_ratio", 0.0)))
                    # страховка: тихий/бессмысленный сегмент не несёт текст
                    if t and not (nsp > 0.9 and alp < -1.2):
                        texts.append(t)
                    w_sum += dur
                    alp_sum += alp * dur
                    nsp_sum += nsp * dur
                    n_seg += 1
                secs = float(len(audio16k)) / 16000.0
                if w_sum <= 0.0:
                    w_sum = 1.0
                meta = {"text": " ".join(texts).strip(),
                        "no_speech_prob": round(nsp_sum / w_sum, 3),
                        "avg_logprob": round(alp_sum / w_sum, 3),
                        "compression_ratio": round(comp, 3),
                        "segments": n_seg,
                        "seconds": round(secs, 2),
                        "engine": "whisper"}
                return meta
            except Exception as e:                        # noqa: BLE001
                raise EngineError(f"распознавание не удалось: {e}") from e

    def _gigaam_meta(self, audio16k) -> dict:
        """GigaAM → та же мета; ошибка — EngineError (честно, не молча)."""
        g = self._gigaam_obj()
        if g is None:
            raise EngineError(f"GigaAM недоступна: {self._gigaam_failed}")
        d = g.transcribe(audio16k)
        d["engine"] = "gigaam"
        return d

    # ------------------------------------------------- мета-API (wake.py)
    def transcribe_pcm_meta(self, pcm, rate: int = 16000,
                            prompt: str = "",
                            backend: str | None = None) -> dict:
        """Моно PCM → {text, no_speech_prob, avg_logprob, seconds, engine}.

        backend: None/"auto" — GigaAM, если возможна, иначе whisper;
        "gigaam" / "whisper" — принудительно (страховка имени в будилке).
        """
        if isinstance(pcm, (bytes, bytearray)):
            a = np.frombuffer(bytes(pcm), dtype="<i2").astype(np.float32) / 32768.0
        else:
            a = np.asarray(list(pcm), dtype=np.float32)
        if rate != 16000:
            n2 = max(1, int(round(len(a) * 16000.0 / float(rate))))
            idx = np.linspace(0, len(a) - 1, n2)
            a = np.interp(idx, np.arange(len(a)), a).astype(np.float32)
        secs = round(float(len(a)) / 16000.0, 2)
        be = str(backend or "auto").strip().lower()
        # короткий писк/клик — не речь, честная мета «пусто»
        if len(a) < int(16000 * 0.15):
            return dict(_NO_META, seconds=secs)
        # 1) быстрые уши
        if be in ("auto", "gigaam") and self._use_gigaam():
            try:
                return self._gigaam_meta(a)
            except Exception as e:                        # noqa: BLE001
                journal.log("уши", f"GigaAM не смогла ({str(e)[:120]}) "
                                   "— пробую whisper")
                self._gigaam = None
                if be == "gigaam":
                    return dict(_NO_META, seconds=secs)
        # 2) whisper (запасной; с подсказкой «Ной.» — иного не слышал)
        return self._whisper_meta(a, prompt=prompt)

    def transcribe_wav_meta(self, path: Path, prompt: str = "",
                            backend: str | None = None) -> dict:
        """WAV-файл → мета (кнопка «Говорить», диагностика)."""
        return self.transcribe_pcm_meta(self._wav_to_16k(Path(path)),
                                        rate=16000, prompt=prompt,
                                        backend=backend)

    # --------------------------------------------- старый API (только текст)
    def _emit(self, meta: dict, source: str) -> str:
        """Общий выход: валидатор + телеметрия. Пусто → причина в журнал."""
        text = str(meta.get("text") or "").strip()
        ok, reason, clean = validate_text(text, meta, min_chars=2)
        if ok:
            return clean
        journal.log("уши", f"{source}: отброшено ({reason}): "
                           f"«{text[:70]}» (nsp {meta.get('no_speech_prob')}, "
                           f"alp {meta.get('avg_logprob')}, "
                           f"{meta.get('seconds')} с, {meta.get('engine')})")
        return ""

    def _run(self, audio16k, use_vad: bool = False) -> str:
        """Легаси-вызов: распознать и вернуть только чистый текст."""
        meta = self._whisper_meta(audio16k)
        return self._emit(meta, "уши")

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
        """Распознать WAV-файл (кнопка «Говорить»): валидация внутри."""
        meta = self.transcribe_wav_meta(path)
        return self._emit(meta, "кнопка")

    def transcribe_pcm(self, pcm, rate: int = 16000) -> str:
        """Моно PCM (будилка, легаси): валидация внутри."""
        meta = self.transcribe_pcm_meta(pcm, rate=rate)
        return self._emit(meta, "будилка")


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
        self.mouth: PiperMouth | KokoroMouth | None = None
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
                    ram_gb=float(prof.get("ram_gb") or 0.0),
                    use_gigaam=bool(v.get("stt_gigaam", True)))
            if self.mouth is None:
                # v0.30.3 «Голос живой»: Kokoro-82M вместо Пайпера —
                # более естественный звук, не роботизированный. Если
                # tts_engine явно «piper» — остаёмся на Пайпере (запас).
                _eng = str(v.get("tts_engine", "auto") or "auto").strip().lower()
                if _eng in ("piper", "piper-only"):
                    self.mouth = PiperMouth(
                        voice=str(v.get("tts_voice", "dmitri")),
                        length_scale=float(v.get("piper_length_scale", 0.85)),
                        sentence_silence=float(v.get("piper_sentence_silence", 0.05)))
                else:
                    self.mouth = KokoroMouth(
                        voice=str(v.get("tts_voice", "sveta")),
                        length_scale=float(v.get("piper_length_scale", 0.85)),
                        sentence_silence=float(v.get("piper_sentence_silence", 0.05)))
            # докачка голоса в фоне — первая фраза не ждёт загрузки
            self.mouth.ensure_async()

    def status_line(self) -> str:
        parts = []
        if self.ears:
            if self.ears._use_gigaam():
                parts.append("уши: GigaAM (быстрые) + whisper запасной")
            else:
                parts.append("уши: " + ("готовы" if self.ears.ready
                                        else (f"нет ({self.ears.failed})" if self.ears.failed
                                              else "загрузятся при первом слушании")))
        if self.mouth:
            is_kokoro = isinstance(self.mouth, KokoroMouth)
            kokoro_names = {"sveta": "Света", "masha": "Маша", "dima": "Дима"}
            piper_names = {"dmitri": "Дмитрий", "irina": "Ирина",
                           "ruslan": "Руслан", "denis": "Денис"}
            if is_kokoro:
                vname = kokoro_names.get(self.mouth.voice, self.mouth.voice)
                eng_name = "Kokoro"
            else:
                vname = piper_names.get(self.mouth.voice, self.mouth.voice)
                eng_name = "Пайпер"
            parts.append("рот: " + (f"{eng_name} «{vname}» готов" if self.mouth.ready
                                    else (f"нет ({self.mouth.failed})" if self.mouth.failed
                                          else f"{eng_name} «{vname}» (докачается при старте)")))
        return " · ".join(parts) if parts else "движок не собран"


ENGINE = Engine()

"""Собственный голосовой движок Ной (v0.36.4) — уши и рот.

Зачем (история): сервер Voicebox (чужой бинарник) на видеокарте падал
при загрузке моделей, а Chatterbox в нашем процессе занимал ~10,5 ГБ из
11 ГБ видеопамяти. Поэтому голос живёт в двух лёгких локальных движках:

  • УШИ — GigaAM-v3 (Сбер, ONNX int8, MIT) — ОСНОВНЫЕ уши для русского:
    команда разбирается за 0,07–0,16 с против 2–3 с у whisper. Файлы
    (speech/gigaam/v3_ctc.int8.onnx + v3_vocab.txt, ~225 МБ) качаются
    САМИ при первой сборке движка (v0.36.4), с зеркалом hf-mirror.com.
    faster-whisper (CTranslate2, int8) — честный запасной: английский
    язык или пока файлы GigaAM не скачались. Всё на процессоре —
    видеопамять остаётся мозгу (бюджет хозяина: ≤5–6 ГБ на всё).
  • РОТ — Blue TTS v3 (BlueV3-onnx, ONNX Runtime, процессор, 44,1 кГц,
    99M параметров, MOS 4.43/5) — «студийное качество», 15 голосов.
    G2P — встроенный noah/g2p_ru.py + text_is_phonemes=True, поэтому
    polyg2p (которого нет на PyPI для Windows) не нужен.
    v0.36.4: Kokoro-82M удалён ИЗ ПРОЕКТА ПОЛНОСТЬЮ по требованию
    хозяина («Кокоро полностью убери, и оставь студио качество») —
    остался один рот, одна модель, один набор голосов.

v0.27.0 «Уши без галлюцинаций» (команда хозяина: «делай голос, и уши что
б были без галлюцинаций и всё было как у станций Алиса, Салют, Сири»):

  • ЕДИНЫЙ ВАЛИДАТОР ТЕКСТА validate_text() — прежде чем хоть слово
    уйдёт в мозг, оно проходит проверку: не выдумка ли распознавание из
    тишины («Продолжение следует», «Субтитры сделал…», «Подписывайтесь на
    канал»), не дребезг ли («Ной. Ной. Ной. …»), не латиница ли вместо
    русской речи, не «слишком много текста из короткого аудио» ли.
    Не прошло — в мозг не уходит, причина честно пишется в журнал.
  • МЕТА-РАСПОЗНАВАНИЕ transcribe_pcm_meta()/transcribe_wav_meta() —
    контракт noah/wake.py: текст + уверенность (no_speech_prob,
    avg_logprob). Раньше будилка звала метод, которого в репозитории
    не было (AttributeError → «распознавание недоступно» → глухие уши).
  • ТЕЛЕМЕТРИЯ: счётчик EARS_STATS (принято/отброшено и по каким
    причинам) — видно в check_voice.py и в журнале.

v0.30.8 «Говорит одним языком» (просьба хозяина: «голос чистый русский
или другой язык, который использует пользователь — это можно настроить
в Настройках, чтобы не было никаких смен языка»):

  • ЕДИНЫЙ ЯЗЫК voice.language (ru | en) из Настроек: уши слушают, рот
    говорит и валидатор проверяет — ВСЁ на одном языке, никаких
    автопереключений. GigaAM (русская модель) — только для ru.
  • ЛАТИНИЦА В РЕЧИ: слова вроде «Wi-Fi» и «Windows» читаются русскими
    буквами (noah/voice_human.py), иероглифы убираются.

Приватность: всё считается локально, ни байта звука и текста наружу.
Порядок pip-элиминации не нарушен: движок НИКОГДА не вызывает pip —
библиотеки (faster-whisper и колёса к нему) распаковывает скрипт
обновления из комплекта поставки.
"""
from __future__ import annotations

import logging
import re
import threading
import time
import uuid
import wave
from pathlib import Path

log = logging.getLogger("noah.voice_engine")

from noah import journal  # noqa: E402

# v0.33.0: опциональные voice-зависимости обёрнуты — без faster_whisper/numpy
# модуль НЕ должен ломать запуск (panel.py импортит voice_engine eagerly).
# При отсутствии — честное degradation, ENGINE=None, озвучка недоступна.
# Если PyAV (`av`) исключён из сборки ради исключения GPL FFmpeg/x264/x265,
# ставим минимальную заглушку только на время импорта faster_whisper: Ной
# всегда передаёт WhisperModel уже готовые numpy float32 массивы.
import importlib.util as _importlib_util
import sys as _sys
import types as _types

_av_stub_installed = False
if _importlib_util.find_spec("faster_whisper") is not None and _importlib_util.find_spec("av") is None and "av" not in _sys.modules:
    _av_stub = _types.ModuleType("av")
    _av_audio = _types.ModuleType("av.audio")
    _av_resampler = _types.ModuleType("av.audio.resampler")
    _av_fifo = _types.ModuleType("av.audio.fifo")
    _av_err = _types.ModuleType("av.error")

    class _AvInvalidDataError(Exception):
        pass

    def _av_unavailable(*_a, **_kw):
        raise RuntimeError("PyAV (av) не включён в сборку — передавайте PCM/WAV float32 массив.")

    _av_err.InvalidDataError = _AvInvalidDataError
    _av_audio.resampler = _av_resampler
    _av_audio.fifo = _av_fifo
    _av_stub.audio = _av_audio
    _av_stub.error = _av_err
    _av_stub.open = _av_unavailable
    _sys.modules["av"] = _av_stub
    _av_stub_installed = True

try:
    import faster_whisper
except Exception:  # noqa: BLE001 — опционально, не обязательное dep
    faster_whisper = None
    if _av_stub_installed:
        _sys.modules.pop("av", None)

try:
    import numpy as np
except Exception:  # noqa: BLE001
    np = None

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
                  min_chars: int = 2,
                  language: str = "ru") -> tuple:
    """ВОРОТА ПЕРЕД МОЗГОМ: (ok, причина, чистый текст).

    Всё, что не похоже на живую речь выбранного языка, отбрасывается
    ЧЕСТНО — с причиной в журнал, как у Алисы/Салют/Сири: лучше
    «не расслышал», чем выдуманный ответ из тишины.

    Проверки (по порядку):
      1. пусто / одна-две буквы               → «слишком коротко»
      2. выдумки тишины («Продолжение
         следует», «Субтитры сделал…»)         → «галлюцинация тишины»
      3. «[Музыка] (аплодисменты)» без слов    → «метка звука вместо речи»
      4. дребезг/эхо: «Ной. Ной. Ной.»         → «дребезг»
      5. не тот язык (v0.30.8: ru — без
         кириллицы, en — без латиницы)         → «не русская/английская речь»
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
    # v0.30.8: единый язык пользователя (Настройки → «Язык голоса» / ui.language):
    # ru — ждём кириллицу; uk/kk — кириллицу; en/de/fr/es — латиницу; иначе любую букву.
    try:
        from noah.i18n import normalize_lang as _norm_lang
        _lang = _norm_lang(language, default="ru")
    except Exception:
        _lang = "en" if str(language or "ru").strip().lower().startswith("en") else "ru"
    if _lang == "ru":
        if not cyr_re.findall(t):
            _ears_stat("не русская речь")
            return False, "не русская речь", ""
    elif _lang in ("uk", "kk"):
        if not re.search(r"[а-яёіїєґқғңұүһәө]", t.lower()):
            _ears_stat(f"не {_lang} речь")
            return False, f"не {_lang} речь", ""
    elif _lang in ("en", "de", "fr", "es"):
        if not re.search(r"[a-z]", t.lower()):
            _ears_stat("не латинская речь" if _lang != "en" else "не английская речь")
            return False, "не латинская речь" if _lang != "en" else "не английская речь", ""
    else:
        if not alpha_re.findall(t.lower()):
            _ears_stat("не распознано как речь")
            return False, "не распознано как речь", ""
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
        if (nsp > 0.85 and alp < -0.75) or alp < -1.55 or nsp > 0.95:
            _ears_stat("не похоже на речь (низкая уверенность)")
            return False, "не похоже на речь (низкая уверенность)", ""
    _ears_stat(None)
    return True, "", t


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


# ------------------------------------------------------------ число → слово
_NUM_WORDS_UNITS = {
    0: "ноль", 1: "один", 2: "два", 3: "три", 4: "четыре", 5: "пять",
    6: "шесть", 7: "семь", 8: "восемь", 9: "девять",
    10: "десять", 11: "одиннадцать", 12: "двенадцать", 13: "тринадцать",
    14: "четырнадцать", 15: "пятнадцать", 16: "шестнадцать",
    17: "семнадцать", 18: "восемнадцать", 19: "девятнадцать",
}
_NUM_WORDS_TENS = {
    20: "двадцать", 30: "тридцать", 40: "сорок", 50: "пятьдесят",
    60: "шестьдесят", 70: "семьдесят", 80: "восемьдесят", 90: "девяносто",
}
_NUM_WORDS_HUNDREDS = {
    1: "сто", 2: "двести", 3: "триста", 4: "четыреста",
    5: "пятьсот", 6: "шестьсот", 7: "семьсот", 8: "восемьсот",
    9: "девятьсот",
}

# Суффиксные единицы с родом и формами.
# «тысяча» — жёнский род: одна тысяча, две тысячи, пять тысяч.
# «миллион/миллиард/триллион» — мужской род: один миллион, два миллиона, пять миллионов.
# Формы: [1-form, 2-4 form, 5+ form]
_BIG_UNITS = [
    # (разряд, [1, 2-4, 5+], род: 'f'=ж / 'm'=м)
    (10**12, ("триллион", "триллиона", "триллионов"), "m"),
    (10**9,  ("миллиард", "миллиарда", "миллиардов"), "m"),
    (10**6,  ("миллион", "миллиона", "миллионов"), "m"),
    (10**3,  ("тысяча", "тысячи", "тысяч"), "f"),
]


def _num_word_small(n: int, gender: str = "m") -> str:
    """Число 0–999 → слово на русском. gender='f' для жёнского рода
    (согласование последней цифры: 1→одна, 2→две)."""
    if n < 20:
        w = _NUM_WORDS_UNITS.get(n, str(n))
        # 1/2 согласуются с родом единицы
        if n == 1 and gender == "f":
            return "одна"
        if n == 2 and gender == "f":
            return "две"
        return w
    if n < 100:
        tens = (n // 10) * 10
        ones = n % 10
        if tens in _NUM_WORDS_TENS:
            w = _NUM_WORDS_TENS[tens]
            if ones:
                w += " " + _num_word_small(ones, gender)
            return w
        return str(n)
    # 100–999
    hundreds = n // 100
    rest = n % 100
    hw = _NUM_WORDS_HUNDREDS.get(hundreds)
    if hw:
        if rest:
            return hw + " " + _num_word_small(rest, gender)
        return hw
    return str(n)


def _unit_form(n: int, forms: tuple[str, str, str]) -> str:
    """Форма единицы по числу: 11–19 → 5+, иначе по последней цифре (1 / 2–4 / 5+).

    «11 тысяч», «21 тысяча», «22 тысячи», «234 миллиона», «250 тысяч».
    """
    if 11 <= (n % 100) <= 19:
        return forms[2]
    last = n % 10
    if last == 1:
        return forms[0]
    if last in (2, 3, 4):
        return forms[1]
    return forms[2]


def _num_word(n: int) -> str:
    """Число → слово на русском (для чтения TTS). Без ограничений:
    единицы, десятки, сотни, тысячи, миллионы, миллиарды, триллионы.

    «2026» → «две тысячи двадцать шесть»
    «1 000 000» → «один миллион»
    «2 500 000» → «два миллиона пятьсот тысяч»
    «3 000 000 000» → «три миллиарда»
    """
    if n < 0:
        return str(n)
    if n < 1000:
        return _num_word_small(n)

    parts: list[str] = []
    for place, forms, gender in _BIG_UNITS:
        if n >= place:
            coeff = n // place
            n %= place
            if coeff == 0:
                continue
            # цифровая часть коэффициента с согласованием по роду
            coeff_word = _num_word_small(coeff, gender)
            unit = _unit_form(coeff, forms)
            parts.append(f"{coeff_word} {unit}")

    # Остаток (ниже тысяч)
    if n > 0:
        parts.append(_num_word_small(n))

    return " ".join(parts)


# ── Движок речи: ОДИН, студийное качество (v0.36.4) ──────────────────
# Хозяин: «Кокоро полностью убери, и оставь студийное качество». Поэтому
# в проекте остался ровно один рот — Blue TTS v3. Список TTS_ENGINES
# нужен только для честной проверки старого значения в config.json
# (там у хозяина могло сохраниться «kokoro»): неизвестное значение не
# ломает запуск, а даёт одну строку в журнал и Blue TTS.
TTS_ENGINES: tuple[str, ...] = ("bluetts",)
DEFAULT_BLUE_VOICE = "maya"

# v0.36.3/0.36.4: прогрев рта — ровно один поток на процесс. Ядро и панель
# зовут ENGINE.build() независимо, а build() зовёт mouth.ensure_async():
# без этого флага журнал забивался десятками строк «голос … готов», а
# процессор грелся на повторных докачках одного и того же.
_WARM_LOCK = threading.Lock()
_WARM_STARTED = threading.Event()


def voice_label(v: str) -> str:
    """Человекочитаемое имя голоса Blue TTS (статус, панель, журнал)."""
    m = BLUE_VOICES.get(str(v or "").strip().lower())
    return str(m["label"]) if m and m.get("label") else str(v or "")


# ── Blue TTS v3 (BlueV3-onnx): пути загрузки и параметры ───────────
# Репозиторий: https://huggingface.co/notmax123/BlueV3-onnx
# Bundle revision (sha256-pinned, see pins.json из addon-bluetts)
BLUE_REPO = "notmax123/BlueV3-onnx"
BLUE_REVISION = "39c4843019442bbf67e3980242549504b8583f2c"
BLUE_HF = f"https://huggingface.co/{BLUE_REPO}/resolve/{BLUE_REVISION}/"
BLUE_HF_MIRROR = f"https://hf-mirror.com/{BLUE_REPO}/resolve/{BLUE_REVISION}/"

# Файлы core-группы bundle (onnx + конфигурация). frontend/polyg2p_data
# НЕ качаем — G2P обходится через text_is_phonemes=True + noah/g2p_ru.py.
# (path, min_size_bytes) — dlman проверяет размер и усыновляет существующие.
BLUE_CORE_FILES: list[tuple[str, int]] = [
    ("onnx/duration_predictor_style.onnx", 1_000_000),
    ("onnx/text_encoder.onnx", 20_000_000),
    ("onnx/vector_estimator.onnx", 200_000_000),
    ("onnx/vocoder.onnx", 80_000_000),
    ("onnx/tts.json", 1000),
    ("onnx/vocab.json", 1000),
    ("onnx/stats.npz", 1000),
    ("onnx/uncond.npz", 10_000),
]

# Голоса Blue TTS v3: id → {label: человекочитаемое имя}
BLUE_VOICES: dict[str, dict[str, str]] = {
    "maya":    {"label": "Майя"},
    "noa":     {"label": "Ноа"},
    "lily":    {"label": "Лили"},
    "tamar":   {"label": "Тамар"},
    "shira":   {"label": "Шира"},
    "yael":    {"label": "Яэль"},
    "emma":    {"label": "Эмма"},
    "sara":    {"label": "Сара"},
    "adam":    {"label": "Адам"},
    "daniel":  {"label": "Дэниел"},
    "david":   {"label": "Дэвид"},
    "jonathan":{"label": "Джонатан"},
    "ethan":   {"label": "Итан"},
    "michael": {"label": "Михаэль"},
    "ariel":   {"label": "Ариэль"},
}


class BlueMouth:
    """Рот Ной: Blue TTS v3 (BlueV3-onnx, ONNX Runtime, процессор).

    v0.30.8 «Blue TTS»: второй движок озвучки с более естественным
    звуком. 99M параметров, 44.1 кГц, MOS 4.43/5. v0.36.4 — ЕДИНСТВЕННЫЙ
    рот Ной: Kokoro удалён из проекта полностью (требование хозяина).

    G2P: по умолчанию использует встроенный BlueV3-совместимый
    ``noah/g2p_ru.py`` (IPA → ``text_is_phonemes=True``); при наличии
    пакета ``polyg2p`` и словарей ``frontend/polyg2p_data`` автоматически
    переключается на ``polyg2p``. Совместимость vocab проверена по
    ``vocab.json`` BlueV3.

    Файлы качаются ОДИН раз: 4 ONNX-графы (~388 МБ) + tts.json +
    vocab.json + 15 voice JSON (~4.3 МБ).
    Синтез на ONNX Runtime — torch НЕ нужен.
    """

    # Blue TTS operating point (6 Euler steps — оптимально на CPU, CFG 4.0)
    _DEFAULT_STEPS = 6
    _DEFAULT_CFG = 4.0
    _DEFAULT_SILENCE = 0.12  # с естественной паузы между предложениями
    chunk_limit = 600

    def __init__(self, voice: str = "maya", length_scale: float = 1.0,
                 sentence_silence: float = 0.12, speed: float = 1.0,
                 device: str = "auto", language: str = "ru",
                 idle_unload_min: float = 0.0):
        self._voice = str(voice or "maya").strip().lower()
        if self._voice not in BLUE_VOICES:
            self._voice = "maya"
        ls = float(length_scale if length_scale is not None else 1.0)
        ss = float(sentence_silence if sentence_silence is not None else 0.12)
        spd = float(speed if speed is not None else 1.0)
        # Миграция прежнего замедленного дефолта (1.04 / 0.36 / 0.94)
        if ls == 1.04 and ss == 0.36 and spd == 0.94:
            ls, ss, spd = 1.0, 0.12, 1.0
        self._ls = max(0.5, min(1.5, ls))
        self._ss = max(0.0, min(1.2, ss))
        self._speed = max(0.6, min(1.6, spd))
        self._device = str(device or "auto").strip().lower()
        self._language = (str(language or "ru").strip().lower()[:2] or "ru")
        self._active_provider = "CPUExecutionProvider"
        self._lock = threading.Lock()
        self._timer_lock = threading.Lock()
        self._idle_unload_min = max(0.0, float(idle_unload_min or 0.0))
        self._idle_timer: threading.Timer | None = None
        self._failed: str | None = None
        self._warmed = False
        self._tts = None            # TextToSpeech (лениво)
        self._style = None          # Style голоса (лениво)
        self._loaded_voice: str | None = None
        self._g2p = None            # RuG2P / polyg2p (лениво)
        self._g2p_is_poly = False

    def _cancel_idle_timer(self) -> None:
        with self._timer_lock:
            t = self._idle_timer
            self._idle_timer = None
        if t is not None:
            try:
                t.cancel()
            except Exception:
                pass

    def _schedule_idle_unload(self) -> None:
        self._cancel_idle_timer()
        mins = float(getattr(self, "_idle_unload_min", 0.0) or 0.0)
        if mins <= 0.0:
            return
        delay = max(1.0, mins * 60.0)
        t = threading.Timer(delay, self.unload)
        t.daemon = True
        with self._timer_lock:
            self._idle_timer = t
        t.start()

    def set_idle_unload_min(self, minutes: float) -> None:
        """Обновить таймаут автовыгрузки Blue TTS по простою (0 = всегда тёплый)."""
        self._idle_unload_min = max(0.0, float(minutes or 0.0))
        if self._idle_unload_min <= 0.0:
            self._cancel_idle_timer()
        elif self._tts is not None:
            self._schedule_idle_unload()

    def unload(self) -> bool:
        """Выгрузить ONNX-сессии Blue TTS и освободить ОЗУ/VRAM."""
        self._cancel_idle_timer()
        with self._lock:
            was_loaded = any(x is not None for x in (self._tts, self._style, self._g2p))
            self._tts = None
            self._style = None
            self._loaded_voice = None
            self._g2p = None
            self._g2p_is_poly = False
        if not was_loaded:
            return False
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
        journal.log("bluetts", "сессии Blue TTS выгружены из памяти")
        return True

    # ------------------------------------------------------------- статус
    @property
    def voice(self) -> str:
        return self._voice

    @property
    def language(self) -> str:
        return self._language

    def set_language(self, language: str) -> None:
        """Сменить язык озвучки на лету (ru, en, de, fr, es и т.д.)."""
        code = str(language or "ru").strip().lower()[:2]
        if code:
            self._language = code

    @property
    def speed(self) -> float:
        return self._speed

    @property
    def device(self) -> str:
        return self._device

    def set_voice(self, voice: str) -> None:
        """Сменить голос на лету (панель, Настройки). Неизвестный — игнор."""
        v = str(voice or "").strip().lower()
        if v in BLUE_VOICES:
            self._voice = v

    def set_speed(self, speed: float) -> None:
        """Сменить скорость речи (0.6–1.6)."""
        self._speed = max(0.6, min(1.6, float(speed)))

    def set_device(self, device: str) -> bool:
        """Сменить устройство синтеза (auto | cpu | cuda | dml). True если изменилось."""
        d = str(device or "auto").strip().lower()
        if d not in ("auto", "cpu", "cuda", "dml"):
            d = "auto"
        with self._lock:
            if d == self._device:
                return False
            self._device = d
            self._tts = None
            self._style = None
            self._loaded_voice = None
            self._failed = None
            self._active_provider = "CPUExecutionProvider"
            return True

    def reload_async(self) -> None:
        """Фоновая пересборка ONNX-сессии после смены устройства."""
        if not self.ready:
            return

        def _job():
            with self._lock:
                try:
                    self._load_g2p()
                    self._load_tts()
                    self._load_style()
                except Exception as exc:                    # noqa: BLE001
                    self._failed = str(exc)[:200]
                    journal.log("bluetts", f"переключение устройства не удалось: {self._failed}")

        threading.Thread(target=_job, daemon=True, name="bluetts-reload").start()

    @property
    def ready(self) -> bool:
        try:
            return (self._onnx_dir() / "vector_estimator.onnx").is_file()
        except Exception:                                 # noqa: BLE001
            return False

    @property
    def failed(self) -> str | None:
        return self._failed

    # ------------------------------------------------------------- файлы
    def _root(self) -> Path:
        from noah.paths import speech_root
        return speech_root()

    def _blue_dir(self) -> Path:
        return self._root() / "bluev3"

    def _onnx_dir(self) -> Path:
        return self._blue_dir() / "onnx"

    def _voice_path(self, voice: str | None = None) -> Path:
        v = (voice or self._voice).lower()
        return self._blue_dir() / "voices" / f"{v}.json"

    # ---------------------------------------------------------- установка
    def _log_progress(self, tag: str):
        def _p(frac, note):
            journal.log(tag, f"{int(frac * 100)}%: {str(note)[:120]}")
        return _p

    def _ensure_bundle(self, dlman) -> None:
        """Скачать core-группу bundle (onnx + конфигурация)."""
        for rel, min_size in BLUE_CORE_FILES:
            dst = self._blue_dir() / rel
            if dst.is_file() and dst.stat().st_size >= min_size:
                continue
            dst.parent.mkdir(parents=True, exist_ok=True)
            try:
                dlman.download(f"bluev3.{rel}", BLUE_HF + rel, dst,
                               min_size=min_size,
                               progress=self._log_progress("bluetts"))
            except Exception as _hf:                      # noqa: BLE001
                journal.log("bluetts", f"huggingface недоступен "
                                      f"({str(_hf)[:90]}) — пробую зеркало")
                dlman.download(f"bluev3.{rel}.mirror", BLUE_HF_MIRROR + rel, dst,
                               min_size=min_size,
                               progress=self._log_progress("bluetts"))

    def _ensure_voice_json(self, dlman, voice: str) -> None:
        """Скачать JSON голоса (стиль-вектор)."""
        dst = self._voice_path(voice)
        if dst.is_file():
            return
        dst.parent.mkdir(parents=True, exist_ok=True)
        rel = f"voices/{voice}.json"
        try:
            dlman.download(f"bluev3.voice.{voice}", BLUE_HF + rel, dst,
                           min_size=10_000,
                           progress=self._log_progress("bluetts"))
        except Exception as _hf:                          # noqa: BLE001
            journal.log("bluetts", f"huggingface недоступен "
                                  f"({str(_hf)[:90]}) — пробую зеркало")
            dlman.download(f"bluev3.voice.{voice}.mirror",
                           BLUE_HF_MIRROR + rel, dst,
                           min_size=10_000,
                           progress=self._log_progress("bluetts"))

    def ensure(self, voice: str | None = None) -> None:
        """Проверить/докачать bundle и голос (блокирует, один раз)."""
        v = (voice or self._voice).lower()
        if v not in BLUE_VOICES:
            v = self._voice
        from noah import dlman
        try:
            self._ensure_bundle(dlman)
            try:
                if not self._voice_path(v).is_file():
                    self._ensure_voice_json(dlman, v)
            except Exception as _ve:                       # noqa: BLE001
                journal.log("bluetts", f"голос «{v}» недоступен "
                                      f"({str(_ve)[:100]}) — ищу готовый")
                for _k in BLUE_VOICES:
                    if self._voice_path(_k).is_file():
                        v = _k
                        self._voice = v
                        journal.log("bluetts", f"использую голос «{v}» из готовых")
                        break
                else:
                    self._failed = f"Нет ни одного голоса Blue TTS на диске: {str(_ve)[:120]}"
                    raise EngineError(self._failed)
        except EngineError:
            raise
        except Exception as _ke:                          # noqa: BLE001
            self._failed = f"Blue TTS недоступен: {str(_ke)[:150]}"
            raise EngineError(self._failed)
        if not (self._onnx_dir() / "vector_estimator.onnx").is_file():
            self._failed = "Blue TTS-модель не скачалась — подробности в журнале"
            raise EngineError(self._failed)
        try:
            from noah.modelstore import sync_models_to_knowledge
            sync_models_to_knowledge(event="voice_tts", extra=v)
        except Exception:
            pass

    def ensure_async(self, all_voices: bool = True) -> None:
        """Фоновая докачка при старте — первая фраза не ждёт загрузки.

        v0.36.4: один прогрев на процесс (как было у Kokoro до удаления):
        повторные вызовы из ядра и панели ничего не запускают.
        """
        if self.ready and not all_voices and getattr(self, "_tts", object()) is not None:
            self._warmed = True
            return
        if not _WARM_STARTED.is_set():
            with _WARM_LOCK:
                if not _WARM_STARTED.is_set():
                    _WARM_STARTED.set()
                else:
                    return
        else:
            return

        def _job():
            try:
                self.ensure()
                self._warmed = True
                # Тихий предпрогрев ONNX-сессий (GPU / CPU int8) в фоне до первой фразы
                if getattr(self, "ready", False) and hasattr(self, "_load_tts"):
                    with self._lock:
                        try:
                            self._load_g2p()
                            self._load_tts()
                            self._load_style()
                        except Exception:
                            pass
                prov = getattr(self, "_active_provider", "CPUExecutionProvider")
                dev_note = "GPU " + prov if prov in ("CUDAExecutionProvider", "DmlExecutionProvider") else "процессор, int8"
                journal.log("bluetts", f"голос «{self._voice}» готов "
                                      f"(Blue TTS v3, ONNX, {dev_note})")
            except Exception as e:                        # noqa: BLE001
                self._failed = str(e)[:200]
                journal.log("bluetts", f"не готов (не критично): {self._failed}")
            if all_voices and not (
                os.environ.get("PYTEST_CURRENT_TEST")
                or os.environ.get("NOAH_SKIP_AUTO_DOWNLOAD")
            ):
                from noah import dlman as _dl
                for v in BLUE_VOICES:
                    if v == self._voice:
                        continue
                    try:
                        if not self._voice_path(v).is_file():
                            self._ensure_voice_json(_dl, v)
                        journal.log("bluetts", f"голос «{v}» готов")
                    except Exception as _ve:               # noqa: BLE001
                        journal.log("bluetts", f"голос «{v}» недоступен: "
                                              f"{str(_ve)[:100]}")

        threading.Thread(target=_job, daemon=True, name="bluetts-warm").start()

    # ---------------------------------------------------------- G2P
    def _find_polyg2p_data(self) -> Path | None:
        env = os.environ.get("POLYG2P_DATA", "").strip()
        if env and Path(env).is_dir():
            return Path(env)
        for cand in (
            self._blue_dir() / "frontend" / "polyg2p_data",
            self._root() / "frontend" / "polyg2p_data",
            self._root() / "polyg2p_data",
        ):
            if cand.is_dir() and (cand / "ru_accents.lex").is_file():
                return cand
        return None

    def _load_g2p(self):
        """Загрузить G2P: polyg2p с русским словарём (если установлен и есть
        polyg2p_data), иначе встроенный BlueV3-совместимый RuG2P (noah/g2p_ru.py).
        """
        if self._g2p is not None:
            return
        vp = self._onnx_dir() / "vocab.json"
        vocab_arg = str(vp) if vp.is_file() else None
        # Если установлен polyg2p И скачана папка словарей (ru_accents.lex) — приоритет ему
        poly_data = self._find_polyg2p_data()
        if poly_data is not None:
            try:
                from polyg2p import Phonemizer  # type: ignore
                _p = Phonemizer(data_dir=str(poly_data))
                self._g2p = lambda t, _ph=_p: (_ph.phonemize(str(t or "").replace("+", ""), "ru"), set())
                self._g2p_is_poly = True
                journal.log("bluetts", f"G2P: polyg2p + словари ({poly_data})")
                return
            except Exception as _pe:
                journal.log("bluetts", f"polyg2p недоступен ({str(_pe)[:80]}) — использую встроенный RuG2P")
        try:
            from noah.g2p_ru import RuG2P
            self._g2p = RuG2P(vocab_arg)
            self._g2p_is_poly = False
        except ImportError as _ie:
            self._failed = f"G2P модуль не найден: {str(_ie)[:80]}"
            raise EngineError(self._failed)

    # ---------------------------------------------------------- загрузка модели
    def _load_tts(self):
        """Загрузить TextToSpeech (ONNX sessions, лениво, один раз).

        v0.30.8: конструируем TextToSpeech ручками — PyPI blue_onnx 0.2.4
        ищет duration_predictor.onnx, а bundle shipит duration_predictor_style.onnx.
        Также передаём g2p=None — G2P обходится через text_is_phonemes=True.
        """
        if self._tts is not None:
            return
        od = self._onnx_dir()
        if not od.is_dir():
            self._failed = "Blue TTS onnx-папка не скачана"
            raise EngineError(self._failed)
        try:
            import onnxruntime as ort
        except ImportError as _ie:
            self._failed = f"onnxruntime не установлен: {str(_ie)[:80]}"
            raise EngineError(self._failed)
        try:
            import blue_onnx as blt
        except ImportError:
            from noah import _blue_shim as blt
            journal.log("bluetts", "ONNX-тракт: встроенный адаптер")
        try:
            from noah._blue_shim import select_ort_providers, resolve_vector_estimator_path
            providers = select_ort_providers(self._device)
        except Exception:
            providers = ["CPUExecutionProvider"]
            resolve_vector_estimator_path = None

        def _build_sessions(provs: list[str]):
            opts = ort.SessionOptions()
            opts.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
            opts.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
            try:
                opts.log_severity_level = 3
            except Exception:
                pass
            for _k in ("session.intra_op.allow_spinning", "session.inter_op.allow_spinning"):
                try:
                    opts.add_session_config_entry(_k, "0")
                except Exception:
                    pass
            n_threads = int(__import__("os").environ.get(
                "ORT_NUM_THREADS", min(4, max(2, (__import__("os").cpu_count() or 4) // 2))))
            opts.intra_op_num_threads = n_threads
            opts.inter_op_num_threads = 1
            if "DmlExecutionProvider" in provs:
                try:
                    opts.enable_mem_pattern = False
                except Exception:
                    pass
            dp_path = od / "duration_predictor_style.onnx"
            if not dp_path.is_file():
                dp_path = od / "duration_predictor.onnx"
            dp_ort = blt.load_onnx(str(dp_path), opts, provs)
            text_enc_ort = blt.load_onnx(str(od / "text_encoder.onnx"), opts, provs)
            if resolve_vector_estimator_path is not None:
                ve_path = resolve_vector_estimator_path(od, providers=provs)
            elif hasattr(blt, "resolve_vector_estimator_path"):
                ve_path = blt.resolve_vector_estimator_path(od)
            else:
                ve_path = od / "vector_estimator.onnx"
            vector_est_ort = blt.load_onnx(str(ve_path), opts, provs)
            vocoder_ort = blt.load_onnx(str(od / "vocoder.onnx"), opts, provs)
            return dp_ort, text_enc_ort, vector_est_ort, vocoder_ort, ve_path

        try:
            try:
                dp_ort, text_enc_ort, vector_est_ort, vocoder_ort, ve_path = _build_sessions(providers)
            except Exception as _gpu_err:
                if providers != ["CPUExecutionProvider"]:
                    journal.log("bluetts", f"GPU ONNX ({providers[0]}) недоступен ({str(_gpu_err)[:90]}) — переход на CPU int8")
                    providers = ["CPUExecutionProvider"]
                    dp_ort, text_enc_ort, vector_est_ort, vocoder_ort, ve_path = _build_sessions(providers)
                else:
                    raise
            used_prov = "CPUExecutionProvider"
            try:
                used = vector_est_ort.get_providers()
                if used:
                    used_prov = used[0]
            except Exception:
                used_prov = providers[0]
            self._active_provider = used_prov
            if used_prov in ("CUDAExecutionProvider", "DmlExecutionProvider"):
                journal.log("bluetts", f"ускорение речи на GPU ({used_prov})")
            elif Path(ve_path).name == "vector_estimator.int8.onnx":
                journal.log("bluetts", "использую ускоренный CPU int8 vector_estimator")
            cfgs = blt.load_cfgs(str(od))
            text_processor = blt.UnicodeProcessor(str(od / "vocab.json"))
            self._tts = blt.TextToSpeech(
                cfgs, text_processor, dp_ort, text_enc_ort,
                vector_est_ort, vocoder_ort, g2p=None)
        except EngineError:
            raise
        except Exception as _le:
            journal.error("bluetts", "ошибка загрузки Blue TTS", exc=_le)
            self._failed = f"Загрузка Blue TTS модели: {str(_le)[:150]}"
            raise EngineError(self._failed)

    def _load_style(self, voice: str | None = None):
        """Загрузить стиль-вектор голоса (лениво; при смене голоса обновляет стиль)."""
        target = str(voice or self._voice).strip().lower()
        if target not in BLUE_VOICES:
            target = self._voice
        if self._style is not None and self._loaded_voice == target:
            return
        vp = self._voice_path(target)
        if not vp.is_file():
            self._failed = f"Голос «{target}» не скачан"
            raise EngineError(self._failed)
        try:
            try:
                import blue_onnx as blt
            except ImportError:
                from noah import _blue_shim as blt
            self._style = blt.load_voice_style([str(vp)])
            self._loaded_voice = target
        except Exception as _se:
            self._failed = f"Загрузка голоса Blue TTS: {str(_se)[:120]}"
            raise EngineError(self._failed)

    # ------------------------------------------------------------ предобработка
    def _prepare_text(self, text: str) -> str:
        """Подготовить текст для синтеза: маркеры эмоций, транслитерация
        латиницы, живая пунктуация, числа и ударения.
        """
        raw = str(text or "")
        try:
            from noah.voice_director import strip_voice_markers
            raw = strip_voice_markers(raw)
        except Exception:
            pass
        try:
            from noah.voice import clean_for_speech as _clean_tts_text
        except Exception:
            _clean_tts_text = None
        if _clean_tts_text:
            t = _clean_tts_text(raw)
        else:
            t = raw
            t = re.sub(r"[*_`#>~\[\]]+", " ", t)
            t = re.sub(r"\s{2,}", " ", t).strip()
        if not t:
            return t
        # Для русского — транслитерация латиницы, живая пунктуация, числа и ударения
        lang = getattr(self, "_language", "ru") or "ru"
        if lang in ("ru", "uk", "kk"):
            try:
                from noah.voice_human import ensure_one_language, humanize_punctuation
                t = ensure_one_language(t, lang)
                t = humanize_punctuation(t)
            except Exception:
                pass
            # Время вроде 15:30 читаем через паузу («пятнадцать тридцать»)
            t = re.sub(r'\b(\d{1,2}):(\d{2})\b', r'\1 \2', t)
            # Раскрываем числа (полные тысячи/миллионы)
            t = re.sub(r'\b(\d+)\b', lambda m: _num_word(int(m.group(1))), t)
            # Омографы: добавляем ударение
            try:
                from noah.accents import apply_accents
                t = apply_accents(t)
            except Exception:
                pass
        else:
            t = re.sub(r"[«»„“”\"]", " ", t)
            t = re.sub(r"\s{2,}", " ", t).strip()
        return t

    # ------------------------------------------------------------ синтез
    @staticmethod
    def _split_prosody_segments(raw_text: str, base_silence: float) -> list[tuple[str, float]]:
        """Разбить текст на цельные предложения/абзацы без рваных пауз внутри фраз."""
        text = str(raw_text or "").strip()
        if not text:
            return []
        try:
            from noah.voice_director import strip_voice_markers
            text = strip_voice_markers(text)
        except Exception:
            pass

        sent_sil = max(0.0, min(0.6, float(base_silence)))
        para_sil = min(0.24, sent_sil * 1.5) if sent_sil > 0 else 0.0

        text = re.sub(r"```[\s\S]*?(?:```|$)", " ", text)
        paragraphs = [p.strip() for p in re.split(r"\n+", text) if p.strip()]
        if not paragraphs:
            return []

        segments: list[tuple[str, float]] = []
        for p_idx, para in enumerate(paragraphs):
            is_last_para = (p_idx == len(paragraphs) - 1)
            raw_sents = [x.strip() for x in re.split(r"(?<=[.!?…])\s+", para) if x.strip()]
            sents: list[str] = []
            for rs in raw_sents:
                if sents and len(sents[-1]) < 8:
                    sents[-1] = f"{sents[-1]} {rs}".strip()
                else:
                    sents.append(rs)
            sents = sents or [para]
            for s_idx, sent in enumerate(sents):
                s = sent.strip()
                if not s:
                    continue
                is_last_sent = (s_idx == len(sents) - 1)
                after_sent = 0.0 if (is_last_para and is_last_sent) else (
                    para_sil if is_last_sent else sent_sil
                )
                segments.append((s, after_sent))

        if segments:
            last_txt, _ = segments[-1]
            segments[-1] = (last_txt, 0.0)
        return segments

    @staticmethod
    def _trim_edge_silence(arr, sr: int, pad_ms: float = 18.0, thresh: float = 0.008):
        """Убрать лишние хвостовые паузы вокодера, чтобы паузы между фразами не удваивались."""
        import numpy as _np
        if arr.size == 0:
            return arr
        active = _np.flatnonzero(_np.abs(arr) > thresh)
        if active.size == 0:
            return arr
        pad = max(0, int(round(sr * pad_ms / 1000.0)))
        lo = max(0, int(active[0]) - pad)
        hi = min(arr.size, int(active[-1]) + 1 + pad)
        return arr[lo:hi]

    def speak_wav(
        self,
        text: str,
        voice_name: str | None = None,
        *,
        speed_mul: float = 1.0,
        cfg_scale: float | None = None,
        silence_duration: float | None = None,
    ) -> Path:
        """Синтезировать WAV (44100 Гц моно). Блокирующий, из потока Speaker.

        Текст → просодические сегменты → предобработка → IPA (g2p_ru) →
        Blue TTS synthesize (text_is_phonemes=True) → аудио float32 → WAV.
        """
        raw_input = str(text or "").strip()
        if not raw_input:
            raise EngineError("Пустой текст — озвучивать нечего.")
        base_sil = self._ss if silence_duration is None else max(0.0, min(1.2, float(silence_duration)))
        raw_segments = self._split_prosody_segments(raw_input, base_sil)
        prepared_segments: list[tuple[str, float]] = []
        for seg_raw, seg_pause in raw_segments:
            prep = self._prepare_text(seg_raw)
            if prep:
                prepared_segments.append((prep, seg_pause))
        if not prepared_segments:
            single = self._prepare_text(raw_input)
            if not single:
                raise EngineError("Пустой текст — озвучивать нечего.")
            prepared_segments = [(single, 0.0)]
        else:
            last_p, _ = prepared_segments[-1]
            prepared_segments[-1] = (last_p, 0.0)

        v = str(voice_name or "").strip().lower()
        if v not in BLUE_VOICES:
            v = self._voice
        self._cancel_idle_timer()
        try:
            with self._lock:
                try:
                    self.ensure(v)
                except EngineError:
                    dv = "maya"
                    if (dv != v and self._voice_path(dv).is_file()):
                        v = dv
                        self._voice = dv
                        journal.log("bluetts", "перехожу на голос «maya»")
                    else:
                        raise
                try:
                    self._load_g2p()
                    self._load_tts()
                    self._load_style(v)
                except EngineError:
                    raise

                # Blue TTS synthesize с text_is_phonemes=True
                try:
                    _smul = max(0.75, min(1.35, float(speed_mul or 1.0)))
                except (TypeError, ValueError):
                    _smul = 1.0
                _tts_cfgs = getattr(self._tts, "cfgs", None)
                _rel = (_tts_cfgs.get("blue_release") or {}) if isinstance(_tts_cfgs, dict) else {}
                _inf = (_rel.get("inference") or {}) if isinstance(_tts_cfgs, dict) else {}
                _has_ru = bool(_rel) or (isinstance(_tts_cfgs, dict) and bool(_tts_cfgs.get("lang_tags")))
                if not _has_ru and hasattr(self._style, "speed_scale") and isinstance(self._style.speed_scale, list):
                    _has_ru = any(isinstance(s, dict) and "ru" in s for s in self._style.speed_scale)
                speed = float(max(0.5, min(2.0, (self._speed / self._ls) * _smul)))
                _env_steps = int(os.environ.get("NOAH_BLUE_STEPS") or 0)
                _cfg_steps = int(_inf.get("steps", self._DEFAULT_STEPS)) if isinstance(_inf, dict) else self._DEFAULT_STEPS
                _steps = _env_steps if _env_steps > 0 else min(self._DEFAULT_STEPS, max(1, _cfg_steps))
                _default_cfg = float(_inf.get("cfg_scale", self._DEFAULT_CFG)) if isinstance(_inf, dict) else self._DEFAULT_CFG
                _cfg = _default_cfg if cfg_scale is None else max(2.0, min(6.0, float(cfg_scale)))
                _sil = base_sil if len(prepared_segments) == 1 else 0.0
                t0 = time.time()
                _req_lang = getattr(self, "_language", "ru") or "ru"
                _lang_arg = _req_lang if (_has_ru and _req_lang in ("ru", "en", "es", "de", "fr", "pt")) else ("ru" if _has_ru else "en")
                _voice_seed = 20260404 + sum(ord(ch) for ch in v) * 97

                import numpy as _np
                chunks_audio: list = []
                sr_final = int(getattr(self._tts, "sample_rate", 44100))
                for idx, (seg_txt, seg_pause) in enumerate(prepared_segments):
                    has_cyr = bool(re.search(r"[А-Яа-яЁё]", seg_txt))
                    if _lang_arg in ("ru", "uk", "kk") or has_cyr:
                        ipa, oov = self._g2p(seg_txt)
                        if oov:
                            journal.log("bluetts", f"неизвестные символы в тексте: {sorted(oov)[:20]}")
                        if not ipa:
                            continue
                        tts_input = ipa
                        use_phonemes = True
                    else:
                        tts_input = seg_txt
                        use_phonemes = False
                    try:
                        seg_wav, sr = self._tts(
                            tts_input, lang=_lang_arg, style=self._style,
                            total_step=max(1, _steps),
                            speed=speed, cfg_scale=_cfg,
                            silence_duration=_sil if len(prepared_segments) == 1 else 0.0,
                            text_is_phonemes=use_phonemes,
                            seed=_voice_seed)
                    except TypeError:
                        seg_wav, sr = self._tts(
                            tts_input, lang=_lang_arg, style=self._style,
                            total_step=max(1, _steps),
                            speed=speed, cfg_scale=_cfg,
                            silence_duration=_sil if len(prepared_segments) == 1 else 0.0,
                            text_is_phonemes=use_phonemes)
                    seg_arr = _np.asarray(seg_wav, dtype=_np.float32)
                    if seg_arr.ndim == 2:
                        seg_arr = seg_arr[0]
                    seg_arr = seg_arr.reshape(-1)
                    if seg_arr.size == 0 or not _np.isfinite(seg_arr).all():
                        continue
                    try:
                        _sr_ok = isinstance(sr, (int, float)) and _np.ndim(sr) == 0 and int(sr) >= 8000
                    except Exception:
                        _sr_ok = False
                    if _sr_ok:
                        sr_final = int(sr)
                    seg_arr = self._trim_edge_silence(seg_arr, sr_final)
                    # Плавный 4 мс fade-in / fade-out на стыках, чтобы паузы звучали чисто без щелчков
                    if len(prepared_segments) > 1 and seg_arr.size > 0:
                        fade_n = min(int(sr_final * 0.004), seg_arr.size // 4)
                        if fade_n > 1:
                            ramp = _np.linspace(0.0, 1.0, fade_n, dtype=_np.float32)
                            seg_arr = seg_arr.copy()
                            seg_arr[:fade_n] *= ramp
                            seg_arr[-fade_n:] *= ramp[::-1]
                    chunks_audio.append(seg_arr)
                    if seg_pause > 0.0 and idx < len(prepared_segments) - 1:
                        chunks_audio.append(_np.zeros(int(round(sr_final * seg_pause)), dtype=_np.float32))

                if not chunks_audio:
                    # Если весь текст состоял только из знаков/эмодзи без фонем,
                    # возвращаем короткую тишину вместо аварийного исключения.
                    audio = _np.zeros(max(1, int(round(sr_final * 0.05))), dtype=_np.float32)
                else:
                    audio = _np.concatenate(chunks_audio) if len(chunks_audio) > 1 else chunks_audio[0]
                sr = sr_final
                if audio.size == 0 or not _np.isfinite(audio).all():
                    journal.error("bluetts", f"некорректный аудиосигнал при синтезе (len={audio.size}, finite={bool(_np.isfinite(audio).all())})")
                    raise EngineError("Синтез Blue TTS вернул некорректный сигнал (NaN/Inf)")
                # peak limit до 0.95 (как в addon engine.py)
                peak = float(_np.max(_np.abs(audio)))
                if peak > 0.95:
                    audio = (audio * (0.95 / peak)).astype(_np.float32)
                out = (self._root() / f"noah_bluetts_{uuid.uuid4().hex[:10]}.wav")
                import wave as _wave
                with _wave.open(str(out), "wb") as w:
                    w.setnchannels(1)
                    w.setsampwidth(2)
                    w.setframerate(int(sr))
                    w.writeframes(_np.clip(audio * 32767.0, -32768.0, 32767.0).astype(_np.int16).tobytes())
                dt = time.time() - t0
                secs = len(audio) / float(sr)
                log.info("bluetts: %.1f с аудио за %.1f с (голос %s, скорость %.2f, сегм=%d)",
                         secs, dt, v, speed, len(prepared_segments))
                return out
        finally:
            self._schedule_idle_unload()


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

# Быстрые уши GigaAM-v3 (Сбер) — ОСНОВНЫЕ уши Ной (v0.36.4).
# Файлы в speech/gigaam/, качаются сами при первом слушании
# (LocalEars._ensure_gigaam), зеркало — hf-mirror.com. Модель MIT,
# ONNX-конверсия MIT (istupakov). Whisper остаётся честным запасным:
# GigaAM понимает только русский, и если её файлов нет — Ной слушает
# whisper, а не молчит (причина пишется в журнал).
GIGAAM_REPO = "istupakov/gigaam-v3-onnx"
GIGAAM_HF = f"https://huggingface.co/{GIGAAM_REPO}/resolve/main/"
GIGAAM_HF_MIRROR = f"https://hf-mirror.com/{GIGAAM_REPO}/resolve/main/"
GIGAAM_DIR_NAME = "gigaam"
GIGAAM_MODEL = "v3_ctc.int8.onnx"
GIGAAM_VOCAB = "v3_vocab.txt"
# v0.36.4: сколько скачивать и с каким минимумом считать файл целым.
GIGAAM_FILES: list[tuple[str, int]] = [
    (GIGAAM_VOCAB, 100),                       # 198 байт — словарь CTC
    (GIGAAM_MODEL, 200 * 1024 * 1024),         # 225 МБ — сама сеть (int8)
]
GIGAAM_TOTAL_MB = 225

_NO_META = {"text": "", "no_speech_prob": 1.0, "avg_logprob": -9.0,
            "seconds": 0.0, "engine": "none"}

# v0.36.4: прогрев ушей GigaAM — один поток на процесс (скачивание 225 МБ
# не должно ни дублироваться, ни задерживать первый ответ).
_GIGAAM_WARM_LOCK = threading.Lock()
_GIGAAM_WARM_STARTED = threading.Event()


def _bg_start_gigaam_warm(ears: "LocalEars | None" = None) -> bool:
    """Докачать уши GigaAM в фоне (один раз за процесс). True — поток пошёл."""
    if os.environ.get("NOAH_SKIP_AUTO_DOWNLOAD") or os.environ.get("PYTEST_CURRENT_TEST"):
        return False
    if _GIGAAM_WARM_STARTED.is_set():
        return False
    with _GIGAAM_WARM_LOCK:
        if _GIGAAM_WARM_STARTED.is_set():
            return False
        _GIGAAM_WARM_STARTED.set()

    target = ears

    def _job() -> None:
        try:
            e = target
            if e is None:
                return
            ok = e._ensure_gigaam()
            if ok:
                # сразу загрузить сеть в память: первая фраза не ждёт 1–2 с
                g = e._gigaam_obj()
                if g is not None:
                    journal.log("уши", "GigaAM загружена в память — "
                                       "слушаю на быстрых ушах")
        except Exception as exc:                          # noqa: BLE001
            journal.log("уши", f"прогрев GigaAM не удался: {str(exc)[:140]}")

    threading.Thread(target=_job, daemon=True, name="gigaam-warm").start()
    return True


class LocalEars:
    """Распознавание речи: GigaAM-v3 (быстро) + faster-whisper (запасной).

    v0.27.0 — контракт noah/wake.py: у ушей есть transcribe_pcm_meta()
    и transcribe_wav_meta() → {text, no_speech_prob, avg_logprob, seconds,
    engine}. Раньше будилка звала transcribe_pcm_meta, которого в
    репозитории не было — уши молчали целиком (AttributeError гасился
    как «распознавание недоступно»). Порядок выбора:
      • GigaAM-v3 CTC int8 (ONNX Runtime, процессор, 0,07–0,16 с) —
        ОСНОВНЫЕ уши для русского; файлы качаются сами (v0.36.4);
      • faster-whisper-small int8 (процессор, 1–3 с) — честный запасной
        (английский язык или пока GigaAM не скачалась).
    Всё на процессоре: видеопамять остаётся мозгу.
    """

    def __init__(self, model: str = "auto", device: str = "auto",
                 ram_gb: float = 0.0, use_gigaam: bool = True,
                 language: str = "ru"):
        self._lock = threading.Lock()
        self._model_name = model
        self._device = device
        self._ram_gb = float(ram_gb or 0.0)
        # v0.30.8 / Stage 1.7: единый язык ушей (ru | en | de | fr | es | uk | kk)
        try:
            from noah.i18n import normalize_lang as _norm_lang
            self._lang = _norm_lang(language, default="ru")
        except Exception:
            self._lang = "en" if str(language or "ru").strip().lower().startswith("en") else "ru"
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

    @property
    def device(self) -> str:
        return self._device

    def set_language(self, language: str) -> None:
        """Сменить язык ушей на лету (панель → Настройки). ru | en | ..."""
        try:
            from noah.i18n import normalize_lang as _norm_lang
            self._lang = _norm_lang(language, default="ru")
        except Exception:
            self._lang = "en" if str(language or "ru").strip().lower().startswith("en") else "ru"

    def set_device(self, device: str) -> bool:
        """Сменить устройство ушей (auto | cpu | cuda | dml). True если изменилось."""
        d = str(device or "auto").strip().lower()
        if d not in ("auto", "cpu", "cuda", "dml"):
            d = "auto"
        with self._lock:
            if d == self._device:
                return False
            self._device = d
            self._m = None
            self._ready = False
            self._failed = None
            self._gigaam = None
            self._gigaam_failed = None
            return True

    def set_options(self, *, model: str | None = None,
                    use_gigaam: bool | None = None) -> bool:
        """Обновить модель Whisper / флаг GigaAM на лету. True если изменилось."""
        changed = False
        with self._lock:
            if model is not None:
                m = str(model or "auto").strip().lower() or "auto"
                if m != str(self._model_name or "auto").strip().lower():
                    self._model_name = m
                    self._m = None
                    self._ready = False
                    self._failed = None
                    changed = True
            if use_gigaam is not None:
                ug = bool(use_gigaam)
                if ug != self._use_gigaam_enabled:
                    self._use_gigaam_enabled = ug
                    if not ug:
                        self._gigaam = None
                    changed = True
        return changed

    def resolve(self) -> tuple[str, str]:
        """(модель, устройство): small при ≥8 ГБ ОЗУ; при auto берёт CUDA если доступна."""
        model = str(self._model_name or "auto").strip().lower()
        device = str(self._device or "auto").strip().lower()
        if device == "auto":
            has_cuda = False
            try:
                import ctranslate2
                has_cuda = int(ctranslate2.get_cuda_device_count() or 0) > 0
            except Exception:
                has_cuda = False
            device = "cuda" if has_cuda else "cpu"
        elif device not in ("cpu", "cuda"):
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
        """Быстрые уши включены и возможны? (звал wake.py — теперь есть)

        v0.36.4: GigaAM — ОСНОВНЫЕ уши. Раньше здесь стояло только
        `gigaam_present()`, а скачивать модель было некому: файлов нет —
        и Ной всю жизнь слушал медленный whisper, хотя галочка
        «Быстрые уши GigaAM» в настройках стояла. Теперь модель
        докачивается сама (см. _ensure_gigaam), а решение принимается
        по факту: файлы на диске или уже загруженная сеть.
        """
        if not self._use_gigaam_enabled:
            return False
        # v0.30.8: GigaAM понимает только русский — при языке ушей «en»
        # работаем на whisper с явным языком
        if self._lang != "ru":
            return False
        if self._gigaam is not None:
            return True
        if self._gigaam_failed:
            return False
        return self.gigaam_present()

    def _ensure_gigaam(self) -> bool:
        """Скачать файлы GigaAM один раз (с зеркалом). True — файлы на диске.

        v0.36.4: раньше эти файлы не качал НИКТО — ни панель, ни скрипт
        обновления, ни сам Ной. Отсюда и «GigaAM как будто нет»: уши
        всегда падали на whisper. Качаем тем же dlman (атомарно,
        с прогрессом в журнал), сначала huggingface.co, затем зеркало.
        """
        if self.gigaam_present():
            return True
        if os.environ.get("NOAH_SKIP_AUTO_DOWNLOAD") or os.environ.get("PYTEST_CURRENT_TEST"):
            return False
        from noah import dlman
        d = self._gigaam_dir()
        d.mkdir(parents=True, exist_ok=True)
        journal.log("уши", f"качаю уши GigaAM-v3 (Сбер, ~{GIGAAM_TOTAL_MB} МБ, "
                           "один раз) — потом распознавание в 16–30 раз "
                           "быстрее whisper…")
        last_err = ""
        for base, suffix in ((GIGAAM_HF, ""), (GIGAAM_HF_MIRROR, ".mirror")):
            try:
                for fname, min_size in GIGAAM_FILES:
                    dst = d / fname
                    if dst.is_file() and dst.stat().st_size >= min_size:
                        continue
                    dlman.download(f"stt.gigaam.{fname}{suffix}",
                                   base + fname, dst, min_size=min_size,
                                   progress=self._log_progress("уши"))
                if self.gigaam_present():
                    journal.log("уши", "уши GigaAM-v3 готовы: распознавание "
                                       "0.07–0.16 с на процессоре")
                    try:
                        from noah.modelstore import sync_models_to_knowledge
                        sync_models_to_knowledge(event="voice_stt", extra="gigaam-v3")
                    except Exception:
                        pass
                    return True
            except Exception as e:                        # noqa: BLE001
                last_err = f"{type(e).__name__}: {e}"
                if base == GIGAAM_HF:
                    journal.log("уши", "huggingface недоступен "
                                       f"({str(e)[:90]}) — пробую зеркало")
        self._gigaam_failed = (f"GigaAM не скачалась ({last_err[:140]}) — "
                               "слушаю whisper, пока файлы не появятся")
        journal.log("уши", self._gigaam_failed)
        return False

    def _gigaam_obj(self):
        """GigaAMEars лениво; нет модели/библиотеки — None и честная причина."""
        if self._gigaam is not None:
            return self._gigaam
        # v0.36.4: если файлов нет — сначала докачать их (один раз)
        if not self.gigaam_present() and not self._ensure_gigaam():
            return None
        try:
            from noah.stt_gigaam import GigaAMEars
            g = GigaAMEars(self._gigaam_dir(),
                           threads=max(4, (_cpu_count() or 4) - 2),
                           device=self._device)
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
                try:
                    from noah.modelstore import sync_models_to_knowledge
                    sync_models_to_knowledge(event="voice_stt", extra=f"whisper-{model}")
                except Exception:
                    pass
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
                # v0.36.3: не забирать все ядра — уши работают постоянно
                _thr = _stt_threads() if device != "cuda" else 2
                self._m = WhisperModel(str(mdir), device=device,
                                       compute_type=compute,
                                       cpu_threads=_thr)
                journal.log("уши", f"распознавание: {_thr} потоков "
                                   f"(ядер {_cpu_count()})")
            except Exception as e:                        # noqa: BLE001
                if device == "cuda":
                    journal.log("уши", f"уши не встали на видеокарту "
                                       f"({e}) — пробую процессор")
                    try:
                        device, compute = "cpu", "int8"
                        mdir = self._ensure_model(model)
                        self._m = WhisperModel(str(mdir), device=device,
                                               compute_type=compute,
                                               cpu_threads=_stt_threads())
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

    # --------------------------------------------------- whisper с метой
    def _whisper_meta(self, audio16k, prompt: str = "") -> dict:
        """whisper → {text, no_speech_prob, avg_logprob, seconds, engine}.

        Уверенность агрегируется по сегментам (вес — длительность), поэтому
        один тихий сегмент не портит картину целой фразы.
        v0.30.8: язык распознавания — из Настроек (voice.language), без
        автопереключений: ru — «ru», en — «en».
        """
        m = self._get()
        with self._lock:            # одна транскрипция за раз
            try:
                segments, _info = m.transcribe(
                    audio16k, language=getattr(self, "_lang", "ru"),
                    beam_size=1,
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
                    if t and not ((nsp > 0.85 and alp < -0.75) or alp < -1.55 or nsp > 0.95):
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
        # 1) быстрые уши (только для русского — см. _use_gigaam).
        #    v0.36.4: GigaAM — основные уши: если модель ещё не на диске,
        #    она докачивается здесь же (один раз), а на время скачивания
        #    Ной не молчит — отвечает whisper по уже готовым файлам.
        if be == "speaches" or (be == "auto" and self._lang != "ru"):
            try:
                from noah.config import load as _load_cfg
                _sp_cfg = ((_load_cfg().get("voice") or {}).get("speaches") or {})
                if bool(_sp_cfg.get("enabled")) and (be == "speaches" or bool(_sp_cfg.get("use_for_stt"))):
                    from noah.speaches_client import SpeachesClient
                    from noah.paths import speech_root
                    _tmp_wav = speech_root() / f"_tmp_stt_{uuid.uuid4().hex[:8]}.wav"
                    _tmp_wav.parent.mkdir(parents=True, exist_ok=True)
                    with wave.open(str(_tmp_wav), "wb") as _wf:
                        _wf.setnchannels(1)
                        _wf.setsampwidth(2)
                        _wf.setframerate(16000)
                        _wf.writeframes(np.clip(a * 32767.0, -32768.0, 32767.0).astype("<i2").tobytes())
                    try:
                        _cli = SpeachesClient(
                            str(_sp_cfg.get("base_url") or "http://127.0.0.1:8000"),
                            api_key=str(_sp_cfg.get("api_key") or ""),
                        )
                        _res = _cli.transcribe_wav(
                            _tmp_wav,
                            model=str(_sp_cfg.get("stt_model") or "Systran/faster-whisper-small"),
                            language=self._lang,
                            prompt=prompt,
                        )
                        _res["seconds"] = secs
                        return _res
                    finally:
                        try:
                            _tmp_wav.unlink(missing_ok=True)
                        except Exception:
                            pass
            except Exception as _spe:
                journal.log("уши", f"speaches STT недоступен ({str(_spe)[:100]}) — откат на локальный whisper")
        if be in ("auto", "gigaam") and self._use_gigaam_enabled \
                and self._lang == "ru" and not self._gigaam \
                and not self.gigaam_present():
            _bg_start_gigaam_warm(self)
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
        ok, reason, clean = validate_text(text, meta, min_chars=2,
                                          language=getattr(self, "_lang", "ru"))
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

    def transcribe_wav(self, path: Path, language: str = "") -> str:
        """Распознать WAV-файл (кнопка «Говорить»): валидация внутри.

        v0.30.8: язык берётся из настроек ушей (voice.language); параметр
        language оставлен для совместимости и больше не переопределяет
        настройку — никаких смен языка без ведома хозяина.
        """
        meta = self.transcribe_wav_meta(path)
        return self._emit(meta, "кнопка")

def _cpu_count() -> int:
    try:
        return os.cpu_count() or 4
    except Exception:                                     # noqa: BLE001
        return 4


# v0.36.3 «Не съедать все ядра»: whisper по умолчанию берёт ВСЕ ядра, а он
# работает постоянно (будилка слушает без остановки) — в журнале хозяина
# отсюда CPU 100–400 % «в простое» и «нагрузка в простое выше цели».
# Оставляем ушам не больше 4 потоков и не больше половины ядер машины.
MAX_STT_THREADS = 4


def _stt_threads() -> int:
    """Сколько потоков отдать whisper: ≤4 и ≤ половины ядер, минимум 1."""
    cores = max(1, _cpu_count())
    return max(1, min(MAX_STT_THREADS, cores // 2))


# ------------------------------------------------------------------ движок
class Engine:
    """Один движок речи на весь Ной: уши + рот + статус + анти-эхо."""

    def __init__(self) -> None:
        self.ears: LocalEars | None = None
        self.mouth: BlueMouth | None = None
        self.mouth_busy = threading.Event()   # рот говорит → будилка молчит
        self._built = False
        self._lock = threading.RLock()

    def build(self, cfg: dict) -> None:
        """Создать уши/рот по config (voice.*). Безопасно звать повторно.

        v0.36.3: если уши и рот уже собраны — повторный build ничего не
        делает (раньше каждый вызов заново запускал прогрев всех голосов;
        ядро и панель зовут build независимо, и журнал забивался
        десятками строк «голос … готов»).
        """
        with self._lock:
            if self.ears is not None and self.mouth is not None:
                return
            v = cfg.get("voice", {}) if isinstance(cfg.get("voice"), dict) else {}
            # v0.30.8: единый язык голоса и ушей (Настройки → «Язык голоса»)
            _lang = str(v.get("language", "ru") or "ru")
            if self.ears is None:
                try:
                    from noah import hardware as hw
                    prof = hw.profile()
                except Exception:                             # noqa: BLE001
                    prof = {}
                self.ears = LocalEars(
                    model=str(v.get("stt_model", "auto")),
                    device=str(v.get("stt_device", "auto")),
                    ram_gb=float(prof.get("ram_gb") or 0.0),
                    use_gigaam=bool(v.get("stt_gigaam", True)),
                    language=_lang)
                # v0.36.4: уши GigaAM — основные. Докачиваем файлы и греем
                # сеть в фоне сразу при сборке (один раз за процесс), чтобы
                # первая же фраза распознавалась за 0.1 с, а не за 2–3 с.
                if self.ears._lang == "ru" and self.ears._use_gigaam_enabled:
                    _bg_start_gigaam_warm(self.ears)
            if self.mouth is None:
                # v0.36.4: рот ОДИН — Blue TTS v3 (99M ONNX, 44.1 кГц,
                # MOS 4.43/5, студийное качество). Kokoro удалён из проекта
                # полностью: старое значение voice.tts_engine ("kokoro")
                # в config.json больше ничего не включает — рот всё равно
                # Blue TTS, а в журнал уходит одна честная строка.
                engine = str(v.get("tts_engine", "bluetts") or "bluetts").strip().lower()
                if engine not in TTS_ENGINES:
                    journal.log("bluetts", f"движок речи «{engine}» удалён из "
                                           "проекта — остаётся Blue TTS v3 "
                                           "(студийное качество)")
                _blue_voice = str(v.get("tts_voice", DEFAULT_BLUE_VOICE))
                if _blue_voice not in BLUE_VOICES:
                    # в config.json мог остаться голос Kokoro (sveta/dima…)
                    journal.log("bluetts", f"голос «{_blue_voice}» не из Blue TTS "
                                           f"— беру «{DEFAULT_BLUE_VOICE}»")
                    _blue_voice = DEFAULT_BLUE_VOICE
                # G2P через text_is_phonemes=True + noah/g2p_ru.py.
                self.mouth = BlueMouth(
                    voice=_blue_voice,
                    length_scale=float(v.get("voice_length_scale", 1.04)),
                    sentence_silence=float(v.get("voice_sentence_silence", 0.36)),
                    speed=float(v.get("voice_speed", 0.94)),
                    device=str(v.get("tts_device", "auto")),
                    language=_lang,
                    idle_unload_min=float(v.get("tts_idle_unload_min", 0) or 0))
            # докачка голоса в фоне — первая фраза не ждёт загрузки (в тестах и NOAH_SKIP_AUTO_DOWNLOAD=1 пропускается)
            if not (os.environ.get("PYTEST_CURRENT_TEST") or os.environ.get("NOAH_SKIP_AUTO_DOWNLOAD")):
                self.mouth.ensure_async()

    def reconfigure(self, cfg: dict) -> dict:
        """Применить изменённые настройки речи (устройства GPU/CPU, голос, скорость) на лету."""
        with self._lock:
            if self.ears is None or self.mouth is None:
                self.build(cfg)
                return {"rebuilt": True, "ears_changed": True, "mouth_changed": True}
            v = cfg.get("voice", {}) if isinstance(cfg.get("voice"), dict) else {}
            lang = str(v.get("language", "ru") or "ru")
            ears = self.ears
            mouth = self.mouth

        ears_changed = False
        mouth_changed = False
        ears.set_language(lang)
        if ears.set_device(str(v.get("stt_device", "auto"))):
            ears_changed = True
        if ears.set_options(
            model=str(v.get("stt_model", "auto")),
            use_gigaam=bool(v.get("stt_gigaam", True)),
        ):
            ears_changed = True
        if ears_changed and ears._lang == "ru" and ears._use_gigaam_enabled:
            _bg_start_gigaam_warm(ears)

        mouth.set_voice(str(v.get("tts_voice", DEFAULT_BLUE_VOICE)))
        mouth.set_language(lang)
        try:
            mouth.set_idle_unload_min(float(v.get("tts_idle_unload_min", 0) or 0))
        except (TypeError, ValueError):
            pass
        try:
            mouth.set_speed(float(v.get("voice_speed", 0.94)))
        except (TypeError, ValueError):
            pass
        if mouth.set_device(str(v.get("tts_device", "auto"))):
            mouth_changed = True
            mouth.reload_async()
        return {"rebuilt": False, "ears_changed": ears_changed, "mouth_changed": mouth_changed}

    def status_line(self) -> str:
        parts = []
        if self.ears:
            s_mode = getattr(self.ears, "device", "auto")
            if self.ears._use_gigaam():
                g_prov = getattr(getattr(self.ears, "_gigaam", None), "_provider", "")
                g_dev = f" [{g_prov}]" if g_prov in ("CUDAExecutionProvider", "DmlExecutionProvider") else ""
                parts.append(f"уши: GigaAM{g_dev} ({s_mode}, быстрые) + whisper запасной")
            else:
                parts.append(f"уши ({s_mode}): " + (
                    "готовы" if self.ears.ready
                    else (f"нет ({self.ears.failed})" if self.ears.failed
                          else "загрузятся при первом слушании")))
        if self.mouth:
            vname = voice_label(self.mouth.voice)
            eng_name = "Blue TTS v3"
            m_mode = getattr(self.mouth, "device", "auto")
            m_prov = getattr(self.mouth, "_active_provider", "")
            m_dev = f", {m_prov}" if m_prov in ("CUDAExecutionProvider", "DmlExecutionProvider") else ""
            parts.append("рот: " + (f"{eng_name} «{vname}» [{m_mode}{m_dev}] готов" if self.mouth.ready
                                    else (f"нет ({self.mouth.failed})" if self.mouth.failed
                                          else f"{eng_name} «{vname}» [{m_mode}] (докачается при старте)")))
        return " · ".join(parts) if parts else "движок не собран"


ENGINE = Engine()

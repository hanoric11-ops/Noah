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
    (в 2× лучше по WER на русском). RUAccent (MIT) ставит ударения.
    Пайпер удалён из проекта полностью (v0.30.6) — только Kokoro.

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

v0.30.8 «Говорит одним языком и живо» (просьба хозяина: «голос чистый
русский или другой язык, который использует пользователь — это можно
настроить в Настройках, чтобы не было никаких смен языка; и сделай его
живым и человеческим»):

  • ЕДИНЫЙ ЯЗЫК voice.language (ru | en) из Настроек: уши слушают, рот
    говорит и валидатор проверяет — ВСЁ на одном языке, никаких
    автопереключений. GigaAM (русская модель) подключается только для ru.
  • ЛАТИНИЦА В РЕЧИ: встроенный G2P не знает латинских букв, слова вроде
    «Wi-Fi» и «Windows» молча ВЫПАДАЛИ из речи (звучало как смена языка).
    Теперь перед синтезом латиница читается русскими буквами
    (noah/voice_human.py), иероглифы убираются — речь всегда однородная.
  • ПРОСОДИЯ ПО ЛИТЕРАТУРЕ KOKORO: строка стиля = длина фонемной
    последовательности (как в официальном kokoro-onnx). Раньше брали
    «интонационные» строки 0.3/0.7 высоты матрицы — короткая фраза
    получала стиль длинной, просодия ломалась, голос звучал ровно.
  • ЖИВАЯ ПОДАЧА: лёгкий джиттер темпа (±2 %), чутье смеси стиля с
    соседней строкой (±10 %) — у каждой фразы свой оттенок интонации;
    настройка voice_sentence_silence теперь РЕАЛЬНО добавляет тишину
    между предложениями (раньше хранилась, но не применялась).
  • УДАРЕНИЯ РАБОТАЮТ: знак «+» от apply_accents/voice.accents больше не
    выбрасывается — встроенный G2P ставит по нему ударение.
  • БЕЗ ВЕЧНОЙ ПЕРЕКАЧКИ: битая (меньше 100 МБ) модель Kokoro перекачивается
    ОДИН раз за процесс, при повторе — честная ошибка, а не бесконечный цикл.

v0.31.0 «Голос без артефактов — живой и лёгкий» (просьба хозяина: «голос
нормальный без артефактов, живой без роботизированного формата, и главное
что б не нагружал систему»; отдельно — «есть ли возможность добавить ещё
голоса помимо тех 3?»):

  • БОЛЬШЕ ГОЛОСОВ БЕЗ СКАЧИВАНИЯ: бленды alina/nadya/vera — новые
    тембры из паков Светы и Маши (они на одном чекпойнте, поэтому паки
    корректно смешиваются взвешенной суммой). Пак бленда собирается
    ЛОКАЛЬНО из готовых .bin за миллисекунды, модель общая базовая —
    ни байта лишней загрузки. Голосов теперь 6: Света, Маша, Дима,
    Алина, Надя, Вера. Дима на своём чекпойнте — с ним не смешиваем.
  • РЕЧЬ ФРАЗАМИ: текст синтезируется по предложениям — у Kokoro
    просодия лучше всего на фразах 100–200 токенов, длинная цельная
    простыня звучит ровнее и «дальше». Между фразами — паузы с живым
    джиттером (0.8–1.3 × voice_sentence_silence) и редкие тихие вдохи
    (главный признак живого человека: у английских паков Kokoro вдохи
    вшиты обучением, у русских почти потеряны).
  • ЖИВАЯ ОТДЕЛКА ЗВУКА (noah/voice_dsp.py, чистый numpy, БЕЗ scipy и
    новых зависимостей): приглушается артефакт ж/ш/х (~3 кГц, −1.7 дБ),
    возвращаются верхние частоты (+2.5 дБ выше ~6.3 кГц — тембр «ближе»,
    в карте модели kokoro-ru тембр темнее живой речи), лёгкая компрессия
    только вниз, 12 % короткой «комнаты» против сухости DSP, громкость
    к −16 дБ RMS с мягким лимитером. Вся отделка векторная: типичная
    фраза обрабатывается за десятки миллисекунд на процессоре —
    нагрузку на систему не поднимает, VRAM не трогает.
  • ОТКАЗОУСТОЙЧИВОСТЬ: любой сбой склейки/отделки откатывается на
    прежний цельный синтез без отделки — Ной не молчит.

v0.32.0 «Голосовая мастерская» (вопрос хозяина: «нельзя ли взять
англоязычную версию, оставить все те же параметры, но заменить на знания
русского языка? И создать совершенно новые голоса — мужские, женские,
может даже мультяшные?»):

  • КАК УСТРОЕН ГОЛОС: голос в Kokoro — это НЕ буквы и не «температура»,
    а стиль-матрица [510×256] чисел: тембр, темп, интонационный почерк.
    Знание языка живёт в весах модели и G2P, а не в голосе. Поэтому
    «английский голос + русские знания» собирается буквально: русская
    ONNX-модель + английский пак стиля. Температуры у Kokoro нет — модель
    детерминированная; «живость» дают джиттер, паузы и вдохи (v0.31.0).
  • ГИБРИДЫ (эксперимент, voice.experimental_voices, по умолчанию выкл.):
    heart_ru/bella_ru (женские), michael_ru/george_ru (мужские) —
    английские паки стиля (hexgrad/Kokoro-82M, ~500 КБ) на русской
    модели: произношение русское, тембр английский. Честно: английские
    паки — вне обученного распределения русской модели, у части голосов
    может поплыть интонация; включил — паки докачаются сами, не
    понравилось — выключил, модель не менялась.
  • ГОЛОСОВОЙ КОНСТРУКТОР (всегда доступен): belka (мультяшная: Маша
    +3.5 полутона, живее), mishutka (детский: Маша +5.5), grom (низкий
    мужской: Дима −3, теплее). Питч/темп/яркость считаются ПОСЛЕ синтеза
    (noah/voice_dsp.apply_profile, чистый numpy: SOLA + передекимация с
    антиалиасингом) — десятки мс на фразу, нагрузку не поднимает,
    вторых моделей и обучения не нужно.
  • ИТОГО ГОЛОСОВ: 3 базовых + 3 бленда + 3 конструктора = 9 штатных,
    + 4 гибрида по желанию. Настоящий голос «с нуля» — это обучение
    нового пака на записи (10+ минут чистой речи), а «голос по
    текстовому описанию» умеют только другие модели — модель не меняем.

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
try:
    import faster_whisper
except Exception:  # noqa: BLE001 — опционально, не обязательное dep
    faster_whisper = None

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
    # v0.30.8: единый язык пользователя (Настройки → «Язык голоса»):
    # ru — ждём кириллицу, en — латиницу. Никаких автопереключений языка.
    _lang = "en" if str(language or "ru").strip().lower().startswith("en") else "ru"
    if _lang == "en":
        if not re.search(r"[a-z]", t.lower()):
            _ears_stat("не английская речь")
            return False, "не английская речь", ""
    else:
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
    """Форма единицы по ПОСЛЕДНЕЙ цифре: 1 / 2–4 / 5+.

    «21 тысяча» (оканчивается на 1), «22 тысячи» (на 2), «234 миллиона»
    (на 4), «250 тысяч» (на 0 → 5+). Последняя цифра определяет форму.
    """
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


# ── Kokoro-82M-v1.0-ONNX: пути загрузки и параметры ──────────────────
# Репозиторий: https://huggingface.co/onnx-community/Kokoro-82M-v1.0-ONNX
# KOKORO_HF — base URL для прямых скачиваний (resolve/main/…)
# KOKORO_HF_MIRROR — зеркало (для регионов, где HF заблокирован)

KOKORO_HF = "https://huggingface.co/zaakirio/kokoro-ru/resolve/main/"
KOKORO_HF_MIRROR = "https://hf-mirror.com/zaakirio/kokoro-ru/resolve/main/"

# Файлы внутри репозитория
KOKORO_MODEL_Q8 = "onnx/model_quantized.onnx"      # q8, русская модель (~131 МБ)
KOKORO_MODEL_Q8_DIMA = "onnx/model_dima_quantized.onnx"  # q8 (мужской голос dima)

KOKORO_CONFIG = "config.json"
KOKORO_G2P = "ru_g2p.py"

# Голоса: id → {label: человекочитаемое имя}
KOKORO_VOICES: dict[str, dict[str, str]] = {
    "sveta": {"label": "Света"},
    "masha": {"label": "Маша"},
    "dima": {"label": "Дима"},
}

# v0.31.0: БЛЕНДЫ — новые голоса БЕЗ обучения и БЕЗ скачивания.
# Света и Маша обучены на одном чекпойнте (kokoro-ru-v2-base), поэтому их
# паки-стили корректно смешиваются взвешенной суммой: получается новый
# тембр, который говорит по-русски так же чисто. Пак бленда собирается
# ЛОКАЛЬНО из готовых .bin (миллисекунды), модель — общая базовая.
# Дима на своём чекпойнте — с ним не смешиваем (он сам полноценный голос).
# Формула: имя бленда → (первый голос, его вес, второй голос).
KOKORO_BLENDS: dict[str, tuple[str, float, str]] = {
    "alina": ("sveta", 0.65, "masha"),   # тембр Светы, чуть ярче и звонче
    "nadya": ("sveta", 0.50, "masha"),   # золотая середина двух тембров
    "vera":  ("sveta", 0.35, "masha"),   # ближе к Маше, живая яркость
}
KOKORO_VOICES["alina"] = {"label": "Алина (Света+Маша)"}
KOKORO_VOICES["nadya"] = {"label": "Надя (Света+Маша 50/50)"}
KOKORO_VOICES["vera"] = {"label": "Вера (Маша+Света)"}

# v0.32.0: ГОЛОСОВОЙ КОНСТРУКТОР — новые голоса из готовых тембров.
# Питч/темп/яркость применяются ПОСЛЕ синтеза (voice_dsp.apply_profile,
# чистый numpy): «мультяшные» и низкие голоса без обучения и без второй
# модели. base — чей пак и чья модель используются (Дима на своей).
# pitch — полутона (+выше/−ниже), tempo (>1 — живее/быстрее),
# brightness_db — плюс ярче, минус теплее.
KOKORO_DSP_VOICES: dict[str, dict] = {
    "belka":    {"label": "Белка (мультяшная)", "base": "masha",
                 "pitch": 3.5, "tempo": 1.04, "brightness_db": 0.0},
    "mishutka": {"label": "Мишутка (детский)",  "base": "masha",
                 "pitch": 5.5, "tempo": 1.08, "brightness_db": 1.0},
    "grom":     {"label": "Гром (низкий)",      "base": "dima",
                 "pitch": -3.0, "tempo": 0.97, "brightness_db": -1.5},
}
for _dk, _dm in KOKORO_DSP_VOICES.items():
    KOKORO_VOICES[_dk] = {"label": _dm["label"]}

# v0.32.0: ГИБРИДЫ «английский голос + русские знания» (ЭКСПЕРИМЕНТ).
# Русская модель + английский пак стиля (hexgrad/Kokoro-82M): произношение
# русское, тембр английский. Паки вне обученного распределения русской
# модели — качество «как повезёт», поэтому по умолчанию ВЫКЛЮЧЕНЫ
# (voice.experimental_voices в config.json). В KOKORO_VOICES не входят,
# чтобы панель и фоновая докачка не видели их без спроса.
KOKORO_EN_HF = "https://huggingface.co/hexgrad/Kokoro-82M/resolve/main/VOICES/"
KOKORO_EN_HF_MIRROR = "https://hf-mirror.com/hexgrad/Kokoro-82M/resolve/main/VOICES/"
KOKORO_EN_HYBRIDS: dict[str, dict[str, str]] = {
    "heart_ru":   {"label": "Харт RU (эксп.)",   "pack": "af_heart"},
    "bella_ru":   {"label": "Белла RU (эксп.)",  "pack": "af_bella"},
    "michael_ru": {"label": "Майкл RU (эксп.)",  "pack": "am_michael"},
    "george_ru":  {"label": "Джордж RU (эксп.)", "pack": "bm_george"},
}


def _base_voice(v: str) -> str:
    """Базовый тембр голоса: для конструкторов — их base, остальные сами."""
    d = KOKORO_DSP_VOICES.get(v)
    return d["base"] if d else v


def voice_label(v: str) -> str:
    """Человекочитаемое имя голоса из любого реестра (статус, панель)."""
    m = KOKORO_VOICES.get(v)
    if m and m.get("label"):
        return str(m["label"])
    h = KOKORO_EN_HYBRIDS.get(v)
    if h:
        return str(h.get("label") or v)
    return v

# Аудио-параметры Kokoro
KOKORO_SAMPLE_RATE = 24000       # Гц (из docs Kokoro: wavfile.write(…, 24000, …))

KOKORO_MIN_MODEL = 80 * 1024 * 1024   # ~80 МБ — минимум для q8-модели



# v0.36.3: прогрев голосов — ровно один поток на процесс (см. ensure_async).
_WARM_LOCK = threading.Lock()
_WARM_STARTED = threading.Event()


class KokoroMouth:
    """Рот Ной: Kokoro-82M (ONNX Runtime, процессор, не роботизированный).

    v0.30.8 «Говорит одним языком и живо»:
      • ЕДИНЫЙ ЯЗЫК — voice.language из Настроек; латиница в тексте
        читается русскими буквами (noah/voice_human.py), чужие
        письменности убираются — никаких «смен языка» в речи.
      • ПРОСОДИЯ ПО ЛИТЕРАТУРЕ — строка стиля = len(ids) - 1
        (соответствует длине фразы, как в kokoro-onnx); раньше стиль
        короткой фразы брался «интонационно» с дальней строки матрицы
        и просодия ломалась.
      • ЖИВАЯ ПОДАЧА — микро-джиттер темпа ±2 %, смесь стиля с соседней
        строкой ±10 %, настоящая тишина voice_sentence_silence между
        предложениями (раньше настройка не применялась).
      • ПАУЗЫ — естественные паузы даёт живая пунктуация
        (noah/voice_human.py: тире/многоточия → запятые).
      • УДАРЕНИЯ — apply_accents() (accents.py) и словарь voice.accents;
        знак «+» теперь понимает встроенный G2P (v0.30.8).
      • СКОРОСТЬ — voice_speed (0.6–1.6), тонкая регулировка темпа.
      • ЧИСТКА ТЕКСТА — числа, даты, аббревиатуры раскрываются в
        полные слова, markdown убирается, URL не читается.

    v0.31.0 «Без артефактов, живой и лёгкий»:
      • РЕЧЬ ФРАЗАМИ — текст синтезируется по предложениям (просодия
        Kokoro лучше всего на фразах 100–200 токенов), между фразами —
        паузы с джиттером и редкие тихие вдохи (noah/voice_dsp.py).
      • ЖИВАЯ ОТДЕЛКА — дегарш (артефакт ж/ш/х), эксайтер (верх
        возвращается — тембр «ближе»), лёгкая компрессия, «комната»,
        громкость −16 дБ. Чистый numpy, десятки мс на фразу,
        выключается voice.dsp = false.
      • БЛЕНДЫ — alina/nadya/vera: новые тембры из паков Светы и Маши,
        пак собирается локально, скачивать нечего.
      • ГОЛОСОВАЯ МАСТЕРСКАЯ (v0.32.0) — конструктор belka/mishutka/grom
        (питч/темп/яркость поверх базового тембра) и по желанию
        экспериментальные гибриды «английский тембр + русские знания»
        (heart_ru/bella_ru/michael_ru/george_ru).

    Файлы качаются ОДИН раз: ONNX-модель + config.json (vocab) +
    голоса .bin (~500 КБ каждый). Синтез на ONNX Runtime — torch НЕ нужен.
    """

    def __init__(self, voice: str = "sveta", length_scale: float = 0.95,
                 sentence_silence: float = 0.12, speed: float = 1.0,
                 language: str = "ru", dsp: bool = True,
                 experimental: bool = False):
        # v0.32.0: экспериментальные гибриды (heart_ru…) — по умолчанию
        # выключены (voice.experimental_voices); флаг нужен ДО первой
        # валидации голоса, поэтому ставим его первым.
        self._experimental = bool(experimental)
        self._voice = str(voice or "sveta").strip().lower()
        if not self._voice_ok(self._voice):
            self._voice = "sveta"
        self._ls = max(0.5, min(1.5, float(length_scale or 0.95)))
        self._ss = max(0.0, min(1.0, float(sentence_silence or 0.12)))
        self._speed = max(0.6, min(1.6, float(speed or 1.0)))
        # v0.30.8: единый язык голоса (ru | en) — Настройки → «Язык голоса».
        # Рот озвучивает русскими фонемами (Kokoro-ru), латиница текста
        # читается русскими буквами — смешения языков не бывает.
        self._lang = "en" if str(language or "ru").strip().lower().startswith("en") else "ru"
        # v0.31.0: живая отделка звука после синтеза (voice_dsp.py).
        # По умолчанию включена; voice.dsp = false возвращает сырой синтез.
        self._dsp = bool(dsp)
        # v0.30.8: перекачка битой модели — один раз за процесс (см. ensure)
        self._model_redownloaded = False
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

    @property
    def speed(self) -> float:
        return self._speed

    def set_voice(self, voice: str) -> None:
        """Сменить голос на лету (панель, Настройки). Неизвестный — игнор."""
        v = str(voice or "").strip().lower()
        if self._voice_ok(v):
            self._voice = v

    # ----------------------------------------------------------- реестр
    def _voice_ok(self, v: str) -> bool:
        """Голос доступен? Штатные — всегда; гибриды — при experimental."""
        if v in KOKORO_VOICES:
            return True
        return self._experimental and v in KOKORO_EN_HYBRIDS

    @staticmethod
    def _pack_id(v: str) -> str:
        """Какой .bin-пак несёт стиль этого голоса.

        Обычный голос и бленд — сам id (пак бленда собирается в ensure),
        гибрид — английский пак (af_heart…), конструктор — пак базового
        тембра (belka говорит паком Маши).
        """
        h = KOKORO_EN_HYBRIDS.get(v)
        if h:
            return h["pack"]
        return _base_voice(v)

    @property
    def experimental(self) -> bool:
        return self._experimental

    def set_experimental(self, on: bool) -> None:
        """Включить/выключить экспериментальные гибриды на лету."""
        self._experimental = bool(on)

    def set_speed(self, speed: float) -> None:
        """Сменить скорость речи (0.6–1.6)."""
        self._speed = max(0.6, min(1.6, float(speed)))

    def set_language(self, language: str) -> None:
        """Сменить язык голоса на лету (панель → Настройки). ru | en.

        Язык один и для рта, и для ушей (voice.language) — Ной не
        переключает язык посреди разговора никогда.
        """
        self._lang = "en" if str(language or "ru").strip().lower().startswith("en") else "ru"

    @property
    def ready(self) -> bool:
        try:
            if not self._model_path().is_file():
                return False
            # v0.32.0: пак смотрим по _pack_id (гибрид — af_heart.bin,
            # конструктор — пак базового тембра, бленд — свой .bin)
            if self._voice_bin(self._pack_id(self._voice)).is_file():
                return True
            # бленд готов, если на диске оба исходных пака —
            # сам пак бленда собирается за миллисекунды в ensure()
            spec = KOKORO_BLENDS.get(self._voice)
            if spec:
                return (self._voice_bin(spec[0]).is_file()
                        and self._voice_bin(spec[2]).is_file())
            return False
        except Exception:                                 # noqa: BLE001
            return False

    @property
    def failed(self) -> str | None:
        return self._failed

    # ------------------------------------------------------------- файлы
    def _root(self) -> Path:
        from noah.paths import speech_root
        return speech_root()

    def _kokoro_dir(self) -> Path:
        return self._root() / "kokoro"


    def _model_path(self, voice: str | None = None) -> Path:
        # v0.32.0: конструкторы говорят тембром base-голоса — модель та же
        v = _base_voice((voice or self._voice).lower())
        # Dima имеет отдельную модель (male voice); бленды — на базовой
        # (общей со Светой и Машей) — v0.31.0
        fname = "model_dima_quantized.onnx" if v == "dima" else "model_quantized.onnx"
        return self._kokoro_dir() / fname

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

    def _ensure_en_voice_bin(self, dlman, pack: str) -> None:
        """Скачать английский пак стиля (VOICES/<pack>.bin, ~500 КБ).

        v0.32.0: гибриды «английский тембр + русские знания». Пак кладётся
        рядом с русскими (voices/af_heart.bin) — имя своё, коллизий нет.
        """
        dst = self._voice_bin(pack)
        if dst.is_file():
            return
        try:
            dlman.download(f"kokoro.envoice.{pack}",
                           KOKORO_EN_HF + pack + ".bin", dst,
                           min_size=100 * 1024,
                           progress=self._log_progress("kokoro"))
        except Exception as _hf:                          # noqa: BLE001
            journal.log("kokoro", f"huggingface недоступен "
                                  f"({str(_hf)[:90]}) — пробую зеркало")
            dlman.download(f"kokoro.envoice.{pack}.mirror",
                           KOKORO_EN_HF_MIRROR + pack + ".bin", dst,
                           min_size=100 * 1024,
                           progress=self._log_progress("kokoro"))

    def _ensure_voice_or_blend(self, dlman, v: str) -> None:
        """Пак голоса на диске: скачать или собрать бленд локально.

        v0.31.0: бленды (alina/nadya/vera) НЕ скачиваются — их пак это
        взвешенная сумма паков Светы и Маши (один чекпойнт). Нужны только
        исходные .bin; сумма считается на месте за миллисекунды. Если
        готовый пак бленда уже на диске — ничего не делаем.
        v0.32.0: гибриды качают английский пак (если включены), голосам-
        конструкторам нужен только пак базового тембра.
        """
        h = KOKORO_EN_HYBRIDS.get(v)
        if h:
            if not self._experimental:
                raise EngineError(
                    f"голос «{v}» — экспериментальный: включите "
                    "voice.experimental_voices в config.json")
            self._ensure_en_voice_bin(dlman, h["pack"])
            return
        if v in KOKORO_DSP_VOICES:
            # конструктор: нужен только пак базового тембра
            self._ensure_voice_or_blend(dlman, _base_voice(v))
            return
        spec = KOKORO_BLENDS.get(v)
        if spec is None:
            if not self._voice_bin(v).is_file():
                self._ensure_voice_bin(dlman, v)
            return
        v1, w, v2 = spec
        for src in (v1, v2):
            self._ensure_voice_bin(dlman, src)
        dst = self._voice_bin(v)
        if dst.is_file():
            return
        try:
            a = np.fromfile(str(self._voice_bin(v1)), dtype=np.float32)
            b = np.fromfile(str(self._voice_bin(v2)), dtype=np.float32)
            if a.size == 0 or b.size == 0:
                raise EngineError(f"пустой пак голоса: {v1}/{v2}")
            if a.size != b.size:
                raise EngineError(f"паки разного размера: "
                                  f"{v1}={a.size}, {v2}={b.size}")
            mix = (w * a + (1.0 - w) * b).astype(np.float32)
            dst.parent.mkdir(parents=True, exist_ok=True)
            mix.tofile(str(dst))
            journal.log("kokoro", f"голос «{v}» собран локально: "
                                  f"{v1} {int(round(w * 100))}% + {v2} "
                                  f"{int(round((1.0 - w) * 100))}%")
        except EngineError:
            dst.unlink(missing_ok=True)
            raise
        except Exception as _me:                          # noqa: BLE001
            # битый/чужой пак — удалить и собрать заново в следующий раз
            dst.unlink(missing_ok=True)
            raise EngineError(f"бленд «{v}» не собрался: {_me}") from _me

    def _ensure_g2p(self, dlman) -> None:
        """v0.30.7: G2P встроен в noah/g2p_ru.py — качать ru_g2p.py не нужно.

        Раньше качали ru_g2p.py с HF, который требовал ruaccent + phonemizer
        (espeak-ng) + misaki — слишком тяжёлая цепочка для Windows.
        Теперь используем встроенный в noah/g2p_ru.py без внешних зависимостей.
        """
        pass

    def ensure(self, voice: str | None = None) -> None:
        """Проверить/докачать модель и голос (блокирует, один раз).

        v0.30.3: если докачка Kokoro проваливается, падаем на готовый
        голос из тех, что уже на диске — не роняем синтез.
        v0.30.8: битая модель (<100 МБ) перекачивается ОДИН раз за процесс;
        при повторе — честная ошибка вместо вечного цикла удаления/скачки.
        v0.31.0: голосом может быть и бленд — он собирается локально
        (см. _ensure_voice_or_blend), скачивать для него нечего.
        """
        v = (voice or self._voice).lower()
        if not self._voice_ok(v):
            v = self._voice
        from noah import dlman
        # модель + config
        try:

            _mp = self._model_path(v)
            # v0.32.0: модель выбирается по базовому тембру (grom → Дима)
            _model_rel = (KOKORO_MODEL_Q8_DIMA if _base_voice(v) == "dima"
                          else KOKORO_MODEL_Q8)
            if _mp.is_file():
                # v0.30.7: если на диске осталась старая АНГЛИЙСКАЯ Kokoro
                # (~92 МБ) вместо русской (~131 МБ), она выдаёт непонятный
                # звук (как китайский) — English model не понимает русские
                # фонемы. Проверяем размер: если меньше 100 МБ — удаляем и
                # перекачиваем русскую модель.
                _sz = _mp.stat().st_size
                if _sz < 100 * 1024 * 1024:
                    # v0.30.8: без вечного цикла — второй раз не удаляем
                    if self._model_redownloaded:
                        self._failed = (
                            "модель Kokoro меньше 100 МБ даже после перекачки "
                            f"({_sz // 1024 // 1024} МБ) — файл битый. "
                            "Удалите папку speech/kokoro и запустите Ной снова")
                        raise EngineError(self._failed)
                    journal.log("kokoro",
                                f"модель {_mp.name} слишком мала "
                                f"({_sz // 1024 // 1024} МБ) — старая "
                                f"английская? Удаляю и перекачиваю русскую")
                    _mp.unlink(missing_ok=True)
                    self._model_redownloaded = True
            if not _mp.is_file():
                dlman.download("kokoro.model", KOKORO_HF + _model_rel,
                               _mp,

                               min_size=KOKORO_MIN_MODEL,
                               progress=self._log_progress("kokoro"))
            if not self._config_path().is_file():
                dlman.download("kokoro.config", KOKORO_HF + KOKORO_CONFIG,
                               self._config_path(),
                               min_size=1000,
                               progress=self._log_progress("kokoro"))
            self._ensure_g2p(dlman)
            # голос (v0.31.0: обычный — скачать, бленд — собрать локально)
            try:
                self._ensure_voice_or_blend(dlman, v)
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
        v0.31.0: заодно собираются и паки блендов (alina/nadya/vera) —
        они строятся из исходных .bin локально.
        v0.36.3: докачка — ОДНА на процесс. Раньше каждый вызов (ядро +
        панель + повторные build) плодил свой поток «kokoro-warm», и один
        и тот же голос прогревался по 2–3 раза: журнал хозяина 30.11
        показывает «голос «sveta» готов» десятки раз в минуту, а вместе с
        ними — CPU 100–400 % и «нагрузка в простое выше цели».
        """
        if self.ready and not all_voices:
            self._warmed = True
            return
        with _WARM_LOCK:
            if _WARM_STARTED.is_set() and not all_voices:
                return
            if _WARM_STARTED.is_set() and all_voices and self._warmed:
                return
            _WARM_STARTED.set()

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
                # v0.32.0: гибриды докачиваем тоже, но только если включены
                for _v in (list(KOKORO_VOICES)
                           + (list(KOKORO_EN_HYBRIDS) if self._experimental
                              else [])):
                    if _v == self._voice:
                        continue
                    try:
                        # v0.31.0: ensure() умеет и скачивать пак, и
                        # собирать бленд — единый путь без дублирования
                        self.ensure(_v)
                        journal.log("kokoro", f"голос «{_v}» готов")
                    except Exception as _ve:               # noqa: BLE001
                        journal.log("kokoro", f"голос «{_v}» недоступен: "
                                              f"{str(_ve)[:100]}")

        threading.Thread(target=_job, daemon=True, name="kokoro-warm").start()

    def warm_state(self) -> str:
        """Что с прогревом голосов: idle | warming | ready | failed:<причина>."""
        if self.ready:
            return "ready"
        if self._failed:
            return f"failed:{self._failed[:120]}"
        return "warming" if _WARM_STARTED.is_set() else "idle"

    # ---------------------------------------------------------- G2P и vocab
    def _load_g2p(self):
        """Загрузить встроенный RuG2P (noah/g2p_ru.py) + vocab.

        v0.30.7: заменяем скачиваемый ru_g2p.py (требовал ruaccent + phonemizer
        + espeak-ng + misaki) на встроенный модуль без внешних зависимостей.
        v0.30.8: RuG2P понимает знак ударения «+» (accents/voice.accents).
        """
        if self._g2p is not None and self._vocab:
            return
        try:
            from noah.g2p_ru import RuG2P
            self._g2p = RuG2P()
        except ImportError as _ie:
            self._failed = f"G2P модуль не найден: {str(_ie)[:80]}"
            raise EngineError(self._failed)
        # vocab из config.json
        import json as _json
        with open(self._config_path(), encoding="utf-8") as f:
            cfg = _json.load(f)
        self._vocab = {c: i for c, i in (cfg.get("vocab") or {}).items()}


    def _load_session(self, voice: str | None = None):
        """Загрузить ONNX session (лениво, один раз)."""
        if self._sess is not None:
            return
        mp = self._model_path(voice or self._voice)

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

    # ------------------------------------------------------------ предобработка
    def _prepare_text(self, text: str) -> str:
        """Подготовить текст для синтеза: язык, паузы, числа, ударения.

        v0.30.8: сначала живая пунктуация и чистый язык
        (noah/voice_human.py): тире/многоточия → запятые (дыхательные
        паузы), кавычки/скобки убираются, латиница читается русскими
        буквами («Wi-Fi» → «вай-фай»), иероглифы убираются. Без этого
        слова латиницей ВЫПАДАЛИ из речи (G2P латиницы не знает) —
        звучало как смена языка посреди фразы.
        """
        # Чистка текста для речи (эмодзи, markdown, URL) — из noah/voice.py
        try:
            from noah.voice import clean_for_speech as _clean_tts_text
        except Exception:
            _clean_tts_text = None
        if _clean_tts_text:
            t = _clean_tts_text(text)
        else:
            import re as _re
            t = str(text or "")
            t = _re.sub(r"[*_`#>~\[\]]+", " ", t)
            t = _re.sub(r"\s{2,}", " ", t).strip()
        if not t:
            return t

        # 0) v0.30.8: живая пунктуация → паузы запятыми
        try:
            from noah.voice_human import humanize_punctuation
            t = humanize_punctuation(t)
        except Exception:                                 # noqa: BLE001
            pass
        # 0б) v0.30.8: один язык — латиница русскими буквами, чужие
        #     письменности убираем. Никаких смен языка в речи.
        try:
            from noah.voice_human import ensure_one_language
            t = ensure_one_language(t, self._lang)
        except Exception:                                 # noqa: BLE001
            pass

        # 1) Раскрываем числа (любой длины — 2026, 1500000, 3000000000…)
        #    Один regex для всех: миллионы/миллиарды/триллионы тоже.
        t = re.sub(r'\b(\d+)\b', lambda m: _num_word(int(m.group(1))), t)

        # 2) Омографы: добавляем ударение через «+» — v0.30.8: встроенный
        #    G2P его РЕАЛЬНО применяет (раньше знак выбрасывался)
        try:
            from noah.accents import apply_accents
            t = apply_accents(t)
        except Exception:
            pass

        # 3) Вопросительная интонация: в конце вопроса добавляем восходящий
        #    контекст — это влияет на выбор строки стиля в speak_wav
        if t.rstrip().endswith("?"):
            t = t.rstrip()  # просто фиксируем, стиль поднимется в speak_wav

        return t

    # ------------------------------------------------------------ синтез
    def _synth_chunk(self, text: str, v: str) -> np.ndarray:
        """Одна фраза → float32 аудио (24 кГц), без сохранения WAV.

        v0.30.8: просодия по длине фразы (row = len(ids) - 1, как в
        kokoro-onnx), смесь с соседней строкой ±10 % и джиттер темпа ±2 % —
        у каждой фразы свой живой оттенок интонации.
        """
        self._load_g2p()
        self._load_session(v)
        ipa, oov = self._g2p(text)
        if oov:
            journal.log("kokoro", f"неизвестные символы в тексте: {oov[:50]}")
        # IPA → ids через vocab
        ids = [0] + [self._vocab[c] for c in ipa if c in self._vocab] + [0]
        if not ids or len(ids) < 3:
            raise EngineError("G2P вернул пустой телефонный список")
        # загружаем стиль-вектор голоса (v0.32.0: по _pack_id —
        # конструктор говорит паком базового тембра, гибрид — англ. паком)
        style = np.fromfile(str(self._voice_bin(self._pack_id(v))),
                            dtype=np.float32).reshape(510, 256)
        # v0.30.8 ИСПРАВЛЕНИЕ ПРОСОДИИ: строка стиля должна
        # соответствовать ДЛИНЕ фонемной последовательности
        # (row = len(ids) - 1 — так делает официальный kokoro-onnx).
        # Раньше брали «интонационные» строки (0.3/0.7 высоты матрицы):
        # короткая фраза получала стиль длинной, просодия ломалась,
        # голос звучал неестественно и ровно.
        n_rows = style.shape[0]
        row_idx = max(0, min(n_rows - 1, len(ids) - 1))
        style_row = style[row_idx][None]
        # лёгкое человеческое разнообразие: ±10 % смеси с соседней
        # строкой — у каждой фразы свой оттенок интонации
        try:
            import random as _rnd
            _neigh = row_idx + (1 if _rnd.random() < 0.5 else -1)
            _neigh = max(0, min(n_rows - 1, _neigh))
            style_row = (0.9 * style[row_idx]
                         + 0.1 * style[_neigh])[None]
        except Exception:                                 # noqa: BLE001
            pass
        speed = float(max(0.5, min(2.0, self._speed / self._ls)))
        # живой темп: лёгкий джиттер ±2 % — человек не говорит метрономом
        try:
            import random as _rnd
            speed = float(speed * _rnd.uniform(0.98, 1.02))
        except Exception:                                 # noqa: BLE001
            pass
        # ONNX inference
        raw = self._sess.run(None, {
            "input_ids": np.array([ids], dtype=np.int64),
            "style": style_row,
            "speed": np.ones(1, dtype=np.float32) * speed,
        })[0]
        raw = raw.reshape(-1).astype(np.float32)
        # v0.32.0: голосовой конструктор — питч/темп/яркость профиля.
        # Считается ДО склейки: паузы и вдохи остаются натуральными.
        meta = KOKORO_DSP_VOICES.get(v)
        if meta:
            try:
                from noah.voice_dsp import apply_profile
                raw = apply_profile(
                    raw, KOKORO_SAMPLE_RATE,
                    pitch=float(meta.get("pitch", 0.0)),
                    tempo=float(meta.get("tempo", 1.0)),
                    brightness_db=float(meta.get("brightness_db", 0.0)))
            except Exception as _pe:                      # noqa: BLE001
                journal.log("kokoro", f"профиль голоса «{v}» пропущен "
                                      f"({str(_pe)[:90]})")
        return raw

    def _join(self, parts: list) -> np.ndarray:
        """Склейка фраз: живые паузы с джиттером + вдохи (v0.31.0).

        Отделка (voice_dsp) может не собраться — тогда честная склейка
        с ровной тишиной voice_sentence_silence, как в v0.30.8.
        """
        if self._ss <= 0:
            return np.concatenate([np.asarray(p, dtype=np.float32).reshape(-1)
                                   for p in parts])
        try:
            from noah.voice_dsp import join_chunks
            return join_chunks(parts, KOKORO_SAMPLE_RATE, self._ss,
                               breaths=self._dsp)
        except Exception:                                 # noqa: BLE001
            gap = np.zeros(int(KOKORO_SAMPLE_RATE * self._ss),
                           dtype=np.float32)
            out: list[np.ndarray] = []
            for i, p in enumerate(parts):
                out.append(np.asarray(p, dtype=np.float32).reshape(-1))
                if i < len(parts) - 1:
                    out.append(gap)
            return np.concatenate(out)

    def speak_wav(self, text: str, voice_name: str | None = None) -> Path:
        """Синтезировать WAV (24000 Гц моно). Блокирующий, из потока Speaker.

        Текст → предобработка → ФРАЗЫ (v0.31.0: по предложениям, у Kokoro
        просодия лучше всего на фразах 100–200 токенов) → IPA (встроенный
        G2P) → phoneme ids → ONNX Runtime → аудио фраз → склейка с живыми
        паузами и вдохами → живая отделка → WAV.

        Отказоустойчивость: сбой склейки/отделки откатывается на прежний
        цельный синтез без отделки — Ной не молчит.
        """
        text = self._prepare_text(text)
        if not text:
            raise EngineError("Пустой текст — озвучивать нечего.")
        v = str(voice_name or "").strip().lower()
        if not self._voice_ok(v):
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
            t0 = time.time()
            chunks = split_sentences(text, limit=240) or [text]
            try:
                if len(chunks) > 1:
                    try:
                        parts = [self._synth_chunk(c, v) for c in chunks]
                        audio = self._join(parts)
                    except EngineError:
                        raise
                    except Exception as _je:              # noqa: BLE001
                        journal.log("kokoro",
                                    f"склейка фраз не удалась "
                                    f"({str(_je)[:90]}) — говорю целиком")
                        audio = self._synth_chunk(text, v)
                else:
                    audio = self._synth_chunk(chunks[0], v)
                    # v0.30.8: РЕАЛЬНАЯ тишина между предложениями —
                    # настройка voice_sentence_silence
                    if self._ss > 0:
                        _pad = np.zeros(int(KOKORO_SAMPLE_RATE * self._ss),
                                        dtype=np.float32)
                        audio = np.concatenate([audio, _pad])
            except EngineError:
                raise
            # v0.31.0: живая отделка звука (voice_dsp.py) — артефакт ↓,
            # верх ↑, компрессия, комната, громкость. Чистый numpy:
            # десятки мс на фразу, нагрузки не заметно.
            if self._dsp and len(audio) > int(KOKORO_SAMPLE_RATE * 0.4):
                try:
                    from noah.voice_dsp import polish
                    audio = polish(audio, KOKORO_SAMPLE_RATE)
                except Exception as _pe:                  # noqa: BLE001
                    journal.log("kokoro", f"живая отделка пропущена "
                                          f"({str(_pe)[:90]})")
            out = (self._root() / f"noah_kokoro_{uuid.uuid4().hex[:10]}.wav")
            import wave as _wave
            with _wave.open(str(out), "wb") as w:
                w.setnchannels(1)
                w.setsampwidth(2)
                w.setframerate(KOKORO_SAMPLE_RATE)
                w.writeframes((np.clip(audio, -1.0, 1.0)
                               * 32767).astype(np.int16).tobytes())
            dt = time.time() - t0
            secs = len(audio) / float(KOKORO_SAMPLE_RATE)
            log.info("kokoro: %.1f с аудио за %.1f с (голос %s, фраз: %d)",
                     secs, dt, v, len(chunks))
            return out


class BlueMouth:
    """Рот Ной: Blue TTS v3 (BlueV3-onnx, ONNX Runtime, процессор).

    v0.30.8 «Blue TTS»: второй движок озвучки с более естественным
    звуком, чем Kokoro. 99M параметров, 44.1 кГц, MOS 4.43/5.

    G2P: обходится без polyg2p (которого нет на PyPI для Windows) —
    текст преобразуется в IPA через встроенный noah/g2p_ru.py, а
    IPA подаётся в Blue TTS с text_is_phonemes=True. Совместимость
    vocab проверена: все символы IPA из g2p_ru.py есть в vocab.json
    Blue V3.

    Файлы качаются ОДИН раз: 4 ONNX-графы (~388 МБ) + tts.json +
    vocab.json + 15 voice JSON (~4.3 МБ). polyg2p_data НЕ качается.
    Синтез на ONNX Runtime — torch НЕ нужен.
    """

    # Максимальная длина чанка для Speaker (как у Kokoro)
    chunk_limit = 240

    # Blue TTS operating point (из docs: 8 Euler steps, CFG 4.0)
    _DEFAULT_STEPS = 8
    _DEFAULT_CFG = 4.0
    _DEFAULT_SILENCE = 0.1  # с паузы между чанками

    def __init__(self, voice: str = "maya", length_scale: float = 0.95,
                 sentence_silence: float = 0.12, speed: float = 1.0):
        self._voice = str(voice or "maya").strip().lower()
        if self._voice not in BLUE_VOICES:
            self._voice = "maya"
        self._ls = max(0.5, min(1.5, float(length_scale or 0.95)))
        self._ss = max(0.0, min(1.0, float(sentence_silence or 0.12)))
        self._speed = max(0.6, min(1.6, float(speed or 1.0)))
        self._lock = threading.Lock()
        self._failed: str | None = None
        self._warmed = False
        self._tts = None            # TextToSpeech (лениво)
        self._style = None          # Style голоса (лениво)
        self._g2p = None            # RuG2P (лениво)

    # ------------------------------------------------------------- статус
    @property
    def voice(self) -> str:
        return self._voice

    @property
    def speed(self) -> float:
        return self._speed

    def set_voice(self, voice: str) -> None:
        """Сменить голос на лету (панель, Настройки). Неизвестный — игнор."""
        v = str(voice or "").strip().lower()
        if v in BLUE_VOICES:
            self._voice = v

    def set_speed(self, speed: float) -> None:
        """Сменить скорость речи (0.6–1.6)."""
        self._speed = max(0.6, min(1.6, float(speed)))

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

    def ensure_async(self, all_voices: bool = True) -> None:
        """Фоновая докачка при старте — первая фраза не ждёт загрузки."""
        if self.ready and not all_voices:
            self._warmed = True
            return

        def _job():
            try:
                self.ensure()
                self._warmed = True
                journal.log("bluetts", f"голос «{self._voice}» готов "
                                      "(Blue TTS v3, ONNX, процессор)")
            except Exception as e:                        # noqa: BLE001
                self._failed = str(e)[:200]
                journal.log("bluetts", f"не готов (не критично): {self._failed}")
            if all_voices:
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
    def _load_g2p(self):
        """Загрузить встроенный RuG2P (noah/g2p_ru.py)."""
        if self._g2p is not None:
            return
        try:
            from noah.g2p_ru import RuG2P
            self._g2p = RuG2P()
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
            import blue_onnx as blt
            import onnxruntime as ort
        except ImportError as _ie:
            self._failed = f"blue_onnx не установлен: {str(_ie)[:80]}"
            raise EngineError(self._failed)
        try:
            opts = ort.SessionOptions()
            opts.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
            opts.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
            n_threads = int(__import__("os").environ.get(
                "ORT_NUM_THREADS", min(8, __import__("os").cpu_count() or 1)))
            opts.intra_op_num_threads = n_threads
            opts.inter_op_num_threads = 1
            providers = ["CPUExecutionProvider"]
            # duration_predictor_style.onnx (bundle) или duration_predictor.onnx (fallback)
            dp_path = od / "duration_predictor_style.onnx"
            if not dp_path.is_file():
                dp_path = od / "duration_predictor.onnx"
            dp_ort = blt.load_onnx(str(dp_path), opts, providers)
            text_enc_ort = blt.load_onnx(str(od / "text_encoder.onnx"), opts, providers)
            vector_est_ort = blt.load_onnx(str(od / "vector_estimator.onnx"), opts, providers)
            vocoder_ort = blt.load_onnx(str(od / "vocoder.onnx"), opts, providers)
            cfgs = blt.load_cfgs(str(od))
            text_processor = blt.UnicodeProcessor(str(od / "vocab.json"))
            self._tts = blt.TextToSpeech(
                cfgs, text_processor, dp_ort, text_enc_ort,
                vector_est_ort, vocoder_ort, g2p=None)
        except EngineError:
            raise
        except Exception as _le:
            self._failed = f"Загрузка Blue TTS модели: {str(_le)[:150]}"
            raise EngineError(self._failed)

    def _load_style(self, voice: str | None = None):
        """Загрузить стиль-вектор голоса (лениво)."""
        if self._style is not None:
            return
        vp = self._voice_path(voice or self._voice)
        if not vp.is_file():
            self._failed = f"Голос «{self._voice}» не скачан"
            raise EngineError(self._failed)
        try:
            import blue_onnx as blt
            self._style = blt.load_voice_style([str(vp)])
        except Exception as _se:
            self._failed = f"Загрузка голоса Blue TTS: {str(_se)[:120]}"
            raise EngineError(self._failed)

    # ------------------------------------------------------------ предобработка
    def _prepare_text(self, text: str) -> str:
        """Подготовить текст для синтеза: числа, даты, ударения.

        Same pipeline as KokoroMouth: clean_for_speech → _num_word →
        apply_accents. G2P (IPA conversion) happens in speak_wav().
        """
        try:
            from noah.voice import clean_for_speech as _clean_tts_text
        except Exception:
            _clean_tts_text = None
        if _clean_tts_text:
            t = _clean_tts_text(text)
        else:
            t = str(text or "")
            t = re.sub(r"[*_`#>~\[\]]+", " ", t)
            t = re.sub(r"\s{2,}", " ", t).strip()
        if not t:
            return t
        # Раскрываем числа (полные тысячи/миллионы)
        t = re.sub(r'\b(\d+)\b', lambda m: _num_word(int(m.group(1))), t)
        # Омографы: добавляем ударение
        try:
            from noah.accents import apply_accents
            t = apply_accents(t)
        except Exception:
            pass
        return t

    # ------------------------------------------------------------ синтез
    def speak_wav(self, text: str, voice_name: str | None = None) -> Path:
        """Синтезировать WAV (44100 Гц моно). Блокирующий, из потока Speaker.

        Текст → предобработка → IPA (g2p_ru) → Blue TTS synthesize
        (text_is_phonemes=True) → аудио float32 → WAV.
        """
        text = self._prepare_text(text)
        if not text:
            raise EngineError("Пустой текст — озвучивать нечего.")
        v = str(voice_name or "").strip().lower()
        if v not in BLUE_VOICES:
            v = self._voice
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
            # G2P: текст → IPA (без polyg2p)
            ipa, oov = self._g2p(text)
            if oov:
                journal.log("bluetts", f"неизвестные символы в тексте: {oov[:50]}")
            if not ipa:
                raise EngineError("G2P вернул пустой телефонный список")
            # Blue TTS synthesize с text_is_phonemes=True
            speed = float(max(0.5, min(2.0, self._speed / self._ls)))
            t0 = time.time()
            audio, sr = self._tts(
                ipa, lang="en", style=self._style,
                total_step=self._DEFAULT_STEPS,
                speed=speed, cfg_scale=self._DEFAULT_CFG,
                silence_duration=self._DEFAULT_SILENCE,
                text_is_phonemes=True)
            # peak limit до 0.95 (как в addon engine.py)
            try:
                import numpy as _np
                peak = float(_np.max(_np.abs(audio))) if _np.size(audio) else 0.0
                if peak > 0.95:
                    audio = audio * (0.95 / peak)
            except Exception:
                pass
            audio = audio.reshape(-1).astype(__import__("numpy").float32)
            out = (self._root() / f"noah_bluetts_{uuid.uuid4().hex[:10]}.wav")
            import wave as _wave
            with _wave.open(str(out), "wb") as w:
                w.setnchannels(1)
                w.setsampwidth(2)
                w.setframerate(int(sr))
                w.writeframes((audio * 32767).astype(__import__("numpy").int16).tobytes())
            dt = time.time() - t0
            secs = len(audio) / float(sr)
            log.info("bluetts: %.1f с аудио за %.1f с (голос %s, скорость %.2f)",
                     secs, dt, v, speed)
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
    как «распознавание недоступно»). Порядок выбора:
      • GigaAM-v3 CTC int8 (ONNX Runtime, процессор, 0,07–0,16 с) — если
        файлы модели на диске и язык ушей — русский;
      • faster-whisper-small int8 (процессор, 1–3 с) — запасной.
    Всё на процессоре: видеопамять остаётся мозгу.
    """

    def __init__(self, model: str = "auto", device: str = "cpu",
                 ram_gb: float = 0.0, use_gigaam: bool = True,
                 language: str = "ru"):
        self._lock = threading.Lock()
        self._model_name = model
        self._device = device
        self._ram_gb = float(ram_gb or 0.0)
        # v0.30.8: единый язык ушей (ru | en) — Настройки → «Язык голоса»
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

    def set_language(self, language: str) -> None:
        """Сменить язык ушей на лету (панель → Настройки). ru | en."""
        self._lang = "en" if str(language or "ru").strip().lower().startswith("en") else "ru"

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
        # v0.30.8: GigaAM понимает только русский — при языке ушей «en»
        # работаем на whisper с явным языком
        if self._lang != "ru":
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
        # 1) быстрые уши (только для русского — см. _use_gigaam)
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
        self.mouth: KokoroMouth | BlueMouth | None = None
        self.mouth_busy = threading.Event()   # рот говорит → будилка молчит
        self._built = False
        self._lock = threading.Lock()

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
                    device=str(v.get("stt_device", "cpu")),
                    ram_gb=float(prof.get("ram_gb") or 0.0),
                    use_gigaam=bool(v.get("stt_gigaam", True)),
                    language=_lang)
            if self.mouth is None:
                # v0.30.8: два движка озвучки — Kokoro-82M и Blue TTS v3.
                engine = str(v.get("tts_engine", "kokoro") or "kokoro").strip().lower()
                if engine == "bluetts":
                    # Blue TTS v3: 99M ONNX, 44.1 кГц, MOS 4.43/5.
                    # G2P через text_is_phonemes=True + noah/g2p_ru.py.
                    self.mouth = BlueMouth(
                        voice=str(v.get("tts_voice", "maya")),
                        length_scale=float(v.get("voice_length_scale", 0.95)),
                        sentence_silence=float(v.get("voice_sentence_silence", 0.12)),
                        speed=float(v.get("voice_speed", 1.0)))
                else:
                    # v0.30.6: Пайпер удалён полностью — только Kokoro-82M.
                    # Голоса: sveta (женский, основной), masha (женский, яркий),
                    # dima (мужской). Более естественный звук, не роботизированный.
                    # v0.31.0: ещё бленды alina/nadya/vera (Света+Маша) и живая
                    # отделка звука (voice_dsp), управляется voice.dsp.
                    # v0.32.0: конструкторы belka/mishutka/grom и (по желанию,
                    # voice.experimental_voices) гибриды «англ. тембр + ru».
                    self.mouth = KokoroMouth(
                        voice=str(v.get("tts_voice", "sveta")),
                        length_scale=float(v.get("voice_length_scale", 0.95)),
                        sentence_silence=float(v.get("voice_sentence_silence", 0.12)),
                        speed=float(v.get("voice_speed", 1.0)),
                        language=_lang,
                        dsp=bool(v.get("voice_dsp", True)),
                        experimental=bool(v.get("experimental_voices", False)))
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
            if isinstance(self.mouth, BlueMouth):
                blue_names = {k: d["label"] for k, d in BLUE_VOICES.items()}
                vname = blue_names.get(self.mouth.voice, self.mouth.voice)
                eng_name = "Blue TTS"
            else:
                # v0.32.0: имя из любого реестра (бленды, конструкторы, гибриды)
                vname = voice_label(self.mouth.voice)
                eng_name = "Kokoro"
            parts.append("рот: " + (f"{eng_name} «{vname}» готов" if self.mouth.ready
                                    else (f"нет ({self.mouth.failed})" if self.mouth.failed
                                          else f"{eng_name} «{vname}» (докачается при старте)")))
        return " · ".join(parts) if parts else "движок не собран"


ENGINE = Engine()

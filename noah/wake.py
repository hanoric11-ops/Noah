"""Будилка Ной (v0.17.0) — постоянные уши на имя «Ной», как у Алисы.

Хозяин: «команду ной услышал, другие слова нет… убери задержку
распознавания, и сделай лимит записи голоса, если он не слышит слов
более 5 секунд то подтверждает услышанное» и «пример тебе яндекс алиса,
она моментально слышит и распознает».

Как работает Алиса (по документации Yandex SpeechKit): микрофонный поток
режется на короткие фреймы, каждый фрейм по порогу тишины признаётся
«голос/тишина», из голосовых фреймов собираются фрагменты, которые тут же
уезжают в распознавание — поэтому отвечает мгновенно. Ровно это сделано
здесь, но полностью локально:

  • поток микрофона 16 кГц моно, фреймы по 30 мс;
  • энергетический VAD с адаптивным порогом шума (учится у комнаты);
  • фрагмент закрыт после паузы ~0,9 с → сразу распознавание
    (faster-whisper из noah/voice_engine.py, GPU — доли секунды);
  • в тексте фрагмента услышали «Ной» → «уши открыты»: копим команду;
  • команду завершаем, когда слов нет более voice.silence_finish_s
    (5 секунд — требование хозяина) или по потолку записи 30 с;
  • пока Ной сам говорит (рот занят) — микрофон глухой (анти-эхо),
    иначе Ной услышал бы своё имя из своих же фраз.

Всё локально и приватно: звук не покидает компьютер.
"""
from __future__ import annotations

import logging
import queue
import re
import threading
import time

log = logging.getLogger("noah.wake")

from noah import journal  # noqa: E402

_FRAME_MS = 30                    # фрейм VAD — как у SpeechKit (20–30 мс)
# v0.26.0: 0.9 с рвало фразу «Ной, который час?» на «не» + «который час»
# (живой замер 09.11: фрагмент 0.7 с, nsp 0.882 → отброшен как шум).
# 1.2 с склеивает слова, цена — +0.3 с к задержке ответа.
_SEG_SILENCE_S = 1.2              # пауза внутри фразы → фрагмент готов
_PREROLL_FRAMES = 12              # 360 мс до начала речи — не срезать начало
_NOISE_TGT = 100.0                # v0.23.0: цель автогейна (шум после гейна)
_GAIN_MAX = 8.0                   # потолок гейна — как у кнопки «Говорить»


def _lev1(a: str, b: str) -> bool:
    """Расстояние Дамерау-Левенштейна ≤ 1 для коротких слов."""
    if a == b:
        return True
    la, lb = len(a), len(b)
    if abs(la - lb) > 1:
        return False
    if la > lb:
        a, b, la, lb = b, a, lb, la
    i = j = diff = 0
    while i < la and j < lb:
        if a[i] == b[j]:
            i += 1
            j += 1
            continue
        diff += 1
        if diff > 1:
            return False
        if la < lb:
            j += 1
        elif la > lb:
            i += 1
        else:
            i += 1
            j += 1
    return True


_BARGE_STOP_WORDS = frozenset({
    "стоп", "стой", "хватит", "замолчи", "молчи",
    "тихо", "тише", "перестань", "прекрати", "остановись",
    "стопэ", "достаточно", "отмена", "stop", "quiet", "silence",
})


def is_barge_in_stop(text: str, wake_word: str = "ной") -> bool:
    """Короткая команда экстренной остановки голоса («Стоп!», «Ной, хватит!», «стоп алиса стоп»)."""
    toks = re.findall(r"[а-яёa-z0-9]+", str(text or "").lower())
    if not toks or len(toks) > 6:
        return False
    w = str(wake_word or "ной").strip().lower()
    stop_hits = [t for t in toks if t in _BARGE_STOP_WORDS]
    if not stop_hits:
        return False
    other_toks = [
        t for t in toks
        if t not in _BARGE_STOP_WORDS and t != w and not _lev1(t, w)
        and t not in ("эй", "ну", "а", "пожалуйста", "алиса", "алис", "все", "всё")
    ]
    # Если это короткая команда со стоп-словом (и не больше 2 лишних слов) — прерываем!
    return len(other_toks) <= 2


def _has_speech_energy(audio) -> bool:
    """Быстрая (<=0.2 мс) проверка: похож ли фрагмент на речь, а не ровный гул/тишину."""
    try:
        import numpy as np
        n = len(audio)
        if n < 3200:  # < 0.2 c
            return False
        rms_all = float(np.sqrt(np.mean(audio * audio)))
        if rms_all < 0.0025:
            return False
        win = 800  # 50 мс @ 16 кГц
        m = n // win
        if m < 4:
            return True
        frames = audio[:m * win].reshape(m, win)
        env = np.sqrt(np.mean(frames * frames, axis=1))
        lo = float(np.percentile(env, 20)) + 1e-5
        hi = float(np.percentile(env, 90))
        # Речь всегда имеет слоговую модуляцию (динамический разброс hi/lo >= 1.32) и ощутимый слоговой пик
        if hi < 0.0045 and rms_all < 0.004:
            return False
        return (hi / lo) >= 1.32 or hi >= 0.04
    except Exception:
        return True


class WakeListener:
    """Постоянное слушание: будим на имя, собираем команду, отдаём ядру.

    on_command(text) — команда распознана (может быть пустой — не расслышал).
    on_status(text)  — статусы для журнала и панели.
    on_partial(text) — промежуточный текст команды (живая строка в панели).
    """

    def __init__(self, on_command, on_status=None, on_partial=None,
                 input_device=None, cfg: dict | None = None, on_barge_in=None):
        v = (cfg or {}).get("voice", {}) if isinstance((cfg or {}).get("voice"), dict) else {}
        self._on_command = on_command
        self._on_status = on_status or (lambda s: None)
        self._on_partial = on_partial or (lambda s: None)
        self._on_barge_in = on_barge_in
        self._device = input_device
        self._word = str(v.get("wake_word", "ной")).strip().lower() or "ной"
        self._seg_silence_s = max(0.55, min(2.0, float(v.get("seg_silence_s", 0.95))))
        self._silence_finish = max(1.0, float(v.get("silence_finish_s", 2.0)))
        # v0.25.0: 30 с записи — это «висит и слушает шум»: за 30 с Whisper
        # набирал 244 символа бессмыслицы и Ной отвечал сам себе (журнал 09.11)
        self._max_record = max(5.0, float(v.get("max_record_s", 15.0)))
        # v0.25.0 «диалог как у Алисы»: после ответа Ноя уши остаются
        # открытыми N секунд — следующий вопрос можно задать БЕЗ имени
        self._followup_s = max(0.0, min(60.0, float(v.get("followup_s", 8.0))))
        self._followup_until = 0.0
        # v0.25.0: окно открывается с задержкой — хвост эха последнего слова
        # Ноя иначе попадал в follow-up и превращался в пустую команду
        self._followup_from = 0.0
        self._min_cmd_chars = max(1, int(v.get("min_command_chars", 2)))
        # v0.26.0: страховка имени. GigaAM-v3 отвечает за 0.1 с, но изредка
        # пишет «Ной» как «ноль…»; тогда один проход whisper с подсказкой
        # «Ной.» решает спор (2.3 с) — только для уверенной короткой речи.
        self._stt_fallback = bool(v.get("stt_fallback", True))
        # v0.24.0 «Тихий микрофон»: порог речи в единицах int16. Прежние 350
        # были недостижимы — живой замер микрофона хозяина (09.11) дал речь
        # 120–235 ед., то есть будилка была глуха ПОЛНОСТЬЮ. Берём 120
        # (порог настраивается в config.json: voice.min_voice_rms).
        self._min_voice_rms = max(40.0, float(v.get("min_voice_rms", 120.0)))
        # во сколько раз речь должна быть громче шума комнаты, чтобы считаться
        # речью (2.4 — «ощутимо громче шума», ниже — ловит шум)
        self._noise_factor = min(4.0, max(1.6, float(v.get("vad_noise_factor", 2.4))))
        # мягкий порог продолжения уже начатого фрагмента (тихие окончания слов)
        self._noise_hold = max(1.15, self._noise_factor * 0.6)
        self._q: "queue.Queue[bytes | None]" = queue.Queue(maxsize=4000)
        self._alive = False
        self._thread: threading.Thread | None = None
        self._stream = None
        self._sr = 16000
        self._rate = 16000
        self._name = ""
        self._dev_idx = None
        self._cooldown_t = 0.0
        # v0.23.0: автогейн — как у кнопки «Говорить». Журнал хозяина 31.10:
        # микрофон тихий (×3.8 поднимал только Listener), а у будилки гейна
        # не было — её порог 350 ед. не преодолевался и она молчала ВООБЩЕ.
        self._gain = 1.0                  # программный гейн, потолок ×8
        self._gain_logged = False
        # v0.26.0: диагностика «аудио вообще идёт?» — без неё молчание
        # будилки неотличимо от «микрофон не отдаёт кадры»
        self._audio_seen = False
        self._rms_peak = 0.0
        self._t_loud = 0.0
        self._ever_voiced = False
        self._t_start = 0.0
        self._t_diag = 0.0
        # v0.36.3 «Журнал без спама»: фрагменты и громкие звуки считаем и
        # пишем одной строкой раз в минуту. Раньше каждая секунда тишины
        # давала строку «фрагмент … текст пуст (nsp 0.0, alp 0.0)» — за
        # 4 минуты журнал хозяина вырос на сотню бесполезных строк, а
        # причина («речь есть, текста нет») в них тонула.
        self._empty_frags = 0
        self._empty_frag_s = 0.0
        self._nsp_seen: list[float] = []
        self._alp_seen: list[float] = []
        self._loud_n = 0
        self._t_loud_log = 0.0
        self._t_empty_log = 0.0

    # --------------------------------------------------------------- API
    @property
    def listening(self) -> bool:
        return self._alive

    def start(self) -> bool:
        if self._alive:
            return True
        try:
            import sounddevice as sd
        except Exception as e:                            # noqa: BLE001
            self._status(f"нет звуковой библиотеки sounddevice: {e}")
            return False
        idx, name = self._resolve_input()
        try:
            info = sd.query_devices(idx) if idx is not None \
                else sd.query_devices(kind="input")
            dev_rate = int(info.get("default_samplerate") or 16000)
            if dev_rate <= 0:
                dev_rate = 16000
            self._rate = dev_rate
            self._dev_idx = idx
            self._name = str(name or "дефолт")
            # v0.25.1: пробуем открыть поток СРАЗУ на 16 кГц. Раньше писали с
            # 44100 и ресемплили линейной интерполяцией без антиалиасинга —
            # высокие частоты (согласные «к», «т», «р») разваливались, и
            # Whisper слышал «готовы час» вместо «который час» (живой журнал
            # 09.11). MME/WASAPI конвертируют сами и качественно.
            stream = None
            last_err: Exception | None = None
            for rate in (16000, dev_rate):
                try:
                    stream = sd.InputStream(
                        samplerate=rate, channels=1, dtype="int16",
                        device=idx,
                        blocksize=max(1, int(rate * _FRAME_MS / 1000)),
                        callback=self._cb)
                    self._rate = rate
                    break
                except Exception as e:                    # noqa: BLE001
                    last_err = e
            if stream is None:
                raise last_err or RuntimeError("микрофон не открылся")
            self._stream = stream
            self._stream.start()
        except Exception as e:                            # noqa: BLE001
            self._stream = None
            self._status(f"микрофон для будилки не открылся: {e}")
            return False
        self._alive = True
        self._thread = threading.Thread(target=self._run, daemon=True,
                                        name="noah-wake")
        self._thread.start()
        self._t_start = time.time()
        self._t_diag = time.time()
        self._status(f"слушаю постоянно (будилка «{self._word}») — "
                     f"[{idx}] {self._name}, {self._rate} Гц, всё локально")
        return True

    def stop(self) -> None:
        self._alive = False
        try:
            self._q.put_nowait(None)
        except Exception:                                 # noqa: BLE001
            pass
        st = self._stream
        self._stream = None
        if st is not None:
            try:
                st.stop()
                st.close()
            except Exception:                             # noqa: BLE001
                pass

    def set_muted(self, muted: bool) -> None:
        """Анти-эхо: пока Ной говорит сам — будилка глухая."""
        from noah import voice_engine
        if muted:
            voice_engine.ENGINE.mouth_busy.set()
        else:
            voice_engine.ENGINE.mouth_busy.clear()

    def open_followup(self, seconds: float | None = None) -> None:
        """v0.25.0: открыть уши без имени на N секунд после ответа Ноя.

        Так работает Алиса: спросил — ответила — можешь сразу уточнять,
        не произнося имя. Вызывается после того, как рот закончил говорить.
        """
        sec = self._followup_s if seconds is None else float(seconds)
        if sec <= 0:
            return
        self._followup_until = time.time() + sec
        # 1.2 с тишины после рта: эхо последнего слова Ноя (USB-колонки,
        # реверберация комнаты) не должно попасть в команду
        self._followup_from = time.time() + 1.2
        journal.log("будилка", f"уши без имени {sec:.0f} с — можно продолжать "
                               f"разговор (как у Алисы)")

    # ------------------------------------------------------------ внутреннее
    def _resolve_input(self) -> tuple:
        # v0.24.0: ИМЯ микрофона надёжнее индекса (индексы PortAudio переезжают
        # при смене набора устройств — HDMI, телевизор, Voicemeeter)
        if isinstance(self._device, str) and self._device.strip():
            try:
                from noah.voice import find_device_by_name
                idx, name = find_device_by_name(self._device, "input")
                if idx is not None:
                    return idx, name
            except Exception:                             # noqa: BLE001
                pass
        if self._device not in (None, "", -1):
            try:
                import sounddevice as sd
                d = sd.query_devices(int(self._device))
                return int(self._device), str(d.get("name", ""))
            except Exception:                             # noqa: BLE001
                pass
        try:
            import sounddevice as sd
            d = sd.query_devices(kind="input")
            return int(d.get("index", 0)) or None, str(d.get("name", ""))
        except Exception:                                 # noqa: BLE001
            return None, ""

    def _cb(self, indata, frames, time_info, status) -> None:
        try:
            self._q.put_nowait(bytes(indata))
        except Exception:                                 # noqa: BLE001
            pass                                          # очередь полна —
                                                          # жертвууем кусок
    def _status(self, text: str) -> None:
        journal.log("будилка", str(text)[:200])
        try:
            self._on_status(str(text))
        except Exception:                                 # noqa: BLE001
            pass

    def _to_float(self, raw: bytes):
        import numpy as np
        a = np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0
        return a

    def _to_float_with_rms(self, raw: bytes):
        """Decode a 16 kHz PCM16 frame and compute its RMS in one native pass."""
        try:
            native_core = self._native_core_module
        except AttributeError:
            from noah import native_core
            self._native_core_module = native_core
        return native_core.pcm16le_to_float32_with_rms(raw)

    def _decode_frame(self, raw: bytes):
        """Return a 16 kHz float32 frame and its RMS in signed-16-bit units."""
        rate = int(self._rate)
        if rate == 16000:
            return self._to_float_with_rms(raw)
        try:
            native_core = self._native_core_module
        except AttributeError:
            from noah import native_core
            self._native_core_module = native_core
        if rate > 16000 and rate % 16000 == 0:
            return native_core.pcm16le_decimate_to_float32_with_rms(
                raw, rate // 16000,
            )
        if (rate > 0
                and native_core.native_status().get("io_pcm16le_resample_loaded")):
            return native_core.pcm16le_resample_linear_to_float32_with_rms(
                raw, rate, 16000,
            )

        import numpy as np
        pcm_bytes = raw[:len(raw) - (len(raw) % 2)]
        audio = self._resample(self._to_float(pcm_bytes), rate, 16000)
        rms = float(np.sqrt(np.mean(audio * audio)) * 32768.0) if len(audio) else 0.0
        return audio, rms

    def _resample(self, a, src: int, dst: int = 16000):
        import numpy as np
        m = len(a)
        if src == dst or m == 0:
            return a
        if src > dst and src % dst == 0:
            step = src // dst
            return np.asarray(a[::step], dtype=np.float32)
        n = max(1, int(round(m * dst / float(src))))
        cache = getattr(self, "_resample_cache", None)
        if cache is None:
            cache = {}
            self._resample_cache = cache
        key = (int(src), int(dst), m)
        pair = cache.get(key)
        if pair is None:
            pair = (np.linspace(0, m - 1, n), np.arange(m))
            if len(cache) > 8:
                cache.clear()
            cache[key] = pair
        idx, xp = pair
        return np.interp(idx, xp, a).astype(np.float32)

    _NO_META = {"text": "", "no_speech_prob": 1.0, "avg_logprob": -9.0,
                "seconds": 0.0}

    def _transcribe_meta(self, audio16k, backend: str | None = None) -> dict:
        """Распознать фрагмент и вернуть уверенность сегментов (v0.25.0).

        Уверенность нужна, чтобы шум не считался ни именем «Ной», ни
        командой: живой журнал 09.11 показал «команды» из 244 символов
        бессмыслицы, сгенерированные из шума комнаты.

        v0.26.0: backend="whisper" — принудительный проход Whisper, когда
        основной движок (GigaAM) не расслышал имя.

        v0.27.0: метод transcribe_pcm_meta теперь ЕСТЬ в noah/voice_engine.py
        (раньше был только на ПК хозяина — в репозитории уши молчали целиком).
        """
        import numpy as np
        try:
            from noah import voice_engine
            ears = voice_engine.ENGINE.ears
            if ears is not None:
                # v0.24.0: подсказка «Ной» — Whisper-small иначе слышит имя
                # как «Ну» / «Ну и» (живой тест 09.11)
                return ears.transcribe_pcm_meta(audio16k.astype(np.float32), 16000,
                                                prompt="Ной.", backend=backend)
            journal.error("будилка", "уши не собраны — перезапустите Ной",
                          exc=RuntimeError("ENGINE.ears is None"))
        except Exception as e:                            # noqa: BLE001
            journal.error("будилка", "распознавание недоступно", exc=e)
        return dict(self._NO_META)

    def _transcribe(self, audio16k) -> str:
        """Распознать фрагмент своим движком (faster-whisper) — только текст."""
        return str(self._transcribe_meta(audio16k).get("text") or "")

    @staticmethod
    def _normalize_segment(audio):
        """Выровнять громкость фрагмента по пику (v0.25.1).

        Раньше автогейн применялся ПОКАДРОВО с оглядкой на пик: на громком
        слоге усиление падало до ×1.0, на тихом росло до ×1.7. Whisper
        получал фрагмент с плавающей громкостью и терял слова («который
        час» → «готовы час», живой журнал 09.11). Считаем усиление один раз
        на весь фрагмент: тихий микрофон усиливается целиком, громкая речь
        не клиппится.
        """
        import numpy as np
        if not len(audio):
            return audio
        peak = float(np.max(np.abs(audio)))
        if peak < 1e-4 or peak >= 0.5:   # тишина / уже громко — не трогаем
            return audio
        return np.clip(audio * min(_GAIN_MAX, 0.9 / peak), -1.0, 1.0)


    # v0.24.0: Whisper-small регулярно слышит «Ной» как «Ну и» — живой тест
    # 09.11 на синтезированной фразе дал «Ну и скажи пожалуйста, который
    # час?» вместо «Ной, скажи пожалуйста, который час.». Поэтому для
    # дефолтного имени принимаем и фонетические варианты, а биграмму
    # «ну и» / «ну эй» — ТОЛЬКО в начале фразы (иначе «ну и что» будило бы
    # Ноя на ровном месте).
    _WAKE_ALIASES = ("ной", "ноя", "ною", "най", "ней", "нуй", "нои", "нуи")

    @classmethod
    def wake_in_text(cls, text: str, word: str) -> int:
        """Позиция слова-будильника в тексте (-1 — нет). Нечувствительно
        к опечаткам распознавания (расстояние ≤ 1 для слов из 3–5 букв)."""
        t = str(text or "").lower()
        if not t or not word:
            return -1
        tokens = re.findall(r"[а-яёa-z]+", t)
        variants = set(cls._WAKE_ALIASES) | {word}
        for i, tk in enumerate(tokens):
            if tk in variants:
                return i
            if 3 <= len(tk) <= 5 and abs(len(tk) - len(word)) <= 1 \
                    and _lev1(tk, word):
                return i
        if word == "ной" and len(tokens) >= 3 and tokens[0] == "ну" \
                and tokens[1] in ("и", "эй", "ей", "э"):
            return 1                     # «ну и …» = «Ной, …»
        # v0.26.0: GigaAM-v3 (CTC, без подсказки «Ной.») слышит имя как
        # «но й …» или «ноль, …» — живые замеры 09.11: «но й который час»,
        # «ноль открой блокнот». Принимаем ТОЛЬКО в начале фразы: «но» и
        # «ноль» сами по себе — обычные слова, и в середине это не обращение.
        # v0.27.0: «ноль» добавлен ЯВНО (раньше только обещался в комментарии:
        # расстояние Левенштейна «ноль»→«ной» равно 2 — фильтр ≤1 его не пускал).
        if word == "ной" and len(tokens) >= 2 and tokens[0] in ("но", "ну") \
                and tokens[1] in ("й", "я", "е", "и"):
            return 0                     # «но й …» / «но и …» = «Ной, …»
        if word == "ной" and tokens and tokens[0] == "ноль":
            return 0                     # «ноль …» (GigaAM) = «Ной, …»
        return -1

    # v0.26.0: GigaAM (CTC без подсказки) пишет «Ной» ДВУМЯ словами —
    # «но и …», «но й …». Срезать имя из команды нужно тоже двумя.
    _NAME_PAIRS = frozenset({("ну", "и"), ("но", "и"), ("но", "й"),
                             ("ну", "й"), ("но", "я"), ("но", "е"),
                             ("на", "й"), ("но", "э")})

    @classmethod
    def has_wake_hint(cls, text: str, word: str) -> bool:
        """Быстрая проверка: есть ли шанс, что GigaAM исказила имя-будильник.

        Исключает холостой запуск тяжёлого второго прохода Whisper на любой
        посторонней речи в комнате (экономит 2–3 с CPU на каждой реплике).
        """
        toks = re.findall(r"[а-яёa-z]+", str(text or "").lower())
        if not toks:
            return False
        w = str(word or "ной").strip().lower()
        if len(toks) <= 2:
            return True
        if w == "ной":
            first = toks[0]
            if len(first) <= 5 and (
                first.startswith(("н", "м", "л", "р", "д", "о", "э"))
                or first.endswith(("ой", "ей", "ай", "ну", "но"))
            ):
                return True
            if len(toks) >= 2 and toks[1] in ("ой", "и", "й", "но", "ну"):
                return True
            return False
        return any(tk.startswith(w[:1]) or (len(tk) <= 5 and _lev1(tk[:len(w)], w)) for tk in toks[:2])

    @classmethod
    def name_span(cls, text: str, word: str) -> int:
        """Сколько слов в начале фразы занимает имя («но и …» — два, иначе 1/0)."""
        toks = re.findall(r"[а-яёa-z0-9]+", str(text or "").lower())
        if len(toks) >= 2 and (toks[0], toks[1]) in cls._NAME_PAIRS:
            return 2
        pos = cls.wake_in_text(text, word)
        return pos + 1 if pos >= 0 else 0

    @classmethod
    def is_dribble(cls, text: str) -> bool:
        """Дребезг/самоэхо распознавания: «Ной. Ной. Ной. …» — не обращение.

        Журнал хозяина (09.11, 22:48): Whisper на шуме «услышал» 14 «Ной»
        подряд, будилка приняла это за обращение и открыла уши в пустоту.
        Если ≥60% слов фразы — одно и то же слово (или фраза целиком из
        одного слова ≥4 раз), это не живая речь.
        """
        toks = re.findall(r"[а-яёa-z0-9]+", str(text or "").lower())
        if len(toks) < 4:
            return False
        top = max(toks.count(t) for t in set(toks))
        return top / len(toks) >= 0.6

    @staticmethod
    def _debris(text: str) -> bool:
        """УСТАРЕЛО (v0.26.1): дубль is_dribble с другим порогом.

        Оставлена ТОЛЬКО ради совместимости старых вызовов; новый код
        использует is_dribble(). Логика — та же: фраза почти целиком из
        одного повторённого слова — это шум/самоэхо, а не обращение.
        """
        return WakeListener.is_dribble(text)

    def wake_ok(self, text: str) -> bool:
        """Имя — это ОБРАЩЕНИЕ, а не случайное слово (v0.25.0).

        «Ной, …» / «Ну и, …» — да. «в НЕЙ что-то есть», «НАЙди файл» —
        нет: короткие алиасы (ней/най/нуй/нои/нуи) принимаются только
        ПЕРВЫМ словом фразы, остальные — не дальше четвёртого.
        """
        # v0.26.1: один фильтр дребезга на весь модуль (было два дубля —
        # _debris и is_dribble с разными порогами и одной и той же целью)
        if self.is_dribble(text):
            return False
        pos = self.wake_in_text(text, self._word)
        if pos < 0 or pos > 3:
            return False
        if pos == 0:
            return True
        tokens = re.findall(r"[а-яёa-z]+", str(text or "").lower())
        if pos < len(tokens) and tokens[pos] in ("ней", "най", "нуй", "нои", "нуи"):
            return False
        return True

    def _flush_empty_frags(self) -> None:
        """Одна честная строка про «фрагменты без текста» (v0.36.3).

        Пишем не «фрагмент пуст» на каждую секунду тишины, а сводку:
        сколько фрагментов, их суммарная длина и средняя уверенность
        распознавания. Именно эта строка объясняет, ПОЧЕМУ Ной не слышит:
          • nsp высокий (≈0.6+)  — в микрофон идёт тишина/шум;
          • nsp ~0, alp ≈ 0.0    — аудио есть, но распознавание пустое
                                   (тихий микрофон, не тот язык модели).
        """
        if not self._empty_frags:
            self._t_empty_log = time.time()
            return
        n = self._empty_frags
        nsp = (sum(self._nsp_seen) / len(self._nsp_seen)) if self._nsp_seen else 0.0
        alp = (sum(self._alp_seen) / len(self._alp_seen)) if self._alp_seen else 0.0
        hint = ""
        if nsp >= 0.6:
            hint = " — похоже, в микрофон идёт тишина/шум"
        elif abs(alp) < 0.2:
            hint = (" — звук есть, а текста нет: микрофон тихий или модель "
                    "слушает не тот язык (Настройки → язык голоса «ru»)")
        journal.log("будилка",
                    f"фрагменты без текста: {n} за минуту, "
                    f"суммарно {self._empty_frag_s:.1f} с, "
                    f"nsp {nsp:.2f}, alp {alp:.2f}{hint}")
        self._empty_frags = 0
        self._empty_frag_s = 0.0
        self._nsp_seen = []
        self._alp_seen = []
        self._t_empty_log = time.time()

    def _run(self) -> None:
        import numpy as np
        from noah import voice_engine
        frame_bytes = None
        noise = None                      # v0.23.0: старт от реального шума комнаты
        abs_min = self._min_voice_rms
        preroll: list = []
        seg: list = []                    # текущий фрагмент (float16k)
        seg_voice = False
        seg_raw_voiced_frames = 0
        seg_silence_frames = 0
        hangover = 0
        state = "idle"                    # idle | command
        cmd_audio: list = []              # фрагменты команды (float16k)
        cmd_texts: list = []
        cmd_voice_t = 0.0
        cmd_silence_frames = 0            # тишина в АУДИО-фреймах (не по часам)
        cmd_started_t = 0.0
        cooldown = 0.0
        frame_s = _FRAME_MS / 1000.0
        barge_seg: list = []
        barge_voice = False
        barge_sil_frames = 0
        barge_last_probe_t = 0.0
        was_mouth_busy = False
        last_mouth_busy_t = 0.0

        transcribe_meta = lambda a: self._transcribe_meta(a)  # noqa: E731

        def confident(meta: dict, max_nsp: float, min_alp: float) -> bool:
            """Речь это или шум? v0.25.0 — по уверенности Whisper."""
            return (float(meta.get("no_speech_prob") or 0.0) <= max_nsp
                    and float(meta.get("avg_logprob") or -9.0) >= min_alp)

        def close_segment() -> None:
            nonlocal seg, seg_voice, seg_raw_voiced_frames, seg_silence_frames, hangover
            nonlocal cmd_audio, cmd_texts, cmd_voice_t, cmd_started_t
            nonlocal state, cmd_silence_frames, cooldown
            audio = np.concatenate(seg) if len(seg) > 1 else (seg[0] if seg else None)
            raw_voiced_n = seg_raw_voiced_frames
            seg, seg_voice, seg_raw_voiced_frames, seg_silence_frames, hangover = [], False, 0, 0, 0
            if audio is None or len(audio) < int(16000 * 0.15):
                return                    # короче 150 мс — не речь
            if self._alive is False or time.time() < cooldown:
                return
            # Отсечка единичных коротких щелчков (< 4 активных кадров ~120 мс) в тишине —
            # экономит CPU/GPU от холостых прогонов GigaAM на стуке клавиш/мыши.
            if state == "idle" and raw_voiced_n < 4:
                return
            # Быстрая отсечка ровного шума/вентилятора до запуска STT (экономит CPU)
            if state == "idle" and not _has_speech_energy(audio):
                self._empty_frags += 1
                self._empty_frag_s += len(audio) / 16000.0
                return
            # v0.25.1: громкость фрагмента выравниваем ЦЕЛИКОМ (было: покадрово)
            audio = self._normalize_segment(audio)
            meta = transcribe_meta(audio)
            text = str(meta.get("text") or "").strip()
            # Если Ной недавно говорил или в паузе между фразами, команда «стоп» даже без имени
            # должна мгновенно сработать как barge-in, а не падать в «слышал без имени: стоп».
            if (state == "idle" and self._on_barge_in is not None
                    and text and confident(meta, 0.80, -1.25)
                    and is_barge_in_stop(text, self._word)
                    and (time.time() - last_mouth_busy_t <= 10.0 or time.time() < self._followup_until)):
                journal.log("будилка", f"голосовой перебой в паузе (стоп): «{text[:60]}»")
                cooldown = time.time() + 0.5
                try:
                    self._on_barge_in(text)
                except Exception as _be:  # noqa: BLE001
                    journal.error("будилка", "ошибка barge-in", exc=_be)
                return
            # v0.26.0: видно, ЧТО будилка слышит вместо имени — иначе
            # «не слышит Ной» невозможно отличить от «слышит другое»
            if state == "idle" and len(audio) >= int(16000 * 0.4):
                if text and not self.wake_ok(text):
                    journal.log("будилка", f"слышал без имени: «{text[:80]}» "
                                           f"(nsp {meta.get('no_speech_prob')}, "
                                           f"alp {meta.get('avg_logprob')}, "
                                           f"{len(audio) / 16000.0:.1f} с)")
                elif not text:
                    # v0.36.3: копим и пишем сводкой раз в минуту
                    self._empty_frags += 1
                    self._empty_frag_s += len(audio) / 16000.0
                    try:
                        self._nsp_seen.append(float(meta.get("no_speech_prob") or 0.0))
                        self._alp_seen.append(float(meta.get("avg_logprob") or 0.0))
                    except Exception:                          # noqa: BLE001
                        pass
                    if time.time() - self._t_empty_log > 60.0:
                        self._flush_empty_frags()
            if state == "idle":
                # v0.26.0: страховка имени вторым движком (voice.stt_fallback):
                # уверенная КОРОТКАЯ речь, где имени нет, — один проход whisper
                # с подсказкой «Ной.». Только когда основной движок — GigaAM
                # (у Whisper подсказка уже в первом проходе). Шум отсекает
                # confident(), длинную речь — лимит 3.5 с.
                _ears = None
                try:
                    from noah import voice_engine as _ve
                    _ears = _ve.ENGINE.ears
                except Exception:                         # noqa: BLE001
                    _ears = None
                _giga = bool(getattr(_ears, "_use_gigaam", lambda: False)())
                _dur_s = len(audio) / 16000.0
                if (text and _giga and self._stt_fallback and not self.wake_ok(text)
                        and confident(meta, 0.55, -1.0)
                        and 0.3 <= _dur_s <= 2.4
                        and self.has_wake_hint(text, self._word)):
                    try:
                        meta2 = self._transcribe_meta(audio, backend="whisper")
                        t2 = str(meta2.get("text") or "").strip()
                        if t2 and self.wake_ok(t2):
                            text, meta = t2, meta2
                            self._status("имя не расслышал первый движок — "
                                         f"второй проход: «{t2[:60]}»")
                    except Exception as e:                    # noqa: BLE001
                        journal.error("будилка", "второй проход не удался", exc=e)
                # v0.25.0+: будилка срабатывает ТОЛЬКО по имени «Ной»
                # (или внутри явного follow-up окна после ответа Ноя),
                # чтобы фоновая речь и шум комнаты не запускали команды сами.
                if (text and self.wake_ok(text) and confident(meta, 0.55, -1.0)
                        and not self.is_dribble(text)):
                    toks = re.findall(r"[а-яёa-z0-9]+", text.lower())
                    skip = self.name_span(text, self._word)
                    rest = toks[skip:] if skip else toks
                    if not rest:
                        # Позвали без команды: «Ной!» — ждём продолжение,
                        # а пустую команду в мозг не отправляем
                        self._followup_until = time.time() + 5.0
                        self._followup_from = 0.0
                        self._status("услышал имя без команды — слушаю продолжение")
                        return
                    state = "command"
                    # текст будильного фрагмента — уже часть команды
                    # («ной включи музыку» → в конце срежем имя)
                    cmd_audio, cmd_texts = [audio], [text]
                    cmd_silence_frames = 0
                    cmd_started_t = cmd_voice_t = time.time()
                    self._status(f"услышал «{self._word}» в «{text[:60]}» — "
                                 f"открываю уши")
                    self._on_partial("")
                elif text and time.time() >= self._followup_from \
                        and time.time() < self._followup_until \
                        and confident(meta, 0.55, -0.95) \
                        and not self.is_dribble(text) \
                        and (len(re.findall(r"[а-яёa-z0-9]+", text.lower())) >= 2
                             or len(audio) >= int(16000 * 1.2)):
                    # v0.25.0 «как Алиса»: после ответа Ноя можно говорить
                    # без имени — фраза сразу становится командой
                    state = "command"
                    cmd_audio, cmd_texts = [audio], [text]
                    cmd_silence_frames = 0
                    cmd_started_t = cmd_voice_t = time.time()
                    self._followup_until = 0.0
                    self._status(f"продолжаем разговор (без имени): «{text[:60]}»")
                    self._on_partial(text[:200])
                return
            # ---- state == command: фрагмент команды
            cmd_audio.append(audio)
            if text and confident(meta, 0.60, -1.0):
                cmd_texts.append(text)
                joined = " ".join(cmd_texts)
                self._on_partial(joined[:200])
                cmd_voice_t = time.time()      # последний РАСПОЗНАННЫЙ текст

        def finish_command() -> None:
            nonlocal state, cmd_audio, cmd_texts, cooldown
            if seg:                       # недозакрытый хвост — дослушать
                close_segment()
            state = "idle"
            # v0.25.1: 1.5 с «глухоты» после команды съедали начало следующей
            # фразы. Эхо рта отсекается отдельно (_followup_from +1.2 с).
            cooldown = time.time() + 0.8
            text = " ".join(cmd_texts).strip()
            total_s = sum(len(a) for a in cmd_audio) / 16000.0
            cmd_audio, cmd_texts = [], []
            # снять будильник с начала фразы: «ной открой браузер» → «открой …»
            toks = re.findall(r"[а-яёa-z0-9]+", text.lower())
            cut = 0
            for i, tk in enumerate(toks[:4]):
                if tk == self._word or (3 <= len(tk) <= 5
                                        and _lev1(tk, self._word)):
                    cut = i + 1
                elif cut and tk in ("эй", "ну", "а", "нука"):
                    # v0.25.0: «а»/«ну» срезаем ТОЛЬКО после имени —
                    # иначе follow-up «а какая погода» терял первое слово
                    cut = i + 1
                else:
                    break
            if cut:
                words = re.findall(r"\S+", text)
                text = " ".join(words[cut:]).strip(" ,.!?-–—")
            elif self.name_span(text, self._word) == 2:
                # v0.25.0/v0.26.0: «Ну и …» (Whisper) и «но и …» (GigaAM) —
                # это «Ной, …» из двух слов: срезаем оба
                words = re.findall(r"\S+", text)
                text = " ".join(words[2:]).strip(" ,.!?-–—")
            # v0.25.0: «а», «ну», «и» после среза — это не команда
            if len(re.sub(r"[^а-яёa-z0-9]", "", text.lower())) < self._min_cmd_chars:
                text = ""
            # v0.26.1: дребезг/самоэхо. В журнале 09.11 живой случай «Ной, Ной,
            # Ной, Ной…» ×14 — Whisper так слышит тишину/эхо рта. Такая
            # «команда» уходила в мозг, и Ной отвечал невпопад. Если все слова
            # одинаковы и их три и больше — это не речь, а шум.
            word_toks = re.findall(r"[а-яёa-z0-9]+", text.lower())
            if len(word_toks) >= 3 and len(set(word_toks)) == 1:
                journal.log("будилка", f"дребезг отброшен: «{text[:60]}»")
                text = ""
            # v0.27.0 «Уши без галлюцинаций»: ФИНАЛЬНЫЕ ВОРОТА валидатора
            # (noah/voice_engine.validate_text). Даже проскочившая мимо VAD и
            # уверенности фантазия тишины («Продолжение следует», «Субтитры
            # сделал…»), латиница вместо русской речи или эхо до мозга не
            # доходят. Как у Алисы: лучше «не расслышал», чем выдумка.
            if text:
                try:
                    from noah import voice_engine as _ve
                    _w_lang = str(getattr(self, "_lang", "") or "")
                    if not _w_lang:
                        try:
                            from noah.i18n import get_language as _get_lang
                            _w_lang = _get_lang()
                        except Exception:
                            _w_lang = "ru"
                    _ok, _reason, _clean = _ve.validate_text(text, min_chars=2, language=_w_lang)
                    if not _ok:
                        journal.log("будилка",
                                    f"команда отброшена валидатором: {_reason}: "
                                    f"«{text[:60]}»")
                        text = ""
                except Exception as _ve_err:              # noqa: BLE001
                    journal.log("будилка", f"валидатор недоступен "
                                           f"({_ve_err}) — пропускаю как есть")
            journal.log("будилка", f"команда готова ({total_s:.1f} с аудио, "
                                   f"{len(text)} симв.): «{text[:120]}»")
            if text:
                try:
                    from noah.voice_director import get_latency_profiler
                    _lp = get_latency_profiler()
                    _lp.begin_turn(text_hint=text[:80])
                    _lp.mark("stt_done", text_hint=text[:80])
                except Exception:
                    pass
            try:
                self._on_command(text)
            except Exception as e:                        # noqa: BLE001
                journal.error("будилка", "обработчик команды упал", exc=e)

        while self._alive:
            try:
                raw = self._q.get(timeout=0.25)
            except queue.Empty:
                raw = None
            if raw is None:
                continue
            if not self._audio_seen:
                self._audio_seen = True
                journal.log("будилка", f"аудио с микрофона пошло: "
                                       f"{len(raw)} байт/кадр, {self._rate} Гц")
            if frame_bytes is None:
                frame_bytes = max(64, int(self._rate * _FRAME_MS / 1000)) * 2
            a, frame_rms = self._decode_frame(raw)
            # Пока рот занят: обычные команды не слушаем (анти-эхо), но ловим явный перебой «Стоп / Хватит!»
            if voice_engine.ENGINE.mouth_busy.is_set():
                was_mouth_busy = True
                last_mouth_busy_t = time.time()
                if self._on_barge_in is not None:
                    b_rms = frame_rms
                    b_noise = noise if noise is not None else max(b_rms, 5.0)
                    b_thr = max(b_noise * max(min(self._noise_factor, 2.2), 1.9), abs_min * 0.80)
                    if b_rms > b_thr:
                        if not barge_voice:
                            barge_voice = True
                            barge_seg = list(preroll[-6:])
                        barge_seg.append(a)
                        barge_sil_frames = 0
                    elif barge_voice:
                        barge_sil_frames += 1
                        barge_seg.append(a)
                    else:
                        preroll.append(a)
                        if len(preroll) > _PREROLL_FRAMES:
                            preroll.pop(0)
                    barge_len_s = sum(len(x) for x in barge_seg) / 16000.0
                    now_b = time.time()
                    should_probe = barge_voice and (
                        barge_sil_frames * frame_s >= 0.24
                        or (barge_len_s >= 0.50 and (now_b - barge_last_probe_t) >= 0.34)
                        or barge_len_s >= 1.25
                    )
                    if should_probe:
                        barge_last_probe_t = now_b
                        b_audio = np.concatenate(barge_seg) if len(barge_seg) > 1 else barge_seg[0]
                        if barge_sil_frames * frame_s >= 0.24 or barge_len_s >= 1.25:
                            barge_seg, barge_voice, barge_sil_frames = [], False, 0
                        if len(b_audio) >= int(16000 * 0.25):
                            try:
                                b_audio = self._normalize_segment(b_audio)
                                b_meta = transcribe_meta(b_audio)
                                b_text = str(b_meta.get("text") or "").strip()
                                if b_text and confident(b_meta, 0.78, -1.35) and is_barge_in_stop(b_text, self._word):
                                    journal.log("будилка", f"голосовой перебой (стоп): «{b_text[:60]}»")
                                    barge_seg, barge_voice, barge_sil_frames = [], False, 0
                                    voice_engine.ENGINE.mouth_busy.clear()
                                    cooldown = time.time() + 0.45
                                    try:
                                        self._on_barge_in(b_text)
                                    except Exception as _be:  # noqa: BLE001
                                        journal.error("будилка", "ошибка barge-in", exc=_be)
                            except Exception:
                                pass
                continue
            if was_mouth_busy:
                was_mouth_busy = False
                barge_seg, barge_voice, barge_sil_frames = [], False, 0
                preroll.clear()
                cooldown = max(cooldown, time.time() + 0.35)
            # v0.24.0 «Тихий микрофон»: РЕШЕНИЕ «речь/шум» считаем по СЫРОМУ
            # сигналу, а автогейн применяем только к тому, что уедет в Whisper.
            # Раньше гейн стоял ДО порога, и усиленная тишина объявляла себя
            # речью: на живой записи хозяина 09.11 «речью» оказались 97 %
            # кадров (шум 51–66 ед. × гейн 3.4 > порог 120).
            raw_a = a
            rms = frame_rms
            # v0.25.1: в Whisper уходит СЫРОЙ фрагмент, а громкость выравнивает
            # _normalize_segment() на целом фрагменте. Покадровый гейн с
            # оглядкой на пик «дышал» (×1.0 на громком слоге, ×1.7 на тихом)
            # и Whisper терял слова. self._gain теперь только телеметрия.
            a = raw_a
            if noise is None:
                # стартуем от РЕАЛЬНОГО шума комнаты, а не с потолка
                noise = max(rms, 5.0)
            # двойной порог: начать фрагмент — строже, продолжить — мягче
            thr_launch = max(noise * self._noise_factor, abs_min)
            thr_hold = max(noise * self._noise_hold, abs_min * 0.6)
            voiced = rms > (thr_hold if seg_voice else thr_launch)
            # v0.26.0: пик за минуту — видно, доходит ли звук до будилки
            if rms > self._rms_peak:
                self._rms_peak = rms
            if rms > 800.0 and time.time() - self._t_loud > 10.0:
                self._t_loud = time.time()
                self._loud_n += 1
                if time.time() - self._t_loud_log > 60.0:
                    self._t_loud_log = time.time()
                    journal.log("будилка", f"громкие звуки: {self._loud_n} за "
                                           f"минуту, последний rms {rms:.0f} "
                                           f"(порог {thr_launch:.0f}, "
                                           f"шум {noise:.0f})")
                    self._loud_n = 0
            if not voiced and not seg_voice:
                # Двустороннее сглаживание по не-речевым кадрам с безопасным полом,
                # чтобы noise не проваливался в ноль (вызывая ложный гейн x6-x8).
                noise = max(14.0, noise * 0.96 + min(rms, thr_launch) * 0.04)
                # --- автогейн: тянем услышанный шум к цели ~100 ед. ---
                raw_noise = noise            # v0.24.0: шум уже в сырых единицах
                if raw_noise > 0.5:
                    tgt = max(1.0, min(_GAIN_MAX, _NOISE_TGT / raw_noise))
                    self._gain = self._gain * 0.90 + tgt * 0.10
                if self._gain > 1.3 and not self._gain_logged:
                    self._gain_logged = True
                    self._status(f"микрофон тихий — поднял громкость "
                                 f"×{self._gain:.1f} (локально, без искажений)")
            if voiced:
                self._ever_voiced = True
            # v0.23.0: телеметрия живости — раз в минуту, пока речи не было.
            # Если будилка молчит, в журнале хозяина видно, ЧТО она слышит:
            # шум/порог/гейн — диагноз ставится без гаданий
            if time.time() - self._t_diag >= 60.0:
                self._t_diag = time.time()
                mins = max(0.0, (time.time() - (self._t_start or time.time())) / 60)
                heard = "речь была" if self._ever_voiced else "речи пока не было"
                self._status(f"слушаю ({mins:.0f} мин): шум {noise:.0f}, "
                             f"порог {thr_launch:.0f}, гейн ×{self._gain:.1f}, "
                             f"{state}, {heard}, пик {self._rms_peak:.0f}")
                self._rms_peak = 0.0
                self._flush_empty_frags()
            if voiced:
                hangover = 6              # 180 мс мостик через микропаузы
                seg_raw_voiced_frames += 1
                if state == "command":
                    # v0.25.0: cmd_voice_t — время ПОСЛЕДНЕГО РАСПОЗНАННОГО
                    # текста, а не «громкого кадра». Иначе постоянный шум
                    # (вентилятор, ТВ) вечно продлевал команду до 30 секунд.
                    cmd_silence_frames = 0
                if not seg_voice:
                    seg_voice = True
                    seg = list(preroll)   # начало фразы не срезаем
            else:
                if state == "command":
                    cmd_silence_frames += 1
                if hangover > 0:
                    hangover -= 1
                    voiced = hangover > 0
                if seg_voice and not voiced:
                    seg_silence_frames += 1
                    if seg_silence_frames >= int(self._seg_silence_s / frame_s):
                        close_segment()
            if seg_voice and voiced:
                seg_silence_frames = 0
                seg.append(a)
                # В режиме ожидания имени «Ной» не копим 25-секундные фоновые разговоры:
                # закрываем фрагмент на 4.5 с, экономя CPU и убирая ложный STT-спам.
                if state == "idle" and (len(seg) * frame_s) >= 4.5:
                    close_segment()
            if not seg_voice:
                preroll.append(a)
                if len(preroll) > _PREROLL_FRAMES:
                    preroll.pop(0)
            # лимиты команды (v0.25.0): тишина — И по фреймам, И по часам
            # с последнего РАСПОЗНАННОГО текста. Второе важно: постоянный
            # шум держит VAD «громким», и команда раньше собиралась до 30 с,
            # превращая шум в 244 символа бессмыслицы (живой журнал 09.11).
            if state == "command":
                silent_s = cmd_silence_frames * frame_s
                total_s = sum(len(x) for x in cmd_audio) / 16000.0 + len(seg) * frame_s
                no_text_s = time.time() - cmd_voice_t
                if (silent_s >= self._silence_finish
                        or total_s >= self._max_record
                        or no_text_s >= self._silence_finish + 1.0):
                    finish_command()

"""Голос Ной (v0.36.4) — свой голос: Blue TTS v3 (рот) + GigaAM/whisper (уши).

Всё локально, бесплатно, БЕЗ pip и БЕЗ стороннего сервера:
  • Speaker — озвучка (TTS): наш движок (noah/voice_engine.py) синтезирует
    фразу локальным TTS на процессоре (Blue TTS v3, 44,1 кГц, 15 голосов,
    ноль видеопамяти) и играет на выбранном устройстве. Работает
    в фоновом потоке-очереди: интерфейс никогда не ждёт, фразы не
    дублируются подряд, текущую фразу можно перебить. Куски по предложениям:
    Ной начинает говорить сразу, а не после всего ответа.
  • Listener — голосовой ввод (STT): кнопка «Говорить» — режим рации:
    нажал → говоришь → отпустил. Запись микрофона (sounddevice) →
    WAV 48 кГц → faster-whisper в нашем процессе → текст в диалог.

v0.20.0: запасной путь «сервер Voicebox» УДАЛЁН из тракта — он один
держал ~10,5 ГБ видеопамяти и был источником сбоев загрузки моделей.
Если движок недоступен (не распакованы колёса ушей) — Ной честно скажет
об этом в тосте и в журнале, молчаливых падений нет.

Никакой телеметрии: звук не покидает компьютер.
"""
from __future__ import annotations

import logging
import os
import queue
import re
import sys
import threading
import time
import uuid
import wave
from pathlib import Path

log = logging.getLogger("noah.voice")

from noah import journal  # noqa: E402  — чёрный ящик
from noah.voice_engine import split_sentences  # noqa: E402  — куски для рта


def _engine():
    """Наш движок речи (v0.17.0) или None, если хозяин его выключил."""
    try:
        from noah.voice_engine import ENGINE
        return ENGINE
    except Exception:                                 # noqa: BLE001
        return None


def _ensure_built(kind: str = "mouth") -> None:
    """v0.20.0: ленивая самосборка движка (рот/уши) в ЛЮБОМ процессе.

    Панель — отдельный процесс от ядра; каждый собирает движок сам.
    Сборка дешёвая (объекты + фоновая докачка файлов), блокирует редко.
    """
    eng = _engine()
    if eng is None:
        return
    if kind == "mouth" and getattr(eng, "mouth", None) is None:
        try:
            from noah import config as _cfg
            eng.build(_cfg.load())
        except Exception:                             # noqa: BLE001
            pass
    elif kind == "ears" and getattr(eng, "ears", None) is None:
        try:
            from noah import config as _cfg
            eng.build(_cfg.load())
        except Exception:                             # noqa: BLE001
            pass


def _normalize_gain(arr):
    """Тихий микрофон — поднять громкость локально (без искажений, с потолком).

    Не усиливает тихий фоновый шум (ниже ~65 ед. int16), чтобы не превращать
    дыхание/вентилятор в «речь», и ограничивает усиление до ×4.0.
    """
    try:
        import numpy as np
        a = np.asarray(arr, dtype=np.float32)
        rms = float(np.sqrt(np.mean(a * a))) if a.size else 0.0
        if 0.002 <= rms < 0.006:               # ~65..200 ед. int16
            gain = min(4.0, 0.02 / max(rms, 1e-6))
            if gain > 1.3:
                journal.log("голос", f"микрофон тихий — поднял громкость "
                                     f"×{gain:.1f} (локально, без искажений)")
                return np.clip(a * gain, -1.0, 1.0).astype(np.float32)
        return a
    except Exception:                                 # noqa: BLE001
        return arr

# ------------------------------------------------------------------ утилиты

_EMOJI_RE = re.compile(
    "[\U0001F000-\U0001FAFF\U00002600-\U000027BF\U0001F1E6-\U0001F1FF\u2190-\u21FF"
    "\u2300-\u23FF\u25A0-\u25FF\u2600-\u26FF\u2700-\u27BF\uFE0F\u200D]+")
_CODE_BLOCK_RE = re.compile(r"```[\s\S]*?(?:```|$)")
_MD_LINK_RE = re.compile(r"\[([^\]]+)\]\((?:https?://|mailto:|/)[^)]*\)")
_ANGLE_URL_RE = re.compile(r"<(https?://[^>]+)>")
_URL_RE = re.compile(r"https?://([^\s<>\"'()]+)")
_TABLE_SEP_RE = re.compile(r"(?m)^\s*\|?(?:\s*:?-{2,}:?\s*\|)+\s*:?-{2,}:?\s*\|?\s*$")
_MD_RE = re.compile(r"[*_`#>~\[\]|]+")
_WS_RE = re.compile(r"\s+")


def _url_to_host(match: re.Match) -> str:
    raw = match.group(1)
    trail = ""
    while raw and raw[-1] in ".,!?;:":
        trail = raw[-1] + trail
        raw = raw[:-1]
    host = raw.split("/", 1)[0].split("?", 1)[0].split("#", 1)[0]
    if host.lower().startswith("www."):
        host = host[4:]
    return (host or "ссылка") + trail


def clean_for_speech(text: str) -> str:
    """Текст для рта: без кода, таблиц, длинных URL, эмодзи, разметки и тегов эмоций."""
    t = str(text or "")
    try:
        from noah.voice_director import strip_voice_markers
        t = strip_voice_markers(t)
    except Exception:
        pass
    t = _CODE_BLOCK_RE.sub(" ", t)
    t = _MD_LINK_RE.sub(r"\1", t)
    t = _ANGLE_URL_RE.sub(r"\1", t)
    t = _URL_RE.sub(_url_to_host, t)
    t = _TABLE_SEP_RE.sub(" ", t)
    t = _EMOJI_RE.sub(" ", t)
    t = re.sub(r"\[(?:✓|✖|ok|ok:|—)[^\]]*\]", " ", t, flags=re.IGNORECASE)
    t = _MD_RE.sub(" ", t)
    t = t.replace("№", "номер ").replace("→", " — ").replace("%", " процентов")
    t = _WS_RE.sub(" ", t).strip()
    return t


_STREAM_CUT_RE = re.compile(r"(?:[.!?…]+(?=\s|\n|$)|\n{2,})")
_STREAM_ABBR_RE = re.compile(
    r"(?:^|[\s(])(?:т\.?\s*д|т\.?\s*п|т\.?\s*е|и\s+др|пр|см|стр|рис|"
    r"сек|мин|руб|коп|шт|тыс|млн|млрд|г|ул|д|кв|в|гл|табл)\.$",
    re.IGNORECASE,
)
_STREAM_LIST_NUM_RE = re.compile(r"(?:^|\n)\s*\d+\.$")
_STREAM_INITIAL_RE = re.compile(r"(?:^|\s)[А-ЯЁA-Z]\.$")


def next_voice_stream_step(buf: str, pos: int) -> tuple[str | None, int]:
    """Следующий шаг потоковой озвучки: (текст_или_пусто, новая_позиция).

    - None и pos == old_pos: пока рано озвучивать (копим токены или ждём конец ```).
    - "" и new_pos > old_pos: пропущен блок кода ```...``` или короткий тег без озвучки.
    - непустой str и new_pos > old_pos: законченная фраза для Speaker.
    """
    n = len(buf)
    if pos >= n or buf.lstrip().startswith(("{", "[")):
        return None, pos

    rem = buf[pos:]
    fence = rem.find("```")
    if fence == 0:
        end_fence = rem.find("```", 3)
        if end_fence < 0:
            return None, pos
        new_pos = pos + end_fence + 3
        while new_pos < n and buf[new_pos] in " \t\n\r":
            new_pos += 1
        return "", new_pos

    work = rem[:fence] if fence > 0 else rem
    if fence < 0 and len(work.strip()) < 14:
        return None, pos

    search_at = 0
    chosen_end: int | None = None
    while True:
        m = _STREAM_CUT_RE.search(work, search_at)
        if not m:
            break
        end = m.end()
        if fence < 0 and end >= len(work) and not work.endswith(("\n", "!", "?", "…")):
            break
        cand = work[:end]
        if cand.endswith("."):
            if (
                _STREAM_ABBR_RE.search(cand)
                or _STREAM_LIST_NUM_RE.search(cand)
                or _STREAM_INITIAL_RE.search(cand)
            ):
                search_at = end
                continue
        if len(cand.strip()) < 12:
            next_m = _STREAM_CUT_RE.search(work, end)
            if not next_m:
                if fence > 0 and len(work.strip()) >= 8:
                    chosen_end = len(work)
                break
            search_at = end
            continue
        chosen_end = end
        break

    if chosen_end is None:
        if fence > 0:
            chosen_end = len(work)
        else:
            return None, pos

    chunk = work[:chosen_end].strip()
    new_pos = pos + chosen_end
    while new_pos < n and buf[new_pos] in " \t\n\r":
        new_pos += 1
    if fence > 0 and len(chunk) < 4:
        return "", new_pos
    return (chunk or None), new_pos


def tmp_wav(kind: str = "noah") -> Path:
    """Свежий путь для WAV-результата (временная папка, уникальное имя)."""
    import tempfile
    d = Path(os.environ.get("TEMP") or tempfile.gettempdir())
    d.mkdir(parents=True, exist_ok=True)
    return d / f"{kind}_{uuid.uuid4().hex[:10]}.wav"


# ------------------------------------------------- устройства вывода/ввода
# v0.9.7 «Правильный канал»: Ной играет и слушает на устройствах, что
# стоят в Windows ПО УМОЛЧАНИЮ. v0.9.8 «Голос хозяина»: добавился ВЫБОР
# устройства в Настройках (если дефолт Windows не тот, что слышно).
# list_output_devices()/list_input_devices() питают выпадающие списки,
# выбранный индекс идёт в config.json ui.audio_output_device/_input.


def list_output_devices() -> list:
    """Все устройства вывода Windows: (индекс, имя, каналы, API)."""
    try:
        import sounddevice as sd
        out = []
        apis = sd.query_hostapis()
        for i, d in enumerate(sd.query_devices()):
            if d.get("max_output_channels", 0) > 0:
                api = ""
                try:
                    api = apis[d.get("hostapi", 0)].get("name", "")
                except Exception:
                    pass
                out.append((i, str(d.get("name", "")),
                            int(d.get("max_output_channels", 0)), str(api)))
        return out
    except Exception as e:
        log.warning("Список устройств вывода не получен: %s", e)
        return []


def list_input_devices() -> list:
    """Все микрофоны Windows для выпадающего списка."""
    try:
        import sounddevice as sd
        out = []
        apis = sd.query_hostapis()
        for i, d in enumerate(sd.query_devices()):
            if d.get("max_input_channels", 0) > 0:
                api = ""
                try:
                    api = apis[d.get("hostapi", 0)].get("name", "")
                except Exception:
                    pass
                out.append((i, str(d.get("name", "")),
                            int(d.get("max_input_channels", 0)), str(api)))
        return out
    except Exception as e:
        log.warning("Список микрофонов не получен: %s", e)
        return []


def device_label(idx, name, ch, api) -> str:
    """Понятная подпись для выпадающего списка."""
    return (f"[{idx}] {name} ({ch} кан., {api})" if api
            else f"[{idx}] {name} ({ch} кан.)")


def find_device_by_name(name, kind: str = "output") -> tuple:
    """v0.24.0 «Не туда не говорю»: устройство по ИМЕНИ, а не по индексу.

    Индексы PortAudio ПЕРЕЕЗЖАЮТ, когда в системе меняется набор устройств
    (подключили/отключили HDMI, телевизор, Voicemeeter). Реальный случай
    хозяина: в настройках было «Динамики (USB PnP Audio Device)» [11], после
    перезагрузки индекс 11 стал «SMART TV (NVIDIA High Definition Audio)» —
    Ной молча говорил в телевизор, а хозяин слышал тишину в колонках.
    Поэтому имя — главный ключ, индекс — только запасной.

    Возвращает (индекс, имя) или (None, ""). Поиск: точное имя → подстрока,
    внутри группы предпочитается MME (hostapi 0) — самый совместимый путь.
    """
    want = str(name or "").strip().lower()
    if not want:
        return None, ""
    try:
        import sounddevice as sd
        key = "max_output_channels" if kind == "output" else "max_input_channels"
        exact, partial = [], []
        for i, d in enumerate(sd.query_devices()):
            try:
                if int(d.get(key, 0) or 0) <= 0:
                    continue
            except Exception:
                continue
            dn = str(d.get("name", ""))
            dl = dn.lower()
            try:
                api = int(d.get("hostapi", 0) or 0)
            except Exception:
                api = 0
            item = (i, dn, api)
            if dl == want:
                exact.append(item)
            elif want in dl or dl in want:
                partial.append(item)
        for pool in (exact, partial):
            if pool:
                pool.sort(key=lambda t: (t[2] != 0, t[0]))
                return pool[0][0], pool[0][1]
    except Exception as e:                            # noqa: BLE001
        log.warning("Устройство «%s» по имени не нашлось: %s", name, e)
    return None, ""


def _resolve_output(override) -> tuple:
    """Устройство вывода: ИМЯ или индекс из конфига, иначе дефолт Windows."""
    if isinstance(override, str):
        idx, name = find_device_by_name(override, "output")
        if idx is not None:
            return idx, name
        override = None
    if override not in (None, "", -1):
        try:
            import sounddevice as sd
            d = sd.query_devices(int(override))
            if int(d.get("max_output_channels", 0) or 0) > 0:
                return int(override), str(d.get("name", ""))
            log.warning("Индекс %s больше не устройство вывода — беру дефолт",
                        override)
        except Exception:
            pass
    return default_output()


def _resolve_input(override) -> tuple:
    """Микрофон: ИМЯ или индекс из конфига, иначе дефолт Windows."""
    if isinstance(override, str):
        idx, name = find_device_by_name(override, "input")
        if idx is not None:
            return idx, name
        override = None
    if override not in (None, "", -1):
        try:
            import sounddevice as sd
            d = sd.query_devices(int(override))
            if int(d.get("max_input_channels", 0) or 0) > 0:
                return int(override), str(d.get("name", ""))
            log.warning("Индекс %s больше не микрофон — беру дефолт", override)
        except Exception:
            pass
    return default_input()


def default_output() -> tuple:
    """(индекс, имя) устройства вывода ПО УМОЛЧАНИЮ Windows."""
    try:
        import sounddevice as sd
        d = sd.query_devices(kind="output")
        return int(d.get("index", 0)) or None, str(d.get("name", ""))
    except Exception as e:
        log.warning("Устройство вывода по умолчанию не нашлось: %s", e)
        return None, ""


def default_input() -> tuple:
    """(индекс, имя) микрофона ПО УМОЛЧАНИЮ Windows; (None, "") при сбое."""
    try:
        import sounddevice as sd
        d = sd.query_devices(kind="input")
        return int(d.get("index", 0)) or None, str(d.get("name", ""))
    except Exception as e:
        log.warning("Микрофон по умолчанию не нашёлся: %s", e)
        return None, ""


# ------------------------------------- громкость устройства (v0.24.0)
# Просьба хозяина: «не даёт сменить микшер громкости в самой системе».
# Громкость колонок живёт в Windows (IAudioEndpointVolume), а не в Ное — в
# интерфейсе её не было, и устройство с громкостью 11 % выглядело как
# «Ной молчит». Теперь ползунок в Настройках управляет ЕЮ же.

def _endpoint_device(device=None):
    """WASAPI-устройство Windows, соответствующее выбранному в Ное (только Windows)."""
    if sys.platform != "win32":
        return None
    try:
        from pycaw.pycaw import AudioUtilities
    except Exception:                                 # noqa: BLE001
        return None
    name = ""
    try:
        _idx, name = _resolve_output(device)
    except Exception:                                 # noqa: BLE001
        name = ""
    want = str(name or "").strip().lower()
    best = None
    try:
        for d in AudioUtilities.GetAllDevices():
            fl = str(getattr(d, "FriendlyName", "") or "").strip().lower()
            if not fl:
                continue
            if want and (want in fl or fl in want):
                return d
            if best is None and ("динамики" in fl or "speakers" in fl):
                best = d
    except Exception:                                 # noqa: BLE001
        return None
    return best


def device_volume(device=None):
    """Громкость устройства вывода Windows (0.0–1.0) или None."""
    d = _endpoint_device(device)
    if d is None:
        return None
    try:
        return float(d.EndpointVolume.GetMasterVolumeLevelScalar())
    except Exception as e:                            # noqa: BLE001
        log.warning("Громкость устройства не прочиталась: %s", e)
        return None


def set_device_volume(value: float, device=None) -> bool:
    """Поставить громкость устройства вывода Windows (0.0–1.0).

    Ной меняет ТОЛЬКО громкость СВОЕГО устройства вывода — то же, что
    ползунок в системном микшере. True — получилось.
    """
    d = _endpoint_device(device)
    if d is None:
        return False
    try:
        v = max(0.0, min(1.0, float(value)))
        d.EndpointVolume.SetMasterVolumeLevelScalar(v, None)
        if v > 0.0 and d.EndpointVolume.GetMute():
            d.EndpointVolume.SetMute(0, None)          # снять глухоту
        journal.log("голос", f"громкость устройства — {v * 100:.0f} %")
        return True
    except Exception as e:                            # noqa: BLE001
        log.warning("Громкость устройства не выставилась: %s", e)
        return False


# ------------------------------------------- громкость ПРИЛОЖЕНИЯ (микшер)
# v0.25.0 «Тихий Ной в микшере». Скриншот хозяина 09.11: в «Диспетчере
# громкости Windows» у приложения «Ной — командный центр» ползунок стоит на
# 1 %, и вручную он не двигается. Это ОТДЕЛЬНАЯ от устройства громкость
# аудиосессии (ISimpleAudioVolume) — движок её не касался. Теперь Ной сам
# поднимает громкость своей сессии до voice.app_volume (по умолчанию 100 %).
_APP_HINTS = ("noah", "python", "pythonw")
_APP_VOL_T = 0.0                 # когда последний раз проверяли (троттлинг)
_APP_VOL_LAST = None             # что прочитали в последний раз


def app_sessions(hints=_APP_HINTS) -> list:
    """Аудиосессии этого приложения в микшере Windows (может быть 0..N)."""
    if sys.platform != "win32":
        return []
    try:
        from pycaw.pycaw import AudioUtilities
    except Exception:                                 # noqa: BLE001
        return []
    out = []
    try:
        sessions = AudioUtilities.GetAllSessions()
    except Exception:                                 # noqa: BLE001
        return []
    for s in sessions:
        try:
            proc = getattr(s, "Process", None)
            name = ""
            if proc is not None:
                try:
                    name = str(proc.name() or "")
                except Exception:                     # noqa: BLE001
                    name = ""
            low = name.lower()
            if not low or not any(h in low for h in hints):
                continue
            out.append(s)
        except Exception:                             # noqa: BLE001
            continue
    return out


def app_volume(hints=_APP_HINTS):
    """Громкость приложения в микшере Windows (0.0–1.0) или None."""
    vols = []
    for s in app_sessions(hints):
        try:
            vols.append(float(s.SimpleAudioVolume.GetMasterVolume()))
        except Exception:                             # noqa: BLE001
            continue
    return max(vols) if vols else None


def set_app_volume(value: float = 1.0, hints=_APP_HINTS) -> bool:
    """Поставить громкость приложения в микшере Windows (обычно 1.0)."""
    sessions = app_sessions(hints)
    if not sessions:
        return False
    v = max(0.0, min(1.0, float(value)))
    ok = False
    for s in sessions:
        try:
            s.SimpleAudioVolume.SetMasterVolume(v, None)
            if v > 0.0 and int(s.SimpleAudioVolume.GetMute()):
                s.SimpleAudioVolume.SetMute(0, None)
            ok = True
        except Exception as e:                        # noqa: BLE001
            log.warning("Громкость приложения не выставилась: %s", e)
    if ok:
        journal.log("голос", f"громкость приложения (микшер) — {v * 100:.0f} %")
    return ok


def ensure_app_volume(value: float | None = None, throttle: float = 2.0) -> None:
    """Держать громкость сессии Ноя в микшере на нужном уровне (дёшево).

    Windows помнит громкость приложения между запусками, и однажды
    выставленные 1 % остаются навсегда — звук есть, но его не слышно.
    """
    global _APP_VOL_T, _APP_VOL_LAST
    now = time.time()
    if now - _APP_VOL_T < max(0.0, float(throttle)):
        return
    _APP_VOL_T = now
    want = 1.0 if value is None else max(0.0, min(1.0, float(value)))
    cur = app_volume()
    _APP_VOL_LAST = cur
    if cur is None:
        return                     # сессии ещё нет — проверим на следующей фразе
    if abs(cur - want) > 0.02:
        log.warning("Микшер Windows: громкость приложения была %.0f %% — ставлю %.0f %%",
                    cur * 100, want * 100)
        set_app_volume(want)


def play_wav(path, device=None, volume: float = 1.0) -> None:
    """Проиграть WAV-файл на выбранном/дефолтном устройстве.

    v0.9.9 «Гарантированный звук» сохранён: 16-битные WAV играют сырыми
    байтами через RawOutputStream — БЕЗ numpy (отсутствие numpy было
    первопричиной «тишины» в старых версиях).
    """
    import array
    import sounddevice as sd
    with wave.open(str(path), "rb") as w:
        nch, sw, fr, n = (w.getnchannels(), w.getsampwidth(),
                          w.getframerate(), w.getnframes())
        raw = w.readframes(n)
    dev_idx, dev_name = _resolve_output(device)
    log.info("Голос: играю %s на «%s»",
             Path(path).name, dev_name or "дефолт системы")

    # ---- ГАРАНТИРОВАННЫЙ путь (без numpy): 16-бит PCM сырыми байтами
    if sw == 2:
        if abs(volume - 1.0) > 0.01:
            a = array.array("h")
            a.frombytes(raw)
            raw = array.array(
                "h", (max(-32768, min(32767, int(s * volume))) for s in a)
            ).tobytes()
        if nch == 1:                             # моно → стерео вручную
            mono = array.array("h")
            mono.frombytes(raw)
            st = array.array("h")
            for s in mono:
                st.append(s)
                st.append(s)
            raw = st.tobytes()
            nch = 2
        elif nch > 2:                            # берём первые два канала
            inter = array.array("h")
            inter.frombytes(raw)
            two = array.array("h")
            for i in range(0, len(inter), nch):
                two.append(inter[i])
                two.append(inter[i + 1])
            raw = two.tobytes()
            nch = 2
        try:
            with sd.RawOutputStream(samplerate=fr, blocksize=0,
                                    dtype="int16", channels=nch,
                                    device=dev_idx) as stream:
                ensure_app_volume()      # v0.25.0: сессия создана — держим 100 %
                stream.write(raw)
            return
        except Exception as e:
            log.warning("Raw-путь не удался (%s) — пробую путь с numpy", e)

    # ---- универсальный путь (с numpy): 8-бит и прочие форматы
    try:
        import numpy as np
    except ImportError:
        raise RuntimeError("нет numpy — проверьте установку библиотек Ной")
    if sw == 2:
        data = np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0
    elif sw == 1:
        data = (np.frombuffer(raw, dtype=np.uint8).astype(np.float32) - 128) / 128.0
    else:
        raise RuntimeError(f"не поддерживаю глубину {sw} байт в {path}")
    if nch == 1:
        data = np.column_stack([data, data])
    elif nch > 2:
        data = data.reshape(-1, nch)[:, :2]
    data = np.clip(data * float(volume), -1.0, 1.0)
    sd.play(data, samplerate=fr, device=dev_idx)
    sd.wait()


# ------------------------------------------------- ресемпл и WAV (48 кГц)
# Voicebox/Chatterbox выдаёт 24 кГц; часть звуковых карт Windows нестандартные
# частоты открывает криво (тишина/хрипы, урок v0.9.7). Всё сводится к 48 кГц.

def resample_to_48k(data, src_rate: int, dst_rate: int = 48000):
    """Линейный ресемпл моно-массива float на нужную частоту (без scipy)."""
    try:
        import numpy as np
        a = np.asarray(data, dtype=np.float32)
        if a.ndim != 1 or int(src_rate) == int(dst_rate):
            return a
        n = a.shape[0]
        m = max(1, int(round(n * float(dst_rate) / float(src_rate))))
        idx = np.arange(m, dtype=np.float64) * (float(src_rate) / float(dst_rate))
        out = np.interp(idx, np.arange(n, dtype=np.float64),
                        a.astype(np.float64))
        return np.clip(out, -1.0, 1.0).astype(np.float32)
    except Exception:
        return data


def write_wav_48k(out_wav: Path, data, src_rate: int,
                  stereo: bool = True) -> Path:
    """Моно float → WAV 48 кГц 16-бит; stereo=True (рот) дублирует канал.

    v0.13.1: у ушей появился stereo=False — Whisper работает с МОНО,
    серверу не нужно сводить каналы, а запись вдвое меньше (быстрее уходит
    на локальный HTTP). Рот играет стерео-путём raw-потока — ему stereo=True.
    """
    import array as _array
    rs = resample_to_48k(data, int(src_rate), 48000)
    try:
        import numpy as np
        a = np.clip(np.asarray(rs, dtype=np.float32), -1.0, 1.0)
        ints = (a * 32767.0).astype("<i2")
        mono = _array.array("h", ints.tobytes())
    except Exception:
        mono = _array.array("h",
                            (max(-32768, min(32767, int(s * 32767.0)))
                             for s in rs))
    out_wav = Path(out_wav)
    out_wav.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(out_wav), "wb") as w:
        w.setnchannels(2 if stereo else 1)
        w.setsampwidth(2)
        w.setframerate(48000)
        if stereo:
            try:
                import numpy as np
                arr_i = np.frombuffer(mono.tobytes(), dtype="<i2")
                w.writeframes(np.column_stack([arr_i, arr_i]).tobytes())
            except Exception:
                st = _array.array("h")
                for s in mono:
                    st.append(s)
                    st.append(s)
                w.writeframes(st.tobytes())
        else:
            w.writeframes(mono.tobytes())
    return out_wav


def resample_wav_file(src: Path, dst: Path, dst_rate: int = 48000) -> Path:
    """WAV → WAV 48 кГц стерео (приведение чужих файлов к безопасному виду)."""
    src, dst = Path(src), Path(dst)
    with wave.open(str(src), "rb") as w:
        nch, sw, fr, n = (w.getnchannels(), w.getsampwidth(),
                          w.getframerate(), w.getnframes())
        raw = w.readframes(n)
    if sw != 2:
        raise RuntimeError(f"ресемпл: ожидал 16-бит WAV, а там {sw} байт/сэмпл")
    import array as _array
    mono = _array.array("h")
    mono.frombytes(raw)
    if nch > 1:                       # берём первый канал
        mono = _array.array("h", (mono[i] for i in range(0, len(mono), nch)))
    floats = [s / 32768.0 for s in mono]
    return write_wav_48k(dst, floats, fr)


def _wav_to_float_mono(path: Path) -> tuple:
    """WAV → (моно float, частота) или (None, 0), если формат не 16-бит."""
    try:
        with wave.open(str(path), "rb") as w:
            nch, sw, fr, n = (w.getnchannels(), w.getsampwidth(),
                              w.getframerate(), w.getnframes())
            raw = w.readframes(n)
        if sw != 2:
            return None, 0
        import array as _array
        a = _array.array("h")
        a.frombytes(raw)
        if nch > 1:
            a = _array.array("h", (a[i] for i in range(0, len(a), nch)))
        return ([s / 32768.0 for s in a], fr)
    except Exception as e:
        log.warning("WAV не прочитался (%s) — играю как есть", e)
        return None, 0


# ------------------------------------------------------------------ Speaker

class Speaker:
    """Рот Ноя: очередь фраз → Blue TTS v3 → аудиовыход.

    Всё тяжёлое — в фоновом потоке: интерфейс никогда не ждёт синтеза.
    Повтор фразы подряд не дублируется; текущую фразу можно перебить
    новой (stop()) или выйти из приложения (stop(wait_ms)).
    """

    def __init__(self, volume: float = 1.0, on_fail=None, on_notice=None,
                 voice_name: str | None = None, output_device=None,
                 app_volume: float = 1.0, on_idle=None, on_start=None,
                 on_emotion=None) -> None:
        self.volume = max(0.0, min(1.0, float(volume)))
        # v0.25.0: громкость ПРИЛОЖЕНИЯ в микшере Windows (не устройства!)
        self.app_volume = max(0.0, min(1.0, float(app_volume)))
        self._on_idle = on_idle           # «рот закончил» → открыть уши без имени
        # v0.30.0 «Голос и уши из интерфейса»: событие «рот заговорил» —
        # панель шлёт voice.mouth_start в шину, ядро глушит будилку
        # (анти-эхо: иначе Ной услышал бы своё имя из собственных фраз).
        self._on_start = on_start
        self._on_emotion = on_emotion     # Stage 5.2: эмоция речи -> мимика 3D-аватара
        self._voice_name = voice_name
        self.output_device = output_device
        self.enabled = True
        self._on_fail = on_fail          # панель: честный тост о причине
        self._on_notice = on_notice      # панель: замечания (не ошибки)
        self._q: "queue.Queue[tuple[str, bool]]" = queue.Queue()
        self._stop_evt = threading.Event()
        # v0.23.0: ЧЕСТНЫЙ флаг прерывания для конвейера синтеза.
        # _stop_evt — легаси-событие с двойной ролью: его ставит и stop(),
        # и воркер «нечему играть» каждые 0,5 с. Конвейеру нужен флаг,
        # который ставит ТОЛЬКО перебой — иначе продюсер синтеза считал
        # бы «стоп» в простое воркера и конвейер зависал
        self._abort = threading.Event()
        self._wakeup = threading.Event()
        self._last_text = ""
        self._out_cache: tuple = (None, None, 0.0)
        self._alive = True
        self._worker = threading.Thread(target=self._run, daemon=True,
                                        name="noah-speaker")
        self._worker.start()

    # ------------------------------------------------------------ свойства
    @property
    def voice_name(self) -> str:
        return self._voice_name or ""

    @voice_name.setter
    def voice_name(self, value) -> None:
        self._voice_name = (str(value).strip() or None) if value else None

    @property
    def engine(self) -> str:
        """Совместимость со старыми настройками: движок теперь один (Blue TTS)."""
        return "bluetts"

    @engine.setter
    def engine(self, value) -> None:
        pass  # легаси-движки удалены; всё говорит Blue TTS v3

    # --------------------------------------------------------------- API
    def say(self, text: str, force: bool = False) -> None:
        """Поставить фразу в очередь (force — даже если та же, что прошлой)."""
        if not self.enabled:
            return
        raw = str(text or "")
        t = clean_for_speech(raw)
        if not t:
            return
        if not force and t == self._last_text:
            return
        self._last_text = t
        # Если есть эмоциональные или спикерные маркеры — передаём исходник в _speak_text
        try:
            from noah.voice_director import strip_voice_markers
            has_markers = (strip_voice_markers(raw).strip() != raw.strip())
        except Exception:
            has_markers = False
        payload = raw if has_markers else t
        self._q.put((payload, bool(force)))
        self._wakeup.set()

    def say_dialogue(self, script: str, speaker_map: dict[str, str] | None = None,
                     force: bool = True) -> None:
        """Озвучить двухголосовую/многоголосую сцену на базе Blue TTS v3."""
        if not self.enabled:
            return
        raw = str(script or "").strip()
        if not raw or not clean_for_speech(raw):
            return
        try:
            from noah.voice_director import parse_speech_script
            segs = parse_speech_script(
                raw,
                default_voice=self.voice_name or "maya",
                dialogue_mode=True,
                speaker_map=speaker_map,
            )
            if segs:
                tagged = "\n".join(
                    f"[speaker: {s.voice}] [{s.emotion}] "
                    + (f"[pause={s.pause_before_s}] " if s.pause_before_s > 0 else "")
                    + s.text
                    for s in segs
                )
                self._q.put((tagged, bool(force)))
                self._wakeup.set()
                return
        except Exception:
            pass
        self.say(raw, force=force)

    def stop(self, wait_ms: int = 0) -> None:
        """Перебить текущую фразу и вычистить очередь мгновенно."""
        self._stop_evt.set()
        self._abort.set()             # v0.23.0: и конвейер синтеза тоже
        try:
            from noah import voice_engine as _ve
            _ve.ENGINE.mouth_busy.clear()
        except Exception:
            pass
        while True:
            try:
                self._q.get_nowait()
            except queue.Empty:
                break
        self._last_text = ""
        self._wakeup.set()
        if wait_ms:
            time.sleep(wait_ms / 1000.0)

    # ------------------------------------------------------------- поток
    def _fail(self, reason: str) -> None:
        journal.error("голос", "фраза не прозвучала", detail=reason)
        if self._on_fail:
            try:
                self._on_fail(reason)
            except Exception:
                pass

    def _notice(self, note: str) -> None:
        journal.log("голос", str(note)[:200])
        if self._on_notice:
            try:
                self._on_notice(note)
            except Exception:
                pass

    def _notify_start(self) -> None:
        """v0.30.0: «рот заговорил» — для анти-эха в ядре (см. on_start)."""
        if self._on_start:
            try:
                self._on_start()
            except Exception:                                 # noqa: BLE001
                pass

    def _notify_emotion(self, emotion: str) -> None:
        """Передать текущую эмоцию VoiceDirector в UI/3D-аватар."""
        if not self._on_emotion:
            return
        try:
            from noah.voice_director import emotion_to_avatar
            self._on_emotion(emotion_to_avatar(emotion))
        except Exception:                                     # noqa: BLE001
            pass

    def _run(self) -> None:
        while self._alive:
            try:
                text, _force = self._q.get(timeout=0.5)
            except queue.Empty:
                self._stop_evt.set()      # нечему играть — сбрасываем перебой
                continue
            self._stop_evt.clear()
            self._notify_start()          # v0.30.0: анти-эхо ставится ТУДА же
            try:
                self._speak_text(text)
            except Exception as e:                        # noqa: BLE001
                self._fail(f"{type(e).__name__}: {e}")
            # v0.25.0 «как Алиса»: рот закончил и очередь пуста → уши
            # открываются на voice.followup_s секунд без имени
            if self._q.empty() and self._on_idle is not None:
                try:
                    self._on_idle()
                except Exception:                         # noqa: BLE001
                    pass

    def _speak_text(self, text: str) -> None:
        """v0.23.0 «Монолит»: рот — TTS-движок, куски по предложениям, КОНВЕЙЕР.

        Ной начинает говорить после первого предложения и НЕ делает паузу
        на синтез между кусками: следующий кусок синтезируется, ПОКА
        играет предыдущий (жалоба хозяина 31.10: «паузы между словами —
        голос не монолитный»). Пока Ной говорит — будилка глухая
        (анти-эхо: иначе Ной услышал бы своё имя из собственных фраз).
        """
        _ensure_built("mouth")
        eng = _engine()
        mouth = getattr(eng, "mouth", None) if eng else None
        if mouth is None:
            self._fail("движок речи не собран — перезапустите Ной")
            return
        limit = int(getattr(mouth, "chunk_limit", 600))
        plan_items: list[tuple[str, str, float, float | None, float | None, float, str]] = []
        try:
            from noah.voice_director import parse_speech_script
            segs = parse_speech_script(
                text,
                default_voice=self.voice_name or "maya",
                auto_emotion=True,
            )
        except Exception:
            segs = []

        if segs and any(
            s.emotion != "neutral" or s.speaker_label or s.pause_before_s > 0
            for s in segs
        ):
            for idx, seg in enumerate(segs):
                seg_clean = clean_for_speech(seg.text)
                if not seg_clean:
                    continue
                for c_idx, ch in enumerate(split_sentences(seg_clean, limit=limit)):
                    pause_s = seg.pause_before_s if c_idx == 0 else 0.0
                    plan_items.append((
                        ch,
                        seg.voice or self.voice_name,
                        seg.speed_mul,
                        seg.cfg_scale,
                        seg.silence_s,
                        pause_s,
                        seg.emotion,
                    ))
        else:
            for ch in split_sentences(clean_for_speech(text), limit=limit):
                plan_items.append((ch, self.voice_name, 1.0, None, None, 0.0, "neutral"))

        if not plan_items:
            return
        try:
            from noah.voice_director import get_latency_profiler
            _prof = get_latency_profiler()
            _prof.mark("tts_start")
        except Exception:
            _prof = None

        # анти-эхо на всём пути озвучки: будилка глухая, пока Ной говорит сам
        eng.mouth_busy.set()
        self._abort.clear()           # новый сеанс озвучки — перебоя нет
        synth_q: "queue.Queue[tuple[str, Path, float, str] | None]" = queue.Queue(maxsize=2)
        synth_fail: list[str] = []

        def _put(item) -> None:
            """Положить в очередь, не зависая при перебое (стоп → уходим)."""
            while not self._abort.is_set():
                try:
                    synth_q.put(item, timeout=0.25)
                    return
                except queue.Full:
                    continue

        def _produce() -> None:
            _speaches_cfg = {}
            _qwen3_enabled = False
            _qwen3_profile = ""
            _lang = "ru"
            try:
                from noah.config import load as _load_cfg
                _c = _load_cfg()
                _vc = _c.get("voice") or {}
                _speaches_cfg = _vc.get("speaches") if isinstance(_vc.get("speaches"), dict) else {}
                _qwen3_enabled = bool(_vc.get("qwen3_enabled", False))
                _qwen3_profile = str(_vc.get("qwen3_profile") or "").strip()
                from noah.i18n import get_language
                _lang = get_language(_c)
            except Exception:
                _speaches_cfg = {}
            _use_speaches = bool(_speaches_cfg.get("enabled")) and (
                _lang != "ru" or bool(_speaches_cfg.get("force_ru"))
            )
            _sp_client = None
            if _use_speaches:
                try:
                    from noah.speaches_client import SpeachesClient
                    _sp_client = SpeachesClient(
                        str(_speaches_cfg.get("base_url") or "http://127.0.0.1:8000"),
                        api_key=str(_speaches_cfg.get("api_key") or ""),
                    )
                except Exception:
                    _sp_client = None
            _qwen_studio = None
            if _qwen3_enabled:
                try:
                    from noah.voice_director import Qwen3TTSStudio
                    _qs = Qwen3TTSStudio()
                    _qst = _qs.status()
                    if (_qst.get("cpp_ready") or _qst.get("backend_installed")) and _qst.get("vram_budget_ok"):
                        _qwen_studio = _qs
                except Exception:
                    _qwen_studio = None
            try:
                for ch, v_name, spd_mul, cfg_sc, sil_s, pause_s, emo in plan_items:
                    if self._abort.is_set() or synth_fail:
                        break
                    wav = None
                    if _qwen_studio is not None and not str(v_name or "").startswith("speaches:"):
                        try:
                            _qres = _qwen_studio.synthesize_or_fallback(
                                ch,
                                profile_name=_qwen3_profile,
                                out_path=tmp_wav("qwen3"),
                                fallback_voice=v_name or "maya",
                            )
                            if _qres.get("ok") and _qres.get("engine") in ("qwentts.cpp", "qwen3-tts") and _qres.get("wav_path"):
                                wav = Path(_qres["wav_path"])
                        except Exception:
                            wav = None
                    if wav is None and _sp_client is not None:
                        try:
                            _sp_voice = str(_speaches_cfg.get("tts_voice") or "af_heart")
                            if v_name and str(v_name).startswith("speaches:"):
                                _sp_voice = str(v_name).split(":", 1)[1] or _sp_voice
                            wav = _sp_client.synthesize_wav(
                                ch,
                                voice=_sp_voice,
                                model=str(_speaches_cfg.get("tts_model") or "speaches-ai/Kokoro-82M-v1.0-ONNX"),
                                speed=float(spd_mul or 1.0),
                            )
                        except Exception as _sp_err:
                            journal.log("голос", f"speaches TTS недоступен ({str(_sp_err)[:100]}) — откат на Blue TTS")
                            _sp_client = None
                    if wav is None:
                        try:
                            wav = mouth.speak_wav(
                                ch, v_name,
                                speed_mul=spd_mul,
                                cfg_scale=cfg_sc,
                                silence_duration=sil_s,
                            )
                        except TypeError:
                            wav = mouth.speak_wav(ch, v_name)
                    _put((ch, wav, pause_s, emo))
            except Exception as e:                        # noqa: BLE001
                synth_fail.append(str(e)[:220])
            finally:
                _put(None)

        try:
            threading.Thread(target=_produce, daemon=True,
                             name="noah-synth").start()
            first_chunk = True
            while not self._abort.is_set():
                try:
                    item = synth_q.get(timeout=0.25)
                except queue.Empty:
                    continue          # перебой может прийти в любой момент
                if item is None:
                    break
                wav = item[1]
                pause_s = float(item[2] or 0.0)
                emo = str(item[3] or "neutral")
                if pause_s > 0 and not self._abort.is_set():
                    time.sleep(min(2.0, pause_s))
                self._notify_emotion(emo)
                if first_chunk:
                    first_chunk = False
                    if _prof is not None:
                        try:
                            _prof.mark("first_audio")
                        except Exception:
                            pass
                self._play(wav)
                try:
                    wav.unlink(missing_ok=True)
                except Exception:                         # noqa: BLE001
                    pass
            if self._abort.is_set():
                # вычистить недоигранные WAV из очереди (временные файлы)
                while True:
                    try:
                        leftover = synth_q.get_nowait()
                    except queue.Empty:
                        break
                    if leftover is not None:
                        try:
                            leftover[1].unlink(missing_ok=True)
                        except Exception:                 # noqa: BLE001
                            pass
            elif synth_fail:
                self._fail(synth_fail[0])
        finally:
            if eng is not None:
                eng.mouth_busy.clear()

    def _get_output_device(self):
        now = time.time()
        key = self.output_device
        c_key, c_idx, c_t = self._out_cache
        if now - c_t < 10.0 and c_key == key:
            return c_idx
        dev_idx, _dn = _resolve_output(key)
        self._out_cache = (key, dev_idx, now)
        return dev_idx

    def _play(self, wav: Path) -> None:
        """Играем 48 кГц стерео в памяти с возможностью перебоя (_stop_evt)."""
        try:
            import sounddevice as sd
        except Exception as e:
            self._fail(f"нет звуковой библиотеки sounddevice: {e}")
            return

        dev_idx = self._get_output_device()
        vol = float(self.volume)
        raw_bytes: bytes | None = None
        play_fr, play_nch = 48000, 2

        try:
            import numpy as np
            with wave.open(str(wav), "rb") as w:
                nch, sw, fr, n = (w.getnchannels(), w.getsampwidth(),
                                  w.getframerate(), w.getnframes())
                raw = w.readframes(n)
            if sw == 2 and raw:
                arr = np.frombuffer(raw, dtype="<i2")
                if nch > 1:
                    arr = arr.reshape(-1, nch)[:, 0]
                if int(fr) != 48000:
                    flt = arr.astype(np.float32) / 32768.0
                    rs = np.asarray(resample_to_48k(flt, int(fr), 48000), dtype=np.float32)
                    if abs(vol - 1.0) > 0.01:
                        rs = rs * vol
                    pcm = np.clip(rs * 32767.0, -32768.0, 32767.0).astype("<i2")
                else:
                    if abs(vol - 1.0) > 0.01:
                        pcm = np.clip(arr.astype(np.float32) * vol, -32768.0, 32767.0).astype("<i2")
                    else:
                        pcm = arr
                raw_bytes = np.column_stack([pcm, pcm]).tobytes()
        except Exception:
            raw_bytes = None

        tmp_play: Path | None = None
        try:
            if raw_bytes is None:
                import array
                data, rate = _wav_to_float_mono(wav)
                path48 = wav
                if data is not None and int(rate) != 48000:
                    tmp_play = write_wav_48k(tmp_wav("noah_play"), data, rate)
                    path48 = tmp_play
                with wave.open(str(path48), "rb") as w:
                    play_fr, play_nch = w.getframerate(), w.getnchannels()
                    frames = w.readframes(w.getnframes())
                a = array.array("h")
                a.frombytes(frames)
                if abs(vol - 1.0) > 0.01:
                    a = array.array("h", (max(-32768, min(32767, int(s * vol))) for s in a))
                raw_bytes = a.tobytes()

            chunk_bytes = max(4, (play_fr // 10) * play_nch * 2)
            mv = memoryview(raw_bytes)
            with sd.RawOutputStream(samplerate=play_fr, blocksize=0,
                                    dtype="int16", channels=play_nch,
                                    device=dev_idx) as stream:
                ensure_app_volume(self.app_volume, throttle=5.0)
                for i in range(0, len(mv), chunk_bytes):
                    if self._stop_evt.is_set():
                        try:
                            stream.abort()
                        except Exception:
                            pass
                        return
                    stream.write(mv[i:i + chunk_bytes])
        except Exception as e:
            log.warning("прерываемая игра не удалась (%s) — простой путь", e)
            if not self._stop_evt.is_set():
                play_wav(tmp_play or wav, device=self.output_device, volume=vol)
        finally:
            if tmp_play is not None:
                try:
                    tmp_play.unlink(missing_ok=True)
                except Exception:                         # noqa: BLE001
                    pass


# ------------------------------------------------------------------ Listener

class Listener:
    """Уши Ной: режим рации — старт → запись микрофона → стоп → Whisper.

    on_text(text) зовётся из фонового потока (панель эмитит Qt-сигнал —
    это потокобезопасно). on_partial не используется (Whisper пакетный) —
    параметр оставлен для совместимости вызовов.
    """

    def __init__(self, on_text, on_partial=None, on_error=None,
                 input_device=None, min_seconds: float = 0.4) -> None:
        self._on_text = on_text
        self._on_partial = on_partial
        self._on_error = on_error or (lambda e: None)
        self._device = input_device
        self._min_seconds = float(min_seconds)
        self._stream = None
        self._frames: list[bytes] = []
        self._nframes = 0                # v0.30.0: настоящие кадры (не дамп ×1024)
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._sr = 48000

    # ------------------------------------------------------------- API
    @property
    def listening(self) -> bool:
        return self._stream is not None

    def start(self) -> bool:
        """Открыть микрофон и начать собирать звук. False — не вышло."""
        if self._stream is not None:
            return True
        try:
            import sounddevice as sd
        except Exception as e:
            self._err(f"нет звуковой библиотеки sounddevice: {e}")
            return False
        idx, name = _resolve_input(self._device)
        try:
            info = sd.query_devices(idx) if idx is not None \
                else sd.query_devices(kind="input")
            self._sr = int(info.get("default_samplerate") or 48000)
            self._frames = []
            self._nframes = 0

            def _cb(indata, frames_t, time_info, status):
                with self._lock:
                    self._frames.append(bytes(indata))
                    # v0.30.0: считаем РЕАЛЬНЫЕ кадры. Раньше длительность
                    # оценивалась как len(frames)*1024/sr — при blocksize
                    # устройства, отличном от 1024 (480, 2048…), короткая
                    # фраза могла попасться под лимит «слишком короткая» и
                    # отбрасываться без распознавания.
                    try:
                        self._nframes += int(frames_t)
                    except Exception:                         # noqa: BLE001
                        pass

            self._stream = sd.InputStream(
                samplerate=self._sr, channels=1, dtype="int16",
                device=idx, callback=_cb)
            self._stream.start()
            journal.log("голос", "слушаю микрофон",
                        f"[{idx}] {name or 'дефолт'}, {self._sr} Гц")
            return True
        except Exception as e:
            self._stream = None
            self._err(f"микрофон не открылся: {e}")
            return False

    def stop(self) -> None:
        """Закрыть микрофон, отправить запись в Whisper, отдать текст."""
        st = self._stream
        if st is None:
            return
        self._stream = None
        try:
            st.stop()
            st.close()
        except Exception:
            pass
        with self._lock:
            frames = list(self._frames)
            nframes = self._nframes
            self._frames = []
            self._nframes = 0
        seconds = 0.0
        if frames:
            seconds = float(nframes) / float(self._sr)
        if not frames or seconds < self._min_seconds:
            self._err("Слишком короткая фраза — не расслышал.")
            return
        # распознавание — в отдельном потоке: панель не подвисает
        self._thread = threading.Thread(target=self._transcribe,
                                        args=(frames,), daemon=True,
                                        name="noah-ears")
        self._thread.start()

    # ------------------------------------------------------------ внутри
    def _transcribe(self, frames: list[bytes]) -> None:
        try:
            t0 = time.time()
            import array as _array
            flat = _array.array("h")
            for f in frames:
                flat.frombytes(f)
            seconds = len(flat) / float(self._sr)
            try:
                import numpy as np
                arr_f = (np.frombuffer(flat, dtype="<i2")
                         .astype(np.float32) / 32768.0)
                raw_rms = float(np.sqrt(np.mean(arr_f * arr_f)) * 32768.0) if arr_f.size else 0.0
                raw_peak = float(np.max(np.abs(arr_f)) * 32768.0) if arr_f.size else 0.0
                floats = arr_f.tolist()
            except Exception:
                floats = [s / 32768.0 for s in flat]
                raw_rms = (sum(x * x for x in floats) / max(1, len(floats))) ** 0.5 * 32768.0
                raw_peak = max((abs(x) for x in floats), default=0.0) * 32768.0
            # Анти-шум до ASR: тишина / фоновый шум комнаты не должны превращаться в бред
            if raw_rms < 55.0 and raw_peak < 220.0:
                self._err("Тишина — речь не расслышана, повторите чуть громче.")
                return
            # v0.17.0: тихий микрофон — локальный программный гейн (с потолком ×4)
            floats = _normalize_gain(floats)
            # v0.13.1: уши отправляют МОНО (Whisper так и работает)
            wav48 = write_wav_48k(tmp_wav("noah_ears"), floats, self._sr,
                                  stereo=False)
            text = ""
            meta: dict = {}
            _ensure_built("ears")
            eng = _engine()
            ears = getattr(eng, "ears", None) if eng else None
            if ears is None:
                self._err("Движок ушей не собран — перезапустите Ной.")
                return
            try:
                if hasattr(ears, "transcribe_pcm_meta"):
                    import numpy as _np
                    pcm16 = resample_to_48k(floats, self._sr, 16000)
                    meta = ears.transcribe_pcm_meta(
                        _np.asarray(pcm16, dtype=_np.float32), 16000, prompt="Ной.") or {}
                    text = str(meta.get("text") or "").strip()
                else:
                    text = ears.transcribe_wav(wav48)
            except Exception as e:                        # noqa: BLE001
                # v0.20.0: запасного сервера больше нет — честная причина
                self._err(f"Уши не готовы ({str(e)[:160]}). Запустите "
                          "«Обновить_до_v0.20.0.bat» из папки Ной и попробуйте снова.")
                return
            try:
                wav48.unlink(missing_ok=True)
            except Exception:                             # noqa: BLE001
                pass
            if text:
                try:
                    from noah import voice_engine as ve
                    _v_lang = getattr(ears, "_lang", "ru") or "ru"
                    ok_txt, reason, cleaned = ve.validate_text(text, meta or None, language=_v_lang)
                    if not ok_txt:
                        journal.log("голос", f"отброшено валидатором ({reason}): «{text[:60]}»")
                        self._err("Шум/оговорка отброшены — повторите команду чётче.")
                        return
                    text = cleaned or text
                except Exception:
                    pass
                letters = re.findall(r"[а-яёa-z]", text.lower())
                if len(letters) < 2 or text.strip().lower() in ("а", "э", "мм", "угу", "хм", "ой"):
                    self._err("Не расслышал — повторите фразу чётче.")
                    return
                journal.log("голос", f"фраза {seconds:.1f} с распознана "
                                     f"за {time.time() - t0:.1f} с")
                self._on_text(text)
            else:
                self._err("Речь не распознана — попробуйте ещё раз, "
                          "говорите чуть громче.")
        except Exception as e:                            # noqa: BLE001
            self._err(f"{type(e).__name__}: {e}")

    def _err(self, msg: str) -> None:
        journal.log("голос", str(msg)[:200])
        try:
            self._on_error(msg)
        except Exception:
            pass

"""Диагностика голоса Ной — честный отчёт в voice_report.txt (v0.27.1).

Зачем: хозяин просил «уши как у Алисы, Салют, Сири — без галлюцинаций».
Чтобы ставить диагноз БЕЗ гаданий, этот скрипт проверяет ВЕСЬ голосовой
тракт и пишет отчёт-файл, который хозяин просто присылает:

  python check_voice.py            — диагностика в консоль + voice_report.txt
  python check_voice.py --gui      — то же в окне (кнопка, живой уровень микрофона)
  python check_voice.py --no-mic   — не трогать микрофон (только файлы и логика)
  python check_voice.py --play     — прослушать проверочную фразу рта вслух

Проверки: окружение → библиотеки → config.json → папки данных → модели
(GigaAM / whisper / Blue TTS) → микрофоны → запись 3 с (шум/пик) → логика
будилки (имя/дребезг) → валидатор ушей (галлюцинации) → живой тест ушей
(тишина НЕ превращается в слова) → рот (синтез) → хвост журнала.

Всё локально, ни байта наружу, pip не вызывается.
"""
from __future__ import annotations

import sys
import time
import wave
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

REPORT_NAME = "voice_report.txt"


class Reporter:
    """Строки отчёта: разделы, вердикты OK/ПРОБЛЕМА/ВНИМАНИЕ."""

    def __init__(self) -> None:
        self.lines: list[str] = []
        self.problems: list[str] = []
        self.warnings: list[str] = []

    def title(self, text: str) -> None:
        self.lines.append("")
        self.lines.append("=" * 70)
        self.lines.append(text)
        self.lines.append("=" * 70)

    def line(self, text: str) -> None:
        self.lines.append(str(text))

    def ok(self, text: str) -> None:
        self.lines.append(f"  [OK] {text}")

    def warn(self, text: str) -> None:
        self.lines.append(f"  [ВНИМАНИЕ] {text}")
        self.warnings.append(text)

    def bad(self, text: str) -> None:
        self.lines.append(f"  [ПРОБЛЕМА] {text}")
        self.problems.append(text)

    def summary(self) -> str:
        n_ok = sum(1 for ln in self.lines if "[OK]" in ln)
        head = (f"Итог: {n_ok} проверок пройдено, "
                f"{len(self.problems)} проблем, {len(self.warnings)} замечаний")
        if self.problems:
            head += "\nПроблемы:\n  - " + "\n  - ".join(self.problems)
        if self.warnings:
            head += "\nЗамечания (не мешают работе):\n  - " + \
                    "\n  - ".join(self.warnings)
        return head


# ------------------------------------------------------------- проверки
def check_environment(r: Reporter) -> None:
    r.title("1. Окружение")
    import platform
    r.ok(f"Python {sys.version.split()[0]} ({platform.system()})")
    r.ok(f"Папка Ной: {BASE_DIR}")
    try:
        import noah  # noqa: F401
        r.ok(f"пакет noah импортируется (v{getattr(noah, '__version__', '?')})")
    except Exception as e:                                # noqa: BLE001
        r.bad(f"пакет noah НЕ импортируется: {e}")


def check_libraries(r: Reporter) -> None:
    r.title("2. Библиотеки голоса")
    for name, need in (("numpy", True), ("sounddevice", True),
                       ("faster_whisper", False), ("onnxruntime", False),
                       ("pycaw", False), ("PySide6", False)):
        try:
            m = __import__(name)
            ver = getattr(m, "__version__", "") or "есть"
            r.ok(f"{name} — {ver}")
        except Exception as e:                            # noqa: BLE001
            if need:
                r.bad(f"{name} отсутствует — голос работать не будет: {e}")
            else:
                r.warn(f"{name} отсутствует ({e})")
    try:
        import blue_onnx  # noqa: F401
        r.ok("blue_onnx готов (рот Blue TTS v3)")
    except Exception:
        try:
            import onnxruntime  # noqa: F401
            from noah import _blue_shim  # noqa: F401
            r.ok("встроенный ONNX-адаптер Blue TTS v3 готов (без пакета blue_onnx)")
        except Exception as e:                            # noqa: BLE001
            r.warn(f"Blue TTS ONNX недоступен ({e})")
    try:
        import faster_whisper  # noqa: F401
        r.ok("faster-whisper готов (запасные уши)")
    except Exception as e:                                # noqa: BLE001
        r.warn(f"faster-whisper не найден ({e}) — уши останутся на GigaAM "
               "или скачаются при обновлении")


def check_config(r: Reporter) -> None:
    r.title("3. Конфиг (config.json → voice.*)")
    try:
        import json
        cfg = json.loads((BASE_DIR / "config.json").read_text(encoding="utf-8"))
        v = cfg.get("voice", {}) or {}
        keys = [("wake_enabled", "будилка включена"),
                ("wake_word", "имя"),
                ("silence_finish_s", "тишина-конец команды, с"),
                ("max_record_s", "потолок записи, с"),
                ("followup_s", "уши без имени после ответа, с"),
                ("min_voice_rms", "порог речи (int16)"),
                ("vad_noise_factor", "речь громче шума в"),
                ("stt_model", "модель ушей"),
                ("stt_device", "уши считают на"),
                ("tts_voice", "голос рта")]
        for k, label in keys:
            r.ok(f"{label}: {v.get(k, '— (по умолчанию)')}")
        r.ok(f"быстрые уши GigaAM: {'вкл' if v.get('stt_gigaam', True) else 'выкл'}")
    except Exception as e:                                # noqa: BLE001
        r.bad(f"config.json не читается: {e}")


def check_data_dirs(r: Reporter) -> None:
    r.title("4. Папки данных")
    try:
        from noah.paths import data_root, speech_root
        dr, sr = data_root(), speech_root()
        r.ok(f"данные: {dr}")
        r.ok(f"голос: {sr}")
        for sub in ("stt", "gigaam", "bluev3", "voices"):
            d = sr / sub
            r.ok(f"{sub}/: {'есть' if d.is_dir() else 'появится при скачивании'}")
    except Exception as e:                                # noqa: BLE001
        r.bad(f"папки данных не открываются: {e}")


def check_models(r: Reporter) -> None:
    r.title("5. Модели на диске")
    try:
        from noah.paths import speech_root
        sr = speech_root()
        # whisper
        stt = sr / "stt"
        found = []
        if stt.is_dir():
            for d in sorted(stt.iterdir()):
                mb = d / "model.bin"
                if mb.is_file():
                    found.append(f"whisper-{d.name} ({mb.stat().st_size // (1024*1024)} МБ)")
        if found:
            for f in found:
                r.ok(f"уши whisper: {f}")
        else:
            r.warn("whisper не скачан — Ной скачает при первом запуске (один раз)")
        # gigaam
        g = sr / "gigaam"
        onnx, vocab = g / "v3_ctc.int8.onnx", g / "v3_vocab.txt"
        if onnx.is_file() and vocab.is_file():
            r.ok(f"быстрые уши GigaAM-v3: {onnx.stat().st_size // (1024*1024)} МБ "
                 "(основные уши, распознавание за 0,1–0,2 с)")
        else:
            r.warn("GigaAM ещё не скачана — Ной докачает её сам при старте "
                   "(225 МБ), пока уши на whisper (медленнее, но работает)")
        # v0.36.4: рот ОДИН — Blue TTS v3 (Kokoro удалён из проекта)
        blue = sr / "bluev3" / "onnx" / "vector_estimator.onnx"
        blue_voices = sr / "bluev3" / "voices"
        r.ok("рот Blue TTS v3: ONNX-модель есть (студийное качество)" if blue.is_file()
             else "рот Blue TTS v3: скачается при первом запуске")
        if blue_voices.is_dir():
            bvs = sorted(p.stem for p in blue_voices.glob("*.json"))
            r.ok(f"голоса Blue TTS: {', '.join(bvs) if bvs else 'появятся при скачивании'}")
    except Exception as e:                                # noqa: BLE001
        r.bad(f"проверка моделей не удалась: {e}")


def check_microphones(r: Reporter) -> None:
    r.title("6. Микрофоны")
    try:
        import sounddevice as sd
    except Exception as e:                                # noqa: BLE001
        r.bad(f"sounddevice недоступен: {e}")
        return
    try:
        for i, d in enumerate(sd.query_devices()):
            if int(d.get("max_input_channels", 0) or 0) > 0:
                api = ""
                try:
                    api = sd.query_hostapis()[int(d.get("hostapi", 0))].get("name", "")
                except Exception:                         # noqa: BLE001
                    pass
                r.line(f"  [{i}] {d.get('name')} ({api})")
        di = sd.query_devices(kind="input")
        r.ok(f"микрофон по умолчанию: [{di.get('index')}] {di.get('name')} "
             f"@ {int(di.get('default_samplerate') or 0)} Гц")
    except Exception as e:                                # noqa: BLE001
        r.bad(f"список микрофонов не получен: {e}")


def check_mic_record(r: Reporter, seconds: float = 3.0) -> None:
    r.title("7. Запись с микрофона (3 с, тишина в комнате)")
    try:
        import numpy as np
        import sounddevice as sd
    except Exception as e:                                # noqa: BLE001
        r.bad(f"запись невозможна: {e}")
        return
    try:
        rate = 16000
        rec = sd.rec(int(rate * seconds), samplerate=rate,
                     channels=1, dtype="int16")
        sd.wait()
        a = rec.reshape(-1).astype(np.float32) / 32768.0
        rms = float(np.sqrt(np.mean(a * a)) * 32768.0)
        peak = float(np.max(np.abs(a)) * 32768.0)
        r.ok(f"шум комнаты (RMS): {rms:.0f} ед., пик: {peak:.0f} ед.")
        # порог будилки как в wake.py (v0.27.1: считаем от измеренного шума)
        min_voice = 120.0
        noise_factor = 2.4
        try:
            import json
            v = (json.loads((BASE_DIR / "config.json")
                 .read_text(encoding="utf-8")) or {}).get("voice", {}) or {}
            min_voice = float(v.get("min_voice_rms", 120.0))
            noise_factor = float(v.get("vad_noise_factor", 2.4))
        except Exception:                                 # noqa: BLE001
            pass
        thr = max(rms * noise_factor, min_voice)
        r.ok(f"порог будилки: {thr:.0f} ед. (речь должна быть громче)")
        if peak >= thr:
            r.ok("в записи ЕСТЬ звук громче порога — будилка будет слышать")
        else:
            r.warn("запись тише порога — говорите ближе к микрофону или "
                   "снизьте voice.min_voice_rms в config.json")
    except Exception as e:                                # noqa: BLE001
        r.bad(f"запись не удалась (микрофон занят/закрыт?): {e}")


def check_wake_logic(r: Reporter) -> None:
    r.title("8. Логика будилки (имя «Ной», без железа)")
    try:
        from noah.wake import WakeListener
    except Exception as e:                                # noqa: BLE001
        r.bad(f"noah.wake не импортируется: {e}")
        return
    # wake_ok — метод ЭКЗЕМПЛЯРА (берёт имя из config); is_dribble — метод класса
    wl = WakeListener(lambda t: None, cfg={})
    cases = [
        ("«Ной, который час?» — имя услышано", wl.wake_ok("Ной, который час?"), True),
        ("«ну и скажи который час» — = «Ной, …»", wl.wake_ok("ну и скажи который час"), True),
        ("«но й который час» (GigaAM)", wl.wake_ok("но й который час"), True),
        ("«ноль открой блокнот» (GigaAM)", wl.wake_ok("ноль открой блокнот"), True),
        ("«в ней что-то есть» — НЕ обращение", wl.wake_ok("в ней что-то есть"), False),
        ("«найди файл» — НЕ обращение", wl.wake_ok("найди файл в папке"), False),
        ("«Ной. Ной. Ной. Ной.» — дребезг/эхо", WakeListener.is_dribble("Ной. Ной. Ной. Ной."), True),
        ("«включи музыку громко» — не дребезг", WakeListener.is_dribble("включи музыку громко"), False),
    ]
    for desc, got, want in cases:
        (r.ok if got == want else r.bad)(f"{desc} → {got}")


def check_validator(r: Reporter) -> None:
    r.title("9. Валидатор ушей (защита от галлюцинаций)")
    try:
        from noah import voice_engine as ve
    except Exception as e:                                # noqa: BLE001
        r.bad(f"noah.voice_engine не импортируется: {e}")
        return
    cases = [
        ("тишина → «Продолжение следует»", ve.validate_text("Продолжение следует")[0], False),
        ("тишина → «Субтитры сделал …»", ve.validate_text("Субтитры сделал Dmatorzok")[0], False),
        ("тишина → «Приятного просмотра»", ve.validate_text("Приятного просмотра!")[0], False),
        ("шум → «Подписывайтесь на канал»", ve.validate_text("Подписывайтесь на наш канал")[0], False),
        ("шум → «Доставка продуктов»", ve.validate_text("Доставка продуктов")[0], False),
        ("«[Музыка]» без слов", ve.validate_text("[Музыка]")[0], False),
        ("эхо → «Ной. Ной. Ной. Ной.»", ve.validate_text("Ной. Ной. Ной. Ной.")[0], False),
        ("латиница → «what time is it»", ve.validate_text("what time is it")[0], False),
        ("живая команда «открой блокнот»", ve.validate_text("открой блокнот")[0], True),
        ("живой вопрос «который час?»", ve.validate_text("Ной, который час?")[0], True),
    ]
    for desc, got, want in cases:
        (r.ok if got == want else r.bad)(f"{desc} → {'отброшено' if not got else 'принято'}")
    s = ve.EARS_STATS
    r.line(f"  статистика этой сессии: принято {s['accepted']}, "
           f"отброшено {s['rejected']}, причины: {s['reasons'] or '—'}")


def check_ears_live(r: Reporter) -> None:
    r.title("10. Живой тест ушей: ТИШИНА не должна превращаться в слова")
    try:
        from noah.paths import speech_root
        sr = speech_root()
        import numpy as np
    except Exception as e:                                # noqa: BLE001
        r.bad(f"подготовка не удалась: {e}")
        return
    # GigaAM на диске → честный тест без загрузки whisper
    g = sr / "gigaam"
    if (g / "v3_ctc.int8.onnx").is_file():
        try:
            from noah.stt_gigaam import GigaAMEars
            gig = GigaAMEars(g)
            silence = np.zeros(16000 * 2, dtype=np.float32)
            meta = gig.transcribe(silence)
            txt = str(meta.get("text") or "").strip()
            if not txt:
                r.ok("GigaAM: тишина → ПУСТОЙ текст (фантазий нет)")
            else:
                r.bad(f"GigaAM: тишина → «{txt[:60]}» — пришли этот отчёт!")
            tone = (np.sin(2 * np.pi * 440 * np.arange(16000) / 16000)
                    * 0.4).astype(np.float32)
            meta2 = gig.transcribe(tone)
            txt2 = str(meta2.get("text") or "").strip()
            r.line(f"  тон 440 Гц → «{txt2[:60] or '(пусто)'}» "
                   f"(nsp {meta2.get('no_speech_prob')}, alp {meta2.get('avg_logprob')})")
        except Exception as e:                            # noqa: BLE001
            r.bad(f"GigaAM-тест не удался: {e}")
        return
    # whisper: тестируем ТОЛЬКО если модель уже скачана (400 МБ не качаем)
    stt = sr / "stt"
    model_dir = None
    if stt.is_dir():
        for d in sorted(stt.iterdir()):
            if (d / "model.bin").is_file():
                model_dir = d
                break
    if model_dir is None:
        r.warn("модель ушей ещё не скачана — Ной скачает при первом запуске; "
               "тест тишины будет при следующей диагностике")
        return
    try:
        import faster_whisper  # noqa: F401
        from noah import voice_engine as ve
        ears = ve.LocalEars(model=model_dir.name, device="cpu", use_gigaam=False)
        silence = np.zeros(16000 * 2, dtype=np.float32)
        meta = ears.transcribe_pcm_meta(silence, 16000, prompt="Ной.")
        txt = str(meta.get("text") or "").strip()
        ok_, reason, _ = ve.validate_text(txt, meta)
        if not txt or not ok_:
            r.ok(f"whisper: тишина → отброшено валидатором "
                 f"({reason or 'пусто'}) — галлюцинаций в мозг не пройдёт")
        else:
            r.bad(f"whisper: тишина → «{txt[:60]}» — пришли этот отчёт!")
        import time as _t
        t0 = _t.time()
        speech = (np.sin(2 * np.pi * 200 * np.arange(16000 * 2) / 16000)
                  * 0.2).astype(np.float32)
        ears.transcribe_pcm_meta(speech, 16000, prompt="Ной.")
        r.ok(f"скорость ушей: 2 с аудио разобраны за {_t.time() - t0:.1f} с "
             "(CPU, int8)")
    except Exception as e:                                # noqa: BLE001
        r.bad(f"whisper-тест не удался: {e}")


def check_mouth(r: Reporter, play: bool = False) -> None:
    r.title("11. Рот (Blue TTS v3): синтез проверочной фразы")
    try:
        from noah import voice_engine as ve
        # v0.36.4: рот один — Blue TTS v3 (Kokoro удалён из проекта)
        mouth = ve.BlueMouth()
        if not mouth.ready:
            r.warn("Голос ещё не скачан — Ной скачает при первом запуске")
            return
        t0 = time.time()
        wav = mouth.speak_wav("Проверка голоса. Уши и рот готовы.")
        dt = time.time() - t0
        import numpy as np
        with wave.open(str(wav), "rb") as w:
            n_frames = w.getnframes()
            sr = w.getframerate() or 1
            pcm = np.frombuffer(w.readframes(n_frames), dtype=np.int16)
        secs = n_frames / float(sr)
        peak = int(np.max(np.abs(pcm))) if pcm.size else 0
        rms = float(np.sqrt(np.mean(pcm.astype(np.float64) ** 2))) if pcm.size else 0.0
        if peak < 50 or rms < 5.0:
            r.bad(f"синтез вернул тишину ({secs:.1f} с, пик {peak}, RMS {rms:.1f})")
        else:
            r.ok(f"синтез: {secs:.1f} с аудио за {dt:.1f} с "
                 f"(голос «{mouth.voice}», пик {peak}, RMS {rms:.0f})")
        if play:
            try:
                from noah.voice import play_wav
                play_wav(wav)
                r.ok("фраза проиграна вслух — вы должны были её услышать")
            except Exception as e:                        # noqa: BLE001
                r.bad(f"проигрывание не удалось: {e}")
        try:
            wav.unlink(missing_ok=True)
        except Exception:                                 # noqa: BLE001
            pass
    except Exception as e:                                # noqa: BLE001
        r.bad(f"рот не смог: {e}")


def check_journal_tail(r: Reporter, lines_n: int = 15) -> None:
    r.title("12. Хвост журнала (последние события голоса)")
    try:
        from noah.paths import app_data_dir, data_root
        jp = app_data_dir() / "journal.log"
        if not jp.is_file():
            alt = data_root() / "journal.log"
            if alt.is_file():
                jp = alt
        if not jp.is_file():
            r.warn(f"журнал не найден: {jp} (появится после первого запуска Ноя)")
            return
        lines = jp.read_text(encoding="utf-8", errors="ignore").splitlines()
        tail = [ln for ln in lines[-200:] if any(
            k in ln for k in ("будилка", "уши", "bluetts", "голос", "Запуск Ной"))]
        for ln in tail[-lines_n:]:
            r.line(f"  {ln[-150:]}")
        r.ok(f"журнал: {jp} ({len(lines)} строк)")
    except Exception as e:                                # noqa: BLE001
        r.bad(f"журнал не читается: {e}")


# ------------------------------------------------------------------ запуск
def run_checks(progress=None, no_mic: bool = False, play: bool = False) -> tuple:
    """Все проверки; progress(строка) — для окна диагностики. → (Reporter, путь)."""
    r = Reporter()
    steps = [check_environment, check_libraries, check_config, check_data_dirs,
             check_models, check_microphones, check_wake_logic, check_validator,
             check_ears_live, check_journal_tail]
    if not no_mic:
        steps.insert(6, lambda rep: check_mic_record(rep, 3.0))
    for step in steps:
        if progress:
            try:
                progress(step.__name__)
            except Exception:                             # noqa: BLE001
                pass
        try:
            step(r)
        except Exception as e:                            # noqa: BLE001
            r.bad(f"проверка {step.__name__} упала: {e}")
    if play:
        check_mouth(r, play=True)
    r.title("ИТОГ")
    r.line(r.summary())
    # отчёт на диск: рядом со скриптом (в репо) — хозяин просто присылает файл
    report_path = BASE_DIR / REPORT_NAME
    stamp = time.strftime("%d.%m.%Y %H:%M")
    body = (f"ДИАГНОСТИКА ГОЛОСА НОЙ — {stamp}\n"
            f"Python {sys.version.split()[0]}, "
            f"{'Windows' if sys.platform == 'win32' else sys.platform}\n"
            + "\n".join(r.lines) + "\n")
    try:
        report_path.write_text(body, encoding="utf-8")
        r.line(f"Отчёт сохранён: {report_path}")
    except Exception as e:                                # noqa: BLE001
        r.bad(f"отчёт не записан: {e}")
    return r, report_path


def main() -> None:
    args = sys.argv[1:]
    gui = "--gui" in args
    no_mic = "--no-mic" in args
    play = "--play" in args
    if gui:
        try:
            from noah.ui.voice_diag import run_gui
            run_gui(no_mic=no_mic, play=play)
            return
        except Exception as e:                            # noqa: BLE001
            print(f"Окно недоступно ({e}) — консольный режим")
    print("ДИАГНОСТИКА ГОЛОСА НОЙ — запускаю проверки…\n")
    r, path = run_checks(no_mic=no_mic, play=play)
    print("\n".join(r.lines))
    print(f"\nОтчёт: {path}")


if __name__ == "__main__":
    main()

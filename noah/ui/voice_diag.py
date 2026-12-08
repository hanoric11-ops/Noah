"""Окно диагностики голоса Ной — проверка микрофона и синтеза речи.

Открывается: `python check_voice.py --gui` или Noah_VoiceDiag.bat.
Показывает: живой уровень микрофона, кнопку «Запустить диагностику»
(все проверки check_voice.py), подробный отчёт и кнопку «Открыть журнал».
Всё работает локально, без отправки данных наружу.

Потокобезопасность: диагностика идёт в фоновом потоке, а вывод в окно —
только через очередь, которую drain() выгружает в GUI-потоке по таймеру
QTimer (QTextEdit нельзя трогать из чужого потока).
"""
from __future__ import annotations

import queue
import sys
import threading
import time
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))


def run_gui(no_mic: bool = False, play: bool = False) -> None:
    """Открыть окно диагностики (блокирует до закрытия)."""
    try:
        from PySide6.QtCore import QTimer
        from PySide6.QtWidgets import (QApplication, QCheckBox, QHBoxLayout,
                                       QLabel, QProgressBar, QPushButton,
                                       QPlainTextEdit, QVBoxLayout, QWidget)
    except Exception as e:                                # noqa: BLE001
        raise RuntimeError(f"нет PySide6 — окно недоступно: {e}")

    import check_voice as cv

    app = QApplication.instance() or QApplication(sys.argv[:1])
    win = QWidget()
    win.setWindowTitle("Ной — диагностика голоса")
    win.resize(880, 660)
    win.setStyleSheet(
        "QWidget { background: #070b12; color: #f1f5f9; font-family: 'Segoe UI', sans-serif; font-size: 13px; }"
        "QLabel { background: transparent; color: #cbd5e1; }"
        "QCheckBox { color: #e2e8f0; spacing: 8px; }"
        "QProgressBar { background: rgba(56,189,248,0.12); border: 1px solid rgba(56,189,248,0.22); "
        "border-radius: 7px; text-align: center; color: #f1f5f9; min-height: 18px; }"
        "QProgressBar::chunk { border-radius: 6px; background: qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 #06b6d4, stop:1 #4f46e5); }"
        "QPlainTextEdit { background: #0d1522; color: #e2e8f0; border: 1px solid rgba(56,189,248,0.20); border-radius: 10px; padding: 8px; }"
        "QPushButton { background: rgba(23,34,53,0.88); color: #e2e8f0; border: 1px solid rgba(56,189,248,0.24); border-radius: 10px; padding: 7px 14px; font-weight: 600; }"
        "QPushButton:hover { background: rgba(6,182,212,0.22); border-color: #38bdf8; color: #ffffff; }"
    )

    lay = QVBoxLayout(win)
    title = QLabel("Уши и рот Ной — проверка тракта (всё локально)")
    title.setStyleSheet("font-size: 17px; font-weight: 700; color: #ffffff; padding: 4px 0;")
    lay.addWidget(title)

    # ---- живой уровень микрофона
    mic_row = QHBoxLayout()
    mic_label = QLabel("Микрофон:")
    mic_bar = QProgressBar()
    mic_bar.setRange(0, 100)
    mic_bar.setValue(0)
    mic_bar.setFormat("тишина")
    mic_row.addWidget(mic_label)
    mic_row.addWidget(mic_bar, 1)
    lay.addLayout(mic_row)

    class MicMeter:
        """Живой уровень: RMS потока микрофона → полоса (0—100).

        Колбэк sounddevice крутится в аудио-потоке и только обновляет
        число self.level; рисует полоса GUI-таймер (потокобезопасно).
        """

        def __init__(self) -> None:
            import numpy as np
            self._np = np
            self.stream = None
            self.level = 0.0
            self.err = ""

        def start(self) -> None:
            try:
                import sounddevice as sd

                def cb(indata, frames, t_info, status):
                    a = indata.reshape(-1).astype("float32") / 32768.0
                    if a.size:
                        self.level = float(
                            self._np.sqrt((a * a).mean()) * 32768.0)

                self.stream = sd.InputStream(samplerate=16000, channels=1,
                                             dtype="int16", blocksize=1600,
                                             callback=cb)
                self.stream.start()
            except Exception as e:                        # noqa: BLE001
                self.err = str(e)[:140]

        def stop(self) -> None:
            if self.stream is not None:
                try:
                    self.stream.stop()
                    self.stream.close()
                except Exception:                         # noqa: BLE001
                    pass
                self.stream = None

    meter = MicMeter()
    meter.start()

    # ---- отчёт
    out = QPlainTextEdit()
    out.setReadOnly(True)
    out.setPlaceholderText("Нажмите «Запустить диагностику» — отчёт появится "
                           "здесь и сохранится в voice_report.txt")
    out.setStyleSheet("QPlainTextEdit { font-family: Consolas, monospace; "
                      "font-size: 12px; }")
    lay.addWidget(out, 1)

    btn_row = QHBoxLayout()
    run_btn = QPushButton("Запустить диагностику")
    run_btn.setStyleSheet("padding: 8px 16px;")
    journal_btn = QPushButton("Открыть журнал")
    close_btn = QPushButton("Закрыть")
    btn_row.addWidget(run_btn)
    btn_row.addWidget(journal_btn)
    btn_row.addStretch(1)
    btn_row.addWidget(close_btn)
    lay.addLayout(btn_row)

    chk_row = QHBoxLayout()
    chk_mic = QCheckBox("не трогать микрофон (--no-mic)")
    chk_play = QCheckBox("проиграть фразу рта вслух (--play)")
    chk_row.addWidget(chk_mic)
    chk_row.addWidget(chk_play)
    chk_row.addStretch(1)
    lay.insertLayout(4, chk_row)

    note = QLabel("Порядок: окружение → библиотеки → конфиг → модели → "
                  "микрофон (3 с записи) → логика будилки → валидатор → "
                  "живой тест ушей → рот → журнал.")
    note.setWordWrap(True)
    lay.addWidget(note)

    state = {"busy": False}
    log_q: "queue.Queue[str]" = queue.Queue()

    def drain() -> None:
        """GUI-поток: выгружает строки из очереди в окно отчёта."""
        lines: list[str] = []
        try:
            while True:
                lines.append(log_q.get_nowait())
        except queue.Empty:
            pass
        if lines:
            out.appendPlainText("\n".join(lines))
        if not state["busy"] and not run_btn.isEnabled():
            run_btn.setEnabled(True)
            out.appendPlainText("[ГОТОВО] отчёт также сохранён в voice_report.txt")

    def tick() -> None:
        """Полоса уровня: <20 тишина, дальше — шепот/речь."""
        lvl = meter.level
        mic_bar.setValue(int(min(100, lvl / 4.0)))
        if lvl > 120.0:
            mic_bar.setFormat("слышу речь!")
        elif lvl > 20.0:
            mic_bar.setFormat("шум/шепот")
        else:
            mic_bar.setFormat("тишина")

    timer_drain = QTimer(win)
    timer_drain.timeout.connect(drain)
    timer_drain.start(150)
    timer_tick = QTimer(win)
    timer_tick.timeout.connect(tick)
    timer_tick.start(100)

    def on_run() -> None:
        if state["busy"]:
            return
        state["busy"] = True
        run_btn.setEnabled(False)
        log_q.put(f"\n>>> Диагностика запущена {time.strftime('%H:%M:%S')}…")

        def progress(name: str) -> None:
            log_q.put(f"  шаг: {name}")

        def job() -> None:
            try:
                rep, path = cv.run_checks(progress=progress,
                                          no_mic=chk_mic.isChecked(),
                                          play=chk_play.isChecked())
                log_q.put("\n".join(rep.lines))
                log_q.put(f"\nОтчёт сохранён: {path}")
            except Exception as e:                        # noqa: BLE001
                log_q.put(f"[ПРОБЛЕМА] диагностика упала: {e}")
            finally:
                state["busy"] = False

        threading.Thread(target=job, daemon=True,
                         name="noah-voice-diag").start()

    def on_journal() -> None:
        try:
            from noah.paths import data_root
            jp = data_root() / "journal.log"
            if sys.platform == "win32":
                import os
                os.startfile(str(jp))                     # noqa: S606
            else:
                log_q.put(f"Журнал: {jp}")
        except Exception as e:                            # noqa: BLE001
            log_q.put(f"журнал не открылся: {e}")

    run_btn.clicked.connect(on_run)
    journal_btn.clicked.connect(on_journal)
    close_btn.clicked.connect(win.close)

    if meter.err:
        log_q.put(f"Живой уровень микрофона недоступен: {meter.err}")

    win.show()
    app.exec()
    meter.stop()
    timer_drain.stop()
    timer_tick.stop()

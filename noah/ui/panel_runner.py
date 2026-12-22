"""Qt application bootstrap for the desktop panel."""
from __future__ import annotations

import os
import sys

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont, QIcon
from PySide6.QtWidgets import QApplication

from noah import journal
from noah.ui.theme import aurora_font_families


def run_panel_app(port: int, start_hidden: bool = False, *, panel_class) -> int:
    # v0.9.17: панель — тоже под присмотром чёрного ящика (в dev-режиме это
    # отдельный процесс; в exe hook уже стоит — установка идемпотентна)
    try:
        journal.install_excepthook()
        journal.log("панель", "интерфейс запускается…")
    except Exception:
        pass
    # QtWebEngine требует AA_ShareOpenGLContexts до создания QApplication и
    # мягких GPU-флагов, чтобы две WebGL-сцены не роняли драйвер на Windows.
    try:
        QApplication.setAttribute(Qt.AA_ShareOpenGLContexts, True)
    except Exception:
        pass
    if not os.environ.get("QTWEBENGINE_CHROMIUM_FLAGS"):
        os.environ["QTWEBENGINE_CHROMIUM_FLAGS"] = (
            "--disable-gpu-sandbox --ignore-gpu-blocklist --enable-webgl"
        )
    if sys.platform == "win32" and "QT_LOGGING_RULES" not in os.environ:
        os.environ["QT_LOGGING_RULES"] = "qt.qpa.window=false"
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    app.setStyle("Fusion")
    font = QFont(aurora_font_families()[0], 10)
    app.setFont(font)
    try:
        app.setWindowIcon(QIcon(str(__import__("pathlib").Path(__file__).resolve().parent.parent.parent / "Noah.png")))
    except Exception:
        pass
    try:
        panel = panel_class(port)
    except Exception as _exc:            # v0.36.2: окно не собралось
        # Два раза подряд (иконки, whitelist host) панель падала ВНУТРИ
        # конструктора — хозяин видел только «ФАТАЛЬНО: запуск Ной.exe»
        # с трейсбеком без объяснения. Теперь причина названа человеческим
        # языком, а Ной честно продолжает работать в консольном режиме
        # (ядро и голос уже подняты) — вместо полного отказа запуска.
        detail = f"{type(_exc).__name__}: {_exc}"
        try:
            journal.error("панель", "интерфейс не собрался", detail=detail,
                          exc=_exc)
        except Exception:
            pass
        print("Панель не открылась: " + detail)
        print("Ной продолжает работать в консольном режиме. Пришлите "
              "этот текст в чат — файл data\\crash\\crash_*.log уже создан.")
        return 2
    if start_hidden:
        panel.hide()
    else:
        panel.show()
    try:
        journal.log("панель", "интерфейс готов")
    except Exception:
        pass
    rc = app.exec()
    try:
        journal.close_native_faulthandler()
    except Exception:
        pass
    return rc


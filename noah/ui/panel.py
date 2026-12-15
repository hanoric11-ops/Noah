"""Окно-панель Ной 5.0 — «Командный центр» в дизайне KIRA.

Дизайн-токены (палитра, радиусы, шрифты, свечения) извлечены из оригинального
app.asar Киры и воспроизведены на PySide6:

  • безрамочное окно с собственной шапкой: логотип-сфера, «Глобальный поиск»
    (Ctrl+K, ищет по диалогам, действиям и разделам), кнопки окна;
  • левый сайдбар с разделами НОЙ / ЗНАНИЯ / ДЕЙСТВИЯ / НАСТРОЙКА;
  • КОМАНДНЫЙ ЦЕНТР — приветствие-«герой», 4 карточки статистики, система
    (CPU/RAM/аптайм), карточка зрения с настоящим переключателем, «что Ной
    о тебе знает», последние диалоги/напоминания/действия, дорожная карта,
    правая колонка: состояние, быстрые действия, последние диалоги;
  • ДИАЛОГ — история диалогов + чат с бабблами в палитре KIRA;
  • НАПОМИНАНИЯ, ПАМЯТЬ, ДЕЙСТВИЯ, НАСТРОЙКИ, ЖУРНАЛ — как раньше,
    но в новом оформлении.

Трей, аватар и подтверждения — как в Фазах 2–4.
"""
import html
import json
import logging
import os
import re
import sys
import threading
import time
from pathlib import Path

from PySide6.QtCore import (Qt, Signal, QObject, QTimer, QPoint, QEvent, QUrl,
                            QDir, QRect, QPointF, QRectF, QSize, QStandardPaths)
from PySide6.QtGui import (
    QFont, QIcon, QPixmap, QPainter, QColor, QRadialGradient, QShortcut,
    QKeySequence, QDesktopServices, QCursor, QPainterPath, QPen,
)
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QBoxLayout, QGridLayout,
    QTextBrowser, QLineEdit, QPushButton, QLabel, QCheckBox, QProgressBar,
    QComboBox, QCompleter, QFormLayout, QMessageBox, QPlainTextEdit, QGroupBox,
    QSystemTrayIcon, QMenu, QStackedWidget, QFrame, QListWidget,
    QListWidgetItem, QScrollArea, QSizeGrip, QInputDialog, QDialog,
    QFileDialog, QTreeView, QFileSystemModel, QSplitter, QHeaderView, QLayout,
    QSizePolicy, QSlider, QSpinBox, QTabWidget,
)

# Встроенные векторные SVG-иконки линейного стиля (без внешних ресурсов).
# Возвращает QIcon или None.
from noah.ui import icons as _icons
from noah.ui import tooltips as ui_tooltips


# Ленивый импорт requests — UI стартует быстрее.


import psutil
from noah import APP_NAME, BASE_DIR, RESOURCE_DIR, __version__
from noah import config as cfgmod
from noah import backup as backupmod
from noah import i18n as i18nmod
from noah import ipc as ipcmod
from noah import voice as voicemod
# v0.36.4: голос Ной — свой движок: Blue TTS v3 (рот, процессор, студийное
# качество) + GigaAM-v3 (уши, ONNX; whisper — честный запасной). Сервер
# Voicebox выведен из тракта — модуль не импортируется, сервер сам не
# поднимается, видеопамять — только мозгу.
from noah import voice_engine as ve  # noqa: E402  — свой движок речи (v0.20.0)
from noah import hardware as hwmod
from noah import journal  # v0.9.17: чёрный ящик — панель тоже пишет шаги
from noah import support as supportmod  # поддержка ПО и отчёты разработчику
from noah import supervisor as supervisor_mod  # v0.33: белый список host в настройках
from noah.supervisor import ALLOWED_HOSTS
from noah.bus import BusClient
from noah.personal import PREF_CATEGORIES, WIZARD_STEPS
from .avatar import Avatar
from . import avatar_lib as alib

# ФИКС (ночной чек-ап pyflakes): раньше в трёх except-блоках звали log,
# которого в модуле нет — обработчик ошибок сам падал с NameError
# (ровно тот же класс бага, что убивал студию в v0.9.12).
log = logging.getLogger("noah.ui.panel")



from noah.ui.theme import (
    ACCENT,
    ACCENT_2,
    ACCENT_LIGHT,
    ACCENT_TEXT,
    BG0,
    BG1,
    BG2,
    BG3,
    BORDER,
    BORDER_STRONG,
    ERR_RED,
    OK_GREEN,
    QSS,
    TEXT0,
    TEXT1,
    TEXT2,
    WARN_AMBER,
    _QSS_TEMPLATE,
    make_qss,
)



# ------------------------------------------------------------------ helpers
from noah.ui.panel_helpers import (
    _EDGE_M, _edge_flags, _ht_code, greet_word, make_tray_icon, sphere_pixmap,
    FlowLayout, _qicon, _WheelGuard, _fit_combo_popup, _no_wheel,
    _LazyRequests, requests, STATE_LABELS, RISK_LABELS,
)
from noah.ui.panel_window_mixin import _PanelWindowMixin
from noah.ui.panel_lifecycle_mixin import _PanelLifecycleMixin
from noah.ui.panel_accounts_mixin import _PanelAccountsMixin
from noah.ui.panel_files_mixin import _PanelFilesMixin
from noah.ui.panel_support_mixin import _PanelSupportMixin
from noah.ui.panel_knowledge_mixin import _PanelKnowledgeMixin
from noah.ui.panel_avatar_mixin import _PanelAvatarMixin
from noah.ui.panel_components import (
    _AdaptiveScrollArea, Backdrop, CursorGlow, NotificationBubble, TitleBar,
    _KeyTestWorker, _ModelPickWorker, BusBridge,
)
from noah.ui.panel_controls_mixin import _PanelControlsMixin
from noah.ui.panel_navigation_home_mixin import _PanelNavigationHomeMixin
from noah.ui.panel_content_mixin import _PanelContentMixin
from noah.ui.panel_settings_mixin import _PanelSettingsMixin
from noah.ui.panel_notifications_mixin import _PanelNotificationsMixin
from noah.ui.panel_conversation_mixin import _PanelConversationMixin
from noah.ui.panel_bus_runtime_mixin import _PanelBusRuntimeMixin
from noah.ui.panel_avatar_lifecycle_mixin import _PanelAvatarLifecycleMixin


























class Panel(_PanelLifecycleMixin, _PanelControlsMixin, _PanelNavigationHomeMixin, _PanelContentMixin, _PanelSettingsMixin, _PanelNotificationsMixin, _PanelConversationMixin, _PanelBusRuntimeMixin, _PanelAvatarLifecycleMixin, _PanelAvatarMixin, _PanelKnowledgeMixin, _PanelSupportMixin, _PanelFilesMixin, _PanelAccountsMixin, _PanelWindowMixin, QMainWindow):
    PAGE_HOME, PAGE_CHAT, PAGE_REMIND, PAGE_MEMORY, PAGE_ACTIONS, PAGE_SETTINGS, PAGE_LOG = range(7)
    # v0.9.0 «Личный Ной»: новые личные разделы
    PAGE_USERS, PAGE_CONTACTS, PAGE_SKILLS, PAGE_PROJECTS, PAGE_FILES = range(7, 12)
    # v0.33.13: «Разум» — память, идеи, модули саморазвития
    PAGE_MIND = 12
    # 7 специализированных разделов (Студия, Генератор, Архитектура, Безопасность, Авто+Офис, Поиск+Агенты, Разум PRO)
    PAGE_STUDIO, PAGE_APPGEN, PAGE_ARCHMAP, PAGE_SECURITY = range(13, 17)
    PAGE_AUTOMATION, PAGE_SEARCH_AGENTS, PAGE_MIND_PRO, PAGE_AVATAR = range(17, 21)
    PAGE_SUPPORT = 21
    PAGE_LABELS = [(0, "Командный центр"), (1, "Диалог"), (2, "Напоминания"),
                   (3, "Память"), (4, "Действия"), (5, "Настройки"), (6, "Журнал"),
                   (7, "Пользователи"), (8, "Контакты"), (9, "Навыки"),
                   (10, "Проекты"), (11, "Проводник"), (12, "Разум"),
                   (13, "Студия"), (14, "Приложения"), (15, "Архитектура"),
                   (16, "Безопасность"), (17, "Авто и Офис"),
                   (18, "Поиск и Агенты"), (19, "Разум PRO"),
                   (20, "Персонаж"), (21, "Поддержка")]

    # v0.9.4 «Говорящий Ной»: голос из аудио-потока → GUI (Qt сам переносит
    # сигнал в поток интерфейса — трогать виджеты из потока звука нельзя)
    voice_text = Signal(str)
    voice_partial = Signal(str)
    voice_error = Signal(str)
    # v0.9.14 «закон загрузок»: события загрузок из фоновых потоков
    # (start/progress/done/error) → полоска в панели + сообщения в чат
    dl_event = Signal(object)
    # v0.13.1 «Живой отклик»: результаты фоновых перечиток (аудио-устройства,
    # голоса Voicebox) приезжают в GUI-поток сигналами — запуск панели больше
    # НЕ ждёт ни PortAudio (с USB-микрофоном это 10–15 с), ни HTTP-проб сервера
    audio_devices_ready = Signal(object)      # (список вывода, список ввода)
    hw_status_ready = Signal(str)             # строка статуса железа/VRAM из фона
    engine_setup_ready = Signal(str)          # итог скачивания PrismML/llama-server из фона
    voice_mouth_busy = Signal(bool)           # рот говорит/замолчал → анимация аватара
    voice_avatar_emotion = Signal(str)        # эмоция VoiceDirector → мимика 3D-аватара
    avatar_install_done = Signal(object)      # (style, name, portrait_ok, model_ok, sprites_ok, last_err)
    autoprovision_done = Signal(object)       # итог фонового автоподбора/загрузки моделей
    raise_requested = Signal()                # IPC single-instance: поднять главное окно
    dictation_ready = Signal(object)          # итог голосовой диктовки
    dictation_error = Signal(str)             # ошибка диктовки

    def __init__(self, port: int):
        self._initialize_panel(port)

    # ================================================== рамка: ресайз и путь
    # ================================================== каркас
    def _build_ui(self) -> None:
        central = Backdrop()
        v = QVBoxLayout(central)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)
        self.titlebar = TitleBar(self)
        v.addWidget(self.titlebar)
        # v0.9.14 «закон загрузок»: полоска видна на ЛЮБОЙ странице —
        # хозяин всегда видит, что Ной качает и сколько осталось
        v.addWidget(self._build_dl_strip())
        body = QHBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)
        body.addWidget(self._build_sidebar())
        right_shell = QWidget()
        rv_shell = QVBoxLayout(right_shell)
        rv_shell.setContentsMargins(0, 0, 0, 0)
        rv_shell.setSpacing(0)
        rv_shell.addWidget(self._build_stack(), 1)
        rv_shell.addWidget(self._build_command_dock())
        body.addWidget(right_shell, 1)
        v.addLayout(body, 1)
        if self._frameless:
            grip = QSizeGrip(central)
            grip.setFixedSize(14, 14)
            v.addWidget(grip, 0, Qt.AlignBottom | Qt.AlignRight)
            # v0.9.1: запасной ресайз мышью — фильтр на фоне и шапке
            self._install_resize_fallback(central)
            self._install_resize_fallback(self.titlebar)
        # v0.9.1: «свет рядом с курсором» (наш вариант, отключается в настройках).
        # Курсор опрашиваем таймером — события мыши над дочерними виджетами
        # не доходят до фона, а опрос 25 раз в секунду дешевле фильтра на всё приложение.
        self.glow = None
        self._glow_timer2 = None
        if bool(self.cfg.get("ui", {}).get("cursor_glow", True)):
            self.glow = CursorGlow(central)
            self.glow.hide()
            self._glow_timer2 = QTimer(self)
            self._glow_timer2.setInterval(100)  # v0.30.2: 40мс→100мс — 25→10 кадр/с, меньше нагрузка на ЦП
            self._glow_timer2.timeout.connect(self._glow_follow_cursor)
            self._glow_timer2.start()
        self.setCentralWidget(central)
        if getattr(self, "_ui_lang", "ru") == "ru":
            try:
                ui_tooltips.apply_panel_tooltips(self)
            except Exception:
                pass



    # ---------------------------------------------------------------- сайдбар (Navigation Rail)





    # ==================================================== ГОЛОС (Фаза 6, v0.9.4)












    # ============================================ ЗАКОН ЗАГРУЗОК (v0.9.14)
    # Хозяин: «опять нет окна что идет загрузка, нет полоски с ней, в чате
    # не понятно загружается ли она… мы будем много загружать данных извне».
    # С этого момента ЛЮБАЯ загрузка в Ной обязана:
    #   1) показать полоску в панели (видна на любой странице, под шапкой);
    #   2) написать начало и итог в ЧАТ (⬇/✔/✖) — история не теряется;
    #   3) никогда не выбрасывать прогресс (никаких progress=lambda: None).



    # ------------------------------------------------ v0.20.0: голос Ной
    # Рот — Blue TTS v3 (процессор, ONNX, студийное качество), уши —
    # GigaAM-v3 (быстрые) + faster-whisper (запасной). Сервер Voicebox
    # выведен из тракта: ни установки, ни прогрева, ни клонов.























    # ------------------------------------------------- v0.9.5: бэкапы



    # ================================================== ПРОФИЛИ (Фаза 5)




    # ================================================== v0.9.0 АНКЕТА-ЗНАКОМСТВО


    # ================================================== ПОМОЩЬ ПО КЛЮЧАМ




    # ================================================================== ГЛАВНАЯ





        # (FlowLayout — растяжка не нужна, чипы переносятся сами)


























    # ================================================================== ДИАЛОГ

    # ================================================================== НАПОМИНАНИЯ





    # ================================================================== ПАМЯТЬ









    # ================================================================== РАЗУМ

    # -------------------------------------------------------------- работа разума






    # ================================================================== ЭТАП 3: 7 ТЯЖЁЛЫХ РАЗДЕЛОВ UI

































































    # ============================================================== ПОДДЕРЖКА ПО





























    # ================================================================== ДЕЙСТВИЯ







    # ================================================================== НАСТРОЙКИ




    # ================================================================== ЖУРНАЛ



    # ================================================== v0.9.0 ПОЛЬЗОВАТЕЛИ








    # ================================================== v0.9.0 КОНТАКТЫ







    # ================================================== v0.9.0 НАВЫКИ






    # ---------------- v0.32.4: системные навыки SKILL.md










    # ================================================== v0.9.0 ПРОЕКТЫ







    # ================================================== v0.9.1 ФАЙЛЫ (проводник)

    # ------------------------------------------------------------ проводник







    # ------------------------------------------------------------ поиск по индексу





    # ================================================================== ТРЕЙ







    # ================================================== БАННЕР УВЕДОМЛЕНИЙ (v0.8.0)




    # ================================================================== ЧАТ












































    # ================================================================== ШИНА






    # ================================================================== НАСТРОЙКИ

    # ---------------------------------------------------------------- ключ: проверка


























    # ================================================================== АВАТАР / ВЫХОД













































def run_app(port: int, start_hidden: bool = False) -> int:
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
    font = QFont("Segoe UI", 10)
    app.setFont(font)
    try:
        app.setWindowIcon(QIcon(str(__import__("pathlib").Path(__file__).resolve().parent.parent.parent / "Noah.png")))
    except Exception:
        pass
    try:
        panel = Panel(port)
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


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


























class Panel(_PanelControlsMixin, _PanelNavigationHomeMixin, _PanelContentMixin, _PanelSettingsMixin, _PanelNotificationsMixin, _PanelConversationMixin, _PanelBusRuntimeMixin, _PanelAvatarLifecycleMixin, _PanelAvatarMixin, _PanelKnowledgeMixin, _PanelSupportMixin, _PanelFilesMixin, _PanelAccountsMixin, _PanelWindowMixin, QMainWindow):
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
        super().__init__()
        self.setWindowTitle(f"{APP_NAME} — командный центр")
        self.cfg = cfgmod.load()
        frameless = bool(self.cfg.get("ui", {}).get("frameless", True))
        self._frameless = frameless
        if frameless:
            self.setWindowFlag(Qt.FramelessWindowHint, True)
        # v0.9.0: масштаб интерфейса из настроек (90–130 %)
        self._ui_scale = 100
        self._was_maximized = bool(((self.cfg.get("ui") or {}).get("window") or {}).get("max"))
        try:
            self._ui_scale = max(80, min(140, int(self.cfg.get("ui", {}).get("scale", 100))))
        except Exception:
            self._ui_scale = 100
        self.setStyleSheet(make_qss(self._ui_scale))
        # v0.9.3: минимум окна зависит от масштаба — читаем масштаб ДО геометрии
        self._restore_geometry()
        # v0.9.4 «Говорящий Ной»: рот (озвучка напоминаний) — создаём сразу.
        # v0.12.0 «Один голос»: весь голос — Voicebox (Chatterbox, клонированные
        # голоса хозяина + Whisper для ушей). Никакого torch/pip в процессе.
        self.speaker = voicemod.Speaker(
            # v0.9.6 «Голос слышен»: если голос не прозвучал — честный тост
            # с причиной, а не тихое молчание (закон остаётся в силе);
            # v0.9.8: устройство вывода из Настроек (None = дефолт Windows)
            voice_name=str(self.cfg.get("voice", {}).get("tts_voice", "maya") or "maya"),
            on_fail=lambda reason: self.voice_error.emit(str(reason)),
            on_notice=lambda note: self.voice_error.emit(str(note)),
            output_device=self.cfg.get("ui", {}).get("audio_output_device"),
            # v0.30.0 «Голос и уши из интерфейса»: событие «рот заговорил»
            # → ядро глушит будилку (анти-эхо); «рот закончил» → ядро
            # открывает уши без имени на followup_s (как у Алисы).
            on_start=self._speaker_started,
            on_idle=self._speaker_idle,
            on_emotion=self._speaker_emotion)
        self._listener = None
        self._voice_setup_busy = False
        # v0.20.0: движок речи собирается сразу в фоне (рот для озвучки
        # ответов/напоминаний, уши для «Говорить»); докачка Blue TTS и
        # ушей GigaAM идёт в том же фоне — панель не ждёт ни секунды
        threading.Thread(target=lambda: ve.ENGINE.build(self.cfg),
                         daemon=True, name="noah-engine-build").start()
        self._dl_last = 0.0        # троттлинг прогресс-событий загрузок
        self.voice_text.connect(self._voice_final)
        self.voice_partial.connect(self._voice_partial_gui)
        self.voice_error.connect(self._voice_error_gui)
        self.dl_event.connect(self._dl_event_gui)
        # v0.13.1: фоновые перечитки применяются только в GUI-потоке
        self.audio_devices_ready.connect(self._apply_audio_devices)
        self.hw_status_ready.connect(self._apply_hw_status)
        self.engine_setup_ready.connect(self._on_engine_setup_ready)
        self.voice_mouth_busy.connect(self._on_mouth_busy)
        self.dictation_ready.connect(self._on_dictation_ready)
        self.dictation_error.connect(self._on_dictation_error)
        self.voice_avatar_emotion.connect(self._on_avatar_emotion_gui)
        self.avatar_install_done.connect(self._avatar_install_done_ui)
        self.autoprovision_done.connect(self._on_autoprovision_done)
        self.raise_requested.connect(self._raise_panel)
        self._ipc_raise = None
        try:
            self._ipc_raise = ipcmod.IpcRaiseServer(on_raise=self.raise_requested.emit)
            self._ipc_raise.start()
        except Exception:
            self._ipc_raise = None
        self._audio_enum_started = False        # перечисление — ровно один раз

        self.bridge = BusBridge()
        self.bridge.got.connect(self._on_bus)
        self.bus = BusClient(f"ws://127.0.0.1:{port}", origin="ui",
                             on_message=self.bridge.got.emit)
        self.bus.start()

        self.avatar: Avatar | None = None
        self.island = None
        self._dictation_mgr = None
        self._translator_popup = None
        self._quick_palette = None
        self._home_widgets_cache: dict = {}
        self._home_widgets_mode = "tasks"
        self._proactive_current_event: dict | None = None
        self._mood_snapshot: dict = {}
        self._really_quit = False
        self._t0 = time.time()
        self._sessions: dict[str, dict] = {}
        self._current_session = ""
        self._actions_cache: list[dict] = []
        self._reminders_cache: list[dict] = []
        self._log_tail: list[str] = []
        self._screen_changes_hour = 0
        # v0.8.0: стриминг ответа и плавающий баннер уведомлений
        self._bubbles: list[str] = []        # html-пузыри текущего диалога
        self._chat_records: list[dict] = []  # структурированные записи для перерисовки trace/cards
        self._expanded_traces: set[str] = set()
        self._stream_text: str | None = None # печатаемый сейчас ответ
        self._await_stream = False           # ждём ли стриминг после отправки
        self._voice_stream_active = False    # потоковая озвучка по предложениям
        self._voice_stream_pos = 0           # сколько символов уже отдано в рот
        self._voice_stream_spoken = False    # ушла ли в рот хотя бы одна фраза
        self._flush_pending = False          # throttle-флаг _flush_chat_now
        self._banner: QFrame | None = None
        self._i18n_bindings: list[tuple[object, str, str]] = []
        self._sec_leftover_paths: list[str] = []
        self._sec_leftover_items: list[dict] = []
        self._last_artifact_path = ""
        self._help_controller = None
        self._review_viewer = None
        self._archmap_svg_path = ""
        self._appgen_last_url = ""
        self._appgen_last_entry = ""
        self._appgen_last_dir = ""
        self._regen_answers: list[str] = []
        self._regen_variant_num = 1
        self._seen_chat_rids: list[str] = []
        self._mp_script_path = ""
        self._auto_office_url = ""
        # Фаза 5 «Профили»: кто сейчас за компьютером
        self._profile_v = str(self.cfg.get("profiles", {}).get("active") or "default")
        self._profiles_known = [str(k) for k in
                                (self.cfg.get("profiles", {}).get("known") or ["default"])]
        self._profile_asked = False
        # v0.9.0 «Личный Ной»: личные кэши, анкета, сайдбар
        self._prefs_cache: list[dict] = []
        self._contacts_cache: list[dict] = []
        self._skills_cache: list[dict] = []
        self._system_skills_cache: list[dict] = []
        self._projects_cache: list[dict] = []
        self._files_cache: list[dict] = []
        self._files_status: dict = {}
        self._wizard_shown = False
        # v0.30.1 «Бар загрузки»: стартовый подъём данных — полоса видна,
        # пока панель ждет первых ответов ядра (stats/sessions/actions/
        # reminders). Раньше полоса показывалась ТОЛЬКО при первой
        # загрузке голосовой модели — с готовыми файлами Ной стартовал
        # мгновенно и бар вообще не показывался (жалоба #4).
        self._boot_pending = 0
        self._boot_done = False
        self._pending_attachments: list[dict] = []
        self._sidebar_collapsed = False
        self._sidebar_user_choice = False    # пользователь сам выбрал режим
        # v0.9.1: запасной ресайз мышью (края/углы) и свет у курсора
        self._resize_edges = ""
        self._resize_geo = None
        self._resize_start = QPoint(0, 0)
        self._sessions_refresh = QTimer(self)
        self._sessions_refresh.setSingleShot(True)
        self._sessions_refresh.setInterval(900)
        self._sessions_refresh.timeout.connect(
            lambda: self.bus.send({"type": "memory.sessions"}))

        self._build_ui()
        self._build_tray()
        self._build_banner()

        # событийный сбор истории буфера обмена (без опроса — только сигналы Qt)
        # Debounce 120 мс снимает гонку Win32 OpenClipboard («qt.qpa.mime: Retrying to obtain clipboard.»)
        self._clip_last = ""
        self._clip_debounce = QTimer(self)
        self._clip_debounce.setSingleShot(True)
        self._clip_debounce.setInterval(120)
        self._clip_debounce.timeout.connect(self._flush_clip_event)
        self._clip = None
        try:
            self._clip = QApplication.clipboard()
            self._clip.dataChanged.connect(self._on_clip)
        except Exception:
            self._clip = None

        # живые показатели — только пока открыт Командный центр (экономно)
        self._home_timer = QTimer(self)
        self._home_timer.setInterval(4000)
        self._home_timer.timeout.connect(self._refresh_home)
        self._home_timer.start()
        # v0.30.2 «Датчики точнее»: cpu_percent(interval=None) считает
        # дельту с момента последнего вызова. При опросе раз в 4 с
        # окно слишком длинное — сглаживает пики, датчик показывает
        # меньше, чем в диспетчере задач. Отдельный таймер в 500 мс
        # keeps delta window short — значение обновляется чаще и точнее.
        self._cpu_last = 0.0
        self._sensor_disk_seq = 0
        self._sensor_timer = QTimer(self)
        self._sensor_timer.setInterval(1500)
        self._sensor_timer.timeout.connect(self._sensor_tick)
        self._sensor_timer.start()

        # v0.9.1: тихая синхронизация напоминаний раз в 30 секунд, пока открыт
        # их раздел — что бы ни случилось с шиной, раздел сам восстанавливается
        self._rem_sync_timer = QTimer(self)
        self._rem_sync_timer.setInterval(30000)
        self._rem_sync_timer.timeout.connect(self._reminders_soft_sync)
        self._rem_sync_timer.start()

        if self.cfg.get("ui", {}).get("show_avatar", True):
            self._show_avatar(True)
        if self.cfg.get("ui", {}).get("island_enabled", True):
            self._show_island(True)

        self._island_media_timer = QTimer(self)
        self._island_media_timer.setInterval(12000)
        self._island_media_timer.timeout.connect(self._island_media_tick)
        self._island_media_timer.start()

        QShortcut(QKeySequence("Ctrl+K"), self).activated.connect(
            self._focus_search)
        QShortcut(QKeySequence("Ctrl+1"), self).activated.connect(
            lambda: self._switch_page(self.PAGE_HOME))
        QShortcut(QKeySequence("Ctrl+2"), self).activated.connect(
            lambda: self._switch_page(self.PAGE_CHAT))
        QShortcut(QKeySequence("Ctrl+3"), self).activated.connect(
            lambda: self._switch_page(self.PAGE_FILES))
        QShortcut(QKeySequence("Ctrl+,"), self).activated.connect(
            lambda: self._switch_page(self.PAGE_SETTINGS))
        QShortcut(QKeySequence("Ctrl+Shift+M"), self).activated.connect(
            self._speak_clicked)
        QShortcut(QKeySequence("Ctrl+Shift+D"), self).activated.connect(
            lambda: self._dictate_clicked("active_window"))
        QShortcut(QKeySequence("Ctrl+Shift+T"), self).activated.connect(
            lambda: self._translate_screen_clicked(getattr(self, "_ui_lang", "ru")))
        QShortcut(QKeySequence("Ctrl+Shift+Space"), self).activated.connect(
            self._open_quick_palette)
        QShortcut(QKeySequence("Alt+Space"), self).activated.connect(
            self._open_quick_palette)
        QShortcut(QKeySequence("Ctrl+/"), self).activated.connect(
            self._open_shortcut_cheatsheet)
        QShortcut(QKeySequence("Ctrl+Shift+/"), self).activated.connect(
            self._toggle_help_mode)
        QShortcut(QKeySequence("Ctrl+Shift+V"), self).activated.connect(
            lambda: self._open_review_viewer())
        # v0.30.1: стартовый бар загрузки — показываем, пока поднимаются
        # данные ядра. Четыре этапа: stats → sessions → actions → reminders.
        # Решётка таймера: если ядро не ответило за 15 с — закрываем бар
        # честно (с ошибкой), чтобы не висеть вечно на «загрузке».
        self._boot_pending = 4
        self._dl_emit("start", title="Ной запускается", p=0.0,
                      note="Подключаюсь к ядру и поднимаю данные…")
        self._boot_timer = QTimer(self)
        self._boot_timer.setSingleShot(True)
        self._boot_timer.setInterval(15000)
        self._boot_timer.timeout.connect(self._boot_force_done)
        self._boot_timer.start()
        QTimer.singleShot(400, lambda: self.bus.send({"type": "stats.get"}))
        QTimer.singleShot(700, lambda: self.bus.send({"type": "memory.sessions"}))
        QTimer.singleShot(900, lambda: self.bus.send({"type": "actions.list"}))
        QTimer.singleShot(1100, lambda: self.bus.send({"type": "reminders.list"}))
        QTimer.singleShot(1200, lambda: self.bus.send({"type": "persona.list"}))
        QTimer.singleShot(1350, lambda: self.bus.send({"type": "home.action", "action": "snapshot"}))
        QTimer.singleShot(1500, lambda: self.bus.send({"type": "companion_life.action", "action": "status"}))
        # v0.17.0: начальное состояние кнопки «Уши» — из config (ядро пришлёт
        # точное состояние voice.wake_state, если шина уже живая)
        self._set_ears_state(bool(self.cfg.get("voice", {}).get("wake_enabled", True)))
        try:
            self._apply_ui_language(i18nmod.get_language(self.cfg))
        except Exception:
            pass

    # ================================================== рамка: ресайз и путь
    def nativeEvent(self, eventType, message):  # noqa: N802
        """Windows: края окна тянутся мышью, шапка — за пустое место (HT-коды)."""
        if self._frameless and str(eventType) == "windows_generic_MSG":
            try:
                import ctypes  # noqa: F401  ФИКС: c_short звался без ctypes
                import ctypes.wintypes as wt
                msg = wt.MSG.from_address(int(message))
                if msg.message == 0x0084:  # WM_NCHITTEST
                    x = ctypes.c_short(msg.lParam & 0xFFFF).value
                    y = ctypes.c_short((msg.lParam >> 16) & 0xFFFF).value
                    pos = self.mapFromGlobal(QPoint(x, y))
                    code = _ht_code(pos, self.width(), self.height(), self.isMaximized())
                    if code:
                        return True, code
                    if pos.y() <= self.titlebar.height():
                        child = self.titlebar.childAt(self.titlebar.mapFrom(self, pos))
                        if child is None:
                            return True, 2  # HTCAPTION — тянуть окно
            except Exception:
                pass
        return super().nativeEvent(eventType, message)

    # ---------- v0.9.1: запасной ресайз мышью за края и углы ----------
    # Хозяин: «изменить его, потянув мышью за уголки или края интерфейса».
    # На Windows края тянет HT-путь выше. Этот фильтр — страховка: если
    # событие пришло как ОБЫЧНЫЙ щелчок (HT-путь не сработал), тянем сами.
    # Конфликта нет по построению: при работающем HT-пути до Qt они не доходят.
    _EDGE_CURSORS = {
        "l": Qt.SizeHorCursor, "r": Qt.SizeHorCursor,
        "t": Qt.SizeVerCursor, "b": Qt.SizeVerCursor,
        "lt": Qt.SizeFDiagCursor, "rb": Qt.SizeFDiagCursor,
        "tr": Qt.SizeBDiagCursor, "lb": Qt.SizeBDiagCursor,
    }


    def eventFilter(self, obj, ev) -> bool:  # noqa: N802
        if obj in (getattr(self, "chat_view", None), getattr(self, "input", None), getattr(self, "_chat_panel", None)):
            et = ev.type()
            if et in (QEvent.DragEnter, QEvent.DragMove):
                md = ev.mimeData() if hasattr(ev, "mimeData") else None
                if md is not None and md.hasUrls():
                    ev.acceptProposedAction()
                    return True
            elif et == QEvent.Drop:
                md = ev.mimeData() if hasattr(ev, "mimeData") else None
                if md is not None and md.hasUrls():
                    paths = [u.toLocalFile() for u in md.urls() if u.isLocalFile() and u.toLocalFile()]
                    if paths:
                        self._add_attachments(paths)
                    ev.acceptProposedAction()
                    return True
            elif et == QEvent.KeyPress and obj is getattr(self, "input", None):
                if (ev.modifiers() & Qt.ControlModifier) and ev.key() == Qt.Key_V:
                    try:
                        cb = QApplication.clipboard()
                        md = cb.mimeData() if cb is not None else None
                        if md is not None and md.hasImage() and not md.hasText():
                            img = cb.image()
                            if not img.isNull():
                                from noah.paths import app_data_dir
                                att_dir = app_data_dir() / "attachments"
                                att_dir.mkdir(parents=True, exist_ok=True)
                                fpath = att_dir / f"paste_{int(time.time() * 1000)}.png"
                                if img.save(str(fpath), "PNG"):
                                    self._add_attachments([str(fpath)])
                                    return True
                        if md is not None and md.hasUrls() and not md.hasText():
                            paths = [u.toLocalFile() for u in md.urls() if u.isLocalFile() and u.toLocalFile()]
                            if paths:
                                self._add_attachments(paths)
                                return True
                    except Exception:
                        pass
        if (self._frameless and not self.isMaximized()
                and obj in (self.centralWidget(), getattr(self, "titlebar", None))):
            t = ev.type()
            if t == QEvent.MouseMove:
                if self._resize_edges:
                    self._apply_resize(ev.globalPosition().toPoint())
                    return True
                e = _edge_flags(ev.position().toPoint(), obj.width(), obj.height())
                obj.setCursor(self._EDGE_CURSORS.get(e, Qt.ArrowCursor))
                return False
            if t == QEvent.MouseButtonPress and ev.button() == Qt.LeftButton:
                e = _edge_flags(ev.position().toPoint(), obj.width(), obj.height())
                if e:
                    self._resize_edges = e
                    self._resize_geo = self.geometry()
                    self._resize_start = ev.globalPosition().toPoint()
                    return True
            if t == QEvent.MouseButtonRelease and self._resize_edges:
                self._resize_edges = ""
                self._resize_geo = None
                obj.setCursor(Qt.ArrowCursor)
                return True
            if t == QEvent.Leave and not self._resize_edges:
                obj.setCursor(Qt.ArrowCursor)
                return False
        return super().eventFilter(obj, ev)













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


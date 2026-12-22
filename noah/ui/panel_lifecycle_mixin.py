"""Panel startup wiring and lifecycle initialization."""
from __future__ import annotations

import threading
import time

from PySide6.QtCore import Qt, QTimer, QPoint
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import QApplication, QFrame, QHBoxLayout, QVBoxLayout, QWidget, QSizeGrip

from noah import APP_NAME
from noah import config as cfgmod
from noah import i18n as i18nmod
from noah import ipc as ipcmod
from noah import voice as voicemod
from noah import voice_engine as ve
from noah.bus import BusClient
from noah.ui.avatar import Avatar
from noah.ui.theme import make_qss
from noah.ui.panel_components import Backdrop, CursorGlow, TitleBar, BusBridge
from noah.ui import tooltips as ui_tooltips


class _PanelLifecycleMixin:
    """Initialize panel services, state, widgets, timers, and startup requests."""

    def _initialize_panel(self, port: int):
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

        QShortcut(QKeySequence("Ctrl+H"), self).activated.connect(
            self._focus_aurora_history)
        QShortcut(QKeySequence("Ctrl+K"), self).activated.connect(
            self._focus_search)
        QShortcut(QKeySequence("Ctrl+Shift+K"), self).activated.connect(
            self._focus_aurora_tools)
        QShortcut(QKeySequence("Alt+T"), self).activated.connect(
            self._open_aurora_tools)
        QShortcut(QKeySequence("Ctrl+0"), self).activated.connect(
            self._focus_aurora_start)
        QShortcut(QKeySequence("Ctrl+1"), self).activated.connect(
            lambda: self._switch_page(self.PAGE_HOME))
        QShortcut(QKeySequence("Ctrl+2"), self).activated.connect(
            self._focus_aurora_chat)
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
        QTimer.singleShot(1600, self._restore_noah_public_api)
        QTimer.singleShot(1650, self._restore_managed_api)
        QTimer.singleShot(1750, self._refresh_models)
        # v0.17.0: начальное состояние кнопки «Уши» — из config (ядро пришлёт
        # точное состояние voice.wake_state, если шина уже живая)
        self._set_ears_state(bool(self.cfg.get("voice", {}).get("wake_enabled", True)))
        try:
            self._apply_ui_language(i18nmod.get_language(self.cfg))
        except Exception:
            pass

    def _build_ui(self) -> None:
        central = Backdrop()
        self._aurora_backdrop = central
        central.set_scene_strength(self.cfg.get("ui", {}).get("aurora_artwork", 100))
        central.set_ambient_motion(bool(self.cfg.get("ui", {}).get("aurora_motion", True)))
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
        sidebar = self._build_sidebar()
        body.addWidget(sidebar)
        sidebar.setVisible(self.cfg.get("ui", {}).get("classic_navigation") is True)
        right_shell = QWidget()
        rv_shell = QVBoxLayout(right_shell)
        rv_shell.setContentsMargins(0, 0, 0, 0)
        rv_shell.setSpacing(0)
        rv_shell.addWidget(self._build_aurora_section_path())
        rv_shell.addWidget(self._build_stack(), 1)
        rv_shell.addWidget(self._build_command_dock())
        self._command_dock.setVisible(self.cfg.get("ui", {}).get("auxiliary_controls") is True)
        # Keep the microphone wake setting visible even when the auxiliary dock is hidden.
        self._command_dock.layout().removeWidget(self._side_ears)
        primary_row = self.titlebar.primary_row
        primary_row.insertWidget(primary_row.indexOf(self.titlebar.status_pill), self._side_ears)
        rv_shell.addWidget(self._build_aurora_navigation(), 0, Qt.AlignHCenter)
        rv_shell.addSpacing(10)
        self._switch_page(self.PAGE_AURORA)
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


"""Panel controls feature mixin.

Methods operate on the shared Panel instance; public UI and bus contracts stay
owned by the facade while implementation is grouped by responsibility."""
from __future__ import annotations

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

from noah import APP_NAME, BASE_DIR, RESOURCE_DIR, __version__

from noah.ui.panel_helpers import (
    _EDGE_M, _edge_flags, _ht_code, greet_word, make_tray_icon, sphere_pixmap,
    FlowLayout, _qicon, _WheelGuard, _fit_combo_popup, _no_wheel,
    _LazyRequests, requests, STATE_LABELS, RISK_LABELS,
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

from PySide6.QtGui import (
    QFont, QIcon, QPixmap, QPainter, QColor, QRadialGradient, QShortcut,
    QKeySequence, QDesktopServices, QCursor, QPainterPath, QPen,
)

from PySide6.QtCore import (Qt, Signal, QObject, QTimer, QPoint, QEvent, QUrl,
                            QDir, QRect, QPointF, QRectF, QSize, QStandardPaths)

from noah.personal import PREF_CATEGORIES, WIZARD_STEPS

from noah import backup as backupmod

from noah import config as cfgmod

from noah import hardware as hwmod

from noah import i18n as i18nmod

from noah import journal

import re

import sys

import threading

import time

from noah import voice_engine as ve

from noah import voice as voicemod
import logging
log = logging.getLogger("noah.ui.panel")

class _PanelControlsMixin:
    """Implementation slice composed into :class:`noah.ui.panel.Panel`."""

    def _glow_follow_cursor(self) -> None:
        g = self.glow
        if g is None or not self.isVisible() or not self.isActiveWindow():
            return
        gp = QCursor.pos()
        lp = self.mapFromGlobal(gp)
        if not self.rect().contains(lp):
            return
        g.retarget(gp)

    def _reminders_soft_sync(self) -> None:
        """v0.9.1: пока открыт раздел «Напоминания» — тихо сверяем список."""
        if (getattr(self, "stack", None) is not None
                and self.stack.currentIndex() == self.PAGE_REMIND):
            self.bus.send({"type": "reminders.list"})
            self.bus.send({"type": "notifications.list"})

    def _build_sidebar(self) -> QWidget:
        bar = QFrame()
        bar.setObjectName("sidebar")
        self._sidebar_widget = bar
        self._sidebar_width_full = 252
        self._sidebar_width_mini = 68
        bar.setFixedWidth(self._sidebar_width_full)
        v = QVBoxLayout(bar)
        v.setContentsMargins(12, 14, 12, 12)
        v.setSpacing(6)

        head = QHBoxLayout()
        logo = QLabel()
        logo.setPixmap(sphere_pixmap(34))
        self._side_logo = logo
        head.addWidget(logo)
        cols = QVBoxLayout()
        cols.setSpacing(0)
        t = QLabel(APP_NAME.upper())
        t.setObjectName("brand")
        self._side_brand = t
        sub = QLabel(f"v{__version__}")
        sub.setObjectName("brandSub")
        self._side_sub = sub
        cols.addWidget(t)
        cols.addWidget(sub)
        head.addLayout(cols)
        v.addLayout(head)
        v.addSpacing(4)

        self.nav_buttons: list[QPushButton] = []
        nav_scroll = QScrollArea()
        self._nav_scroll = nav_scroll
        nav_scroll.setObjectName("navScroll")
        nav_scroll.setWidgetResizable(True)
        nav_scroll.setFrameShape(QFrame.NoFrame)
        nav_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        nav_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        nav_scroll.setMinimumHeight(96)
        nav_content = QWidget()
        nv = QVBoxLayout(nav_content)
        nv.setContentsMargins(0, 0, 0, 0)
        nv.setSpacing(4)
        # Полный каталог 22 подстраниц (контракт для поиска и тестов)
        _ALL_GROUPS_SPEC = (
            ("НОЙ", ((0, "home", "Командный центр"), (1, "chat", "Диалог"))),
            ("ЛИЧНОЕ", ((7, "users", "Пользователи"), (20, "sparkle", "Персонаж"),
                        (3, "memory", "Память"), (8, "contact", "Контакты"))),
            ("ИНСТРУМЕНТЫ", ((2, "clock", "Напоминания"), (9, "puzzle", "Навыки"),
                             (10, "folder", "Проекты"), (11, "folder", "Проводник"),
                             (4, "zap", "Действия"))),
            ("СТУДИЯ И PRO", ((13, "image", "Студия"), (14, "code", "Приложения"),
                              (15, "globe", "Архитектура"), (16, "shield", "Безопасность"),
                              (17, "play", "Авто и Офис"), (18, "search", "Поиск и Агенты"),
                              (19, "sparkle", "Разум PRO"))),
            ("СИСТЕМА", ((6, "journal", "Журнал"), (5, "settings", "Настройки"),
                          (12, "brain", "Разум"), (21, "lifebuoy", "Поддержка"))),
        )
        # Понятные 8 хабов в боковом рельсе + подвкладки сверху справа
        self._hub_subpages: dict[int, list[tuple[int, str, str]]] = {
            0: [(0, "home", "Командный центр")],
            1: [(1, "chat", "Диалог")],
            2: [(2, "clock", "Напоминания"), (3, "memory", "Память"),
                (8, "contact", "Контакты"), (7, "users", "Пользователи")],
            20: [(20, "sparkle", "Персонаж"), (13, "image", "Студия"),
                 (14, "code", "Приложения")],
            9: [(9, "puzzle", "Навыки"), (4, "zap", "Действия"),
                (17, "play", "Авто и Офис"), (18, "search", "Поиск и Агенты"),
                (10, "folder", "Проекты"), (11, "folder", "Проводник")],
            12: [(12, "brain", "Разум"), (19, "sparkle", "Разум PRO"),
                 (16, "shield", "Безопасность"), (15, "globe", "Архитектура")],
            5: [(5, "settings", "Настройки")],
            6: [(6, "journal", "Журнал"), (21, "lifebuoy", "Поддержка")],
        }
        self._page_to_hub: dict[int, int] = {}
        for _hid, _subs in self._hub_subpages.items():
            for _pid, _pic, _plbl in _subs:
                self._page_to_hub[_pid] = _hid

        groups = (
            ("НОЙ", ((0, "home", "Командный центр"), (1, "chat", "Диалог"),
                     (2, "clock", "Память и Дела"))),
            ("ТВОРЧЕСТВО И ИНСТРУМЕНТЫ", ((20, "sparkle", "Персонаж и Студия"),
                                         (9, "puzzle", "Инструменты"),
                                         (12, "brain", "Разум и Щит"))),
            ("СИСТЕМА", ((5, "settings", "Настройки"), (6, "journal", "Система"))),
        )
        self._all_groups_spec = _ALL_GROUPS_SPEC
        self._nav_group_labels: list[QLabel] = []
        for group, items in groups:
            cap = QLabel(group)
            cap.setObjectName("navGroup")
            nv.addWidget(cap)
            self._nav_group_labels.append(cap)
            for idx, icon, name in items:
                b = QPushButton(name)
                b.setObjectName("nav")
                b.setCheckable(True)
                b.setChecked(idx == 0)
                b.setProperty("page", idx)
                b.setProperty("icon", icon)
                b.setProperty("label", name)
                b.setProperty("hub_label", name)
                b.setCursor(Qt.PointingHandCursor)
                b.setToolTip(name)
                _ic = _qicon(icon)
                if _ic is not None:
                    b.setIcon(_ic)
                    b.setIconSize(QSize(20, 20))
                b.clicked.connect(lambda _=False, i=idx: self._switch_page(i))
                nv.addWidget(b)
                self.nav_buttons.append(b)
        nv.addStretch(1)
        nav_scroll.setWidget(nav_content)
        v.addWidget(nav_scroll, 1)

        # Компактный переключатель профиля и кнопка сворачивания внизу левого рельса
        self.profile_btn = QPushButton(f"Профиль: {self._profile_v}")
        self.profile_btn.setObjectName("ghost")
        _prof_ic = _qicon("users")
        if _prof_ic is not None:
            self.profile_btn.setIcon(_prof_ic)
            self.profile_btn.setIconSize(QSize(16, 16))
        self.profile_btn.setCursor(Qt.PointingHandCursor)
        self.profile_btn.setToolTip("Кто сейчас за компьютером. У каждого профиля свои "
                                    "диалоги, память и напоминания. Переключение также "
                                    "работает фразой «я Имя» в диалоге.\n"
                                    "Создавать/редактировать/удалять — раздел «Пользователи».")
        self.profile_btn.clicked.connect(self._profile_menu)
        v.addWidget(self.profile_btn)

        collapse = QPushButton("◂")
        collapse.setObjectName("miniGhost")
        collapse.setCursor(Qt.PointingHandCursor)
        collapse.setFixedHeight(28)
        collapse.setToolTip("Свернуть меню (узкий режим) — кнопки останутся иконками")
        collapse.clicked.connect(self._toggle_sidebar)
        self._side_collapse_btn = collapse
        v.addWidget(collapse)

        # «огонёк» — мягкая пульсация (1 раз в 1,2 с, почти не тратит CPU)
        self._glow_timer = QTimer(self)
        self._glow_timer.setInterval(1200)
        self._glow_timer.timeout.connect(self._pulse_glow)
        self._glow_on = False
        self._glow_timer.start()
        return bar

    def _build_command_dock(self) -> QWidget:
        """Нижний стеклянный Command Dock: живая телеметрия ядра + быстрые голосовые/экранные команды."""
        dock = QFrame()
        dock.setObjectName("commandDock")
        self._command_dock = dock
        lay = FlowLayout(dock, margin=8, spacing=8)

        # Левый телеметрический блок (живая связь / зрение / мозг)
        status_wrap = QWidget()
        sh = QHBoxLayout(status_wrap)
        sh.setContentsMargins(6, 2, 6, 2)
        sh.setSpacing(6)
        self.glow_dot = QLabel("●")
        self.glow_dot.setObjectName("glowDot")
        self.glow_dot.setFixedWidth(12)
        sh.addWidget(self.glow_dot)
        self.status_label = QLabel("Подключение…")
        self.status_label.setObjectName("dockPill")
        sh.addWidget(self.status_label)
        self.vision_label = QLabel("зрение: …")
        self.vision_label.setObjectName("dockPill")
        sh.addWidget(self.vision_label)
        self.brain_label = QLabel("мозг: …")
        self.brain_label.setObjectName("dockPill")
        sh.addWidget(self.brain_label)
        self._side_small_labels = [self.status_label, self.vision_label, self.brain_label]
        lay.addWidget(status_wrap)

        # Быстрые команды дока (всегда на виду внизу, даже если левое меню свёрнуто)
        speak = QPushButton("Говорить")
        speak.setObjectName("dockBtn")
        _ic_mic = _qicon("mic")
        if _ic_mic is not None:
            speak.setIcon(_ic_mic)
            speak.setIconSize(QSize(15, 15))
        speak.setCursor(Qt.PointingHandCursor)
        speak.setToolTip("Нажмите и скажите фразу — она уйдёт в диалог. "
                         "«Закрой это напоминание» тоже работает. "
                         "Включается галочкой «Голосовой ввод» в Настройках.")
        speak.clicked.connect(self._speak_clicked)
        self._side_speak = speak
        lay.addWidget(speak)

        ears = QPushButton("Уши: вкл")
        ears.setObjectName("dockBtn")
        _ic_vol = _qicon("volume")
        if _ic_vol is not None:
            ears.setIcon(_ic_vol)
            ears.setIconSize(QSize(15, 15))
        ears.setCursor(Qt.PointingHandCursor)
        ears.setToolTip("Будилка «Ной»: Ной постоянно слушает микрофон и реагирует "
                        "на своё имя.\nСказали «Ной» — уши открыты, дальше говорите "
                        "команду; пауза до 5 секунд — он подождёт.\nКоманда появит"
                        "ся в диалоге, ответ прозвучит голосом. Всё локально.")
        ears.clicked.connect(self._ears_clicked)
        self._side_ears = ears
        lay.addWidget(ears)

        dictate = QPushButton("Диктовка")
        dictate.setObjectName("dockBtn")
        _ic_dic = _qicon("journal")
        if _ic_dic is not None:
            dictate.setIcon(_ic_dic)
            dictate.setIconSize(QSize(15, 15))
        dictate.setCursor(Qt.PointingHandCursor)
        dictate.setToolTip("Голосовой ввод (Ctrl+Shift+D): нажал → продиктовал → нажал снова, и текст вставится в активное окно.")
        dictate.clicked.connect(lambda: self._dictate_clicked("active_window"))
        self._side_dictate = dictate
        self._reg_i18n(dictate, "dock.dictate", "text")
        lay.addWidget(dictate)

        tr_scr = QPushButton("Перевод")
        tr_scr.setObjectName("dockBtn")
        _ic_tr = _qicon("globe")
        if _ic_tr is not None:
            tr_scr.setIcon(_ic_tr)
            tr_scr.setIconSize(QSize(15, 15))
        tr_scr.setCursor(Qt.PointingHandCursor)
        tr_scr.setToolTip("Снять экран, распознать текст (OCR) и перевести на язык интерфейса (Ctrl+Shift+T).")
        tr_scr.clicked.connect(lambda: self._translate_screen_clicked(getattr(self, "_ui_lang", "ru")))
        self._side_translate = tr_scr
        self._reg_i18n(tr_scr, "dock.translate", "text")
        lay.addWidget(tr_scr)

        pal_btn = QPushButton("Палитра")
        pal_btn.setObjectName("dockBtn")
        _ic_pal = _qicon("zap")
        if _ic_pal is not None:
            pal_btn.setIcon(_ic_pal)
            pal_btn.setIconSize(QSize(15, 15))
        pal_btn.setCursor(Qt.PointingHandCursor)
        pal_btn.setToolTip("Быстрая палитра команд Ноя (Ctrl+Shift+Space / Alt+Space).")
        pal_btn.clicked.connect(self._open_quick_palette)
        self._side_palette = pal_btn
        self._reg_i18n(pal_btn, "dock.palette", "text")
        lay.addWidget(pal_btn)
        return dock

    def _pulse_glow(self) -> None:
        """Огонёк: точка и рамка логотипа мягко «дышат»."""
        self._glow_on = not self._glow_on
        if getattr(self, "glow_dot", None) is not None:
            self.glow_dot.setStyleSheet(
                f"color:{ACCENT_LIGHT if self._glow_on else '#34d399'}; font-size:12px;")
        if getattr(self, "_side_logo", None) is not None:
            eff = self._side_logo.graphicsEffect()
            if eff is None:
                from PySide6.QtWidgets import QGraphicsDropShadowEffect
                eff = QGraphicsDropShadowEffect(self)
                eff.setBlurRadius(18)
                eff.setColor(QColor(ACCENT))
                self._side_logo.setGraphicsEffect(eff)
            try:
                eff.setBlurRadius(18 if self._glow_on else 6)
            except Exception:
                pass

    def _toggle_sidebar(self) -> None:
        self._sidebar_user_choice = True
        self._set_sidebar_collapsed(not self._sidebar_collapsed)

    def _set_sidebar_collapsed(self, collapsed: bool) -> None:
        self._sidebar_collapsed = collapsed
        bar = getattr(self, "_sidebar_widget", None)
        if bar is None:
            return
        bar.setFixedWidth(self._sidebar_width_mini if collapsed
                          else self._sidebar_width_full)
        for b in self.nav_buttons:
            label = str(b.property("label") or "")
            b.setText("" if collapsed else label)
            b.setToolTip(label if collapsed else "")
        nav_scroll = getattr(self, "_nav_scroll", None)
        if nav_scroll is not None:
            nav_scroll.setVerticalScrollBarPolicy(
                Qt.ScrollBarAlwaysOff if collapsed else Qt.ScrollBarAsNeeded)
        for lab in self._nav_group_labels:
            lab.setVisible(not collapsed)
        self._side_brand.setVisible(not collapsed)
        self._side_sub.setVisible(not collapsed)
        _lang_cur = getattr(self, "_ui_lang", "ru")
        _prof_tip = i18nmod.tr("btn.profile_prefix", _lang_cur, profile=self._profile_v)
        _uic = _qicon("users")
        if collapsed:
            self.profile_btn.setIcon(_uic if _uic is not None else QIcon())
            self.profile_btn.setText("" if _uic is not None else "👤")
            self.profile_btn.setToolTip(_prof_tip)
        else:
            self.profile_btn.setIcon(_uic if _uic is not None else QIcon())
            self.profile_btn.setIconSize(QSize(16, 16))
            self.profile_btn.setText(_prof_tip)
        self._side_collapse_btn.setText("▸" if collapsed else "◂")
        self._side_collapse_btn.setToolTip(
            i18nmod.tr("side.expand" if collapsed else "side.collapse", _lang_cur))
        if getattr(self, "_banner", None) is not None and self._banner.isVisible():
            self._banner.move(self._banner_x(self._banner.width()), self._banner_y())

    def _speak_clicked(self) -> None:
        """Кнопка «Говорить» — режим рации: нажал → сказал → само отправилось.

        Если голосовой ввод был выключен — автоматически включаем его в 1 клик,
        сохраняем настройку и сразу готовим локальные уши (GigaAM-v3 / faster-whisper).
        """
        if self._listener is not None and self._listener.listening:
            self._listener.stop()
            self._speak_state(False)
            return
        if self._voice_setup_busy:
            self._toast(APP_NAME, "Секунду — ещё готовлю голос…", 2500)
            return
        if not bool(self.cfg.get("ui", {}).get("voice_input", False)):
            try:
                self.cfg.setdefault("ui", {})["voice_input"] = True
                if hasattr(self, "cb_voice_in"):
                    self.cb_voice_in.blockSignals(True)
                    self.cb_voice_in.setChecked(True)
                    self.cb_voice_in.blockSignals(False)
                fresh = cfgmod.load()
                fresh.setdefault("ui", {})["voice_input"] = True
                cfgmod.save(fresh)
                self._toast(
                    APP_NAME,
                    i18nmod.tr("voice.enabled_auto", getattr(self, "_ui_lang", "ru")),
                    5000,
                )
            except Exception:
                pass
        self._voice_setup_busy = True
        self._side_speak.setText("…")
        threading.Thread(target=self._voice_setup, daemon=True,
                         name="noah-voice-setup").start()

    def _ears_clicked(self) -> None:
        """v0.17.0: кнопка «Уши» — включить/выключить будилку «Ной"."""
        enabled = not bool(self.cfg.get("voice", {}).get("wake_enabled", True))
        self.cfg.setdefault("voice", {})["wake_enabled"] = enabled
        self._set_ears_state(enabled)
        self.bus.send({"type": "voice.wake_toggle", "enabled": enabled})
        self._toast(APP_NAME,
                    "Уши включены: скажите «Ной» — и я слушаю."
                    if enabled else "Уши выключены — слушаю только по кнопке «Говорить».",
                    4000)

    def _set_ears_state(self, enabled: bool) -> None:
        btn = getattr(self, "_side_ears", None)
        if btn is not None:
            lang = getattr(self, "_ui_lang", "ru")
            txt = i18nmod.tr("btn.ears_on" if enabled else "btn.ears_off", lang)
            btn.setText(txt.replace("👂", "").strip())

    def _ensure_dictation_mgr(self):
        if getattr(self, "_dictation_mgr", None) is None:
            from noah.dictation import DictationManager
            self._dictation_mgr = DictationManager(
                on_result=lambda res: self.dictation_ready.emit(res),
                on_error=lambda err: self.dictation_error.emit(str(err)),
                input_device=self.cfg.get("ui", {}).get("audio_input_device"),
            )
        return self._dictation_mgr

    def _dictate_clicked(self, target: str = "active_window") -> None:
        """Переключить голосовой ввод текста (диктовка в активное окно или чат)."""
        mgr = self._ensure_dictation_mgr()
        if mgr.active:
            res = mgr.stop()
            if hasattr(self, "_side_dictate"):
                _ic_d = _qicon("journal")
                if _ic_d is not None:
                    self._side_dictate.setIcon(_ic_d)
                self._side_dictate.setText(i18nmod.tr("dock.dictate", getattr(self, "_ui_lang", "ru")))
            if hasattr(self, "dictate_chat_btn"):
                _ic_m = _qicon("mic")
                self.dictate_chat_btn.setIcon(_ic_m if _ic_m is not None else QIcon())
                self.dictate_chat_btn.setText("" if _ic_m is not None else "📝")
            if self.island is not None:
                try:
                    self.island.model.set_core_state("idle")
                    self.island.refresh_display()
                except Exception:
                    pass
            self._toast(APP_NAME, str(res.get("message") or "Распознаю диктовку…"), 3000)
            return

        def _prep_and_start() -> None:
            try:
                ve.ENGINE.build(self.cfg)
                st = mgr.start(target=target, input_device=self.cfg.get("ui", {}).get("audio_input_device"))
                if not st.get("ok"):
                    self.dictation_error.emit(str(st.get("error") or "Микрофон недоступен."))
            except Exception as exc:
                self.dictation_error.emit(f"Ошибка старта диктовки: {exc}")

        if hasattr(self, "_side_dictate"):
            _ic_s = _qicon("stop")
            if _ic_s is not None:
                self._side_dictate.setIcon(_ic_s)
            self._side_dictate.setText(i18nmod.tr("btn.stop", getattr(self, "_ui_lang", "ru")))
        if hasattr(self, "dictate_chat_btn"):
            _ic_s2 = _qicon("stop")
            self.dictate_chat_btn.setIcon(_ic_s2 if _ic_s2 is not None else QIcon())
            self.dictate_chat_btn.setText("" if _ic_s2 is not None else "⏹")
        if self.island is not None:
            try:
                _dict_txt = i18nmod.tr("status.listening", getattr(self, "_ui_lang", "ru"))
                self.island.model.set_core_state("listening", _dict_txt)
                self.island.refresh_display()
            except Exception:
                pass
        threading.Thread(target=_prep_and_start, daemon=True, name="noah-dictation-start").start()

    def _on_dictation_ready(self, res: dict) -> None:
        if hasattr(self, "_side_dictate"):
            _ic_d = _qicon("journal")
            if _ic_d is not None:
                self._side_dictate.setIcon(_ic_d)
            self._side_dictate.setText(i18nmod.tr("dock.dictate", getattr(self, "_ui_lang", "ru")))
        if hasattr(self, "dictate_chat_btn"):
            _ic_m = _qicon("mic")
            self.dictate_chat_btn.setIcon(_ic_m if _ic_m is not None else QIcon())
            self.dictate_chat_btn.setText("" if _ic_m is not None else "📝")
        if self.island is not None:
            try:
                self.island.model.set_core_state("idle")
                self.island.refresh_display()
            except Exception:
                pass
        txt = str((res or {}).get("text") or "").strip()
        if not txt:
            return
        if (res or {}).get("target") == "chat" and hasattr(self, "input"):
            cur = self.input.text().strip()
            self.input.setText(f"{cur} {txt}".strip() if cur else txt)
            self.input.setFocus()
            self._switch_page(self.PAGE_CHAT)
            return
        msg = str((res or {}).get("message") or "Текст продиктован.")
        self._toast(i18nmod.tr("dock.dictate", getattr(self, "_ui_lang", "ru")), f"{msg}\n{txt[:140]}", 5000)

    def _on_dictation_error(self, err: str) -> None:
        if hasattr(self, "_side_dictate"):
            _ic_d = _qicon("journal")
            if _ic_d is not None:
                self._side_dictate.setIcon(_ic_d)
            self._side_dictate.setText(i18nmod.tr("dock.dictate", getattr(self, "_ui_lang", "ru")))
        if hasattr(self, "dictate_chat_btn"):
            _ic_m = _qicon("mic")
            self.dictate_chat_btn.setIcon(_ic_m if _ic_m is not None else QIcon())
            self.dictate_chat_btn.setText("" if _ic_m is not None else "📝")
        if self.island is not None:
            try:
                self.island.model.set_core_state("idle")
                self.island.refresh_display()
            except Exception:
                pass
        if err:
            self._toast(i18nmod.tr("dock.dictate", getattr(self, "_ui_lang", "ru")), err, 5000)

    def _translate_screen_clicked(self, target_lang: str = "ru", choose_region: bool = False) -> None:
        """Снять экран (или выделенную область) без окна Ноя, распознать OCR и перевести."""
        lang = str(target_lang or "ru")

        def _dispatch_capture(region=None) -> None:
            was_vis = self.isVisible()
            pop = getattr(self, "_translator_popup", None)
            pop_vis = bool(pop is not None and pop.isVisible())
            if pop_vis:
                pop.hide()
            if was_vis:
                self.setWindowOpacity(0.0)
                QApplication.processEvents()

            def _do_grab() -> None:
                msg: dict = {
                    "type": "translator.action",
                    "action": "capture_translate",
                    "target_lang": lang,
                }
                if region:
                    msg["region"] = list(region)
                self.bus.send(msg)
                if was_vis:
                    QTimer.singleShot(450, lambda: self.setWindowOpacity(1.0))
                self._show_banner("Экранный переводчик", "Распознаю текст и перевожу…", 3500)

            QTimer.singleShot(140, _do_grab)

        if choose_region:
            pop = getattr(self, "_translator_popup", None)
            if pop is not None and pop.isVisible():
                pop.hide()
            try:
                from noah.screen_translator import select_screen_region_async

                def _on_reg(reg) -> None:
                    if reg is not None:
                        _dispatch_capture(reg)
                    elif pop is not None:
                        pop.show()

                self._snip_overlay = select_screen_region_async(_on_reg)
                return
            except Exception as exc:
                log.debug("region snip unavailable: %s", exc)
        _dispatch_capture(None)

    def _voice_setup(self) -> None:
        """Подготовка ушей в фоне: наш движок faster-whisper → старт слушания.

        v0.23.0: полоса загрузки и окно-баннер показываются ТОЛЬКО когда
        модель ушей реально не готова (первый запуск). Жалоба хозяина:
        «файлы уже загружены — повторно показывать окно смысла нет» —
        теперь при готовых ушах нажатие «Говорить» молча включает
        микрофон, без полосы «Готовлю уши…» каждый раз.
        """
        try:
            ve.ENGINE.build(self.cfg)
            if ve.ENGINE.ears is None:
                raise RuntimeError("движок ушей не собрался")
            # полоса — только для НАСТОЯЩЕЙ подготовки (модель не готова:
            # первый запуск или качается/загружается с диска)
            need_strip = not bool(ve.ENGINE.ears.ready)
            if need_strip:
                self._dl_emit("start", title="Уши Ной", p=0.0,
                              note="Готовлю уши (faster-whisper; в первый "
                                   "раз скачается модель — это один раз)…")
            self._listener = voicemod.Listener(
                on_text=self.voice_text.emit,
                on_partial=self.voice_partial.emit,
                on_error=lambda e: self.voice_error.emit(str(e)),
                # v0.30.0: ИМЯ устройства — главный ключ (индексы PortAudio
                # переезжают); индекс как запасной.
                input_device=(self._selected_input_device_name()
                              or self._selected_input_device())
                if hasattr(self, "cmb_audio_in") else
                self.cfg.get("ui", {}).get("audio_input_device_name")
                or self.cfg.get("ui", {}).get("audio_input_device"))
            self._listener.start()
            if need_strip:
                self._dl_emit("done", note="Уши готовы — можно говорить.")
            QTimer.singleShot(0, lambda: self._speak_state(True))
        except Exception as e:
            self._dl_emit("error", note=f"Голосовой ввод не запустился: {e}")
            log.warning("Голосовой ввод не запустился: %s", e)
            self.voice_error.emit(str(e))
            QTimer.singleShot(0, lambda: self._speak_state(False))
        finally:
            self._voice_setup_busy = False

    def _voice_final(self, text: str) -> None:
        """Финальная фраза (пришла сигналом из аудио-потока)."""
        text = (text or "").strip()
        # режим рации: одна фраза за нажатие — микрофон глохнет сам
        if self._listener is not None and self._listener.listening:
            self._listener.stop()
        self._speak_state(False)
        if not text:
            return
        self.input.setText(text)
        # v0.30.0: канал «voice» — ответ на голосовой вопрос озвучивается
        self._send(channel="voice")

    def _voice_partial_gui(self, text: str) -> None:
        self.input.setPlaceholderText(f"🎤 {text}")

    def _voice_error_gui(self, text: str) -> None:
        # v0.9.17: голосовые ошибки/замечания — в чёрный ящик и авто-поддержку
        msg_s = str(text or "")[:300]
        low = msg_s.lower()
        is_err = any(k in low for k in (
            "ошиб", "сбой", "не удал", "fail", "error", "exception",
            "отсутств", "не найден", "not found", "timeout", "нет микрофон",
        ))
        try:
            if is_err:
                journal.error("голос", "ошибка голосовой подсистемы", msg_s)
            else:
                journal.log("панель", "голос: " + msg_s[:200])
        except Exception:
            pass
        self._speak_state(False)
        self._toast(APP_NAME, f"Голос: {text}", 6000)

    def _build_dl_strip(self) -> QFrame:
        """Полоса загрузки под шапкой: заголовок + полоска + счётчик МБ."""
        fr = QFrame()
        fr.setObjectName("dlStrip")
        fr.setStyleSheet(
            "QFrame#dlStrip { background: rgba(6,182,212,0.14); "
            "border-bottom: 1px solid rgba(56,189,248,0.32); }")
        h = QHBoxLayout(fr)
        h.setContentsMargins(16, 7, 16, 7)
        h.setSpacing(10)
        self.dl_icon = QLabel("⬇")
        self.dl_icon.setStyleSheet(
            "font-size: 15px; background: transparent; border: none;")
        self.dl_title = QLabel("Загрузка…")
        self.dl_title.setStyleSheet(
            f"font-weight: 600; color: {TEXT1}; background: transparent; "
            "border: none;")
        self.dl_bar = QProgressBar()
        self.dl_bar.setRange(0, 100)
        self.dl_bar.setValue(0)
        self.dl_bar.setTextVisible(False)
        self.dl_bar.setFixedHeight(10)
        self.dl_note = QLabel("")
        self.dl_note.setStyleSheet(
            f"color: {TEXT2}; background: transparent; border: none;")
        h.addWidget(self.dl_icon)
        h.addWidget(self.dl_title)
        h.addWidget(self.dl_bar, 1)
        h.addWidget(self.dl_note)
        fr.hide()
        self.dl_strip = fr
        self._dl_hide_timer = QTimer(self)
        self._dl_hide_timer.setSingleShot(True)
        self._dl_hide_timer.timeout.connect(fr.hide)
        return fr

    def _dl_emit(self, kind: str, title: str = "", p=None,
                 note: str = "") -> None:
        """Единая точка «сообщить о загрузке» — из любого потока.

        kind: start | progress | done | error; p — доля 0..1 (None/−1 —
        «сколько займёт неизвестно», полоска становится «занятой»).
        Прогресс троттлится (0,25 с), чтобы не забить очередь событий.
        """
        try:
            if kind == "progress":
                now = time.monotonic()
                if now - self._dl_last < 0.25:
                    return
                self._dl_last = now
            # kind == "log" не троттлится: это редкие честные строки установщика
            # (причины ошибок!), гасить их как «шторм прогресса» нельзя
            if kind == "error":
                # v0.9.17: любая ошибка загрузки — в чёрный ящик (кроме тех,
                # что уже записал dlman/studio — тут дубликаты не страшны:
                # журнал важнее чистоты)
                journal.error("панель", "ошибка загрузки", str(note)[:200])
            self.dl_event.emit({"kind": str(kind), "title": str(title),
                                "p": p, "note": str(note)})
        except Exception:
            pass

    def _dl_event_gui(self, ev: dict) -> None:
        """Показ загрузки: полоска + баннер + честная история в чате.

        v0.9.18: появился kind="log" — строки установщика (pip: Collecting…
        / Причина: … / Проверки пройдены) теперь попадают И В ЧАТ, а не
        только в одну строку полосы. Отчёт хозяина: «причина не вышла
        в диалоге» — причина писалась только в полосу и затиралась
        следующей строкой; чат её не видел никогда."""
        kind = str(ev.get("kind", ""))
        title = str(ev.get("title", ""))
        note = str(ev.get("note", ""))
        p = ev.get("p")
        strip = getattr(self, "dl_strip", None)
        if strip is None:
            return
        if kind == "start":
            if title:
                self.dl_title.setText(title)
            self.dl_icon.setText("⬇")
            self.dl_bar.setRange(0, 100)
            self.dl_bar.setValue(0)
            self.dl_note.setText(note)
            strip.show()
            self._dl_hide_timer.stop()
            if note:
                self._append_bubble("noah", f"⬇ {note}")
            if title != "Ной запускается":
                self._show_banner("Ной — загрузка", note or title, 7000)
        elif kind == "progress":
            try:
                pv = float(p)
            except (TypeError, ValueError):
                pv = -1.0
            if pv < 0:
                self.dl_bar.setRange(0, 0)      # размер неизвестен — «занята»
            else:
                self.dl_bar.setRange(0, 100)
                self.dl_bar.setValue(max(0, min(100, int(pv * 100))))
            if note:
                self.dl_note.setText(note)
        elif kind == "log":
            # v0.9.18: строка установщика — в полосу И В ЧАТ (без троттлинга).
            # Так «Причина: …» и «Полный журнал: …» видны в диалоге даже
            # если полоса уже закрыта, и история остаётся в чате.
            if note:
                self.dl_note.setText(note)
                self._append_bubble("noah", "🛠 " + note)
        elif kind == "done":
            self.dl_icon.setText("✔")
            self.dl_bar.setRange(0, 100)
            self.dl_bar.setValue(100)
            if title:
                self.dl_title.setText(title)
            elif self.dl_title.text() == "Ной запускается":
                self.dl_title.setText("Ной готов")
            if note:
                self.dl_note.setText(note)
                self._append_bubble("noah", f"✔ {note}")
            if getattr(self, "_banner", None) is not None and self._banner_title.text() == "Ной — загрузка":
                self._banner.hide()
            self._dl_hide_timer.start(2200 if self.dl_title.text() == "Ной готов" else 6000)
        elif kind == "error":
            self.dl_icon.setText("✖")
            if note:
                self.dl_note.setText(note)
                self._append_bubble("noah", f"✖ {note}")
            if getattr(self, "_banner", None) is not None and self._banner_title.text() == "Ной — загрузка":
                self._banner.hide()
            self._dl_hide_timer.start(12000)

    def _fill_voice_combo(self) -> None:
        """Голоса рта Ной — Blue TTS v3 (v0.36.4: движок один).

        Kokoro удалён из проекта полностью, поэтому список голосов больше
        не зависит от «движка»: всегда 15 голосов Blue TTS v3. Старый
        голос Kokoro в config.json (sveta/dima/…) просто не находится в
        списке — панель честно встаёт на голос по умолчанию.
        """
        voices = getattr(ve, "BLUE_VOICES", {})
        default = str(getattr(ve, "DEFAULT_BLUE_VOICE", "maya") or "maya")
        self._voice_ids = []
        self.cmb_voice.blockSignals(True)
        self.cmb_voice.clear()
        for vid, info in voices.items():
            self.cmb_voice.addItem(info["label"])
            self._voice_ids.append(vid)
        saved = str(self.cfg.get("voice", {}).get("tts_voice", default)
                    or default).strip().lower()
        if saved in self._voice_ids:
            self.cmb_voice.setCurrentIndex(self._voice_ids.index(saved))
        self.cmb_voice.blockSignals(False)
        try:
            self.cmb_voice.currentIndexChanged.connect(self._voice_changed)
        except Exception:
            pass

    def _voice_changed(self, idx: int) -> None:
        """Смена голоса: сохраняем, применяем к следующим фразам и
        ПРЕДЗАГРУЗКА голосового model для нового голоса.

        v0.30.1 «Голос 部分 работает» (#5): раньше ensure_async() качал
        ТОЛЬКО стартовый голос (dmitri). При переключении на irina/ruslan/
        denis первая фраза падала в ensure() ВНУТРИ блокировки синтеза —
        либо качала 63 МБ под блоком (длинная пауза), либо качок падал
        (не доступен) и голос молчал. Теперь смена голоса СРАЗУ запускает
        фоновую докачку нового голоса — «Послушать» работает сразу.
        """
        ids = getattr(self, "_voice_ids", [])
        if not (0 <= idx < len(ids)):
            return
        vid = ids[idx]
        self.cfg.setdefault("voice", {})["tts_voice"] = vid
        _prof_v = self.cfg.setdefault("profiles", {})
        _act_v = str(_prof_v.get("active") or getattr(self, "_profile_v", "default") or "default")
        _prof_v.setdefault("data", {}).setdefault(_act_v, {})["tts_voice"] = vid
        try:
            cfgmod.save(self.cfg)
        except Exception:
            pass
        # панель — отдельный процесс (режим исходников): её движок — здесь
        try:
            if ve.ENGINE.mouth is not None:
                ve.ENGINE.mouth.set_voice(vid)
                # v0.30.1: фоновая докачка нового голоса — готов к первой
                # фразе без внезапной паузы/ошибки (см. #5)
                ve.ENGINE.mouth.ensure_async()
        except Exception:
            pass
        if self.speaker is not None:
            self.speaker.voice_name = vid
        self._update_voice_status()

    def _update_voice_status(self) -> None:
        """Честный статус голоса: что готово, что докачается, сколько памяти."""
        try:
            line = ve.ENGINE.status_line()
        except Exception:
            line = "движок речи ещё не собран"
        _is_blue = (isinstance(getattr(ve.ENGINE, "mouth", None), ve.BlueMouth)
                    if hasattr(ve, "BlueMouth") else False)
        if _is_blue:
            prov = getattr(ve.ENGINE.mouth, "_active_provider", "CPUExecutionProvider")
            if prov in ("CUDAExecutionProvider", "DmlExecutionProvider"):
                extra = (f"Blue TTS v3 работает на видеокарте ({prov}, 44.1 кГц). "
                         "Голос применяется к следующим фразам.")
            else:
                extra = ("Blue TTS v3 работает на процессоре (ONNX Runtime int8, 44.1 кГц): "
                         "видеопамять остаётся мозгу. Голос применяется к следующим фразам.")
        else:
            extra = "Голос применяется к следующим фразам."
        # v0.30.0: телеметрия ушей в интерфейсе — сколько распознано и
        # сколько отброшено валидатором (кнопка «Говорить» в этом процессе;
        # телеметрия будилки идёт в журнал панели через voice.wake_status).
        try:
            st = ve.EARS_STATS
            extra += (f" Уши (кнопка «Говорить»): принято {st['accepted']}, "
                      f"отброшено {st['rejected']}.")
        except Exception:
            pass
        vcfg = self.cfg.get("voice", {}) if isinstance(self.cfg.get("voice"), dict) else {}
        stt_dev = str(vcfg.get("stt_device", "auto") or "auto")
        tts_dev = str(vcfg.get("tts_device", "auto") or "auto")
        wake = "будилка вкл" if bool(vcfg.get("wake_enabled", True)) \
            else "будилка выкл"
        extra += f" Устройства: уши={stt_dev}, речь={tts_dev}. {wake}."
        hwline = ""
        try:
            hwline = hwmod.voice_mode_line() + "."
        except Exception:
            pass
        self.lbl_voice_status.setText(f"{line}. {extra} {hwline}")

    def _selected_num_gpu(self) -> int:
        """Текущее значение brains.local.num_gpu из виджета (-1=авто, 0=CPU, N>0=слои)."""
        if not hasattr(self, "cmb_num_gpu"):
            return -1
        idx = self.cmb_num_gpu.currentIndex()
        txt = self.cmb_num_gpu.currentText().strip()
        if idx >= 0 and txt == self.cmb_num_gpu.itemText(idx):
            data = self.cmb_num_gpu.itemData(idx)
            if data is not None:
                return int(data)
        m = re.search(r"-?\d+", txt)
        if m:
            try:
                return max(-1, min(999, int(m.group(0))))
            except ValueError:
                return -1
        return -1

    def _apply_hw_status(self, line: str) -> None:
        if hasattr(self, "lbl_hw_status"):
            self.lbl_hw_status.setText(str(line or ""))
        if hasattr(self, "lbl_voice_status"):
            try:
                self._update_voice_status()
            except Exception:
                pass

    def _on_engine_setup_ready(self, msg: str) -> None:
        if hasattr(self, "btn_setup_prismml"):
            self.btn_setup_prismml.setEnabled(True)
            self.btn_setup_prismml.setText("Скачать PrismML")
        self._refresh_hw_status(force=False)
        self._toast(APP_NAME, str(msg or "Готово."), 7000)

    def _setup_prismml_clicked(self) -> None:
        if hasattr(self, "btn_setup_prismml"):
            self.btn_setup_prismml.setEnabled(False)
            self.btn_setup_prismml.setText("Качаю…")

        def _job():
            try:
                from noah.actions.models import models_setup_engine
                res = models_setup_engine(force=True)
            except Exception as exc:
                res = f"Ошибка установки PrismML: {exc}"
            self.engine_setup_ready.emit(res)

        threading.Thread(target=_job, daemon=True, name="noah-prismml-setup").start()

    def _refresh_hw_status(self, force: bool = False) -> None:
        """Обновить строку о текущем железе (GPU/VRAM/CPU/ускорители) в Настройках."""
        if not hasattr(self, "lbl_hw_status"):
            return
        if force:
            self.lbl_hw_status.setText("Проверяю видеокарту, VRAM и ускорители…")

            def _job():
                try:
                    line = hwmod.hardware_status_line(force=True)
                except Exception:
                    try:
                        line = hwmod.voice_mode_line()
                    except Exception:
                        line = "данные о железе недоступны"
                self.hw_status_ready.emit(line)

            threading.Thread(target=_job, daemon=True, name="noah-hw-refresh").start()
            return
        try:
            line = hwmod.hardware_status_line(force=False)
        except Exception:
            try:
                line = hwmod.voice_mode_line()
            except Exception:
                line = "данные о железе недоступны"
        self.lbl_hw_status.setText(line)

    def _voice_test(self) -> None:
        """«Послушать» — тестовая фраза выбранным голосом."""
        ids = getattr(self, "_voice_ids", [])
        idx = self.cmb_voice.currentIndex()
        vid = ids[idx] if 0 <= idx < len(ids) else str(
            getattr(ve, "DEFAULT_BLUE_VOICE", "maya") or "maya")
        self.speaker.voice_name = vid
        if hasattr(self, "cmb_audio_out"):
            self.speaker.output_device = self._selected_output_device()
        _vdict = getattr(ve, "BLUE_VOICES", {})
        label = _vdict.get(vid, {}).get("label", vid).split(" — ")[0]
        self.speaker.say(f"Привет! Голос {label} на связи. "
                         f"Напоминания и ответы теперь звучат ровно и чисто.",
                         force=True)

    def _voice_diag(self) -> None:
        """v0.30.0: «Диагностика» — окно диагностики голоса (check_voice.py).

        Запускается В ПОДПРОЦЕССЕ: окно диагностики живёт своей жизнью
        (живой уровень микрофона, кнопка прогона, отчёт в voice_report.txt),
        а панель при этом не блокируется. Скрипт сам подставит путь и
        запустится — импорт окна в процессе панели не нужен.
        """
        try:
            import shutil as _sh
            import subprocess
            import sys
            script = BASE_DIR / "check_voice.py"
            py_exe = (
                (_sh.which("python") or _sh.which("py") or _sh.which("python3") or "")
                if getattr(sys, "frozen", False)
                else sys.executable
            )
            if not script.is_file() or not py_exe:
                # Внутри собранного Noah.exe показываем быструю встроенную диагностику голоса
                try:
                    info = ve.ENGINE.status_line()
                except Exception:
                    info = "Голосовой движок инициализируется."
                self._toast(APP_NAME, f"Диагностика голоса: {info}", 7000)
                journal.log("панель", "голос: встроенная диагностика", info)
                return
            kwargs = {}
            if sys.platform == "win32":
                kwargs["creationflags"] = 0x08000000      # CREATE_NO_WINDOW
            try:
                subprocess.Popen([py_exe, str(script), "--gui"],
                                 cwd=str(BASE_DIR), **kwargs)
                journal.log("панель", "голос: диагностика запущена в окне")
            except Exception as e:
                self.voice_error.emit(f"Диагностика не запустилась: {e}")
        except Exception as e:                              # noqa: BLE001
            self.voice_error.emit(f"Диагностика не запустилась: {e}")

    def _fill_audio_devices(self) -> None:
        """«Устройство вывода»: сразу дефолт Windows, полный список — из фона."""
        self._audio_out_ids = [None]   # «По умолчанию (Windows)»
        self._audio_out_names = [""]
        self.cmb_audio_out.clear()
        self.cmb_audio_out.addItem("По умолчанию (Windows)")
        self._audio_enum_start()

    def _fill_audio_in_devices(self) -> None:
        """«Микрофон»: сразу дефолт Windows, полный список — из фона."""
        self._audio_in_ids = [None]
        self._audio_in_names = [""]
        self.cmb_audio_in.clear()
        self.cmb_audio_in.addItem("По умолчанию (Windows)")
        self._audio_enum_start()

    def _audio_enum_start(self) -> None:
        """ОДНА фоновая перечитка на оба списка (повторные вызовы — no-op)."""
        if getattr(self, "_audio_enum_started", False):
            return
        self._audio_enum_started = True

        def _job():
            out = voicemod.list_output_devices()
            inp = voicemod.list_input_devices()
            self.audio_devices_ready.emit((out, inp))

        threading.Thread(target=_job, daemon=True,
                         name="noah-audio-enum").start()

    def _apply_audio_devices(self, payload: object) -> None:
        """GUI-сторона: заполнить оба списка найденными устройствами."""
        try:
            out, inp = payload
        except Exception:
            out, inp = [], []
        self._audio_out_ids = [None]
        self._audio_out_names = [""]
        self.cmb_audio_out.clear()
        self.cmb_audio_out.addItem("По умолчанию (Windows)")
        for idx, name, ch, api in (out or []):
            self.cmb_audio_out.addItem(voicemod.device_label(idx, name, ch, api))
            self._audio_out_ids.append(idx)
            self._audio_out_names.append(str(name))
        saved = self.cfg.get("ui", {}).get("audio_output_device")
        if saved is not None and saved in self._audio_out_ids:
            self.cmb_audio_out.setCurrentIndex(self._audio_out_ids.index(saved))
        self._audio_in_ids = [None]
        self._audio_in_names = [""]
        self.cmb_audio_in.clear()
        self.cmb_audio_in.addItem("По умолчанию (Windows)")
        for idx, name, ch, api in (inp or []):
            self.cmb_audio_in.addItem(voicemod.device_label(idx, name, ch, api))
            self._audio_in_ids.append(idx)
            self._audio_in_names.append(str(name))
        saved_in = self.cfg.get("ui", {}).get("audio_input_device")
        if saved_in is not None and saved_in in self._audio_in_ids:
            self.cmb_audio_in.setCurrentIndex(self._audio_in_ids.index(saved_in))

    def _selected_output_device(self):
        """Индекс выбранного устройства вывода или None (дефолт Windows)."""
        try:
            return self._audio_out_ids[self.cmb_audio_out.currentIndex()]
        except Exception:
            return None

    def _selected_output_device_name(self) -> str:
        """ИМЯ выбранного устройства вывода (ключ — индексы переезжают)."""
        try:
            return self._audio_out_names[self.cmb_audio_out.currentIndex()] or ""
        except Exception:
            return ""

    def _selected_input_device(self):
        try:
            return self._audio_in_ids[self.cmb_audio_in.currentIndex()]
        except Exception:
            return None

    def _selected_input_device_name(self) -> str:
        """ИМЯ выбранного микрофона (ключ — индексы переезжают)."""
        try:
            return self._audio_in_names[self.cmb_audio_in.currentIndex()] or ""
        except Exception:
            return ""

    def _audio_test(self) -> None:
        """«Тест звука» — играем зашитый в архив эталонный тон на выбранном
        устройстве. Это ЗВУК БЕЗ голосового движка — если не слышно,
        проблема точно в Windows/громкости, а не в Ной.
        """
        sample = RESOURCE_DIR / "assets" / "sound_samples" / "tone_440hz.wav"
        if not sample.exists():
            sample = BASE_DIR / "assets" / "sound_samples" / "tone_440hz.wav"
        if not sample.exists():
            self.voice_error.emit("Файл сэмпла не найден — переустановите Ной "
                                  "(поверх, конфиг сохранится).")
            return
        dev = self._selected_output_device()
        try:
            _, dname = voicemod._resolve_output(dev)
            self.voice_error.emit(f"Тест: играю тон 440 Гц на «{dname or 'дефолт'}»")
        except Exception:
            pass
        threading.Thread(target=self._audio_test_bg, args=(sample, dev),
                         daemon=True, name="noah-audio-test").start()

    def _audio_test_bg(self, sample, dev) -> None:
        try:
            voicemod.play_wav(sample, device=dev, volume=1.0)
        except Exception as e:
            log.warning("Тест звука не удался: %s", e)
            self.voice_error.emit(f"Тест звука не удался: {type(e).__name__}: {e}")

    def _quick_chat(self, text: str) -> None:
        """Отправить фразу в диалог от имени пользователя (кнопки Настроек)."""
        self._switch_page(self.PAGE_CHAT)
        self.input.setText(text)
        self._send()

    def _backup_now(self) -> None:
        """«Создать бэкап сейчас» — снапшот конфига и баз в backups/."""
        try:
            root = backupmod.resolve_backup_root()
            z = backupmod.create_backup(root, tag="manual",
                                        version=__version__)
            backupmod.rotate(root)
            self._toast(APP_NAME, f"Бэкап создан: {z.name}", 6000)
            self.cmb_backup.blockSignals(True)
            self.cmb_backup.clear()
            self.cmb_backup.addItems([b["name"] for b in
                                      backupmod.list_backups(root)[:10]])
            self.cmb_backup.blockSignals(False)
        except Exception as e:
            QMessageBox(self).critical(self, APP_NAME, f"Бэкап не удался: {e}")

    def _backup_restore(self) -> None:
        """«Восстановить» — помечаем бэкап; разложится при следующем запуске."""
        name = self.cmb_backup.currentText()
        if not name:
            self._toast(APP_NAME, "Бэкапов пока нет — создайте хотя бы один.", 5000)
            return
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Warning)
        box.setWindowTitle(APP_NAME)
        box.setText(f"Восстановить бэкап «{name}»?\n\nТекущие config.json и базы "
                    "будут заменены файлами из бэкапа при СЛЕДУЮЩЕМ запуске Ной "
                    "(до открытия баз — даже сломанная база не помешает). "
                    "Сейчас Ной можно закрыть кнопкой «Выйти и восстановить».")
        box.setStandardButtons(QMessageBox.Yes | QMessageBox.No)
        if box.exec() != QMessageBox.Yes:
            return
        root = backupmod.resolve_backup_root()
        if not backupmod.request_restore(root, name):
            QMessageBox(self).critical(self, APP_NAME,
                                       "Бэкап не найден в папке backups/.")
            return
        self._toast(APP_NAME, "Пометка поставлена. Восстановление — при "
                              "следующем запуске Ной.", 7000)

    def _speak_state(self, listening: bool) -> None:
        btn = getattr(self, "_side_speak", None)
        code = getattr(self, "_ui_lang", "ru")
        if btn is not None:
            if listening:
                _ic_st = _qicon("stop")
                if _ic_st is not None:
                    btn.setIcon(_ic_st)
                btn.setText(i18nmod.tr("btn.stop", code))
                btn.setToolTip("Слушаю… скажите фразу — она уйдёт в диалог. "
                               "Повторное нажатие — стоп.")
            else:
                _ic_mc = _qicon("mic")
                if _ic_mc is not None:
                    btn.setIcon(_ic_mc)
                btn.setText(i18nmod.tr("btn.speak", code))
                btn.setToolTip("Нажмите и скажите фразу — уйдёт в диалог. "
                               "«Закрой это напоминание» тоже работает.")
        if listening:
            self._switch_page(self.PAGE_CHAT)
            self.input.setFocus()
        else:
            self.input.setPlaceholderText(i18nmod.tr("chat.placeholder", code))

    def _profile_menu(self) -> None:
        """Меню кнопки «Профиль»: список известных + «Новый профиль…»."""
        menu = QMenu(self)
        for name in self._profiles_known[:8]:
            act = menu.addAction(("●  " if name == self._profile_v else "○  ") + name)
            act.triggered.connect(
                lambda _=False, n=name: self.bus.send({"type": "profile.switch", "name": n}))
        menu.addSeparator()
        menu.addAction("＋ Новый профиль…").triggered.connect(self._profile_create)
        menu.exec(self.profile_btn.mapToGlobal(
            QPoint(0, -menu.sizeHint().height() - 6)))

    def _profile_create(self) -> None:
        name, ok = QInputDialog.getText(
            self, "Новый профиль",
            "Имя человека (например, Аня):\n\nУ профиля будут свои диалоги, память "
            "и напоминания. Переключаться можно и фразой в диалоге: «я Аня».")
        if ok and name.strip():
            self.bus.send({"type": "profile.switch", "name": name.strip()[:40]})

    def _set_profile(self, name, known=None, user_name="") -> None:
        """Обновляет кнопки/чипы после смены профиля (или при старте)."""
        if name:
            self._profile_v = str(name)
        if known:
            self._profiles_known = [str(k) for k in known]
        # панель хранит свой cfg — синхронизируем активный профиль для сохранений
        prof = self.cfg.setdefault("profiles", {})
        prof["active"] = self._profile_v
        prof.setdefault("data", {}).setdefault(self._profile_v, {})
        if user_name:
            prof["data"][self._profile_v]["user_name"] = str(user_name)
        if getattr(self, "_sidebar_collapsed", False):
            self.profile_btn.setToolTip(f"Профиль: {self._profile_v}")
        else:
            self.profile_btn.setText(f"Профиль: {self._profile_v}")
        if getattr(self, "clear_btn", None) is not None:
            self.clear_btn.setText(f"Стереть диалоги профиля «{self._profile_v}»")
            self.clear_btn.adjustSize()
        nm = str(user_name or prof["data"][self._profile_v].get("user_name") or "")
        if not nm and self._profile_v != "default":
            nm = self._profile_v
        self.hero_title.setText(f"{greet_word()}{', ' + nm if nm else ''}")
        self._update_know_chips()

    def _maybe_ask_profile(self, msg: dict) -> None:
        """«Кто за компьютером?» при запуске — если включено в Настройках."""
        if self._profile_asked:
            return
        if not bool(self.cfg.get("profiles", {}).get("ask_on_start", False)):
            return
        known = [str(k) for k in (msg.get("profiles_known") or self._profiles_known) if str(k)]
        if not known:
            return
        self._profile_asked = True
        box = QMessageBox(self)
        box.setWindowTitle("Кто за компьютером?")
        box.setIcon(QMessageBox.Question)
        box.setText("Кто сейчас за компьютером?")
        box.setInformativeText("У каждого профиля свои диалоги, память и напоминания.")
        buttons = []
        for name in known[:6]:
            b = box.addButton(name, QMessageBox.ActionRole)
            buttons.append((name, b))
        other = box.addButton("Другой…", QMessageBox.ActionRole)
        box.addButton("Пропустить", QMessageBox.ActionRole)
        box.exec()
        clicked = box.clickedButton()
        if clicked is other:
            self._profile_create()
            return
        for name, b in buttons:
            if b is clicked:
                self.bus.send({"type": "profile.switch", "name": name})
                return

    def _maybe_offer_wizard(self) -> None:
        """Анкета при первом запуске профиля: последовательные вопросы."""
        if self._wizard_shown:
            return
        if not bool(self.cfg.get("profiles", {}).get("wizard_on_start", True)):
            return
        data = (self.cfg.get("profiles", {}).get("data", {}) or {}).get(self._profile_v, {}) or {}
        if data.get("wizard_done"):
            return
        # не показываем, если профиль уже наполнен (имя и предпочтения есть)
        if data.get("user_name") and self._prefs_cache:
            return
        self._run_wizard()

    def _run_wizard(self, force: bool = False) -> None:
        """Знакомство v0.9.1: ТРИ окна вместо четырнадцати и без дублей.

        Хозяин: «знакомство уж слишком большее, питомцы, еда, прочее можно
        убрать… остальные окна можно скомпоновать в 2-3 окна». Теперь:
        1) имя + город, 2) вкусы (кино/игры/музыка), 3) дело (работа/интересы).
        Дубли лечились здесь же: раньше имя и город спрашивались дважды,
        потому что в списке категорий они тоже сидели.
        """
        self._wizard_shown = True
        wiz = QDialog(self)
        wiz.setWindowTitle("Давайте познакомимся")
        wiz.setModal(True)
        wiz.setMinimumSize(560, 420)
        stack = QStackedWidget(wiz)
        v0 = QVBoxLayout(wiz)
        v0.setContentsMargins(0, 0, 0, 0)
        v0.addWidget(stack)

        fields: list[tuple[str, QLineEdit]] = []

        def _page(title: str, sub: str, tri: list[tuple[str, str, str]]) -> QWidget:
            pg = QWidget()
            pv = QVBoxLayout(pg)
            pv.setContentsMargins(28, 22, 28, 18)
            pv.setSpacing(8)
            big = QLabel(title)
            big.setObjectName("page")
            big.setWordWrap(True)
            pv.addWidget(big)
            s = QLabel(sub)
            s.setObjectName("pageSub")
            s.setWordWrap(True)
            pv.addWidget(s)
            for key, ftitle, ph in tri:
                lab = QLabel(ftitle)
                lab.setObjectName("navGroup")
                pv.addSpacing(4)
                pv.addWidget(lab)
                ed = QLineEdit()
                ed.setPlaceholderText(ph)
                ed.setMinimumHeight(36)
                pv.addWidget(ed)
                fields.append((key, ed))
            pv.addStretch(1)
            return pg

        for title, sub, tri in WIZARD_STEPS:
            stack.addWidget(_page(title, sub, tri))

        nav = QHBoxLayout()
        nav.setContentsMargins(28, 0, 28, 16)
        self._wiz_result = QLabel("")
        self._wiz_result.setObjectName("pageSub")
        nav.addWidget(self._wiz_result, 1)
        dots = QLabel("")
        dots.setObjectName("pageSub")
        nav.addWidget(dots)
        nav.addSpacing(12)
        b_skip = QPushButton("Пропустить всё")
        b_skip.setObjectName("ghost")
        b_skip.setCursor(Qt.PointingHandCursor)
        nav.addWidget(b_skip)
        b_back = QPushButton("← Назад")
        b_back.setObjectName("ghost")
        b_back.setCursor(Qt.PointingHandCursor)
        nav.addWidget(b_back)
        b_next = QPushButton("Далее  →")
        b_next.setCursor(Qt.PointingHandCursor)
        nav.addWidget(b_next)
        v0.addLayout(nav)

        def _show(i: int) -> None:
            stack.setCurrentIndex(max(0, min(i, stack.count() - 1)))
            cur = stack.currentIndex()
            b_back.setEnabled(cur > 0)
            last = cur == stack.count() - 1
            b_next.setText("Завершить ✨" if last else "Далее  →")
            dots.setText("·  ".join("●" if k == cur else "○"
                                    for k in range(stack.count())))

        def _next() -> None:
            # значения остаются в полях страниц — считаем всё в конце (_finish)
            if stack.currentIndex() == stack.count() - 1:
                _finish(False)
            else:
                _show(stack.currentIndex() + 1)

        def _finish(skipped: bool) -> None:
            prefs: dict[str, list[str]] = {}
            name_val = ""
            city_val = ""
            for key, ed in fields:
                val = ed.text().strip()
                if not val:
                    continue
                if key == "имя":
                    name_val = val
                elif key == "город":
                    city_val = val
                else:
                    prefs[key] = [p.strip() for p in re.split(r"[,;]", val) if p.strip()]
            if name_val or city_val or prefs:
                self.bus.send({"type": "wizard.save", "name": name_val,
                               "city": city_val, "prefs": prefs})
                self._wiz_result.setText("Сохраняю…")
                wiz.accept()
            else:
                if skipped:
                    self.bus.send({"type": "wizard.save", "name": "", "city": "",
                                   "prefs": {}})
                    wiz.accept()
                else:
                    wiz.reject()

        b_next.clicked.connect(_next)
        b_back.clicked.connect(lambda: _show(stack.currentIndex() - 1))
        b_skip.clicked.connect(lambda: _finish(True))
        _show(0)
        wiz.exec()

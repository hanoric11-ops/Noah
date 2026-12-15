""" Panelshellcontrolsmixin feature mixin."""
from __future__ import annotations

from noah.ui.theme import ACCENT, ACCENT_LIGHT
from noah import APP_NAME, __version__
from noah.ui.panel_helpers import sphere_pixmap, FlowLayout, _qicon
from PySide6.QtWidgets import QWidget, QVBoxLayout, QHBoxLayout, QPushButton, QLabel, QFrame, QScrollArea
from PySide6.QtGui import QIcon, QColor, QCursor
from PySide6.QtCore import Qt, QTimer, QSize
from noah import i18n as i18nmod


class _PanelShellControlsMixin:
    """Panel methods for shellcontrols controls."""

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

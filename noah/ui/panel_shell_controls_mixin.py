""" Panelshellcontrolsmixin feature mixin."""
from __future__ import annotations

from typing import NamedTuple

from noah.paths import app_data_dir
from noah.ui.settings_search import catalog_search_text
from noah.ui.theme import ACCENT, ACCENT_LIGHT
from noah import APP_NAME, RESOURCE_DIR, __version__
from noah.ui.panel_helpers import sphere_pixmap, FlowLayout, _qicon
from noah.ui.icons import qicon
from PySide6.QtWidgets import QWidget, QVBoxLayout, QHBoxLayout, QPushButton, QLabel, QFrame, QScrollArea, QLineEdit, QMenu, QToolButton, QButtonGroup, QSizePolicy
from PySide6.QtGui import QAction, QIcon, QColor, QCursor, QPixmap, QShortcut
from PySide6.QtCore import Qt, QTimer, QSize, QPoint, QSettings, QEvent
from noah import i18n as i18nmod


class _AuroraToolReturn(NamedTuple):
    page: int
    welcome: bool
    source: QPushButton
    scroll_value: int


class _AuroraWelcomeLabel(QLabel):
    """Keep all wrapped lines when native font metrics change with DPI."""

    def __init__(self, text=""):
        super().__init__(text)
        self.setWordWrap(True)
        self.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Minimum)

    def _fit_lines(self, *, force: bool = False) -> None:
        width = self.width()
        if not force and width == getattr(self, "_measured_width", None):
            return
        self._measured_width = width
        # QLabel's size measurement respects its current minimum. Clear the
        # previous result so widening the window can shrink the label again.
        self.setMinimumHeight(0)
        height = self.heightForWidth(width)
        if height >= 0:
            self.setMinimumHeight(height)

    def setText(self, text: str) -> None:
        super().setText(text)
        self._fit_lines(force=True)

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._fit_lines()

    def changeEvent(self, event) -> None:  # noqa: N802
        super().changeEvent(event)
        if event.type() in (QEvent.FontChange, QEvent.StyleChange, QEvent.ApplicationFontChange):
            self._fit_lines(force=True)


class _PanelShellControlsMixin:
    """Panel methods for shellcontrols controls."""

    PAGE_AURORA = 22
    PAGE_AURORA_TOOLS = 23
    _AURORA_PIN_LIMIT = 4
    _AURORA_PIN_FILTER = 90

    # Complete catalog; group identity and translation key travel together.
    _ALL_GROUPS_SPEC = (
        ("nav.group.noah", ((0, "home", "Командный центр"), (1, "chat", "Диалог"))),
        ("nav.group.personal", ((7, "users", "Пользователи"), (20, "sparkle", "Персонаж"),
                    (3, "memory", "Память"), (8, "contact", "Контакты"))),
        ("nav.group.tools", ((2, "clock", "Напоминания"), (9, "puzzle", "Навыки"),
                         (10, "folder", "Проекты"), (11, "folder", "Проводник"),
                         (4, "zap", "Действия"))),
        ("nav.group.pro", ((13, "image", "Студия"), (14, "code", "Приложения"),
                          (15, "globe", "Архитектура"), (16, "shield", "Безопасность"),
                          (17, "play", "Авто и Офис"), (18, "search", "Поиск и Агенты"),
                          (19, "sparkle", "Разум PRO"))),
        ("nav.group.system", ((6, "journal", "Журнал"), (5, "settings", "Настройки"),
                      (12, "brain", "Разум"), (21, "lifebuoy", "Поддержка"))),
    )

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

    def _aurora_text(self, key: str) -> str:
        return i18nmod.tr(key, getattr(self, "_ui_lang", "ru"))

    def _build_aurora_page(self) -> QWidget:
        page = QFrame()
        page.setObjectName("auroraHome")
        scene = RESOURCE_DIR / "assets" / "aurora" / "scene.jpg"
        layout = QVBoxLayout(page)
        layout.setContentsMargins(50, 16, 32, 20)
        layout.addStretch()
        row = QHBoxLayout()
        row.setSpacing(16)
        row.addStretch(1)
        content = QVBoxLayout()
        content.setSpacing(20)
        greeting = self._reg_i18n(_AuroraWelcomeLabel(self._aurora_text("aurora.greeting")), "aurora.greeting")
        greeting.setObjectName("auroraGreeting")
        self._aurora_greeting = greeting
        intro = QVBoxLayout()
        intro.setSpacing(4)
        intro.addWidget(greeting)
        subtitle = self._reg_i18n(_AuroraWelcomeLabel(), "aurora.welcome_hint")
        subtitle.setText(self._aurora_text("aurora.welcome_hint"))
        subtitle.setObjectName("auroraWelcomeHint")
        self._aurora_welcome_hint = subtitle
        intro.addWidget(subtitle)
        content.addLayout(intro)
        self._aurora_composer_slot = QVBoxLayout()
        self._aurora_composer_slot.setContentsMargins(0, 0, 0, 0)
        content.addLayout(self._aurora_composer_slot)
        shortcuts = QWidget()
        shortcut_layout = FlowLayout(shortcuts, margin=0, spacing=8, center_rows=True)
        for key, icon, callback in (
            ("aurora.open_file", "folder", self._aurora_attach),
            ("aurora.create_task", "clock", self._aurora_task),
            ("aurora.model", "brain", self._aurora_pick_model),
            ("aurora.tools", "puzzle", self._focus_aurora_tools),
        ):
            button = self._reg_i18n(QPushButton(self._aurora_text(key)), key)
            button.setObjectName("auroraQuick")
            image = _qicon(icon)
            if image is not None:
                button.setIcon(image)
            button.clicked.connect(callback)
            shortcut_layout.addWidget(button)
        content.addWidget(shortcuts)
        content.addWidget(self._build_aurora_pinned_row("welcome"))
        row.addLayout(content, 8)
        if scene.is_file():
            row.addStretch(6)
        else:
            emblem = QLabel()
            art = QPixmap(str(RESOURCE_DIR / "assets" / "aurora" / "companion.png"))
            emblem.setPixmap(sphere_pixmap(136) if art.isNull() else art.scaled(
                220, 220, Qt.KeepAspectRatio, Qt.SmoothTransformation))
            emblem.setAlignment(Qt.AlignCenter)
            row.addWidget(emblem, 4)
        layout.addLayout(row)
        layout.addStretch()
        scroll = QScrollArea()
        scroll.setObjectName("auroraWelcomeScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.viewport().setAutoFillBackground(False)
        scroll.setWidget(page)
        return scroll

    def _set_aurora_dialogue(self, welcome: bool) -> None:
        """The greeting and transcript share one page and one real composer."""
        if getattr(self, "_aurora_welcome", None) == welcome:
            return
        focus = self.input.hasFocus()
        self._aurora_welcome = welcome
        slot = self._aurora_composer_slot if welcome else self._conversation_composer_slot
        slot.addWidget(self._chat_composer)
        self._aurora_dialogue_view.setCurrentWidget(
            self._aurora_welcome_page if welcome else self._aurora_conversation_page)
        self._chat_composer.show()
        for button in (self.attach_btn, self.dictate_chat_btn):
            button.setVisible(not welcome)
        self._style_aurora_composer()
        if focus:
            self.input.setFocus()

    def _style_aurora_composer(self) -> None:
        welcome = bool(getattr(self, "_aurora_welcome", False))
        label = self._aurora_text("aurora.placeholder" if welcome else "chat.placeholder")
        self.input.setObjectName("auroraInput" if welcome else "auroraChatInput")
        self.input.setPlaceholderText(label)
        self.input.setAccessibleName(label)
        self.send_btn.setText("" if welcome else self._aurora_text("btn.send"))
        self._resize_aurora_send_button()
        icons = getattr(self, "_aurora_send_icons", None)
        if icons is None:
            icons = self._aurora_send_icons = {}
        if welcome not in icons:
            icons[welcome] = qicon("arrow-right" if welcome else "send", 19, "#422d56")
        icon = icons[welcome]
        if icon is not None and icon.cacheKey() != self.send_btn.icon().cacheKey():
            self.send_btn.setIcon(icon)
        self.send_btn.setAccessibleName(self._aurora_text("aurora.send"))
        self.send_btn.setToolTip(self._aurora_text("aurora.send"))

    def _send_from_composer(self) -> None:
        if getattr(self, "_aurora_welcome", False):
            self._aurora_send()
        else:
            self._send()

    def _focus_aurora_start(self) -> None:
        self._switch_page(self.PAGE_AURORA)
        self._aurora_input.setFocus()

    def _focus_aurora_chat(self) -> None:
        self._switch_page(self.PAGE_CHAT)
        self.input.setFocus()

    def _aurora_send(self) -> None:
        if self._pending_attachments:
            # Keep the explicit review step before a welcome draft sends files.
            self._switch_page(self.PAGE_CHAT)
            self.input.setFocus()
            return
        if self._aurora_input.text().strip():
            self._send()

    def _aurora_attach(self) -> None:
        if self._attach_files_clicked():
            self._switch_page(self.PAGE_CHAT)
        self.input.setFocus()

    def _aurora_task(self) -> None:
        self._switch_page(self.PAGE_HOME)
        self._home_widgets_switch_mode("tasks")
        self.home_task_input.setFocus()

    def _aurora_pick_model(self) -> None:
        self._switch_page(self.PAGE_CHAT)
        self.chat_model_cb.setFocus()
        self.chat_model_cb.showPopup()

    def _build_aurora_tool_starters(self) -> QWidget:
        panel = QWidget()
        box = QVBoxLayout(panel)
        box.setContentsMargins(0, 0, 0, 0)
        key = "aurora.tools_starters"
        heading = self._reg_i18n(QLabel(self._aurora_text(key)), key)
        heading.setObjectName("groupTitle")
        box.addWidget(heading)
        cards = FlowLayout(spacing=10, center_rows=True)
        self._aurora_starter_buttons = {}
        for page, icon, key in (
            (self.PAGE_FILES, "folder", "aurora.starter_files"),
            (self.PAGE_REMIND, "clock", "aurora.starter_reminders"),
            (self.PAGE_STUDIO, "image", "aurora.starter_studio"),
        ):
            button = self._reg_i18n(QPushButton(self._aurora_text(key)), key)
            button.setObjectName("auroraStarter")
            button.setProperty("auroraPage", page)
            button.setCursor(Qt.PointingHandCursor)
            image = _qicon(icon, 32)
            if image is not None:
                button.setIcon(image)
                size = round(24 * self._ui_scale / 100)
                button.setIconSize(QSize(size, size))
            button.clicked.connect(lambda _checked=False, target=page, source=button:
                                   self._open_aurora_tool_route(target, source))
            cards.addWidget(button)
            self._aurora_starter_buttons[page] = button
        box.addLayout(cards)
        return panel

    def _build_aurora_pinned_row(self, place: str) -> QWidget:
        row = QFrame()
        if place == "tools":
            row.setObjectName("auroraToolGroup")
        layout = QVBoxLayout(row)
        if place == "welcome":
            layout.setContentsMargins(0, 0, 0, 0)
            layout.setSpacing(6)
        key = "aurora.pinned_tools"
        label = self._reg_i18n(QLabel(self._aurora_text(key)), key)
        label.setObjectName("groupTitle")
        layout.addWidget(label)
        flow = FlowLayout(margin=0, spacing=8, center_rows=place == "welcome")
        buttons = []
        for index in range(self._AURORA_PIN_LIMIT):
            button = QPushButton()
            button.setObjectName("auroraQuick" if place == "welcome" else "auroraTool")
            button.setCursor(Qt.PointingHandCursor)
            button.clicked.connect(lambda _=False, slot=index, origin=place: self._open_pinned_aurora_tool(slot, origin))
            button.setContextMenuPolicy(Qt.CustomContextMenu)
            button.customContextMenuRequested.connect(
                lambda pos, source=button, slot=index: self._pinned_aurora_context(source, pos, slot))
            flow.addWidget(button)
            buttons.append(button)
        layout.addLayout(flow)
        setattr(self, f"_aurora_pinned_{place}", (row, buttons))
        row.hide()
        return row

    def _aurora_pin_storage(self, name: str | None = None) -> tuple[QSettings, str]:
        settings = QSettings(str(app_data_dir() / "aurora-tools.ini"), QSettings.IniFormat)
        profile = str((self._profile_v if name is None else name) or "default").encode("utf-8").hex()
        return settings, f"profiles/{profile}/pinned"

    def _update_aurora_pin_profile(self, old: str, new: str = "") -> None:
        if not old or old == new:
            return
        settings, source = self._aurora_pin_storage(old)
        if new:
            _, target = self._aurora_pin_storage(new)
            if settings.contains(source):
                settings.setValue(target, settings.value(source))
            else:
                settings.remove(target)
        settings.remove(source)
        settings.sync()

    def _restore_aurora_pins(self) -> None:
        settings, key = self._aurora_pin_storage()
        stored = settings.value(key, [])
        if isinstance(stored, str):
            stored = [stored]
        by_key = {self._PAGE_I18N_KEYS.get(page): page for page in self._aurora_tool_buttons}
        self._aurora_pinned_pages = list(dict.fromkeys(
            by_key[value] for value in (stored if isinstance(stored, list) else [])
            if isinstance(value, str) and value in by_key
        ))[:self._AURORA_PIN_LIMIT]
        self._filter_aurora_tools(self._aurora_tools_search.text())

    def _set_aurora_tool_pinned(self, page: int, pinned: bool) -> bool:
        pages = list(self._aurora_pinned_pages)
        if page not in self._aurora_tool_buttons or page not in self._PAGE_I18N_KEYS:
            return False
        if pinned == (page in pages):
            return True
        if pinned:
            if len(pages) >= self._AURORA_PIN_LIMIT:
                return False
            pages.append(page)
        else:
            pages.remove(page)
        settings, key = self._aurora_pin_storage()
        if pages:
            settings.setValue(key, [self._PAGE_I18N_KEYS[p] for p in pages])
        else:
            settings.remove(key)
        settings.sync()
        if settings.status() != QSettings.NoError:
            self._toast(self._aurora_text("aurora.pinned_tools"), self._aurora_text("aurora.pins_save_error"))
            return False
        self._aurora_pinned_pages = pages
        self._filter_aurora_tools(self._aurora_tools_search.text())
        return True

    def _open_aurora_tool_route(self, page: int, source: QPushButton, *, welcome: bool = False) -> None:
        scroll = self._aurora_welcome_page if welcome else self._aurora_tools_scroll
        self._aurora_tool_return = _AuroraToolReturn(page, welcome, source, scroll.verticalScrollBar().value())
        self._switch_page(page)

    def _open_pinned_aurora_tool(self, slot: int, place: str = "tools") -> None:
        if 0 <= slot < len(self._aurora_pinned_pages):
            _, buttons = getattr(self, f"_aurora_pinned_{place}")
            self._open_aurora_tool_route(self._aurora_pinned_pages[slot], buttons[slot], welcome=place == "welcome")

    def _back_from_aurora_tool(self) -> None:
        route = getattr(self, "_aurora_tool_return", None)
        if route is None:
            self._focus_aurora_tools()
            return
        page, welcome, source, value = route
        if welcome:
            self._focus_aurora_start()
            scroll = self._aurora_welcome_page
        else:
            self._focus_aurora_tools()
            scroll = self._aurora_tools_scroll
        # Shortcut slots can be rebound after an unpin; focus the original
        # catalog result if the old shortcut is no longer that same tool.
        if source.property("auroraPage") != page or not source.isVisible():
            source = self._aurora_tool_buttons.get(page) if not welcome else None
        if source is not None and source.isVisible():
            source.setFocus(Qt.ShortcutFocusReason)
        scroll.verticalScrollBar().setValue(value)
        if source is not None and source.isVisible():
            center = source.mapTo(scroll.viewport(), source.rect().center())
            if not scroll.viewport().rect().contains(center):
                scroll.ensureWidgetVisible(source, 0, 8)

    def _pinned_aurora_context(self, source: QPushButton, pos: QPoint, slot: int) -> None:
        if not 0 <= slot < len(self._aurora_pinned_pages):
            return
        self._show_aurora_pin_context(source, pos, self._aurora_pinned_pages[slot])

    def _show_aurora_pin_context(self, source: QPushButton, pos: QPoint, page: int) -> None:
        profile = self._profile_v
        pinned = page in self._aurora_pinned_pages
        menu = QMenu(source)
        key = "aurora.unpin_tool" if pinned else "aurora.pin_tool"
        action = menu.addAction(self._aurora_text(key))
        action.setEnabled(pinned or len(self._aurora_pinned_pages) < self._AURORA_PIN_LIMIT)
        if menu.exec(source.mapToGlobal(pos)) is action and profile == self._profile_v:
            self._set_aurora_tool_pinned(page, not pinned)
        menu.deleteLater()

    def _populate_aurora_pin_menu(self, menu: QMenu) -> None:
        old_submenus = getattr(menu, "_aurora_submenus", ())
        menu.clear()
        for child in old_submenus:
            child.deleteLater()
        menu._aurora_submenus = []

        def submenu(title: str) -> QMenu:
            child = QMenu(title, menu)
            menu.addMenu(child)
            menu._aurora_submenus.append(child)
            return child

        pages = self._aurora_pinned_pages
        hint = self._aurora_text("aurora.pins_tip").format(count=self._AURORA_PIN_LIMIT)
        menu.addAction(hint).setEnabled(False)
        if pages:
            remove = submenu(self._aurora_text("aurora.unpin_tool"))
            for page in pages:
                source = self._aurora_tool_buttons[page]
                remove.addAction(source.icon(), source.text(),
                                 lambda _checked=False, target=page: self._set_aurora_tool_pinned(target, False))
        menu.addSeparator()
        for _, heading, buttons in self._aurora_tool_groups:
            category = submenu(heading.text())
            for page, button in buttons:
                if page in pages or page not in self._PAGE_I18N_KEYS:
                    continue
                action = category.addAction(button.icon(), button.text(),
                                            lambda _checked=False, target=page: self._set_aurora_tool_pinned(target, True))
                action.setEnabled(len(pages) < self._AURORA_PIN_LIMIT)
            category.menuAction().setEnabled(bool(category.actions()) and len(pages) < self._AURORA_PIN_LIMIT)

    def _refresh_aurora_pins(self) -> None:
        pages = self._aurora_pinned_pages
        for place in ("welcome", "tools"):
            row, buttons = getattr(self, f"_aurora_pinned_{place}")
            for slot, button in enumerate(buttons):
                if slot >= len(pages):
                    button.setProperty("auroraPage", None)
                    button.hide()
                    continue
                button.setProperty("auroraPage", pages[slot])
                source = self._aurora_tool_buttons[pages[slot]]
                if button.text() != source.text():
                    button.setText(source.text())
                    button.setAccessibleName(source.text())
                if button.icon().cacheKey() != source.icon().cacheKey():
                    button.setIcon(source.icon())
                button.show()
            row.setVisible(bool(pages) and (place == "welcome" or self._aurora_tools_overview()))

    def _aurora_tools_overview(self) -> bool:
        return self._aurora_tools_categories.checkedId() == 0 and not self._aurora_tools_search.text().strip()

    def _build_aurora_tools_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(26, 18, 26, 0)
        layout.setSpacing(12)
        title = self._reg_i18n(QLabel(self._aurora_text("aurora.tools")), "aurora.tools")
        title.setObjectName("page")
        header = QHBoxLayout()
        heading = QVBoxLayout()
        heading.setSpacing(3)
        heading.addWidget(title)
        key = "aurora.tools_intro"
        intro = self._reg_i18n(QLabel(self._aurora_text(key)), key)
        intro.setObjectName("pageSub")
        intro.setWordWrap(True)
        heading.addWidget(intro)
        header.addLayout(heading, 1)
        self._aurora_tools_count = QLabel()
        self._aurora_tools_count.setObjectName("auroraToolCount")
        header.addWidget(self._aurora_tools_count, 0, Qt.AlignTop)
        layout.addLayout(header)
        search = self._reg_i18n(QLineEdit(), "aurora.tools_search", "placeholder")
        search.setPlaceholderText(self._aurora_text("aurora.tools_search"))
        self._reg_i18n(search, "aurora.tools_search", "accessible")
        search.setAccessibleName(search.placeholderText())
        search.setClearButtonEnabled(True)
        self._aurora_tools_search = search
        search_row = QHBoxLayout()
        search_row.addWidget(search, 1)
        key = "aurora.manage_pins"
        editor = self._reg_i18n(QPushButton(self._aurora_text(key)), key)
        editor.setObjectName("auroraPinEditor")
        editor.setCursor(Qt.PointingHandCursor)
        image = _qicon("pin")
        if image is not None:
            editor.setIcon(image)
        menu = QMenu(editor)
        menu.aboutToShow.connect(lambda: self._populate_aurora_pin_menu(menu))
        editor.setMenu(menu)
        self._aurora_pin_editor = editor
        search_row.addWidget(editor)
        layout.addLayout(search_row)
        categories = FlowLayout(margin=0, spacing=6, center_rows=True)
        self._aurora_tools_categories = QButtonGroup(page)
        filters = [(0, "aurora.tools_all"), (self._AURORA_PIN_FILTER, "aurora.pinned_tools")]
        filters.extend((index, key) for index, (key, _) in enumerate(self._ALL_GROUPS_SPEC, 1))
        for index, key in filters:
            button = self._reg_i18n(QPushButton(self._aurora_text(key)), key)
            button.setObjectName("auroraCategory")
            button.setCheckable(True)
            self._aurora_tools_categories.addButton(button, index)
            categories.addWidget(button)
            if index == self._AURORA_PIN_FILTER:
                self._aurora_pinned_filter = button
        self._aurora_tools_categories.button(0).setChecked(True)
        layout.addLayout(categories)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        content = QWidget()
        listing = QVBoxLayout(content)
        listing.setContentsMargins(0, 0, 10, 0)
        listing.setSpacing(12)
        self._aurora_tool_starters = self._build_aurora_tool_starters()
        listing.addWidget(self._build_aurora_pinned_row("tools"))
        listing.addWidget(self._aurora_tool_starters)
        recent = QFrame()
        recent.setObjectName("auroraToolGroup")
        self._aurora_recent_group = recent
        self._aurora_recent_pages: list[int] = []
        recent_box = QVBoxLayout(recent)
        key = "aurora.tools_recent"
        recent_heading = self._reg_i18n(QLabel(self._aurora_text(key)), key)
        recent_heading.setObjectName("groupTitle")
        recent_box.addWidget(recent_heading)
        recent_flow = FlowLayout(margin=0, spacing=8)
        self._aurora_recent_buttons = []
        for slot in range(4):
            button = QPushButton()
            button.setObjectName("auroraTool")
            button.clicked.connect(lambda _=False, index=slot: self._open_recent_aurora_tool(index))
            recent_flow.addWidget(button)
            self._aurora_recent_buttons.append(button)
        recent_box.addLayout(recent_flow)
        listing.addWidget(recent)
        self._aurora_tool_buttons = {}
        self._aurora_tool_groups = []
        self._aurora_tool_search_cache = {}
        for group_key, pages in self._ALL_GROUPS_SPEC:
            group = QFrame()
            group.setObjectName("auroraToolGroup")
            box = QVBoxLayout(group)
            heading = self._reg_i18n(QLabel(self._aurora_text(group_key)), group_key)
            heading.setObjectName("groupTitle")
            box.addWidget(heading)
            flow = FlowLayout(margin=0, spacing=8)
            buttons = []
            for page_id, icon, fallback in pages:
                if page_id in (self.PAGE_CHAT, self.PAGE_SETTINGS):
                    continue
                key = self._PAGE_I18N_KEYS.get(page_id)
                button = QPushButton(self._aurora_text(key) if key else fallback)
                if key:
                    self._reg_i18n(button, key)
                button.setObjectName("auroraTool")
                image = _qicon(icon)
                if image is not None:
                    button.setIcon(image)
                button.setProperty("auroraPage", page_id)
                button.setContextMenuPolicy(Qt.CustomContextMenu)
                button.customContextMenuRequested.connect(
                    lambda pos, source=button, target=page_id: self._show_aurora_pin_context(source, pos, target))
                button.clicked.connect(lambda _=False, idx=page_id, source=button:
                                       self._open_aurora_tool_route(idx, source))
                for key_code, direction in ((Qt.Key_Up, -1), (Qt.Key_Down, 1), (Qt.Key_Escape, 0)):
                    shortcut = QShortcut(key_code, button)
                    shortcut.setContext(Qt.WidgetShortcut)
                    shortcut.activated.connect(
                        lambda current=button, step=direction: self._step_aurora_tool_focus(current, step))
                for key_code in (Qt.Key_Return, Qt.Key_Enter):
                    shortcut = QShortcut(key_code, button)
                    shortcut.setContext(Qt.WidgetShortcut)
                    shortcut.activated.connect(button.click)
                flow.addWidget(button)
                buttons.append((page_id, button))
                self._aurora_tool_buttons[page_id] = button
            box.addLayout(flow)
            listing.addWidget(group)
            self._aurora_tool_groups.append((group, heading, buttons))
        empty_card = QFrame()
        empty_card.setObjectName("auroraToolGroup")
        self._aurora_tools_empty_card = empty_card
        empty_layout = QVBoxLayout(empty_card)
        empty_layout.setContentsMargins(16, 20, 16, 20)
        self._aurora_tools_empty = self._reg_i18n(
            QLabel(self._aurora_text("aurora.tools_empty")), "aurora.tools_empty")
        self._aurora_tools_empty.setAlignment(Qt.AlignCenter)
        self._aurora_tools_empty.setWordWrap(True)
        empty_layout.addWidget(self._aurora_tools_empty)
        clear_key = "aurora.tools_reset"
        self._aurora_tools_reset = self._reg_i18n(QPushButton(self._aurora_text(clear_key)), clear_key)
        self._aurora_tools_reset.setObjectName("auroraTool")
        self._aurora_tools_reset.clicked.connect(self._recover_aurora_tools_empty)
        empty_layout.addWidget(self._aurora_tools_reset, 0, Qt.AlignHCenter)
        listing.addWidget(empty_card)
        listing.addStretch()
        scroll.setWidget(content)
        layout.addWidget(scroll, 1)
        actions = FlowLayout(margin=0, spacing=8)
        for key, name, handler in (
            ("aurora.classic", "classic", self._set_aurora_classic_menu),
            ("aurora.controls", "controls", lambda visible: self._command_dock.setVisible(visible)),
        ):
            button = self._reg_i18n(QPushButton(self._aurora_text(key)), key)
            button.setObjectName("ghost")
            button.setCheckable(True)
            button.clicked.connect(handler)
            actions.addWidget(button)
            setattr(self, f"_aurora_tools_{name}", button)
        profiles = self._reg_i18n(QPushButton(self._aurora_text("aurora.switch_profile")), "aurora.switch_profile")
        profiles.setObjectName("ghost")
        profile_menu = QMenu(profiles)

        def load_profiles() -> None:
            profile_menu.clear()
            self._populate_profile_menu(profile_menu)

        profile_menu.aboutToShow.connect(load_profiles)
        profiles.setMenu(profile_menu)
        actions.addWidget(profiles)
        layout.addLayout(actions)
        search.textChanged.connect(self._filter_aurora_tools)
        self._aurora_tools_categories.idToggled.connect(
            lambda _index, checked: checked and self._filter_aurora_tools(search.text()))
        search.returnPressed.connect(self._open_single_aurora_tool)
        reset = QShortcut(Qt.Key_Escape, search)
        reset.setContext(Qt.WidgetShortcut)
        reset.activated.connect(self._reset_aurora_tools_search)
        first = QShortcut(Qt.Key_Down, search)
        first.setContext(Qt.WidgetShortcut)
        first.activated.connect(self._focus_first_aurora_tool)
        self._aurora_tools_scroll = scroll
        self._restore_aurora_pins()
        return page

    def _recover_aurora_tools_empty(self) -> None:
        if self._aurora_tools_categories.checkedId() == self._AURORA_PIN_FILTER and not self._aurora_pinned_pages:
            self._aurora_pin_editor.showMenu()
        else:
            self._reset_aurora_tools_search()

    def _reset_aurora_tools_search(self) -> None:
        self._aurora_tools_categories.button(0).setChecked(True)
        self._aurora_tools_search.clear()
        self._aurora_tools_search.setFocus()

    def _focus_aurora_tools(self) -> None:
        self._switch_page(self.PAGE_AURORA_TOOLS)
        self._aurora_tools_search.setFocus()
        self._aurora_tools_search.selectAll()

    def _matching_aurora_tools(self) -> list[QPushButton]:
        return [button for button in self._aurora_tool_buttons.values() if not button.isHidden()]

    def _focus_first_aurora_tool(self) -> None:
        matches = self._matching_aurora_tools()
        if matches:
            matches[0].setFocus(Qt.ShortcutFocusReason)
            self._aurora_tools_scroll.ensureWidgetVisible(matches[0])
        else:
            self._aurora_tools_reset.setFocus(Qt.ShortcutFocusReason)

    def _step_aurora_tool_focus(self, current: QPushButton, step: int) -> None:
        matches = self._matching_aurora_tools()
        if not step or current not in matches or matches.index(current) + step < 0:
            self._aurora_tools_search.setFocus(Qt.ShortcutFocusReason)
            return
        index = min(len(matches) - 1, matches.index(current) + step)
        button = matches[index]
        button.setFocus(Qt.ShortcutFocusReason)
        self._aurora_tools_scroll.ensureWidgetVisible(button)

    def _open_single_aurora_tool(self) -> None:
        matches = self._matching_aurora_tools()
        if len(matches) == 1:
            matches[0].click()
        elif matches:
            self._focus_first_aurora_tool()

    def _filter_aurora_tools(self, query: str) -> None:
        words = catalog_search_text(query).split()
        count = 0
        category = self._aurora_tools_categories.checkedId()
        pinned_only = category == self._AURORA_PIN_FILTER
        self._aurora_tool_starters.setVisible(category == 0 and not words)
        for index, (group, heading, buttons) in enumerate(self._aurora_tool_groups, start=1):
            in_category = pinned_only or category in (0, index)
            visible = False
            for page_id, button in buttons:
                match = in_category and (not pinned_only or page_id in self._aurora_pinned_pages)
                if match and words:
                    starter = self._aurora_starter_buttons.get(page_id)
                    action = starter.text() if starter is not None else ""
                    captions = (heading.text(), button.text(), action)
                    cached = self._aurora_tool_search_cache.get(page_id)
                    if cached is None or cached[0] != captions:
                        cached = captions, catalog_search_text(" ".join(captions))
                        self._aurora_tool_search_cache[page_id] = cached
                    match = all(word in cached[1] for word in words)
                if button.isHidden() == match:
                    button.setVisible(match)
                visible |= match
                count += int(match)
            group.setVisible(visible)
        self._aurora_tools_count.setText(f"{count} / {len(self._aurora_tool_buttons)}")
        no_pins = pinned_only and not self._aurora_pinned_pages
        self._aurora_tools_empty.setText(self._aurora_text("aurora.pins_empty" if no_pins else "aurora.tools_empty"))
        self._aurora_tools_reset.setText(self._aurora_text("aurora.manage_pins" if no_pins else "aurora.tools_reset"))
        self._aurora_tools_empty.setVisible(count == 0)
        self._aurora_tools_empty_card.setVisible(count == 0)
        self._refresh_recent_aurora_tools()
        self._refresh_aurora_pins()
        self._sync_aurora_section_pin()

    def _open_recent_aurora_tool(self, index: int) -> None:
        if index < len(self._aurora_recent_pages):
            self._open_aurora_tool_route(self._aurora_recent_pages[index], self._aurora_recent_buttons[index])

    def _remember_aurora_tool(self, page: int) -> None:
        if page not in getattr(self, "_aurora_tool_buttons", {}):
            return
        self._aurora_recent_pages = [page, *[p for p in self._aurora_recent_pages if p != page]][:4]
        self._refresh_recent_aurora_tools()

    def _refresh_recent_aurora_tools(self) -> None:
        pages = self._aurora_recent_pages
        for index, button in enumerate(self._aurora_recent_buttons):
            if index < len(pages):
                button.setProperty("auroraPage", pages[index])
                source = self._aurora_tool_buttons[pages[index]]
                if button.text() != source.text():
                    button.setText(source.text())
                icon = source.icon()
                if button.icon().cacheKey() != icon.cacheKey():
                    button.setIcon(icon)
                button.show()
            else:
                button.setProperty("auroraPage", None)
                button.hide()
        self._aurora_recent_group.setVisible(
            bool(pages) and self._aurora_tools_overview())

    def _build_aurora_navigation(self) -> QWidget:
        dock = QFrame()
        dock.setObjectName("auroraDock")
        layout = QHBoxLayout(dock)
        layout.setContentsMargins(14, 7, 14, 7)
        self._aurora_buttons = {}
        for name, key, icon, callback in (
            ("chat", "nav.chat", "chat", self._focus_aurora_chat),
            ("tools", "aurora.tools", "puzzle", self._focus_aurora_tools),
            ("settings", "nav.settings", "settings", lambda: self._switch_page(self.PAGE_SETTINGS)),
        ):
            button = self._reg_i18n(QToolButton(), key)
            button.setText(self._aurora_text(key))
            button.setToolButtonStyle(Qt.ToolButtonTextUnderIcon)
            icon_px = round(22 * max(.8, min(1.4, self._ui_scale / 100)))
            button.setIconSize(QSize(icon_px, icon_px))
            button.setCheckable(True)
            icon_value = _qicon(icon, 32)
            if icon_value is not None:
                button.setIcon(icon_value)
            button.clicked.connect(callback)
            if name == "tools":
                button.setToolTip("Ctrl+Shift+K")
            self._aurora_buttons[name] = button
            layout.addWidget(button)
        return dock

    def _build_aurora_section_path(self) -> QWidget:
        path = QWidget()
        self._aurora_section_path = path
        row = QHBoxLayout(path)
        row.setContentsMargins(22, 8, 22, 0)
        row.setSpacing(10)
        key = "aurora.tools"
        back = self._reg_i18n(QPushButton(self._aurora_text(key)), key)
        self._aurora_section_back = back
        back.setObjectName("auroraTool")
        icon = _qicon("arrow-left")
        if icon is not None:
            back.setIcon(icon)
        back.clicked.connect(self._back_from_aurora_tool)
        row.addWidget(back)
        self._aurora_section_name = QLabel()
        self._aurora_section_name.setObjectName("navGroup")
        row.addWidget(self._aurora_section_name, 1)
        pin = QPushButton()
        pin.setObjectName("auroraTool")
        pin.setCursor(Qt.PointingHandCursor)
        icon = _qicon("pin")
        if icon is not None:
            pin.setIcon(icon)
        pin.clicked.connect(self._toggle_aurora_section_pin)
        self._aurora_section_pin = pin
        row.addWidget(pin)
        path.hide()
        return path

    def _sync_aurora_section_path(self, page: int) -> None:
        path = getattr(self, "_aurora_section_path", None)
        if path is None:
            return
        self._aurora_section_page = page
        key = self._PAGE_I18N_KEYS.get(page)
        show = key is not None and page not in (self.PAGE_CHAT, self.PAGE_SETTINGS)
        if show:
            self._aurora_section_name.setText(self._aurora_text(key))
            route = getattr(self, "_aurora_tool_return", None)
            self._aurora_section_back.setText(self._aurora_text("aurora.start" if route and route.welcome else "aurora.tools"))
        self._sync_aurora_section_pin()
        path.setVisible(show)

    def _sync_aurora_section_pin(self) -> None:
        button = getattr(self, "_aurora_section_pin", None)
        if button is None:
            return
        page = getattr(self, "_aurora_section_page", None)
        pages = getattr(self, "_aurora_pinned_pages", [])
        eligible = page in getattr(self, "_aurora_tool_buttons", {})
        pinned = page in pages
        enabled = pinned or len(pages) < self._AURORA_PIN_LIMIT
        key = "aurora.unpin_tool" if pinned else "aurora.pin_tool"
        button.setText(self._aurora_text(key))
        button.setVisible(eligible)
        button.setEnabled(enabled)
        button.setToolTip("" if enabled else self._aurora_text("aurora.pins_tip").format(count=self._AURORA_PIN_LIMIT))

    def _toggle_aurora_section_pin(self) -> None:
        page = getattr(self, "_aurora_section_page", None)
        if page in self._aurora_tool_buttons:
            self._set_aurora_tool_pinned(page, page not in self._aurora_pinned_pages)

    def _sync_aurora_navigation(self, page: int) -> None:
        self._sync_aurora_section_path(page)
        buttons = getattr(self, "_aurora_buttons", {})
        target = ("chat" if page in (self.PAGE_AURORA, self.PAGE_CHAT)
                  else "settings" if page == self.PAGE_SETTINGS else "tools")
        for name, button in buttons.items():
            button.setChecked(name == target)

    def _aurora_tools_menu(self) -> QMenu:
        menu = QMenu(self)
        # Retain Python wrappers while the owning popup is alive. PySide may
        # otherwise collect temporary menu wrappers and invalidate their actions.
        menu._aurora_submenus = []
        for group_key, pages in self._ALL_GROUPS_SPEC:
            submenu = QMenu(self._aurora_text(group_key), menu)
            menu.addMenu(submenu)
            menu._aurora_submenus.append(submenu)
            for page, icon, label in pages:
                if page in (self.PAGE_CHAT, self.PAGE_SETTINGS):
                    continue
                key = self._PAGE_I18N_KEYS.get(page)
                action = QAction(self._aurora_text(key) if key else label, submenu)
                submenu.addAction(action)
                icon_value = _qicon(icon)
                if icon_value is not None:
                    action.setIcon(icon_value)
                action.setData(page)
                action.setCheckable(True)
                action.setChecked(page == self.stack.currentIndex())
                action.triggered.connect(lambda checked=False, idx=page: self._switch_page(idx))
        profile = QMenu(self._aurora_text("aurora.switch_profile"), menu)
        menu.addMenu(profile)
        menu._aurora_submenus.append(profile)
        self._populate_profile_menu(profile)
        classic = menu.addAction(self._aurora_text("aurora.classic"))
        classic.setCheckable(True)
        classic.setChecked(not self._sidebar_widget.isHidden())
        classic.toggled.connect(self._set_aurora_classic_menu)
        commands = menu.addAction(self._aurora_text("aurora.controls"))
        commands.setCheckable(True)
        commands.setChecked(not self._command_dock.isHidden())
        commands.toggled.connect(self._command_dock.setVisible)
        return menu

    def _set_aurora_classic_menu(self, visible: bool) -> None:
        self._sidebar_widget.setVisible(visible)
        self._refresh_subtab_bar(self.stack.currentIndex())

    def _open_aurora_tools(self) -> None:
        self._sync_aurora_navigation(self.stack.currentIndex())
        button = self._aurora_buttons["tools"]
        if getattr(self, "_aurora_open_menu", None) is not None:
            self._aurora_open_menu.close()
            return
        menu = self._aurora_tools_menu()
        self._aurora_open_menu = menu

        def clear_menu() -> None:
            self._aurora_open_menu = None
            menu.deleteLater()

        menu.aboutToHide.connect(clear_menu)
        menu.popup(button.mapToGlobal(QPoint(0, -menu.sizeHint().height())))
        if menu.actions():
            menu.setActiveAction(menu.actions()[0])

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

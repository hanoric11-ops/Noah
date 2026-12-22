"""Window geometry and responsive home-layout mixin for the desktop panel."""
from __future__ import annotations

import time

from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QBoxLayout, QGridLayout,
    QTextBrowser, QLineEdit, QPushButton, QLabel, QCheckBox, QProgressBar,
    QComboBox, QCompleter, QFormLayout, QMessageBox, QPlainTextEdit, QGroupBox,
    QSystemTrayIcon, QMenu, QStackedWidget, QFrame, QListWidget,
    QListWidgetItem, QScrollArea, QSizeGrip, QInputDialog, QDialog,
    QFileDialog, QTreeView, QFileSystemModel, QSplitter, QHeaderView, QLayout,
    QSizePolicy, QSlider, QSpinBox, QTabWidget,
)

from PySide6.QtCore import (Qt, Signal, QObject, QTimer, QPoint, QEvent, QUrl,
                            QDir, QRect, QPointF, QRectF, QSize, QStandardPaths)

from noah import config as cfgmod
from noah.ui.panel_helpers import _edge_flags, _ht_code

class _PanelWindowMixin:
    """Window events, resize affordances, geometry persistence and home reflow."""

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
        if obj is getattr(self, "_chat_panel", None) and ev.type() == QEvent.Resize:
            self._reflow_aurora_chat_actions(ev.size().width())
            if getattr(self, "chat_split", None) is not None:
                self._relayout_chat_split()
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


    def _install_resize_fallback(self, obj) -> None:
        obj.setMouseTracking(True)
        obj.installEventFilter(self)

    def _apply_resize(self, gpos: QPoint) -> None:
        """Тянем край/угол: пересчитываем геометрию окна."""
        e = self._resize_edges
        g = QRect(self._resize_geo)
        dx = gpos.x() - self._resize_start.x()
        dy = gpos.y() - self._resize_start.y()
        minw, minh = self.minimumWidth(), self.minimumHeight()
        if "r" in e:
            g.setRight(max(g.left() + minw, g.right() + dx))
        if "b" in e:
            g.setBottom(max(g.top() + minh, g.bottom() + dy))
        if "l" in e:
            new_left = g.left() + dx
            if g.right() - new_left + 1 < minw:
                new_left = g.right() - minw + 1
            g.setLeft(new_left)
        if "t" in e:
            new_top = g.top() + dy
            if g.bottom() - new_top + 1 < minh:
                new_top = g.bottom() - minh + 1
            g.setTop(new_top)
        self.setGeometry(g)

    def _toggle_maximize(self) -> None:
        if self.isMaximized():
            self.showNormal()
        else:
            self.showMaximized()

    def _on_title_close(self) -> None:
        self.close()

    def _restore_geometry(self) -> None:
        geo = self.cfg.get("ui", {}).get("window") or {}
        try:
            w, h = int(geo.get("w", 1240)), int(geo.get("h", 800))
        except Exception:
            w, h = 1240, 800
        # v0.8.0 «масштабирование»: окно никогда не больше экрана — раньше при
        # маленьком мониторе терялась часть интерфейса
        try:
            scr = self.screen().availableGeometry()
            w = min(w, int(scr.width() * 0.96))
            h = min(h, int(scr.height() * 0.94))
        except Exception:
            pass
        self.resize(w, h)
        if geo.get("max"):
            self.setWindowState(Qt.WindowMaximized)
        # v0.9.3: минимальный размер растёт вместе с масштабом интерфейса —
        # при 125% контента физически больше, и жёсткий минимум 860px
        # снова приводил к обрезанию разделов
        sc = max(0.8, float(getattr(self, "_ui_scale", 100)) / 100.0)
        self.setMinimumSize(int(860 * sc), int(560 * sc))

    def _remember_geometry(self) -> None:
        """Запомнить размер окна и видимость панелей при закрытии.

        ФИКС v0.9.18 (повторное «знакомство» при перезапуске): раньше здесь
        сохранялась УСТАРЕВШАЯ копия self.cfg из момента старта панели — и
        она затирала всё, что ядро записало на диск за это время (в т.ч.
        флаг wizard_done анкеты). Теперь берём СВЕЖИЙ конфиг с диска,
        дописываем только геометрию окна и сохраняем.
        """
        try:
            fresh = cfgmod.load()
            fresh.setdefault("ui", {})["window"] = {
                "w": self.width(), "h": self.height(), "max": self.isMaximized()}
            for key, widget_name in (("aurora_chat_history", "chat_side"),
                                     ("classic_navigation", "_sidebar_widget"),
                                     ("auxiliary_controls", "_command_dock")):
                widget = getattr(self, widget_name, None)
                if widget is not None:
                    fresh["ui"][key] = not widget.isHidden()
            cfgmod.save(fresh)
        except Exception:
            pass

    def _aurora_search_routes(self):
        return (
            ("chat.history_group", "chat", self._focus_aurora_history),
            ("aurora.transcript_search", "chat", lambda: self._search_in_page(
                self.PAGE_CHAT, self._focus_aurora_transcript_search)),
            ("aurora.files_idle", "folder", lambda: self._search_in_page(
                self.PAGE_FILES, self._focus_files_search)),
            ("aurora.tools_search", "list", self._focus_aurora_tools),
            ("aurora.search_reminder", "timer", lambda: self._open_reminder_from_search(0)),
            ("aurora.search_archive", "timer", lambda: self._open_reminder_from_search(1)),
            ("aurora.search_settings", "settings", lambda: self._search_in_page(
                self.PAGE_SETTINGS, self._focus_settings_search)),
            *((key, icon, lambda key=key: self._search_in_page(
                self.PAGE_SETTINGS, self._settings_starter_buttons[key].click))
              for key, icon in (("aurora.settings_look", "eye"), ("aurora.settings_audio", "mic"),
                                ("aurora.settings_privacy", "lock"))
              if key in self._settings_starter_buttons),
            ("aurora.search_compose", "chat", self._focus_aurora_chat),
            ("aurora.search_address", "folder", lambda: self._search_in_page(
                self.PAGE_FILES, self._fs_focus_address)),
            *((f"aurora.search_{name}", icon, lambda page=page, field=field:
                self._search_in_page(page, lambda: self._focus_search_field(field)))
              for name, icon, page, field in (
                  ("contact", "users", self.PAGE_CONTACTS, self.ct_name),
                  ("project", "folder", self.PAGE_PROJECTS, self.pr_name),
                  ("fact", "brain", self.PAGE_MIND, self.mind_note_text),
                  ("idea", "sparkle", self.PAGE_MIND, self.mind_idea_text),
                  ("studio", "sparkle", self.PAGE_STUDIO, self.studio_prompt),
                  ("activity", "list", self.PAGE_LOG, self._activity_search),
                  ("policies", "settings", self.PAGE_ACTIONS, self.actions_filter),
              )),
            ("aurora.settings_name", "users", lambda: self._search_in_page(
                self.PAGE_SETTINGS, self._settings_starter_buttons["aurora.settings_name"].click)),
        )

    def _search_in_page(self, page, focus) -> None:
        self._switch_page(page)
        focus()

    @staticmethod
    def _focus_search_field(field) -> None:
        from PySide6.QtWidgets import QScrollArea

        field.setFocus(Qt.ShortcutFocusReason)
        parent = field.parentWidget()
        while parent is not None:
            if isinstance(parent, QScrollArea):
                parent.ensureWidgetVisible(field)
                break
            parent = parent.parentWidget()

    def _open_reminder_from_search(self, tab: int) -> None:
        self._switch_page(self.PAGE_REMIND)
        self._reminder_tabs.setCurrentIndex(tab)
        target = self.rem_text if tab == 0 else self._reminder_tabs.tabBar()
        target.setFocus(Qt.ShortcutFocusReason)

    def _inspect_action_from_search(self, name: str) -> None:
        self._switch_page(self.PAGE_ACTIONS)
        self.actions_filter.setText(name)
        for index in range(self.actions_list.count()):
            item = self.actions_list.item(index)
            if item.data(Qt.UserRole) == name:
                self.actions_list.setCurrentItem(item)
                break
        self.actions_filter.setFocus(Qt.ShortcutFocusReason)
        self.actions_filter.selectAll()

    def _focus_search(self) -> None:
        self.titlebar.set_aurora_landing(False)
        search = self.titlebar.search
        if search.hasFocus():
            self.titlebar._on_search(search.text())
        else:
            search.setFocus(Qt.ShortcutFocusReason)
        search.selectAll()

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        # v0.9.2: НИ ОДИН раздел больше не прячется при изменении размера
        # (просьба хозяина: «проверь все разделы, чтобы так не делали»).
        # v0.9.3: перестроение по свободному месту для ВСЕХ сеток Главной —
        # карточки статистики, «память+система» и нижняя сетка плавно
        # меняют раскладку вместо того, чтобы обрезаться.
        if getattr(self, "_home_outer_box", None) is not None:
            self._reflow_home_outer()
        if getattr(self, "_stat_grid", None) is not None:
            self._reflow_home_grids()
        if getattr(self, "_avp_grid", None) is not None:
            self._relayout_avatar_page()
            self._relayout_avatar_gallery()
        if getattr(self, "_mem_stat_grid", None) is not None:
            self._reflow_memory_grids()
        if getattr(self, "chat_split", None) is not None:
            self._relayout_chat_split()
        if getattr(self, "_banner", None) is not None and self._banner.isVisible():
            self._banner.move(self._banner_x(self._banner.width()), self._banner_y())

    def _reflow_home_outer(self) -> None:
        box = getattr(self, "_home_outer_box", None)
        right = getattr(self, "_home_right", None)
        left = getattr(self, "_home_left", None)
        if box is None or right is None:
            return
        side = self._sidebar_widget.width() if getattr(self, "_sidebar_widget", None) is not None else 0
        avail = max(0, self.width() - side - 36)
        stacked = avail < 600
        want_dir = QBoxLayout.TopToBottom if stacked else QBoxLayout.LeftToRight
        if box.direction() != want_dir:
            box.setDirection(want_dir)
            if stacked:
                right.setMinimumWidth(0)
                right.setMaximumWidth(16777215)
                right.setMinimumHeight(136)
                right.setMaximumHeight(215)
                if left is not None:
                    left.setMinimumWidth(0)
                    left.setMinimumHeight(260)
            else:
                right.setMinimumWidth(274)
                right.setMaximumWidth(356)
                right.setMinimumHeight(0)
                right.setMaximumHeight(16777215)
                if left is not None:
                    left.setMinimumWidth(280)
                    left.setMinimumHeight(0)

    def _home_est_viewport(self) -> int:
        """Сколько ширины реально доступно центральной колонке Главной."""
        side = self._sidebar_widget.width() \
            if getattr(self, "_sidebar_widget", None) is not None else 0
        box = getattr(self, "_home_outer_box", None)
        stacked = (box is not None and box.direction() == QBoxLayout.TopToBottom)
        right = 0 if stacked else (
            self._home_right.width() if getattr(self, "_home_right", None) is not None else 0
        )
        return max(0, self.width() - side - right - 64)

    def _grid_set_cols(self, grid: QGridLayout, widgets: list, cols: int,
                       stretch_rows: bool = True) -> None:
        """Переложить карточки в сетке на cols колонок (без скрытий)."""
        if grid.property("cols") == cols:
            return
        grid.setProperty("cols", cols)
        while grid.count():
            grid.takeAt(0)
        for i, w in enumerate(widgets):
            grid.addWidget(w, i // cols, i % cols)
        nrows = (len(widgets) + cols - 1) // cols
        for r in range(nrows):
            grid.setRowStretch(r, 1 if stretch_rows else 0)
        for c in range(max(4, cols)):
            grid.setColumnStretch(c, 1 if c < cols else 0)

    def _reflow_home_grids(self) -> None:
        """Главная подстраивает раскладку под свободное место окна:
        • 4 карточки статистики — в ряд на широком, 2×2 на узком, столбик на очень узком;
        • «Память + Система» — рядом или стопкой;
        • нижняя сетка (диалоги/напоминания/действия/карта) — 2×2 или стопкой.
        Пороги считаются по ФАКТИЧЕСКИМ минимумам карточек, поэтому работают
        при любом масштабе интерфейса (90–125%). Гистерезис ±16 px, чтобы
        раскладка не дёргалась на границе."""
        est = self._home_est_viewport()

        def minw(wdg) -> int:
            return wdg.minimumSizeHint().width()

        # --- карточки статистики (атрибут _stat_wide ждут смоук-тесты: True = 4-в-ряд)
        cards = self._stat_cards
        need4 = sum(minw(c) for c in cards) + 3 * 12 + 8
        half = (max(minw(cards[0]) + minw(cards[2]),
                    minw(cards[1]) + minw(cards[3])) + 12 + 8)
        if self._stat_wide is None:
            wide = est >= need4
        else:
            wide = self._stat_wide
            if wide and est < need4 - 16:
                wide = False
            elif not wide and est >= need4 + 16:
                wide = True
        if wide != self._stat_wide:
            self._stat_wide = wide
        cols = 4 if wide else (2 if est >= half else 1)
        self._grid_set_cols(self._stat_grid, cards, cols, stretch_rows=False)
        # --- память + система
        row2_need = sum(minw(c) for c in self._row2_cards) + 12 + 8
        self._grid_set_cols(self._row2_grid, self._row2_cards,
                            2 if est >= row2_need else 1)
        # --- живые виджеты Командного центра (Медиа / Задачи / Погода)
        hw_cards = getattr(self, "_home_widgets_cards", [])
        if hw_cards and hasattr(self, "_home_widgets_grid"):
            hw_need3 = sum(minw(c) for c in hw_cards) + 2 * 12 + 8
            self._grid_set_cols(self._home_widgets_grid, hw_cards,
                                3 if est >= hw_need3 else 1, stretch_rows=False)
        # --- нижняя сетка (col0 = диалоги+действия, col1 = напоминания+карта)
        g2 = self._grid2_cards
        g2_need = (max(minw(g2[0]) + minw(g2[2]),
                       minw(g2[1]) + minw(g2[3])) + 12 + 8)
        self._grid_set_cols(self._grid2, g2, 2 if est >= g2_need else 1)

    def _reflow_stat_cards(self) -> None:
        """Совместимость: старое имя метода перестроения карточек."""
        self._reflow_home_grids()

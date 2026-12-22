"""Panel mixin for files screens and workflows."""
from __future__ import annotations

from noah.ui.panel_helpers import (
    _EDGE_M, _edge_flags, _ht_code, greet_word, make_tray_icon, sphere_pixmap,
    FlowLayout, _qicon, _WheelGuard, _fit_combo_popup, _no_wheel,
    _LazyRequests, requests, STATE_LABELS, RISK_LABELS,
)

from html import escape
from pathlib import Path
from uuid import uuid4

from noah.project_folders import project_folder_path
from noah.ui.settings_search import catalog_search_text
from itertools import count
from os.path import normpath
from PySide6.QtGui import QKeySequence, QShortcut

from PySide6.QtCore import (Qt, Signal, QObject, QTimer, QPoint, QEvent, QUrl,
                            QDir, QRect, QPointF, QRectF, QSize, QStandardPaths)

from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QBoxLayout, QGridLayout,
    QTextBrowser, QLineEdit, QPushButton, QLabel, QCheckBox, QProgressBar,
    QComboBox, QCompleter, QFormLayout, QMessageBox, QPlainTextEdit, QGroupBox,
    QSystemTrayIcon, QMenu, QStackedWidget, QFrame, QListWidget,
    QListWidgetItem, QScrollArea, QSizeGrip, QInputDialog, QDialog,
    QFileDialog, QTreeView, QFileSystemModel, QSplitter, QHeaderView, QLayout,
    QSizePolicy, QSlider, QSpinBox, QTabWidget,
)

_FILES_REQUESTS = count(1)
_EXPLORER_HISTORY_LIMIT = 64


class _ExplorerModel(QFileSystemModel):
    _keys = ("name", "size", "type", "modified")

    def __init__(self, panel):
        super().__init__(panel)
        self._translate = panel._aurora_text

    def headerData(self, section, orientation, role=Qt.DisplayRole):  # noqa: N802
        if orientation == Qt.Horizontal and role == Qt.DisplayRole and 0 <= section < len(self._keys):
            return self._translate("aurora.files_" + self._keys[section])
        return super().headerData(section, orientation, role)

    def data(self, index, role=Qt.DisplayRole):
        if role == Qt.ToolTipRole and index.isValid():
            if index.column() == 0:
                return self.filePath(index)
            return super().data(index, Qt.DisplayRole)
        return super().data(index, role)

    def refresh_headers(self) -> None:
        self.headerDataChanged.emit(Qt.Horizontal, 0, len(self._keys) - 1)


class _ExplorerPage(QWidget):
    viewport_changed = Signal()

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self.viewport_changed.emit()


class _ExplorerLineEdit(QLineEdit):
    def keyPressEvent(self, event) -> None:  # noqa: N802
        if event.key() in (Qt.Key_Return, Qt.Key_Enter):
            self.returnPressed.emit()
            event.accept()
            return
        super().keyPressEvent(event)


class _PanelFilesMixin:
    """Feature-specific panel handlers; state remains owned by Panel."""

    def _projects_page(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(22, 20, 22, 20)
        v.setSpacing(12)
        cap = QLabel("Проекты")
        cap.setObjectName("page")
        v.addWidget(cap)
        sub = QLabel("Раздел для разработчиков: добавьте папки с кодом или рабочие каталоги — "
                     "и открывайте их одной кнопкой или фразой «открой проект Имя». Ной открывает "
                     "папку мгновенно, без обхода диска. Также работают «мои проекты» в чате.")
        sub.setObjectName("pageSub")
        sub.setWordWrap(True)
        v.addWidget(sub)

        card = self._card()
        cv = QVBoxLayout(card)
        cv.setContentsMargins(16, 14, 16, 14)
        cv.setSpacing(8)
        cv.addWidget(self._card_title("Мои проекты"))
        self._project_query = QLineEdit()
        self._project_query.setPlaceholderText("Название, путь или заметка")
        self._project_query.setAccessibleName(self._project_query.placeholderText())
        self._project_query.setClearButtonEnabled(True)
        cv.addWidget(self._project_query)
        self._project_missing = QCheckBox("Только недоступные папки")
        cv.addWidget(self._project_missing)
        self._project_summary = QLabel("Проектов пока нет")
        self._project_summary.setObjectName("pageSub")
        cv.addWidget(self._project_summary)
        self.projects_list = QListWidget()
        self.projects_list.setMinimumHeight(110)
        self.projects_list.setMaximumHeight(200)
        self.projects_list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.projects_list.setTextElideMode(Qt.ElideMiddle)
        self.projects_list.itemActivated.connect(lambda _item: self._project_open())
        cv.addWidget(self.projects_list, 1)
        row = FlowLayout(spacing=8)
        self._project_open_button = QPushButton("Открыть папку")
        self._project_edit_button = QPushButton("Редактировать")
        self._project_copy_button = QPushButton("Копировать путь")
        self._project_delete_button = QPushButton("Удалить запись")
        self._project_delete_button.setObjectName("danger")
        refresh = QPushButton("Проверить папки")
        for button, callback in (
            (self._project_open_button, self._project_open),
            (self._project_edit_button, self._project_edit),
            (self._project_copy_button, self._project_copy),
            (refresh, self._project_refresh_folders),
            (self._project_delete_button, self._project_delete),
        ):
            button.clicked.connect(callback)
            row.addWidget(button)
        cv.addLayout(row)
        v.addWidget(card, 1)

        form = self._card()
        fv = QFormLayout(form)
        fv.setContentsMargins(16, 12, 16, 12)
        self._project_form = form
        self._project_mode = QLabel("Новый проект")
        self._project_mode.setObjectName("groupTitle")
        self._project_mode.setTextFormat(Qt.PlainText)
        self._project_mode.setWordWrap(True)
        fv.addRow(self._project_mode)
        self.pr_name = QLineEdit()
        self.pr_name.setMaxLength(80)
        self.pr_name.setPlaceholderText("Имя проекта (например, «Ной»)")
        prow = QHBoxLayout()
        self.pr_path = QLineEdit()
        self.pr_path.setMaxLength(400)
        self.pr_path.setPlaceholderText("Путь к папке: C:\\projects\\noah")
        b_pick = QPushButton("Выбрать…")
        b_pick.setObjectName("ghost")
        b_pick.setCursor(Qt.PointingHandCursor)
        b_pick.clicked.connect(self._project_pick)
        prow.addWidget(self.pr_path, 1)
        prow.addWidget(b_pick)
        self.pr_note = QLineEdit()
        self.pr_note.setMaxLength(200)
        self.pr_note.setPlaceholderText("Заметка (необязательно)")
        fv.addRow("Имя:", self.pr_name)
        fv.addRow("Путь:", prow)
        fv.addRow("Заметка:", self.pr_note)
        row2 = FlowLayout(spacing=8)
        self._project_save = QPushButton("Добавить проект")
        self._project_save.clicked.connect(self._project_add_clicked)
        self._project_cancel = QPushButton("Отменить редактирование")
        self._project_cancel.clicked.connect(self._project_cancel_edit)
        row2.addWidget(self._project_save)
        row2.addWidget(self._project_cancel)
        fv.addRow(row2)
        v.addWidget(form)
        self.projects_result = QLabel("")
        self.projects_result.setObjectName("pageSub")
        self.projects_result.setWordWrap(True)
        self.projects_result.setTextFormat(Qt.PlainText)
        v.addWidget(self.projects_result)
        self._project_pending = None
        self._project_editing = None
        self._project_original = ("", "", "")
        self._project_folders = {}
        self._project_timer = QTimer(w)
        self._project_timer.setSingleShot(True)
        self._project_timer.timeout.connect(self._project_timeout)
        self._project_query.textChanged.connect(self._render_projects)
        self._project_missing.toggled.connect(self._render_projects)
        self.projects_list.currentItemChanged.connect(self._sync_project_controls)
        self._sync_project_controls()
        self._project_scroll = self._scroll_page(w)
        return self._project_scroll

    def _fill_projects(self, items: list[dict]) -> None:
        self._projects_cache = items
        self._project_refresh_folders()

    def _project_refresh_folders(self) -> None:
        self._project_folders = {item["id"]: project_folder_path(item.get("path"))
                                 for item in self._projects_cache}
        self._render_projects()

    def _render_projects(self, *_args) -> None:
        current = self._project_current()
        self.projects_list.clear()
        words = catalog_search_text(self._project_query.text()).split()
        icon = _qicon("folder")
        for project in self._projects_cache:
            available = bool(self._project_folders.get(project["id"]))
            label = " — ".join(str(project.get(key) or "") for key in ("name", "path", "note"))
            if (available and self._project_missing.isChecked()) or not all(
                word in catalog_search_text(label) for word in words
            ):
                continue
            status = "Папка доступна" if available else "Папка недоступна"
            item = QListWidgetItem(f"{project['name']} · {status}\n{project['path']}")
            if icon is not None:
                item.setIcon(icon)
            item.setData(Qt.UserRole, project["id"])
            item.setToolTip(f"<span>{escape(label)}</span>")
            self.projects_list.addItem(item)
            if current and current["id"] == project["id"]:
                self.projects_list.setCurrentItem(item)
        total = len(self._projects_cache)
        count = self.projects_list.count()
        self._project_summary.setText("Проектов пока нет" if not total else
                                      "Нет подходящих проектов" if not count else f"Показано: {count} из {total}")
        self._sync_project_controls()

    def _sync_project_controls(self, *_args) -> None:
        current = self._project_current()
        idle = self._project_pending is None
        self._project_open_button.setEnabled(bool(current and self._project_folders.get(current["id"])))
        self._project_edit_button.setEnabled(bool(current) and idle)
        self._project_delete_button.setEnabled(bool(current) and idle)
        self._project_copy_button.setEnabled(bool(current))
        self._project_save.setEnabled(idle)
        editing = self._project_editing is not None
        self._project_save.setText("Сохранить изменения" if editing else "Добавить проект")
        self._project_cancel.setVisible(editing)
        self._project_cancel.setEnabled(idle)

    def _project_values(self) -> tuple[str, str, str]:
        return self.pr_name.text(), self.pr_path.text(), self.pr_note.text()

    def _project_reset_editor(self) -> None:
        self._project_editing = None
        self._project_original = ("", "", "")
        for field in (self.pr_name, self.pr_path, self.pr_note):
            field.clear()
        self._project_mode.setText("Новый проект")
        self._sync_project_controls()

    def _reset_projects_for_profile(self) -> None:
        self._project_timer.stop()
        self._project_pending = None
        self._projects_cache = []
        self._project_query.clear()
        self._project_missing.setChecked(False)
        self.projects_result.clear()
        self._project_reset_editor()
        self._project_refresh_folders()

    def _project_discard_allowed(self) -> bool:
        return self._project_values() == self._project_original or QMessageBox.question(
            self, "Проекты", "Отменить несохранённые изменения?",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
        ) == QMessageBox.Yes

    def _project_cancel_edit(self) -> None:
        if self._project_pending is None and self._project_discard_allowed():
            self._project_reset_editor()
            self.projects_result.clear()

    def _project_edit(self) -> None:
        project = self._project_current()
        if not project or self._project_pending is not None or project["id"] == self._project_editing:
            return
        profile = self._profile_v
        if not self._project_discard_allowed() or profile != self._profile_v:
            return
        self._project_editing = project["id"]
        for field, key in ((self.pr_name, "name"), (self.pr_path, "path"), (self.pr_note, "note")):
            field.setText(str(project.get(key) or ""))
        self._project_original = self._project_values()
        self._project_mode.setText(f"Редактирование: {self.pr_name.text()}")
        self.projects_result.clear()
        self._sync_project_controls()
        self.pr_name.setFocus()
        self._project_scroll.ensureWidgetVisible(self._project_form, 0, 8)

    def _project_pick(self) -> None:
        profile = self._profile_v
        directory = QFileDialog.getExistingDirectory(self, "Папка проекта", project_folder_path(self.pr_path.text()) or "")
        if directory and profile == self._profile_v:
            if len(directory) > self.pr_path.maxLength():
                self.projects_result.setText("Путь слишком длинный для карточки проекта.")
                return
            self.pr_path.setText(directory)
            if not self.pr_name.text().strip():
                self.pr_name.setText(Path(directory).name)

    def _project_add_clicked(self) -> None:
        if self._project_pending is not None:
            return
        draft = self._project_values()
        name, path, note = (value.strip() for value in draft)
        if not name or not path:
            self.projects_result.setText("Нужны имя проекта и путь к папке.")
            return
        unchanged_path = self._project_editing is not None and path == self._project_original[1]
        if not unchanged_path and not project_folder_path(path):
            self.projects_result.setText("Укажите существующую папку, используя полный путь.")
            self.pr_path.setFocus()
            return
        payload = {"type": "projects.add", "name": name, "path": path, "note": note, "strict": True}
        if self._project_editing is not None:
            payload["id"] = self._project_editing
        self._send_project_change(payload, draft)

    def _send_project_change(self, payload, draft=None) -> None:
        rid = uuid4().hex
        self._project_pending = (rid, payload.get("id"), draft)
        self._sync_project_controls()
        self._project_timer.start(15_000)
        self.projects_result.setText("Сохраняем изменения…")
        self.bus.send({**payload, "rid": rid, "profile": self._profile_v})

    def _project_timeout(self) -> None:
        self._project_pending = None
        self._sync_project_controls()
        self.projects_result.setText("Нет ответа. Проверьте список перед повтором.")
        self.bus.send({"type": "personal.list", "kind": "projects"})

    def _complete_project_change(self, msg: dict) -> None:
        if msg.get("rid"):
            if not self._project_pending or msg["rid"] != self._project_pending[0]:
                return
            _, pid, draft = self._project_pending
            self._project_pending = None
            self._project_timer.stop()
            if msg.get("ok"):
                if (draft is not None and self._project_values() == draft) or (
                    draft is None and pid == self._project_editing
                ):
                    self._project_reset_editor()
                elif draft is not None:
                    self._project_editing = msg.get("id") or pid
                    self._project_original = draft
                    self._project_mode.setText(f"Редактирование: {draft[0].strip()}")
            self._sync_project_controls()
        self.projects_result.setText(str(msg.get("message") or ""))

    def _project_current(self) -> dict | None:
        item = self.projects_list.currentItem()
        pid = item.data(Qt.UserRole) if item is not None else None
        return next((p for p in self._projects_cache if p.get("id") == pid), None)

    def _project_copy(self) -> None:
        project = self._project_current()
        if project:
            QApplication.clipboard().setText(project["path"])
            self.projects_result.setText("Путь скопирован.")

    def _project_open(self) -> None:
        project = self._project_current()
        if project and project_folder_path(project.get("path")):
            self.bus.send({"type": "projects.open", "id": project["id"], "profile": self._profile_v})
        elif project:
            self._project_refresh_folders()
            self.projects_result.setText("Папка недоступна. Можно указать новый путь в редакторе.")

    def _project_delete(self) -> None:
        project = self._project_current()
        if not project or self._project_pending is not None:
            return
        profile = self._profile_v
        answer = QMessageBox.question(
            self, "Проекты", f"<span>Удалить запись «{escape(str(project['name']))}»? Папка и файлы останутся.</span>",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
        )
        if answer == QMessageBox.Yes and self._project_pending is None and self._profile_v == profile:
            self._send_project_change({"type": "projects.delete", "id": project["id"]})

    def _files_page(self) -> QWidget:
        """Проводник как в Кире: один раздел — и ВЕСЬ компьютер видно сразу.

        Слева — быстрый поиск по индексу, справа — живое дерево всей системы:
        диски, папки, файлы. Открывается мгновенно (модель подгружает папки
        в фоне), двойной щелчок открывает файл системной программой.
        """
        w = _ExplorerPage()
        v = QVBoxLayout(w)
        v.setContentsMargins(22, 20, 22, 16)
        v.setSpacing(10)
        key = "nav.files"
        cap = self._reg_i18n(QLabel(self._aurora_text(key)), key)
        cap.setObjectName("page")
        cap.setWordWrap(True)
        v.addWidget(cap)
        key = "aurora.files_intro"
        intro = self._reg_i18n(QLabel(self._aurora_text(key)), key)
        intro.setObjectName("pageSub")
        intro.setWordWrap(True)
        v.addWidget(intro)
        self._files_request_id = None
        self._fs_root_dir = ""
        self._fs_history = [""]
        self._fs_history_pos = 0

        # ---------- быстрые папки: один щелчок — и вы на месте ----------
        places = QWidget()
        places.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        chips = QHBoxLayout(places)
        chips.setContentsMargins(0, 0, 0, 0)
        chips.setSpacing(6)
        self._fs_chips: list[QPushButton] = []
        key = "aurora.files_places"
        folders = self._reg_i18n(QPushButton(self._aurora_text(key)), key)
        folders.setObjectName("auroraFilePlaces")
        folder_icon = _qicon("folder")
        if folder_icon is not None:
            folders.setIcon(folder_icon)
        menu = QMenu(folders)
        folders.setMenu(menu)
        quick = (
            ("aurora.files_all", "", "monitor"),
            ("aurora.files_desktop", "Desktop", "home"),
            ("aurora.files_downloads", "Downloads", "folder"),
            ("aurora.files_documents", "Documents", "folder"),
            ("aurora.files_pictures", "Pictures", "image"),
            ("aurora.files_music", "Music", "volume"),
            ("aurora.files_videos", "Videos", "video"),
        )
        for key, kind, icon_name in quick:
            b = self._reg_i18n(QPushButton(self._aurora_text(key)), key)
            b.setObjectName("auroraCategory")
            icon = _qicon(icon_name)
            if icon is not None:
                b.setIcon(icon)
            b.setCursor(Qt.PointingHandCursor)
            b.clicked.connect(lambda _=False, k=kind: self._fs_goto(k))
            chips.addWidget(b)
            self._fs_chips.append(b)
            action = self._reg_i18n(menu.addAction(self._aurora_text(key)), key)
            action.setIcon(b.icon())
            action.triggered.connect(lambda _=False, k=kind: self._fs_goto(k))
        chips.addStretch(1)
        v.addWidget(places)
        v.addWidget(folders, alignment=Qt.AlignLeft)
        folders.hide()

        # ---------- сплиттер: поиск слева, дерево системы справа ----------
        split = QSplitter(Qt.Horizontal)
        split.setHandleWidth(6)
        split.setChildrenCollapsible(False)

        # левая колонка: индексный поиск
        left = QWidget()
        lv = QVBoxLayout(left)
        lv.setContentsMargins(0, 0, 0, 0)
        lv.setSpacing(8)
        self.files_search = _ExplorerLineEdit()
        key = "aurora.files_query"
        self.files_search.setPlaceholderText(self._aurora_text(key))
        self.files_search.setAccessibleName(self._aurora_text(key))
        self._reg_i18n(self.files_search, key, "placeholder")
        self._reg_i18n(self.files_search, key, "accessible")
        self.files_search.setMinimumHeight(round(36 * self._ui_scale / 100))
        self.files_search.setClearButtonEnabled(True)
        self.files_search.returnPressed.connect(self._files_search_clicked)
        self.files_search.textChanged.connect(self._files_query_edited)
        search_row = QHBoxLayout()
        search_row.addWidget(self.files_search, 1)
        key = "aurora.files_find"
        self._files_find_button = self._reg_i18n(QPushButton(self._aurora_text(key)), key)
        self._files_find_button.setObjectName("auroraChatControl")
        self._files_find_button.setMinimumHeight(round(36 * self._ui_scale / 100))
        self._files_find_button.setEnabled(False)
        self._files_find_button.clicked.connect(self._files_search_clicked)
        search_row.addWidget(self._files_find_button)
        lv.addLayout(search_row)
        key = "aurora.files_scope"
        self._files_scope = self._reg_i18n(QCheckBox(self._aurora_text(key)), key)
        self._files_scope.setObjectName("auroraFileScope")
        self._files_scope.setEnabled(False)
        self._files_scope.setCursor(Qt.PointingHandCursor)
        self._files_scope.toggled.connect(lambda _checked: self._files_query_edited(self.files_search.text()))
        self._sync_files_scope()
        lv.addWidget(self._files_scope)
        find = QShortcut(QKeySequence.StandardKey.Find, w)
        find.setContext(Qt.WidgetWithChildrenShortcut)
        find.activated.connect(self._focus_files_search)
        self.files_list = QListWidget()
        self._files_compact_rows = False
        self.files_list.setWordWrap(True)
        self.files_list.setTextElideMode(Qt.ElideNone)
        self.files_list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.files_list.itemActivated.connect(lambda _it: self._files_open(False))
        self.files_list.setObjectName("auroraFileResults")
        self._files_results_stack = QStackedWidget()
        self._files_results_stack.setObjectName("auroraFileSearchPane")
        idle = QWidget()
        idle_layout = QVBoxLayout(idle)
        idle_layout.setContentsMargins(18, 12, 18, 12)
        idle_layout.addStretch(1)
        self._files_state_title = QLabel()
        self._files_state_hint = QLabel()
        for label, name in ((self._files_state_title, "auroraFileStateTitle"),
                            (self._files_state_hint, "pageSub")):
            label.setObjectName(name)
            label.setTextFormat(Qt.PlainText)
            label.setWordWrap(True)
            label.setAlignment(Qt.AlignCenter)
            idle_layout.addWidget(label)
        self._set_files_search_state("idle")
        key = "aurora.files_smart"
        self._files_smart_button = self._reg_i18n(QPushButton(self._aurora_text(key)), key)
        self._files_smart_button.setObjectName("auroraChatControl")
        self._files_smart_button.setMinimumHeight(round(36 * self._ui_scale / 100))
        self._files_smart_button.clicked.connect(self._files_smart_clicked)
        self._files_smart_button.hide()
        idle_layout.addWidget(self._files_smart_button, alignment=Qt.AlignHCenter)
        idle_layout.addStretch(1)
        self._files_results_stack.addWidget(idle)
        self._files_results_stack.addWidget(self.files_list)
        lv.addWidget(self._files_results_stack, 1)
        actions = QWidget()
        lrow = QHBoxLayout(actions)
        lrow.setContentsMargins(0, 0, 0, 0)
        lrow.setSpacing(6)
        b_open = self._reg_i18n(QPushButton(self._aurora_text("aurora.files_open")), "aurora.files_open")
        b_open.setCursor(Qt.PointingHandCursor)
        b_open.clicked.connect(lambda: self._files_open(False))
        b_show = self._reg_i18n(QPushButton(self._aurora_text("aurora.files_reveal")), "aurora.files_reveal")
        b_show.setObjectName("ghost")
        b_show.setCursor(Qt.PointingHandCursor)
        b_show.clicked.connect(lambda: self._files_open(True))
        b_rescan = self._reg_i18n(QPushButton(self._aurora_text("aurora.files_rescan")), "aurora.files_rescan")
        icon = _qicon("refresh")
        if icon is not None:
            b_rescan.setIcon(icon)
        b_rescan.setObjectName("ghost")
        b_rescan.setCursor(Qt.PointingHandCursor)
        b_rescan.setToolTip(self._aurora_text("aurora.files_rescan_hint"))
        self._reg_i18n(b_rescan, "aurora.files_rescan_hint", "tooltip")
        b_rescan.clicked.connect(self._files_rescan_clicked)
        self._files_rescan_button = b_rescan
        self._files_rescan_id = None
        self._files_index_problem = None
        self._files_index_poll = QTimer(w)
        self._files_index_poll.setSingleShot(True)
        self._files_index_poll.timeout.connect(self._request_files_status)
        self._files_index_deadline = QTimer(w)
        self._files_index_deadline.setSingleShot(True)
        self._files_index_deadline.timeout.connect(self._files_index_timed_out)
        self._files_search_deadline = QTimer(w)
        self._files_search_deadline.setSingleShot(True)
        self._files_search_deadline.timeout.connect(self._files_search_timed_out)
        lrow.addWidget(b_open)
        lrow.addWidget(b_show)
        lrow.addStretch(1)
        self._files_result_actions = (b_open, b_show)
        self.files_list.currentItemChanged.connect(self._sync_files_result_actions)
        self._sync_files_result_actions()
        lv.addWidget(actions)
        actions.hide()
        self._files_results_stack.currentChanged.connect(lambda idx: actions.setVisible(idx == 1))
        self.files_result = QLabel("")
        self._files_feedback = None
        self.files_result.setObjectName("pageSub")
        self.files_result.setWordWrap(True)
        lv.addWidget(self.files_result)
        # v0.9.3: минимальные ширины снижены (260/310 вместо 280/380) —
        # сплиттер помещается даже в минимальное окно 860px, ничего не обрезается
        left.setMinimumWidth(260)

        # правая колонка: живое дерево файловой системы
        right = QWidget()
        rv = QVBoxLayout(right)
        rv.setContentsMargins(0, 0, 0, 0)
        rv.setSpacing(8)
        arow = QHBoxLayout()
        nav_size = round(36 * self._ui_scale / 100)
        self._fs_nav_buttons = []
        for key, glyph, icon_name, handler in (
            ("aurora.files_back", "←", "arrow-left", lambda: self._fs_travel(-1)),
            ("aurora.files_forward", "→", "arrow-right", lambda: self._fs_travel(1)),
            ("aurora.files_up", "↑", "chevron-up", self._fs_up),
        ):
            button = QPushButton()
            button.setObjectName("auroraFileNav")
            button.setFixedSize(nav_size, nav_size)
            button.setCursor(Qt.PointingHandCursor)
            label = self._aurora_text(key)
            button.setToolTip(label)
            button.setAccessibleName(label)
            self._reg_i18n(button, key, "tooltip")
            self._reg_i18n(button, key, "accessible")
            icon = _qicon(icon_name)
            if icon is None or icon.isNull():
                button.setText(glyph)
            else:
                button.setIcon(icon)
            button.clicked.connect(handler)
            self._fs_nav_buttons.append(button)
            arow.addWidget(button)
        self._sync_fs_navigation()
        self.fs_address = _ExplorerLineEdit()
        self.fs_address.setPlaceholderText(self._aurora_text("aurora.files_address"))
        self.fs_address.setAccessibleName(self._aurora_text("aurora.files_location"))
        self._reg_i18n(self.fs_address, "aurora.files_address", "placeholder")
        self._reg_i18n(self.fs_address, "aurora.files_location", "accessible")
        self.fs_address.returnPressed.connect(self._fs_go_address)
        self.fs_address.setMinimumHeight(nav_size)
        for sequence, target, handler in (
            ("Alt+Left", w, lambda: self._fs_travel(-1)),
            ("Alt+Right", w, lambda: self._fs_travel(1)),
            ("Alt+Up", w, self._fs_up),
            ("Ctrl+L", w, self._fs_focus_address),
            ("Esc", self.fs_address, self._fs_restore_address),
        ):
            shortcut = QShortcut(QKeySequence(sequence), target)
            shortcut.setContext(Qt.WidgetWithChildrenShortcut)
            shortcut.activated.connect(handler)
        arow.addWidget(self.fs_address, 1)
        rv.addLayout(arow)
        self.fs_model = _ExplorerModel(self)
        self.fs_model.setRootPath("")
        # показываем всё, включая скрытые системные — как обычный проводник
        self.fs_model.setFilter(QDir.AllDirs | QDir.Files | QDir.NoDotAndDotDot
                                | QDir.System | QDir.Drives)
        self.fs_tree = QTreeView()
        self.fs_tree.setObjectName("auroraFileTree")
        self.fs_tree.setModel(self.fs_model)
        self.fs_tree.setHeaderHidden(False)
        self.fs_tree.setAlternatingRowColors(True)
        self.fs_tree.setUniformRowHeights(True)
        self.fs_tree.setSortingEnabled(True)
        self.fs_tree.sortByColumn(0, Qt.AscendingOrder)
        header = self.fs_tree.header()
        header.setStretchLastSection(True)
        # Reserve room for the text and sort indicator at the configured scale.
        for column, width in enumerate((260, 94, 112, 190)):
            header.resizeSection(column, round(width * self._ui_scale / 100))
        self.fs_tree.setHorizontalScrollMode(QTreeView.ScrollPerPixel)
        self.fs_tree.activated.connect(self._fs_tree_double)
        for view, is_result in ((self.fs_tree, False), (self.files_list, True)):
            view.setContextMenuPolicy(Qt.CustomContextMenu)
            view.customContextMenuRequested.connect(
                lambda point, widget=view, result=is_result: self._files_context_menu(widget, point, result))
            copy_shortcut = QShortcut(QKeySequence("Ctrl+Shift+C"), view)
            copy_shortcut.setContext(Qt.WidgetShortcut)
            copy_shortcut.activated.connect(lambda result=is_result: self._copy_explorer_path(result))
        self.fs_navigation_notice = QLabel()
        self.fs_navigation_notice.setObjectName("pageSub")
        self.fs_navigation_notice.setWordWrap(True)
        self.fs_navigation_notice.hide()
        self._fs_notice = None
        rv.addWidget(self.fs_navigation_notice)
        rv.addWidget(self.fs_tree, 1)
        right.setMinimumWidth(310)

        split.addWidget(left)
        split.addWidget(right)
        split.setStretchFactor(0, 0)
        split.setStretchFactor(1, 1)
        split.setSizes([380, 600])
        v.addWidget(split, 1)

        self.files_status_label = QLabel(self._aurora_text("aurora.files_index_wait"))
        self.files_status_label.setObjectName("pageSub")
        self.files_status_label.setWordWrap(True)
        index_row = QHBoxLayout()
        index_row.addWidget(self.files_status_label, 1)
        index_row.addWidget(b_rescan)
        v.addLayout(index_row)

        def reflow_places():
            limit = sum(button.sizeHint().width() for button in self._fs_chips) + 6 * len(self._fs_chips)
            short = w.height() < round(470 * self._ui_scale / 100)
            usable = w.width() - v.contentsMargins().left() - v.contentsMargins().right()
            compact = short or usable < limit
            focus = QApplication.focusWidget()
            switch_to_menu = compact and focus in self._fs_chips
            switch_to_chips = not compact and focus is folders
            places.setVisible(not compact)
            folders.setVisible(compact)
            if switch_to_menu:
                folders.setFocus()
            elif switch_to_chips:
                self._fs_chips[0].setFocus()
            intro.setVisible(not short)
            if self._files_compact_rows != short:
                self._files_compact_rows = short
                for row in range(self.files_list.count()):
                    self._format_file_result(self.files_list.item(row))

        self._reflow_explorer_places = reflow_places
        w.viewport_changed.connect(reflow_places)

        return w

    def _fs_set_root(self, path: str, expand: bool = True, *, remember: bool = True) -> bool:
        """Navigate without altering search results or history on failure."""
        try:
            location = Path(path).expanduser() if path else None
            if location is not None and not location.is_absolute():
                location = Path(self._fs_root_dir or Path.home()) / location
            root = normpath(str(location)) if location is not None else ""
            if root and not Path(root).is_dir():
                self._set_fs_notice("not_folder", path=path)
                return False
        except (OSError, RuntimeError, ValueError):
            self._set_fs_notice("not_folder", path=path)
            return False
        self._set_fs_notice(None)
        if root != self._fs_root_dir:
            scoped = self._files_scope.isChecked()
            idx = self.fs_model.setRootPath(root)
            self.fs_tree.setRootIndex(idx)
            self._fs_root_dir = root
            self._sync_files_scope()
            if scoped and root:
                self._files_query_edited(self.files_search.text())
            if expand and idx.isValid():
                self.fs_tree.expand(idx)
                self.fs_tree.scrollTo(idx, QTreeView.PositionAtTop)
            if remember:
                history = self._fs_history[:self._fs_history_pos + 1] + [root]
                self._fs_history = history[-_EXPLORER_HISTORY_LIMIT:]
                self._fs_history_pos = len(self._fs_history) - 1
        self._fs_restore_address()
        self._sync_fs_navigation()
        return True

    def _sync_files_scope(self) -> None:
        available = bool(self._fs_root_dir)
        if not available:
            self._files_scope.setChecked(False)
        self._files_scope.setEnabled(available)
        hint = "aurora.files_scope_hint" if available else "aurora.files_scope_drives"
        description = self._aurora_text(hint)
        self._files_scope.setToolTip(description)
        self._files_scope.setAccessibleDescription(description)

    def _sync_fs_navigation(self) -> None:
        back, forward, up = self._fs_nav_buttons
        back.setEnabled(self._fs_history_pos > 0)
        forward.setEnabled(self._fs_history_pos + 1 < len(self._fs_history))
        up.setEnabled(bool(self._fs_root_dir))

    def _fs_travel(self, direction: int) -> None:
        target = self._fs_history_pos + direction
        while 0 <= target < len(self._fs_history):
            if self._fs_set_root(self._fs_history[target], remember=False):
                self._fs_history_pos = target
                self._sync_fs_navigation()
                return
            # Folders that disappeared should not block the rest of the trail.
            del self._fs_history[target]
            if target < self._fs_history_pos:
                self._fs_history_pos -= 1
                target -= 1
        self._sync_fs_navigation()

    def _fs_restore_address(self) -> None:
        self.fs_address.setText(self._fs_root_dir)
        self._set_fs_notice(None)

    def _fs_focus_address(self) -> None:
        self.fs_address.setFocus(Qt.ShortcutFocusReason)
        self.fs_address.selectAll()

    def _fs_quick_dir(self, kind: str) -> str:
        """Системная папка по короткому имени (Рабочий стол, Загрузки…)."""
        mp = {
            "Desktop": QStandardPaths.DesktopLocation,
            "Downloads": QStandardPaths.DownloadLocation,
            "Documents": QStandardPaths.DocumentsLocation,
            "Pictures": QStandardPaths.PicturesLocation,
            "Music": QStandardPaths.MusicLocation,
            "Videos": QStandardPaths.MoviesLocation,
        }
        if kind in mp:
            return QStandardPaths.writableLocation(mp[kind])
        return ""

    def _fs_goto(self, kind: str) -> None:
        """Чип быстрого перехода. "" = «Всё» — диски и корни системы."""
        path = self._fs_quick_dir(kind) if kind else ""
        if kind and not path:
            self._set_fs_notice("unavailable")
            return
        self._fs_set_root(path)

    def _copy_explorer_path(self, result: bool) -> None:
        if result:
            item = self.files_list.currentItem()
            path = str(item.data(Qt.UserRole) or "") if item is not None else ""
        else:
            index = self.fs_tree.currentIndex()
            path = self.fs_model.filePath(index) if index.isValid() else ""
        if path:
            QApplication.clipboard().setText(path)
            self._set_fs_notice("path_copied")

    def _files_context_menu(self, view, point, result: bool) -> None:
        index = view.indexAt(point)
        if not index.isValid():
            return
        view.setCurrentIndex(index)
        menu = self._make_files_context_menu(view, index, result)
        try:
            menu.exec(view.viewport().mapToGlobal(point))
        finally:
            menu.deleteLater()

    def _make_files_context_menu(self, view, index, result: bool) -> QMenu:
        menu = QMenu(view)
        if result:
            menu.addAction(self._aurora_text("aurora.files_open"), lambda: self._files_open(False))
            menu.addAction(self._aurora_text("aurora.files_reveal"), lambda: self._files_open(True))
        else:
            menu.addAction(self._aurora_text("aurora.files_open"), lambda: self._fs_tree_double(index))
        menu.addSeparator()
        menu.addAction(self._aurora_text("aurora.files_copy_path"), lambda: self._copy_explorer_path(result))
        return menu

    def _set_fs_notice(self, key, **values) -> None:
        self._fs_notice = (key, values) if key else None
        self._refresh_fs_notice()

    def _refresh_fs_notice(self) -> None:
        notice = self._fs_notice
        if notice:
            key, values = notice
            self.fs_navigation_notice.setText(self._aurora_text("aurora.files_" + key).format(**values))
        self.fs_navigation_notice.setVisible(bool(notice))

    def _refresh_explorer_language(self) -> None:
        self.fs_model.refresh_headers()
        self._reflow_explorer_places()
        self._refresh_fs_notice()
        self._sync_files_scope()
        self._set_files_search_state(self._files_search_state)
        if self._files_feedback:
            key, values = self._files_feedback
            self._set_files_feedback(key, **values)
        self._update_files_status()

    def _fs_up(self) -> None:
        cur = self._fs_root_dir
        if not cur:
            return
        p = Path(cur).parent
        self._fs_set_root(str(p) if str(p) != cur else "")

    def _fs_go_address(self) -> None:
        t = self.fs_address.text().strip().strip('"')
        if self._fs_set_root(t):
            self.fs_tree.setFocus(Qt.ShortcutFocusReason)

    def _fs_tree_double(self, idx) -> None:
        """Двойной щелчок: папка раскрывается сама, файл — открываем."""
        try:
            if self.fs_model.isDir(idx):
                self._fs_set_root(self.fs_model.filePath(idx))
            else:
                self.bus.send({"type": "files.open",
                               "path": self.fs_model.filePath(idx)})
        except Exception:
            pass

    def _set_files_feedback(self, key, **values) -> None:
        self._files_feedback = (key, values) if key else None
        self.files_result.setText(self._aurora_text("aurora.files_" + key).format(**values) if key else "")

    def _set_files_search_state(self, state: str) -> None:
        self._files_search_state = state
        title, hint = {
            "idle": ("idle", "idle_hint"),
            "busy": ("searching", "searching_hint"),
            "empty": ("no_matches", "scope_empty" if self._files_scope.isChecked() else "empty"),
            "outside": ("scope_outside", "scope_outside_hint"),
            "error": ("search_error", "search_error_hint"),
            "timeout": ("search_timeout", "search_timeout_hint"),
        }[state]
        self._files_state_title.setText(self._aurora_text("aurora.files_" + title))
        self._files_state_hint.setText(self._aurora_text("aurora.files_" + hint))

    def _files_rescan_clicked(self) -> None:
        if not self._files_rescan_button.isEnabled():
            return
        self._files_rescan_id = f"files-{next(_FILES_REQUESTS)}"
        self._files_index_problem = None
        self._files_index_poll.stop()
        self._files_index_deadline.start(45_000)
        self._update_files_status()
        self.bus.send({"type": "files.rescan", "request_id": self._files_rescan_id})

    def _request_files_status(self) -> None:
        if self.stack.currentIndex() != self.PAGE_FILES or self._files_rescan_id is not None:
            return
        self._files_index_deadline.start(12_000)
        self.bus.send({"type": "files.status"})

    def _receive_files_status(self, status: dict) -> None:
        if self._files_rescan_id is None:
            self._files_index_deadline.stop()
        self._files_index_problem = "index_error" if status.get("error") else None
        if not self._files_index_problem:
            self._files_status = status
        self._update_files_status()
        if (not self._files_index_problem and status.get("scanning")
                and self.stack.currentIndex() == self.PAGE_FILES and self._files_rescan_id is None):
            self._files_index_poll.start(1800)
        else:
            self._files_index_poll.stop()

    def _files_index_timed_out(self) -> None:
        self._files_rescan_id = None
        self._files_index_problem = "index_timeout"
        self._files_index_poll.stop()
        self._update_files_status()

    def _files_search_timed_out(self) -> None:
        if self._files_request_id is None:
            return
        self._files_request_id = None
        self._files_find_button.setEnabled(bool(self.files_search.text().strip()))
        self._set_files_search_state("timeout")

    def _focus_files_search(self) -> None:
        self.files_search.setFocus(Qt.ShortcutFocusReason)
        self.files_search.selectAll()

    def _sync_files_result_actions(self, *_args) -> None:
        active = self.files_list.currentItem() is not None
        for button in self._files_result_actions:
            button.setEnabled(active)

    def _files_query_edited(self, query: str) -> None:
        self._files_request_id = None
        self._files_search_deadline.stop()
        self._set_files_search_state("idle")
        self._files_smart_button.hide()
        self._files_find_button.setEnabled(bool(query.strip()))
        self.files_list.clear()
        self._files_cache = []
        self._files_results_stack.setCurrentIndex(0)
        self._set_files_feedback(None)

    def _files_search_clicked(self) -> None:
        self._request_aurora_files_search("files.search")

    def _files_smart_clicked(self) -> None:
        if self._files_smart_button.isHidden() or self._files_scope.isChecked():
            return
        answer = QMessageBox.question(self, self._aurora_text("aurora.files_smart"),
                                      self._aurora_text("aurora.files_smart_confirm"),
                                      QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if answer == QMessageBox.Yes:
            self._request_aurora_files_search("files.smart_search")

    def _request_aurora_files_search(self, action: str) -> None:
        query = self.files_search.text().strip()
        if not query or self._files_request_id is not None:
            return
        self._files_smart_button.hide()
        self.files_list.clear()
        request_id = f"files-{next(_FILES_REQUESTS)}"
        self._files_request_id = request_id
        self._files_search_deadline.start(120_000 if action == "files.smart_search" else 30_000)
        self._files_find_button.setEnabled(False)
        self._files_results_stack.setCurrentIndex(0)
        self._set_files_search_state("busy")
        self._set_files_feedback(None)
        request = {"type": action, "query": query, "request_id": request_id,
                   "current_dir": self._fs_root_dir}
        if self._files_scope.isChecked():
            request["scope"] = "folder"
        self.bus.send(request)

    def _format_file_result(self, item: QListWidgetItem) -> None:
        name = item.data(Qt.UserRole + 2)
        details = item.data(Qt.UserRole + 1)
        item.setText(name if self._files_compact_rows else f"{name}\n{details}")

    def _fill_files(self, items: list[dict], status: dict | None = None,
                    smart: bool = False, smart_query: str = "", request_id: str = "",
                    folder_outside_index: bool = False) -> None:
        # Opening a file also produces a bus result; it is not a search refresh.
        if status and "opened" in status:
            return
        if request_id and request_id == self._files_rescan_id:
            self._files_rescan_id = None
            self._receive_files_status(status or {})
            return
        pending = self._files_request_id
        if request_id != pending or pending is None:
            return
        self._files_request_id = None
        self._files_search_deadline.stop()
        self._files_find_button.setEnabled(bool(self.files_search.text().strip()))
        self._files_cache = items
        if status and not status.get("error"):
            self._receive_files_status(status)
        self.files_list.clear()
        icon = _qicon("journal")
        for f in items:
            size = f.get("size") or 0
            human = (f"{size / (2**20):.1f} MB" if size > 2**20
                     else f"{size / 1024:.0f} KB" if size > 1024 else f"{size} B")
            name, directory = str(f.get("name") or "?"), str(f.get("dir") or "")
            it = QListWidgetItem()
            details = f"{directory}  ·  {human}" if directory else human
            it.setData(Qt.UserRole + 2, name)
            it.setData(Qt.UserRole + 1, details)
            it.setData(Qt.AccessibleDescriptionRole, details)
            self._format_file_result(it)
            if icon is not None:
                it.setIcon(icon)
            it.setData(Qt.UserRole, f.get("path"))
            it.setToolTip(f'{f.get("path") or name}\n{human}')
            self.files_list.addItem(it)
        self._files_results_stack.setCurrentIndex(1 if items else 0)
        if status and status.get("error"):
            self._set_files_feedback(None)
            self._set_files_search_state("error")
        elif items:
            self._set_files_feedback("found", count=len(items))
        elif folder_outside_index and self._files_scope.isChecked():
            self._set_files_search_state("outside")
        else:
            self._set_files_search_state("empty")
            self._files_smart_button.setVisible(not smart and not self._files_scope.isChecked())

    def _update_files_status(self) -> None:
        st = self._files_status or {}
        if self._files_rescan_id is not None:
            self._files_rescan_button.setEnabled(False)
            self.files_status_label.setText(self._aurora_text("aurora.files_rescan_wait"))
            return
        if self._files_index_problem:
            self._files_rescan_button.setEnabled(True)
            self.files_status_label.setText(self._aurora_text("aurora.files_" + self._files_index_problem))
            return
        scanning = bool(st.get("scanning"))
        self._files_rescan_button.setEnabled(not scanning)
        if not st:
            self.files_status_label.setText(self._aurora_text("aurora.files_index_wait"))
            return
        if scanning:
            state = "aurora.files_index_scan"
        elif st.get("background_enabled") is False:
            state = "aurora.files_index_manual"
        else:
            state = "aurora.files_index_ready"
        self.files_status_label.setText(self._aurora_text("aurora.files_index_count").format(
            count=int(st.get("files", 0)), state=self._aurora_text(state)))

    def _files_open(self, show_dir: bool) -> None:
        it = self.files_list.currentItem()
        if it is None:
            return
        path = str(it.data(Qt.UserRole) or "")
        if not path:
            return
        if show_dir:
            self.bus.send({"type": "files.open", "path": str(Path(path).parent)})
        else:
            self.bus.send({"type": "files.open", "path": path})

"""Panel mixin for files screens and workflows."""
from __future__ import annotations

from noah.ui.panel_helpers import (
    _EDGE_M, _edge_flags, _ht_code, greet_word, make_tray_icon, sphere_pixmap,
    FlowLayout, _qicon, _WheelGuard, _fit_combo_popup, _no_wheel,
    _LazyRequests, requests, STATE_LABELS, RISK_LABELS,
)

from pathlib import Path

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
        self.projects_list = QListWidget()
        self.projects_list.itemDoubleClicked.connect(lambda _it: self._project_open())
        cv.addWidget(self.projects_list, 1)
        row = QHBoxLayout()
        b_open = QPushButton("📂 Открыть папку")
        b_open.setCursor(Qt.PointingHandCursor)
        b_open.clicked.connect(self._project_open)
        b_del = QPushButton("Удалить")
        b_del.setObjectName("danger")
        b_del.setCursor(Qt.PointingHandCursor)
        b_del.clicked.connect(self._project_delete)
        row.addWidget(b_open)
        row.addWidget(b_del)
        row.addStretch(1)
        cv.addLayout(row)
        v.addWidget(card, 1)

        form = self._card()
        fv = QFormLayout(form)
        fv.setContentsMargins(16, 12, 16, 12)
        self.pr_name = QLineEdit()
        self.pr_name.setPlaceholderText("Имя проекта (например, «Ной»)")
        prow = QHBoxLayout()
        self.pr_path = QLineEdit()
        self.pr_path.setPlaceholderText("Путь к папке: C:\\projects\\noah")
        b_pick = QPushButton("Выбрать…")
        b_pick.setObjectName("ghost")
        b_pick.setCursor(Qt.PointingHandCursor)
        b_pick.clicked.connect(self._project_pick)
        prow.addWidget(self.pr_path, 1)
        prow.addWidget(b_pick)
        self.pr_note = QLineEdit()
        self.pr_note.setPlaceholderText("Заметка (необязательно)")
        fv.addRow("Имя:", self.pr_name)
        fv.addRow("Путь:", prow)
        fv.addRow("Заметка:", self.pr_note)
        row2 = QHBoxLayout()
        b_add = QPushButton("Добавить проект")
        b_add.setCursor(Qt.PointingHandCursor)
        b_add.clicked.connect(self._project_add_clicked)
        row2.addWidget(b_add)
        row2.addStretch(1)
        fv.addRow(row2)
        v.addWidget(form)
        self.projects_result = QLabel("")
        self.projects_result.setObjectName("pageSub")
        self.projects_result.setWordWrap(True)
        v.addWidget(self.projects_result)
        # v0.9.3: страница в прокрутке — на невысоком окне ничего не сжимается
        return self._scroll_page(w)

    def _fill_projects(self, items: list[dict]) -> None:
        self._projects_cache = items
        self.projects_list.clear()
        for p in items:
            exists = "✓" if Path(str(p.get("path", ""))).exists() else "?"
            it = QListWidgetItem(f"  {p.get('name', '?')}  —  {p.get('path', '')}  [{exists}]")
            _ic = _qicon("folder")
            if _ic is not None:
                it.setIcon(_ic)
            it.setData(Qt.UserRole, p.get("id"))
            it.setToolTip(str(p.get("note") or ""))
            self.projects_list.addItem(it)
        if not items:
            self.projects_result.setText("Проектов нет — добавьте первый ниже.")
        else:
            self.projects_result.setText(
                f"Проектов: {len(items)}. [✓] папка на месте, [?] путь не найден. "
                "Двойной щелчок — открыть.")

    def _project_pick(self) -> None:
        d = QFileDialog.getExistingDirectory(self, "Папка проекта")
        if d:
            self.pr_path.setText(d)
            if not self.pr_name.text().strip():
                self.pr_name.setText(Path(d).name)

    def _project_add_clicked(self) -> None:
        name = self.pr_name.text().strip()
        path = self.pr_path.text().strip()
        if not name or not path:
            self.projects_result.setText("Нужны имя проекта и путь к папке.")
            return
        self.bus.send({"type": "projects.add", "name": name, "path": path,
                       "note": self.pr_note.text().strip()})
        self.pr_name.clear()
        self.pr_path.clear()
        self.pr_note.clear()
        self.projects_result.setText(f"Проект «{name}» отправлен.")

    def _project_current(self) -> dict | None:
        it = self.projects_list.currentItem()
        if it is None:
            return None
        pid = int(it.data(Qt.UserRole) or 0)
        return next((p for p in self._projects_cache if int(p.get("id", 0)) == pid), None)

    def _project_open(self) -> None:
        p = self._project_current()
        if p:
            self.bus.send({"type": "projects.open", "id": p.get("id")})

    def _project_delete(self) -> None:
        p = self._project_current()
        if p:
            self.bus.send({"type": "projects.delete", "id": p.get("id")})

    def _files_page(self) -> QWidget:
        """Проводник как в Кире: один раздел — и ВЕСЬ компьютер видно сразу.

        Слева — быстрый поиск по индексу, справа — живое дерево всей системы:
        диски, папки, файлы. Открывается мгновенно (модель подгружает папки
        в фоне), двойной щелчок открывает файл системной программой.
        """
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(22, 20, 22, 16)
        v.setSpacing(10)
        cap = QLabel("Проводник — весь компьютер в одном разделе")
        cap.setObjectName("page")
        cap.setWordWrap(True)
        v.addWidget(cap)

        # ---------- быстрые папки: один щелчок — и вы на месте ----------
        # v0.9.3: FlowLayout — чипы переносятся на новую строку на узком
        # окне (раньше 7 чипов в один ряд требовали ~1090px и обрезались)
        chips = FlowLayout(spacing=6)
        chips.addWidget(self._card_title("быстрый переход"))
        self._fs_chips: list[QPushButton] = []
        quick = [
            ("🖥 Всё", ""), ("📄 Рабочий стол", "Desktop"),
            ("⬇ Загрузки", "Downloads"), ("📄 Документы", "Documents"),
            ("🖼 Картинки", "Pictures"), ("🎵 Музыка", "Music"),
            ("🎬 Видео", "Videos"),
        ]
        for label, kind in quick:
            b = QPushButton(label)
            b.setObjectName("miniGhost")
            b.setCursor(Qt.PointingHandCursor)
            b.setFixedHeight(30)
            b.clicked.connect(lambda _=False, k=kind: self._fs_goto(k))
            chips.addWidget(b)
            self._fs_chips.append(b)
        v.addLayout(chips)

        # ---------- сплиттер: поиск слева, дерево системы справа ----------
        split = QSplitter(Qt.Horizontal)
        split.setHandleWidth(6)
        split.setChildrenCollapsible(False)

        # левая колонка: индексный поиск
        left = QWidget()
        lv = QVBoxLayout(left)
        lv.setContentsMargins(0, 0, 0, 0)
        lv.setSpacing(8)
        self.files_search = QLineEdit()
        self.files_search.setPlaceholderText(
            "Поиск по индексу: «отчёт», «паспорт»… Enter")
        self.files_search.setFixedHeight(38)
        self.files_search.setClearButtonEnabled(True)
        self.files_search.returnPressed.connect(self._files_search_clicked)
        lv.addWidget(self.files_search)
        self.files_list = QListWidget()
        self.files_list.setWordWrap(True)
        self.files_list.setTextElideMode(Qt.ElideNone)
        self.files_list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.files_list.itemDoubleClicked.connect(lambda _it: self._files_open(False))
        lv.addWidget(self.files_list, 1)
        lrow = FlowLayout(spacing=6)
        b_open = QPushButton("Открыть")
        b_open.setCursor(Qt.PointingHandCursor)
        b_open.clicked.connect(lambda: self._files_open(False))
        b_show = QPushButton("В папке")
        b_show.setObjectName("ghost")
        b_show.setCursor(Qt.PointingHandCursor)
        b_show.clicked.connect(lambda: self._files_open(True))
        b_rescan = QPushButton("⟳ Индекс")
        b_rescan.setObjectName("ghost")
        b_rescan.setCursor(Qt.PointingHandCursor)
        b_rescan.setToolTip("Пересканировать папки (Рабочий стол, Загрузки, Документы, "
                            "Игры и ваши папки). Всё локально, в фоне, без нагрузки.")
        b_rescan.clicked.connect(self._files_rescan_clicked)
        lrow.addWidget(b_open)
        lrow.addWidget(b_show)
        lrow.addWidget(b_rescan)
        lv.addLayout(lrow)
        self.files_result = QLabel("")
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
        b_up = QPushButton("↑  Вверх")
        b_up.setObjectName("miniGhost")
        b_up.setCursor(Qt.PointingHandCursor)
        b_up.setFixedHeight(38)
        b_up.clicked.connect(self._fs_up)
        arow.addWidget(b_up)
        self.fs_address = QLineEdit()
        self.fs_address.setPlaceholderText(
            "Путь — например C:\\Users — Enter, чтобы перейти")
        self.fs_address.setFixedHeight(38)
        self.fs_address.returnPressed.connect(self._fs_go_address)
        arow.addWidget(self.fs_address, 1)
        rv.addLayout(arow)
        self.fs_model = QFileSystemModel(self)
        self.fs_model.setRootPath("")
        # показываем всё, включая скрытые системные — как обычный проводник
        self.fs_model.setFilter(QDir.AllDirs | QDir.Files | QDir.NoDotAndDotDot
                                | QDir.System | QDir.Drives)
        self.fs_tree = QTreeView()
        self.fs_tree.setModel(self.fs_model)
        self.fs_tree.setHeaderHidden(False)
        self.fs_tree.setAlternatingRowColors(True)
        self.fs_tree.setAnimated(True)
        self.fs_tree.setSortingEnabled(True)
        self.fs_tree.sortByColumn(0, Qt.AscendingOrder)
        self.fs_tree.header().resizeSection(0, 260)
        self.fs_tree.header().setStretchLastSection(True)
        self.fs_tree.header().setSectionResizeMode(0, QHeaderView.Stretch)
        self.fs_tree.clicked.connect(self._fs_tree_clicked)
        self.fs_tree.doubleClicked.connect(self._fs_tree_double)
        rv.addWidget(self.fs_tree, 1)
        right.setMinimumWidth(310)

        split.addWidget(left)
        split.addWidget(right)
        split.setStretchFactor(0, 0)
        split.setStretchFactor(1, 1)
        split.setSizes([380, 600])
        v.addWidget(split, 1)

        self.files_status_label = QLabel("Индекс подключается…")
        self.files_status_label.setObjectName("pageSub")
        self.files_status_label.setWordWrap(True)
        v.addWidget(self.files_status_label)

        # стартовая точка: «Всё» (диски) — как просил хозяин, вся система сразу
        QTimer.singleShot(0, lambda: self._fs_goto(""))
        return w

    def _fs_set_root(self, path: str, expand: bool = True) -> None:
        """Перейти в папку: дерево, адресная строка, раскрытие."""
        p = Path(path) if path else None
        if p is not None and not p.exists():
            self.files_result.setText(f"Папки нет на диске: {path}")
            return
        idx = self.fs_model.setRootPath(str(p) if p else "")
        self.fs_tree.setRootIndex(idx)
        self.fs_address.setText(str(p) if p else "")
        if p is not None and expand:
            self.fs_tree.expand(idx)
            self.fs_tree.scrollTo(idx, QTreeView.PositionAtTop)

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
        self._fs_set_root(self._fs_quick_dir(kind) if kind else "")

    def _fs_up(self) -> None:
        cur = self.fs_address.text().strip()
        if not cur:
            return
        p = Path(cur).parent
        self._fs_set_root(str(p) if str(p) != cur else "")

    def _fs_go_address(self) -> None:
        t = self.fs_address.text().strip().strip('"')
        if t:
            self._fs_set_root(t)

    def _fs_tree_clicked(self, idx) -> None:
        self.fs_address.setText(self.fs_model.filePath(idx))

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

    def _files_rescan_clicked(self) -> None:
        self.files_result.setText("Обновляю файловый индекс в фоне…")
        if hasattr(self, "_files_status") and isinstance(self._files_status, dict):
            self._files_status["scanning"] = True
            self._update_files_status()
        self.bus.send({"type": "files.rescan"})

    def _files_search_clicked(self) -> None:
        q = self.files_search.text().strip()
        self._smart_tried = False          # новый запрос — умный догон снова доступен
        if q:
            self.bus.send({"type": "files.search", "query": q,
                           "current_dir": self.fs_address.text().strip()})

    def _fill_files(self, items: list[dict], status: dict | None = None,
                    smart: bool = False, smart_query: str = "") -> None:
        self._files_cache = items
        if status:
            self._files_status = status
        self._update_files_status()
        self.files_list.clear()
        for f in items:
            size = f.get("size") or 0
            human = (f"{size / (2**20):.1f} МБ" if size > 2**20
                     else f"{size / 1024:.0f} КБ" if size > 1024 else f"{size} Б")
            it = QListWidgetItem(f"📄  {f.get('name', '?')}   —   {f.get('dir', '')}   ({human})")
            it.setData(Qt.UserRole, f.get("path"))
            self.files_list.addItem(it)
        q = self.files_search.text().strip()
        if smart and smart_query:
            if items:
                self.files_result.setText(
                    f"Мозг подсказал вариант «{smart_query}» — нашлось: {len(items)}. "
                    "Двойной щелчок — открыть.")
            else:
                self.files_result.setText(
                    "Даже мозг не нашёл похожего имени. Уточните запрос или «⟳ Индекс», "
                    "если файл появился недавно.")
        elif not items and q:
            # v0.9.2: пусто? Мозг (локальный или облачный) подсказывает,
            # как ещё мог называться файл — транслит, перевод, синонимы.
            if not getattr(self, "_smart_tried", False):
                self._smart_tried = True
                self.files_result.setText("Точного имени нет — думаю с мозгом, как ещё мог "
                                          "называться файл…")
                self.bus.send({"type": "files.smart_search", "query": q,
                               "current_dir": self.fs_address.text().strip()})
            else:
                self.files_result.setText("Ничего не нашлось. Уточните имя или обновите индекс.")
        elif items:
            self.files_result.setText(f"Найдено: {len(items)}. Двойной щелчок — открыть.")

    def _update_files_status(self) -> None:
        st = self._files_status or {}
        n = int(st.get("files", 0))
        scan = "идёт сканирование…" if st.get("scanning") else "индекс готов"
        self.files_status_label.setText(
            f"В индексе: {n} файлов · {scan}. Поиск слева отвечает мгновенно, локальный "
            "мозг не тратится. В чате тоже работает: «найди файл отчёт», "
            "«открой файл договор».")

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

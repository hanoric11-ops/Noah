""" Panelmemorymixin feature mixin."""
from __future__ import annotations

from noah.ui.theme import ACCENT_TEXT, TEXT1, TEXT2
from html import escape
from uuid import uuid4

from noah import APP_NAME, i18n
from noah.ui.settings_search import catalog_search_text
from noah.ui.panel_helpers import FlowLayout, _qicon
from noah.personal import PREF_CATEGORIES
from PySide6.QtWidgets import QWidget, QVBoxLayout, QHBoxLayout, QGridLayout, QLineEdit, QPushButton, QLabel, QMessageBox, QFrame, QListWidget, QListWidgetItem, QScrollArea, QInputDialog, QSizePolicy, QApplication, QComboBox, QPlainTextEdit
from PySide6.QtCore import Qt, QSize, QTimer
from noah.ui.panel_components import _AdaptiveScrollArea


class _PanelMemoryMixin:
    """Methods composed into the desktop panel for this feature area."""

    def _memory_page(self) -> QWidget:
        w = QWidget()
        outer = QVBoxLayout(w)
        outer.setContentsMargins(22, 20, 22, 20)
        outer.setSpacing(12)

        scroll = _AdaptiveScrollArea()
        content = QWidget()
        v = QVBoxLayout(content)
        v.setContentsMargins(0, 0, 8, 2)
        v.setSpacing(12)

        cap = QLabel("Память")
        cap.setObjectName("page")
        cap.setWordWrap(True)
        v.addWidget(cap)
        sub = QLabel("Ной помнит диалоги и предпочтения в локальных базах SQLite — они "
                     "никогда не покидают ваш компьютер. Здесь видно, сколько накопилось, "
                     "что Ной знает о вас, и можно всё стереть одним движением.")
        sub.setObjectName("pageSub")
        sub.setWordWrap(True)
        self._reg_i18n(sub, "memory.sub", "text")
        v.addWidget(sub)

        grid = QGridLayout()
        grid.setSpacing(12)
        self._mem_stat_grid = grid
        self.card_mem_d, self.val_mem_d = self._stat_card("chat", "диалогов", title_key="home.stat_dialogs")
        self.card_mem_m, self.val_mem_m = self._stat_card("inbox", "сообщений", title_key="home.stat_messages")
        self.card_screen, self.val_screen = self._stat_card("eye", "заметил смен экрана")
        self._mem_stat_cards = [self.card_mem_d, self.card_mem_m, self.card_screen]
        grid.addWidget(self.card_mem_d, 0, 0)
        grid.addWidget(self.card_mem_m, 0, 1)
        grid.addWidget(self.card_screen, 0, 2)
        v.addLayout(grid)

        # ---------------------------------------------------------- v0.9.0: предпочтения
        prefs_card = self._card()
        pv = QVBoxLayout(prefs_card)
        pv.setContentsMargins(16, 14, 16, 14)
        pv.setSpacing(8)
        phead = FlowLayout(margin=0, spacing=8)
        phead.addWidget(self._card_title("Что я о тебе знаю — по категориям", "memory.prefs_title"))
        b_wiz = QPushButton("Пройти анкету заново")
        b_wiz.setObjectName("ghost")
        b_wiz.setCursor(Qt.PointingHandCursor)
        b_wiz.clicked.connect(lambda: self._run_wizard(force=True))
        self._reg_i18n(b_wiz, "memory.rewizard", "text")
        phead.addWidget(b_wiz)
        pv.addLayout(phead)
        self.prefs_grid = QGridLayout()
        self.prefs_grid.setSpacing(8)
        self._pref_cells: list[QWidget] = []
        pv.addLayout(self.prefs_grid)
        self.prefs_result = QLabel("Заполняется из анкеты и живых фраз: «я люблю пиццу», "
                                   "«мой любимый фильм — …».")
        self.prefs_result.setObjectName("pageSub")
        self.prefs_result.setWordWrap(True)
        pv.addWidget(self.prefs_result)
        prow = FlowLayout(margin=0, spacing=8)
        b_pref_add = QPushButton("Добавить")
        _pa_ic = _qicon("plus")
        if _pa_ic is not None:
            b_pref_add.setIcon(_pa_ic)
            b_pref_add.setIconSize(QSize(14, 14))
        b_pref_add.setObjectName("ghost")
        b_pref_add.setCursor(Qt.PointingHandCursor)
        b_pref_add.clicked.connect(self._pref_add_clicked)
        self._reg_i18n(b_pref_add, "remind.add", "text")
        b_pref_del = QPushButton("Удалить выбранное")
        b_pref_del.setObjectName("danger")
        b_pref_del.setCursor(Qt.PointingHandCursor)
        b_pref_del.clicked.connect(self._pref_delete_clicked)
        self._reg_i18n(b_pref_del, "remind.del", "text")
        prow.addWidget(b_pref_add)
        prow.addWidget(b_pref_del)
        pv.addLayout(prow)
        v.addWidget(prefs_card)

        # ---- Блок 9: Единый редактор фактов памяти «Что Ной знает» + Ночной дайджест ----
        facts_card = self._card()
        fv = QVBoxLayout(facts_card)
        fv.setContentsMargins(16, 14, 16, 14)
        fv.setSpacing(8)
        fhead = FlowLayout(margin=0, spacing=8)
        fhead.addWidget(self._card_title("Факты памяти", "memory.workbench_facts"))
        self.btn_mem_facts_refresh = QPushButton("↻ Обновить факты")
        self.btn_mem_facts_refresh.setObjectName("ghost")
        self.btn_mem_facts_refresh.setCursor(Qt.PointingHandCursor)
        self.btn_mem_facts_refresh.clicked.connect(
            self._mem_request_facts
        )
        self._reg_i18n(self.btn_mem_facts_refresh, "memory.refresh_facts", "text")
        self.btn_mem_fact_edit = QPushButton("✎ Править")
        self.btn_mem_fact_edit.setObjectName("ghost")
        self.btn_mem_fact_edit.setCursor(Qt.PointingHandCursor)
        self.btn_mem_fact_edit.clicked.connect(self._mem_fact_edit_clicked)
        self._reg_i18n(self.btn_mem_fact_edit, "memory.edit_fact", "text")
        self.btn_mem_fact_del = QPushButton("✕ Забыть")
        self.btn_mem_fact_del.setObjectName("danger")
        self.btn_mem_fact_del.setCursor(Qt.PointingHandCursor)
        self.btn_mem_fact_del.clicked.connect(self._mem_fact_del_clicked)
        self._reg_i18n(self.btn_mem_fact_del, "memory.forget_fact", "text")
        self._mem_fact_copy = self._memory_button("memory.workbench_copy")
        self._mem_fact_copy.clicked.connect(self._mem_copy_fact)
        for button in (self.btn_mem_facts_refresh, self.btn_mem_fact_edit,
                       self.btn_mem_fact_del, self._mem_fact_copy):
            fhead.addWidget(button)
        fv.addLayout(fhead)
        filters = FlowLayout(spacing=8)
        key = "memory.workbench_query"
        self._mem_fact_query = self._reg_i18n(QLineEdit(), key, "placeholder")
        self._reg_i18n(self._mem_fact_query, key, "accessible")
        self._mem_fact_query.setClearButtonEnabled(True)
        self._mem_fact_topic = QComboBox()
        self._reg_i18n(self._mem_fact_topic, "memory.workbench_topics", "accessible")
        filters.addWidget(self._mem_fact_query)
        filters.addWidget(self._mem_fact_topic)
        fv.addLayout(filters)
        self._mem_fact_count = QLabel()
        self._mem_fact_count.setObjectName("pageSub")
        self._mem_fact_count.setWordWrap(True)
        fv.addWidget(self._mem_fact_count)
        self.mem_facts_list = QListWidget()
        self.mem_facts_list.setWordWrap(True)
        self.mem_facts_list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.mem_facts_list.setMaximumHeight(175)
        self.mem_facts_list.currentItemChanged.connect(self._mem_update_fact_preview)
        self.mem_facts_list.itemActivated.connect(lambda _item: self._mem_fact_edit_clicked())
        fv.addWidget(self.mem_facts_list)
        self._mem_fact_preview = self._memory_reader("memory.workbench_preview", 104)
        fv.addWidget(self._mem_fact_preview)
        v.addWidget(facts_card)

        digest_card = self._card()
        dv = QVBoxLayout(digest_card)
        dv.setContentsMargins(16, 14, 16, 14)
        dv.addWidget(self._card_title("Дайджест памяти", "memory.workbench_digest"))
        digest_actions = FlowLayout(spacing=8)
        self._mem_digest_period = QComboBox()
        self._reg_i18n(self._mem_digest_period, "memory.workbench_period", "accessible")
        for hours, key in ((24, "memory.workbench_day"), (72, "memory.workbench_three"),
                           (168, "memory.workbench_week")):
            self._mem_digest_period.addItem(self._aurora_text(key), hours)
            self._reg_i18n(self._mem_digest_period, key, f"combo:{self._mem_digest_period.count() - 1}")
        self.btn_mem_digest = self._memory_button("memory.digest")
        self.btn_mem_digest.clicked.connect(self._mem_request_digest)
        self._mem_digest_copy = self._memory_button("memory.workbench_copy")
        self._mem_digest_copy.setEnabled(False)
        self._mem_digest_copy.clicked.connect(self._mem_copy_digest)
        for control in (self._mem_digest_period, self.btn_mem_digest, self._mem_digest_copy):
            digest_actions.addWidget(control)
        dv.addLayout(digest_actions)
        self.mem_digest_lab = self._memory_reader("memory.workbench_digest_empty", 165)
        dv.addWidget(self.mem_digest_lab)
        self._mem_digest_status = QLabel()
        self._mem_digest_status.setObjectName("pageSub")
        self._mem_digest_status.setWordWrap(True)
        dv.addWidget(self._mem_digest_status)
        self._mem_digest_pending = None
        self._mem_digest_timer = QTimer(w)
        self._mem_digest_timer.setSingleShot(True)
        self._mem_digest_timer.timeout.connect(self._mem_digest_timeout)
        v.addWidget(digest_card)
        self._mem_facts_cache = []
        self._mem_fact_query.textChanged.connect(self._mem_render_facts)
        self._mem_fact_topic.currentIndexChanged.connect(self._mem_render_facts)
        self._mem_refresh_facts_locale()

        self.clear_btn = QPushButton(f"Стереть диалоги профиля «{self._profile_v}»")
        self.clear_btn.setObjectName("danger")
        self.clear_btn.setCursor(Qt.PointingHandCursor)
        self.clear_btn.setMinimumWidth(320)
        self.clear_btn.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Fixed)
        self.clear_btn.setToolTip("Удалит только диалоги текущего профиля — "
                                  "диалоги и память других людей останутся на месте")
        self.clear_btn.clicked.connect(self._clear_memory)
        v.addWidget(self.clear_btn)
        self.mem_clear_note = QLabel(
            "Удаление касается ТОЛЬКО активного профиля: у каждого своя память, "
            "чужие диалоги не пострадают.")
        self.mem_clear_note.setObjectName("pageSub")
        self.mem_clear_note.setWordWrap(True)
        v.addWidget(self.mem_clear_note)
        v.addStretch(1)

        scroll.setWidget(content)
        outer.addWidget(scroll)
        return w

    def _reflow_memory_grids(self) -> None:
        side = self._sidebar_widget.width() if getattr(self, "_sidebar_widget", None) is not None else 0
        avail = max(240, self.width() - side - 64)
        if getattr(self, "_mem_stat_grid", None) is not None and getattr(self, "_mem_stat_cards", None):
            cols = 3 if avail >= 620 else (2 if avail >= 400 else 1)
            self._grid_set_cols(self._mem_stat_grid, self._mem_stat_cards, cols, stretch_rows=False)
        if getattr(self, "prefs_grid", None) is not None and getattr(self, "_pref_cells", None):
            pcols = 3 if avail >= 720 else (2 if avail >= 450 else 1)
            self._grid_set_cols(self.prefs_grid, self._pref_cells, pcols, stretch_rows=False)
        if getattr(self, "clear_btn", None) is not None:
            self.clear_btn.setMinimumWidth(min(320, max(160, avail - 40)))

    def _fill_prefs(self, items: list[dict]) -> None:
        """Категории предпочтений: кино, игры, музыка, еда, работа, интересы…"""
        self._prefs_cache = items
        self._pref_cells = []
        self.prefs_grid.setProperty("cols", None)
        # чистим сетку без призраков (скрываем и открепляем до deleteLater)
        while self.prefs_grid.count():
            it = self.prefs_grid.takeAt(0)
            w = it.widget() if it is not None else None
            if w is not None:
                w.hide()
                w.setParent(None)
                w.deleteLater()
        groups: dict[str, list[dict]] = {}
        for it in items:
            groups.setdefault(it.get("category", "прочее"), []).append(it)
        if not items:
            self.prefs_grid.invalidate()
            self.prefs_result.setText(
                "Пока пусто. Пройдите анкету («Пройти анкету заново») или просто "
                "говорите в чате: «я люблю пиццу», «мой любимый фильм — Матрица».")
            return
        pref_icon_map = {
            "кино": "film",
            "игры": "zap",
            "музыка": "volume-up",
            "еда": "coffee",
            "работа": "code",
            "режим": "clock",
            "интересы": "sparkle",
            "люди": "users",
            "характер": "star",
            "места": "globe",
        }
        ordered_cats = list(PREF_CATEGORIES)
        known_cats = {c[0] for c in PREF_CATEGORIES}
        for extra_cat in groups:
            if extra_cat not in known_cats:
                ordered_cats.append((extra_cat, "📌", str(extra_cat).capitalize()))
        for cat, _icon, title in ordered_cats:
            vals = groups.get(cat)
            if not vals:
                continue
            cell = QFrame()
            cell.setObjectName("prefCell")
            cv = QVBoxLayout(cell)
            cv.setContentsMargins(10, 8, 10, 8)
            cv.setSpacing(3)
            head_row = QHBoxLayout()
            head_row.setContentsMargins(0, 0, 0, 0)
            head_row.setSpacing(6)
            ic_lbl = QLabel()
            ic_lbl.setFixedSize(15, 15)
            ic_lbl.setStyleSheet("background: transparent;")
            _pic = _qicon(pref_icon_map.get(cat, "star"))
            if _pic is not None:
                ic_lbl.setPixmap(_pic.pixmap(14, 14))
                head_row.addWidget(ic_lbl, 0, Qt.AlignVCenter)
            cap2 = QLabel(str(title))
            cap2.setWordWrap(True)
            cap2.setStyleSheet(f"color:{ACCENT_TEXT}; font-weight:700; font-size:12px;"
                               "background: transparent;")
            head_row.addWidget(cap2, 1)
            cv.addLayout(head_row)
            for it_ in vals[:5]:
                lab = QLabel(f"• {it_['value']}")
                lab.setWordWrap(True)
                lab.setStyleSheet(f"color:{TEXT1}; font-size:12px; background: transparent;")
                cv.addWidget(lab)
            if len(vals) > 5:
                more = QLabel(f"…и ещё {len(vals) - 5}")
                more.setStyleSheet(f"color:{TEXT2}; font-size:11px; background: transparent;")
                cv.addWidget(more)
            self._pref_cells.append(cell)
        self._reflow_memory_grids()
        self.prefs_grid.invalidate()
        self.prefs_grid.activate()
        self.prefs_result.setText(
            f"Предпочтений: {len(items)} в {len(groups)} категориях. Это приватные данные "
            f"профиля «{self._profile_v}» — хранятся только на этом компьютере.")

    def _pref_add_clicked(self) -> None:
        cats = [c[0] for c in PREF_CATEGORIES]
        cat, ok = QInputDialog.getItem(
            self, "Добавить предпочтение", "Категория:", cats, 6, False)
        if not ok:
            return
        val, ok = QInputDialog.getText(
            self, "Добавить предпочтение", f"Что записать в «{cat}»:")
        if ok and val.strip():
            self.bus.send({"type": "prefs.add", "category": cat, "value": val.strip()})

    def _pref_delete_clicked(self) -> None:
        # удаление через диалог выбора значения (сетка — только просмотр)
        if not self._prefs_cache:
            self.prefs_result.setText("Пока нечего удалять — список предпочтений пуст.")
            return
        rows = [f"[{it['category']}] {it['value']}" for it in self._prefs_cache]
        val, ok = QInputDialog.getItem(
            self, "Удалить предпочтение", "Что удалить:", rows, 0, False)
        if not ok:
            return
        idx = rows.index(val)
        self.bus.send({"type": "prefs.delete", "id": self._prefs_cache[idx]["id"]})

    def _memory_button(self, key: str) -> QPushButton:
        button = self._reg_i18n(QPushButton(self._aurora_text(key)), key)
        button.setObjectName("ghost")
        button.setCursor(Qt.PointingHandCursor)
        return button

    def _memory_reader(self, key: str, height: int) -> QPlainTextEdit:
        reader = QPlainTextEdit()
        reader.setReadOnly(True)
        reader.setPlaceholderText(self._aurora_text(key))
        self._reg_i18n(reader, key, "placeholder")
        self._reg_i18n(reader, key, "accessible")
        reader.setFixedHeight(height)
        return reader

    def _mem_request_facts(self) -> None:
        self.bus.send({"type": "mind.action", "action": "what_i_know", "limit": 100,
                       "expected_profile": self._profile_v})

    def _mem_fill_facts(self, items: list[dict]) -> None:
        self._mem_facts_cache = list(items or [])
        self._mem_refresh_facts_locale()

    def _mem_refresh_facts_locale(self) -> None:
        combo = self._mem_fact_topic
        topic = combo.currentData()
        blocked = combo.blockSignals(True)
        try:
            combo.clear()
            combo.addItem(self._aurora_text("memory.workbench_topics"), None)
            topics = sorted({str(it.get("topic") or "") for it in self._mem_facts_cache},
                            key=catalog_search_text)
            for value in topics:
                combo.addItem(value or self._aurora_text("memory.workbench_untagged"), value)
            combo.setCurrentIndex(max(0, combo.findData(topic)))
        finally:
            combo.blockSignals(blocked)
        self._mem_render_facts()

    def _mem_render_facts(self, *_args) -> None:
        lst = self.mem_facts_list
        old = lst.currentItem()
        sid = old.data(Qt.UserRole) if old is not None else None
        query = catalog_search_text(self._mem_fact_query.text()).split()
        topic = self._mem_fact_topic.currentData()
        lst.clear()
        for fact in self._mem_facts_cache:
            value = str(fact.get("topic") or "")
            text = str(fact.get("content") or "")
            nid = fact.get("id")
            if topic is not None and topic != value:
                continue
            if not all(word in catalog_search_text(f"{value} {text}") for word in query):
                continue
            prefix = f"[{value}] " if value else ""
            excerpt = " ".join(text.split())
            if len(excerpt) > 180:
                excerpt = excerpt[:179] + "…"
            row = QListWidgetItem(prefix + excerpt)
            row.setData(Qt.UserRole, nid)
            row.setData(Qt.UserRole + 1, text)
            lst.addItem(row)
            if sid is not None and sid == nid:
                lst.setCurrentItem(row)
        total = len(self._mem_facts_cache)
        count = lst.count()
        key = "memory.workbench_empty" if not total else (
            "memory.workbench_no_match" if not count else "memory.workbench_count")
        self._mem_fact_count.setText(i18n.tr(key, getattr(self, "_ui_lang", "ru"), shown=count, total=total))
        self._mem_update_fact_preview()

    def _mem_update_fact_preview(self, *_args) -> None:
        selected = self.mem_facts_list.currentItem()
        text = str(selected.data(Qt.UserRole + 1) or "") if selected is not None else ""
        self._mem_fact_preview.setPlainText(text)
        self._mem_fact_copy.setEnabled(bool(text))
        actionable = selected is not None and selected.data(Qt.UserRole) is not None
        self.btn_mem_fact_edit.setEnabled(actionable)
        self.btn_mem_fact_del.setEnabled(actionable)

    def _mem_copy_fact(self) -> None:
        text = self._mem_fact_preview.toPlainText()
        if text:
            QApplication.clipboard().setText(text)

    def _mem_fact_edit_clicked(self) -> None:
        item = self.mem_facts_list.currentItem()
        if item is None or item.data(Qt.UserRole) is None:
            return
        nid = item.data(Qt.UserRole)
        text = str(item.data(Qt.UserRole + 1) or "")
        profile = self._profile_v
        value, ok = QInputDialog.getMultiLineText(self, self._aurora_text("memory.edit_fact"),
                                                 self._aurora_text("memory.workbench_preview"), text)
        if ok and value.strip() and value.strip() != text.strip() and profile == self._profile_v:
            self.bus.send({"type": "mind.action", "action": "edit", "id": int(nid),
                           "content": value.strip(), "expected_profile": profile})

    def _mem_fact_del_clicked(self) -> None:
        item = self.mem_facts_list.currentItem()
        if item is None or item.data(Qt.UserRole) is None:
            return
        nid = item.data(Qt.UserRole)
        profile = self._profile_v
        excerpt = str(item.data(Qt.UserRole + 1) or "")[:220]
        answer = QMessageBox.question(
            self, self._aurora_text("memory.forget_fact"),
            f"<span>{escape(self._aurora_text('memory.workbench_confirm'))}<br>{escape(excerpt)}</span>",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if answer == QMessageBox.Yes and self._profile_v == profile:
            self.bus.send({"type": "mind.action", "action": "forget", "id": int(nid),
                           "expected_profile": profile})

    def _mem_request_digest(self) -> None:
        if self._mem_digest_pending is not None:
            return
        rid = uuid4().hex
        self._mem_digest_pending = rid
        self.btn_mem_digest.setEnabled(False)
        self._mem_digest_status.setText(self._aurora_text("memory.workbench_working"))
        self._mem_digest_timer.start(15_000)
        self.bus.send({"type": "mind.action", "action": "daily_digest", "rid": rid,
                       "hours": self._mem_digest_period.currentData(), "expected_profile": self._profile_v})

    def _mem_finish_digest(self, msg: dict, text: str) -> bool:
        rid = msg.get("rid")
        if rid and self._mem_digest_pending != rid:
            return False
        if rid:
            self._mem_digest_pending = None
            self._mem_digest_timer.stop()
            self.btn_mem_digest.setEnabled(True)
            self._mem_digest_status.setText("" if msg.get("ok") else
                                            self._aurora_text("memory.workbench_failed"))
        if msg.get("ok"):
            self.mem_digest_lab.setPlainText(text)
            self._mem_digest_copy.setEnabled(bool(text))
        return True

    def _mem_digest_timeout(self) -> None:
        self._mem_finish_digest({"rid": self._mem_digest_pending, "ok": False}, "")

    def _mem_copy_digest(self) -> None:
        text = self.mem_digest_lab.toPlainText()
        if text:
            QApplication.clipboard().setText(text)

    def _reset_memory_for_profile(self) -> None:
        self._mem_digest_timer.stop()
        self._mem_digest_pending = None
        self.btn_mem_digest.setEnabled(True)
        self._mem_digest_copy.setEnabled(False)
        self._mem_digest_status.clear()
        self.mem_digest_lab.clear()
        self._mem_fact_query.clear()
        self._mem_fact_topic.setCurrentIndex(0)
        self._mem_fill_facts([])
        self._fill_prefs([])

    def _clear_memory(self) -> None:
        box = QMessageBox(self)
        box.setWindowTitle("Очистка памяти")
        box.setIcon(QMessageBox.Warning)
        box.setText(f"Стереть диалоги профиля «{self._profile_v}»?")
        box.setInformativeText(
            "Будут удалены только беседы ЭТОГО профиля — история и память других "
            "профилей останутся на месте. Это необратимо.")
        yes = box.addButton("Стереть", QMessageBox.YesRole)
        box.addButton("Отмена", QMessageBox.NoRole)
        box.exec()
        if box.clickedButton() is yes:
            self.bus.send({"type": "memory.clear"})
            self._clear_chat()
            self._append_bubble("noah", "Память этого профиля очищена. Начнём с чистого листа!", brain="система")
            self.bus.send({"type": "stats.get"})

    def _mind_page(self) -> QWidget:
        # см. также 7 новых страниц ниже (_studio_page .. _mind_pro_page)
        w = QWidget()
        outer = QVBoxLayout(w)
        outer.setContentsMargins(22, 20, 22, 20)
        outer.setSpacing(12)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        content = QWidget()
        v = QVBoxLayout(content)
        v.setContentsMargins(0, 0, 8, 2)
        v.setSpacing(12)

        cap = QLabel("Разум")
        cap.setObjectName("page")
        v.addWidget(cap)
        sub = QLabel("Разум Ной — память, идеи и модули саморазвития. Ной сам "
                     "запоминает факты о вас, придумывает идеи и может запускать "
                     "модули самоанализа. Всё локально, в SQLite data/mind/.")
        sub.setObjectName("pageSub")
        sub.setWordWrap(True)
        self._reg_i18n(sub, "mind.sub", "text")
        v.addWidget(sub)

        # ---------------- статус разума
        status_card = self._card()
        sv = QVBoxLayout(status_card)
        sv.setContentsMargins(16, 14, 16, 14)
        sv.setSpacing(6)
        sv.addWidget(self._card_title("Состояние разума", "mind.status_title"))
        self.mind_status_v = QLabel("Загрузка…")
        self.mind_status_v.setObjectName("heroSub")
        self.mind_status_v.setWordWrap(True)
        sv.addWidget(self.mind_status_v)
        srow = QHBoxLayout()
        b_evolve = QPushButton("Саморазвитие: —")
        b_evolve.setObjectName("ghost")
        b_evolve.setCursor(Qt.PointingHandCursor)
        b_evolve.setToolTip("Включить/выключить циклы самоанализа (раз в 30 минут)")
        b_evolve.clicked.connect(self._mind_toggle_evolve)
        b_review = QPushButton("Проверить себя")
        b_review.setObjectName("ghost")
        b_review.setCursor(Qt.PointingHandCursor)
        b_review.setToolTip("Запустить цикл самоанализа прямо сейчас")
        b_review.clicked.connect(self._mind_review)
        self._reg_i18n(b_review, "mind.review_btn", "text")
        srow.addWidget(b_evolve)
        srow.addWidget(b_review)
        srow.addStretch(1)
        sv.addLayout(srow)
        self.mind_evolve_btn = b_evolve
        v.addWidget(status_card)

        # ---------------- память (факты)
        mem_card = self._card()
        mv = QVBoxLayout(mem_card)
        mv.setContentsMargins(16, 14, 16, 14)
        mv.setSpacing(8)
        mhead = QHBoxLayout()
        mhead.addWidget(self._card_title("Память — факты и размышления"))
        mhead.addStretch(1)
        b_remember = QPushButton("＋ Запомнить факт")
        b_remember.setObjectName("ghost")
        b_remember.setCursor(Qt.PointingHandCursor)
        b_remember.clicked.connect(self._mind_add_note)
        mhead.addWidget(b_remember)
        mv.addLayout(mhead)
        self.mind_notes_v = QLabel("Загрузка…")
        self.mind_notes_v.setObjectName("pageSub")
        self.mind_notes_v.setWordWrap(True)
        mv.addWidget(self.mind_notes_v)
        self.mind_notes_list = QListWidget()
        self.mind_notes_list.setObjectName("mindList")
        self.mind_notes_list.setWordWrap(True)
        self.mind_notes_list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.mind_notes_list.setMinimumHeight(140)
        mv.addWidget(self.mind_notes_list, 1)
        mnrow = QHBoxLayout()
        self.mind_note_text = QLineEdit()
        self.mind_note_text.setPlaceholderText("Факт, который Ной должен запомнить…")
        mnrow.addWidget(self.mind_note_text, 1)
        b_note_add = QPushButton("Запомнить")
        b_note_add.setObjectName("ghost")
        b_note_add.setCursor(Qt.PointingHandCursor)
        b_note_add.clicked.connect(self._mind_add_note)
        mnrow.addWidget(b_note_add)
        mv.addLayout(mnrow)
        b_note_del = QPushButton("Удалить выбранный факт")
        b_note_del.setObjectName("danger")
        b_note_del.setCursor(Qt.PointingHandCursor)
        b_note_del.clicked.connect(self._mind_del_note)
        mv.addWidget(b_note_del)
        v.addWidget(mem_card)

        # ---------------- идеи
        ide_card = self._card()
        iv = QVBoxLayout(ide_card)
        iv.setContentsMargins(16, 14, 16, 14)
        iv.setSpacing(8)
        iv.addWidget(self._card_title("Идеи — что Ной придумал"))
        self.mind_ideas_v = QLabel("Загрузка…")
        self.mind_ideas_v.setObjectName("pageSub")
        self.mind_ideas_v.setWordWrap(True)
        iv.addWidget(self.mind_ideas_v)
        self.mind_ideas_list = QListWidget()
        self.mind_ideas_list.setObjectName("mindList")
        self.mind_ideas_list.setWordWrap(True)
        self.mind_ideas_list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.mind_ideas_list.setMinimumHeight(120)
        iv.addWidget(self.mind_ideas_list, 1)
        irow = QHBoxLayout()
        self.mind_idea_text = QLineEdit()
        self.mind_idea_text.setPlaceholderText("Идея (Ной придумывает автоматически и по вашей просьбе)…")
        irow.addWidget(self.mind_idea_text, 1)
        b_idea_add = QPushButton("＋ Сказать идею")
        b_idea_add.setObjectName("ghost")
        b_idea_add.setCursor(Qt.PointingHandCursor)
        b_idea_add.clicked.connect(self._mind_add_idea)
        irow.addWidget(b_idea_add)
        iv.addLayout(irow)
        iroww = QHBoxLayout()
        b_idea_approve = QPushButton("Одобрить выбранную")
        b_idea_approve.setObjectName("ghost")
        b_idea_approve.setCursor(Qt.PointingHandCursor)
        b_idea_approve.clicked.connect(self._mind_approve_idea)
        b_idea_done = QPushButton("Выполнено")
        b_idea_done.setObjectName("ghost")
        b_idea_done.setCursor(Qt.PointingHandCursor)
        b_idea_done.clicked.connect(self._mind_done_idea)
        b_idea_reject = QPushButton("Отклонить")
        b_idea_reject.setObjectName("danger")
        b_idea_reject.setCursor(Qt.PointingHandCursor)
        b_idea_reject.clicked.connect(self._mind_reject_idea)
        iroww.addWidget(b_idea_approve)
        iroww.addWidget(b_idea_done)
        iroww.addWidget(b_idea_reject)
        iv.addLayout(iroww)
        v.addWidget(ide_card)

        # ---------------- модули
        mod_card = self._card()
        odv = QVBoxLayout(mod_card)
        odv.setContentsMargins(16, 14, 16, 14)
        odv.setSpacing(8)
        odv.addWidget(self._card_title("Модули саморазвития"))
        self.mind_modules_v = QLabel("Загрузка…")
        self.mind_modules_v.setObjectName("pageSub")
        self.mind_modules_v.setWordWrap(True)
        odv.addWidget(self.mind_modules_v)
        self.mind_modules_list = QListWidget()
        self.mind_modules_list.setObjectName("mindList")
        odv.addWidget(self.mind_modules_list, 1)
        mrow = QHBoxLayout()
        b_mod_run = QPushButton("Запустить выбранный модуль")
        b_mod_run.setObjectName("ghost")
        b_mod_run.setCursor(Qt.PointingHandCursor)
        b_mod_run.clicked.connect(self._mind_run_module)
        mrow.addWidget(b_mod_run)
        mrow.addStretch(1)
        odv.addLayout(mrow)
        self.mind_mod_result = QLabel("")
        self.mind_mod_result.setObjectName("pageSub")
        self.mind_mod_result.setWordWrap(True)
        odv.addWidget(self.mind_mod_result)
        v.addWidget(mod_card)

        # ---------------- граф знаний (v0.33.27 + Блок 3 интерактивный холст)
        gr_card = self._card()
        gv = QVBoxLayout(gr_card)
        gv.setContentsMargins(16, 14, 16, 14)
        gv.setSpacing(8)
        ghead = FlowLayout(margin=0, spacing=8)
        _g_title = self._card_title("Граф знаний — связи между сущностями")
        ghead.addWidget(_g_title)
        b_gsync = QPushButton("↻ Синхронизировать из памяти")
        b_gsync.setObjectName("ghost")
        b_gsync.setCursor(Qt.PointingHandCursor)
        b_gsync.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        b_gsync.clicked.connect(self._mind_graph_sync)
        ghead.addWidget(b_gsync)
        b_gstat = QPushButton("Статистика")
        b_gstat.setObjectName("ghost")
        b_gstat.setCursor(Qt.PointingHandCursor)
        b_gstat.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        b_gstat.clicked.connect(self._mind_graph_stats)
        ghead.addWidget(b_gstat)
        gv.addLayout(ghead)
        self.mind_graph_text = QLineEdit()
        self.mind_graph_text.setPlaceholderText("Сущность: например «Пользователь» или «Ной»")
        self.mind_graph_text.setFixedHeight(38)
        gv.addWidget(self.mind_graph_text)
        grow = QHBoxLayout()
        b_gfind = QPushButton("Найти в графе")
        b_gfind.setObjectName("ghost")
        b_gfind.setCursor(Qt.PointingHandCursor)
        b_gfind.clicked.connect(self._mind_graph_find)
        grow.addWidget(b_gfind)
        grow.addStretch(1)
        gv.addLayout(grow)
        try:
            from noah.knowledge_graph_view import create_knowledge_graph_canvas
            self.mind_graph_canvas = create_knowledge_graph_canvas(gr_card)
            self.mind_graph_canvas.nodeSelected.connect(self._on_graph_node_selected)
            gv.addWidget(self.mind_graph_canvas)
        except Exception:
            self.mind_graph_canvas = None
        self.mind_graph_v = QLabel("Граф знаний: вызовите статистику или поищите сущность.")
        self.mind_graph_v.setObjectName("pageSub")
        self.mind_graph_v.setWordWrap(True)
        gv.addWidget(self.mind_graph_v)
        v.addWidget(gr_card)

        # ---------------- пул агентов, метрики IPW и MCP
        ag_card = self._card()
        agv = QVBoxLayout(ag_card)
        agv.setContentsMargins(16, 14, 16, 14)
        agv.setSpacing(8)
        ahead = QHBoxLayout()
        ahead.addWidget(self._card_title("Пул агентов, IPW и MCP (Мозг v2)"))
        ahead.addStretch(1)
        b_ag_ref = QPushButton("↻ Обновить пул")
        b_ag_ref.setObjectName("ghost")
        b_ag_ref.setCursor(Qt.PointingHandCursor)
        b_ag_ref.clicked.connect(self._refresh_agents_pool)
        ahead.addWidget(b_ag_ref)
        agv.addLayout(ahead)
        self.mind_agents_v = QLabel("Пул агентов: загрузка статуса, IPW и MCP…")
        self.mind_agents_v.setObjectName("pageSub")
        self.mind_agents_v.setWordWrap(True)
        agv.addWidget(self.mind_agents_v)
        self.mind_agents_list = QListWidget()
        self.mind_agents_list.setObjectName("mindList")
        agv.addWidget(self.mind_agents_list, 1)
        self.mind_agent_goal = QLineEdit()
        self.mind_agent_goal.setPlaceholderText("Сложная задача для планировщика и под-агентов…")
        self.mind_agent_goal.setFixedHeight(38)
        agv.addWidget(self.mind_agent_goal)
        agrow = FlowLayout(margin=0, spacing=8)
        b_ag_plan = QPushButton("Составить план")
        b_ag_plan.setObjectName("ghost")
        b_ag_plan.setCursor(Qt.PointingHandCursor)
        b_ag_plan.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        b_ag_plan.clicked.connect(self._agents_plan_clicked)
        b_ag_run = QPushButton("▶ Запустить пул")
        b_ag_run.setObjectName("ghost")
        b_ag_run.setCursor(Qt.PointingHandCursor)
        b_ag_run.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        b_ag_run.clicked.connect(self._agents_run_clicked)
        b_ag_cancel = QPushButton("Отменить задачу")
        b_ag_cancel.setObjectName("danger")
        b_ag_cancel.setCursor(Qt.PointingHandCursor)
        b_ag_cancel.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        b_ag_cancel.clicked.connect(self._agents_cancel_clicked)
        agrow.addWidget(b_ag_plan)
        agrow.addWidget(b_ag_run)
        agrow.addWidget(b_ag_cancel)
        agv.addLayout(agrow)
        v.addWidget(ag_card)

        scroll.setWidget(content)
        outer.addWidget(scroll, 1)
        # запоминаем элементы для обновления
        self._mind_cache = {}
        return w

    def _refresh_mind(self) -> None:
        self.bus.send({"type": "mind.status"})
        self.bus.send({"type": "mind.list", "kind": "notes", "limit": 100})
        self.bus.send({"type": "mind.list", "kind": "ideas", "limit": 50})
        self.bus.send({"type": "mind.list", "kind": "modules"})
        self.bus.send({"type": "mind.action", "action": "graph_stats"})
        self.bus.send({"type": "mind.action", "action": "graph_snapshot"})
        self.bus.send({"type": "agents.status"})

    def _refresh_agents_pool(self) -> None:
        self.bus.send({"type": "agents.status"})

    def _agents_plan_clicked(self) -> None:
        goal = self.mind_agent_goal.text().strip()
        if not goal:
            self._toast(APP_NAME, "Сначала введите цель задачи для планировщика.", 4000)
            return
        self.bus.send({"type": "agents.plan", "goal": goal})

    def _agents_run_clicked(self) -> None:
        goal = self.mind_agent_goal.text().strip()
        if not goal:
            self._toast(APP_NAME, "Сначала введите цель задачи для пула агентов.", 4000)
            return
        self.bus.send({"type": "agents.run", "goal": goal})

    def _agents_cancel_clicked(self) -> None:
        it = self.mind_agents_list.currentItem()
        tid = str(it.data(Qt.UserRole) or "") if it else ""
        if not tid:
            self._toast(APP_NAME, "Выберите задачу в списке пула агентов.", 4000)
            return
        self.bus.send({"type": "agents.cancel", "task_id": tid})

    def _fill_agents_pool(self, pool: dict, ipw: dict | None = None, mcp: dict | None = None) -> None:
        counts = (pool or {}).get("counts") or {}
        ipw_d = ipw or {}
        vram = ipw_d.get("vram") or {}
        mcp_d = mcp or {}
        vram_txt = (
            f"{vram.get('used_gb', 0)}/{vram.get('budget_gb', 5.5)} ГБ ({vram.get('status', '?')})"
            if vram.get("gpu_present") else f"лимит {vram.get('budget_gb', 5.5)} ГБ (CPU/облако)"
        )
        self.mind_agents_v.setText(
            f"Задач: {counts.get('total', 0)} (в работе: {counts.get('running', 0)}, "
            f"подтв.: {counts.get('waiting_confirm', 0)}, готово: {counts.get('done', 0)}) · "
            f"IPW: {ipw_d.get('avg_tps', 0)} tok/с (индекс {ipw_d.get('avg_ipw', 0)}) · "
            f"VRAM: {vram_txt} · MCP: {mcp_d.get('tools_count', 0)} инстр."
        )
        self.mind_agents_list.clear()
        for t in (pool or {}).get("tasks") or []:
            tid = str(t.get("task_id") or "?")
            st = str(t.get("status") or "?")
            goal = str(t.get("goal") or "")[:75]
            steps = t.get("steps") or []
            roles = " → ".join(str(s.get("role") or "?") for s in steps)
            item = QListWidgetItem(f"{tid} [{st}] {goal}  ({roles})")
            item.setData(Qt.UserRole, tid)
            self.mind_agents_list.addItem(item)

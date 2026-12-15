"""Panel content feature mixin.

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

from noah.personal import PREF_CATEGORIES, WIZARD_STEPS

from pathlib import Path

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

from noah.ui.panel_components import (
    _AdaptiveScrollArea, Backdrop, CursorGlow, NotificationBubble, TitleBar,
    _KeyTestWorker, _ModelPickWorker, BusBridge,
)

from noah import config as cfgmod

import os

from noah import supervisor as supervisor_mod

import time

class _PanelContentMixin:
    """Implementation slice composed into :class:`noah.ui.panel.Panel`."""

    def _remind_page(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(22, 20, 22, 20)
        v.setSpacing(12)

        cap = QLabel("Напоминания")
        cap.setObjectName("page")
        v.addWidget(cap)
        self.remind_result = QLabel("Напоминание можно написать ОДНОЙ строкой — время Ной поймёт сам.")
        self.remind_result.setObjectName("pageSub")
        self.remind_result.setWordWrap(True)
        v.addWidget(self.remind_result)

        self.remind_list = QListWidget()
        self.remind_list.setWordWrap(True)
        self.remind_list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.remind_list.setTextElideMode(Qt.ElideNone)
        v.addWidget(self.remind_list, 2)

        arch_cap = QLabel("·  АРХИВ УВЕДОМЛЕНИЙ — ОБЩИЙ ДЛЯ ВСЕХ ПРОФИЛЕЙ")
        arch_cap.setObjectName("navGroup")
        self._reg_i18n(arch_cap, "remind.arch_group", "text")
        v.addWidget(arch_cap)
        self.notify_list = QListWidget()
        self.notify_list.setWordWrap(True)
        self.notify_list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.notify_list.setTextElideMode(Qt.ElideNone)
        self.notify_list.setToolTip("Здесь остаётся каждое сработавшее напоминание — "
                                    "видно обоим, кто сидит за компьютером")
        v.addWidget(self.notify_list, 1)

        form = self._card()
        fv = QHBoxLayout(form)
        fv.setContentsMargins(14, 12, 14, 12)
        fv.setSpacing(8)
        # v0.9.2: ОДНА строка — хозяин: «если ИИ отрабатывает и понимает время,
        # вторая строка лишняя». Пишем как в чате: «напомни через 5 мин таблетки».
        self.rem_text = QLineEdit()
        self.rem_text.setPlaceholderText(
            "Одной строкой: напомни через 5 мин выпить таблетки · маме позвонить в 18:30 · завтра полить цветы")
        self._reg_i18n(self.rem_text, "remind.ph", "placeholder")
        self.rem_text.setFixedHeight(38)
        self.rem_text.returnPressed.connect(self._add_reminder_clicked)
        add_btn = QPushButton("Добавить")
        add_btn.setCursor(Qt.PointingHandCursor)
        add_btn.clicked.connect(self._add_reminder_clicked)
        self._reg_i18n(add_btn, "remind.add", "text")
        del_btn = QPushButton("Удалить выбранное")
        del_btn.setObjectName("danger")
        del_btn.setCursor(Qt.PointingHandCursor)
        del_btn.clicked.connect(self._remove_reminder_clicked)
        self._reg_i18n(del_btn, "remind.del", "text")
        fv.addWidget(self.rem_text, 1)
        fv.addWidget(add_btn)
        fv.addWidget(del_btn)
        v.addWidget(form)

        arch_row = QHBoxLayout()
        self.arch_result = QLabel("Сработавшие напоминания остаются здесь, даже если панель была закрыта.")
        self.arch_result.setObjectName("pageSub")
        self.arch_result.setWordWrap(True)
        clear_arch_btn = QPushButton("Очистить архив")
        clear_arch_btn.setObjectName("ghost")
        clear_arch_btn.setCursor(Qt.PointingHandCursor)
        clear_arch_btn.setToolTip("Удалить все записи из архива уведомлений (для всех профилей)")
        clear_arch_btn.clicked.connect(
            lambda: self.bus.send({"type": "notifications.clear"}))
        self._reg_i18n(clear_arch_btn, "remind.clear_arch", "text")
        arch_row.addWidget(self.arch_result, 1)
        arch_row.addWidget(clear_arch_btn)
        v.addLayout(arch_row)
        return w

    def _add_reminder_clicked(self) -> None:
        """v0.9.2: одна строка — время Ной понимает сам (поле «когда» убрано).

        Время проверяем СРАЗУ на стороне панели: непонятное время ловим
        локально и показываем подсказку, при успехе сразу «Сохраняю…» и
        свежий список — без перезапуска и без ожидания ядра."""
        text = self.rem_text.text().strip()
        when = None
        if not text:
            self.remind_result.setText(
                "Напишите напоминание одной строкой — время прямо в тексте: "
                "«напомни через 5 мин выпить таблетки», «маме позвонить в 18:30», "
                "«завтра полить цветы».")
            return
        # мгновенная локальная проверка (модуль чистый python, импортируем спокойно)
        try:
            from noah.reminders import parse_due, parse_reminder_input
            t2, w2 = parse_reminder_input(text)
            if w2 and parse_due(w2) is not None:
                text, when = t2, w2
        except Exception:
            pass  # проверка не удалась — ядро ответит своей диагностикой
        if when is None:
            self.remind_result.setText(
                "Время не понял. Пишите время прямо в строке: «напомни через 5 мин "
                "выпить таблетки», «маме позвонить в 18:30», «завтра полить цветы», "
                "«через 30 секунд включить музыку», «27.10 18:00 сдать отчёт».")
            return
        self.bus.send({"type": "reminders.add", "text": text, "when": when})
        self.remind_result.setText("Сохраняю…")
        self.rem_text.clear()
        # подстраховка: список придёт от ядра, но попросим ещё раз
        self.bus.send({"type": "reminders.list"})

    def _remove_reminder_clicked(self) -> None:
        item = self.remind_list.currentItem()
        if item is None:
            self.remind_result.setText("Выберите напоминание в списке для удаления.")
            return
        rid = item.data(Qt.UserRole)
        if rid:
            self.bus.send({"type": "reminders.remove", "id": rid})

    def _fill_reminders(self, items: list[dict]) -> None:
        self._reminders_cache = items
        self.remind_list.clear()
        if not items:
            self.remind_result.setText("Активных напоминаний нет. Добавьте ниже — я не забуду.")
        else:
            for r in items:
                when = time.strftime("%d.%m.%Y %H:%M", time.localtime(r.get("due_ts", 0)))
                row = QListWidgetItem(f"№{r['id']} · {when} — {r.get('text', '')}")
                _ic = _qicon("clock")
                if _ic is not None:
                    row.setIcon(_ic)
                row.setData(Qt.UserRole, r.get("id"))
                self.remind_list.addItem(row)
            self.remind_result.setText(f"Активных напоминаний: {len(items)}.")
        near = sorted(items, key=lambda r: r.get("due_ts", 0))[:3]
        if hasattr(self, "btn_home_rem_done"):
            self.btn_home_rem_done.setVisible(bool(near))
        if near:
            lines = [f"{time.strftime('%d.%m %H:%M', time.localtime(r.get('due_ts', 0)))} — {r.get('text', '')}"
                     for r in near]
            self.home_remind.setText("\n".join(lines))
        else:
            self.home_remind.setText("Пока ничего не запланировано.")
        if self.island is not None:
            try:
                self.island.model.set_reminders(items)
                self.island.refresh_display()
            except Exception:
                pass

    def _fill_notifications(self, items: list[dict]) -> None:
        """Архив уведомлений — общий для всех профилей (v0.8.0)."""
        self.notify_list.clear()
        if not items:
            self.arch_result.setText(
                "Архив пуст. Когда время напоминания придёт, оно появится здесь "
                "и в баннере, и в трее — ничего больше не «просто пропадёт».")
            return
        for n in items:
            when = time.strftime("%d.%m.%Y %H:%M", time.localtime(n.get("ts", 0)))
            who = f" · {n['profile']}" if n.get("profile") else ""
            row = QListWidgetItem(f"{when}{who} — {n.get('text', '')}")
            _ic = _qicon("clock")
            if _ic is not None:
                row.setIcon(_ic)
            row.setData(Qt.UserRole, n.get("id"))
            self.notify_list.addItem(row)
        self.arch_result.setText(f"Уведомлений в архиве: {len(items)} (общий для всех профилей).")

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
        fhead.addWidget(self._card_title("Факты памяти и Ночной дайджест", "memory.facts_title"))
        self.btn_mem_digest = QPushButton("🌙 Собрать дайджест")
        self.btn_mem_digest.setObjectName("ghost")
        self.btn_mem_digest.setCursor(Qt.PointingHandCursor)
        self.btn_mem_digest.clicked.connect(
            lambda: self.bus.send({"type": "mind.action", "action": "daily_digest", "hours": 24})
        )
        self._reg_i18n(self.btn_mem_digest, "memory.digest", "text")
        self.btn_mem_facts_refresh = QPushButton("↻ Обновить факты")
        self.btn_mem_facts_refresh.setObjectName("ghost")
        self.btn_mem_facts_refresh.setCursor(Qt.PointingHandCursor)
        self.btn_mem_facts_refresh.clicked.connect(
            lambda: self.bus.send({"type": "mind.action", "action": "what_i_know"})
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
        fhead.addWidget(self.btn_mem_digest)
        fhead.addWidget(self.btn_mem_facts_refresh)
        fhead.addWidget(self.btn_mem_fact_edit)
        fhead.addWidget(self.btn_mem_fact_del)
        fv.addLayout(fhead)

        self.mem_facts_list = QListWidget()
        self.mem_facts_list.setWordWrap(True)
        self.mem_facts_list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.mem_facts_list.setTextElideMode(Qt.ElideNone)
        self.mem_facts_list.setMaximumHeight(165)
        fv.addWidget(self.mem_facts_list)

        self.mem_digest_lab = QLabel(
            "Нажмите «Собрать дайджест», чтобы увидеть сводку новых фактов, "
            "отложенных задач (Park & Resume) и напоминаний за последние 24 часа."
        )
        self.mem_digest_lab.setObjectName("pageSub")
        self.mem_digest_lab.setWordWrap(True)
        fv.addWidget(self.mem_digest_lab)
        v.addWidget(facts_card)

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

    def _mem_fill_facts(self, items: list[dict]) -> None:
        lst = getattr(self, "mem_facts_list", None)
        if lst is None:
            return
        lst.clear()
        self._mem_facts_cache = list(items or [])
        for it in self._mem_facts_cache[:80]:
            nid = it.get("id")
            topic = f"[{it['topic']}] " if it.get("topic") else ""
            txt = str(it.get("content") or "").strip()
            row = QListWidgetItem(f"#{nid} · {topic}{txt[:280]}")
            row.setToolTip(txt)
            row.setData(Qt.UserRole, nid)
            row.setData(Qt.UserRole + 1, txt)
            lst.addItem(row)

    def _mem_fact_edit_clicked(self) -> None:
        lst = getattr(self, "mem_facts_list", None)
        item = lst.currentItem() if lst is not None else None
        if item is None:
            return
        nid = item.data(Qt.UserRole)
        cur_txt = str(item.data(Qt.UserRole + 1) or "")
        new_txt, ok = QInputDialog.getText(
            self, "Редактировать факт памяти", f"Факт #{nid}:", text=cur_txt
        )
        if ok and new_txt.strip() and nid is not None:
            self.bus.send({"type": "mind.action", "action": "edit", "id": int(nid), "content": new_txt.strip()})

    def _mem_fact_del_clicked(self) -> None:
        lst = getattr(self, "mem_facts_list", None)
        item = lst.currentItem() if lst is not None else None
        if item is None:
            return
        nid = item.data(Qt.UserRole)
        if nid is not None:
            self.bus.send({"type": "mind.action", "action": "forget", "id": int(nid)})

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

    def _reg_i18n(self, widget, key: str, kind: str = "text"):
        """Зарегистрировать виджет для живой смены языка через _apply_ui_language."""
        if not hasattr(self, "_i18n_bindings") or self._i18n_bindings is None:
            self._i18n_bindings = []
        self._i18n_bindings.append((widget, key, kind))
        return widget

    def _reg_form_row(self, fl_obj: QFormLayout, label_txt: str, field, key: str = ""):
        """Добавить строку в QFormLayout с локализуемым QLabel слева."""
        lbl = QLabel(label_txt)
        fl_obj.addRow(lbl, field)
        if key:
            self._reg_i18n(lbl, key, "text")
        return lbl

    def _browse_into(self, line_edit: QLineEdit, mode: str = "file",
                     caption: str = "Выбор пути", filt: str = "All Files (*)") -> None:
        """Открыть диалог выбора файла или папки и записать путь в QLineEdit."""
        start_dir = line_edit.text().strip() or str(Path.home())
        if mode == "dir":
            chosen = QFileDialog.getExistingDirectory(self, caption, start_dir)
        else:
            chosen, _ = QFileDialog.getOpenFileName(self, caption, start_dir, filt)
        if chosen:
            line_edit.setText(chosen)

    def _wrap_scroll_page(self, title: str, subtitle: str,
                          title_key: str = "", sub_key: str = ""):
        w = QWidget()
        outer = QVBoxLayout(w)
        outer.setContentsMargins(22, 20, 22, 20)
        outer.setSpacing(12)
        scroll = _AdaptiveScrollArea()
        content = QWidget()
        v = QVBoxLayout(content)
        v.setContentsMargins(0, 0, 8, 2)
        v.setSpacing(12)
        cap = QLabel(title)
        cap.setObjectName("page")
        cap.setWordWrap(True)
        if title_key:
            self._reg_i18n(cap, title_key, "text")
        v.addWidget(cap)
        sub = QLabel(subtitle)
        sub.setObjectName("pageSub")
        sub.setWordWrap(True)
        if sub_key:
            self._reg_i18n(sub, sub_key, "text")
        v.addWidget(sub)
        scroll.setWidget(content)
        outer.addWidget(scroll, 1)
        return w, v

    def _studio_page(self) -> QWidget:
        w, v = self._wrap_scroll_page(
            "Студия (картинки, видео, книги)",
            "Генерация изображений, видео, фильмов, текстов и многоглавых книг (.md/.docx/.pdf/.fb2) "
            "с автовыгрузкой VRAM под тяжёлые движки ComfyUI и MoneyPrinterTurbo.",
            title_key="studio.title",
            sub_key="studio.sub",
        )
        c1 = self._card()
        cv1 = QVBoxLayout(c1)
        cv1.setContentsMargins(16, 14, 16, 14)
        cv1.setSpacing(8)
        cv1.addWidget(self._card_title("Создать медиа или книгу"))
        self.studio_prompt = QLineEdit()
        self.studio_prompt.setPlaceholderText("Промпт / тема книги, фильма, текста или ролика…")
        self._reg_i18n(self.studio_prompt, "studio.prompt_ph", "placeholder")
        cv1.addWidget(self.studio_prompt)
        r1 = QHBoxLayout()
        self.studio_book_title = QLineEdit()
        self.studio_book_title.setPlaceholderText("Название книги (для экспорта книги)")
        self.studio_book_title.setMinimumWidth(180)
        self._reg_i18n(self.studio_book_title, "studio.title_ph", "placeholder")
        self.studio_chapters_lbl = QLabel("Глав:")
        self.studio_chapters_lbl.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        self._reg_i18n(self.studio_chapters_lbl, "studio.chapters_lbl", "text")
        self.studio_chapters = QSpinBox()
        self.studio_chapters.setRange(1, 20)
        self.studio_chapters.setValue(3)
        self.studio_chapters.setMinimumWidth(68)
        self.studio_chapters.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        self.studio_book_fmt = QComboBox()
        self.studio_book_fmt.addItems(["md", "docx", "pdf", "fb2"])
        self.studio_book_fmt.setSizeAdjustPolicy(QComboBox.AdjustToContents)
        self.studio_book_fmt.setMinimumWidth(82)
        self.studio_book_fmt.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        _no_wheel(self.studio_book_fmt)
        r1.addWidget(self.studio_book_title, 2)
        r1.addWidget(self.studio_chapters_lbl)
        r1.addWidget(self.studio_chapters)
        r1.addWidget(self.studio_book_fmt)
        cv1.addLayout(r1)
        r2 = FlowLayout(margin=0, spacing=8)
        self._studio_action_btns: list[QPushButton] = []
        for lbl, key, act in (
            ("🎨 Картинка", "studio.image", "image"),
            ("🎬 Видео", "studio.video", "video"),
            ("🎞 Фильм", "studio.movie", "movie"),
            ("📝 Текст", "studio.text", "text"),
            ("📚 Книга", "studio.book", "book"),
            ("↻ Галерея и движки", "", "status"),
        ):
            b = QPushButton(lbl)
            b.setObjectName("ghost")
            b.setCursor(Qt.PointingHandCursor)
            if key:
                self._reg_i18n(b, key, "text")
            b.clicked.connect(lambda _=False, a=act: self._studio_send(a))
            r2.addWidget(b)
            if act in ("image", "video", "movie", "text", "book"):
                self._studio_action_btns.append(b)
        b_comfy = QPushButton("▶ ComfyUI")
        b_comfy.setObjectName("ghost")
        b_comfy.setCursor(Qt.PointingHandCursor)
        b_comfy.clicked.connect(lambda: self._studio_send_engine("comfyui", "start"))
        r2.addWidget(b_comfy)
        b_comfy_inst = QPushButton("⬇ Установить ComfyUI")
        b_comfy_inst.setObjectName("ghost")
        b_comfy_inst.setCursor(Qt.PointingHandCursor)
        b_comfy_inst.setToolTip("Установить ComfyUI в папку движков Студии (git clone + pip)")
        b_comfy_inst.clicked.connect(lambda: self._studio_send_engine("comfyui", "install"))
        r2.addWidget(b_comfy_inst)
        b_mp = QPushButton("▶ MoneyPrinter")
        b_mp.setObjectName("ghost")
        b_mp.setCursor(Qt.PointingHandCursor)
        b_mp.clicked.connect(lambda: self._studio_send_engine("moneyprinter", "start"))
        r2.addWidget(b_mp)
        b_mp_inst = QPushButton("⬇ Установить MoneyPrinter")
        b_mp_inst.setObjectName("ghost")
        b_mp_inst.setCursor(Qt.PointingHandCursor)
        b_mp_inst.setToolTip("Установить MoneyPrinterTurbo в папку движков Студии (git clone + pip)")
        b_mp_inst.clicked.connect(lambda: self._studio_send_engine("moneyprinter", "install"))
        r2.addWidget(b_mp_inst)
        self._studio_action_btns.extend([b_comfy, b_comfy_inst, b_mp, b_mp_inst])
        cv1.addLayout(r2)
        self.studio_prog = QProgressBar()
        self.studio_prog.setRange(0, 100)
        self.studio_prog.setValue(0)
        self.studio_prog.setTextVisible(False)
        self.studio_prog.hide()
        cv1.addWidget(self.studio_prog)
        self.studio_out = QPlainTextEdit()
        self.studio_out.setReadOnly(True)
        self.studio_out.setMinimumHeight(140)
        cv1.addWidget(self.studio_out)
        gal_row = QHBoxLayout()
        gal_lbl = QLabel("Локальная галерея (двойной клик откроет файл):")
        gal_lbl.setObjectName("pageSub")
        self._reg_i18n(gal_lbl, "studio.gallery", "text")
        gal_row.addWidget(gal_lbl, 1)
        b_gal_open = QPushButton("📂 Открыть файл")
        b_gal_open.setObjectName("ghost")
        b_gal_open.setCursor(Qt.PointingHandCursor)
        self._reg_i18n(b_gal_open, "btn.open", "text")
        b_gal_open.clicked.connect(self._studio_open_selected)
        gal_row.addWidget(b_gal_open)
        cv1.addLayout(gal_row)
        self.studio_gallery_list = QListWidget()
        self.studio_gallery_list.setMinimumHeight(120)
        self.studio_gallery_list.itemDoubleClicked.connect(lambda _it: self._studio_open_selected())
        cv1.addWidget(self.studio_gallery_list)
        v.addWidget(c1)
        v.addStretch(1)
        return w

    def _studio_set_busy(self, busy: bool) -> None:
        for b in getattr(self, "_studio_action_btns", []) or []:
            try:
                b.setEnabled(not busy)
            except Exception:
                pass

    def _studio_send_engine(self, engine: str, sub: str = "start") -> None:
        self._studio_set_busy(True)
        if hasattr(self, "studio_prog"):
            self.studio_prog.setValue(10)
            self.studio_prog.show()
        if hasattr(self, "studio_out"):
            verb = "Устанавливаю" if sub == "install" else "Запускаю"
            self.studio_out.setPlainText(f"{verb} движок {engine}…")
        self.bus.send({
            "type": "studio.action",
            "action": "engine",
            "sub": sub,
            "engine": engine,
        })

    def _studio_open_selected(self) -> None:
        lst = getattr(self, "studio_gallery_list", None)
        if lst is None or lst.currentItem() is None:
            self._toast(APP_NAME, "Выберите файл в галерее Студии.", 3000)
            return
        it = lst.currentItem()
        p = str(it.data(Qt.UserRole) or "").strip()
        if not p:
            txt = it.text()
            if "(" in txt and txt.endswith(")"):
                p = txt.rsplit("(", 1)[-1][:-1].strip()
        if p and p.startswith(("http://", "https://")):
            QDesktopServices.openUrl(QUrl(p))
        elif p and Path(p).exists():
            QDesktopServices.openUrl(QUrl.fromLocalFile(p))
        elif p:
            self.bus.send({"type": "studio.action", "action": "open", "path": p})

    def _studio_send(self, action: str) -> None:
        if action in ("image", "video", "movie", "text", "book", "engine"):
            self._studio_set_busy(True)
        if hasattr(self, "studio_prog"):
            if action in ("image", "video", "movie", "text", "book", "engine"):
                self.studio_prog.setValue(8)
                self.studio_prog.show()
            else:
                self.studio_prog.hide()
        if hasattr(self, "studio_out") and action != "status":
            self.studio_out.setPlainText("Выполняю запрос в Студии…")
        ch = int(self.studio_chapters.value()) if hasattr(self, "studio_chapters") else 3
        prompt_val = self.studio_prompt.text().strip()
        self.bus.send({
            "type": "studio.action",
            "action": action,
            "prompt": prompt_val,
            "script": prompt_val,
            "title": self.studio_book_title.text().strip(),
            "chapters": ch,
            "fmt": self.studio_book_fmt.currentText(),
        })

    def _appgen_page(self) -> QWidget:
        w, v = self._wrap_scroll_page(
            "Генератор приложений (Appgen)",
            "Full-stack генерация через LLM + двухфазное код-ревью, окно прогресса, "
            "живой раннер с логами, автоисправление ошибок, темы и ветки дизайна.",
            title_key="appgen.title",
            sub_key="appgen.sub",
        )
        c = self._card()
        cv = QVBoxLayout(c)
        cv.setContentsMargins(16, 14, 16, 14)
        cv.setSpacing(8)
        cv.addWidget(self._card_title("Проект и управление"))
        r_in = FlowLayout(margin=0, spacing=8)
        self.appgen_name = QLineEdit()
        self.appgen_name.setPlaceholderText("Имя приложения (пусто — придумаю сам из описания)")
        self.appgen_name.setMinimumWidth(240)
        self._reg_i18n(self.appgen_name, "appgen.name_ph", "placeholder")
        self.appgen_kind = QComboBox()
        self.appgen_kind.addItems(["web", "fullstack", "python"])
        _no_wheel(self.appgen_kind)
        self.appgen_tpl = QComboBox()
        self.appgen_tpl.addItems(["default", "landing", "dashboard", "portfolio", "tool", "store"])
        _no_wheel(self.appgen_tpl)
        self.appgen_theme = QComboBox()
        self.appgen_theme.addItems(["ocean", "emerald", "sunset", "dark", "light"])
        _no_wheel(self.appgen_theme)
        r_in.addWidget(self.appgen_name)
        r_in.addWidget(self.appgen_kind)
        r_in.addWidget(self.appgen_tpl)
        r_in.addWidget(self.appgen_theme)
        cv.addLayout(r_in)
        self.appgen_desc = QLineEdit()
        self.appgen_desc.setPlaceholderText("ТЗ / описание: что должно делать приложение…")
        self._reg_i18n(self.appgen_desc, "appgen.prompt_ph", "placeholder")
        cv.addWidget(self.appgen_desc)
        self.appgen_design_query = QLineEdit()
        self.appgen_design_query.setPlaceholderText(
            "UI/UX Pro Max запрос (напр. fintech dark glassmorphism dashboard, необязательно)…"
        )
        cv.addWidget(self.appgen_design_query)
        self.appgen_prog = QProgressBar()
        self.appgen_prog.setRange(0, 100)
        self.appgen_prog.setValue(0)
        self.appgen_prog.setTextVisible(False)
        cv.addWidget(self.appgen_prog)
        rb = FlowLayout(margin=0, spacing=8)
        for lbl, key, act in (
            ("⚡ Создать", "appgen.generate", "generate"),
            ("▶ Запустить", "appgen.start", "start"),
            ("■ Стоп", "appgen.stop", "stop"),
            ("🎨 Применить тему", "", "style"),
            ("✨ UI/UX Дизайн", "", "ui_ux_design"),
            ("📜 Логи", "", "logs"),
            ("🛠 Исправить ошибку", "", "autofix"),
            ("🌿 Сохранить ветку", "", "branch"),
            ("↻ Список", "appgen.list", "list"),
        ):
            b = QPushButton(lbl)
            b.setObjectName("ghost")
            b.setCursor(Qt.PointingHandCursor)
            if key:
                self._reg_i18n(b, key, "text")
            b.clicked.connect(lambda _=False, a=act: self._appgen_send(a))
            rb.addWidget(b)
        self.appgen_open_url_btn = QPushButton("🌐 Открыть в браузере")
        self.appgen_open_url_btn.setObjectName("ghost")
        self.appgen_open_url_btn.setCursor(Qt.PointingHandCursor)
        self.appgen_open_url_btn.setEnabled(False)
        self.appgen_open_url_btn.clicked.connect(self._appgen_open_url)
        rb.addWidget(self.appgen_open_url_btn)
        b_app_dir = QPushButton("📂 Папка")
        b_app_dir.setObjectName("ghost")
        b_app_dir.setCursor(Qt.PointingHandCursor)
        b_app_dir.setToolTip("Открыть папку с созданными приложениями")
        b_app_dir.clicked.connect(self._appgen_open_folder)
        rb.addWidget(b_app_dir)
        cv.addLayout(rb)
        apps_hdr = QLabel("Созданные приложения (клик — выбрать, двойной клик — запустить):")
        apps_hdr.setObjectName("pageSub")
        cv.addWidget(apps_hdr)
        self.appgen_apps_list = QListWidget()
        self.appgen_apps_list.setMinimumHeight(92)
        self.appgen_apps_list.setMaximumHeight(130)
        self.appgen_apps_list.setStyleSheet(
            f"QListWidget {{ background: {BG2}; border: 1px solid {BORDER}; border-radius: 10px; padding: 4px; }}"
        )
        self.appgen_apps_list.itemClicked.connect(self._appgen_select_item)
        self.appgen_apps_list.itemDoubleClicked.connect(
            lambda it: (self._appgen_select_item(it), self._appgen_send("start"))
        )
        cv.addWidget(self.appgen_apps_list)
        self.appgen_out = QPlainTextEdit()
        self.appgen_out.setReadOnly(True)
        self.appgen_out.setMinimumHeight(180)
        cv.addWidget(self.appgen_out)
        v.addWidget(c)
        v.addStretch(1)
        return w

    def _appgen_select_item(self, it) -> None:
        if it is None:
            return
        slug = str(it.data(Qt.UserRole) or it.text().split(" ", 1)[0]).strip()
        self.appgen_name.setText(slug)
        self._appgen_last_url = ""
        try:
            from noah.actions.appgen import _path
            app_dir = _path(slug)
            self._appgen_last_dir = app_dir
            idx = os.path.join(app_dir, "index.html")
            if os.path.isfile(idx):
                self._appgen_last_entry = idx
                if hasattr(self, "appgen_open_url_btn"):
                    self.appgen_open_url_btn.setEnabled(True)
            else:
                self._appgen_last_entry = ""
                if hasattr(self, "appgen_open_url_btn"):
                    self.appgen_open_url_btn.setEnabled(False)
        except Exception:
            pass

    def _appgen_open_url(self) -> None:
        url = str(getattr(self, "_appgen_last_url", "") or "").strip()
        if url:
            QDesktopServices.openUrl(QUrl(url))
            return
        entry = str(getattr(self, "_appgen_last_entry", "") or "").strip()
        if entry and Path(entry).is_file():
            QDesktopServices.openUrl(QUrl.fromLocalFile(entry))
            return
        slug = self.appgen_name.text().strip()
        if slug:
            try:
                from noah.actions.appgen import _path
                idx = os.path.join(_path(slug), "index.html")
                if os.path.isfile(idx):
                    QDesktopServices.openUrl(QUrl.fromLocalFile(idx))
                    return
            except Exception:
                pass
        self._toast(APP_NAME, "Сначала создайте или запустите приложение.", 3000)

    def _appgen_open_folder(self) -> None:
        try:
            from noah.actions.appgen import _apps_dir, _path
            slug = self.appgen_name.text().strip()
            target = _path(slug) if (slug and os.path.isdir(_path(slug))) else _apps_dir()
            QDesktopServices.openUrl(QUrl.fromLocalFile(target))
        except Exception as exc:
            self._toast(APP_NAME, f"Не удалось открыть папку: {exc}", 3000)

    def _appgen_send(self, action: str) -> None:
        slug = self.appgen_name.text().strip()
        if action in ("start", "stop", "logs", "autofix", "style", "branch", "files") and not slug:
            if hasattr(self, "appgen_out"):
                self.appgen_out.setPlainText("Сначала выберите приложение из списка или введите его имя.")
            return
        if hasattr(self, "appgen_prog") and action == "generate":
            self.appgen_prog.setValue(5)
        if hasattr(self, "appgen_out") and action not in ("list", "logs"):
            self.appgen_out.setPlainText("Выполняю операцию…")
        msg = {
            "type": "appgen.action",
            "action": action,
            "name": slug,
            "slug": slug,
            "description": self.appgen_desc.text().strip(),
            "design_query": (
                self.appgen_design_query.text().strip()
                if hasattr(self, "appgen_design_query") else ""
            ),
            "kind": self.appgen_kind.currentText(),
            "template": self.appgen_tpl.currentText(),
            "theme": self.appgen_theme.currentText() if hasattr(self, "appgen_theme") else "ocean",
        }
        if action == "branch":
            msg["sub"] = "save"
            msg["branch"] = "variant-1"
        self.bus.send(msg)

    def _archmap_page(self) -> QWidget:
        w, v = self._wrap_scroll_page(
            "Карта архитектуры (Archmap)",
            "Построение графа зависимостей проекта или текстового описания в SVG, PNG "
            "и интерактивный оффлайновый HTML-просмотрщик с zoom/pan и инспектором.",
            title_key="archmap.title",
            sub_key="archmap.sub",
        )
        c = self._card()
        cv = QVBoxLayout(c)
        cv.setContentsMargins(16, 14, 16, 14)
        cv.setSpacing(8)
        repo_row = QHBoxLayout()
        self.archmap_repo = QLineEdit()
        self.archmap_repo.setPlaceholderText("Путь к локальной папке или GitHub URL (пусто — пакет Ноя)")
        self._reg_i18n(self.archmap_repo, "archmap.root_ph", "placeholder")
        b_repo_browse = QPushButton("📁 Обзор…")
        b_repo_browse.setObjectName("ghost")
        b_repo_browse.setCursor(Qt.PointingHandCursor)
        self._reg_i18n(b_repo_browse, "btn.browse", "text")
        b_repo_browse.clicked.connect(
            lambda: self._browse_into(self.archmap_repo, mode="dir", caption="Выберите папку проекта")
        )
        repo_row.addWidget(self.archmap_repo, 1)
        repo_row.addWidget(b_repo_browse)
        cv.addLayout(repo_row)
        self.archmap_desc = QLineEdit()
        self.archmap_desc.setPlaceholderText("Или описание: Gateway -> Auth -> Postgres; Worker -> Redis")
        cv.addWidget(self.archmap_desc)
        r = FlowLayout(margin=0, spacing=8)
        b_gen = QPushButton("🗺 Построить (SVG + HTML)")
        b_gen.setObjectName("ghost")
        b_gen.setCursor(Qt.PointingHandCursor)
        self._reg_i18n(b_gen, "archmap.build", "text")
        b_gen.clicked.connect(self._archmap_build_clicked)
        b_svg = QPushButton("🖼 Открыть SVG")
        b_svg.setObjectName("ghost")
        b_svg.setCursor(Qt.PointingHandCursor)
        self._reg_i18n(b_svg, "archmap.svg", "text")
        b_svg.clicked.connect(self._open_archmap_svg)
        b_open = QPushButton("🌐 Открыть HTML-карту")
        b_open.setObjectName("ghost")
        b_open.setCursor(Qt.PointingHandCursor)
        self._reg_i18n(b_open, "archmap.html", "text")
        b_open.clicked.connect(self._open_archmap_html)
        r.addWidget(b_gen)
        r.addWidget(b_svg)
        r.addWidget(b_open)
        cv.addLayout(r)
        self._archmap_html_path = ""
        self._archmap_svg_path = ""
        self.archmap_out = QPlainTextEdit()
        self.archmap_out.setReadOnly(True)
        self.archmap_out.setMinimumHeight(180)
        cv.addWidget(self.archmap_out)
        v.addWidget(c)
        v.addStretch(1)
        return w

    def _archmap_build_clicked(self) -> None:
        if hasattr(self, "archmap_out"):
            self.archmap_out.setPlainText("Строю карту архитектуры…")
        self.bus.send({
            "type": "archmap.action",
            "action": "generate",
            "fmt": "svg",
            "repo_path": self.archmap_repo.text().strip(),
            "description": self.archmap_desc.text().strip(),
        })

    def _open_archmap_html(self) -> None:
        p = str(getattr(self, "_archmap_html_path", "") or "")
        if p and Path(p).is_file():
            QDesktopServices.openUrl(QUrl.fromLocalFile(p))
        else:
            self._toast(APP_NAME, "Сначала постройте карту архитектуры.", 4000)

    def _open_archmap_svg(self) -> None:
        p = str(getattr(self, "_archmap_svg_path", "") or "")
        if p and Path(p).is_file():
            QDesktopServices.openUrl(QUrl.fromLocalFile(p))
        else:
            self._toast(APP_NAME, "Сначала постройте карту архитектуры (SVG).", 4000)

    def _security_page(self) -> QWidget:
        w, v = self._wrap_scroll_page(
            "Безопасность, Песочница и Обслуживание",
            "Единый центр: статус Надзирателя (DLP + whitelist + автоадаптация), Песочница, "
            "аудит кода, URL и файлов, скан хвостов/карантин, бэкапы ОС и игровых сейвов.",
            title_key="security.title",
            sub_key="security.sub",
        )
        # Живая панель Надзирателя и сетевого белого списка
        g_card = self._card()
        gv = QVBoxLayout(g_card)
        gv.setContentsMargins(16, 14, 16, 14)
        gv.setSpacing(8)
        gv.addWidget(self._card_title("🛡 Надзиратель и сетевой белый список"))
        self.lbl_sec_guard_status = QLabel("Загрузка статуса Надзирателя…")
        self.lbl_sec_guard_status.setObjectName("heroSub")
        self.lbl_sec_guard_status.setWordWrap(True)
        gv.addWidget(self.lbl_sec_guard_status)

        g_top = FlowLayout(margin=0, spacing=8)
        self.cb_sec_auto_adapt = QCheckBox("Автоадаптация белых списков (безопасные сервисы из настроек)")
        try:
            self.cb_sec_auto_adapt.setChecked(supervisor_mod.is_auto_adapt_enabled())
        except Exception:
            self.cb_sec_auto_adapt.setChecked(True)
        self.cb_sec_auto_adapt.toggled.connect(self._sec_auto_adapt_toggled)
        g_top.addWidget(self.cb_sec_auto_adapt)
        self.cb_sec_allow_safe_sites = QCheckBox("Доступ ко всем безопасным сайтам (кроме фишинга и опасных зон)")
        try:
            self.cb_sec_allow_safe_sites.setChecked(supervisor_mod.is_allow_all_safe_sites())
        except Exception:
            self.cb_sec_allow_safe_sites.setChecked(False)
        self.cb_sec_allow_safe_sites.toggled.connect(self._sec_allow_safe_toggled)
        g_top.addWidget(self.cb_sec_allow_safe_sites)
        btn_adapt_now = QPushButton("⚡ Адаптировать сейчас")
        btn_adapt_now.setObjectName("ghost")
        btn_adapt_now.setCursor(Qt.PointingHandCursor)
        btn_adapt_now.clicked.connect(self._adapt_hosts_clicked)
        g_top.addWidget(btn_adapt_now)
        btn_blocks = QPushButton("🚫 Блокировки")
        btn_blocks.setObjectName("ghost")
        btn_blocks.setCursor(Qt.PointingHandCursor)
        btn_blocks.clicked.connect(self._show_whitelist_blocks)
        g_top.addWidget(btn_blocks)
        btn_ext_links = QPushButton("🔗 Ссылки (HF / GitHub / 3D)")
        btn_ext_links.setObjectName("ghost")
        btn_ext_links.setCursor(Qt.PointingHandCursor)
        btn_ext_links.clicked.connect(self._show_external_links_clicked)
        g_top.addWidget(btn_ext_links)
        gv.addLayout(g_top)

        g_cand = QHBoxLayout()
        self.ed_sec_host = QLineEdit()
        self.ed_sec_host.setPlaceholderText("Домен или URL для проверки / добавления (например: api.groq.com)")
        self.ed_sec_host.setMinimumWidth(180)
        g_cand.addWidget(self.ed_sec_host, 1)
        btn_assess = QPushButton("🔎 Проверить домен")
        btn_assess.setObjectName("ghost")
        btn_assess.setCursor(Qt.PointingHandCursor)
        btn_assess.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        btn_assess.clicked.connect(self._sec_assess_host_clicked)
        g_cand.addWidget(btn_assess)
        btn_sec_add = QPushButton("➕ Добавить в whitelist")
        btn_sec_add.setCursor(Qt.PointingHandCursor)
        btn_sec_add.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        btn_sec_add.clicked.connect(self._sec_add_host_clicked)
        g_cand.addWidget(btn_sec_add)
        gv.addLayout(g_cand)
        v.addWidget(g_card)

        c = self._card()
        cv = QVBoxLayout(c)
        cv.setContentsMargins(16, 14, 16, 14)
        cv.setSpacing(8)
        url_row = QHBoxLayout()
        self.ed_sec_url = QLineEdit()
        self.ed_sec_url.setPlaceholderText("URL или домен для аудита безопасности (https://…)")
        self.ed_sec_url.setMinimumWidth(180)
        self._reg_i18n(self.ed_sec_url, "security.url_ph", "placeholder")
        b_url_chk = QPushButton("🌐 Проверить URL")
        b_url_chk.setObjectName("ghost")
        b_url_chk.setCursor(Qt.PointingHandCursor)
        b_url_chk.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        self._reg_i18n(b_url_chk, "security.audit_url", "text")
        b_url_chk.clicked.connect(lambda: self.bus.send({
            "type": "security.action", "action": "audit_url",
            "url": self.ed_sec_url.text().strip(),
        }))
        url_row.addWidget(self.ed_sec_url, 1)
        url_row.addWidget(b_url_chk)
        cv.addLayout(url_row)

        file_row = QHBoxLayout()
        self.ed_sec_audit_path = QLineEdit()
        self.ed_sec_audit_path.setPlaceholderText("Путь к файлу или архиву для анализа…")
        self.ed_sec_audit_path.setMinimumWidth(180)
        self._reg_i18n(self.ed_sec_audit_path, "security.file_ph", "placeholder")
        b_sec_browse = QPushButton("📁 Обзор…")
        b_sec_browse.setObjectName("ghost")
        b_sec_browse.setCursor(Qt.PointingHandCursor)
        b_sec_browse.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        self._reg_i18n(b_sec_browse, "btn.browse", "text")
        b_sec_browse.clicked.connect(
            lambda: self._browse_into(self.ed_sec_audit_path, mode="file", caption="Файл для аудита")
        )
        b_file_chk = QPushButton("🧪 Проверить файл")
        b_file_chk.setObjectName("ghost")
        b_file_chk.setCursor(Qt.PointingHandCursor)
        b_file_chk.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        self._reg_i18n(b_file_chk, "security.audit_file", "text")
        b_file_chk.clicked.connect(lambda: self.bus.send({
            "type": "security.action", "action": "audit_file",
            "path": self.ed_sec_audit_path.text().strip(),
        }))
        file_row.addWidget(self.ed_sec_audit_path, 1)
        file_row.addWidget(b_sec_browse)
        file_row.addWidget(b_file_chk)
        cv.addLayout(file_row)

        r = FlowLayout(margin=0, spacing=8)
        for lbl, key, act in (
            ("🛡 Статус защиты", "security.status", "status"),
            ("⚡ Отчёт адаптации", "security.adapt", "adapt_whitelist"),
            ("🔍 Аудит кода", "security.audit", "audit"),
            ("🧹 Скан хвостов", "security.leftovers", "leftovers_scan"),
            ("💾 Бэкап ОС", "security.backup", "os_backup"),
            ("🎮 Сейвы игр", "security.saves", "game_saves"),
        ):
            b = QPushButton(lbl)
            b.setObjectName("ghost")
            b.setCursor(Qt.PointingHandCursor)
            self._reg_i18n(b, key, "text")
            b.clicked.connect(lambda _=False, a=act: self.bus.send({
                "type": "security.action", "action": a,
            }))
            r.addWidget(b)
        b_game_coach = QPushButton("🎯 Игровой коуч")
        b_game_coach.setObjectName("ghost")
        b_game_coach.setCursor(Qt.PointingHandCursor)
        b_game_coach.setToolTip("Определить игру, снять экран и дать честную подсказку.")
        b_game_coach.clicked.connect(lambda: self.bus.send({
            "type": "game_coach.action", "action": "coach",
        }))
        r.addWidget(b_game_coach)

        b_bug_hunters = QPushButton("🐞 Охотники за багами")
        b_bug_hunters.setObjectName("ghost")
        b_bug_hunters.setCursor(Qt.PointingHandCursor)
        b_bug_hunters.setToolTip(
            "Запустить 3 параллельных read-only охотников за багами и собрать HTML-отчёт."
        )
        b_bug_hunters.clicked.connect(lambda: self.bus.send({
            "type": "security.action",
            "action": "bug_hunters",
            "path": self.ed_sec_audit_path.text().strip() or ".",
            "count": 3,
        }))
        r.addWidget(b_bug_hunters)

        self.btn_sec_open_artifact = QPushButton("📊 Открыть HTML-отчёт")
        self.btn_sec_open_artifact.setObjectName("ghost")
        self.btn_sec_open_artifact.setCursor(Qt.PointingHandCursor)
        self.btn_sec_open_artifact.setEnabled(False)
        self.btn_sec_open_artifact.setToolTip(
            "Открыть последний HTML-отчёт в интерактивном просмотрщике с комментариями."
        )
        self.btn_sec_open_artifact.clicked.connect(
            lambda: self._open_review_viewer(self._last_artifact_path or None)
        )
        r.addWidget(self.btn_sec_open_artifact)
        self.btn_sec_clean_leftovers = QPushButton("♻️ Убрать найденные в карантин")
        self.btn_sec_clean_leftovers.setObjectName("ghost")
        self.btn_sec_clean_leftovers.setCursor(Qt.PointingHandCursor)
        self.btn_sec_clean_leftovers.setEnabled(False)
        self._reg_i18n(self.btn_sec_clean_leftovers, "security.leftovers_clean", "text")
        self.btn_sec_clean_leftovers.clicked.connect(self._sec_clean_leftovers_clicked)
        r.addWidget(self.btn_sec_clean_leftovers)
        for lbl, comp, act in (
            ("🔬 Инспекция System Informer", "system_informer", "inspect"),
            ("🚀 Запустить System Informer", "system_informer", "start"),
            ("⚙ Winhance советы", "winhance", "advise"),
            ("🛠 Запустить Winhance", "winhance", "start"),
        ):
            bc = QPushButton(lbl)
            bc.setObjectName("ghost")
            bc.setCursor(Qt.PointingHandCursor)
            bc.clicked.connect(lambda _=False, cp=comp, a=act: self.bus.send({
                "type": "companion.action",
                "companion": cp,
                "action": a,
                "target": "security",
            }))
            r.addWidget(bc)
        cv.addLayout(r)
        self.security_out = QPlainTextEdit()
        self.security_out.setReadOnly(True)
        self.security_out.setMinimumHeight(220)
        self.security_out.setPlaceholderText(
            "Здесь появится отчёт Надзирателя, проверка доменов, журнал заблокированных запросов или аудит кода…"
        )
        cv.addWidget(self.security_out)

        self.sec_leftovers_box = QWidget()
        self.sec_leftovers_box.setVisible(False)
        lo_box = QVBoxLayout(self.sec_leftovers_box)
        lo_box.setContentsMargins(0, 6, 0, 0)
        lo_box.setSpacing(6)
        lo_hdr = FlowLayout(margin=0, spacing=8)
        self.lbl_sec_leftovers_hdr = QLabel("Кандидаты в карантин (отметьте галочкой нужные папки):")
        self.lbl_sec_leftovers_hdr.setObjectName("pageSub")
        self.lbl_sec_leftovers_hdr.setWordWrap(True)
        lo_hdr.addWidget(self.lbl_sec_leftovers_hdr)
        self.btn_sec_leftovers_all = QPushButton("☑ Выбрать все")
        self.btn_sec_leftovers_all.setObjectName("ghost")
        self.btn_sec_leftovers_all.setCursor(Qt.PointingHandCursor)
        self.btn_sec_leftovers_all.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        self.btn_sec_leftovers_all.clicked.connect(lambda: self._sec_leftovers_select_all(True))
        lo_hdr.addWidget(self.btn_sec_leftovers_all)
        self.btn_sec_leftovers_none = QPushButton("☐ Снять все")
        self.btn_sec_leftovers_none.setObjectName("ghost")
        self.btn_sec_leftovers_none.setCursor(Qt.PointingHandCursor)
        self.btn_sec_leftovers_none.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        self.btn_sec_leftovers_none.clicked.connect(lambda: self._sec_leftovers_select_all(False))
        lo_hdr.addWidget(self.btn_sec_leftovers_none)
        lo_box.addLayout(lo_hdr)
        self.sec_leftovers_list = QListWidget()
        self.sec_leftovers_list.setObjectName("leftoversList")
        self.sec_leftovers_list.setMinimumHeight(180)
        self.sec_leftovers_list.setMaximumHeight(320)
        self.sec_leftovers_list.setWordWrap(True)
        self.sec_leftovers_list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.sec_leftovers_list.setStyleSheet(
            f"QListWidget {{ background: {BG2}; border: 1px solid {BORDER}; border-radius: 10px; padding: 4px; }}"
        )
        self.sec_leftovers_list.itemChanged.connect(self._sec_leftovers_selection_changed)
        lo_box.addWidget(self.sec_leftovers_list)
        self.lbl_sec_leftovers_summary = QLabel("")
        self.lbl_sec_leftovers_summary.setObjectName("pageSub")
        self.lbl_sec_leftovers_summary.setWordWrap(True)
        lo_box.addWidget(self.lbl_sec_leftovers_summary)
        cv.addWidget(self.sec_leftovers_box)
        v.addWidget(c)

        hx_card = self._card()
        hxv = QVBoxLayout(hx_card)
        hxv.setContentsMargins(16, 14, 16, 14)
        hxv.setSpacing(8)
        hxv.addWidget(self._card_title("🧬 NeMo Helix: Guardrails, Agent Hardener, Compass & Evals"))
        self.ed_helix_input = QLineEdit()
        self.ed_helix_input.setPlaceholderText("Текст/промпт для проверки Guardrails, PII-скана или Prompt Master…")
        hxv.addWidget(self.ed_helix_input)
        hx_row = FlowLayout(margin=0, spacing=8)
        for lbl, act in (
            ("🧬 Статус Helix", "status"),
            ("⚔ Hardener (War-Game)", "harden"),
            ("🧭 Compass (Трейсы)", "compass"),
            ("📊 Evals (Closed-Book)", "eval"),
            ("✍ Eval Author", "author_eval"),
            ("🔍 PII/Secret Скан", "pii_scan"),
            ("🛡 Проверить Guardrail", "guardrail"),
            ("✨ Prompt Master", "prompt_master"),
        ):
            bhx = QPushButton(lbl)
            bhx.setObjectName("ghost")
            bhx.setCursor(Qt.PointingHandCursor)
            bhx.clicked.connect(lambda _=False, a=act: self.bus.send({
                "type": "helix.action",
                "action": a,
                "text": self.ed_helix_input.text().strip(),
                "prompt": self.ed_helix_input.text().strip(),
                "target": self.ed_helix_input.text().strip(),
            }))
            hx_row.addWidget(bhx)
        hxv.addLayout(hx_row)
        v.addWidget(hx_card)

        v.addStretch(1)
        return w

    @staticmethod
    def _sec_fmt_bytes(num: int) -> str:
        val = float(max(0, int(num or 0)))
        for unit in ("Б", "КБ", "МБ", "ГБ"):
            if val < 1024 or unit == "ГБ":
                return f"{val:.1f} {unit}" if unit in ("МБ", "ГБ") else f"{int(val)} {unit}"
            val /= 1024.0
        return f"{int(val)} Б"

    def _sec_leftovers_select_all(self, checked: bool) -> None:
        lst = getattr(self, "sec_leftovers_list", None)
        if lst is None:
            return
        state = Qt.Checked if checked else Qt.Unchecked
        lst.blockSignals(True)
        try:
            for i in range(lst.count()):
                it = lst.item(i)
                if it is not None and (it.flags() & Qt.ItemIsUserCheckable):
                    it.setCheckState(state)
        finally:
            lst.blockSignals(False)
        self._sec_leftovers_update_summary()

    def _sec_leftovers_selection_changed(self, _item=None) -> None:
        self._sec_leftovers_update_summary()

    def _sec_leftovers_update_summary(self) -> None:
        lst = getattr(self, "sec_leftovers_list", None)
        lbl = getattr(self, "lbl_sec_leftovers_summary", None)
        if lst is None or lbl is None:
            return
        total_dirs = 0
        checked_dirs = 0
        total_bytes = 0
        checked_bytes = 0
        for i in range(lst.count()):
            it = lst.item(i)
            if it is None or not (it.flags() & Qt.ItemIsUserCheckable):
                continue
            sz = int(it.data(Qt.UserRole + 1) or 0)
            total_dirs += 1
            total_bytes += sz
            if it.checkState() == Qt.Checked:
                checked_dirs += 1
                checked_bytes += sz
        lbl.setText(
            f"Отмечено к переносу в карантин: {checked_dirs} из {total_dirs} папок "
            f"({self._sec_fmt_bytes(checked_bytes)} из {self._sec_fmt_bytes(total_bytes)})."
        )

    def _sec_leftovers_populate(self, items: list[dict]) -> None:
        lst = getattr(self, "sec_leftovers_list", None)
        box = getattr(self, "sec_leftovers_box", None)
        if lst is None or box is None:
            return
        lst.blockSignals(True)
        try:
            lst.clear()
            for entry in items or []:
                if not isinstance(entry, dict):
                    continue
                kind = str(entry.get("kind") or "dir")
                path = str(entry.get("path") or "").strip()
                name = str(entry.get("name") or (Path(path).name if path else "?"))
                if kind == "dir" and path:
                    sz = int(entry.get("size") or 0)
                    files = int(entry.get("files") or 0)
                    age = int(entry.get("age_days") or 0)
                    meta = (
                        f"{self._sec_fmt_bytes(sz)} · {files} ф. · {age} дн."
                        if (sz > 0 or files > 0 or age > 0)
                        else "папка-хвост"
                    )
                    li = QListWidgetItem(f"{name} — {meta}  ·  {path}")
                    li.setFlags((li.flags() | Qt.ItemIsUserCheckable | Qt.ItemIsEnabled) & ~Qt.ItemIsSelectable)
                    li.setCheckState(Qt.Unchecked)
                    li.setData(Qt.UserRole, path)
                    li.setData(Qt.UserRole + 1, sz)
                    li.setToolTip(path)
                    lst.addItem(li)
                elif kind == "registry" and path:
                    li = QListWidgetItem(f"[реестр, только отчёт] {name}  ·  {path}")
                    li.setFlags(Qt.ItemIsEnabled)
                    li.setToolTip(path)
                    lst.addItem(li)
        finally:
            lst.blockSignals(False)
        box.setVisible(lst.count() > 0)
        self._sec_leftovers_update_summary()

    def _sec_clean_leftovers_clicked(self) -> None:
        all_paths = list(getattr(self, "_sec_leftover_paths", []) or [])
        if not all_paths:
            self._toast(APP_NAME, "Сначала запустите скан хвостов программ.", 3000)
            return
        lst = getattr(self, "sec_leftovers_list", None)
        if lst is not None and lst.count() > 0:
            paths = []
            for i in range(lst.count()):
                it = lst.item(i)
                if it is not None and (it.flags() & Qt.ItemIsUserCheckable) and it.checkState() == Qt.Checked:
                    p = str(it.data(Qt.UserRole) or "").strip()
                    if p:
                        paths.append(p)
            if not paths:
                self._toast(
                    APP_NAME,
                    "Отметьте галочками хотя бы одну папку в списке кандидатов выше.",
                    4500,
                )
                return
        else:
            paths = all_paths
        preview_names = [Path(p).name for p in paths[:8]]
        tail_more = f"\n…и ещё {len(paths) - 8}" if len(paths) > 8 else ""
        reply = QMessageBox.question(
            self,
            "Карантинная очистка",
            f"Перенести выбранные папки-хвосты ({len(paths)}) в архив-карантин?\n\n"
            + "\n".join(f"• {nm}" for nm in preview_names)
            + tail_more,
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if reply == QMessageBox.Yes:
            self.bus.send({
                "type": "security.action",
                "action": "leftovers_clean",
                "paths": paths,
            })

    def _automation_page(self) -> QWidget:
        w, v = self._wrap_scroll_page(
            "Автоматизация (n8n) и Веб-офис (Univer)",
            "Автообнаружение и запуск n8n, локальный движок правил «Триггер → Действие» "
            "и локальный табличный/текстовый веб-редактор Univer.",
            title_key="automation.title",
            sub_key="automation.sub",
        )
        c = self._card()
        cv = QVBoxLayout(c)
        cv.setContentsMargins(16, 14, 16, 14)
        cv.setSpacing(8)
        r_rule = FlowLayout(margin=0, spacing=8)
        self.auto_rule_name = QLineEdit()
        self.auto_rule_name.setPlaceholderText("Имя правила или ID воркфлоу")
        self.auto_rule_name.setMinimumWidth(240)
        self._reg_i18n(self.auto_rule_name, "automation.name_ph", "placeholder")
        self.auto_rule_trig = QComboBox()
        self.auto_rule_trig.addItems(["manual", "webhook", "schedule"])
        self.auto_rule_trig.setSizeAdjustPolicy(QComboBox.AdjustToContents)
        self.auto_rule_trig.setMinimumWidth(130)
        self.auto_rule_trig.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        _no_wheel(self.auto_rule_trig)
        self.auto_rule_act = QLineEdit()
        self.auto_rule_act.setPlaceholderText("Действие Ноя (напр. brain_ipw)")
        self.auto_rule_act.setMinimumWidth(240)
        self._reg_i18n(self.auto_rule_act, "automation.act_ph", "placeholder")
        r_rule.addWidget(self.auto_rule_name)
        r_rule.addWidget(self.auto_rule_trig)
        r_rule.addWidget(self.auto_rule_act)
        cv.addLayout(r_rule)
        r = FlowLayout(margin=0, spacing=8)
        for lbl, key, act in (
            ("↻ Статус n8n", "automation.status", "status"),
            ("▶ Запустить n8n", "automation.setup", "setup"),
            ("📋 Правила", "automation.rules", "rules"),
            ("🔗 Воркфлоу", "automation.workflows", "workflows"),
            ("➕ Добавить правило", "automation.add_rule", "add_rule"),
            ("🗑 Удалить правило", "automation.del_rule", "delete_rule"),
            ("▶ Выполнить правило", "automation.trig_rule", "trigger_rule"),
            ("📊 Веб-офис (Univer)", "automation.office_url", "office_url"),
            ("📂 Файлы офиса", "automation.office_list", "office_list"),
        ):
            b = QPushButton(lbl)
            b.setObjectName("ghost")
            b.setCursor(Qt.PointingHandCursor)
            self._reg_i18n(b, key, "text")
            b.clicked.connect(lambda _=False, a=act: self.bus.send({
                "type": "automation.action",
                "action": a,
                "name": self.auto_rule_name.text().strip(),
                "trigger": self.auto_rule_trig.currentText() if hasattr(self, "auto_rule_trig") else "manual",
                "action_name": self.auto_rule_act.text().strip() or "brain_ipw",
            }))
            r.addWidget(b)
        b_n8n_cfg = QPushButton("⚙ Настроить n8n")
        b_n8n_cfg.setObjectName("ghost")
        b_n8n_cfg.setCursor(Qt.PointingHandCursor)
        b_n8n_cfg.setToolTip("Указать URL внешнего/локального сервера n8n и API-ключ")
        b_n8n_cfg.clicked.connect(lambda: self._open_n8n_setup_dialog())
        r.addWidget(b_n8n_cfg)
        cv.addLayout(r)
        self.automation_out = QPlainTextEdit()
        self.automation_out.setReadOnly(True)
        self.automation_out.setMinimumHeight(200)
        cv.addWidget(self.automation_out)
        v.addWidget(c)

        # Блок 4: Визуальный конструктор многошаговых сценариев (Workflow Builder)
        wf_card = self._card()
        wfv = QVBoxLayout(wf_card)
        wfv.setContentsMargins(16, 14, 16, 14)
        wfv.setSpacing(8)
        wfv.addWidget(self._card_title("Визуальный конструктор сценариев (Workflow Builder)"))
        wf_row = FlowLayout(margin=0, spacing=8)
        self.wf_tpl_cmb = QComboBox()
        self.wf_tpl_cmb.addItem("Шаблон: Контроль здоровья ПК", "system_health_watch")
        self.wf_tpl_cmb.addItem("Шаблон: Сводка дня и Companion Life", "companion_pulse")
        self.wf_tpl_cmb.addItem("Шаблон: Быстрый аудит проекта", "dev_quick_audit")
        self.wf_tpl_cmb.setSizeAdjustPolicy(QComboBox.AdjustToContents)
        self.wf_tpl_cmb.setMinimumWidth(240)
        self.wf_tpl_cmb.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)
        _no_wheel(self.wf_tpl_cmb)
        wf_row.addWidget(self.wf_tpl_cmb)
        for lbl, wact in (
            ("➕ Из шаблона", "wf_create_template"),
            ("➕ Добавить шаг", "wf_add_step"),
            ("▶ Запустить цепочку", "wf_run"),
            ("↻ Список", "wf_list"),
            ("📜 История", "wf_history"),
            ("📤 Экспорт в n8n", "wf_export_n8n"),
            ("🗑 Удалить сценарий", "wf_delete"),
        ):
            wb = QPushButton(lbl)
            wb.setObjectName("ghost")
            wb.setCursor(Qt.PointingHandCursor)
            wb.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
            wb.clicked.connect(lambda _=False, a=wact: self.bus.send({
                "type": "automation.action",
                "action": a,
                "name": (
                    self.auto_rule_name.text().strip()
                    or (
                        getattr(self, "_active_wf_name", "")
                        if a in ("wf_add_step", "wf_run", "wf_export_n8n", "wf_delete")
                        else ""
                    )
                ),
                "template_id": str(self.wf_tpl_cmb.currentData() or "system_health_watch"),
                "action_name": self.auto_rule_act.text().strip() or "brain_ipw",
                "step_title": self.auto_rule_act.text().strip() or "Шаг",
            }))
            wf_row.addWidget(wb)
        wfv.addLayout(wf_row)
        try:
            from noah.workflow_builder import create_workflow_canvas
            self.wf_canvas = create_workflow_canvas(wf_card)
            wfv.addWidget(self.wf_canvas)
        except Exception:
            self.wf_canvas = None
        v.addWidget(wf_card)

        # ---- Блок 11: Канбан-доска идей и сценариев (workflows.json) ----
        kb_card = self._card()
        kbv = QVBoxLayout(kb_card)
        kbv.setContentsMargins(16, 14, 16, 14)
        kbv.setSpacing(8)
        kbv.addWidget(self._card_title("Канбан-доска: Идея → План → В работе → Готово"))
        kb_ctrl = FlowLayout(margin=0, spacing=8)
        self.kb_title_ed = QLineEdit()
        self.kb_title_ed.setPlaceholderText("Новая идея или задача для доски…")
        self.kb_title_ed.setMinimumWidth(220)
        self.kb_col_cmb = QComboBox()
        for col_k, col_lbl in (("idea", "Идея"), ("plan", "План"), ("doing", "В работе"), ("done", "Готово")):
            self.kb_col_cmb.addItem(col_lbl, col_k)
        _no_wheel(self.kb_col_cmb)
        btn_kb_add = QPushButton("＋ Карточка")
        btn_kb_add.setObjectName("primary")
        btn_kb_add.setCursor(Qt.PointingHandCursor)
        btn_kb_add.clicked.connect(self._kanban_add_clicked)
        btn_kb_move = QPushButton("↪ Перенести в колонку")
        btn_kb_move.setObjectName("ghost")
        btn_kb_move.setCursor(Qt.PointingHandCursor)
        btn_kb_move.clicked.connect(self._kanban_move_clicked)
        btn_kb_del = QPushButton("✕ Удалить")
        btn_kb_del.setObjectName("danger")
        btn_kb_del.setCursor(Qt.PointingHandCursor)
        btn_kb_del.clicked.connect(self._kanban_del_clicked)
        btn_kb_ref = QPushButton("↻ Обновить")
        btn_kb_ref.setObjectName("ghost")
        btn_kb_ref.setCursor(Qt.PointingHandCursor)
        btn_kb_ref.clicked.connect(lambda: self.bus.send({"type": "automation.action", "action": "wf_kanban_board"}))
        kb_ctrl.addWidget(self.kb_title_ed)
        kb_ctrl.addWidget(self.kb_col_cmb)
        kb_ctrl.addWidget(btn_kb_add)
        kb_ctrl.addWidget(btn_kb_move)
        kb_ctrl.addWidget(btn_kb_del)
        kb_ctrl.addWidget(btn_kb_ref)
        kbv.addLayout(kb_ctrl)

        kb_cols_row = QHBoxLayout()
        kb_cols_row.setSpacing(8)
        self._kanban_lists: dict[str, QListWidget] = {}
        for col_k, col_lbl in (("idea", "💡 Идея"), ("plan", "🗺 План"), ("doing", "⚙ В работе"), ("done", "✅ Готово")):
            col_box = QVBoxLayout()
            col_box.setSpacing(4)
            col_box.addWidget(QLabel(col_lbl))
            lst = QListWidget()
            lst.setMaximumHeight(130)
            lst.itemClicked.connect(lambda _it, ck=col_k: self._kanban_select_col(ck))
            self._kanban_lists[col_k] = lst
            col_box.addWidget(lst)
            kb_cols_row.addLayout(col_box, 1)
        kbv.addLayout(kb_cols_row)
        self._kanban_active_col = "idea"
        v.addWidget(kb_card)
        v.addStretch(1)
        return w

    def _kanban_select_col(self, col_k: str) -> None:
        self._kanban_active_col = str(col_k or "idea")

    def _kanban_selected_card_id(self) -> str:
        lists = getattr(self, "_kanban_lists", {}) or {}
        act_col = getattr(self, "_kanban_active_col", "idea")
        ordered = [act_col] + [k for k in lists if k != act_col]
        for ck in ordered:
            lst = lists.get(ck)
            if lst is not None and lst.currentItem() is not None:
                cid = str(lst.currentItem().data(Qt.UserRole) or "")
                if cid:
                    return cid
        return ""

    def _kanban_add_clicked(self) -> None:
        ttl = self.kb_title_ed.text().strip() if hasattr(self, "kb_title_ed") else ""
        if not ttl:
            return
        col = str(self.kb_col_cmb.currentData() or "idea")
        self.kb_title_ed.clear()
        self.bus.send({"type": "automation.action", "action": "wf_kanban_add", "title": ttl, "column": col})

    def _kanban_move_clicked(self) -> None:
        cid = self._kanban_selected_card_id()
        if not cid:
            return
        col = str(self.kb_col_cmb.currentData() or "plan")
        self.bus.send({"type": "automation.action", "action": "wf_kanban_move", "card_id": cid, "column": col})

    def _kanban_del_clicked(self) -> None:
        cid = self._kanban_selected_card_id()
        if not cid:
            return
        self.bus.send({"type": "automation.action", "action": "wf_kanban_delete", "card_id": cid})

    def _fill_kanban_board(self, kb: dict) -> None:
        lists = getattr(self, "_kanban_lists", {}) or {}
        cols = kb.get("columns") if isinstance(kb, dict) else {}
        if not isinstance(cols, dict):
            return
        for ck, lst in lists.items():
            lst.clear()
            for card in (cols.get(ck) or [])[:30]:
                it = QListWidgetItem(str(card.get("title") or ""))
                it.setData(Qt.UserRole, str(card.get("id") or ""))
                lst.addItem(it)

    def _search_agents_page(self) -> QWidget:
        w, v = self._wrap_scroll_page(
            "Умный поиск (FTS5 + DeepDoc) и Агенты-руки",
            "Полнотекстовый FTS5-поиск по файлам, индексация DOCX/PDF/MD в RAG, "
            "автономный браузер Browser-use, автообнаружение CLI, GUI OCR и SkillForge.",
            title_key="search_agents.title",
            sub_key="search_agents.sub",
        )
        c = self._card()
        cv = QVBoxLayout(c)
        cv.setContentsMargins(16, 14, 16, 14)
        cv.setSpacing(8)
        self.sa_query = QLineEdit()
        self.sa_query.setPlaceholderText("Запрос для FTS5-поиска или задача для браузер-агента…")
        self._reg_i18n(self.sa_query, "search_agents.query_ph", "placeholder")
        cv.addWidget(self.sa_query)
        doc_row = QHBoxLayout()
        self.sa_doc_path = QLineEdit()
        self.sa_doc_path.setPlaceholderText("Путь к документу (.md, .txt, .docx, .pdf) для DeepDoc RAG…")
        self._reg_i18n(self.sa_doc_path, "search_agents.doc_ph", "placeholder")
        b_sa_browse = QPushButton("📄 Файл…")
        b_sa_browse.setObjectName("ghost")
        b_sa_browse.setCursor(Qt.PointingHandCursor)
        self._reg_i18n(b_sa_browse, "btn.browse", "text")
        b_sa_browse.clicked.connect(lambda: self._browse_into(
            self.sa_doc_path, mode="file", caption="Документ для индексации",
            filt="Documents (*.md *.txt *.docx *.pdf *.py);;All Files (*)",
        ))
        b_sa_folder = QPushButton("📁 Папка…")
        b_sa_folder.setObjectName("ghost")
        b_sa_folder.setCursor(Qt.PointingHandCursor)
        b_sa_folder.clicked.connect(lambda: self._browse_into(
            self.sa_doc_path, mode="dir", caption="Папка проекта или документов для RAG / Code-агента",
        ))
        doc_row.addWidget(self.sa_doc_path, 1)
        doc_row.addWidget(b_sa_browse)
        doc_row.addWidget(b_sa_folder)
        cv.addLayout(doc_row)
        r = FlowLayout(margin=0, spacing=8)
        for lbl, key, act in (
            ("🔎 FTS5 поиск", "search_agents.fts", "fts_search"),
            ("📑 В RAG (DeepDoc)", "search_agents.ingest", "ingest_doc"),
            ("📁 Добавить папку в RAG", "search_agents.rag_add", "rag_add_folder"),
            ("↻ Обновить папки RAG", "search_agents.rag_sync", "rag_sync"),
            ("📋 Папки RAG", "search_agents.rag_list", "rag_list"),
            ("🗑 Убрать папку RAG", "search_agents.rag_remove", "rag_remove"),
            ("📚 Поиск по папкам RAG", "search_agents.rag_query", "rag_query"),
            ("🧭 Code-агент: обзор", "search_agents.code_inspect", "code_inspect"),
            ("📝 Code-агент: план", "search_agents.code_plan", "code_plan"),
            ("🧪 Code-агент: проверки", "search_agents.code_check", "code_check"),
            ("🚀 Запустить в браузере", "search_agents.browser_run", "browser_search"),
            ("🌐 Browser статус", "search_agents.browser", "browser_status"),
            ("⬇ Установить Browser-use", "search_agents.browser_install", "browser_install"),
            ("⌨ CLI утилиты", "search_agents.cli", "cli_discover"),
            ("👁 GUI снимок", "search_agents.gui", "gui_observe"),
            ("✨ Предложить навык", "search_agents.skill", "skill_suggest"),
        ):
            b = QPushButton(lbl)
            b.setObjectName("ghost")
            b.setCursor(Qt.PointingHandCursor)
            self._reg_i18n(b, key, "text")
            b.clicked.connect(lambda _=False, a=act: self._run_search_agent_action(a))
            r.addWidget(b)
        for lbl, comp, act in (
            ("🎭 SillyTavern мост", "sillytavern", "bridge_config"),
            ("🔄 Карточки ST⇄Ной", "sillytavern", "sync_cards"),
            ("🐍 Ouroboros статус", "ouroboros", "status"),
            ("📦 Песочница Ouroboros", "ouroboros", "prepare_workspace"),
        ):
            bc = QPushButton(lbl)
            bc.setObjectName("ghost")
            bc.setCursor(Qt.PointingHandCursor)
            bc.clicked.connect(lambda _=False, cp=comp, a=act: self.bus.send({
                "type": "companion.action",
                "companion": cp,
                "action": a,
                "target": "search_agents",
                "prompt": self.sa_query.text().strip(),
                "workspace": self.sa_doc_path.text().strip(),
            }))
            r.addWidget(bc)
        cv.addLayout(r)
        self.search_agents_out = QPlainTextEdit()
        self.search_agents_out.setReadOnly(True)
        self.search_agents_out.setMinimumHeight(210)
        cv.addWidget(self.search_agents_out)
        v.addWidget(c)
        v.addStretch(1)
        return w

    def _run_search_agent_action(self, act: str) -> None:
        if hasattr(self, "search_agents_out"):
            if act == "browser_install":
                self.search_agents_out.setPlainText(
                    "⏳ Устанавливаю browser-use и Chromium-движок в отдельную среду\n"
                    "(при первом запуске это может занять 1–2 минуты — пожалуйста, подождите)..."
                )
            elif act == "browser_search":
                self.search_agents_out.setPlainText(
                    "⏳ Запускаю автономный браузер (browser-use) и выполняю задачу..."
                )
            elif act == "browser_status":
                self.search_agents_out.setPlainText("⏳ Проверяю статус browser-use...")
        doc_path = self.sa_doc_path.text().strip()
        q_txt = self.sa_query.text().strip()
        if act in ("rag_query", "rag_add_folder", "rag_remove"):
            resolved_path = doc_path
        else:
            resolved_path = doc_path or q_txt
        self.bus.send({
            "type": "search_agents.action",
            "action": act,
            "query": q_txt,
            "path": resolved_path,
        })

    def _mind_pro_page(self) -> QWidget:
        w, v = self._wrap_scroll_page(
            "Разум PRO: Мозги, Безлимит, Дообучение и Код-ревью",
            "Адаптивный роутинг под тип задачи, выгрузка LLM из VRAM для Студии, "
            "безлимитный режим, QLoRA/Unsloth датасет + журнал и двухфазное код-ревью.",
            title_key="mind_pro.title",
            sub_key="mind_pro.sub",
        )
        c = self._card()
        cv = QVBoxLayout(c)
        cv.setContentsMargins(16, 14, 16, 14)
        cv.setSpacing(8)
        top_flags = FlowLayout(margin=0, spacing=12)
        self.mp_unlimited = QCheckBox("Безлимитный режим тяжёлых операций (unlimited_heavy_mode)")
        self.mp_unlimited.setChecked(bool(((self.cfg.get("brains") or {}).get("unlimited_heavy_mode", False))))
        self._reg_i18n(self.mp_unlimited, "mind_pro.unlimited", "text")
        self.mp_unlimited.toggled.connect(self._on_mp_unlimited_toggled)
        top_flags.addWidget(self.mp_unlimited)
        self.mp_review_use_llm = QCheckBox("LLM-глубина Code Review")
        self._reg_i18n(self.mp_review_use_llm, "mind_pro.use_llm", "text")
        top_flags.addWidget(self.mp_review_use_llm)
        cv.addLayout(top_flags)
        file_row = QHBoxLayout()
        self.mp_review_path = QLineEdit()
        self.mp_review_path.setPlaceholderText("Путь к .py/.js файлу для код-ревью или скрипту train_unsloth.py…")
        self._reg_i18n(self.mp_review_path, "mind_pro.file_ph", "placeholder")
        b_mp_browse = QPushButton("📄 Обзор…")
        b_mp_browse.setObjectName("ghost")
        b_mp_browse.setCursor(Qt.PointingHandCursor)
        self._reg_i18n(b_mp_browse, "btn.browse", "text")
        b_mp_browse.clicked.connect(lambda: self._browse_into(
            self.mp_review_path, mode="file", caption="Файл для Code Review / обучения",
            filt="Code & Scripts (*.py *.js *.ts *.java *.json);;All Files (*)",
        ))
        file_row.addWidget(self.mp_review_path, 1)
        file_row.addWidget(b_mp_browse)
        cv.addLayout(file_row)
        r = FlowLayout(margin=0, spacing=8)
        for lbl, key, act, dry in (
            ("↻ Статус мозгов и GPU", "mind_pro.status", "status", False),
            ("🧹 Освободить VRAM", "mind_pro.release_vram", "release_vram", False),
            ("📦 Экспорт QLoRA + журнал", "mind_pro.ft_prepare", "finetune_prepare", False),
            ("🧪 Пробный прогон QLoRA", "mind_pro.ft_dry", "finetune_launch", True),
            ("🚀 Запустить QLoRA/Unsloth", "mind_pro.ft_launch", "finetune_launch", False),
            ("🔬 Код-ревью файла", "mind_pro.code_review", "code_review", False),
            ("🧠 Консолидировать память", "mind_pro.consolidate", "consolidate", False),
            ("🛡 Чекпоинты", "mind_pro.checkpoints", "checkpoints", False),
        ):
            b = QPushButton(lbl)
            b.setObjectName("ghost")
            b.setCursor(Qt.PointingHandCursor)
            self._reg_i18n(b, key, "text")
            b.clicked.connect(lambda _=False, a=act, dr=dry: self.bus.send({
                "type": "mind_pro.action",
                "action": a,
                "path": self.mp_review_path.text().strip(),
                "script_path": (
                    self.mp_review_path.text().strip()
                    if (
                        self.mp_review_path.text().strip().endswith(".py")
                        and (
                            any(tok in Path(self.mp_review_path.text().strip()).name.lower()
                                for tok in ("train", "qlora", "unsloth", "finetune"))
                            or not getattr(self, "_mp_script_path", "")
                        )
                    )
                    else str(getattr(self, "_mp_script_path", "") or "")
                ),
                "dry_run": dr,
                "use_llm": self.mp_review_use_llm.isChecked() if hasattr(self, "mp_review_use_llm") else False,
                "unlimited": self.mp_unlimited.isChecked(),
            }))
            r.addWidget(b)
        cv.addLayout(r)
        self.mind_pro_out = QPlainTextEdit()
        self.mind_pro_out.setReadOnly(True)
        self.mind_pro_out.setMinimumHeight(175)
        cv.addWidget(self.mind_pro_out)
        v.addWidget(c)
        v.addStretch(1)
        return w

    @staticmethod
    def _actions_page(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(22, 20, 22, 20)
        v.setSpacing(12)
        cap = QLabel("Действия — все умения Ной")
        cap.setObjectName("page")
        self._reg_i18n(cap, "actions.title", "text")
        v.addWidget(cap)
        sub = QLabel("Каждое действие помечено уровнем риска: «безопасно» выполняется сразу, "
                     "«с подтверждением» — только после вашего разрешения. Вы можете задать "
                     "индивидуальное правило для любого действия ниже.")
        sub.setObjectName("pageSub")
        sub.setWordWrap(True)
        self._reg_i18n(sub, "actions.sub", "text")
        v.addWidget(sub)
        self._build_os_control_autonomy(v)
        self.actions_filter = QLineEdit()
        self.actions_filter.setPlaceholderText("Поиск действия по названию или описанию (например: job, models, appgen, exo)…")
        self.actions_filter.setClearButtonEnabled(True)
        self.actions_filter.textChanged.connect(self._filter_actions_list)
        self._reg_i18n(self.actions_filter, "actions.filter_ph", "placeholder")
        v.addWidget(self.actions_filter)
        self.actions_list = QListWidget()
        self.actions_list.setWordWrap(True)
        self.actions_list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.actions_list.currentItemChanged.connect(self._on_action_selected)
        v.addWidget(self.actions_list, 1)

        prow = QHBoxLayout()
        prow.setSpacing(8)
        plab = QLabel("Правило для выбранного:")
        plab.setObjectName("pageSub")
        self._reg_i18n(plab, "actions.rule_lbl", "text")
        self.cmb_action_policy = QComboBox()
        self.cmb_action_policy.addItem("По умолчанию (auto)", "auto")
        self.cmb_action_policy.addItem("Всегда разрешать (safe)", "safe")
        self.cmb_action_policy.addItem("Всегда спрашивать (confirm)", "confirm")
        self.cmb_action_policy.addItem("Запретить (deny)", "deny")
        _no_wheel(self.cmb_action_policy)
        b_apply = QPushButton("Применить правило")
        b_apply.setCursor(Qt.PointingHandCursor)
        b_apply.clicked.connect(self._apply_action_policy)
        self._reg_i18n(b_apply, "actions.rule_apply", "text")
        prow.addWidget(plab)
        prow.addWidget(self.cmb_action_policy, 1)
        prow.addWidget(b_apply)
        v.addLayout(prow)
        return w

    def _build_os_control_autonomy(self, parent_layout) -> None:
        """Expose only catalogued low-risk reversible OS operations as opt-in autonomy."""
        group = QGroupBox("Ограниченная автономность управления ОС")
        layout = QVBoxLayout(group)
        layout.setSpacing(6)
        description = QLabel(
            "Автоматически могут выполняться только явно отмеченные обратимые операции "
            "текущего пользователя без повышения прав. Инвентаризация, статусы защиты "
            "и остальные операции всегда требуют отдельного подтверждения. "
            "Mind/EvolutionEngine эти полномочия не получают."
        )
        description.setWordWrap(True)
        description.setObjectName("pageSub")
        layout.addWidget(description)

        mode_row = QHBoxLayout()
        mode_row.addWidget(QLabel("Режим:"))
        self.cmb_os_control_autonomy = QComboBox()
        self.cmb_os_control_autonomy.addItem("Только отдельные подтверждения", "confirm_only")
        self.cmb_os_control_autonomy.addItem("Ограниченный — разрешённые ниже операции", "bounded")
        _no_wheel(self.cmb_os_control_autonomy)
        mode_row.addWidget(self.cmb_os_control_autonomy, 1)
        layout.addLayout(mode_row)

        try:
            from noah.actions.os_control import auto_allowlist_options
            options = auto_allowlist_options()
        except Exception:
            options = ()
        current_cfg = getattr(self, "cfg", {})
        os_cfg = current_cfg.get("os_control") if isinstance(current_cfg, dict) else {}
        if not isinstance(os_cfg, dict):
            os_cfg = {}
        configured = os_cfg.get("auto_allowlist") or []
        configured_ids = (
            {str(item).strip() for item in configured}
            if isinstance(configured, (list, tuple, set)) else set()
        )
        valid_ids = {spec.operation_id for spec in options}

        self.os_control_allowlist_checkboxes = {}
        for spec in options:
            checkbox = QCheckBox(f"{spec.title} ({spec.operation_id})")
            checkbox.setChecked(spec.operation_id in configured_ids)
            checkbox.setToolTip(
                f"Область: {spec.scope}. Права: {spec.required_privilege}. "
                "Подтверждение нельзя заменить общим правилом для действия."
            )
            self.os_control_allowlist_checkboxes[spec.operation_id] = checkbox
            layout.addWidget(checkbox)
        if not valid_ids:
            unavailable = QLabel("Нет операций, подходящих для автономного режима.")
            unavailable.setObjectName("pageSub")
            layout.addWidget(unavailable)

        save_button = QPushButton("Сохранить полномочия ОС")
        save_button.setCursor(Qt.PointingHandCursor)
        save_button.clicked.connect(self._apply_os_control_autonomy)
        layout.addWidget(save_button)
        parent_layout.addWidget(group)

        mode = str(os_cfg.get("autonomy_mode") or "confirm_only").strip().lower()
        if mode not in {"bounded", "confirm_only"}:
            mode = "confirm_only"
        mode_index = self.cmb_os_control_autonomy.findData(mode)
        if mode_index >= 0:
            self.cmb_os_control_autonomy.setCurrentIndex(mode_index)

    def _apply_os_control_autonomy(self) -> None:
        mode = str(self.cmb_os_control_autonomy.currentData() or "confirm_only")
        if mode not in {"bounded", "confirm_only"}:
            mode = "confirm_only"
        try:
            from noah.actions.os_control import configure_autonomy_policy
        except Exception:
            self._toast(APP_NAME, "Каталог полномочий ОС недоступен; настройки не изменены.", 5000)
            return
        checkboxes = getattr(self, "os_control_allowlist_checkboxes", {})
        selected_ids = [
            operation_id
            for operation_id, checkbox in checkboxes.items()
            if checkbox.isChecked()
        ]

        try:
            cfg = cfgmod.load()
        except Exception:
            cfg = None
        if not isinstance(cfg, dict):
            self._toast(APP_NAME, "Не удалось прочитать настройки; полномочия ОС не изменены.", 5000)
            return
        try:
            cfg = configure_autonomy_policy(cfg, mode, selected_ids)
        except Exception:
            self._toast(APP_NAME, "Не удалось проверить разрешённые операции; полномочия ОС не изменены.", 5000)
            return
        try:
            cfgmod.save(cfg)
        except Exception:
            self._toast(APP_NAME, "Не удалось сохранить настройки; полномочия ОС не обновлены.", 5000)
            return
        self.cfg = cfg
        self.bus.send({"type": "config.updated"})
        self.bus.send({"type": "actions.list"})
        self._toast(APP_NAME, "Ограниченные полномочия ОС сохранены.", 4000)

    def _on_action_selected(self, cur, _prev=None) -> None:
        if cur is None:
            return
        name = str(cur.data(Qt.UserRole) or "")
        if not name:
            return
        pol = str(((self.cfg.get("actions") or {}).get("overrides") or {}).get(name, "auto") or "auto")
        idx = self.cmb_action_policy.findData(pol)
        if idx >= 0:
            self.cmb_action_policy.setCurrentIndex(idx)

    def _apply_action_policy(self) -> None:
        it = self.actions_list.currentItem()
        if it is None:
            self._toast(APP_NAME, "Сначала выберите действие в списке.", 4000)
            return
        name = str(it.data(Qt.UserRole) or "")
        if not name:
            return
        pol = str(self.cmb_action_policy.currentData() or "auto")
        if pol == "safe" and bool(it.data(Qt.UserRole + 1)):
            self._toast(APP_NAME, "Для этого действия общий safe не снимает проверку каждой операции.", 5000)
            return
        cfg = cfgmod.load()
        ov = cfg.setdefault("actions", {}).setdefault("overrides", {})
        if pol == "auto":
            ov.pop(name, None)
        else:
            ov[name] = pol
        cfgmod.save(cfg)
        self.cfg = cfg
        self.bus.send({"type": "config.updated"})
        self.bus.send({"type": "actions.list"})
        self._toast(APP_NAME, f"Правило для «{name}»: {self.cmb_action_policy.currentText()}", 4000)

    def _filter_actions_list(self, _text: str = "") -> None:
        self._fill_actions(list(getattr(self, "_actions_cache", []) or []))

    def _fill_actions(self, items: list[dict]) -> None:
        self._actions_cache = items
        q = str(self.actions_filter.text() if hasattr(self, "actions_filter") else "").strip().lower()
        cur_name = ""
        if self.actions_list.currentItem() is not None:
            cur_name = str(self.actions_list.currentItem().data(Qt.UserRole) or "")
        self.actions_list.clear()
        risk_colors = {"safe": "#34d399", "confirm": "#fbbf24", "динамический": "#8fd7ff", "deny": "#fca5a5"}
        pol_labels = {"safe": "правило: разрешено всегда",
                      "confirm": "правило: спрашивать всегда",
                      "deny": "правило: запрещено"}
        overrides = ((self.cfg.get("actions") or {}).get("overrides") or {})
        reselect = None
        for a in items:
            name = str(a.get("name") or "")
            desc_s = str(a.get("description") or "")
            if q and q not in name.lower() and q not in desc_s.lower():
                continue
            risk = a.get("risk", "динамический")
            pol = str(a.get("policy") or overrides.get(name, "auto") or "auto")
            policy_locked = bool(a.get("policy_locked", False))
            disp_risk = pol if pol in ("safe", "confirm", "deny") else risk
            color = risk_colors.get(disp_risk, "#d8cff2")
            badge = f" · [{pol_labels[pol]}]" if pol in pol_labels else ""
            title = f"{name}   ·   {RISK_LABELS.get(risk, risk)}{badge}"
            row = QListWidgetItem(f"{title}\n   {a.get('description', '')}")
            row.setData(Qt.UserRole, name)
            row.setData(Qt.UserRole + 1, policy_locked)
            row.setForeground(QColor(color))
            row.setToolTip(
                f"Действие: {name}\n"
                f"Риск: {RISK_LABELS.get(risk, risk)} · Политика: {pol}\n"
                + ("Ограничение: общий safe не понижает риск операции.\n" if policy_locked else "")
                + f"Что делает: {desc_s or 'Встроенное умение Ноя.'}"
            )
            self.actions_list.addItem(row)
            if name == cur_name:
                reselect = row
        if reselect is not None:
            self.actions_list.setCurrentItem(reselect)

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

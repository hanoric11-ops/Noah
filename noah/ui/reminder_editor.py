"""Focused editor for an already scheduled reminder; creation stays one-line."""
from __future__ import annotations

import time

from PySide6.QtCore import QDateTime, QLocale, Qt, Signal
from PySide6.QtWidgets import (
    QDateTimeEdit, QDialog, QHBoxLayout, QLabel, QLineEdit, QPushButton, QVBoxLayout,
)


class ReminderEditor(QDialog):
    submitted = Signal(object)

    def __init__(self, panel, snapshot: dict) -> None:
        super().__init__(panel)
        self.snapshot = dict(snapshot)
        self._tr = panel._aurora_text
        self._busy = False
        self._stale = False
        self._notice_key = None
        self.setObjectName("auroraReminderEditor")
        self.setWindowModality(Qt.WindowModal)
        self.setMinimumWidth(round(375 * panel._ui_scale / 100))
        self.setLocale(QLocale(panel._ui_lang))

        box = QVBoxLayout(self)
        box.setContentsMargins(20, 16, 20, 16)
        box.setSpacing(8)
        self._heading = QLabel()
        self._heading.setObjectName("auroraReminderEditorHeading")
        self._heading.setTextFormat(Qt.PlainText)
        self._heading.setWordWrap(True)
        box.addWidget(self._heading)
        self._original = QLabel()
        self._original.setObjectName("pageSub")
        self._original.setTextFormat(Qt.PlainText)
        self._original.setWordWrap(True)
        box.addWidget(self._original)

        self.task_label = QLabel()
        self.task = QLineEdit(self.snapshot["text"])
        self.task_label.setBuddy(self.task)
        self.task.textChanged.connect(self._changed)
        box.addWidget(self.task_label)
        box.addWidget(self.task)
        self.due_label = QLabel()
        self.due = QDateTimeEdit(QDateTime.fromSecsSinceEpoch(int(self.snapshot["due_ts"])))
        self.due_label.setBuddy(self.due)
        self.due.setObjectName("auroraReminderDate")
        self.due.setCalendarPopup(True)
        self.due.setDisplayFormat("dd MMM yyyy, HH:mm")
        self._initial_editor_ts = self.due.dateTime().toSecsSinceEpoch()
        self.due.dateTimeChanged.connect(self._changed)
        box.addWidget(self.due_label)
        box.addWidget(self.due)

        shortcuts = QHBoxLayout()
        self.soon = QPushButton()
        self.hour = QPushButton()
        for button, seconds in ((self.soon, 900), (self.hour, 3600)):
            button.setObjectName("auroraReminderPreset")
            button.setMinimumHeight(round(34 * panel._ui_scale / 100))
            button.setAutoDefault(False)
            button.clicked.connect(lambda _=False, delta=seconds: self._set_relative(delta))
            shortcuts.addWidget(button)
        shortcuts.addStretch(1)
        box.addLayout(shortcuts)
        self.notice = QLabel()
        self.notice.setObjectName("pageSub")
        self.notice.setWordWrap(True)
        self.notice.setTextFormat(Qt.PlainText)
        self.notice.hide()
        box.addWidget(self.notice)
        footer = QHBoxLayout()
        footer.addStretch(1)
        self.cancel = QPushButton()
        self.cancel.setObjectName("ghost")
        self.cancel.setAutoDefault(False)
        self.cancel.clicked.connect(self.reject)
        self.save = QPushButton()
        self.save.clicked.connect(self._submit)
        self.save.setDefault(True)
        footer.addWidget(self.cancel)
        footer.addWidget(self.save)
        box.addLayout(footer)
        self._format_time = panel._format_reminder_time
        self.retranslate(panel._ui_lang)
        self._changed()
        self.task.selectAll()
        self.task.setFocus()

    def retranslate(self, language: str) -> None:
        self.setLocale(QLocale(language))
        self.due.setLocale(self.locale())
        self.due.calendarWidget().setLocale(self.locale())
        title = self._tr("remind.edit_title")
        self.setWindowTitle(title)
        self._heading.setText(title)
        self._original.setText(self._tr("remind.edit_original").format(
            when=self._format_time(self.snapshot["due_ts"])))
        for widget, key in ((self.task_label, "remind.edit_text"), (self.due_label, "remind.edit_when"),
                            (self.soon, "remind.edit_soon"), (self.hour, "remind.edit_hour"),
                            (self.cancel, "remind.edit_cancel"), (self.save, "remind.edit_save")):
            widget.setText(self._tr(key))
        self.task.setAccessibleName(self.task_label.text())
        self.due.setAccessibleName(self.due_label.text())
        self.notice.setText(self._tr(self._notice_key) if self._notice_key else "")

    def _new_time(self) -> float:
        stamp = self.due.dateTime().toSecsSinceEpoch()
        # Keep the existing seconds on a title-only edit; edited times are minute-precise.
        return self.snapshot["due_ts"] if stamp == self._initial_editor_ts else float(stamp - stamp % 60)

    def _set_relative(self, seconds: int) -> None:
        self.due.setDateTime(QDateTime.currentDateTime().addSecs(seconds))

    def _refresh_buttons(self) -> None:
        dirty = self.task.text().strip() != self.snapshot["text"] or self._new_time() != self.snapshot["due_ts"]
        self.save.setEnabled(not self._busy and not self._stale and dirty and bool(self.task.text().strip()))

    def _changed(self, *_args) -> None:
        if not self._stale and not self._busy:
            self._show_notice(None)
        self._refresh_buttons()

    def _show_notice(self, key) -> None:
        self._notice_key = key
        self.notice.setText(self._tr(key) if key else "")
        self.notice.setVisible(bool(key))

    def set_busy(self, busy: bool) -> None:
        self._busy = busy
        for widget in (self.task, self.due, self.soon, self.hour, self.cancel):
            widget.setEnabled(not busy)
        self._show_notice("remind.saving" if busy else None)
        self._refresh_buttons()

    def show_problem(self, key: str, *, stale: bool = False) -> None:
        self.set_busy(False)
        self._stale = self._stale or stale
        self._show_notice(key)
        self._refresh_buttons()

    def reject(self) -> None:
        if not self._busy:
            super().reject()

    def _submit(self) -> None:
        if not self.save.isEnabled():
            return
        when = self._new_time()
        if when <= time.time():
            self._show_notice("remind.edit_future")
            self.due.setFocus()
            return
        self.submitted.emit({"id": self.snapshot["id"], "text": self.task.text().strip(),
                             "when": str(when), "expected_text": self.snapshot["text"],
                             "expected_due_ts": self.snapshot["due_ts"]})

"""Panel content feature mixin.

Methods operate on the shared Panel instance; public UI and bus contracts stay
owned by the facade while implementation is grouped by responsibility."""
from __future__ import annotations

import math
import time
from itertools import count

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QHBoxLayout, QLabel, QLayout, QLineEdit, QListWidget, QListWidgetItem, QMessageBox,
    QPushButton, QSizePolicy, QStackedWidget, QTabWidget, QVBoxLayout, QWidget,
)

from noah.ui.panel_helpers import _qicon

_REMINDER_REQUESTS = count(1)

class _ReminderPage(QWidget):
    resized = Signal()

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self.resized.emit()


class _PanelContentMixin:
    """Implementation slice composed into :class:`noah.ui.panel.Panel`."""

    def _remind_page(self) -> QWidget:
        w = _ReminderPage()
        v = QVBoxLayout(w)
        v.setContentsMargins(22, 20, 22, 16)
        v.setSpacing(9)

        cap = self._reg_i18n(QLabel(self._aurora_text("nav.remind")), "nav.remind")
        cap.setObjectName("page")
        v.addWidget(cap)
        intro = self._reg_i18n(QLabel(self._aurora_text("remind.sub")), "remind.sub")
        intro.setObjectName("pageSub")
        intro.setWordWrap(True)
        v.addWidget(intro)

        self._reminder_compact = False
        self._reminder_pending = None
        self._reminder_editor = None
        self._reminder_feedback_key = None
        self._notifications_cache = []
        self._reminder_deadline = QTimer(w)
        self._reminder_deadline.setSingleShot(True)
        self._reminder_deadline.timeout.connect(self._reminder_timed_out)
        self._reminder_tabs = QTabWidget()
        self._reminder_tabs.setObjectName("settingsTabs")
        v.addWidget(self._reminder_tabs, 1)
        scheduled = QWidget()
        agenda = QVBoxLayout(scheduled)
        archive = QWidget()
        history = QVBoxLayout(archive)
        for layout in (agenda, history):
            layout.setContentsMargins(12, 10, 12, 10)
            layout.setSpacing(8)
        for idx, (page, key) in enumerate(((scheduled, "remind.active"), (archive, "remind.archive"))):
            self._reminder_tabs.addTab(page, self._aurora_text(key))
            self._reg_i18n(self._reminder_tabs, key, f"tab:{idx}")

        form = self._card()
        form.setObjectName("auroraReminderComposer")
        form.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Maximum)
        fv = QVBoxLayout(form)
        fv.setContentsMargins(12, 8, 12, 8)
        fv.setSpacing(5)
        fv.setSizeConstraint(QLayout.SetMinimumSize)
        entry_widget = QWidget()
        entry_widget.setMinimumHeight(round(38 * self._ui_scale / 100))
        entry = QHBoxLayout(entry_widget)
        entry.setContentsMargins(0, 0, 0, 0)
        self.rem_text = QLineEdit()
        self.rem_text.setPlaceholderText(self._aurora_text("remind.ph"))
        self.rem_text.setAccessibleName(self._aurora_text("remind.editor"))
        self._reg_i18n(self.rem_text, "remind.ph", "placeholder")
        self._reg_i18n(self.rem_text, "remind.editor", "accessible")
        self.rem_text.setMinimumHeight(round(38 * self._ui_scale / 100))
        self.rem_text.setClearButtonEnabled(True)
        self.rem_text.returnPressed.connect(self._add_reminder_clicked)
        self.rem_text.textChanged.connect(self._reminder_draft_edited)
        self._reminder_add = self._reg_i18n(QPushButton(self._aurora_text("remind.add")), "remind.add")
        icon = _qicon("plus")
        if icon is not None:
            self._reminder_add.setIcon(icon)
        self._reminder_add.setMinimumHeight(round(38 * self._ui_scale / 100))
        self._reminder_add.clicked.connect(self._add_reminder_clicked)
        entry.addWidget(self.rem_text, 1)
        entry.addWidget(self._reminder_add)
        fv.addWidget(entry_widget)
        self._reminder_preview = self._reminder_label()
        self._reminder_preview.setObjectName("auroraReminderPreview")
        fv.addWidget(self._reminder_preview)
        self.remind_result = self._reminder_label()
        fv.addWidget(self.remind_result)
        agenda.addWidget(form)

        self.remind_list, self._reminder_cards = self._reminder_list_pane("remind.empty", "remind.active")
        agenda.addWidget(self._reminder_cards, 1)
        self._reminder_count = self._reminder_label()
        self._reminder_edit = self._reg_i18n(QPushButton(self._aurora_text("remind.edit")), "remind.edit")
        self._reminder_edit.setObjectName("ghost")
        self._reminder_edit.clicked.connect(self._edit_selected_reminder)
        self.remind_list.itemActivated.connect(self._edit_selected_reminder)
        edit_shortcut = QShortcut(QKeySequence("F2"), self.remind_list)
        edit_shortcut.setContext(Qt.WidgetShortcut)
        edit_shortcut.activated.connect(self._edit_selected_reminder)
        self._reminder_delete = self._reg_i18n(QPushButton(self._aurora_text("remind.del")), "remind.del")
        self._reminder_delete.setObjectName("auroraReminderDelete")
        self._reminder_delete.clicked.connect(self._remove_reminder_clicked)
        self.remind_list.currentItemChanged.connect(lambda *_: self._sync_reminder_buttons())
        agenda_row = QHBoxLayout()
        agenda_row.addWidget(self._reminder_count, 1)
        agenda_row.addWidget(self._reminder_edit)
        agenda_row.addWidget(self._reminder_delete)
        agenda.addLayout(agenda_row)

        arch_intro = self._reg_i18n(self._reminder_label(self._aurora_text("remind.arch_sub")), "remind.arch_sub")
        history.addWidget(arch_intro)
        self.notify_list, self._archive_cards = self._reminder_list_pane("remind.archive_empty", "remind.arch_group")
        history.addWidget(self._archive_cards, 1)
        arch_row = QHBoxLayout()
        self.arch_result = self._reminder_label()
        arch_row.addWidget(self.arch_result, 1)
        self._reminder_clear = self._reg_i18n(QPushButton(self._aurora_text("remind.clear_arch")), "remind.clear_arch")
        self._reminder_clear.setObjectName("ghost")
        self._reminder_clear.clicked.connect(self._clear_reminder_archive)
        arch_row.addWidget(self._reminder_clear)
        history.addLayout(arch_row)
        def reflow():
            compact = w.height() < round(465 * self._ui_scale / 100)
            intro.setVisible(not compact)
            if compact != self._reminder_compact:
                self._reminder_compact = compact
                self._refresh_reminder_language()

        w.resized.connect(reflow)
        self._render_reminder_counts()
        self._reminder_draft_edited()
        return w

    @staticmethod
    def _reminder_label(text: str = "") -> QLabel:
        label = QLabel(text)
        label.setObjectName("pageSub")
        label.setTextFormat(Qt.PlainText)
        label.setWordWrap(True)
        return label

    def _reminder_list_pane(self, empty_key: str, accessible_key: str):
        listing = QListWidget()
        listing.setObjectName("auroraReminderList")
        listing.setWordWrap(True)
        listing.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        listing.setTextElideMode(Qt.ElideNone)
        listing.setAccessibleName(self._aurora_text(accessible_key))
        self._reg_i18n(listing, accessible_key, "accessible")
        cards = QStackedWidget()
        cards.setObjectName("auroraReminderCards")
        cards.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Ignored)
        empty = self._reg_i18n(self._reminder_label(self._aurora_text(empty_key)), empty_key)
        empty.setAlignment(Qt.AlignCenter)
        empty.setMargin(6)
        cards.addWidget(empty)
        cards.addWidget(listing)
        return listing, cards

    @staticmethod
    def _parse_reminder_draft(value: str):
        from noah.reminders import parse_due, parse_reminder_input

        try:
            task, raw_time = parse_reminder_input(value)
            due = parse_due(raw_time) if raw_time else None
            if task and due is not None and math.isfinite(due):
                return task, due
        except (TypeError, ValueError, OSError, OverflowError):
            pass
        return None

    def _format_reminder_time(self, stamp) -> str:
        from PySide6.QtCore import QDateTime, QLocale

        try:
            when = QDateTime.fromSecsSinceEpoch(int(stamp))
            return QLocale(self._ui_lang).toString(when, QLocale.ShortFormat) if when.isValid() else "—"
        except (TypeError, ValueError, OverflowError):
            return "—"

    def _set_reminder_feedback(self, key=None) -> None:
        self._reminder_feedback_key = key
        self.remind_result.setText(self._aurora_text(key) if key else "")
        self.remind_result.setVisible(bool(key))

    def _render_reminder_preview(self) -> None:
        draft = self.rem_text.text().strip()
        plan = self._parse_reminder_draft(draft)
        if plan:
            task, stamp = plan
            if len(task) > 100:
                task = task[:99].rstrip() + "…"
            key = "remind.preview_short" if self._reminder_compact else "remind.preview"
            text = self._aurora_text(key).format(task=task, when=self._format_reminder_time(stamp))
        else:
            text = self._aurora_text("remind.invalid") if draft else ""
        self._reminder_preview.setText(text)
        self._reminder_preview.setVisible(bool(text))
        self._sync_reminder_buttons()

    def _reminder_draft_edited(self, *_args) -> None:
        if self._reminder_pending is None:
            self._set_reminder_feedback()
        self._render_reminder_preview()

    def _sync_reminder_buttons(self) -> None:
        pending = self._reminder_pending is not None
        self._reminder_add.setEnabled(not pending and bool(self.rem_text.text().strip()))
        selected = self.remind_list.currentItem() is not None
        self._reminder_edit.setEnabled(not pending and selected)
        self._reminder_delete.setEnabled(not pending and selected)
        self._reminder_clear.setEnabled(bool(self._notifications_cache))

    def _send_reminder_mutation(self, action: str, *, draft="", **fields) -> None:
        request_id = f"reminder-{next(_REMINDER_REQUESTS)}"
        self._reminder_pending = (request_id, action, draft)
        self._set_reminder_feedback("remind.saving" if action == "reminders.add" else None)
        self._sync_reminder_buttons()
        self._reminder_deadline.start(15_000)
        self.bus.send({"type": action, "request_id": request_id, "profile": self._profile_v, **fields})

    def _add_reminder_clicked(self) -> None:
        if self._reminder_pending is not None:
            return
        draft = self.rem_text.text()
        plan = self._parse_reminder_draft(draft)
        if plan:
            text, due = plan
            self._send_reminder_mutation("reminders.add", draft=draft, text=text, when=str(due))
        else:
            self._set_reminder_feedback("remind.invalid")
            self._reminder_preview.hide()
            self.rem_text.setFocus()

    def _edit_selected_reminder(self, item=None) -> None:
        if self._reminder_pending is not None or self._reminder_editor is not None:
            return
        item = self.remind_list.currentItem() if item is None or isinstance(item, bool) else item
        rid = item.data(Qt.UserRole) if item is not None else None
        row = next((r for r in self._reminders_cache if r.get("id") == rid), None) if rid else None
        if row is None or not row.get("due_ts"):
            return
        from noah.ui.reminder_editor import ReminderEditor

        editor = ReminderEditor(self, {**row, "profile": self._profile_v})
        self._reminder_editor = editor
        editor.submitted.connect(lambda changes: self._save_reminder_edit(editor, changes))
        editor.finished.connect(lambda _code: self._finish_reminder_edit(editor))
        editor.open()

    def _save_reminder_edit(self, editor, changes: dict) -> None:
        if (editor is not self._reminder_editor or editor.snapshot["profile"] != self._profile_v
                or self._reminder_pending is not None):
            return
        editor.set_busy(True)
        self._send_reminder_mutation("reminders.update", **changes)

    def _finish_reminder_edit(self, editor) -> None:
        if self._reminder_editor is editor:
            self._reminder_editor = None
        editor.deleteLater()

    def _cancel_reminder_editor_for_profile(self) -> None:
        editor = self._reminder_editor
        if editor is not None:
            editor.set_busy(False)
            editor.reject()

    def _check_open_reminder_snapshot(self) -> None:
        editor = self._reminder_editor
        if editor is None or self._reminder_pending is not None:
            return
        previous = editor.snapshot
        row = next((r for r in self._reminders_cache if r.get("id") == previous["id"]), None)
        if row is None or row.get("text") != previous["text"] or row.get("due_ts") != previous["due_ts"]:
            editor.show_problem("remind.edit_conflict", stale=True)

    def _remove_reminder_clicked(self) -> None:
        if self._reminder_pending is not None:
            return
        item = self.remind_list.currentItem()
        rid = item.data(Qt.UserRole) if item is not None else None
        profile = self._profile_v
        if rid and QMessageBox.question(self, self._aurora_text("remind.del"),
                                        self._aurora_text("remind.remove_confirm"),
                                        QMessageBox.Yes | QMessageBox.No, QMessageBox.No) == QMessageBox.Yes:
            if profile == self._profile_v and self._reminder_pending is None:
                self._send_reminder_mutation("reminders.remove", id=rid)

    def _clear_reminder_archive(self) -> None:
        profile = self._profile_v
        if self._notifications_cache and QMessageBox.question(
                self, self._aurora_text("remind.clear_arch"), self._aurora_text("remind.archive_confirm"),
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No) == QMessageBox.Yes:
            if profile == self._profile_v:
                self.bus.send({"type": "notifications.clear", "profile": profile})

    def _reminder_timed_out(self) -> None:
        if self._reminder_pending is None:
            return
        _, action, _ = self._reminder_pending
        self._reminder_pending = None
        if action == "reminders.update" and self._reminder_editor is not None:
            self._reminder_editor.show_problem("remind.timeout")
        else:
            self._set_reminder_feedback("remind.timeout")
        self._sync_reminder_buttons()
        self.bus.send({"type": "reminders.list"})

    def _reminder_profile_matches(self, message: dict) -> bool:
        profile = message.get("profile")
        return not profile or profile == self._profile_v

    def _apply_reminder_mutation_result(self, message: dict) -> None:
        request_id = message.get("request_id")
        pending = self._reminder_pending
        if not pending or pending[0] != request_id:
            return
        self._reminder_pending = None
        self._reminder_deadline.stop()
        _, action, draft = pending
        ok = bool(message.get("ok"))
        if action == "reminders.add":
            if ok and self.rem_text.text() == draft:
                self.rem_text.clear()
            self._set_reminder_feedback("remind.saved" if ok else "remind.failed")
        elif action == "reminders.update":
            editor = self._reminder_editor
            if editor is not None:
                if ok:
                    editor.set_busy(False)
                    editor.accept()
                    self._set_reminder_feedback("remind.edit_updated")
                elif message.get("reason") == "conflict":
                    editor.show_problem("remind.edit_conflict", stale=True)
                else:
                    editor.show_problem("remind.edit_error")
        else:
            self._set_reminder_feedback("remind.removed" if ok else "remind.remove_failed")
        self._sync_reminder_buttons()

    def _reset_reminders_for_profile(self) -> None:
        self._reminder_deadline.stop()
        self._reminder_pending = None
        self._cancel_reminder_editor_for_profile()
        self.rem_text.clear()
        self._set_reminder_feedback()
        self._fill_reminders([])
        self._fill_notifications([])
        self._render_reminder_preview()

    def _render_reminder_counts(self) -> None:
        self._reminder_count.setText(self._aurora_text("remind.active_count").format(count=len(self._reminders_cache)))
        self.arch_result.setText(self._aurora_text("remind.archive_count").format(count=len(self._notifications_cache)))
        self._reminder_cards.setCurrentIndex(bool(self._reminders_cache))
        self._archive_cards.setCurrentIndex(bool(self._notifications_cache))
        self._sync_reminder_buttons()

    def _render_reminder_rows(self, listing, items, time_key) -> None:
        current = listing.currentItem()
        selected = current.data(Qt.UserRole) if current is not None else None
        scroll = listing.verticalScrollBar().value()
        listing.clear()
        icon = _qicon("clock")
        for row in items:
            when = self._format_reminder_time(row.get(time_key))
            separator = "  ·  " if self._reminder_compact else "\n"
            item = QListWidgetItem(f"{row.get('text', '')}{separator}{when}")
            if icon is not None:
                item.setIcon(icon)
            item.setData(Qt.UserRole, row.get("id"))
            listing.addItem(item)
            if selected is not None and row.get("id") == selected:
                listing.setCurrentItem(item)
        listing.verticalScrollBar().setValue(scroll)

    def _refresh_reminder_language(self) -> None:
        self._render_reminder_rows(self.remind_list, self._reminders_cache, "due_ts")
        self._render_reminder_rows(self.notify_list, self._notifications_cache, "ts")
        self._render_reminder_counts()
        self._render_reminder_preview()
        self._set_reminder_feedback(self._reminder_feedback_key)
        if self._reminder_editor is not None:
            self._reminder_editor.retranslate(self._ui_lang)

    def _fill_reminders(self, items: list[dict]) -> None:
        ordered = sorted(items, key=lambda r: r.get("due_ts") or 0)
        if self._reminders_cache != ordered:
            self._reminders_cache = ordered
            self._render_reminder_rows(self.remind_list, ordered, "due_ts")
            self._check_open_reminder_snapshot()
        self._render_reminder_counts()
        near = ordered[:3]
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
        if self._notifications_cache != items:
            self._notifications_cache = items
            self._render_reminder_rows(self.notify_list, items, "ts")
        self._render_reminder_counts()

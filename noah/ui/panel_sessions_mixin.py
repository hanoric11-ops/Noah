""" Panelsessionsmixin feature mixin."""
from __future__ import annotations

from noah import APP_NAME, i18n as i18nmod
from noah.ui.panel_components import AuroraHistoryDelegate
from noah.ui.settings_search import catalog_search_text
from PySide6.QtWidgets import QMessageBox, QMenu, QListWidgetItem
from PySide6.QtCore import Qt
import time


class _PanelSessionsMixin:
    """Panel implementation for chat, proactive UI, and session workflows."""

    def _open_session_by_id(self, sid: str) -> None:
        if not sid:
            return
        self._clear_chat()
        self._current_session = sid
        self._sync_aurora_history_active()
        self._set_status("idle")
        self.bus.send({"type": "chat.open_session", "session": sid, "switch": True})
        self._switch_page(self.PAGE_CHAT)

    def _start_aurora_new_chat(self) -> None:
        self._new_session()
        self.input.setFocus(Qt.ShortcutFocusReason)

    def _new_session(self) -> None:
        self.bus.send({"type": "chat.new_session"})
        self._clear_chat()
        self._current_session = ""
        self._sync_aurora_history_active()
        self._set_status("idle")
        self._switch_page(self.PAGE_CHAT)
        self._sessions_refresh.start()

    def _session_menu(self, pos) -> None:
        """v0.19.0: правый клик по диалогу в истории — «Удалить диалог»."""
        item = self.sessions_list.itemAt(pos)
        if item is None:
            return
        sid = item.data(Qt.UserRole)
        if not sid:
            return
        m = QMenu(self.sessions_list)
        act_del = m.addAction("🗑  Удалить диалог")
        chosen = m.exec(self.sessions_list.mapToGlobal(pos))
        if chosen is not act_del:
            return
        answer = QMessageBox.question(
            self, APP_NAME,
            "Удалить этот диалог целиком? Восстановить нельзя.",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if answer != QMessageBox.Yes:
            return
        self.bus.send({"type": "memory.session.delete", "session": sid})
        if sid == self._current_session:
            self._clear_chat()
            self._current_session = ""
            self._sync_aurora_history_active()
        self._sessions_refresh.start()

    def _delete_all_sessions(self) -> None:
        """v0.19.0: удалить ВСЕ диалоги активного профиля (с подтверждением)."""
        n = len(getattr(self, "_sessions", {}) or {})
        answer = QMessageBox.question(
            self, APP_NAME,
            f"Удалить ВСЕ диалоги этого профиля?\n\n"
            f"Сейчас в истории: {n} диалог(ов). Будут стёрты все сообщения —\n"
            "восстановить нельзя. Диалоги других профилей не тронем.",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if answer != QMessageBox.Yes:
            return
        self.bus.send({"type": "memory.clear"})
        self._clear_chat()
        self._current_session = ""
        self._sync_aurora_history_active()
        self._set_status("idle")
        self._sessions_refresh.start()

    def _on_session_clicked(self, item: QListWidgetItem) -> None:
        sid = item.data(Qt.UserRole)
        if not sid or sid == self._current_session:
            return
        self._open_session_by_id(sid)

    def _focus_aurora_history(self) -> None:
        self._switch_page(self.PAGE_CHAT)
        self._aurora_history_toggle.setChecked(True)
        self._aurora_history_search.setFocus(Qt.ShortcutFocusReason)
        self._aurora_history_search.selectAll()

    def _leave_aurora_history_search(self) -> None:
        if self._aurora_history_search.text():
            self._aurora_history_search.clear()
        else:
            self.input.setFocus(Qt.ShortcutFocusReason)

    def _sync_aurora_history_active(self) -> None:
        for index in range(self.sessions_list.count()):
            item = self.sessions_list.item(index)
            active = item.data(Qt.UserRole) == self._current_session
            if bool(item.data(AuroraHistoryDelegate.active_role())) != active:
                item.setData(AuroraHistoryDelegate.active_role(), active)

    def _filter_aurora_history(self, query: str) -> None:
        words = catalog_search_text(query).split()
        matches = 0
        total = self.sessions_list.count()
        for index in range(total):
            item = self.sessions_list.item(index)
            title = item.data(AuroraHistoryDelegate.search_role())
            if title is None:
                title = catalog_search_text(item.toolTip())
            match = all(word in title for word in words)
            if item.isHidden() == match:
                item.setHidden(not match)
            matches += int(match)
        self._aurora_history_no_match.setVisible(bool(words) and not matches)
        self._aurora_history_empty.setVisible(not words and not total)
        self._aurora_history_count.setText(f"{matches}/{total}" if words else str(total))
        self._aurora_history_count.setVisible(bool(total or words))

    def _focus_aurora_history_result(self, *, last: bool = False) -> None:
        rows = range(self.sessions_list.count())
        for index in reversed(rows) if last else rows:
            item = self.sessions_list.item(index)
            if not item.isHidden():
                self.sessions_list.setCurrentItem(item)
                self.sessions_list.scrollToItem(item)
                self.sessions_list.setFocus(Qt.ShortcutFocusReason)
                return

    def _open_filtered_aurora_history(self) -> None:
        if not self._aurora_history_search.text().strip():
            return
        found = None
        for index in range(self.sessions_list.count()):
            item = self.sessions_list.item(index)
            if not item.isHidden():
                if found is not None:
                    return
                found = item
        if found is not None:
            self._on_session_clicked(found)

    def _on_recent_clicked(self, item: QListWidgetItem) -> None:
        sid = item.data(Qt.UserRole)
        if sid:
            self._open_session_by_id(sid)

    def _render_history(self, items: list[dict]) -> None:
        self._clear_chat()
        self._last_user_prompt = ""
        self._regen_answers = []
        self._regen_variant_num = 1
        for m in items:
            role = m.get("role", "assistant")
            txt = str(m.get("content", "") or "")
            if role == "user" and txt.strip():
                self._last_user_prompt = txt.strip()
                self._regen_answers = []
            elif role == "assistant" and txt.strip() and self._last_user_prompt:
                self._regen_answers.append(txt.strip())
            self._append_bubble(role, txt, m.get("brain") or "", m.get("ts"), flush=False)
        if items:
            self._flush_chat(follow_new_message=True)

    def _fill_sessions(self, items: list[dict], current: str) -> None:
        self._current_session = current or self._current_session
        self._sessions = {it["session"]: it for it in items}
        selected = self.sessions_list.currentItem()
        selected_sid = selected.data(Qt.UserRole) if selected is not None else None
        scroll = self.sessions_list.verticalScrollBar()
        scroll_position = scroll.value()
        restore_item = None
        self.sessions_list.blockSignals(True)
        self.recent_list.blockSignals(True)
        self.home_recent.blockSignals(True)
        self.sessions_list.clear()
        self.recent_list.clear()
        self.home_recent.clear()
        for i, it in enumerate(items):
            title = it.get("title", "Диалог")
            when = time.strftime("%d.%m %H:%M", time.localtime(it.get("started", time.time())))
            row = QListWidgetItem(title)
            row.setData(AuroraHistoryDelegate.active_role(), it["session"] == self._current_session)
            row.setData(AuroraHistoryDelegate.search_role(), catalog_search_text(title))
            count = it.get("messages", 0)
            row.setData(AuroraHistoryDelegate.metadata_role(), f"{when} · {count}")
            row.setData(Qt.AccessibleDescriptionRole, i18nmod.tr(
                "aurora.history_metadata", getattr(self, "_ui_lang", "ru"), time=when, count=count))
            row.setData(Qt.UserRole, it["session"])
            row.setToolTip(title)
            self.sessions_list.addItem(row)
            if it["session"] == selected_sid:
                restore_item = row
            if i < 5:
                short = f"{title[:40]}\n   {when}" if len(title) > 40 else f"{title}\n   {when}"
                mini = QListWidgetItem(short)
                mini.setData(Qt.UserRole, it["session"])
                self.recent_list.addItem(mini)
                mini2 = QListWidgetItem(short)
                mini2.setData(Qt.UserRole, it["session"])
                self.home_recent.addItem(mini2)
        search = getattr(self, "_aurora_history_search", None)
        if search is not None:
            self._filter_aurora_history(search.text())
        if restore_item is not None and not restore_item.isHidden():
            self.sessions_list.setCurrentItem(restore_item)
        scroll.setValue(scroll_position)
        for wdg in (self.sessions_list, self.recent_list, self.home_recent):
            wdg.blockSignals(False)

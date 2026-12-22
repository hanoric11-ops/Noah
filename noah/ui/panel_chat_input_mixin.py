""" Panelchatinputmixin feature mixin."""
from __future__ import annotations

from noah import APP_NAME, i18n as i18nmod
from pathlib import Path
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFileDialog, QPushButton
import time
from noah import voice_engine as ve
from noah.ui.panel_helpers import _qicon


_ATTACHMENT_LIMIT = 6


class _PanelChatInputMixin:
    """Panel implementation for chat, proactive UI, and session workflows."""

    def _clear_aurora_profile_draft(self) -> None:
        """Unsent text, files and filters must not carry into another profile."""
        self.input.clear()
        self._clear_attachments()
        search = getattr(self, "_aurora_history_search", None)
        self._sessions = {}
        for name in ("sessions_list", "recent_list", "home_recent"):
            widget = getattr(self, name, None)
            if widget is not None:
                widget.clear()
        if search is not None:
            search.clear()
            self._filter_aurora_history("")

    def _attach_files_clicked(self) -> bool:
        try:
            paths, _ = QFileDialog.getOpenFileNames(
                self,
                "Прикрепить файлы к сообщению",
                str(Path.home()),
                "Поддерживаемые (*.png *.jpg *.jpeg *.webp *.bmp *.txt *.md *.pdf *.docx *.xlsx *.pptx *.csv *.json *.py *.js *.log);;Все файлы (*)",
            )
        except Exception:
            paths = []
        return self._add_attachments(paths) if paths else False

    @staticmethod
    def _attachment_is_available(path: str) -> bool:
        try:
            return bool(path) and Path(path).is_file()
        except (OSError, ValueError):
            return False

    def _add_attachments(self, paths: list[str]) -> bool:
        existing = {a.get("path") for a in self._pending_attachments}
        added = False
        limit_reached = False
        for raw in paths:
            p = Path(str(raw or "").strip())
            path = str(p)
            if path in existing or not self._attachment_is_available(path):
                continue
            if len(self._pending_attachments) >= _ATTACHMENT_LIMIT:
                limit_reached = True
                break
            self._pending_attachments.append({"path": path, "name": p.name})
            existing.add(path)
            added = True
        if added:
            self._refresh_attach_bar()
        if limit_reached:
            self._toast(APP_NAME, self._aurora_text("aurora.attach_limit"), 3200)
        return added

    def _clear_attachments(self) -> None:
        self._pending_attachments.clear()
        self._refresh_attach_bar()

    def _remove_attachment(self, path: str) -> None:
        self._pending_attachments[:] = [item for item in self._pending_attachments if item.get("path") != path]
        self._refresh_attach_bar()
        self.input.setFocus(Qt.OtherFocusReason)

    def _refresh_attach_bar(self) -> None:
        flow = getattr(self, "_aurora_attachment_flow", None)
        if flow is None:
            return
        while flow.count():
            chip = flow.takeAt(0).widget()
            chip.hide()
            chip.deleteLater()
        files = self._pending_attachments
        if not files:
            self.attach_bar.hide()
            self.attach_lbl.clear()
            return
        lang = getattr(self, "_ui_lang", "ru")
        self.attach_lbl.setText(i18nmod.tr("aurora.attach_count", lang,
                                          count=f"{len(files)}/{_ATTACHMENT_LIMIT}"))
        missing = False
        close_icon = _qicon("close", 14)
        for entry in files:
            path = entry.get("path", "")
            name = entry.get("name") or Path(path).name
            chip = QPushButton()
            chip.setObjectName("auroraAttachment")
            chip.setProperty("missing", not self._attachment_is_available(path))
            missing |= chip.property("missing")
            chip.ensurePolished()
            label = chip.fontMetrics().elidedText(name, Qt.ElideMiddle, round(180 * self._ui_scale / 100))
            chip.setText(label.replace("&", "&&") + ("  ×" if close_icon is None else ""))
            if close_icon is not None:
                chip.setIcon(close_icon)
            chip.setCursor(Qt.PointingHandCursor)
            description = i18nmod.tr("aurora.attach_remove", lang, name=name)
            chip.setAccessibleName(description)
            chip.setToolTip(f"{description}\n{path}")
            chip.clicked.connect(lambda _=False, remove=path: self._remove_attachment(remove))
            flow.addWidget(chip)
        self._aurora_attachment_warning.setVisible(missing)
        self.attach_bar.show()

    def _send(self, channel: str | None = None) -> None:
        text = self.input.text().strip()
        atts = list(getattr(self, "_pending_attachments", []) or [])
        if not text and not atts:
            return
        if any(not self._attachment_is_available(str(a.get("path") or "")) for a in atts):
            self._refresh_attach_bar()
            self._toast(APP_NAME, self._aurora_text("aurora.attach_missing"), 3600)
            return
        self.input.clear()
        self._clear_attachments()
        self._set_chat_followups([])
        req_text = text or "Проанализируй прикреплённые файлы."
        self._last_user_prompt = req_text
        self._regen_answers = []
        self._regen_variant_num = 1
        att_note = f"📎 {', '.join(a.get('name', 'файл') for a in atts)}" if atts else ""
        bubble_text = f"{text}\n[{att_note}]".strip() if (text and att_note) else (text or f"[{att_note}]")
        self._append_bubble("user", bubble_text, ts=time.time())
        rid = f"ui-{time.time_ns()}"
        self._active_chat_rid = rid
        self._stream_text = None
        self._await_stream = True
        self._voice_stream_active = (str(channel or "") == "voice")
        self._voice_stream_pos = 0
        self._voice_stream_spoken = False
        self._set_status("thinking", "отправлен запрос…")
        # v0.30.0: канал «voice» — ядро проставляет его в ответе, и панель
        # озвучивает ответ (рот). У руки/чата канала нет — только текст.
        msg: dict = {
            "type": "chat.user",
            "text": req_text,
            "rid": rid,
        }
        cur_sid = str(getattr(self, "_current_session", "") or "").strip()
        if cur_sid:
            msg["session"] = cur_sid
        if hasattr(self, "agent_mode_cb") and self.agent_mode_cb.isChecked():
            msg["agent_mode"] = True
        if atts:
            msg["attachments"] = atts
        if channel:
            msg["channel"] = channel
        self.bus.send(msg)
        self._switch_page(self.PAGE_CHAT)

    def _on_chat_model_picked(self, model_name: str) -> None:
        m = str(model_name or "").strip()
        if m:
            self.bus.send({"type": "chat.model_switch", "model": "" if m == "auto" else m})

    def _on_chat_unlimited_toggled(self, val: bool) -> None:
        self.bus.send({"type": "chat.model_switch", "unlimited": bool(val)})
        if hasattr(self, "mp_unlimited") and self.mp_unlimited.isChecked() != bool(val):
            self.mp_unlimited.blockSignals(True)
            self.mp_unlimited.setChecked(bool(val))
            self.mp_unlimited.blockSignals(False)

    def _on_mp_unlimited_toggled(self, val: bool) -> None:
        self.bus.send({"type": "mind_pro.action", "action": "unlimited_toggle", "unlimited": bool(val)})
        if hasattr(self, "chat_unlimited_cb") and self.chat_unlimited_cb.isChecked() != bool(val):
            self.chat_unlimited_cb.blockSignals(True)
            self.chat_unlimited_cb.setChecked(bool(val))
            self.chat_unlimited_cb.blockSignals(False)

    def _regen_last_prompt(self) -> None:
        q = str(getattr(self, "_last_user_prompt", "") or "").strip()
        if not q:
            self._toast(APP_NAME, "Сначала отправьте вопрос в чат.", 3000)
            return
        prev = list(getattr(self, "_regen_answers", []) or [])
        variant = max(2, len(prev) + 1)
        self._regen_variant_num = variant
        rid = f"regen-{time.time_ns()}"
        self._active_chat_rid = rid
        self._await_stream = True
        self._stream_text = None
        self._set_status("thinking", f"генерирую альтернативный вариант №{variant}…")
        pkt: dict = {
            "type": "chat.regen",
            "text": q,
            "previous_answers": prev[-4:],
            "variant": variant,
            "rid": rid,
            "agent_mode": bool(hasattr(self, "agent_mode_cb") and self.agent_mode_cb.isChecked()),
        }
        cur_sid = str(getattr(self, "_current_session", "") or "").strip()
        if cur_sid:
            pkt["session"] = cur_sid
        self.bus.send(pkt)

    def _quick_ask_prompt(self, prompt: str) -> None:
        """Отправить быстрый сценарий с Главной сразу в диалог."""
        q = str(prompt or "").strip()
        if not q or not hasattr(self, "input"):
            return
        self.input.setText(q)
        self._send()

    def _cancel_chat(self) -> None:
        self._await_stream = False
        self._stream_text = None
        self._active_chat_rid = ""
        self._voice_stream_active = False
        self._voice_stream_pos = 0
        self._voice_stream_spoken = False
        self._flush_pending = False
        if self.speaker is not None:
            try:
                self.speaker.stop()
            except Exception:
                pass
        try:
            ve.ENGINE.mouth_busy.clear()
        except Exception:
            pass
        self.bus.send({"type": "chat.cancel"})
        self._set_status("idle")
        self._flush_chat()

    def _ask_from_search(self, text: str) -> None:
        """Глобальный поиск не нашёл совпадений — спросим Ной этим текстом."""
        q = str(text or "").strip()
        if not q:
            return
        if hasattr(self, "input") and self.input is not None:
            self._quick_ask_prompt(q)
            return
        self._set_chat_followups([])
        self._last_user_prompt = q
        self._regen_answers = []
        self._regen_variant_num = 1
        self._append_bubble("user", q, ts=time.time())
        rid = f"ui-{time.time_ns()}"
        self._active_chat_rid = rid
        self._stream_text = None
        self._await_stream = True
        self._set_status("thinking", "отправлен запрос…")
        pkt: dict = {"type": "chat.user", "text": q, "rid": rid}
        cur_sid = str(getattr(self, "_current_session", "") or "").strip()
        if cur_sid:
            pkt["session"] = cur_sid
        if hasattr(self, "agent_mode_cb") and self.agent_mode_cb.isChecked():
            pkt["agent_mode"] = True
        self.bus.send(pkt)
        self._switch_page(self.PAGE_CHAT)

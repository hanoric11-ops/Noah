""" Panelchatinputmixin feature mixin."""
from __future__ import annotations

from noah import APP_NAME
from pathlib import Path
from PySide6.QtWidgets import QFileDialog
import time
from noah import voice_engine as ve


class _PanelChatInputMixin:
    """Panel implementation for chat, proactive UI, and session workflows."""

    def _attach_files_clicked(self) -> None:
        try:
            paths, _ = QFileDialog.getOpenFileNames(
                self,
                "Прикрепить файлы к сообщению",
                str(Path.home()),
                "Поддерживаемые (*.png *.jpg *.jpeg *.webp *.bmp *.txt *.md *.pdf *.docx *.xlsx *.pptx *.csv *.json *.py *.js *.log);;Все файлы (*)",
            )
        except Exception:
            paths = []
        if paths:
            self._add_attachments(paths)

    def _add_attachments(self, paths: list[str]) -> None:
        existing = {a.get("path") for a in self._pending_attachments}
        for raw in paths:
            p_str = str(raw or "").strip()
            if not p_str or p_str in existing:
                continue
            p = Path(p_str)
            if not p.is_file():
                continue
            self._pending_attachments.append({"path": str(p), "name": p.name})
            existing.add(str(p))
            if len(self._pending_attachments) >= 6:
                break
        self._refresh_attach_bar()

    def _clear_attachments(self) -> None:
        self._pending_attachments.clear()
        self._refresh_attach_bar()

    def _refresh_attach_bar(self) -> None:
        if not hasattr(self, "attach_bar"):
            return
        if not self._pending_attachments:
            self.attach_bar.setVisible(False)
            self.attach_lbl.setText("")
            return
        names = ", ".join(a.get("name", "файл") for a in self._pending_attachments)
        self.attach_lbl.setText(f"Прикреплено ({len(self._pending_attachments)}): {names}")
        self.attach_bar.setVisible(True)

    def _send(self, channel: str | None = None) -> None:
        text = self.input.text().strip()
        atts = list(getattr(self, "_pending_attachments", []) or [])
        if not text and not atts:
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

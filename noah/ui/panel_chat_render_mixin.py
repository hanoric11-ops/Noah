""" Panelchatrendermixin feature mixin."""
from __future__ import annotations

import logging

log = logging.getLogger("noah.ui.panel")

from noah.ui.theme import ACCENT_LIGHT, ACCENT_TEXT, BG2, TEXT2
from noah import APP_NAME, BASE_DIR
from pathlib import Path
from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox, QTextEdit
from PySide6.QtGui import QColor, QDesktopServices, QTextCursor, QTextDocument
from PySide6.QtCore import QIODevice, QSaveFile, Qt, QUrl
import html
import re
import time
from noah import voice as voicemod


class _PanelChatRenderMixin:
    """Panel implementation for chat, proactive UI, and session workflows."""

    @staticmethod
    def _hhmm(ts: float | None) -> str:
        # v0.30.1: если ts не передан (живые сообщения в чате) — берём
        # ОСНОВНОЕ ВРЕМЯ, а не 0.0. Раньше в пропущенных ts доставалось
        # time.localtime(0.0) = 00:00 для EVERY сообщения в диалоге.
        t = ts if ts is not None else time.time()
        return time.strftime("%H:%M", time.localtime(t))

    def _bubble_html(self, who: str, text: str, brain: str = "",
                     ts: float | None = None, trace: dict | None = None,
                     trace_id: str = "", cards: list[dict] | None = None) -> str:
        t = self._hhmm(ts)
        if who == "user":
            meta = f"Вы · {t}"
            align, fill, ink = "right", "#392748", ACCENT_TEXT
            extras = ""
        elif who == "stream":
            meta = f"Ной · {t} · печатает…"
            align, fill, ink = "left", BG2, ACCENT_LIGHT
            extras = f'<span style="color:{ACCENT_TEXT};"> ▍</span>'
        else:
            meta = f"Ной · {t}" + (f" · {brain}" if brain else "")
            align, fill, ink = "left", BG2, TEXT2
            trace_html = ""
            cards_html = ""
            try:
                from noah.chat_cards import (
                    build_thought_timeline,
                    extract_smart_cards,
                    render_smart_cards_html,
                    render_thought_timeline_html,
                )
                if trace_id and isinstance(trace, dict):
                    tl = build_thought_timeline(trace, trace_id)
                    if tl:
                        expanded = trace_id in getattr(self, "_expanded_traces", set())
                        trace_html = render_thought_timeline_html(tl, expanded=expanded)
                use_cards = cards if cards is not None else extract_smart_cards(text, trace)
                if use_cards:
                    cards_html = render_smart_cards_html(use_cards)
            except Exception:
                pass
            extras = trace_html + cards_html
        # QTextDocument draws cell backgrounds and padding reliably, unlike CSS
        # background/border-radius on divs (which showed up as metadata stripes).
        width = "61%" if who == "user" else "83%"
        return (f'<table align="{align}" width="{width}" cellspacing="0" cellpadding="11" '
                f'style="margin-top:7px; margin-bottom:7px;">'
                f'<tr><td bgcolor="{fill}">'
                f'<p style="margin:0 0 4px; color:{ink}; font-size:11px; font-weight:600;">'
                f'{html.escape(meta)}</p><p style="margin:0;">{self._esc(text)}</p>{extras}'
                '</td></tr></table>')

    def _rebuild_chat_bubbles(self) -> None:
        self._bubbles = [
            self._bubble_html(
                rec["who"],
                rec["text"],
                rec.get("brain", ""),
                rec.get("ts"),
                trace=rec.get("trace"),
                trace_id=rec.get("trace_id", ""),
                cards=rec.get("cards"),
            )
            for rec in getattr(self, "_chat_records", [])
        ]

    def _on_chat_anchor_clicked(self, url: QUrl) -> None:
        try:
            scheme = str(url.scheme() or "").lower()
            host = str(url.host() or "").lower()
            try:
                path = str(url.path(QUrl.FullyEncoded) or "").lstrip("/")
            except Exception:
                path = str(url.path() or "").lstrip("/")
            if scheme == "noah":
                if host == "trace" and path:
                    exp = getattr(self, "_expanded_traces", set())
                    if path in exp:
                        exp.remove(path)
                    else:
                        exp.add(path)
                    self._expanded_traces = exp
                    self._rebuild_chat_bubbles()
                    self._flush_chat()
                    return
                if host == "nav":
                    page_map = {
                        "home": getattr(self, "PAGE_HOME", 0),
                        "chat": getattr(self, "PAGE_CHAT", 1),
                        "remind": getattr(self, "PAGE_REMIND", 2),
                        "memory": getattr(self, "PAGE_MEMORY", 3),
                        "actions": getattr(self, "PAGE_ACTIONS", 4),
                        "settings": getattr(self, "PAGE_SETTINGS", 5),
                        "mind": getattr(self, "PAGE_MIND", 12),
                        "studio": getattr(self, "PAGE_STUDIO", 13),
                        "appgen": getattr(self, "PAGE_APPGEN", 14),
                        "security": getattr(self, "PAGE_SECURITY", 16),
                        "automation": getattr(self, "PAGE_AUTOMATION", 17),
                        "avatar": getattr(self, "PAGE_AVATAR", 20),
                    }
                    if path in page_map and hasattr(self, "_switch_page"):
                        self._switch_page(int(page_map[path]))
                    return
                if host == "open" and path:
                    from urllib.parse import unquote as _unq
                    raw_p = _unq(path)
                    cand = Path(raw_p).expanduser()
                    if ".." in cand.parts:
                        return
                    if not cand.is_absolute():
                        from noah.paths import app_data_dir
                        cand = (BASE_DIR / raw_p) if (BASE_DIR / raw_p).exists() else (app_data_dir() / raw_p)
                    if cand.exists():
                        QDesktopServices.openUrl(QUrl.fromLocalFile(str(cand.resolve())))
                    return
        except Exception as exc:
            log.debug("chat anchor click error: %s", exc)

    def _append_bubble(self, who: str, text: str, brain: str = "", ts: float | None = None,
                       trace: dict | None = None, cards: list[dict] | None = None, *,
                       flush: bool = True) -> None:
        if not hasattr(self, "_chat_records"):
            self._chat_records = []
        trace_id = f"tr-{len(self._chat_records) + 1}-{int((ts or time.time()) * 100) % 100000}" if trace else ""
        rec = {
            "who": who,
            "text": text,
            "brain": brain,
            "ts": ts,
            "trace": trace,
            "trace_id": trace_id,
            "cards": cards,
        }
        self._chat_records.append(rec)
        self._bubbles.append(
            self._bubble_html(who, text, brain, ts, trace=trace, trace_id=trace_id, cards=cards)
        )
        if flush:
            self._flush_chat(follow_new_message=who == "user")

    def _flush_chat(self, *, follow_new_message: bool = False) -> None:
        parts = list(self._bubbles)
        if self._stream_text is not None:
            parts.append(self._bubble_html("stream", self._stream_text or "…"))
        self._aurora_transcript_match_cache = None
        self.chat_view.replace_messages("".join(parts), follow_new_message=follow_new_message)
        self._refresh_aurora_transcript_search(reveal=False)

    def _flush_chat_now(self) -> None:
        """v0.30.4: throttled flush — обнуляем флаг, собираем HTML.
        Вызывается QTimer.singleShot из _on_bus при потоковом дельте.
        """
        self._flush_pending = False
        self._flush_chat()

    def _focus_aurora_transcript_search(self) -> None:
        # Ctrl+F does not take over other sections or the welcome composer.
        if self.stack.currentIndex() != self.PAGE_CHAT or self._aurora_welcome:
            return
        self._aurora_transcript_find.show()
        self._aurora_transcript_query.setFocus(Qt.ShortcutFocusReason)
        self._aurora_transcript_query.selectAll()
        self._refresh_aurora_transcript_search(reveal=False)

    def _close_aurora_transcript_search(self, *, restore_focus: bool = True) -> None:
        bar = getattr(self, "_aurora_transcript_find", None)
        if bar is None or bar.isHidden():
            return
        bar.hide()
        self._aurora_transcript_query.clear()
        self._aurora_transcript_match_cache = None
        self.chat_view.setExtraSelections([])
        self._aurora_transcript_position = None
        if restore_focus:
            self.chat_view.setFocus(Qt.ShortcutFocusReason)

    def _aurora_transcript_query_changed(self, _text: str) -> None:
        self._aurora_transcript_position = None
        self._refresh_aurora_transcript_search(reveal=True)

    def _refresh_aurora_transcript_search(self, *, reveal: bool, step: int = 0) -> None:
        bar = getattr(self, "_aurora_transcript_find", None)
        if bar is None or bar.isHidden():
            return
        query = self._aurora_transcript_query.text().strip()
        doc = self.chat_view.document()
        found = QTextCursor()
        location = self._aurora_transcript_position
        flags = QTextDocument.FindBackward if step < 0 else QTextDocument.FindFlag(0)
        if query:
            if location is None:
                start = doc.characterCount() - 1 if step < 0 else 0
            else:
                start = location[1] if step > 0 else location[0]
            found = doc.find(query, min(start, doc.characterCount() - 1), flags)
            if found.isNull():
                edge = doc.characterCount() - 1 if step < 0 else 0
                found = doc.find(query, edge, flags)
        match = not found.isNull()
        self._aurora_transcript_previous.setEnabled(match)
        self._aurora_transcript_next.setEnabled(match)
        self._aurora_transcript_no_match.setVisible(bool(query) and not match)
        self._aurora_transcript_position = (found.selectionStart(), found.selectionEnd()) if match else None
        counter = self._aurora_transcript_counter
        counter.setVisible(match)
        if match:
            cache = self._aurora_transcript_match_cache
            if cache is None or cache[:2] != (query, doc.revision()):
                positions = {}
                cursor = doc.find(query)
                while not cursor.isNull() and len(positions) < 500:
                    positions[cursor.selectionStart()] = len(positions) + 1
                    cursor = doc.find(query, cursor.selectionEnd())
                cache = (query, doc.revision(), positions, not cursor.isNull())
                self._aurora_transcript_match_cache = cache
            _, _, positions, more = cache
            ordinal = positions.get(found.selectionStart(), "…")
            counter.setText(f"{ordinal} / {len(positions)}{'+' if more else ''}")
            highlight = QTextEdit.ExtraSelection()
            highlight.cursor = found
            highlight.format.setBackground(QColor("#ba96d6"))
            highlight.format.setForeground(QColor("#201526"))
            self.chat_view.setExtraSelections([highlight])
            if reveal:
                self.chat_view.pause_following_layout()
                cursor = QTextCursor(found)
                cursor.clearSelection()
                self.chat_view.setTextCursor(cursor)
                self.chat_view.ensureCursorVisible()
        else:
            self.chat_view.setExtraSelections([])

    def _clear_chat(self) -> None:
        self._bubbles = []
        self._chat_records = []
        self._expanded_traces = set()
        self._stream_text = None
        self._await_stream = False
        self._active_chat_rid = ""
        self._last_user_prompt = ""
        self._regen_answers = []
        self._regen_variant_num = 1
        self._voice_stream_active = False
        self._voice_stream_pos = 0
        self._voice_stream_spoken = False
        self._flush_pending = False
        self.chat_view.clear()
        self._close_aurora_transcript_search(restore_focus=False)
        self._set_chat_followups([])
        self._last_artifact_raw = ""
        if hasattr(self, "artifact_view") and self.artifact_view is not None:
            self.artifact_view.clear()
        if hasattr(self, "artifact_panel") and self.artifact_panel is not None:
            self.artifact_panel.setVisible(False)
        self._sync_aurora_artifact_actions()

    def _relayout_chat_split(self) -> None:
        sp = getattr(self, "chat_split", None)
        ap = getattr(self, "artifact_panel", None)
        ap_vis = ap.isVisible() if (ap is not None and hasattr(ap, "isVisible")) else bool(getattr(ap, "visible", False))
        if sp is None or ap is None or not ap_vis:
            return
        sp_w = sp.width() if hasattr(sp, "width") else 0
        self_w = self.width() if hasattr(self, "width") else 0
        if not isinstance(sp_w, (int, float)) or not isinstance(self_w, (int, float)):
            return
        panel = getattr(self, "_chat_panel", None)
        width = panel.width() if panel is not None else sp_w
        width = width if width > 0 else max(300, self_w - 480)
        # Reserve useful reading widths for both panes (and scale with the UI).
        threshold = round(720 * max(.8, getattr(self, "_ui_scale", 100) / 100))
        want_ori = Qt.Vertical if width < threshold else Qt.Horizontal
        if sp.orientation() != want_ori:
            sp.setOrientation(want_ori)
            if want_ori == Qt.Vertical:
                sp.setSizes([320, 220])
            else:
                sp.setSizes([720, 320])

    def _toggle_artifact_panel(self) -> None:
        if hasattr(self, "artifact_panel"):
            self.artifact_panel.setVisible(self.artifact_panel.isHidden())
            self._relayout_chat_split()

    def _close_aurora_artifact_panel(self) -> None:
        self.artifact_panel.hide()
        self.artifact_toggle_btn.setFocus(Qt.ShortcutFocusReason)

    def _sync_aurora_artifact_actions(self) -> None:
        empty = getattr(self, "_aurora_artifact_empty", None)
        if empty is None:
            return
        available = bool(self._last_artifact_raw)
        empty.setVisible(not available)
        self.artifact_view.setVisible(available)
        for button in self._aurora_artifact_actions:
            button.setEnabled(available)

    def _copy_aurora_artifact(self) -> None:
        raw = self._last_artifact_raw
        if raw:
            QApplication.clipboard().setText(raw)
            self._toast(APP_NAME, self._aurora_text("aurora.artifact_copied"), 2600)

    def _aurora_export_records(self):
        for record in getattr(self, "_chat_records", ()):
            role = record.get("who")
            text = str(record.get("text") or "")
            if role in ("user", "assistant", "noah") and text.strip():
                yield role, text, record.get("ts")

    def _aurora_transcript_text(self) -> str:
        blocks = []
        for role, text, timestamp in self._aurora_export_records():
            label = self._aurora_text("aurora.export_user") if role == "user" else APP_NAME
            try:
                stamp = f" · {self._hhmm(timestamp)}" if timestamp is not None else ""
            except (TypeError, ValueError, OverflowError, OSError):
                stamp = ""
            blocks.append(f"{label}{stamp}\n{text}")
        return "\n\n".join(blocks) + ("\n" if blocks else "")

    def _copy_aurora_transcript(self) -> None:
        text = self._aurora_transcript_text()
        if text:
            QApplication.clipboard().setText(text)
            self._toast(APP_NAME, self._aurora_text("aurora.export_copied"), 2600)

    def _save_aurora_transcript(self) -> None:
        text = self._aurora_transcript_text()
        if not text:
            return
        path, _ = QFileDialog.getSaveFileName(self, self._aurora_text("aurora.export_save"),
                                              "Noah-chat.txt", "*.txt")
        if not path:
            return
        output = QSaveFile(path)
        data = text.encode("utf-8")
        if not output.open(QIODevice.WriteOnly) or output.write(data) != len(data) or not output.commit():
            QMessageBox.warning(self, APP_NAME, self._aurora_text("aurora.export_error"))
            return
        self._toast(APP_NAME, self._aurora_text("aurora.export_saved"), 2600)

    def _copy_last_reply(self) -> None:
        """Скопировать последний ответ Ноя в буфер обмена."""
        last_txt = ""
        for rec in reversed(getattr(self, "_chat_records", []) or []):
            if rec.get("who") in ("noah", "assistant") and str(rec.get("text") or "").strip():
                last_txt = str(rec.get("text") or "").strip()
                break
        if not last_txt:
            self._toast(APP_NAME, "Ответов для копирования пока нет.", 2600)
            return
        try:
            cb = QApplication.clipboard()
            if cb is not None:
                cb.setText(last_txt)
            self._toast(APP_NAME, "Последний ответ Ноя скопирован.", 2600)
        except Exception as exc:
            log.debug("copy_last_reply error: %s", exc)

    def _update_artifact_from_text(self, text: str) -> None:
        if not hasattr(self, "artifact_view"):
            return
        raw = str(text or "")
        m = re.search(r"```([a-zA-Z0-9_+#.-]*)[ \t]*\r?\n([\s\S]*?)```", raw)
        art = ""
        if m:
            art = m.group(2).rstrip("\r\n")
        elif re.search(r"<svg[\s>][\s\S]*?</svg>|<!doctype\s+html|<html[\s>][\s\S]*?</html>", raw, re.I):
            art = raw
        if not art.strip():
            return
        self._last_artifact_raw = art
        if "<html" in art.lower() or "<svg" in art.lower():
            self.artifact_view.setHtml(art)
        else:
            self.artifact_view.setPlainText(art)
        self._sync_aurora_artifact_actions()
        self.artifact_panel.setVisible(True)
        self._relayout_chat_split()

    def _open_artifact_in_browser(self) -> None:
        raw = str(getattr(self, "_last_artifact_raw", "") or "").strip()
        if not raw:
            self._toast(APP_NAME, "Артефакт пока пуст.", 3000)
            return
        import tempfile
        ext = ".html" if ("<html" in raw.lower() or "<svg" in raw.lower()) else ".txt"
        tmp = Path(tempfile.gettempdir()) / f"noah_artifact{ext}"
        tmp.write_text(raw, encoding="utf-8")
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(tmp)))

    def _pump_voice_stream(self) -> None:
        """Отправлять в Speaker законченные предложения прямо во время стриминга LLM."""
        if not getattr(self, "_voice_stream_active", False):
            return
        if self.speaker is None or str(self.cfg.get("voice", {}).get("engine", "auto")) == "off":
            return
        buf = self._stream_text or ""
        while True:
            chunk, new_pos = voicemod.next_voice_stream_step(buf, self._voice_stream_pos)
            if new_pos <= self._voice_stream_pos:
                break
            self._voice_stream_pos = new_pos
            if chunk and voicemod.clean_for_speech(chunk):
                self._voice_stream_spoken = True
                self.speaker.say(chunk, force=True)

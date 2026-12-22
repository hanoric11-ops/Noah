""" Panelchatrendermixin feature mixin."""
from __future__ import annotations

import logging

log = logging.getLogger("noah.ui.panel")

from noah.ui.theme import ACCENT, ACCENT_2, ACCENT_TEXT, TEXT2
from noah import APP_NAME, BASE_DIR
from pathlib import Path
from PySide6.QtWidgets import QApplication
from PySide6.QtGui import QDesktopServices
from PySide6.QtCore import Qt, QUrl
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
        vw = 600
        if hasattr(self, "chat_view") and self.chat_view is not None:
            try:
                vw = int(self.chat_view.viewport().width() or self.chat_view.width() or 600)
            except Exception:
                vw = 600
        side_gap = 12 if vw < 420 else 36
        if who == "user":
            meta = f'<span style="color:#e9d3f9;font-size:11px;font-weight:700;">Вы · {t}</span>'
            body = (f'<div style="margin:7px 4px 7px {side_gap}px; padding:12px 16px; '
                    f'background-color:#392748; '
                    f'border:1px solid rgba(216, 175, 244,0.40); '
                    f'border-radius:16px 16px 4px 16px; line-height:1.45;">'
                    f'<div style="margin-bottom:4px;">{meta}</div>{self._esc(text)}</div>')
        elif who == "stream":
            # живой ответ: текст появляется по мере генерации (v0.8.0)
            meta = (f'<span style="color:#d8aff4;font-size:11px;font-weight:600;">Ной · {t} · печатает…</span>')
            body = (f'<div style="margin:7px {side_gap}px 7px 4px; padding:12px 16px; '
                    f'background-color:#23182f; '
                    f'border:1px solid rgba(168, 111, 208,0.32); border-left:3px solid {ACCENT}; '
                    f'border-radius:16px 16px 16px 4px; line-height:1.45;">'
                    f'<div style="margin-bottom:4px;">{meta}</div>{self._esc(text)}<span style="color:{ACCENT_TEXT};"> ▍</span></div>')
        else:
            meta_extra = f" · {html.escape(brain)}" if brain else ""
            meta = f'<span style="color:{TEXT2};font-size:11px;font-weight:600;">Ной · {t}{meta_extra}</span>'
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
            body = (f'<div style="margin:7px {side_gap}px 7px 4px; padding:12px 16px; '
                    f'background-color:#23182f; '
                    f'border:1px solid rgba(216, 175, 244,0.20); border-left:3px solid {ACCENT_2}; '
                    f'border-radius:16px 16px 16px 4px; line-height:1.45;">'
                    f'<div style="margin-bottom:4px;">{meta}</div>{self._esc(text)}{trace_html}{cards_html}</div>')
        return body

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
                       trace: dict | None = None, cards: list[dict] | None = None) -> None:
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
        self._flush_chat()

    def _flush_chat(self) -> None:
        parts = list(self._bubbles)
        if self._stream_text is not None:
            parts.append(self._bubble_html("stream", self._stream_text or "…"))
        if parts:
            self.chat_view.setHtml("".join(parts))
        else:
            self.chat_view.clear()
        sb = self.chat_view.verticalScrollBar()
        sb.setValue(sb.maximum())

    def _flush_chat_now(self) -> None:
        """v0.30.4: throttled flush — обнуляем флаг, собираем HTML.
        Вызывается QTimer.singleShot из _on_bus при потоковом дельте.
        """
        self._flush_pending = False
        self._flush_chat()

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
        self._set_chat_followups([])
        self._last_artifact_raw = ""
        if hasattr(self, "artifact_view") and self.artifact_view is not None:
            self.artifact_view.clear()
        if hasattr(self, "artifact_panel") and self.artifact_panel is not None:
            self.artifact_panel.setVisible(False)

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
        w = sp_w if sp_w > 0 else max(300, self_w - 480)
        want_ori = Qt.Vertical if w < 620 else Qt.Horizontal
        if sp.orientation() != want_ori:
            sp.setOrientation(want_ori)
            if want_ori == Qt.Vertical:
                sp.setSizes([320, 220])
            else:
                sp.setSizes([720, 320])
            if getattr(self, "_chat_records", None):
                self._rebuild_chat_bubbles()
                self._flush_chat()

    def _toggle_artifact_panel(self) -> None:
        if hasattr(self, "artifact_panel"):
            self.artifact_panel.setVisible(not self.artifact_panel.isVisible())
            self._relayout_chat_split()
            if getattr(self, "_chat_records", None):
                self._rebuild_chat_bubbles()
                self._flush_chat()

    def _copy_last_reply(self) -> None:
        """Скопировать последний ответ Ноя в буфер обмена."""
        last_txt = ""
        for rec in reversed(getattr(self, "_chat_records", []) or []):
            if str(rec.get("who") or "") == "noah" and str(rec.get("text") or "").strip():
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
            art = m.group(2).strip()
        elif re.search(r"<svg[\s>][\s\S]*?</svg>|<!doctype\s+html|<html[\s>][\s\S]*?</html>", raw, re.I):
            art = raw
        if not art:
            return
        self._last_artifact_raw = art
        if "<html" in art.lower() or "<svg" in art.lower():
            self.artifact_view.setHtml(art)
        else:
            self.artifact_view.setPlainText(art)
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

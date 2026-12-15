"""Panel conversation feature mixin.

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

from noah.ui.panel_helpers import (
    _EDGE_M, _edge_flags, _ht_code, greet_word, make_tray_icon, sphere_pixmap,
    FlowLayout, _qicon, _WheelGuard, _fit_combo_popup, _no_wheel,
    _LazyRequests, requests, STATE_LABELS, RISK_LABELS,
)

import html

from noah import i18n as i18nmod

import re

import time

from noah import voice_engine as ve

from noah import voice as voicemod
import logging
log = logging.getLogger("noah.ui.panel")

class _PanelConversationMixin:
    """Implementation slice composed into :class:`noah.ui.panel.Panel`."""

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
            meta = f'<span style="color:#bae6fd;font-size:11px;font-weight:700;">Вы · {t}</span>'
            body = (f'<div style="margin:7px 4px 7px {side_gap}px; padding:12px 16px; '
                    f'background-color:#0c233a; '
                    f'border:1px solid rgba(56,189,248,0.40); '
                    f'border-radius:16px 16px 4px 16px; line-height:1.45;">'
                    f'<div style="margin-bottom:4px;">{meta}</div>{self._esc(text)}</div>')
        elif who == "stream":
            # живой ответ: текст появляется по мере генерации (v0.8.0)
            meta = (f'<span style="color:#38bdf8;font-size:11px;font-weight:600;">Ной · {t} · печатает…</span>')
            body = (f'<div style="margin:7px {side_gap}px 7px 4px; padding:12px 16px; '
                    f'background-color:#0b1322; '
                    f'border:1px solid rgba(6,182,212,0.32); border-left:3px solid {ACCENT}; '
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
                    f'background-color:#0b1322; '
                    f'border:1px solid rgba(56,189,248,0.20); border-left:3px solid {ACCENT_2}; '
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

    def _quick_ask_prompt(self, prompt: str) -> None:
        """Отправить быстрый сценарий с Главной сразу в диалог."""
        q = str(prompt or "").strip()
        if not q or not hasattr(self, "input"):
            return
        self.input.setText(q)
        self._send()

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

    def _set_chat_followups(self, items: list | None) -> None:
        """Показать или скрыть контекстные проактивные кнопки продолжения диалога."""
        if not hasattr(self, "chat_followups_bar") or not hasattr(self, "chat_followups_flow"):
            return
        for btn in getattr(self, "_followup_buttons", []) or []:
            try:
                btn.hide()
                btn.deleteLater()
            except Exception:
                pass
        self._followup_buttons = []
        while self.chat_followups_flow.count():
            it = self.chat_followups_flow.takeAt(0)
            w = it.widget() if it is not None else None
            if w is not None:
                w.deleteLater()

        allowed = bool(((self.cfg.get("companion_life") or {}).get("proactive_chat_followups", True)))
        clean = [x for x in (items or []) if isinstance(x, dict) and x.get("label") and x.get("prompt")]
        if not allowed or not clean:
            self.chat_followups_bar.setVisible(False)
            return

        for entry in clean[:3]:
            lbl = str(entry["label"])[:28]
            pr = str(entry["prompt"])
            b = QPushButton(lbl)
            b.setObjectName("heroChipBtn")
            b.setCursor(Qt.PointingHandCursor)
            b.setToolTip(pr[:180])
            b.clicked.connect(lambda _=False, prompt=pr: self._quick_ask_prompt(prompt))
            self.chat_followups_flow.addWidget(b)
            self._followup_buttons.append(b)
        self.chat_followups_bar.setVisible(True)

    def _apply_mood_state(self, mood_state: dict | None) -> None:
        """Синхронизировать живое настроение компаньона на Главной, Островке и Аватаре."""
        if not isinstance(mood_state, dict) or not mood_state:
            return
        self._mood_snapshot = dict(mood_state)
        mood = str(mood_state.get("mood") or "calm").strip().lower() or "calm"
        energy = int(mood_state.get("energy", 82) or 82)
        ru_mood = {
            "calm": "спокойное",
            "cheerful": "бодрое",
            "focused": "собранное",
            "empathetic": "бережное",
            "tired": "уставшее",
        }.get(mood, "спокойное")
        if hasattr(self, "proactive_mood_chip"):
            self.proactive_mood_chip.setText(f"настроение: {ru_mood} · {energy}%")
        for av_w in (self.avatar, getattr(self, "_avp_preview", None)):
            if av_w is not None and hasattr(av_w, "set_mood"):
                try:
                    av_w.set_mood(mood)
                except Exception:
                    pass
        if self.island is not None and hasattr(self.island.model, "set_mood"):
            try:
                self.island.model.set_mood(mood)
            except Exception:
                pass

    def _on_proactive_dnd_clicked(self) -> None:
        mins = 0 if getattr(self, "_proactive_dnd_active", False) else 60
        self.bus.send({"type": "companion_life.action", "action": "set_dnd", "minutes": mins})

    def _on_home_proactive_dismiss_clicked(self) -> None:
        ev = getattr(self, "_proactive_current_event", None) or {}
        kind = str(ev.get("kind") or "")
        self._proactive_current_event = None
        if hasattr(self, "proactive_act_btn"):
            self.proactive_act_btn.setVisible(False)
        if hasattr(self, "proactive_dismiss_btn"):
            self.proactive_dismiss_btn.setVisible(False)
        if hasattr(self, "proactive_hint_title"):
            self.proactive_hint_title.setText("Наблюдаю за обстановкой")
        if hasattr(self, "proactive_hint_lbl"):
            self.proactive_hint_lbl.setText("Понял, не отвлекаю. Если понадобится помощь — я всегда рядом.")
        if self.avatar is not None and hasattr(self.avatar, "clear_proactive_hint"):
            try:
                self.avatar.clear_proactive_hint()
            except Exception:
                pass
        if hasattr(self, "proactive_dismiss_btn"):
            self.proactive_dismiss_btn.setVisible(False)
        if self.island is not None and hasattr(self.island, "model"):
            try:
                self.island.model.clear_proactive_event()
                self.island.refresh_display()
            except Exception:
                pass
        if kind:
            try:
                self.bus.send({"type": "companion_life.action", "action": "feedback", "kind": kind, "accepted": False})
            except Exception:
                pass

    def _apply_proactive_event(self, ev: dict | None, status: dict | None = None) -> None:
        """Обновить карточку «Проактивный Ной» на Главной по живому импульсу или статусу."""
        if not hasattr(self, "proactive_hint_title"):
            return
        if isinstance(status, dict):
            cnt = int(status.get("count_today", 0) or 0)
            lim = int(status.get("daily_limit", 6) or 6)
            if hasattr(self, "proactive_budget_chip"):
                self.proactive_budget_chip.setText(f"импульсы: {cnt}/{lim}")
            dnd_on = bool(status.get("dnd_active", False))
            self._proactive_dnd_active = dnd_on
            if hasattr(self, "proactive_dnd_btn"):
                if dnd_on:
                    mins = int(status.get("dnd_remaining_min", 0) or 0)
                    _sun_ic = _qicon("sun-up")
                    if _sun_ic is not None:
                        self.proactive_dnd_btn.setIcon(_sun_ic)
                        self.proactive_dnd_btn.setIconSize(QSize(13, 13))
                    self.proactive_dnd_btn.setText("Включить снова")
                    self.proactive_dnd_btn.setToolTip(f"Снять тихий режим (осталось ~{mins} мин)")
                else:
                    _moon_ic = _qicon("moon")
                    if _moon_ic is not None:
                        self.proactive_dnd_btn.setIcon(_moon_ic)
                        self.proactive_dnd_btn.setIconSize(QSize(13, 13))
                    self.proactive_dnd_btn.setText("Пауза 1ч")
                    self.proactive_dnd_btn.setToolTip("Включить бережный тихий режим (без фоновых подсказок) на 60 минут")
        if isinstance(ev, dict) and (ev.get("title") or ev.get("text")):
            self._proactive_current_event = dict(ev)
            self.proactive_hint_title.setText(str(ev.get("title") or "Совет Ноя"))
            self.proactive_hint_lbl.setText(str(ev.get("text") or ""))
            sact = ev.get("suggested_action") if isinstance(ev.get("suggested_action"), dict) else None
            if hasattr(self, "proactive_act_btn"):
                if sact and sact.get("label"):
                    self.proactive_act_btn.setText(f"✦ {str(sact['label'])[:22]}")
                    self.proactive_act_btn.setVisible(True)
                else:
                    self.proactive_act_btn.setVisible(False)
            if hasattr(self, "proactive_dismiss_btn"):
                self.proactive_dismiss_btn.setVisible(bool(ev.get("kind")))
            return
        if isinstance(status, dict):
            if status.get("dnd_active"):
                mins = int(status.get("dnd_remaining_min", 0) or 0)
                self.proactive_hint_title.setText("Тихий режим активен")
                self.proactive_hint_lbl.setText(f"Фоновые подсказки на паузе ещё ~{mins} мин. Можно нажать «Предложить сейчас» в любой момент.")
                if hasattr(self, "proactive_act_btn"):
                    self.proactive_act_btn.setVisible(False)
                if hasattr(self, "proactive_dismiss_btn"):
                    self.proactive_dismiss_btn.setVisible(False)
            elif status.get("quiet_now"):
                self.proactive_hint_title.setText("Ночные тихие часы")
                self.proactive_hint_lbl.setText("Не беспокою вас лишний раз до утра, но всегда на связи в чате.")
            elif isinstance(status.get("last_event"), dict) and status["last_event"].get("title"):
                last_ev = dict(status["last_event"])
                self._proactive_current_event = last_ev
                self.proactive_hint_title.setText(str(last_ev.get("title") or "Совет Ноя"))
                self.proactive_hint_lbl.setText(str(last_ev.get("text") or ""))
                sact = last_ev.get("suggested_action") if isinstance(last_ev.get("suggested_action"), dict) else None
                if hasattr(self, "proactive_act_btn"):
                    if sact and sact.get("label"):
                        self.proactive_act_btn.setText(f"✦ {str(sact['label'])[:22]}")
                        self.proactive_act_btn.setVisible(True)
                    else:
                        self.proactive_act_btn.setVisible(False)
                if hasattr(self, "proactive_dismiss_btn"):
                    self.proactive_dismiss_btn.setVisible(bool(last_ev.get("kind")))

    def _execute_proactive_action(self, action: dict | None) -> None:
        """Выполнить 1-клик действие из проактивного импульса и отправить положительный фидбэк."""
        if self.avatar is not None and hasattr(self.avatar, "clear_proactive_hint"):
            try:
                self.avatar.clear_proactive_hint()
            except Exception:
                pass
        if not isinstance(action, dict) or not action:
            self._raise_panel()
            return
        kind = str(action.get("_kind") or (self._proactive_current_event or {}).get("kind") or "")
        if kind:
            try:
                self.bus.send({"type": "companion_life.action", "action": "feedback", "kind": kind, "accepted": True})
            except Exception:
                pass
        atype = str(action.get("action_type") or "").strip().lower()
        payload = action.get("payload") if isinstance(action.get("payload"), dict) else {}
        if atype == "chat_prompt" and payload.get("prompt"):
            self._raise_panel()
            self._quick_ask_prompt(str(payload["prompt"]))
            return
        if atype == "pomodoro_start":
            mins = int(payload.get("minutes", 25) or 25)
            lbl = str(payload.get("label") or "").strip()
            if not lbl:
                try:
                    from noah.ui.island import _island_pack
                    lbl = _island_pack(getattr(self, "_ui_lang", "ru"))["menu"]["focus_lbl"]
                except Exception:
                    lbl = "Фокус"
            if self.island is None and bool((self.cfg.get("ui") or {}).get("island_enabled", True)):
                self._show_island(True)
            if self.island is not None:
                self.island.model.start_pomodoro(minutes=mins, label=lbl)
                self.island.refresh_display()
            else:
                self.bus.send({
                    "type": "home.action",
                    "action": "timer_start",
                    "minutes": mins,
                    "label": lbl,
                })
            self._toast(APP_NAME, f"Фокус-таймер на {mins} мин запущен.", 3000)
            return
        if atype == "switch_page":
            p_key = str(payload.get("page") or "").strip().lower()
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
            self._raise_panel()
            self._switch_page(int(page_map.get(p_key, getattr(self, "PAGE_HOME", 0))))
            return
        if atype == "home_action":
            act_name = str(payload.get("action") or "snapshot")
            self.bus.send({"type": "home.action", "action": act_name})
            self._raise_panel()
            self._switch_page(self.PAGE_HOME)
            return
        self._raise_panel()

    def _on_home_proactive_act_clicked(self) -> None:
        ev = getattr(self, "_proactive_current_event", None) or {}
        act = dict(ev.get("suggested_action")) if isinstance(ev.get("suggested_action"), dict) else {}
        if ev.get("kind"):
            act.setdefault("_kind", str(ev["kind"]))
        self._execute_proactive_action(act)

    def _on_avatar_proactive_clicked(self) -> None:
        hint = getattr(self.avatar, "_proactive_hint", None) if self.avatar is not None else None
        act = dict(hint.get("action")) if isinstance(hint, dict) and isinstance(hint.get("action"), dict) else None
        if act:
            self._execute_proactive_action(act)
        else:
            if self.avatar is not None and hasattr(self.avatar, "clear_proactive_hint"):
                self.avatar.clear_proactive_hint()
            self._raise_panel()

    def _on_island_proactive_dismissed(self, kind: str) -> None:
        self._proactive_current_event = None
        if hasattr(self, "proactive_act_btn"):
            self.proactive_act_btn.setVisible(False)
        if hasattr(self, "proactive_dismiss_btn"):
            self.proactive_dismiss_btn.setVisible(False)
        _lang = getattr(self, "_ui_lang", "ru")
        if hasattr(self, "proactive_hint_title"):
            self.proactive_hint_title.setText(i18nmod.tr("home.proactive_idle_t", _lang))
        if hasattr(self, "proactive_hint_lbl"):
            _idle_d = (
                "Понял, не отвлекаю. Если понадобится помощь — я всегда рядом."
                if _lang == "ru"
                else i18nmod.tr("home.proactive_idle_d", _lang)
            )
            self.proactive_hint_lbl.setText(_idle_d)
        if self.avatar is not None and hasattr(self.avatar, "clear_proactive_hint"):
            try:
                self.avatar.clear_proactive_hint()
            except Exception:
                pass
        if kind:
            self.bus.send({"type": "companion_life.action", "action": "feedback", "kind": kind, "accepted": False})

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

    def _open_session_by_id(self, sid: str) -> None:
        if not sid:
            return
        self._clear_chat()
        self._current_session = sid
        self._set_status("idle")
        self.bus.send({"type": "chat.open_session", "session": sid, "switch": True})
        self._switch_page(self.PAGE_CHAT)

    def _new_session(self) -> None:
        self.bus.send({"type": "chat.new_session"})
        self._clear_chat()
        self._current_session = ""
        self._set_status("idle")
        self._append_bubble("noah", "Начинаем новый диалог. Чем могу помочь?", brain="система")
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
        self._append_bubble(
            "noah",
            "Все диалоги удалены. Начинаем с чистого листа — чем займёмся?",
            brain="система")
        self._sessions_refresh.start()

    def _on_session_clicked(self, item: QListWidgetItem) -> None:
        sid = item.data(Qt.UserRole)
        if not sid or sid == self._current_session:
            return
        self._open_session_by_id(sid)

    def _on_recent_clicked(self, item: QListWidgetItem) -> None:
        sid = item.data(Qt.UserRole)
        if sid:
            self._open_session_by_id(sid)

    def _render_history(self, items: list[dict]) -> None:
        self._clear_chat()
        self._last_user_prompt = ""
        self._regen_answers = []
        self._regen_variant_num = 1
        if not items:
            self._append_bubble("noah", "(в этом диалоге пока нет сообщений)", brain="система")
            return
        for m in items:
            role = m.get("role", "assistant")
            txt = str(m.get("content", "") or "")
            if role == "user" and txt.strip():
                self._last_user_prompt = txt.strip()
                self._regen_answers = []
            elif role == "assistant" and txt.strip() and self._last_user_prompt:
                self._regen_answers.append(txt.strip())
            self._append_bubble(role, txt, m.get("brain") or "", m.get("ts"))

    def _fill_sessions(self, items: list[dict], current: str) -> None:
        self._current_session = current or self._current_session
        self._sessions = {it["session"]: it for it in items}
        self.sessions_list.blockSignals(True)
        self.recent_list.blockSignals(True)
        self.home_recent.blockSignals(True)
        self.sessions_list.clear()
        self.recent_list.clear()
        self.home_recent.clear()
        for i, it in enumerate(items):
            title = it.get("title", "Диалог")
            mark = "● " if it["session"] == self._current_session else ""
            when = time.strftime("%d.%m %H:%M", time.localtime(it.get("started", time.time())))
            row = QListWidgetItem(f"{mark}{title}\n   {when} · сообщений: {it.get('messages', 0)}")
            row.setData(Qt.UserRole, it["session"])
            row.setToolTip(title)
            self.sessions_list.addItem(row)
            if i < 5:
                short = f"{title[:40]}\n   {when}" if len(title) > 40 else f"{title}\n   {when}"
                mini = QListWidgetItem(short)
                mini.setData(Qt.UserRole, it["session"])
                self.recent_list.addItem(mini)
                mini2 = QListWidgetItem(short)
                mini2.setData(Qt.UserRole, it["session"])
                self.home_recent.addItem(mini2)
        for wdg in (self.sessions_list, self.recent_list, self.home_recent):
            wdg.blockSignals(False)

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

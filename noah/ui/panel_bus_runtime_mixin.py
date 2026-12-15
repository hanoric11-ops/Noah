"""Panel bus runtime feature mixin.

Methods operate on the shared Panel instance; public UI and bus contracts stay
owned by the facade while implementation is grouped by responsibility."""
from __future__ import annotations

from noah import APP_NAME, BASE_DIR, RESOURCE_DIR, __version__

from noah.ui.panel_components import (
    _AdaptiveScrollArea, Backdrop, CursorGlow, NotificationBubble, TitleBar,
    _KeyTestWorker, _ModelPickWorker, BusBridge,
)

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

from noah.ui import icons as _icons

from . import avatar_lib as alib

from noah import config as cfgmod

from noah import i18n as i18nmod

import json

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

from noah import supervisor as supervisor_mod

import threading

import time

from noah import voice_engine as ve

from noah import voice as voicemod

class _PanelBusRuntimeMixin:
    """Implementation slice composed into :class:`noah.ui.panel.Panel`."""

    def _on_bus(self, msg: dict) -> None:
        mtype = msg.get("type")
        if mtype == "chat.assistant":
            rid = str(msg.get("rid") or "").strip()
            if rid:
                seen = getattr(self, "_seen_chat_rids", [])
                if rid in seen:
                    return
                seen.append(rid)
                if len(seen) > 80:
                    del seen[:-40]
                self._seen_chat_rids = seen
            msg_session = str(msg.get("session") or "").strip()
            cur_session = str(getattr(self, "_current_session", "") or "").strip()
            active_rid = str(getattr(self, "_active_chat_rid", "") or "")
            stale_session = bool(cur_session and msg_session and msg_session != cur_session)
            stale_ui_rid = bool(rid.startswith(("ui-", "regen-")) and active_rid != rid)
            if stale_session or stale_ui_rid:
                self._sessions_refresh.start()
                return
            if not cur_session and msg_session:
                self._current_session = msg_session
            if active_rid and rid == active_rid:
                self._active_chat_rid = ""
            final_text = str(msg.get("text", "") or "")
            prev_stream = self._stream_text or ""
            streamed_pos = int(getattr(self, "_voice_stream_pos", 0) or 0)
            was_voice_stream = bool(getattr(self, "_voice_stream_active", False))
            was_spoken = bool(getattr(self, "_voice_stream_spoken", False))
            self._stream_text = None
            self._await_stream = False
            self._voice_stream_active = False
            self._voice_stream_pos = 0
            self._voice_stream_spoken = False
            self._flush_pending = False
            is_ok = bool(msg.get("ok", True)) and not bool(msg.get("cancelled", False))
            if not final_text.strip():
                if msg.get("cancelled"):
                    final_text = "Генерация остановлена пользователем."
                elif not is_ok:
                    final_text = str(msg.get("error") or "Не удалось получить ответ.")
            if msg.get("branch"):
                if not hasattr(self, "_regen_answers"):
                    self._regen_answers = []
                if is_ok and final_text.strip():
                    self._regen_answers.append(final_text.strip())
                brain_lbl = str(msg.get("brain") or f"вариант №{msg.get('variant') or len(self._regen_answers) + 1}")
            else:
                if is_ok and final_text.strip():
                    self._regen_answers = [final_text.strip()]
                brain_lbl = str(msg.get("brain", "") or "")
            self._append_bubble("noah", final_text, brain_lbl,
                               ts=msg.get("ts"), trace=msg.get("trace"),
                               cards=msg.get("cards"))
            if is_ok:
                self._update_artifact_from_text(final_text)
            self._set_status("idle")
            if msg.get("mood_state"):
                self._apply_mood_state(msg.get("mood_state"))
            if msg.get("followups"):
                self._set_chat_followups(msg.get("followups") or [])
            else:
                self._set_chat_followups([])
            if self.avatar is not None:
                if hasattr(self.avatar, "react_to_reply"):
                    self.avatar.react_to_reply(final_text, ok=is_ok)
                elif hasattr(self.avatar, "set_emotion"):
                    self.avatar.set_emotion("happy", duration_s=2.5)
            self._sessions_refresh.start()
            # v0.17.0 канальность: голосовые запросы — озвучиваем; чат — только
            # текст. При потоковой озвучке дочитываем только оставшийся хвост.
            if str(msg.get("channel") or "") == "voice" and self.speaker is not None \
                    and str(self.cfg.get("voice", {}).get("engine", "auto")) != "off":
                prefix_ok = (
                    was_voice_stream
                    and 0 < streamed_pos <= len(final_text)
                    and prev_stream[:min(24, streamed_pos)] == final_text[:min(24, streamed_pos)]
                )
                if was_voice_stream and not prefix_ok and streamed_pos > 0:
                    self.speaker.stop()
                to_speak = final_text[streamed_pos:].strip() if prefix_ok else final_text
                cleaned = voicemod.clean_for_speech(to_speak) if to_speak else ""
                if cleaned:
                    self.speaker.say(to_speak, force=True)
                elif not (prefix_ok and was_spoken) and final_text.strip():
                    self.speaker.say("Готово, детали показал на экране.", force=True)
        elif mtype == "chat.user_echo":
            # v0.17.0: голосовая команда будилки — показать в диалоге и включить поток
            echo_txt = str(msg.get("text", "") or "")
            if echo_txt.strip():
                self._last_user_prompt = echo_txt.strip()
                self._regen_answers = []
                self._regen_variant_num = 1
            self._active_chat_rid = str(msg.get("rid") or "")
            self._stream_text = None
            self._append_bubble("user", echo_txt)
            self._set_status("thinking", "слушаю → думаю…")
            self._await_stream = True
            self._voice_stream_active = True
            self._voice_stream_pos = 0
            self._voice_stream_spoken = False
        elif mtype == "voice.wake_status":
            # статус будилки: в журнал панели и в подсказку поля ввода
            txt = str(msg.get("text", ""))
            self._log_tail.append(f"👂 [{time.strftime('%H:%M:%S')}] {txt}")
            self._log_tail = self._log_tail[-7:]
            self.home_log.setText("\n".join(self._log_tail))
        elif mtype == "voice.wake_state":
            # v0.30.0: реальное состояние будилки от ядра (может не совпадать
            # с конфигом, если микрофон не открылся) — кнопка и конфиг
            # в памяти подстраиваются под факт.
            enabled = bool(msg.get("enabled"))
            self._set_ears_state(enabled)
            try:
                self.cfg.setdefault("voice", {})["wake_enabled"] = enabled
            except Exception:
                pass
            if self.island is not None:
                try:
                    self.island.model.wake_enabled = enabled
                    self.island.refresh_display()
                except Exception:
                    pass
        elif mtype == "voice.partial":
            # живой текст команды: хозяин видит, ЧТО Ной расслышал
            pt = str(msg.get("text", "") or "")
            self.input.setPlaceholderText(f"🎤 {pt}" if pt else "Спросите что угодно…")
            if self.avatar is not None and pt:
                self.avatar.set_state("listening")
            if self.island is not None:
                try:
                    self.island.model.set_voice_partial(pt)
                    self.island.refresh_display()
                except Exception:
                    pass
        elif mtype == "voice.speak":
            # прямая реплика Ной голосом (подтверждения будилки)
            if self.speaker is not None:
                self.speaker.say(str(msg.get("text", "")), force=True)
        elif mtype == "voice.latency_report":
            rep = str(msg.get("report") or "Замеров задержки пока нет.")
            self._toast(APP_NAME, rep, 7000)
            self._show_banner("Задержка голоса", rep.replace("\n", " "), 7000)
        elif mtype == "voice.qwen3_status":
            setup = msg.get("setup") or {}
            profs = msg.get("profiles") or []
            txt = str(setup.get("summary") or "Статус Qwen3-TTS получен.")
            if profs:
                txt += f" Профилей клона: {len(profs)}."
            self._toast(APP_NAME, txt, 8000)
            self._show_banner("Qwen3-TTS", txt, 8000)
        elif mtype == "voice.qwen3_install":
            setup = msg.get("setup") or {}
            if msg.get("ok"):
                txt = str(msg.get("note") or setup.get("summary") or "Установка Qwen3-TTS завершена.")
            else:
                txt = str(msg.get("error") or msg.get("output") or "Не удалось установить qwen-tts.")
            self._toast(APP_NAME, txt, 9000)
            self._show_banner("Установка Qwen3-TTS", txt, 9000)
        elif mtype == "voice.stop":
            self._voice_stream_active = False
            self._voice_stream_pos = 0
            self._voice_stream_spoken = False
            if self.speaker is not None:
                try:
                    self.speaker.stop()
                except Exception:
                    pass
            try:
                ve.ENGINE.mouth_busy.clear()
            except Exception:
                pass
            if self.avatar is not None and hasattr(self.avatar, "set_speaking"):
                self.avatar.set_speaking(False)
            if self.island is not None:
                try:
                    self.island.model.set_speaking(False, 0.0)
                    self.island.refresh_display()
                except Exception:
                    pass
        elif mtype == "chat.delta":
            # v0.8.0: живой ответ — текст появляется по мере генерации
            # v0.30.4: delta приходит как ИНКРЕМЕНТ (новый кусок),
            # а не полный текст — копим его в поток. Также откладываем
            # _flush_chat на 80 мс: иначе каждый токен пересобирает
            # ВСЕ HTML-пузырьки диалога (O(n²) для длинного ответа).
            if not self._await_stream:
                return
            d_sid = str(msg.get("session") or "").strip()
            cur_sid = str(getattr(self, "_current_session", "") or "").strip()
            if cur_sid and d_sid and d_sid != cur_sid:
                return
            d_rid = str(msg.get("rid") or "").strip()
            active_rid = str(getattr(self, "_active_chat_rid", "") or "")
            if d_rid.startswith(("ui-", "regen-")) and active_rid != d_rid:
                return
            if msg.get("reset"):
                self._stream_text = ""
                if self._voice_stream_pos > 0 and self.speaker is not None:
                    self.speaker.stop()
                self._voice_stream_pos = 0
                self._voice_stream_spoken = False
            else:
                delta = str(msg.get("text", ""))
                self._stream_text = (self._stream_text or "") + delta
                self._pump_voice_stream()
            if not getattr(self, "_flush_pending", False):
                self._flush_pending = True
                QTimer.singleShot(80, self._flush_chat_now)
        elif mtype == "chat.status":
            self._set_status(msg.get("state", "idle"), msg.get("detail", ""), tool_name=str(msg.get("tool_name") or ""))
        elif mtype == "action.confirm_request":
            if not self.isVisible() and self.tray is not None:
                self._toast("Ной ждёт подтверждения", str(msg.get("title", "")), 5000)
            if self.island is not None:
                try:
                    self.island.model.set_core_state("waiting_confirm", str(msg.get("title") or ""))
                    self.island.model.set_confirm_pending({
                        "id": str(msg.get("id") or ""),
                        "action": str(msg.get("action") or ""),
                        "title": str(msg.get("title") or "Разрешить действие?"),
                    })
                    self.island.refresh_display()
                except Exception:
                    pass
            self._confirm_dialog(msg)
            if self.island is not None:
                try:
                    self.island.model.clear_confirm_pending(str(msg.get("id") or ""))
                    self.island.model.set_core_state(getattr(self, "_last_status_state", "idle"))
                    self.island.refresh_display()
                except Exception:
                    pass
        elif mtype == "notify.show":
            text = str(msg.get("text", ""))
            title = str(msg.get("title", "Ной"))
            self._show_banner(title, text)          # плашка в окне — точно видна
            if self.tray is not None:
                self._toast(title, text)             # и в трее тоже
            if self.island is not None:
                try:
                    self.island.model.push_alert(title, text, ttl_sec=12.0)
                    self.island.refresh_display()
                except Exception:
                    pass
            # v0.9.2: облачко у аватара — висит до закрытия, работает даже
            # когда панель свёрнута в трей (просьба хозяина)
            if bool(self.cfg.get("ui", {}).get("notify_bubble", True)):
                NotificationBubble.show_notification(title, text, self._bubble_anchor())
            # v0.9.4: сработавшее напоминание ОЗВУЧАЕТСЯ голосом (локально)
            if bool(self.cfg.get("ui", {}).get("voice_reminders", True)) \
                    and self.speaker is not None:
                self.speaker.say(text if "напоминан" in title.lower()
                                 else f"{title}. {text}")
            item = QListWidgetItem(f"{time.strftime('%d.%m %H:%M')} — {text}")
            _ic = _qicon("bell") if _icons.has_icon("bell") else _qicon("info")
            if _ic is not None:
                item.setIcon(_ic)
            self.notify_list.insertItem(0, item)
        elif mtype == "notify.close_all":
            # v0.9.4: «закрой (это) напоминание» — голосом или в чате;
            # ядро поняло само, без мозга — убираем облачка с экрана
            NotificationBubble.close_all()
            if self.island is not None:
                try:
                    self.island.model.clear_alert()
                    self.island.refresh_display()
                except Exception:
                    pass
        elif mtype == "notifications.list":
            self._fill_notifications(msg.get("items") or [])
        elif mtype == "action.executed":
            ok = "✔" if msg.get("ok") else "✖"
            args = "; ".join(f"{k}={v}" for k, v in (msg.get("args") or {}).items())
            res_txt = str(msg.get("result", "") or "")
            act_name = str(msg.get("action") or "")
            is_n8n_offline = (
                act_name == "n8n"
                and any(tok in res_txt.lower() for tok in (
                    "не подключён", "не запущен", "не отвечает",
                    "не удалось соединиться", "не удалось достучаться",
                ))
            )
            badge = "⚙" if is_n8n_offline else ok
            line = f"{badge} [{time.strftime('%H:%M:%S')}] {act_name} {args} → {res_txt}"
            self.log_view.appendPlainText(line)
            self._log_tail.append(line)
            self._log_tail = self._log_tail[-7:]
            self.home_log.setText("\n".join(self._log_tail))
            if is_n8n_offline:
                short_n8n = "n8n не подключён — нужна настройка URL и API-ключа (или запуск n8n)."
                self._toast(APP_NAME, short_n8n, 5000)
                self._show_banner("n8n — подключение", short_n8n, 7000)
                if msg.get("quick"):
                    QTimer.singleShot(50, lambda d=res_txt: self._open_n8n_setup_dialog(d))
            elif msg.get("quick") or not msg.get("ok"):
                toast_result = res_txt if len(res_txt) <= 150 else f"{res_txt[:150]}… (полный результат в журнале)"
                banner_result = res_txt if len(res_txt) <= 180 else f"{res_txt[:180]}…"
                self._toast(APP_NAME, f"{ok} {act_name}: {toast_result}", 5000)
                self._show_banner("Быстрое действие", f"{ok} {banner_result}", 6000)
            if msg.get("quick") and hasattr(self, "home_quick_out"):
                self.home_quick_out.setText(f"{badge} {act_name}: {res_txt}")
                self.home_quick_out.show()
        elif mtype == "memory.sessions":
            self._fill_sessions(msg.get("items") or [], msg.get("current") or "")
            self._boot_tick("sessions")
        elif mtype == "memory.history":
            self._render_history(msg.get("items") or [])
        elif mtype == "stats":
            if self.status_label.text().startswith("Подключение"):
                self._set_status("idle")
            self._apply_stats(msg)
            self._boot_tick("stats")
        elif mtype == "actions.list":
            self._fill_actions(msg.get("items") or [])
            self._boot_tick("actions")
        elif mtype == "reminders.list":
            self._fill_reminders(msg.get("items") or [])
            self._boot_tick("reminders")
        elif mtype == "reminders.result":
            self.remind_result.setText(msg.get("message", ""))
            self._sessions_refresh.start()
            # v0.9.1: после любого результата просим свежий список ещё раз —
            # раздел всегда показывает правду, даже если одно сообщение потерялось
            self.bus.send({"type": "reminders.list"})
        elif mtype == "screen.changed":
            self._screen_changes_hour += 1
            self._update_vision_label()
        elif mtype == "core.info":
            models = [str(m or "").strip() for m in (msg.get("models") or []) if str(m or "").strip()]
            lm = str(msg.get("local_model") or "").strip()
            if models:
                cur = self.cb_model.currentText()
                self.cb_model.blockSignals(True)
                self.cb_model.clear()
                self.cb_model.addItems(models)
                if lm and lm in models:
                    self.cb_model.setCurrentText(lm)
                elif cur in models:
                    self.cb_model.setCurrentText(cur)
                self.cb_model.blockSignals(False)
            elif lm and hasattr(self, "cb_model"):
                self.cb_model.blockSignals(True)
                if self.cb_model.findText(lm) < 0:
                    self.cb_model.addItem(lm)
                self.cb_model.setCurrentText(lm)
                self.cb_model.blockSignals(False)
            self._brain_v = lm or "?"
            self.brain_label.setText(
                f"мозг: {lm or '?'} · режим {msg.get('route_mode') or '?'}")
            if hasattr(self, "hero_model_chip"):
                self.hero_model_chip.setText(f"модель: {self._brain_v}")
            if hasattr(self, "chat_model_cb"):
                self.chat_model_cb.blockSignals(True)
                if models:
                    cur_chat = self.chat_model_cb.currentText()
                    self.chat_model_cb.clear()
                    self.chat_model_cb.addItem("auto")
                    for m_it in models:
                        if m_it != "auto" and self.chat_model_cb.findText(m_it) < 0:
                            self.chat_model_cb.addItem(m_it)
                    if lm and self.chat_model_cb.findText(lm) < 0:
                        self.chat_model_cb.addItem(lm)
                    if lm:
                        self.chat_model_cb.setCurrentText(lm)
                    elif cur_chat and self.chat_model_cb.findText(cur_chat) >= 0:
                        self.chat_model_cb.setCurrentText(cur_chat)
                else:
                    if lm and self.chat_model_cb.findText(lm) < 0:
                        self.chat_model_cb.addItem(lm)
                    if lm:
                        self.chat_model_cb.setCurrentText(lm)
                self.chat_model_cb.blockSignals(False)
            if "unlimited_heavy_mode" in msg:
                _unlim = bool(msg.get("unlimited_heavy_mode"))
                if hasattr(self, "chat_unlimited_cb"):
                    self.chat_unlimited_cb.blockSignals(True)
                    self.chat_unlimited_cb.setChecked(_unlim)
                    self.chat_unlimited_cb.blockSignals(False)
                if hasattr(self, "mp_unlimited"):
                    self.mp_unlimited.blockSignals(True)
                    self.mp_unlimited.setChecked(_unlim)
                    self.mp_unlimited.blockSignals(False)
            if self.status_label.text().startswith("Подключение"):
                self._set_status("idle")
            if msg.get("profile"):
                self._set_profile(msg.get("profile"), msg.get("profiles_known"),
                                  msg.get("user_name") or "")
            self._sessions_refresh.start()
            # Фаза 5: «кто за компьютером?» при запуске (если включено)
            QTimer.singleShot(200, lambda: self._maybe_ask_profile(msg))
            # v0.9.0: анкета-знакомство при первом запуске профиля
            QTimer.singleShot(400, lambda: self.bus.send(
                {"type": "personal.list", "kind": "prefs"}))
            QTimer.singleShot(600, self._maybe_offer_wizard)
        elif mtype == "profile.changed":
            self.cfg = cfgmod.load()   # v0.9.18: конфиг пишется ядром — перечитываем
            self._set_profile(msg.get("profile"), msg.get("known"),
                              msg.get("user_name") or "")
            # Синхронизируем поля настроек и список пользователей
            if hasattr(self, "cb_profile"):
                self.cb_profile.blockSignals(True)
                self.cb_profile.clear()
                self.cb_profile.addItems(self._profiles_known or ["default"])
                self.cb_profile.setCurrentText(self._profile_v)
                self.cb_profile.blockSignals(False)
            if hasattr(self, "ed_user_name"):
                self.ed_user_name.blockSignals(True)
                _pd = ((self.cfg.get("profiles") or {}).get("data") or {}).get(self._profile_v) or {}
                self.ed_user_name.setText(str(_pd.get("user_name") or msg.get("user_name") or ""))
                self.ed_user_name.blockSignals(False)
            # Stage 1.7: привязка языка / голоса / аватара к переключённому профилю
            _pd_bind = ((self.cfg.get("profiles") or {}).get("data") or {}).get(self._profile_v) or {}
            _p_lang = i18nmod.normalize_lang(msg.get("language") or _pd_bind.get("language") or i18nmod.get_language(self.cfg))
            _p_voice = str(msg.get("tts_voice") or _pd_bind.get("tts_voice") or (self.cfg.get("voice") or {}).get("tts_voice") or "maya")
            _p_avatar = str(msg.get("avatar_style") or _pd_bind.get("avatar_style") or (self.cfg.get("ui") or {}).get("avatar_style") or "android")
            if hasattr(self, "cmb_ui_lang"):
                _lidx = self.cmb_ui_lang.findData(_p_lang)
                if _lidx >= 0:
                    self.cmb_ui_lang.blockSignals(True)
                    self.cmb_ui_lang.setCurrentIndex(_lidx)
                    self.cmb_ui_lang.blockSignals(False)
            if hasattr(self, "cmb_voice") and _p_voice in getattr(self, "_voice_ids", []):
                self.cmb_voice.blockSignals(True)
                self.cmb_voice.setCurrentIndex(self._voice_ids.index(_p_voice))
                self.cmb_voice.blockSignals(False)
            if self.speaker is not None:
                self.speaker.voice_name = _p_voice
            if hasattr(self, "cmb_avatar_style"):
                _aidx = self.cmb_avatar_style.findData(_p_avatar)
                if _aidx >= 0:
                    self.cmb_avatar_style.blockSignals(True)
                    self.cmb_avatar_style.setCurrentIndex(_aidx)
                    self.cmb_avatar_style.blockSignals(False)
            if (
                self.avatar is not None
                and getattr(self.avatar, "_style", None) != _p_avatar
                and (alib.is_builtin(_p_avatar) or alib.style_ready(_p_avatar))
            ):
                self.avatar.set_style(_p_avatar)
            try:
                ve.ENGINE.reconfigure(self.cfg)
            except Exception:
                pass
            self._apply_ui_language(_p_lang)
            if hasattr(self, "home_weather_city"):
                _p_city = str(_pd_bind.get("user_city") or self.cfg.get("user_city") or "").strip()
                self.home_weather_city.setText(_p_city)
            self._sync_avatar_preview()
            self._rebuild_avatar_gallery()
            try:
                self.bus.send({"type": "home.action", "action": "snapshot"})
            except Exception:
                pass
            self._update_avatar_lib_label()
            self._refresh_users()
            # v0.8.0 «конфиденциальность»: чужой диалог не остаётся на экране —
            # при смене профиля чат очищается, у каждого свои сообщения
            self._clear_chat()
            self._current_session = ""
            self._append_bubble(
                "noah",
                f"Профиль «{msg.get('profile')}» активен. Это его личный диалог: сообщения, "
                "память и напоминания других профилей скрыты. Чем займёмся?",
                brain="система")
            self._current_session = ""
            if msg.get("is_new"):
                self._toast(APP_NAME, f"Создала профиль «{msg.get('profile')}» — "
                                      "свои диалоги, память и напоминания. Переключение: "
                                      "фразой «я Имя» или кнопкой «Профиль» слева.", 6000)
            self._sessions_refresh.start()
            self.bus.send({"type": "stats.get"})
            self.bus.send({"type": "home.action", "action": "snapshot"})
            self.bus.send({"type": "reminders.list"})
            self.bus.send({"type": "notifications.list"})
            # v0.9.0: личные данные другого профиля — обновляем все разделы
            self._editing_contact_id = None
            if hasattr(self, "mem_facts_list"):
                self.mem_facts_list.clear()
            self._mem_facts_cache = []
            if hasattr(self, "mem_digest_lab"):
                self.mem_digest_lab.setText("Дайджест ещё не собирался. Нажмите «🌙 Дайджест дня».")
            self.bus.send({"type": "personal.list", "kind": "prefs"})
            self.bus.send({"type": "personal.list", "kind": "contacts"})
            self.bus.send({"type": "personal.list", "kind": "skills"})
            self.bus.send({"type": "personal.list", "kind": "projects"})
            self.bus.send({"type": "mind.action", "action": "what_i_know"})
            self._wizard_shown = False
            QTimer.singleShot(700, self._maybe_offer_wizard)

        # ============================================== v0.9.0 «Личный Ной»
        elif mtype == "personal.list":
            kind = str(msg.get("kind", ""))
            items = msg.get("items") or []
            if kind == "prefs":
                self._fill_prefs(items)
                self._update_know_chips()
            elif kind == "contacts":
                self._fill_contacts(items)
            elif kind == "skills":
                self._fill_skills(items)
            elif kind == "projects":
                self._fill_projects(items)
        elif mtype == "personal.result":
            ok = bool(msg.get("ok"))
            kind = str(msg.get("kind", ""))
            text = str(msg.get("message", ""))
            if kind == "contacts":
                self.contacts_result.setText(text)
            if self.tray is not None:
                self._toast("Ной — контакты" if kind == "contacts" else "Ной", text, 6000)
        elif mtype == "persona.list":
            self._refresh_persona_combo(
                items=msg.get("items") or [],
                active=str(msg.get("active") or ""),
            )
        elif mtype == "persona.result":
            text = str(msg.get("message", "") or "")
            if text and self.tray is not None:
                self._toast("Ной — личность", text, 5000)
        elif mtype == "profiles.edited":
            ok = bool(msg.get("ok"))
            if ok:
                self.cfg = cfgmod.load()
                if msg.get("known"):
                    self._profiles_known = [str(k) for k in msg["known"]]
                active_p = str(msg.get("active") or (self.cfg.get("profiles") or {}).get("active") or self._profile_v)
                uname = str(msg.get("user_name") or "")
                self._set_profile(active_p, self._profiles_known, uname)
                if hasattr(self, "cb_profile"):
                    self.cb_profile.blockSignals(True)
                    self.cb_profile.clear()
                    self.cb_profile.addItems(self._profiles_known or ["default"])
                    self.cb_profile.setCurrentText(self._profile_v)
                    self.cb_profile.blockSignals(False)
                if hasattr(self, "ed_user_name"):
                    self.ed_user_name.blockSignals(True)
                    _pd = ((self.cfg.get("profiles") or {}).get("data") or {}).get(self._profile_v) or {}
                    self.ed_user_name.setText(str(_pd.get("user_name") or uname))
                    self.ed_user_name.blockSignals(False)
                self._refresh_users()
                self.bus.send({"type": "stats.get"})
                self._toast(APP_NAME, str(msg.get("message", "Профиль обновлён")), 5000)
            else:
                self.users_result.setText(str(msg.get("message", "")))
        elif mtype == "profiles.deleted":
            ok = bool(msg.get("ok"))
            self.cfg = cfgmod.load()
            if msg.get("known"):
                self._profiles_known = [str(k) for k in msg["known"]]
            if msg.get("active"):
                self._set_profile(msg.get("active"), self._profiles_known,
                                  msg.get("user_name") or "")
            if hasattr(self, "cb_profile"):
                self.cb_profile.blockSignals(True)
                self.cb_profile.clear()
                self.cb_profile.addItems(self._profiles_known or ["default"])
                self.cb_profile.setCurrentText(self._profile_v)
                self.cb_profile.blockSignals(False)
            self._refresh_users()
            if ok:
                if msg.get("was_active"):
                    self._editing_contact_id = None
                    self._clear_chat()
                    self._current_session = ""
                    if hasattr(self, "mem_facts_list"):
                        self.mem_facts_list.clear()
                    self._mem_facts_cache = []
                    if hasattr(self, "mem_digest_lab"):
                        self.mem_digest_lab.setText(
                            "Дайджест ещё не собирался. Нажмите «🌙 Дайджест дня».")
                    self._sessions_refresh.start()
                    self.bus.send({"type": "stats.get"})
                    self.bus.send({"type": "home.action", "action": "snapshot"})
                    self.bus.send({"type": "reminders.list"})
                    self.bus.send({"type": "notifications.list"})
                    self.bus.send({"type": "personal.list", "kind": "prefs"})
                    self.bus.send({"type": "personal.list", "kind": "contacts"})
                    self.bus.send({"type": "personal.list", "kind": "skills"})
                    self.bus.send({"type": "personal.list", "kind": "projects"})
                    self.bus.send({"type": "mind.action", "action": "what_i_know"})
                self._toast(APP_NAME, str(msg.get("message", "Профиль удалён")), 6000)
            else:
                self.users_result.setText(str(msg.get("message", "")))
        elif mtype == "wizard.saved":
            if msg.get("ok"):
                # v0.9.18: ядро только что записало wizard_done в config.json —
                # перечитываем, чтобы локальная копия панели не оказалась старше
                self.cfg = cfgmod.load()
                n = int(msg.get("prefs_saved", 0))
                self._toast(APP_NAME,
                            f"Анкета сохранена: предпочтений записано {n}. "
                            "Смотреть: раздел «Память».", 6000)
                self._update_know_chips()
                self.bus.send({"type": "stats.get"})
        elif mtype == "files.results":
            self._fill_files(msg.get("items") or [], msg.get("status"),
                             smart=bool(msg.get("smart")),
                             smart_query=str(msg.get("smart_query", "")))
        elif mtype == "files.status":
            self._files_status = msg.get("status") or {}
            self._update_files_status()

        # ============================================== v0.33.13 «Разум»
        elif mtype == "mind.status":
            if not msg.get("ok"):
                self.mind_status_v.setText(str(msg.get("message") or "Разум недоступен"))
                return
            data = msg.get("data") or {}
            _mem = data.get("memory") or {}
            self.mind_status_v.setText(
                f"Память: {_mem.get('notes', 0)} фактов, "
                f"{_mem.get('reflections', 0)} размышлений; "
                f"модулей: {len(data.get('modules') or [])}. "
                f"{str(data.get('evolution') or '').strip()}")
            evolve = data.get("evolve")
            if evolve is not None:
                self._mind_set_evolve(bool(evolve))
        elif mtype == "mind.list":
            kind = str(msg.get("kind", ""))
            if not msg.get("ok"):
                if kind == "notes":
                    self._fill_mind_notes([])
                elif kind == "ideas":
                    self._fill_mind_ideas([])
                elif kind == "modules":
                    self._fill_mind_modules([])
                return
            items = msg.get("items") or []
            if kind in ("notes", "memory"):
                self._fill_mind_notes(items)
                self._mem_fill_facts(items)
            elif kind == "ideas":
                self._fill_mind_ideas(items)
            elif kind == "modules":
                self._fill_mind_modules(items)
        elif mtype == "mind.result":
            action = str(msg.get("action", ""))
            ok = bool(msg.get("ok"))
            result = msg.get("result") or {}
            note = str(result.get("message") or "")
            if not ok:
                self._toast(APP_NAME, f"Разум ({action}): {note or 'не выполнено'}", 6000)
                return
            if action in ("remember", "idea_add"):
                # свежее состояние после добавления
                self.bus.send({"type": "mind.status"})
                self.bus.send({"type": "mind.list", "kind": "notes", "limit": 100})
                self.bus.send({"type": "mind.list", "kind": "ideas", "limit": 50})
            elif action in ("forget", "edit", "approve_idea", "done_idea", "reject_idea"):
                self.bus.send({"type": "mind.list", "kind": "notes", "limit": 100})
                self.bus.send({"type": "mind.list", "kind": "ideas", "limit": 50})
            elif action == "what_i_know":
                self._mem_fill_facts(result.get("notes") or [])
            elif action == "daily_digest":
                md = str(result.get("markdown") or note or "Дайджест собран.")
                if hasattr(self, "mem_digest_lab"):
                    self.mem_digest_lab.setText(md)
                self._show_banner("Ночной дайджест Ноя", md[:240], 7000)
            elif action == "review_now":
                txt = str(result.get("text") or note or "Обзор разума завершён.")
                try:
                    from noah.mind.evolution import format_review_summary
                    banner_txt = format_review_summary(txt, max_len=240)
                except Exception:
                    banner_txt = txt[:240].rsplit(" ", 1)[0] + "…" if len(txt) > 240 else txt
                self.mind_mod_result.setText(txt)
                self._show_banner("Разум — самоанализ завершён", banner_txt, 8000)
                self.bus.send({"type": "mind.status"})
                self.bus.send({"type": "mind.list", "kind": "notes", "limit": 100})
                self.bus.send({"type": "mind.list", "kind": "ideas", "limit": 50})
                self.bus.send({"type": "mind.action", "action": "graph_stats"})
            elif action == "run_module":
                txt = str(result.get("text") or note or "Модуль выполнен.")
                try:
                    from noah.mind.evolution import format_review_summary
                    banner_txt = format_review_summary(txt, max_len=240)
                except Exception:
                    banner_txt = txt[:240].rsplit(" ", 1)[0] + "…" if len(txt) > 240 else txt
                self.mind_mod_result.setText(txt)
                self._show_banner("Разум — модуль выполнен", banner_txt, 8000)
                if str(result.get("status", "")) != "started":
                    self.bus.send({"type": "mind.status"})
                    self.bus.send({"type": "mind.list", "kind": "notes", "limit": 100})
            elif action in ("evolve_on", "evolve_off"):
                self._mind_set_evolve(bool(result.get("evolve")))
            elif action == "graph_stats":
                n_nodes = int(result.get("nodes", 0) or 0)
                n_edges = int(result.get("edges", 0) or 0)
                if n_nodes == 0:
                    self.mind_graph_v.setText(
                        "Граф знаний пока пуст (вершин 0, связей 0) — расскажите о себе "
                        "в диалоге («Меня зовут…», «Я люблю…», «Проект X использует Python»), "
                        "и связи появятся автоматически.")
                else:
                    self.mind_graph_v.setText(
                        f"Граф знаний: вершин {n_nodes}, связей {n_edges}.")
            elif action in ("graph_snapshot", "graph_sync"):
                snap = result.get("snapshot") or {}
                if getattr(self, "mind_graph_canvas", None) is not None:
                    self.mind_graph_canvas.set_graph(snap)
                st_g = snap.get("stats") or {}
                synced = snap.get("synced") or {}
                n_all = int(st_g.get("total_nodes", 0) or 0)
                e_all = int(st_g.get("total_edges", 0) or 0)
                n_sh = int(st_g.get("shown_nodes", 0) or 0)
                e_sh = int(st_g.get("shown_edges", 0) or 0)
                add_e = int(synced.get("added_edges", 0) or 0)
                if n_all == 0:
                    self.mind_graph_v.setText(
                        "Граф знаний пока пуст — расскажите о себе или нажмите «↻ Синхронизировать из памяти»."
                    )
                else:
                    suffix = f" (+новых связей: {add_e})" if action == "graph_sync" and add_e > 0 else ""
                    self.mind_graph_v.setText(
                        f"Граф знаний: вершин {n_all}, связей {e_all} (показано {n_sh}/{e_sh}){suffix}. Клик по узлу покажет детали."
                    )
            elif action == "graph_query":
                node = result.get("node") or {}
                nm_sel = str(node.get("name") or "")
                if nm_sel and getattr(self, "mind_graph_canvas", None) is not None:
                    self.mind_graph_canvas.set_selected(nm_sel)
                links = [f"{l.get('relation', '?')} → {l.get('to', '?')}"
                         for l in node.get("links", [])]
                inbound = [f"{l.get('from', '?')} → {l.get('relation', '?')}"
                           for l in node.get("inbound", [])]
                lines = [f"Сущность «{nm_sel}»:"]
                lines += ["· " + l for l in links]
                lines += ["· " + l for l in inbound]
                self.mind_graph_v.setText("\n".join(lines))
            if note:
                self._toast(APP_NAME, f"Разум ({action}): {note}", 5000)
        elif mtype == "agents.status":
            if msg.get("ok"):
                self._fill_agents_pool(
                    msg.get("pool") or {},
                    msg.get("ipw") or {},
                    msg.get("mcp") or {},
                )
        elif mtype == "agents.result":
            action = str(msg.get("action", ""))
            if not msg.get("ok"):
                self._toast(APP_NAME, f"Пул агентов ({action}): {msg.get('message') or 'ошибка'}", 6000)
            else:
                task = msg.get("task") or {}
                tid = task.get("task_id", "?")
                self._toast(APP_NAME, f"Пул агентов ({action}): {tid} [{task.get('status', '?')}]", 5000)
                self.bus.send({"type": "agents.status"})
        elif mtype == "ipw.status":
            if msg.get("ok"):
                self.mind_agents_v.setText(str(msg.get("report") or ""))
        elif mtype == "mcp.list":
            if msg.get("ok"):
                self._toast(APP_NAME, str(msg.get("summary") or "MCP готов"), 4000)
        elif mtype == "skills.plugins":
            items = msg.get("items") or []
            total = int(msg.get("total_skills") or 0)
            lbl = getattr(self, "system_skills_status", None)
            if lbl is not None:
                lbl.setText(f"Системные навыки: {total} шт., плагинов: {len(items)}.")
            if hasattr(self, "plugins_list"):
                self._fill_plugins(items, total=total)
        elif mtype == "skills.hotplug_result":
            self._load_system_skills()
            note = str(msg.get("message") or "Навыки обновлены")
            if hasattr(self, "plugins_detail") and note:
                self.plugins_detail.setText(note)
            self._toast(APP_NAME, note, 4000)
        elif mtype == "core.result":
            rtype = str(msg.get("request_type", ""))
            res = msg.get("result") or {}
            if rtype in ("supervisor.host_add", "supervisor.host_remove") and isinstance(res, dict):
                ok = (res.get("status") == "ok")
                host = str(res.get("host") or "")
                if ok:
                    if rtype == "supervisor.host_add" and hasattr(self, "ed_host_add"):
                        self.ed_host_add.clear()
                    elif rtype == "supervisor.host_remove" and hasattr(self, "ed_host_remove"):
                        self.ed_host_remove.clear()
                    self._refresh_hosts_ui()
                    note = (f"Хост «{host}» добавлен в белый список."
                            if rtype == "supervisor.host_add"
                            else f"Хост «{host}» удалён из белого списка.")
                else:
                    note = str(res.get("message") or "Операция над списком хостов не выполнена.")
                self._toast(APP_NAME, note, 5000)
            elif rtype in ("supervisor.adapt", "supervisor.set_auto_adapt") and isinstance(res, dict):
                self._refresh_hosts_ui()
                note = str(res.get("message") or "Белый список Надзирателя обновлён.")
                if hasattr(self, "security_out") and rtype == "supervisor.adapt" and res.get("report"):
                    rep = res.get("report") or {}
                    lines = [note]
                    for it in rep.get("added") or []:
                        lines.append(f"  + {it.get('host')} ({it.get('reason')})")
                    for it in rep.get("rejected") or []:
                        lines.append(f"  ✖ {it.get('host')} — {it.get('reason')}")
                    self.security_out.setPlainText("\n".join(lines))
                self._toast(APP_NAME, note, 4000)
        elif mtype == "studio.progress":
            if hasattr(self, "studio_prog"):
                self.studio_prog.setValue(int(msg.get("pct") or 0))
                self.studio_prog.show()
            if hasattr(self, "studio_out") and msg.get("note"):
                self.studio_out.appendPlainText(str(msg.get("note")))
        elif mtype == "studio.result":
            self._studio_set_busy(False)
            res_txt = str(msg.get("message") or "")
            low_res = res_txt.lower()
            ok_flag = bool(msg.get("ok", True)) and not any(
                m in low_res for m in (
                    "не найден", "ошибка", "не доступен", "недоступен",
                    "отклонил", "не установлен", "нет ни одной", "не удалось",
                    "отсутствуют ноды", "не завершилась",
                )
            )
            if hasattr(self, "studio_prog"):
                if ok_flag and msg.get("action") != "status":
                    self.studio_prog.setValue(100)
                    QTimer.singleShot(1800, lambda: self.studio_prog.hide() if hasattr(self, "studio_prog") else None)
                else:
                    self.studio_prog.setValue(0)
                    self.studio_prog.hide()
            if hasattr(self, "studio_out"):
                self.studio_out.setPlainText(res_txt)
            if hasattr(self, "studio_gallery_list") and msg.get("gallery") is not None:
                self.studio_gallery_list.clear()
                for item in msg.get("gallery") or []:
                    _name = str(item.get("name") or item.get("prompt") or item.get("file") or "?")
                    _path = str(item.get("path") or item.get("local_path") or "")
                    _label = f"[{item.get('kind')}] {_name} ({_path})" if _path else f"[{item.get('kind')}] {_name}"
                    _li = QListWidgetItem(_label)
                    _li.setData(Qt.UserRole, _path)
                    self.studio_gallery_list.addItem(_li)
        elif mtype == "appgen.progress":
            if hasattr(self, "appgen_prog"):
                self.appgen_prog.setValue(int(msg.get("pct") or 0))
            if hasattr(self, "appgen_out") and msg.get("note"):
                self.appgen_out.appendPlainText(str(msg.get("note")))
        elif mtype == "appgen.result":
            if hasattr(self, "appgen_prog") and msg.get("action") == "generate":
                self.appgen_prog.setValue(100 if msg.get("ok", True) else 0)
            if msg.get("action") in ("generate", "stop") and not msg.get("url"):
                self._appgen_last_url = ""
                if msg.get("action") == "stop" and hasattr(self, "appgen_open_url_btn"):
                    _has_idx = bool(
                        getattr(self, "_appgen_last_entry", "")
                        and Path(str(getattr(self, "_appgen_last_entry", ""))).is_file()
                    )
                    self.appgen_open_url_btn.setEnabled(_has_idx)
            if msg.get("action") == "start" and not msg.get("ok", True) and not msg.get("url"):
                self._appgen_last_url = ""
                if hasattr(self, "appgen_open_url_btn"):
                    self.appgen_open_url_btn.setEnabled(False)
            if hasattr(self, "appgen_out"):
                self.appgen_out.setPlainText(str(msg.get("message") or ""))
            if msg.get("slug") and hasattr(self, "appgen_name") and msg.get("action") == "generate":
                self.appgen_name.setText(str(msg.get("slug") or ""))
            if msg.get("app_dir"):
                self._appgen_last_dir = str(msg.get("app_dir") or "")
            if msg.get("entry_file"):
                self._appgen_last_entry = str(msg.get("entry_file") or "")
                if hasattr(self, "appgen_open_url_btn"):
                    self.appgen_open_url_btn.setEnabled(True)
            if hasattr(self, "appgen_apps_list") and msg.get("apps") is not None:
                self.appgen_apps_list.clear()
                for ap in msg.get("apps") or []:
                    _s = str(ap.get("slug") or "")
                    _k = str(ap.get("kind") or "web")
                    _li = QListWidgetItem(f"{_s} [{_k}]")
                    _li.setData(Qt.UserRole, _s)
                    self.appgen_apps_list.addItem(_li)
            if msg.get("url"):
                self._appgen_last_url = str(msg.get("url") or "")
                if hasattr(self, "appgen_open_url_btn"):
                    self.appgen_open_url_btn.setEnabled(True)
                if msg.get("action") == "start":
                    QDesktopServices.openUrl(QUrl(self._appgen_last_url))
        elif mtype == "archmap.result":
            if msg.get("html_path"):
                self._archmap_html_path = str(msg.get("html_path"))
            if msg.get("svg_path"):
                self._archmap_svg_path = str(msg.get("svg_path"))
            if hasattr(self, "archmap_out"):
                self.archmap_out.setPlainText(str(msg.get("message") or ""))
        elif mtype == "security.result":
            sec_msg = str(msg.get("message") or "")
            if hasattr(self, "security_out"):
                self.security_out.setPlainText(sec_msg)
            if msg.get("action") == "bug_hunters" and sec_msg:
                self._toast("🐞 Охотники за багами", sec_msg[:180], 6000)
                self._show_banner("🐞 Охотники за багами", sec_msg[:280], 9000)
            if msg.get("artifact_path"):
                self._last_artifact_path = str(msg.get("artifact_path"))
                if hasattr(self, "btn_sec_open_artifact"):
                    self.btn_sec_open_artifact.setEnabled(True)
            if msg.get("leftover_paths") is not None or msg.get("leftover_items") is not None:
                raw_paths = [str(p) for p in (msg.get("leftover_paths") or []) if str(p)]
                raw_items = msg.get("leftover_items")
                if isinstance(raw_items, list):
                    items = [dict(it) for it in raw_items if isinstance(it, dict)]
                else:
                    items = [
                        {"kind": "dir", "path": p, "name": Path(p).name, "size": 0, "files": 0, "age_days": 0}
                        for p in raw_paths
                    ]
                if not raw_paths and items:
                    raw_paths = [str(it.get("path")) for it in items if it.get("kind") == "dir" and it.get("path")]
                self._sec_leftover_paths = raw_paths
                self._sec_leftover_items = items
                self._sec_leftovers_populate(items)
                if hasattr(self, "btn_sec_clean_leftovers"):
                    self.btn_sec_clean_leftovers.setEnabled(bool(self._sec_leftover_paths))
            elif msg.get("action") == "leftovers_clean":
                cleaned = {str(p) for p in (msg.get("cleaned_paths") or []) if str(p)}
                if cleaned:
                    self._sec_leftover_paths = [p for p in self._sec_leftover_paths if p not in cleaned]
                    self._sec_leftover_items = [
                        it for it in getattr(self, "_sec_leftover_items", [])
                        if str(it.get("path") or "") not in cleaned
                    ]
                    self._sec_leftovers_populate(self._sec_leftover_items)
                else:
                    self._sec_leftover_paths = []
                    self._sec_leftover_items = []
                    self._sec_leftovers_populate([])
                if hasattr(self, "btn_sec_clean_leftovers"):
                    self.btn_sec_clean_leftovers.setEnabled(bool(self._sec_leftover_paths))
        elif mtype == "helix.result":
            if hasattr(self, "security_out"):
                self.security_out.setPlainText(str(msg.get("message") or ""))
        elif mtype == "automation.result":
            if hasattr(self, "automation_out"):
                self.automation_out.setPlainText(str(msg.get("message") or ""))
            if msg.get("active_workflow") is not None or msg.get("action", "").startswith("wf_"):
                awf = msg.get("active_workflow")
                if awf is None and isinstance(msg.get("workflows"), list) and msg["workflows"]:
                    awf = msg["workflows"][0]
                if isinstance(awf, dict) and awf.get("name"):
                    self._active_wf_name = str(awf.get("name") or "")
                elif msg.get("action") == "wf_delete":
                    self._active_wf_name = ""
                if getattr(self, "wf_canvas", None) is not None:
                    self.wf_canvas.set_workflow(awf, msg.get("last_run"))
            if isinstance(msg.get("kanban"), dict):
                self._fill_kanban_board(msg["kanban"])
            if msg.get("office_url"):
                self._auto_office_url = str(msg.get("office_url"))
                if msg.get("action") == "office_url" and msg.get("office_ready", True):
                    QDesktopServices.openUrl(QUrl(self._auto_office_url))
            if str(msg.get("action") or "") == "wf_trigger" and msg.get("message"):
                wf_msg = str(msg.get("message") or "")
                self._show_banner("⚡ Авто-сценарий", wf_msg[:260], 6000)
                if getattr(self, "island", None) is not None and hasattr(self.island, "push_notification"):
                    try:
                        self.island.push_notification("⚡ Авто-сценарий", wf_msg[:110], ttl_sec=6.0)
                    except Exception:
                        pass
        elif mtype == "search_agents.result":
            if hasattr(self, "search_agents_out"):
                self.search_agents_out.setPlainText(str(msg.get("message") or ""))
        elif mtype == "companion.result":
            txt = str(msg.get("message") or "")
            tgt = str(msg.get("target") or "")
            if tgt == "security" and hasattr(self, "security_out"):
                self.security_out.setPlainText(txt)
            elif tgt == "search_agents" and hasattr(self, "search_agents_out"):
                self.search_agents_out.setPlainText(txt)
            else:
                self._toast(APP_NAME, txt[:220] or "Статус компаньонов обновлён.", 6000)
        elif mtype == "mind_pro.result":
            if msg.get("script_path"):
                self._mp_script_path = str(msg.get("script_path"))
            if hasattr(self, "mind_pro_out"):
                self.mind_pro_out.setPlainText(str(msg.get("message") or ""))
        elif mtype == "relay.status":
            rel = msg.get("relay") or {}
            if hasattr(self, "lbl_relay_status"):
                lan_hint = ""
                try:
                    from noah.remote import DEFAULT_PORT, lan_ip_candidates
                    rport = int(((self.cfg.get("remote") or {}).get("port")) or DEFAULT_PORT)
                    lan_ip = lan_ip_candidates()[0]
                    lan_hint = f" · LAN-пульт: http://{lan_ip}:{rport}/"
                except Exception:
                    pass
                if rel.get("connected"):
                    self.lbl_relay_status.setText(
                        f"Статус релея: онлайн ({rel.get('ws_url') or ''}, запросов: {rel.get('requests_proxied', 0)}){lan_hint}."
                    )
                elif rel.get("last_error"):
                    self.lbl_relay_status.setText(f"Статус релея: {rel.get('last_error')}{lan_hint}")
                elif rel.get("configured"):
                    self.lbl_relay_status.setText(f"Статус релея: ожидание подключения ({rel.get('ws_url') or ''}){lan_hint}.")
                else:
                    self.lbl_relay_status.setText(f"Статус релея: выключен (резерв — Telegram Bot API){lan_hint}.")
        elif mtype == "usage.clear_result":
            status_text = str(msg.get("message") or "")
            if hasattr(self, "lbl_usage_status") and status_text:
                self.lbl_usage_status.setText(status_text)
            if msg.get("ok"):
                self._toast(APP_NAME, status_text or "Данные активности удалены.", 5000)
            else:
                self._toast(APP_NAME, status_text or "Не удалось удалить данные активности.", 6000)
        elif mtype == "config.updated":
            if msg.get("from") == "core":
                try:
                    self.cfg = cfgmod.load()
                    self._refresh_hosts_ui()
                except Exception:
                    pass
        elif mtype == "support.status":
            self._apply_support_status(msg)
        elif mtype == "support.preview":
            if hasattr(self, "sup_preview_out"):
                self.sup_preview_out.setPlainText(str(msg.get("text") or ""))
        elif mtype == "support.sent":
            info_txt = str(msg.get("message") or "")
            if hasattr(self, "sup_status_lbl"):
                self.sup_status_lbl.setText(info_txt)
            self._apply_support_status(msg)
            if msg.get("ok"):
                if hasattr(self, "sup_subject_ed"):
                    self.sup_subject_ed.clear()
                if hasattr(self, "sup_body_ed"):
                    self.sup_body_ed.clear()
            self._toast(APP_NAME, info_txt or "Обращение обработано.", 6000)
        elif mtype == "support.flush_result":
            info_txt = str(msg.get("message") or "")
            if hasattr(self, "sup_status_lbl") and info_txt:
                self.sup_status_lbl.setText(info_txt)
            self._apply_support_status(msg)
            if info_txt:
                self._toast(APP_NAME, info_txt, 5000)
        elif mtype == "home.widgets":
            self._apply_home_widgets(msg)
        elif mtype == "translator.result":
            self._apply_translator_result(msg)
        elif mtype == "game_coach.result":
            advice = str(msg.get("advice") or "")
            if not advice and msg.get("game"):
                advice = f"🎮 Определена игра: {msg.get('game')} ({msg.get('genre') or '—'})"
            if not advice:
                advice = str(msg.get("message") or msg.get("error") or "")
            if advice:
                self._show_banner("🎮 Игровой коуч", advice[:320], 6000)
                if hasattr(self, "security_out"):
                    self.security_out.setPlainText(advice)
                if getattr(self, "island", None) is not None and hasattr(self.island, "push_notification"):
                    hud = msg.get("hud") if isinstance(msg.get("hud"), dict) else {}
                    hud_title = str(hud.get("title") or "🎮 Игровой коуч")
                    hud_text = str(hud.get("text") or advice[:96])
                    hud_ttl = float(hud.get("ttl_sec") or 5.0)
                    self.island.push_notification(hud_title, hud_text, ttl_sec=hud_ttl)
        elif mtype == "teach.state":
            self._apply_teach_state(msg)
        elif mtype == "audio.beat":
            if self.avatar is not None and hasattr(self.avatar, "set_audio_beat"):
                self.avatar.set_audio_beat(float(msg.get("level") or 0.0))
        elif mtype == "dictation.result":
            _dmsg = str(msg.get("message") or msg.get("error") or "").strip()
            if _dmsg:
                self._toast("Диктовка", _dmsg, 4000)
        elif mtype in ("companion_life.pulse", "companion_life.result"):
            ev = msg.get("event") if isinstance(msg.get("event"), dict) else None
            st = msg.get("status") if isinstance(msg.get("status"), dict) else None
            ms = msg.get("mood_state") if isinstance(msg.get("mood_state"), dict) else (st.get("mood_state") if st else None)
            if ms:
                self._apply_mood_state(ms)
            self._apply_proactive_event(ev, st)
            if ev:
                ttl = str(ev.get("title") or APP_NAME)
                txt = str(ev.get("text") or "")
                emo = str(ev.get("emotion") or "happy")
                sact = ev.get("suggested_action") if isinstance(ev.get("suggested_action"), dict) else None
                if self.avatar is not None:
                    try:
                        if hasattr(self.avatar, "set_proactive_hint"):
                            self.avatar.set_proactive_hint(ttl, txt, action=sact, emotion=emo, duration_s=18.0)
                        elif hasattr(self.avatar, "set_emotion"):
                            self.avatar.set_emotion(emo, 6.0)
                    except Exception:
                        pass
                self._show_banner(ttl, txt, 9000)
                if self.island is not None:
                    try:
                        if hasattr(self.island, "push_proactive"):
                            self.island.push_proactive(ev, ttl_sec=20.0)
                        elif hasattr(self.island, "show_notification"):
                            self.island.show_notification(ttl, txt)
                    except Exception:
                        pass

    def _apply_stats(self, msg: dict) -> None:
        self.val_dialogs.setText(str(msg.get("sessions", 0)))
        self.val_messages.setText(str(msg.get("messages", 0)))
        self.val_reminders.setText(str(msg.get("reminders_active", 0)))
        self.val_actions.setText(str(msg.get("actions_count", 0)))
        self.val_mem_d.setText(str(msg.get("sessions", 0)))
        self.val_mem_m.setText(str(msg.get("messages", 0)))
        if msg.get("mood_state"):
            self._apply_mood_state(msg.get("mood_state"))
        self._stats_cache = dict(msg)
        if msg.get("profile"):
            self._set_profile(msg.get("profile"), msg.get("profiles_known"),
                              msg.get("user_name") or "")
        sc = msg.get("screen") or {}
        self._ss_watching_v = bool(sc.get("watching"))
        self._ss_interval_v = int(sc.get("interval_sec", 20))
        self._screen_changes_hour = int(sc.get("changes_per_hour", 0))
        self._brain_v = str(msg.get("brain") or getattr(self, "_brain_v", "?"))
        self.val_screen.setText(str(sc.get("total_changes", 0)))
        self.val_memory.setText(str(msg.get("messages", 0)))
        self.mem_label.setText(f"сообщений · {self._screen_changes_hour} смен экрана за час")
        self._update_vision_label()
        self._update_know_chips()

    def _update_vision_label(self) -> None:
        if self._ss_watching_val:
            watching = (f"Зрение включено — взгляд каждые {self._ss_interval_val} с")
            self.vision_state.setText(watching)
            self.vision_toggle.setText("Выкл")
            self.vision_label.setText(
                f"вижу экран · взгляд каждые {self._ss_interval_val} с · изменений за час: {self._screen_changes_hour}")
        else:
            self.vision_state.setText("Зрение выключено")
            self.vision_toggle.setText("Вкл")
            self.vision_label.setText("зрение: выключено")
        self._update_know_chips()

    def _set_status(self, state: str, detail: str = "", tool_name: str = "") -> None:
        code = getattr(self, "_ui_lang", "ru")
        _st_keys = {
            "idle": "status.ready",
            "thinking": "status.thinking",
            "listening": "status.listening",
            "speaking": "status.speaking",
            "offline": "status.offline",
        }
        if state in _st_keys:
            label = i18nmod.tr(_st_keys[state], code)
        else:
            label = STATE_LABELS.get(state, state)
        self._last_status_state = state
        self.status_label.setText(label)
        busy = state in ("thinking", "acting", "streaming")
        if hasattr(self, "cancel_btn"):
            self.cancel_btn.setVisible(busy)
        if hasattr(self, "chat_typing_bar"):
            self.chat_typing_bar.setVisible(busy)
            if busy and hasattr(self, "chat_typing_lbl"):
                note_txt = f"✦ {label}" + (f" · {detail}" if detail else "")
                self.chat_typing_lbl.setText(note_txt[:110])
        if hasattr(self, "titlebar") and hasattr(self.titlebar, "status_pill"):
            _pill_style = {
                "idle": ("#6ee7b7", "rgba(52, 211, 153, 0.12)", "rgba(52, 211, 153, 0.34)"),
                "thinking": ("#c7d2fe", "rgba(129, 140, 248, 0.16)", "rgba(129, 140, 248, 0.42)"),
                "acting": ("#fde68a", "rgba(245, 158, 11, 0.16)", "rgba(245, 158, 11, 0.42)"),
                "listening": ("#6ee7b7", "rgba(16, 185, 129, 0.18)", "rgba(16, 185, 129, 0.45)"),
                "speaking": ("#a5f3fc", "rgba(6, 182, 212, 0.18)", "rgba(56, 189, 248, 0.45)"),
                "waiting_confirm": ("#fbcfe8", "rgba(244, 114, 182, 0.18)", "rgba(244, 114, 182, 0.45)"),
                "offline": ("#fca5a5", "rgba(239, 68, 68, 0.16)", "rgba(239, 68, 68, 0.40)"),
            }.get(state, ("#a5f3fc", "rgba(6, 182, 212, 0.14)", "rgba(56, 189, 248, 0.36)"))
            self.titlebar.status_pill.setText(f"● {label}" if state == "idle" else f"◌ {label}")
            self.titlebar.status_pill.setStyleSheet(
                f"background: {_pill_style[1]}; border: 1px solid {_pill_style[2]}; "
                f"border-radius: 12px; padding: 5px 12px; color: {_pill_style[0]}; "
                "font-size: 11px; font-weight: 700;"
            )
            if detail:
                self.titlebar.status_pill.setToolTip(f"{label} — {detail}")
        if state == "idle":
            self.rc_state.setText("● Ной в сети")
            self.rc_state.setStyleSheet("color:#34d399; font-weight:600;")
        else:
            self.rc_state.setText(f"● {label}")
            self.rc_state.setStyleSheet("color:#38bdf8; font-weight:600;")
        if detail:
            self.status_label.setToolTip(detail)
        if self.avatar:
            self.avatar.set_state(state)
        if self.island is not None:
            try:
                self.island.model.set_core_state(state, detail, tool_name=tool_name)
                self.island.refresh_display()
            except Exception:
                pass

    def _on_island_confirm_decision(self, req_id: str, approved: bool) -> None:
        if not hasattr(self, "_island_confirm_decisions"):
            self._island_confirm_decisions = {}
        self._island_confirm_decisions[str(req_id)] = bool(approved)
        self.bus.send({
            "type": "action.confirm_response",
            "id": req_id,
            "approved": bool(approved),
            "remember": False,
        })
        ab = getattr(self, "_active_confirm_box", None)
        if ab and ab[0] == str(req_id) and ab[1] is not None:
            try:
                ab[1].done(1 if approved else 0)
            except Exception:
                pass

    def _confirm_dialog(self, msg: dict) -> None:
        details = "\n".join(str(d) for d in msg.get("details", []))
        req_id = str(msg.get("id") or "")
        if self.avatar is not None and hasattr(self.avatar, "set_state"):
            self.avatar.set_state("waiting_confirm")
            if hasattr(self.avatar, "set_emotion"):
                self.avatar.set_emotion("curious", duration_s=8.0)
        box = QMessageBox(self)
        if hasattr(box, "setWindowModality") and hasattr(Qt, "WindowModal"):
            box.setWindowModality(Qt.WindowModal)
        box.setWindowTitle("Ной просит подтверждение")
        box.setIcon(QMessageBox.Question)
        box.setText(str(msg.get("title", "Разрешить действие?")))
        box.setInformativeText(details)
        cb_rem = QCheckBox("Запомнить мой выбор для этого действия")
        cb_rem.setVisible(bool(msg.get("allow_remember", True)))
        box.setCheckBox(cb_rem)
        yes = box.addButton("Разрешить", QMessageBox.YesRole)
        box.addButton("Запретить", QMessageBox.NoRole)
        self._active_confirm_box = (req_id, box)
        try:
            box.exec()
        finally:
            self._active_confirm_box = None
            if self.avatar is not None and hasattr(self.avatar, "set_state"):
                self.avatar.set_state("idle")
        decided = getattr(self, "_island_confirm_decisions", {})
        if req_id in decided:
            decided.pop(req_id, None)
            return
        self.bus.send({
            "type": "action.confirm_response",
            "id": msg.get("id"),
            "approved": box.clickedButton() is yes,
            "remember": cb_rem.isChecked(),
        })

    def _refresh_models(self) -> None:
        cur_txt = self.cb_model.currentText().strip() if hasattr(self, "cb_model") else ""
        self.cb_model.blockSignals(True)
        try:
            self.cb_model.clear()
            self.cb_model.addItem("auto")
            seen = {"auto"}
            # Локальные GGUF-модели из каталога / modelstore
            try:
                from noah import modelstore
                for st in modelstore.installed_models():
                    if st.model_id not in seen:
                        seen.add(st.model_id)
                        self.cb_model.addItem(st.model_id)
                if "bonsai-2.5-27b-q2" not in seen:
                    seen.add("bonsai-2.5-27b-q2")
                    self.cb_model.addItem("bonsai-2.5-27b-q2")
            except Exception:
                pass
            base = self.ed_base_url.text().rstrip("/")
            try:
                r = requests.get(f"{base}/api/tags", timeout=3)
                for m in r.json().get("models", []):
                    name = str(m.get("name", "")).strip()
                    if name and name not in seen:
                        seen.add(name)
                        self.cb_model.addItem(name)
            except Exception:
                pass
            try:
                r2 = requests.get(f"{base}/v1/models", timeout=3)
                for m in r2.json().get("data", []):
                    name = str(m.get("id", "")).strip()
                    if name and name not in seen:
                        seen.add(name)
                        self.cb_model.addItem(name)
            except Exception:
                pass
            if cur_txt:
                idx = self.cb_model.findText(cur_txt)
                if idx >= 0:
                    self.cb_model.setCurrentIndex(idx)
                else:
                    self.cb_model.setEditText(cur_txt)
            if hasattr(self, "chat_model_cb"):
                self.chat_model_cb.blockSignals(True)
                try:
                    chat_cur = self.chat_model_cb.currentText().strip()
                    self.chat_model_cb.clear()
                    for i in range(self.cb_model.count()):
                        it_m = self.cb_model.itemText(i).strip()
                        if it_m and self.chat_model_cb.findText(it_m) < 0:
                            self.chat_model_cb.addItem(it_m)
                    pick_m = chat_cur or cur_txt
                    if pick_m and self.chat_model_cb.findText(pick_m) >= 0:
                        self.chat_model_cb.setCurrentText(pick_m)
                    elif self.chat_model_cb.count() > 0:
                        self.chat_model_cb.setCurrentIndex(0)
                finally:
                    self.chat_model_cb.blockSignals(False)
        finally:
            self.cb_model.blockSignals(False)

    @staticmethod
    def _autostrip(edit: QLineEdit) -> None:
        """Убирает пробелы в начале/конце ключа сразу после правки —
        случайный хвостовой пробел больше не ломает проверку."""
        edit.editingFinished.connect(lambda: edit.setText(edit.text().strip()))

    def _sync_model_default(self, provider: str, model_edit: QLineEdit) -> None:
        """При смене провайдера подставляет его модель по умолчанию — но только
        если поле пустое или в нём модель другого пресета (ничего не затирает)."""
        try:
            from noah.brains.openai_cloud import PRESETS
            known = {str(p.get("default_model", "")) for p in PRESETS.values()} | {"bonsai-2.5-27b-q2"}
            cur = model_edit.text().strip()
            if str(provider) == "llamacpp":
                if not cur or cur in known:
                    model_edit.setText("bonsai-2.5-27b-q2")
                return
            preset = PRESETS.get(str(provider))
            if not preset:
                return
            if not cur or cur in known:
                model_edit.setText(str(preset["default_model"]))
        except Exception:
            pass

    def _mk_test_btn(self, tag: str, provider_w: QComboBox, key_w: QLineEdit,
                     model_w: QLineEdit, base_w: QLineEdit | None = None) -> QPushButton:
        """Кнопка «Проверить» — тестирует текущие значения полей (до сохранения)."""
        btn = QPushButton("Проверить")
        btn.setObjectName("ghost")
        btn.setToolTip("Короткий запрос к API: живой ли ключ. Ной сам опознаёт платформу "
                       "по виду ключа и сам подбирает модель, если сервер её не знает")
        if not hasattr(self, "_test_fix_targets"):
            self._test_fix_targets: dict[str, tuple] = {}
        self._test_fix_targets[tag] = (provider_w, model_w)

        def go() -> None:
            base = base_w.text() if base_w is not None else \
                str(self.cfg["brains"]["cloud"].get("base_url", ""))
            self._run_key_test(tag, provider_w.currentText(), key_w.text(),
                               model_w.text(), base, btn)

        btn.clicked.connect(go)
        self._test_btns[tag] = btn
        return btn

    def _mk_pick_btn(self, tag: str, provider_w: QComboBox, key_w: QLineEdit,
                     model_w: QLineEdit, base_w: QLineEdit | None = None) -> QPushButton:
        """Кнопка «Подобрать модель» — спрашивает у API список моделей (GET /models)
        и подставляет бесплатную (flash / :free / llama)."""
        btn = QPushButton("Подобрать")
        btn.setObjectName("ghost")
        btn.setToolTip("Спросить у API список моделей и подставить бесплатную "
                       "(flash / :free / llama) — имя модели выбирать на сайте не нужно")

        def go() -> None:
            base = base_w.text() if base_w is not None else \
                str(self.cfg["brains"]["cloud"].get("base_url", ""))
            btn.setEnabled(False)
            btn.setText("ищу…")
            worker = _ModelPickWorker(tag, provider_w.currentText(),
                                      key_w.text().strip(), base)
            self._test_workers.append(worker)
            worker.done.connect(
                lambda rep, mw=model_w, b=btn: self._pick_done(rep, mw, b))
            threading.Thread(target=worker.run, daemon=True).start()

        btn.clicked.connect(go)
        return btn

    def _pick_done(self, report: str, model_w: QLineEdit, btn: QPushButton) -> None:
        btn.setEnabled(True)
        btn.setText("Подобрать")
        kind, model, info = (report.split("|", 2) + [""] * 2)[:3]
        if model:
            model_w.setText(model)
        if kind == "ok":
            QMessageBox.information(
                self, "Подбор модели",
                f"Подобрал бесплатную модель: {model}\n({info})\n\n"
                "Настройки сохраняются автоматически.")
        else:
            QMessageBox.warning(
                self, "Подбор модели",
                f"Подставил бесплатную из встроенного списка: {model}\n"
                f"({info})\n\nНастройки сохраняются автоматически.")

    def _run_key_test(self, tag: str, provider: str, api_key: str,
                      model: str, base_url: str, btn: QPushButton) -> None:
        btn.setEnabled(False)
        btn.setText("идёт…")
        worker = _KeyTestWorker(tag, provider, api_key, model, base_url)
        self._test_workers.append(worker)          # держим ссылку — не даст собрать GC
        worker.done.connect(lambda t, report, b=btn: self._test_done(t, report, b))
        threading.Thread(target=worker.run, daemon=True).start()

    def _test_done(self, tag: str, report: str, btn: QPushButton) -> None:
        btn.setEnabled(True)
        btn.setText("Проверить")
        parts = report.split("|", 2)
        kind = parts[0] if parts else "err"
        msg = parts[1] if len(parts) > 1 else ""
        fix_s = parts[2] if len(parts) > 2 else "{}"
        fixed = ""
        try:
            fix = json.loads(fix_s) if fix_s else {}
        except Exception:
            fix = {}
        if isinstance(fix, dict) and fix.get("provider"):
            targets = (self._test_fix_targets.get(tag)
                       if hasattr(self, "_test_fix_targets") else None)
            if targets:
                provider_w, model_w = targets
                provider_w.setCurrentText(str(fix["provider"]))
                if fix.get("model"):
                    model_w.setText(str(fix["model"]))
                fixed = ("\n\nПоля «Провайдер» и «Модель» обновлены автоматически — "
                         "настройки сохранятся и применятся автоматически.")
        if kind == "ok":
            QMessageBox.information(self, "Проверка ключа", msg + fixed)
        else:
            QMessageBox.warning(self, "Проверка ключа", msg + fixed)

    def _host_add_clicked(self) -> None:
        host = (self.ed_host_add.text() or "").strip()
        if not host:
            return
        who = str(((self.cfg.get("profiles", {}) or {})
                   .get("data", {}) or {})
                  .get(str((self.cfg.get("profiles", {}) or {})
                           .get("active", "default")), {})
                  .get("user_name", "")) or ""
        self.bus.send({"type": "supervisor.host_add", "host": host, "who": who})

    def _relay_reconnect_clicked(self) -> None:
        raw_url = (self.ed_relay_url.text() or "").strip() if hasattr(self, "ed_relay_url") else ""
        if raw_url:
            try:
                from noah.remote.relay_client import extract_relay_host
                host = extract_relay_host(raw_url)
                if host:
                    self.bus.send({"type": "supervisor.host_add", "host": host, "who": "owner_relay"})
            except Exception:
                pass
        self._save_settings(silent=True)
        self.bus.send({"type": "relay.reconnect"})

    def _open_mobile_remote_clicked(self) -> None:
        """Открыть локальный адрес мобильного пульта в браузере и скопировать noah://connect."""
        self._copy_mobile_pairing_clicked()
        try:
            from noah.remote import DEFAULT_PORT, lan_ip_candidates
            rport = int(((self.cfg.get("remote") or {}).get("port")) or DEFAULT_PORT)
            lan_ip = lan_ip_candidates()[0]
            url = f"http://{lan_ip}:{rport}/"
            if hasattr(self, "lbl_mobile_lan"):
                self.lbl_mobile_lan.setText(
                    f"Мобильный пульт: {url} (ссылка noah://connect скопирована в буфер обмена)"
                )
            QDesktopServices.openUrl(QUrl(url))
        except Exception as exc:
            self._toast(APP_NAME, f"Не удалось открыть пульт: {exc}", 5000)

    def _copy_mobile_pairing_clicked(self) -> None:
        self._save_settings(silent=True)
        try:
            from noah.remote import DEFAULT_PORT, build_mobile_connect_uri, lan_ip_candidates
            rport = int(((self.cfg.get("remote") or {}).get("port")) or DEFAULT_PORT)
            uri = build_mobile_connect_uri(
                port=rport,
                relay_url=(self.ed_relay_url.text() or "").strip() if hasattr(self, "ed_relay_url") else "",
                relay_key=(self.ed_relay_client_key.text() or "").strip() if hasattr(self, "ed_relay_client_key") else "",
                node_id=(self.ed_relay_node.text() or "").strip() if hasattr(self, "ed_relay_node") else "default",
            )
            cb = QApplication.clipboard()
            if cb is not None:
                cb.setText(uri)
            lan_ip = lan_ip_candidates()[0]
            if hasattr(self, "lbl_relay_status"):
                self.lbl_relay_status.setText(
                    f"Ссылка noah://connect скопирована в буфер (LAN: {lan_ip}:{rport}). "
                    "В приложении NoahMobile нажмите «Вставить конфиг с ПК»."
                )
        except Exception as exc:
            if hasattr(self, "lbl_relay_status"):
                self.lbl_relay_status.setText(f"Не удалось собрать конфиг для телефона: {exc}")

    def _host_remove_clicked(self) -> None:
        host = (self.ed_host_remove.text() or "").strip()
        if not host:
            return
        who = str(((self.cfg.get("profiles", {}) or {})
                   .get("data", {}) or {})
                  .get(str((self.cfg.get("profiles", {}) or {})
                           .get("active", "default")), {})
                  .get("user_name", "")) or ""
        self.bus.send({"type": "supervisor.host_remove", "host": host, "who": who})

    def _filter_hosts_view(self, query: str = "") -> None:
        if not hasattr(self, "ed_hosts"):
            return
        try:
            _hosts = supervisor_mod.get_allowed_hosts()
            q = (query or "").strip().lower()
            if q:
                _hosts = [(h, w) for h, w in _hosts if q in str(h).lower() or q in str(w).lower()]
            self.ed_hosts.setPlainText(
                "\n".join(f"{h} — {w}" if w else str(h) for h, w in _hosts)
            )
        except Exception:
            pass

    def _refresh_hosts_ui(self) -> None:
        try:
            _hosts = supervisor_mod.get_allowed_hosts()
            _wl = supervisor_mod.verify_whitelist_integrity()
            _auto_on = supervisor_mod.is_auto_adapt_enabled()
            _safe_all = supervisor_mod.is_allow_all_safe_sites()
            _locked = supervisor_mod.is_whitelist_locked()
            _q = (self.ed_host_filter.text() if hasattr(self, "ed_host_filter") else "")
            self._filter_hosts_view(_q)
            if hasattr(self, "lbl_hosts_hint"):
                self.lbl_hosts_hint.setText(
                    f"Адреса, куда Ной может иметь дело: {_wl.get('base_count', 0)} базовых + "
                    f"{_wl.get('auto_count', 0)} автоадаптировано + {_wl.get('extra_count', 0)} добавлено. "
                    "Любое изменение логируется в data/supervisor.db и journal.log."
                )
            if hasattr(self, "lbl_guard_summary"):
                self.lbl_guard_summary.setText(
                    f"🛡 {'Строгий режим' if _locked else 'Активен'} · "
                    f"{len(_hosts)} доменов · автоадаптация {'ВКЛ' if _auto_on else 'ВЫКЛ'} · "
                    f"безопасные сайты {'ВКЛ' if _safe_all else 'по списку'}"
                )
            if hasattr(self, "lbl_sec_guard_status"):
                self.lbl_sec_guard_status.setText(
                    f"Режим: {'ЗАБЛОКИРОВАН (строгий)' if _locked else 'Активен'} | "
                    f"Автоадаптация: {'ВКЛ' if _auto_on else 'ВЫКЛ'} | "
                    f"Все безопасные сайты: {'ВКЛ' if _safe_all else 'ВЫКЛ'} | "
                    f"Доменов всего: {len(_hosts)} (база: {_wl.get('base_count', 0)}, "
                    f"авто: {_wl.get('auto_count', 0)}, свои: {_wl.get('extra_count', 0)})"
                )
            for _cb in (getattr(self, "cb_auto_adapt", None), getattr(self, "cb_sec_auto_adapt", None)):
                if _cb is not None:
                    _cb.blockSignals(True)
                    _cb.setChecked(_auto_on)
                    _cb.blockSignals(False)
            for _cb2 in (getattr(self, "cb_allow_safe_sites", None), getattr(self, "cb_sec_allow_safe_sites", None)):
                if _cb2 is not None:
                    _cb2.blockSignals(True)
                    _cb2.setChecked(_safe_all)
                    _cb2.blockSignals(False)
            if hasattr(self, "titlebar") and hasattr(self.titlebar, "guard_btn"):
                lang = getattr(self, "_ui_lang", "ru")
                self.titlebar.guard_btn.setText(i18nmod.tr("guard.chip", lang, n=len(_hosts)))
                self.titlebar.guard_btn.setObjectName("guardBadgeWarn" if _locked else "guardBadge")
                self.titlebar.guard_btn.style().unpolish(self.titlebar.guard_btn)
                self.titlebar.guard_btn.style().polish(self.titlebar.guard_btn)
        except Exception:
            pass

    def _adapt_hosts_clicked(self) -> None:
        try:
            rep = supervisor_mod.adapt_whitelist_from_config(cfgmod.load(), who="panel_adapt")
            self._refresh_hosts_ui()
            summary = str(rep.get("summary") or "Адаптация завершена.")
            if hasattr(self, "security_out"):
                lines = [summary]
                for it in rep.get("added") or []:
                    lines.append(f"  + {it.get('host')} ({it.get('reason')}, доверие {it.get('score')}/100)")
                for it in rep.get("rejected") or []:
                    lines.append(f"  ✖ {it.get('host')} — отклонено ({it.get('reason')})")
                self.security_out.setPlainText("\n".join(lines))
            self._toast(APP_NAME, summary, 5000)
        except Exception as exc:
            self._toast(APP_NAME, f"Ошибка автоадаптации: {exc}", 5000)

    def _sec_auto_adapt_toggled(self, checked: bool) -> None:
        try:
            r = supervisor_mod.set_auto_adapt_enabled(bool(checked), who="security_panel")
            if r.get("ok") and checked:
                supervisor_mod.adapt_whitelist_from_config(cfgmod.load(), who="security_panel")
            self._refresh_hosts_ui()
            self.bus.send({"type": "supervisor.set_auto_adapt", "enabled": bool(checked), "who": "security_panel"})
        except Exception as exc:
            self._toast(APP_NAME, f"Не удалось изменить автоадаптацию: {exc}", 4000)

    def _sec_allow_safe_toggled(self, checked: bool) -> None:
        try:
            supervisor_mod.set_allow_all_safe_sites(bool(checked), who="security_panel")
            self._refresh_hosts_ui()
            self.bus.send({"type": "supervisor.set_allow_all_safe", "enabled": bool(checked), "who": "security_panel"})
        except Exception as exc:
            self._toast(APP_NAME, f"Не удалось изменить режим безопасных сайтов: {exc}", 4000)

    def _show_external_links_clicked(self) -> None:
        try:
            from noah.ext_links import get_project_external_links as _get_ext_links
            ext = _get_ext_links()
            lines = [
                f"Проверенные источники моделей и 3D-ассетов (всего: {ext['total']}, "
                f"все в белом списке: {'ДА' if ext['all_whitelisted'] else 'ЕСТЬ БЛОКИРОВКИ'}):",
                "",
                "── HuggingFace (LLM, Vision, речь и зеркала) ──",
            ]
            for it in ext.get("huggingface") or []:
                lines.append(f"  • {it['title']}: {it['url']}")
            lines.append("")
            lines.append("── GitHub (движки, код проекта и 3D-коллекции) ──")
            for it in ext.get("github") or []:
                lines.append(f"  • {it['title']}: {it['url']}")
            lines.append("")
            lines.append("── 3D-модели и Web3D-каталоги (аватары и сцены) ──")
            for it in ext.get("models_3d") or []:
                lines.append(f"  • {it['title']} — {it['url']} ({it.get('where', '')})")
            if hasattr(self, "security_out"):
                self.security_out.setPlainText("\n".join(lines))
            self.bus.send({"type": "security.action", "action": "external_links"})
        except Exception as exc:
            self._toast(APP_NAME, f"Не удалось собрать ссылки проекта: {exc}", 4000)

    def _sec_assess_host_clicked(self) -> None:
        target = (self.ed_sec_host.text() or "").strip() if hasattr(self, "ed_sec_host") else ""
        if not target:
            if hasattr(self, "security_out"):
                self.security_out.setPlainText("Введите домен или URL для оценки безопасности Надзирателем.")
            return
        try:
            v = supervisor_mod.assess_host_safety(target)
            already = supervisor_mod.is_host_allowed(v.get("host") or target)
            _is_ok = bool(v.get("allowed", v.get("safe")))
            lines = [
                f"Проверка домена: {v.get('host') or target}",
                f"Статус в whitelist: {'УЖЕ РАЗРЕШЁН' if already else 'НЕ В СПИСКЕ'}",
                f"Вердикт Надзирателя: {'✅ БЕЗОПАСЕН' if _is_ok else '⛔ ЗАБЛОКИРОВАН'} (доверие: {v.get('score', 0)}/100)",
                f"Причина: {v.get('reason', '—')}",
            ]
            if v.get("warnings"):
                lines.append("Предупреждения: " + "; ".join(str(x) for x in v.get("warnings")))
            if hasattr(self, "security_out"):
                self.security_out.setPlainText("\n".join(lines))
        except Exception as exc:
            if hasattr(self, "security_out"):
                self.security_out.setPlainText(f"Ошибка проверки домена: {exc}")

    def _sec_add_host_clicked(self) -> None:
        target = (self.ed_sec_host.text() or "").strip() if hasattr(self, "ed_sec_host") else ""
        if not target:
            return
        try:
            v = supervisor_mod.assess_host_safety(target)
            clean = str(v.get("host") or target)
            if not v.get("allowed", v.get("safe")):
                if hasattr(self, "security_out"):
                    self.security_out.setPlainText(
                        f"Отказ: домен «{clean}» отклонён Надзирателем ({v.get('reason')})."
                    )
                self._toast(APP_NAME, f"Небезопасный домен отклонён: {v.get('reason')}", 5000)
                return
            self.bus.send({"type": "supervisor.host_add", "host": clean, "who": "security_panel"})
            self.ed_sec_host.clear()
        except Exception as exc:
            self._toast(APP_NAME, f"Ошибка добавления домена: {exc}", 5000)

    def _show_whitelist_blocks(self) -> None:
        try:
            blocks = supervisor_mod.get_recent_whitelist_blocks(25)
            if not blocks:
                txt = "Заблокированных обращений по белому списку за эту сессию не зафиксировано."
            else:
                lines = [f"Недавние блокировки по белому списку ({len(blocks)}):"]
                for b in blocks:
                    lines.append(
                        f"• [{b.get('channel') or 'сеть'}] {b.get('service') or b.get('host') or b.get('url')} — "
                        f"{b.get('reason') or 'не внесён в белые списки'}"
                    )
                txt = "\n".join(lines)
            if hasattr(self, "security_out"):
                self.security_out.setPlainText(txt)
        except Exception as exc:
            if hasattr(self, "security_out"):
                self.security_out.setPlainText(f"Ошибка чтения журнала блокировок: {exc}")

    def _security_check_url_clicked(self) -> None:
        val = (self.ed_sec_check.text() or "").strip() if hasattr(self, "ed_sec_check") else ""
        if not val:
            if hasattr(self, "lbl_sec_check"):
                self.lbl_sec_check.setText("Введите URL для быстрой проверки (без сетевого запроса).")
            return
        try:
            from noah.actions.security_audit import check_url
            out = check_url(val, online=False)
        except Exception as exc:
            out = f"Ошибка проверки URL: {exc}"
        if hasattr(self, "lbl_sec_check"):
            self.lbl_sec_check.setText(out)

    def _security_reverse_audit_clicked(self) -> None:
        val = (self.ed_sec_check.text() or "").strip() if hasattr(self, "ed_sec_check") else ""
        if not val:
            if hasattr(self, "lbl_sec_check"):
                self.lbl_sec_check.setText("Укажите путь к файлу для статического реверс-аудита.")
            return
        try:
            from noah.actions.security_audit import reverse_audit
            out = reverse_audit(val)
        except Exception as exc:
            out = f"Ошибка реверс-аудита: {exc}"
        if hasattr(self, "lbl_sec_check"):
            self.lbl_sec_check.setText(out)

    def _fit_active_settings_tab(self, *_args) -> None:
        tabs = getattr(self, "_settings_tabs", None)
        if tabs is None:
            return
        cur = tabs.currentWidget()
        if isinstance(cur, _AdaptiveScrollArea):
            QTimer.singleShot(0, cur._fit_content_width)

    def _toggle_settings_simple(self, checked: bool) -> None:
        """v0.35.0 (чекап): простой режим — только основное."""
        for _w in getattr(self, "_settings_extra", []):
            _w.setVisible(not bool(checked))
        self._fit_active_settings_tab()

    def _save_settings(self, silent: bool = False) -> None:
        # ФИКС v0.9.18: сохраняем В СВЕЖИЙ конфиг с диска — устаревшая копия
        # self.cfg затирала флаг wizard_done и прочие записи ядра (тот же
        # класс ошибки, что и в _remember_geometry)
        import copy as _copy
        cfg = cfgmod.load()
        prev_cfg = _copy.deepcopy(cfg)
        self.cfg = cfg
        # Фаза 5: имя и город хранятся в данных АКТИВНОГО профиля
        _prof = cfg.setdefault("profiles", {})
        _active = str(_prof.get("active") or "default")
        _entry = _prof.setdefault("data", {}).setdefault(_active, {})
        _entry["user_name"] = self.ed_user_name.text().strip()
        cfg["user_name"] = self.ed_user_name.text().strip()   # совместимость со старыми версиями
        _prof["ask_on_start"] = self.cb_ask_profile.isChecked()
        _prof["wizard_on_start"] = self.cb_wizard.isChecked()
        cfg["brains"]["local"]["provider"] = self.cmb_local_provider.currentText().strip() or "ollama"
        cfg["brains"]["local"]["flavor"] = self.cmb_local_flavor.currentText().strip() or "auto"
        try:
            cfg["brains"]["vram_cap_gb"] = max(2.0, min(64.0, float(self.ed_vram_cap.text().replace(",", "."))))
        except ValueError:
            pass
        try:
            _sp = int(self.ed_selfdev_port.text())
            if 1024 <= _sp <= 65535:
                cfg["brains"]["local"]["selfdev_port"] = _sp
        except ValueError:
            pass
        cfg["brains"]["local"]["base_url"] = self.ed_base_url.text().strip() or "http://localhost:11434"
        model = self.cb_model.currentText().strip() or "auto"
        cfg["brains"]["local"]["preferred_model"] = model
        # v0.35.0 (чекап): llamacpp-провайдер (авто-модель без Ollama)
        # читает local.model — сохраняем оба ключа
        cfg["brains"]["local"]["model"] = model
        try:
            cfg["brains"]["local"]["num_ctx"] = int(self.ed_num_ctx.text())
        except ValueError:
            pass
        try:
            np_ = int(self.ed_num_predict.text())
            cfg["brains"]["local"]["num_predict"] = np_ if np_ > 0 else 3072
        except ValueError:
            pass
        if hasattr(self, "cmb_setup_profile"):
            cfg["brains"]["setup_profile"] = str(self.cmb_setup_profile.currentData() or "recommended")
        if hasattr(self, "ed_models_dir"):
            cfg["brains"]["models_dir"] = self.ed_models_dir.text().strip()
        cfg["brains"]["local"]["num_gpu"] = self._selected_num_gpu()
        cfg["brains"]["local"]["fast"] = self.cb_fast.isChecked()
        cfg["brains"]["cloud"]["enabled"] = self.cb_cloud_on.isChecked()
        cfg["brains"]["cloud"]["provider"] = self.cmb_provider.currentText()
        cfg["brains"]["cloud"]["api_key"] = self.ed_api_key.text().strip()
        cfg["brains"]["cloud"]["model"] = self.ed_cloud_model.text().strip()
        cfg["brains"]["route_mode"] = self.cmb_route.currentText()
        _hx = cfg.setdefault("helix", {})
        if hasattr(self, "cmb_helix_guardrails"):
            _gval = str(self.cmb_helix_guardrails.currentData() or "standard")
            _hx["guardrails_mode"] = _gval
            _hx["block_jailbreaks"] = (_gval != "off")
        if hasattr(self, "cmb_helix_switchyard"):
            _sval = str(self.cmb_helix_switchyard.currentData() or "off")
            _sw = _hx.setdefault("switchyard", {})
            if _sval == "off":
                _sw["enabled"] = False
            else:
                _sw["enabled"] = True
                _sw["strategy"] = _sval
        cfg["brains"]["specialists"] = {
            role: {
                "enabled": w["enabled"].isChecked(),
                "provider": w["provider"].currentText(),
                "api_key": w["key"].text().strip(),
                "model": w["model"].text().strip(),
                "base_url": w["base_url"].text().strip(),
            }
            for role, w in self._spec_widgets.items()
        }
        _mind = cfg.setdefault("mind", {})
        _mind["selfdev_mode"] = str(self.cmb_selfdev_mode.currentData() or "background_first")
        try:
            _mind["idle_wait_sec"] = max(15, int(self.ed_selfdev_idle.text()))
        except ValueError:
            pass
        _usage = _mind.setdefault("usage_patterns", {})
        if not isinstance(_usage, dict):
            _usage = {}
            _mind["usage_patterns"] = _usage
        _usage.update({
            "enabled": self.cb_usage_enabled.isChecked(),
            "paused": self.cb_usage_paused.isChecked(),
            "monitor_os_apps": self.cb_usage_monitor_apps.isChecked(),
            "idle_after_seconds": self.sp_usage_idle.value(),
            "retention_days": self.sp_usage_retention.value(),
        })
        try:
            from noah.selfdev_protocol import normalise_app_exclusions
            _usage["excluded_apps"] = list(normalise_app_exclusions(
                self.ed_usage_excluded_apps.text().split(",")
            ))
        except Exception:
            _usage["excluded_apps"] = []
        _em = cfg.setdefault("email", {})
        _em["enabled"] = self.cb_email_on.isChecked()
        _em["preset"] = self.cmb_email_preset.currentText().strip() or "yandex"
        _em["address"] = self.ed_email_addr.text().strip()
        _em["password"] = self.ed_email_pass.text()
        _em["imap_host"] = self.ed_email_imap.text().strip() or "imap.yandex.ru"
        _em["smtp_host"] = self.ed_email_smtp.text().strip() or "smtp.yandex.ru"
        if hasattr(self, "_email_accounts_data"):
            cur_idx = (
                self.cmb_email_accounts.currentData()
                if hasattr(self, "cmb_email_accounts") else None
            )
            cur_entry = {
                "id": _em["address"] or _em["preset"],
                "preset": _em["preset"],
                "address": _em["address"],
                "password": _em["password"],
                "imap_host": _em["imap_host"],
                "imap_port": 993,
                "smtp_host": _em["smtp_host"],
                "smtp_port": 465,
                "use_ssl": True,
            }
            if isinstance(cur_idx, int) and 0 <= cur_idx < len(self._email_accounts_data):
                self._email_accounts_data[cur_idx] = cur_entry
            elif _em["address"] or _em["password"]:
                matched = next((i for i, a in enumerate(self._email_accounts_data)
                                if str(a.get("address") or "").lower() == _em["address"].lower()), None)
                if matched is not None:
                    self._email_accounts_data[matched] = cur_entry
                else:
                    self._email_accounts_data.append(cur_entry)
            _em["accounts"] = [dict(a) for a in self._email_accounts_data if a.get("address") or a.get("password")]
            _em["active_account"] = _em["address"]
            if hasattr(self, "cmb_email_accounts") and isinstance(cur_idx, int) and 0 <= cur_idx < len(self._email_accounts_data):
                self.cmb_email_accounts.setItemText(cur_idx, f"[{_em['preset']}] {_em['address'] or '(новый ящик)'}")
        _sec = cfg.setdefault("security", {})
        _vt = _sec.setdefault("virustotal", {})
        _vt["api_key"] = self.ed_vt_key.text().strip()
        if hasattr(self, "cb_auto_adapt"):
            _aa_val = bool(self.cb_auto_adapt.isChecked())
            _prev_aa = bool(_sec.get("auto_adapt_whitelist", True))
            _sec["auto_adapt_whitelist"] = _aa_val
            if _aa_val != _prev_aa:
                try:
                    supervisor_mod.set_auto_adapt_enabled(_aa_val, who="settings_save")
                except Exception:
                    pass
        if hasattr(self, "cb_allow_safe_sites"):
            _as_val = bool(self.cb_allow_safe_sites.isChecked())
            _prev_as = bool(_sec.get("allow_all_safe_sites", False))
            _sec["allow_all_safe_sites"] = _as_val
            if _as_val != _prev_as:
                try:
                    supervisor_mod.set_allow_all_safe_sites(_as_val, who="settings_save")
                except Exception:
                    pass
        try:
            supervisor_mod.adapt_whitelist_from_config(cfg, who="settings_save")
            self._refresh_hosts_ui()
        except Exception:
            pass
        cfg["actions"]["confirm_all"] = self.cb_confirm_all.isChecked()
        cfg["privacy"]["block_cloud_on_card_numbers"] = self.cb_privacy.isChecked()
        try:
            interval = max(5, int(self.ed_ss_interval.text()))
        except ValueError:
            interval = 20
        _ss = cfg.setdefault("screensense", {})
        if not isinstance(_ss, dict):
            _ss = {}
            cfg["screensense"] = _ss
        _ss.update({
            "enabled": self.cb_ss_on.isChecked(),
            "watch_interval_sec": interval,
            "vision_enabled": self.cb_vision_on.isChecked(),
            "vision_model": self.cb_vision_model.currentText().strip() or "auto",
        })
        cfg["ui"]["show_avatar"] = self.cb_avatar.isChecked()
        cfg["ui"]["avatar_pin_pos"] = self.cb_avatar_pin.isChecked()
        _sel_avatar = str(self.cmb_avatar_style.currentData() or "android")
        cfg["ui"]["avatar_style"] = _sel_avatar
        if hasattr(self, "cmb_avatar_renderer"):
            cfg["ui"]["avatar_renderer"] = str(self.cmb_avatar_renderer.currentData() or "auto")
        if hasattr(self, "avp_size_slider"):
            cfg["ui"]["avatar_size"] = int(self.avp_size_slider.value())
        if hasattr(self, "avp_cam_cmb"):
            cfg["ui"]["avatar_camera"] = str(self.avp_cam_cmb.currentData() or "portrait")
        _sel_lang = i18nmod.normalize_lang(
            str(self.cmb_ui_lang.currentData() or "ru")
            if hasattr(self, "cmb_ui_lang") else "ru"
        )
        cfg["ui"]["language"] = _sel_lang
        _entry["avatar_style"] = _sel_avatar
        _entry["language"] = _sel_lang
        cfg["ui"]["close_to_tray"] = self.cb_tray.isChecked()
        if hasattr(self, "cb_island"):
            cfg["ui"]["island_enabled"] = self.cb_island.isChecked()
        if hasattr(self, "cb_island_minimal"):
            cfg["ui"]["island_minimal"] = self.cb_island_minimal.isChecked()
        if hasattr(self, "cb_island_pet"):
            cfg["ui"]["island_pet"] = self.cb_island_pet.isChecked()
            if self.island is not None:
                self.island.model.set_pet_enabled(bool(cfg["ui"]["island_pet"]))
                self.island.refresh_display()
        if hasattr(self, "cb_island_fs_hide"):
            cfg["ui"]["island_auto_hide_fs"] = self.cb_island_fs_hide.isChecked()
        if hasattr(self, "cmb_island_screen"):
            cfg["ui"]["island_screen_mode"] = str(self.cmb_island_screen.currentData() or "primary")
        if hasattr(self, "cb_weather_auto"):
            cfg["ui"]["home_weather_auto"] = self.cb_weather_auto.isChecked()
        if hasattr(self, "cb_companion_life"):
            cfg.setdefault("companion_life", {})["enabled"] = self.cb_companion_life.isChecked()
        if hasattr(self, "cb_proactive_followups"):
            cfg.setdefault("companion_life", {})["proactive_chat_followups"] = self.cb_proactive_followups.isChecked()
        if hasattr(self, "cb_proactive_avatar"):
            _pa = self.cb_proactive_avatar.isChecked()
            cfg.setdefault("companion_life", {})["proactive_avatar_initiative"] = _pa
            if self.avatar is not None and hasattr(self.avatar, "set_proactive_initiative"):
                self.avatar.set_proactive_initiative(_pa)
        cfg["ui"]["cursor_glow"] = self.cb_glow.isChecked()
        cfg["ui"]["notify_bubble"] = self.cb_bubble.isChecked()
        # v0.9.4: голос — рот и уши (применяем сразу, без перезапуска)
        cfg["ui"]["voice_reminders"] = self.cb_voice_rem.isChecked()
        cfg["ui"]["voice_input"] = self.cb_voice_in.isChecked()
        # v0.30.5: полный набор настроек голоса и ушей
        _v = cfg.setdefault("voice", {})
        # v0.36.4: движок один — всегда bluetts (в config.json больше не
        # остаётся «kokoro», даже если он был сохранён раньше)
        _v["tts_engine"] = "bluetts"
        _v["wake_enabled"] = self.cb_wake.isChecked()
        _v["wake_word"] = self.ed_wake_word.text().strip() or "ной"
        try:
            _v["silence_finish_s"] = max(0.5, float(self.ed_silence.text()))
        except ValueError:
            pass
        try:
            _v["followup_s"] = max(0.0, min(60.0, float(self.ed_followup.text())))
        except ValueError:
            pass
        _v["stt_model"] = self.cmb_stt_model.currentText().strip() or "auto"
        _v["stt_device"] = str(self.cmb_stt_device.currentData() or "auto")
        _v["tts_device"] = str(self.cmb_tts_device.currentData() or "auto")
        _v["stt_gigaam"] = self.cb_stt_gigaam.isChecked()
        _v["language"] = _sel_lang
        if hasattr(self, "cb_speaches_on"):
            _sp_prev = _v.get("speaches") if isinstance(_v.get("speaches"), dict) else {}
            _v["speaches"] = {
                "enabled": self.cb_speaches_on.isChecked(),
                "base_url": self.ed_speaches_url.text().strip() or "http://127.0.0.1:8000",
                "api_key": str(_sp_prev.get("api_key") or ""),
                "tts_model": self.ed_speaches_model.text().strip() or "speaches-ai/Kokoro-82M-v1.0-ONNX",
                "tts_voice": self.ed_speaches_voice.text().strip() or "af_heart",
                "stt_model": str(_sp_prev.get("stt_model") or "Systran/faster-whisper-small"),
                "use_for_stt": bool(_sp_prev.get("use_for_stt", False)),
            }
        try:
            _v["app_volume"] = max(0.0, min(1.0, float(self.ed_app_vol.text())))
        except ValueError:
            pass
        try:
            _v["volume"] = max(0.0, min(1.0, float(self.ed_voice_vol.text())))
        except ValueError:
            pass
        try:
            _v["voice_speed"] = max(0.7, min(1.4, float(self.ed_voice_speed.text())))
        except ValueError:
            pass
        # Применяем громкость сразу
        if self.speaker is not None:
            try:
                self.speaker.volume = float(_v.get("volume", 1.0))
                self.speaker.app_volume = float(_v.get("app_volume", 1.0))
            except Exception:
                pass
        # Применяем движок речи и выбранные устройства (GPU/CPU) сразу
        _mouth_reloaded = False
        try:
            if ve.ENGINE.ears is not None or ve.ENGINE.mouth is not None:
                _reconf = ve.ENGINE.reconfigure(cfg)
                _mouth_reloaded = bool(_reconf.get("mouth_changed"))
        except Exception:
            try:
                if ve.ENGINE.mouth is not None and hasattr(ve.ENGINE.mouth, "set_speed"):
                    ve.ENGINE.mouth.set_speed(float(_v.get("voice_speed", 1.0)))
            except Exception:
                pass
        # v0.36.4: выбранный голос — id голоса Blue TTS (voice.tts_voice)
        try:
            idx = self.cmb_voice.currentIndex()
            ids = getattr(self, "_voice_ids", [])
            if 0 <= idx < len(ids):
                cfg.setdefault("voice", {})["tts_voice"] = ids[idx]
                _entry["tts_voice"] = ids[idx]
                self.speaker.voice_name = ids[idx]
                if ve.ENGINE.mouth is not None:
                    ve.ENGINE.mouth.set_voice(ids[idx])
        except Exception:
            pass
        self._apply_ui_language(_sel_lang)
        self._update_voice_status()
        self._refresh_hw_status(force=False)
        self._update_storage_label()
        if _mouth_reloaded:
            try:
                QTimer.singleShot(1200, self._update_voice_status)
            except Exception:
                pass
        if self.speaker is not None:
            # v0.30.0 ФИКС: раньше рот отключался ВСЕГДА, когда снималась
            # галочка «Озвучивать напоминания» — и голосовые ответы тоже
            # молчали. Галочка воротит ОЗВУЧИВАНИЕ напоминаний (проверка
            # отдельно в notify.show), а рот остаётся включенным, пока
            # не выключен сам голос (voice.engine = "off").
            self.speaker.enabled = (str(self.cfg.get("voice", {}).get("engine", "auto"))
                                    != "off")
        # v0.9.8: выбранные устройства вывода и микрофона (применяем сразу)
        try:
            cfg["ui"]["audio_output_device"] = self._selected_output_device()
            self.speaker.output_device = cfg["ui"]["audio_output_device"]
            cfg["ui"]["audio_input_device"] = self._selected_input_device()
            # v0.30.0: ИМЯ устройства — главный ключ (индексы PortAudio
            # переезжают при смене набора устройств). Имя уходит в конфиг,
            # и ядро берёт микрофон ПО ИМЕНИ для будилки.
            cfg["ui"]["audio_output_device_name"] = self._selected_output_device_name()
            cfg["ui"]["audio_input_device_name"] = self._selected_input_device_name()
        except Exception:
            pass
        if not self.cb_voice_in.isChecked() and self._listener is not None \
                and self._listener.listening:
            self._listener.stop()
            self._speak_state(False)
        # v0.9.0: масштаб интерфейса + проводник (индекс файлов)
        cfg["ui"]["scale"] = {0: 90, 1: 100, 2: 110, 3: 125}.get(
            self.cmb_scale.currentIndex(), 100)
        cfg["files"] = {
            "index_enabled": self.cb_index.isChecked(),
            "index_roots": [p.strip() for p in self.ed_index_roots.text().split(",")
                            if p.strip()],
            "index_max_files": 0 if int((cfg.get("files", {}) or {}).get("index_max_files", 0) or 0) in (0, 40000, 80000)
                               else int((cfg.get("files", {}) or {}).get("index_max_files", 0)),
            "index_depth": int((cfg.get("files", {}) or {}).get("index_depth", 16) or 16),
            "index_exclude": (cfg.get("files", {}) or {}).get("index_exclude", []),
        }
        if hasattr(self, "cb_relay_on"):
            _rem = cfg.setdefault("remote", {})
            _rel = _rem.setdefault("relay", {})
            _rel["enabled"] = bool(self.cb_relay_on.isChecked())
            _rel["url"] = self.ed_relay_url.text().strip()
            _rel["secret"] = self.ed_relay_secret.text().strip()
            _rel["client_key"] = self.ed_relay_client_key.text().strip()
            _rel["node_id"] = self.ed_relay_node.text().strip() or "default"
        cfg_changed = (cfg != prev_cfg)
        if cfg_changed:
            cfgmod.save(cfg)
            self.bus.send({"type": "config.updated"})
        elif silent:
            return
        _pd = cfg.get("profiles", {}).get("data", {}).get(_active, {})
        _nm = str(_pd.get("user_name") or "")
        self.hero_title.setText(
            f"{greet_word()}{', ' + _nm if _nm else ''}")
        if getattr(self, "_sidebar_collapsed", False):
            self.profile_btn.setToolTip(f"Профиль: {self._profile_v}")
        else:
            self.profile_btn.setText(f"Профиль: {self._profile_v}")
        self._update_know_chips()
        # v0.9.0: масштаб применяем сразу (перезапуск не нужен).
        # v0.9.1: перерисовку оборачиваем в setUpdatesEnabled(False/True) —
        # хозяин жаловался, что после смены масштаба окно «зависало»:
        # теперь кадр пересобирается один раз, без промежуточных перерисовок.
        try:
            new_scale = int(cfg.get("ui", {}).get("scale", 100))
            if new_scale != self._ui_scale:
                self._ui_scale = new_scale
                self.setUpdatesEnabled(False)
                self.setStyleSheet(make_qss(new_scale))
                # v0.9.3: минимум окна растёт вместе с масштабом
                sc = max(0.8, float(new_scale) / 100.0)
                self.setMinimumSize(int(860 * sc), int(560 * sc))
                QApplication.processEvents()
                self.setUpdatesEnabled(True)
                self.update()
        except Exception:
            pass
        # свет у курсора — включается/выключается сразу, без перезапуска
        try:
            want_glow = bool(cfg.get("ui", {}).get("cursor_glow", True))
            if want_glow and self.glow is None:
                cw = self.centralWidget()
                if cw is not None:
                    self.glow = CursorGlow(cw)
                    self.glow.hide()
                    if self._glow_timer2 is None:
                        self._glow_timer2 = QTimer(self)
                        self._glow_timer2.setInterval(100)
                        self._glow_timer2.timeout.connect(self._glow_follow_cursor)
                    self._glow_timer2.start()
            elif not want_glow and self.glow is not None:
                if self._glow_timer2 is not None:
                    self._glow_timer2.stop()
                self.glow.hide()
                self.glow.deleteLater()
                self.glow = None
        except Exception:
            pass

        try:
            if hasattr(self, "cb_island"):
                self._show_island(bool(cfg.get("ui", {}).get("island_enabled", True)))
            if self.island is not None:
                ui_d = cfg.get("ui") or {}
                self.island.model.set_minimal_mode(bool(ui_d.get("island_minimal", False)))
                self.island.model.set_pet_enabled(bool(ui_d.get("island_pet", True)))
                self.island.model.auto_hide_fullscreen = bool(ui_d.get("island_auto_hide_fs", True))
                self.island.model.set_screen_mode(str(ui_d.get("island_screen_mode") or "primary"))
                self.island.place_default()
                self.island.refresh_display()
        except Exception:
            pass

        extra = ""
        modal = False
        try:
            from noah.actions.system import autostart_enabled, setup_autostart
            want = self.cb_autostart.isChecked()
            if want != autostart_enabled():
                res = setup_autostart(want)
                extra = f" Автозапуск: {res}"
                modal = not silent
        except Exception as e:
            extra = f" Автозапуск: не удалось изменить ({e})"
            modal = not silent
        if hasattr(self, "lbl_settings_saved"):
            self.lbl_settings_saved.setText(
                f"Сохранено автоматически в {time.strftime('%H:%M:%S')}." + extra)
        if modal:
            QMessageBox.information(self, "Ной", "Настройки сохранены и отправлены ядру." + extra)
        elif not silent:
            self._toast(APP_NAME, "Настройки сохранены и отправлены ядру." + extra, 4000)
        # v0.9.1: напоминания и архив сразу актуальны (без перезапуска)
        self.bus.send({"type": "reminders.list"})
        self.bus.send({"type": "notifications.list"})

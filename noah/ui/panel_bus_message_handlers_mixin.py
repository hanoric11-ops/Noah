"""Message-specific handlers for the panel bus dispatcher."""
from __future__ import annotations

from noah import APP_NAME
from noah.ui.panel_components import NotificationBubble
from pathlib import Path
from PySide6.QtWidgets import QListWidgetItem
from PySide6.QtGui import QDesktopServices
from PySide6.QtCore import Qt, QTimer, QUrl
from noah.ui.panel_helpers import _qicon
from noah.ui import icons as _icons
from . import avatar_lib as alib
from noah import config as cfgmod
from noah import i18n as i18nmod
import time
from noah import voice_engine as ve
from noah import voice as voicemod


class _PanelBusMessageHandlersMixin:
    """Handle individual bus message types without growing one dispatcher."""

    def _handle_bus_chat_assistant(self, msg: dict, mtype: str) -> None:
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

    def _handle_bus_chat_user_echo(self, msg: dict, mtype: str) -> None:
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

    def _handle_bus_voice_wake_status(self, msg: dict, mtype: str) -> None:
        txt = str(msg.get("text", ""))
        self._log_tail.append(f"👂 [{time.strftime('%H:%M:%S')}] {txt}")
        self._log_tail = self._log_tail[-7:]
        self.home_log.setText("\n".join(self._log_tail))

    def _handle_bus_voice_wake_state(self, msg: dict, mtype: str) -> None:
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

    def _handle_bus_voice_partial(self, msg: dict, mtype: str) -> None:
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

    def _handle_bus_voice_speak(self, msg: dict, mtype: str) -> None:
        if self.speaker is not None:
            self.speaker.say(str(msg.get("text", "")), force=True)

    def _handle_bus_voice_latency_report(self, msg: dict, mtype: str) -> None:
        rep = str(msg.get("report") or "Замеров задержки пока нет.")
        self._toast(APP_NAME, rep, 7000)
        self._show_banner("Задержка голоса", rep.replace("\n", " "), 7000)

    def _handle_bus_voice_qwen3_status(self, msg: dict, mtype: str) -> None:
        setup = msg.get("setup") or {}
        profs = msg.get("profiles") or []
        txt = str(setup.get("summary") or "Статус Qwen3-TTS получен.")
        if profs:
            txt += f" Профилей клона: {len(profs)}."
        self._toast(APP_NAME, txt, 8000)
        self._show_banner("Qwen3-TTS", txt, 8000)

    def _handle_bus_voice_qwen3_install(self, msg: dict, mtype: str) -> None:
        setup = msg.get("setup") or {}
        if msg.get("ok"):
            txt = str(msg.get("note") or setup.get("summary") or "Установка Qwen3-TTS завершена.")
        else:
            txt = str(msg.get("error") or msg.get("output") or "Не удалось установить qwen-tts.")
        self._toast(APP_NAME, txt, 9000)
        self._show_banner("Установка Qwen3-TTS", txt, 9000)

    def _handle_bus_voice_stop(self, msg: dict, mtype: str) -> None:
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

    def _handle_bus_chat_delta(self, msg: dict, mtype: str) -> None:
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

    def _handle_bus_chat_status(self, msg: dict, mtype: str) -> None:
        self._set_status(msg.get("state", "idle"), msg.get("detail", ""), tool_name=str(msg.get("tool_name") or ""))

    def _handle_bus_action_confirm_request(self, msg: dict, mtype: str) -> None:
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

    def _handle_bus_notify_show(self, msg: dict, mtype: str) -> None:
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

    def _handle_bus_notify_close_all(self, msg: dict, mtype: str) -> None:
        NotificationBubble.close_all()
        if self.island is not None:
            try:
                self.island.model.clear_alert()
                self.island.refresh_display()
            except Exception:
                pass

    def _handle_bus_notifications_list(self, msg: dict, mtype: str) -> None:
        self._fill_notifications(msg.get("items") or [])

    def _handle_bus_action_executed(self, msg: dict, mtype: str) -> None:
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

    def _handle_bus_memory_sessions(self, msg: dict, mtype: str) -> None:
        self._fill_sessions(msg.get("items") or [], msg.get("current") or "")
        self._boot_tick("sessions")

    def _handle_bus_memory_history(self, msg: dict, mtype: str) -> None:
        self._render_history(msg.get("items") or [])

    def _handle_bus_stats(self, msg: dict, mtype: str) -> None:
        if self.status_label.text().startswith("Подключение"):
            self._set_status("idle")
        self._apply_stats(msg)
        self._boot_tick("stats")

    def _handle_bus_actions_list(self, msg: dict, mtype: str) -> None:
        self._fill_actions(msg.get("items") or [])
        self._boot_tick("actions")

    def _handle_bus_reminders_list(self, msg: dict, mtype: str) -> None:
        self._fill_reminders(msg.get("items") or [])
        self._boot_tick("reminders")

    def _handle_bus_reminders_result(self, msg: dict, mtype: str) -> None:
        self.remind_result.setText(msg.get("message", ""))
        self._sessions_refresh.start()
        # v0.9.1: после любого результата просим свежий список ещё раз —
        # раздел всегда показывает правду, даже если одно сообщение потерялось
        self.bus.send({"type": "reminders.list"})

    def _handle_bus_screen_changed(self, msg: dict, mtype: str) -> None:
        self._screen_changes_hour += 1
        self._update_vision_label()

    def _handle_bus_core_info(self, msg: dict, mtype: str) -> None:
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

    def _handle_bus_profile_changed(self, msg: dict, mtype: str) -> None:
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

    def _handle_bus_personal_list(self, msg: dict, mtype: str) -> None:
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

    def _handle_bus_personal_result(self, msg: dict, mtype: str) -> None:
        ok = bool(msg.get("ok"))
        kind = str(msg.get("kind", ""))
        text = str(msg.get("message", ""))
        if kind == "contacts":
            self.contacts_result.setText(text)
        if self.tray is not None:
            self._toast("Ной — контакты" if kind == "contacts" else "Ной", text, 6000)

    def _handle_bus_persona_list(self, msg: dict, mtype: str) -> None:
        self._refresh_persona_combo(
            items=msg.get("items") or [],
            active=str(msg.get("active") or ""),
        )

    def _handle_bus_persona_result(self, msg: dict, mtype: str) -> None:
        text = str(msg.get("message", "") or "")
        if text and self.tray is not None:
            self._toast("Ной — личность", text, 5000)

    def _handle_bus_profiles_edited(self, msg: dict, mtype: str) -> None:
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

    def _handle_bus_profiles_deleted(self, msg: dict, mtype: str) -> None:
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

    def _handle_bus_wizard_saved(self, msg: dict, mtype: str) -> None:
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

    def _handle_bus_files_results(self, msg: dict, mtype: str) -> None:
        self._fill_files(msg.get("items") or [], msg.get("status"),
                         smart=bool(msg.get("smart")),
                         smart_query=str(msg.get("smart_query", "")))

    def _handle_bus_files_status(self, msg: dict, mtype: str) -> None:
        self._files_status = msg.get("status") or {}
        self._update_files_status()

    def _handle_bus_mind_status(self, msg: dict, mtype: str) -> None:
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

    def _handle_bus_mind_list(self, msg: dict, mtype: str) -> None:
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

    def _handle_bus_mind_result(self, msg: dict, mtype: str) -> None:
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

    def _handle_bus_agents_status(self, msg: dict, mtype: str) -> None:
        if msg.get("ok"):
            self._fill_agents_pool(
                msg.get("pool") or {},
                msg.get("ipw") or {},
                msg.get("mcp") or {},
            )

    def _handle_bus_agents_result(self, msg: dict, mtype: str) -> None:
        action = str(msg.get("action", ""))
        if not msg.get("ok"):
            self._toast(APP_NAME, f"Пул агентов ({action}): {msg.get('message') or 'ошибка'}", 6000)
        else:
            task = msg.get("task") or {}
            tid = task.get("task_id", "?")
            self._toast(APP_NAME, f"Пул агентов ({action}): {tid} [{task.get('status', '?')}]", 5000)
            self.bus.send({"type": "agents.status"})

    def _handle_bus_ipw_status(self, msg: dict, mtype: str) -> None:
        if msg.get("ok"):
            self.mind_agents_v.setText(str(msg.get("report") or ""))

    def _handle_bus_mcp_list(self, msg: dict, mtype: str) -> None:
        if msg.get("ok"):
            self._toast(APP_NAME, str(msg.get("summary") or "MCP готов"), 4000)

    def _handle_bus_skills_plugins(self, msg: dict, mtype: str) -> None:
        items = msg.get("items") or []
        total = int(msg.get("total_skills") or 0)
        lbl = getattr(self, "system_skills_status", None)
        if lbl is not None:
            lbl.setText(f"Системные навыки: {total} шт., плагинов: {len(items)}.")
        if hasattr(self, "plugins_list"):
            self._fill_plugins(items, total=total)

    def _handle_bus_skills_hotplug_result(self, msg: dict, mtype: str) -> None:
        self._load_system_skills()
        note = str(msg.get("message") or "Навыки обновлены")
        if hasattr(self, "plugins_detail") and note:
            self.plugins_detail.setText(note)
        self._toast(APP_NAME, note, 4000)

    def _handle_bus_core_result(self, msg: dict, mtype: str) -> None:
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

    def _handle_bus_studio_progress(self, msg: dict, mtype: str) -> None:
        if hasattr(self, "studio_prog"):
            self.studio_prog.setValue(int(msg.get("pct") or 0))
            self.studio_prog.show()
        if hasattr(self, "studio_out") and msg.get("note"):
            self.studio_out.appendPlainText(str(msg.get("note")))

    def _handle_bus_studio_result(self, msg: dict, mtype: str) -> None:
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

    def _handle_bus_appgen_progress(self, msg: dict, mtype: str) -> None:
        if hasattr(self, "appgen_prog"):
            self.appgen_prog.setValue(int(msg.get("pct") or 0))
        if hasattr(self, "appgen_out") and msg.get("note"):
            self.appgen_out.appendPlainText(str(msg.get("note")))

    def _handle_bus_appgen_result(self, msg: dict, mtype: str) -> None:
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

    def _handle_bus_archmap_result(self, msg: dict, mtype: str) -> None:
        if msg.get("html_path"):
            self._archmap_html_path = str(msg.get("html_path"))
        if msg.get("svg_path"):
            self._archmap_svg_path = str(msg.get("svg_path"))
        if hasattr(self, "archmap_out"):
            self.archmap_out.setPlainText(str(msg.get("message") or ""))

    def _handle_bus_security_result(self, msg: dict, mtype: str) -> None:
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

    def _handle_bus_helix_result(self, msg: dict, mtype: str) -> None:
        if hasattr(self, "security_out"):
            self.security_out.setPlainText(str(msg.get("message") or ""))

    def _handle_bus_automation_result(self, msg: dict, mtype: str) -> None:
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

    def _handle_bus_search_agents_result(self, msg: dict, mtype: str) -> None:
        if hasattr(self, "search_agents_out"):
            self.search_agents_out.setPlainText(str(msg.get("message") or ""))

    def _handle_bus_companion_result(self, msg: dict, mtype: str) -> None:
        txt = str(msg.get("message") or "")
        tgt = str(msg.get("target") or "")
        if tgt == "security" and hasattr(self, "security_out"):
            self.security_out.setPlainText(txt)
        elif tgt == "search_agents" and hasattr(self, "search_agents_out"):
            self.search_agents_out.setPlainText(txt)
        else:
            self._toast(APP_NAME, txt[:220] or "Статус компаньонов обновлён.", 6000)

    def _handle_bus_mind_pro_result(self, msg: dict, mtype: str) -> None:
        if msg.get("script_path"):
            self._mp_script_path = str(msg.get("script_path"))
        if hasattr(self, "mind_pro_out"):
            self.mind_pro_out.setPlainText(str(msg.get("message") or ""))

    def _handle_bus_relay_status(self, msg: dict, mtype: str) -> None:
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

    def _handle_bus_usage_clear_result(self, msg: dict, mtype: str) -> None:
        status_text = str(msg.get("message") or "")
        if hasattr(self, "lbl_usage_status") and status_text:
            self.lbl_usage_status.setText(status_text)
        if msg.get("ok"):
            self._toast(APP_NAME, status_text or "Данные активности удалены.", 5000)
        else:
            self._toast(APP_NAME, status_text or "Не удалось удалить данные активности.", 6000)

    def _handle_bus_config_updated(self, msg: dict, mtype: str) -> None:
        if msg.get("from") == "core":
            try:
                self.cfg = cfgmod.load()
                self._refresh_hosts_ui()
            except Exception:
                pass

    def _handle_bus_support_status(self, msg: dict, mtype: str) -> None:
        self._apply_support_status(msg)

    def _handle_bus_support_preview(self, msg: dict, mtype: str) -> None:
        if hasattr(self, "sup_preview_out"):
            self.sup_preview_out.setPlainText(str(msg.get("text") or ""))

    def _handle_bus_support_sent(self, msg: dict, mtype: str) -> None:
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

    def _handle_bus_support_flush_result(self, msg: dict, mtype: str) -> None:
        info_txt = str(msg.get("message") or "")
        if hasattr(self, "sup_status_lbl") and info_txt:
            self.sup_status_lbl.setText(info_txt)
        self._apply_support_status(msg)
        if info_txt:
            self._toast(APP_NAME, info_txt, 5000)

    def _handle_bus_home_widgets(self, msg: dict, mtype: str) -> None:
        self._apply_home_widgets(msg)

    def _handle_bus_translator_result(self, msg: dict, mtype: str) -> None:
        self._apply_translator_result(msg)

    def _handle_bus_game_coach_result(self, msg: dict, mtype: str) -> None:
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

    def _handle_bus_teach_state(self, msg: dict, mtype: str) -> None:
        self._apply_teach_state(msg)

    def _handle_bus_audio_beat(self, msg: dict, mtype: str) -> None:
        if self.avatar is not None and hasattr(self.avatar, "set_audio_beat"):
            self.avatar.set_audio_beat(float(msg.get("level") or 0.0))

    def _handle_bus_dictation_result(self, msg: dict, mtype: str) -> None:
        _dmsg = str(msg.get("message") or msg.get("error") or "").strip()
        if _dmsg:
            self._toast("Диктовка", _dmsg, 4000)

    def _handle_bus_companion_life_group_69(self, msg: dict, mtype: str) -> None:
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


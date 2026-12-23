""" Panelbuscorestatehandlersmixin feature mixin."""
from __future__ import annotations

from noah import APP_NAME
from PySide6.QtCore import QTimer
from . import avatar_lib as alib
from noah import config as cfgmod
from noah import i18n as i18nmod
from noah import voice_engine as ve


class _PanelBusCoreStateHandlersMixin:
    """Own bus handlers for core state."""

    def _handle_bus_memory_sessions(self, msg: dict, mtype: str) -> None:
        self._fill_sessions(msg.get("items") or [], msg.get("current") or "")
        self._boot_tick("sessions")

    def _handle_bus_memory_history(self, msg: dict, mtype: str) -> None:
        session = str(msg.get("session") or "")
        if session and session != self._current_session:
            return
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
        if self._reminder_profile_matches(msg):
            self._fill_reminders(msg.get("items") or [])
            self._boot_tick("reminders")

    def _handle_bus_reminders_result(self, msg: dict, mtype: str) -> None:
        if self._reminder_profile_matches(msg):
            if msg.get("request_id"):
                self._apply_reminder_mutation_result(msg)
            else:
                self.bus.send({"type": "reminders.list"})

    def _handle_bus_screen_changed(self, msg: dict, mtype: str) -> None:
        self._screen_changes_hour += 1
        self._update_vision_label()

    def _handle_bus_core_info(self, msg: dict, mtype: str) -> None:
        models = [str(m or "").strip() for m in (msg.get("models") or []) if str(m or "").strip()]
        lm = str(msg.get("local_model") or "").strip()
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
        if msg.get("busy"):
            if hasattr(self, "cb_profile"):
                previous = self.cb_profile.blockSignals(True)
                self.cb_profile.setCurrentText(self._profile_v)
                self.cb_profile.blockSignals(previous)
            self._toast(APP_NAME, str(msg.get("message") or ""), 5000)
            return
        previous_profile = self._profile_v
        self.cfg = cfgmod.load()   # v0.9.18: конфиг пишется ядром — перечитываем
        self._set_profile(msg.get("profile"), msg.get("known"),
                          msg.get("user_name") or "")
        if previous_profile != self._profile_v:
            self._clear_aurora_profile_draft()
            self._reset_reminders_for_profile()
            self._reset_contacts_for_profile()
            self._reset_projects_for_profile()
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
        if msg.get("is_new"):
            self._toast(APP_NAME, f"Создала профиль «{msg.get('profile')}» — "
                                  "свои диалоги, память и напоминания. Переключение: "
                                  "фразой «я Имя» или кнопкой «Профиль» слева.", 6000)
        else:
            self._toast(APP_NAME, self._aurora_text("aurora.profile_ready"), 3200)
        self._sessions_refresh.start()
        self.bus.send({"type": "stats.get"})
        self.bus.send({"type": "home.action", "action": "snapshot"})
        self.bus.send({"type": "reminders.list"})
        self.bus.send({"type": "notifications.list"})
        if previous_profile != self._profile_v:
            self._reset_memory_for_profile()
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
            if msg.get("profile") and msg["profile"] != self._profile_v:
                return
            self._fill_prefs(items)
            self._update_know_chips()
        elif kind == "contacts":
            if not msg.get("profile") or msg["profile"] == self._profile_v:
                self._fill_contacts(items)
        elif kind == "skills":
            self._fill_skills(items)
        elif kind == "projects":
            if not msg.get("profile") or msg["profile"] == self._profile_v:
                self._fill_projects(items)

    def _handle_bus_personal_result(self, msg: dict, mtype: str) -> None:
        ok = bool(msg.get("ok"))
        kind = str(msg.get("kind", ""))
        text = str(msg.get("message", ""))
        if kind == "contacts":
            if msg.get("profile") and msg["profile"] != self._profile_v:
                return
            if msg.get("rid"):
                pending = self._contact_pending
                if not pending or msg["rid"] != pending[0]:
                    return
                self._complete_contact_change(msg)
            self.contacts_result.setText(text)
        elif kind == "projects":
            if msg.get("profile") and msg["profile"] != self._profile_v:
                return
            self._complete_project_change(msg)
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
            self._update_aurora_pin_profile(str(msg.get("old") or ""), str(msg.get("new") or ""))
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
        if ok:
            self._update_aurora_pin_profile(str(msg.get("name") or ""))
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
                self._clear_aurora_profile_draft()
                self._reset_contacts_for_profile()
                self._reset_projects_for_profile()
                self._clear_chat()
                self._current_session = ""
                self._reset_memory_for_profile()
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
                         smart_query=str(msg.get("smart_query", "")),
                         request_id=str(msg.get("request_id") or ""),
                         folder_outside_index=bool(msg.get("folder_outside_index")))

    def _handle_bus_files_status(self, msg: dict, mtype: str) -> None:
        self._receive_files_status(msg.get("status") or {})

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
        if msg.get("profile") and msg["profile"] != self._profile_v:
            return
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
        if msg.get("profile") and msg["profile"] != self._profile_v:
            return
        action = str(msg.get("action", ""))
        ok = bool(msg.get("ok"))
        result = msg.get("result") or {}
        note = str(result.get("message") or "")
        if action == "daily_digest":
            md = str(result.get("markdown") or note or "")
            if not self._mem_finish_digest(msg, md) or msg.get("rid"):
                return
            if ok:
                self._show_banner("Ночной дайджест Ноя", md[:240], 7000)
                return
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

    def _handle_bus_config_updated(self, msg: dict, mtype: str) -> None:
        if msg.get("from") == "core":
            try:
                self.cfg = cfgmod.load()
                self._refresh_hosts_ui()
            except Exception:
                pass

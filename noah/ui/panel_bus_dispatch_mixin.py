""" Panelbusdispatchmixin feature mixin."""
from __future__ import annotations

from noah import APP_NAME
from noah.ui.panel_components import NotificationBubble
from pathlib import Path
from PySide6.QtWidgets import QCheckBox, QMessageBox, QListWidgetItem
from PySide6.QtGui import QDesktopServices
from PySide6.QtCore import Qt, QTimer, QUrl
from noah.ui.panel_helpers import _qicon, STATE_LABELS
from noah.ui import icons as _icons
from . import avatar_lib as alib
from noah import config as cfgmod
from noah import i18n as i18nmod
import time
from noah import voice_engine as ve
from noah import voice as voicemod


class _PanelBusDispatchMixin:
    """Panel implementation for this runtime concern."""

    def _on_bus(self, msg: dict) -> None:
        mtype = msg.get("type")
        if mtype == "chat.assistant":
            return self._handle_bus_chat_assistant(msg, mtype)
        elif mtype == "chat.user_echo":
            return self._handle_bus_chat_user_echo(msg, mtype)
        elif mtype == "voice.wake_status":
            return self._handle_bus_voice_wake_status(msg, mtype)
        elif mtype == "voice.wake_state":
            return self._handle_bus_voice_wake_state(msg, mtype)
        elif mtype == "voice.partial":
            return self._handle_bus_voice_partial(msg, mtype)
        elif mtype == "voice.speak":
            return self._handle_bus_voice_speak(msg, mtype)
        elif mtype == "voice.latency_report":
            return self._handle_bus_voice_latency_report(msg, mtype)
        elif mtype == "voice.qwen3_status":
            return self._handle_bus_voice_qwen3_status(msg, mtype)
        elif mtype == "voice.qwen3_install":
            return self._handle_bus_voice_qwen3_install(msg, mtype)
        elif mtype == "voice.stop":
            return self._handle_bus_voice_stop(msg, mtype)
        elif mtype == "chat.delta":
            return self._handle_bus_chat_delta(msg, mtype)
        elif mtype == "chat.status":
            return self._handle_bus_chat_status(msg, mtype)
        elif mtype == "action.confirm_request":
            return self._handle_bus_action_confirm_request(msg, mtype)
        elif mtype == "notify.show":
            return self._handle_bus_notify_show(msg, mtype)
        elif mtype == "notify.close_all":
            return self._handle_bus_notify_close_all(msg, mtype)
        elif mtype == "notifications.list":
            return self._handle_bus_notifications_list(msg, mtype)
        elif mtype == "action.executed":
            return self._handle_bus_action_executed(msg, mtype)
        elif mtype == "memory.sessions":
            return self._handle_bus_memory_sessions(msg, mtype)
        elif mtype == "memory.history":
            return self._handle_bus_memory_history(msg, mtype)
        elif mtype == "stats":
            return self._handle_bus_stats(msg, mtype)
        elif mtype == "actions.list":
            return self._handle_bus_actions_list(msg, mtype)
        elif mtype == "reminders.list":
            return self._handle_bus_reminders_list(msg, mtype)
        elif mtype == "reminders.result":
            return self._handle_bus_reminders_result(msg, mtype)
        elif mtype == "screen.changed":
            return self._handle_bus_screen_changed(msg, mtype)
        elif mtype == "core.info":
            return self._handle_bus_core_info(msg, mtype)
        elif mtype == "profile.changed":
            return self._handle_bus_profile_changed(msg, mtype)
        elif mtype == "personal.list":
            return self._handle_bus_personal_list(msg, mtype)
        elif mtype == "personal.result":
            return self._handle_bus_personal_result(msg, mtype)
        elif mtype == "persona.list":
            return self._handle_bus_persona_list(msg, mtype)
        elif mtype == "persona.result":
            return self._handle_bus_persona_result(msg, mtype)
        elif mtype == "profiles.edited":
            return self._handle_bus_profiles_edited(msg, mtype)
        elif mtype == "profiles.deleted":
            return self._handle_bus_profiles_deleted(msg, mtype)
        elif mtype == "wizard.saved":
            return self._handle_bus_wizard_saved(msg, mtype)
        elif mtype == "files.results":
            return self._handle_bus_files_results(msg, mtype)
        elif mtype == "files.status":
            return self._handle_bus_files_status(msg, mtype)
        elif mtype == "mind.status":
            return self._handle_bus_mind_status(msg, mtype)
        elif mtype == "mind.list":
            return self._handle_bus_mind_list(msg, mtype)
        elif mtype == "mind.result":
            return self._handle_bus_mind_result(msg, mtype)
        elif mtype == "agents.status":
            return self._handle_bus_agents_status(msg, mtype)
        elif mtype == "agents.result":
            return self._handle_bus_agents_result(msg, mtype)
        elif mtype == "ipw.status":
            return self._handle_bus_ipw_status(msg, mtype)
        elif mtype == "mcp.list":
            return self._handle_bus_mcp_list(msg, mtype)
        elif mtype == "skills.plugins":
            return self._handle_bus_skills_plugins(msg, mtype)
        elif mtype == "skills.hotplug_result":
            return self._handle_bus_skills_hotplug_result(msg, mtype)
        elif mtype == "core.result":
            return self._handle_bus_core_result(msg, mtype)
        elif mtype == "studio.progress":
            return self._handle_bus_studio_progress(msg, mtype)
        elif mtype == "studio.result":
            return self._handle_bus_studio_result(msg, mtype)
        elif mtype == "appgen.progress":
            return self._handle_bus_appgen_progress(msg, mtype)
        elif mtype == "appgen.result":
            return self._handle_bus_appgen_result(msg, mtype)
        elif mtype == "archmap.result":
            return self._handle_bus_archmap_result(msg, mtype)
        elif mtype == "security.result":
            return self._handle_bus_security_result(msg, mtype)
        elif mtype == "helix.result":
            return self._handle_bus_helix_result(msg, mtype)
        elif mtype == "automation.result":
            return self._handle_bus_automation_result(msg, mtype)
        elif mtype == "search_agents.result":
            return self._handle_bus_search_agents_result(msg, mtype)
        elif mtype == "companion.result":
            return self._handle_bus_companion_result(msg, mtype)
        elif mtype == "mind_pro.result":
            return self._handle_bus_mind_pro_result(msg, mtype)
        elif mtype == "relay.status":
            return self._handle_bus_relay_status(msg, mtype)
        elif mtype == "usage.clear_result":
            return self._handle_bus_usage_clear_result(msg, mtype)
        elif mtype == "config.updated":
            return self._handle_bus_config_updated(msg, mtype)
        elif mtype == "support.status":
            return self._handle_bus_support_status(msg, mtype)
        elif mtype == "support.preview":
            return self._handle_bus_support_preview(msg, mtype)
        elif mtype == "support.sent":
            return self._handle_bus_support_sent(msg, mtype)
        elif mtype == "support.flush_result":
            return self._handle_bus_support_flush_result(msg, mtype)
        elif mtype == "home.widgets":
            return self._handle_bus_home_widgets(msg, mtype)
        elif mtype == "translator.result":
            return self._handle_bus_translator_result(msg, mtype)
        elif mtype == "game_coach.result":
            return self._handle_bus_game_coach_result(msg, mtype)
        elif mtype == "teach.state":
            return self._handle_bus_teach_state(msg, mtype)
        elif mtype == "audio.beat":
            return self._handle_bus_audio_beat(msg, mtype)
        elif mtype == "dictation.result":
            return self._handle_bus_dictation_result(msg, mtype)
        elif mtype in ("companion_life.pulse", "companion_life.result"):
            return self._handle_bus_companion_life_group_69(msg, mtype)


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
                "speaking": ("#efdcff", "rgba(168, 111, 208, 0.18)", "rgba(216, 175, 244, 0.45)"),
                "waiting_confirm": ("#fbcfe8", "rgba(244, 114, 182, 0.18)", "rgba(244, 114, 182, 0.45)"),
                "offline": ("#fca5a5", "rgba(239, 68, 68, 0.16)", "rgba(239, 68, 68, 0.40)"),
            }.get(state, ("#efdcff", "rgba(168, 111, 208, 0.14)", "rgba(216, 175, 244, 0.36)"))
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
            self.rc_state.setStyleSheet("color:#d8aff4; font-weight:600;")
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

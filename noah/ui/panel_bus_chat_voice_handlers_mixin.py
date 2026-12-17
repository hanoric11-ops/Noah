""" Panelbuschatvoicehandlersmixin feature mixin."""
from __future__ import annotations

from noah import APP_NAME
from PySide6.QtCore import QTimer
import time
from noah import voice_engine as ve
from noah import voice as voicemod


class _PanelBusChatVoiceHandlersMixin:
    """Own bus handlers for chat voice."""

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
        self._wake_runtime_enabled = enabled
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
        if hasattr(self, "_refresh_access_overview"):
            try:
                self._refresh_access_overview()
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

    def _handle_bus_audio_beat(self, msg: dict, mtype: str) -> None:
        if self.avatar is not None and hasattr(self.avatar, "set_audio_beat"):
            self.avatar.set_audio_beat(float(msg.get("level") or 0.0))

    def _handle_bus_dictation_result(self, msg: dict, mtype: str) -> None:
        _dmsg = str(msg.get("message") or msg.get("error") or "").strip()
        if _dmsg:
            self._toast("Диктовка", _dmsg, 4000)

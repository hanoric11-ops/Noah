""" Panelislandlifecyclemixin feature mixin."""
from __future__ import annotations

import logging

log = logging.getLogger("noah.ui.panel")

from noah import APP_NAME
from .avatar import Avatar
from noah.ui.panel_components import NotificationBubble
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import QEvent
from . import avatar_lib as alib
from noah import config as cfgmod
from noah import journal


class _PanelIslandLifecycleMixin:
    """Panel implementation for avatar/persona/island lifecycle."""

    def _show_avatar(self, show: bool) -> None:
        # Гарантия одного окна-аватара на экране (чистим любые осиротевшие копии)
        try:
            for w in list(QApplication.topLevelWidgets()):
                if isinstance(w, Avatar) and w is not self.avatar:
                    w.hide()
                    w.close()
                    w.deleteLater()
        except Exception:
            pass
        if show and self.avatar is None:
            size = int(self.cfg.get("ui", {}).get("avatar_size", 150))
            fps = int(self.cfg.get("ui", {}).get("avatar_fps", 20))
            rend = str(self.cfg.get("ui", {}).get("avatar_renderer", "auto") or "auto")
            cam = str(self.cfg.get("ui", {}).get("avatar_camera", "portrait") or "portrait")
            roam = bool(self.cfg.get("ui", {}).get("avatar_roaming", True))
            perch = bool(self.cfg.get("ui", {}).get("avatar_perch", True))
            _cfg_style = alib.profile_avatar_style(self.cfg, getattr(self, "_profile_v", None))
            self.avatar = Avatar(
                size=size,
                fps=fps,
                renderer=rend,
                camera_mode=cam,
                roaming=roam,
                perching=perch,
                style=_cfg_style,
            )
            if self.avatar._style != _cfg_style and (not alib.is_builtin(_cfg_style) or _cfg_style != "android"):
                try:
                    from noah import journal
                    journal.log("аватар",
                                f"аватар «{_cfg_style}» в конфиге, но файлов "
                                "нет (ни портрета, ни спрайтов) — оставляю "
                                "встроенного андроида")
                except Exception:
                    pass
            self.avatar.openPanelRequested.connect(self._raise_panel)
            self.avatar.openGalleryRequested.connect(lambda: (self._raise_panel(), self._switch_page(self.PAGE_AVATAR)))
            self.avatar.sizeChanged.connect(self._on_avatar_size_changed)
            self.avatar.cameraModeChanged.connect(self._on_avatar_camera_changed)
            self.avatar.roamingChanged.connect(self._on_avatar_roaming_toggled)
            if hasattr(self.avatar, "perchingChanged"):
                self.avatar.perchingChanged.connect(self._on_avatar_perching_toggled)
            if hasattr(self.avatar, "proactiveClicked"):
                self.avatar.proactiveClicked.connect(self._on_avatar_proactive_clicked)
            if hasattr(self.avatar, "set_proactive_initiative"):
                _pa = bool((self.cfg.get("companion_life") or {}).get("proactive_avatar_initiative", True))
                self.avatar.set_proactive_initiative(_pa)
            if getattr(self, "_mood_snapshot", None) and hasattr(self.avatar, "set_mood"):
                self.avatar.set_mood(str(self._mood_snapshot.get("mood") or "calm"))
            self.avatar.hideRequested.connect(self.avatar.hide)
            self.avatar.quitRequested.connect(self._quit_app)
            self.avatar.place_default()
            self.avatar.show()
        elif not show and self.avatar is not None:
            try:
                self.avatar.hide()
                self.avatar.shutdown_web3d()
            except Exception:
                pass
            self.avatar = None
        if hasattr(self, "avp_cb_show"):
            self.avp_cb_show.blockSignals(True)
            self.avp_cb_show.setChecked(bool(show))
            self.avp_cb_show.blockSignals(False)

    def _show_island(self, show: bool) -> None:
        """Показать или скрыть плавающий Островок Ноя сверху экрана."""
        try:
            if show and self.island is None:
                from noah.ui.island import create_island_widget
                isl = create_island_widget()
                isl.open_panel_requested.connect(self._raise_panel)
                if hasattr(isl, "chat_focus_requested"):
                    isl.chat_focus_requested.connect(self._focus_chat_from_island)
                isl.mic_toggle_requested.connect(self._ears_clicked)
                isl.media_command_requested.connect(
                    lambda cmd: self.bus.send({"type": "home.action", "action": "media", "command": cmd})
                )
                isl.reminder_done_requested.connect(
                    lambda rid: self.bus.send({"type": "home.action", "action": "reminder_done", "id": int(rid)})
                )
                isl.hide_requested.connect(self._hide_island_from_widget)
                if hasattr(isl, "proactive_action_requested"):
                    isl.proactive_action_requested.connect(self._execute_proactive_action)
                if hasattr(isl, "proactive_dismissed"):
                    isl.proactive_dismissed.connect(self._on_island_proactive_dismissed)
                if getattr(self, "_mood_snapshot", None) and hasattr(isl.model, "set_mood"):
                    isl.model.set_mood(str(self._mood_snapshot.get("mood") or "calm"))
                isl.files_dropped.connect(
                    lambda paths: self.bus.send({"type": "home.action", "action": "shelf_add", "paths": list(paths)})
                )
                isl.volume_step_requested.connect(
                    lambda step: self.bus.send({"type": "home.action", "action": "volume_step", "delta": int(step)})
                )
                isl.brightness_step_requested.connect(
                    lambda step: self.bus.send({"type": "home.action", "action": "brightness_step", "delta": int(step)})
                )
                isl.pomodoro_toggle_requested.connect(self._toggle_island_pomodoro)
                isl.shelf_clear_requested.connect(
                    lambda: self.bus.send({"type": "home.action", "action": "shelf_clear"})
                )
                if hasattr(isl, "shelf_remove_requested"):
                    isl.shelf_remove_requested.connect(
                        lambda name: self.bus.send({"type": "home.action", "action": "shelf_remove", "name": str(name)})
                    )
                if hasattr(isl, "keep_awake_toggled"):
                    isl.keep_awake_toggled.connect(
                        lambda en, mins: self.bus.send({
                            "type": "home.action",
                            "action": "keep_awake",
                            "enabled": bool(en),
                            "duration_min": int(mins or 0),
                        })
                    )
                if hasattr(isl, "clipboard_refresh_requested"):
                    isl.clipboard_refresh_requested.connect(
                        lambda: self.bus.send({"type": "home.action", "action": "clipboard_list"})
                    )
                if hasattr(isl, "shelf_refresh_requested"):
                    isl.shelf_refresh_requested.connect(
                        lambda: self.bus.send({"type": "home.action", "action": "shelf_list"})
                    )
                if hasattr(isl, "timers_refresh_requested"):
                    isl.timers_refresh_requested.connect(
                        lambda: self.bus.send({"type": "home.action", "action": "timers_list"})
                    )
                if hasattr(isl, "clipboard_copy_requested"):
                    isl.clipboard_copy_requested.connect(
                        lambda txt: self.bus.send({"type": "home.action", "action": "clipboard_copy", "text": str(txt)})
                    )
                if hasattr(isl, "app_mixer_refresh_requested"):
                    isl.app_mixer_refresh_requested.connect(
                        lambda: self.bus.send({"type": "home.action", "action": "app_mixer_list"})
                    )
                if hasattr(isl, "app_volume_requested"):
                    isl.app_volume_requested.connect(
                        lambda app, lvl, muted: self.bus.send({
                            "type": "home.action",
                            "action": "app_mixer_set",
                            "app_name": str(app),
                            "level": int(lvl) if lvl is not None else None,
                            "muted": muted,
                        })
                    )
                if hasattr(isl, "color_pick_requested"):
                    isl.color_pick_requested.connect(self._island_pick_color)
                if hasattr(isl, "screen_translate_requested"):
                    isl.screen_translate_requested.connect(
                        lambda: self._translate_screen_clicked(getattr(self, "_ui_lang", "ru"))
                    )
                if hasattr(isl, "dictation_toggle_requested"):
                    isl.dictation_toggle_requested.connect(lambda: self._dictate_clicked("active_window"))
                if hasattr(isl, "park_current_requested"):
                    isl.park_current_requested.connect(
                        lambda: self.bus.send({"type": "home.action", "action": "park_current"})
                    )
                if hasattr(isl, "open_pairdrop_requested"):
                    isl.open_pairdrop_requested.connect(self._open_mobile_remote_clicked)
                if hasattr(isl, "lock_screen_requested"):
                    isl.lock_screen_requested.connect(
                        lambda: self.bus.send({"type": "quick.run", "name": "lock_screen"})
                    )
                if hasattr(isl, "open_palette_requested"):
                    isl.open_palette_requested.connect(self._open_quick_palette)
                if hasattr(isl, "confirm_decision_requested"):
                    isl.confirm_decision_requested.connect(self._on_island_confirm_decision)
                if hasattr(isl, "timer_action_requested"):
                    isl.timer_action_requested.connect(self._on_island_timer_action)
                if hasattr(isl, "settings_changed"):
                    isl.settings_changed.connect(self._on_island_settings_changed)

                ui_cfg = self.cfg.get("ui") or {}
                isl.model.wake_enabled = bool(self.cfg.get("voice", {}).get("wake_enabled", True))
                isl.model.set_minimal_mode(bool(ui_cfg.get("island_minimal", False)))
                isl.model.set_pet_enabled(bool(ui_cfg.get("island_pet", True)))
                isl.model.auto_hide_fullscreen = bool(ui_cfg.get("island_auto_hide_fs", True))
                isl.model.set_screen_mode(str(ui_cfg.get("island_screen_mode") or "primary"))
                isl.model.set_pinned(bool(ui_cfg.get("island_pinned", False)))
                try:
                    from noah.island_tools import get_keep_awake_controller
                    ka = get_keep_awake_controller().status()
                    isl.model.set_keep_awake(bool(ka.get("enabled")), str(ka.get("remaining_str") or ""))
                except Exception:
                    pass
                if self._reminders_cache:
                    isl.model.set_reminders(self._reminders_cache)
                if isinstance(getattr(self, "_home_widgets_cache", None), dict) and self._home_widgets_cache.get("media"):
                    isl.model.set_media(self._home_widgets_cache["media"])
                if hasattr(isl, "set_language"):
                    isl.set_language(getattr(self, "_ui_lang", "ru"))
                isl.place_default()
                isl.refresh_display()
                if isl.model.pinned:
                    isl._set_expanded(True)
                isl.show()
                self.island = isl
                self.bus.send({"type": "home.action", "action": "shelf_list"})
                self.bus.send({"type": "home.action", "action": "clipboard_list"})
                self.bus.send({"type": "home.action", "action": "telemetry_sample"})
                self.bus.send({"type": "home.action", "action": "timers_list"})
            elif show and self.island is not None:
                if hasattr(self.island, "set_user_hidden"):
                    self.island.set_user_hidden(False)
                self.island.place_default()
                self.island.show()
                self.island.raise_()
                self.island.refresh_display()
            elif not show and self.island is not None:
                try:
                    self.island.close()
                except Exception:
                    pass
                self.island = None
        except Exception as exc:
            log.debug("island toggle error: %s", exc)
            self.island = None
        if hasattr(self, "act_island"):
            self.act_island.blockSignals(True)
            self.act_island.setChecked(bool(show))
            self.act_island.blockSignals(False)

    def _focus_chat_from_island(self) -> None:
        """Поднять окно Ноя прямо на страницу диалога и поставить фокус на ввод."""
        try:
            self._raise_panel()
            self._switch_page(self.PAGE_CHAT)
            if hasattr(self, "input"):
                self.input.setFocus()
        except Exception as exc:
            log.debug("focus chat from island error: %s", exc)

    def _toggle_island_pomodoro(self) -> None:
        if self.island is None:
            return
        snap = self.island.model.pomodoro_snapshot()
        if not snap.get("active"):
            try:
                from noah.ui.island import _island_pack
                lbl = _island_pack(getattr(self, "_ui_lang", "ru"))["menu"]["focus_lbl"]
            except Exception:
                lbl = "Фокус"
            self.island.model.start_pomodoro(minutes=25, label=lbl)
        elif snap.get("paused"):
            self.island.model.resume_pomodoro()
        else:
            self.island.model.pause_pomodoro()
        self.island.refresh_display()

    def _on_island_timer_action(self, action: str, data: dict) -> None:
        """Синхронизировать действия таймеров Островка с core TimerManager."""
        if not isinstance(data, dict):
            data = {}
        act = str(action or "").strip().lower()
        if act == "start":
            self.bus.send({
                "type": "home.action",
                "action": "timer_start",
                "id": str(data.get("id") or ""),
                "minutes": data.get("minutes", 5),
                "label": str(data.get("label") or "Таймер"),
            })
        elif act == "toggle":
            tid = str(data.get("timer_id") or data.get("id") or "")
            if tid:
                self.bus.send({"type": "home.action", "action": "timer_toggle", "id": tid})
        elif act == "remove":
            tid = str(data.get("timer_id") or data.get("id") or "")
            if tid:
                self.bus.send({"type": "home.action", "action": "timer_delete", "id": tid})

    def _hide_island_from_widget(self) -> None:
        if hasattr(self, "cb_island"):
            self.cb_island.blockSignals(True)
            self.cb_island.setChecked(False)
            self.cb_island.blockSignals(False)
        self._show_island(False)
        self._on_island_settings_changed({"island_enabled": False})

    def _island_pick_color(self) -> None:
        """Захватить HEX/RGB цвета пикселя под курсором (clean-room пипетка)."""
        try:
            from noah.island_tools import pick_screen_color
            info = pick_screen_color(copy_to_clipboard=True)
            if info.get("ok"):
                hex_c = str(info.get("hex") or "#d8aff4")
                rgb_c = str(info.get("rgb") or "")
                if self.island is not None:
                    self.island.model.set_last_color(info)
                    self.island.model.push_hud(
                        "🎨",
                        f"Цвет {hex_c}",
                        f"{rgb_c} · скопировано в буфер",
                        ttl_sec=4.0,
                        accent=hex_c,
                    )
                    self.island.refresh_display()
                self._toast("Пипетка Ноя", f"{hex_c} ({rgb_c}) скопирован в буфер.", 3500)
            elif self.island is not None:
                self.island.model.push_hud("🎨", "Пипетка недоступна", str(info.get("error") or ""), ttl_sec=2.5, accent="#F59E0B")
                self.island.refresh_display()
        except Exception as exc:
            log.debug("color picker error: %s", exc)

    def _on_island_settings_changed(self, patch: dict) -> None:
        """Синхронизировать быстрые настройки из контекстного меню Островка в конфиг и контролы."""
        if not isinstance(patch, dict):
            return
        try:
            ui_d = self.cfg.setdefault("ui", {})
            for k, v in patch.items():
                ui_d[k] = v
            if "island_minimal" in patch and hasattr(self, "cb_island_minimal"):
                self.cb_island_minimal.blockSignals(True)
                self.cb_island_minimal.setChecked(bool(patch["island_minimal"]))
                self.cb_island_minimal.blockSignals(False)
            if "island_pet" in patch and hasattr(self, "cb_island_pet"):
                self.cb_island_pet.blockSignals(True)
                self.cb_island_pet.setChecked(bool(patch["island_pet"]))
                self.cb_island_pet.blockSignals(False)
            if "island_auto_hide_fs" in patch and hasattr(self, "cb_island_fs_hide"):
                self.cb_island_fs_hide.blockSignals(True)
                self.cb_island_fs_hide.setChecked(bool(patch["island_auto_hide_fs"]))
                self.cb_island_fs_hide.blockSignals(False)
            if "island_screen_mode" in patch and hasattr(self, "cmb_island_screen"):
                idx = self.cmb_island_screen.findData(str(patch["island_screen_mode"]))
                if idx >= 0:
                    self.cmb_island_screen.blockSignals(True)
                    self.cmb_island_screen.setCurrentIndex(idx)
                    self.cmb_island_screen.blockSignals(False)
            from noah import config as cfgmod
            fresh = cfgmod.load()
            fresh.setdefault("ui", {}).update(patch)
            cfgmod.save(fresh)
        except Exception as exc:
            log.debug("island settings sync error: %s", exc)

    def _island_media_tick(self) -> None:
        """Редкий тихий опрос статуса плеера, полки и таймеров, пока Островок видим на экране."""
        try:
            if self.island is not None and self.island.isVisible():
                self.bus.send({"type": "home.action", "action": "media", "force": True})
                expanded = bool(getattr(self.island, "_expanded", False))
                tab = str(getattr(self.island.model, "active_tab", "home") or "home")
                if expanded and tab == "shelf":
                    self.bus.send({"type": "home.action", "action": "shelf_list"})
                if (expanded and tab == "timers") or bool(getattr(self.island.model, "timers", None)):
                    self.bus.send({"type": "home.action", "action": "timers_list"})
        except Exception:
            pass

    def _set_idle_timers_active(self, active: bool) -> None:
        """При свёрнутом/скрытом окне останавливать высокочастотные таймеры экономии ради."""
        for tname in ("_sensor_timer", "_glow_timer2", "_glow_timer", "_home_timer"):
            t = getattr(self, tname, None)
            if t is None:
                continue
            try:
                if active and not t.isActive():
                    if tname == "_glow_timer2" and getattr(self, "glow", None) is None:
                        continue
                    t.start()
                elif not active and t.isActive():
                    t.stop()
            except Exception:
                pass

    def changeEvent(self, event) -> None:  # noqa: N802
        if event.type() == QEvent.WindowStateChange:
            if not self.isMinimized() and self.isVisible():
                self._was_maximized = self.isMaximized()
                self._set_idle_timers_active(True)
            elif self.isMinimized():
                self._set_idle_timers_active(False)
            self._sync_avatar_overlap()
        elif event.type() in (QEvent.WindowActivate, QEvent.WindowDeactivate):
            self._sync_avatar_overlap()
        super().changeEvent(event)

    def showEvent(self, event) -> None:  # noqa: N802
        self._set_idle_timers_active(not self.isMinimized())
        prev = getattr(self, "_avp_preview", None)
        if prev is not None and hasattr(prev, "set_paused") and getattr(self, "stack", None) is not None:
            prev.set_paused(self.stack.currentIndex() != self.PAGE_AVATAR)
        super().showEvent(event)

    def hideEvent(self, event) -> None:  # noqa: N802
        self._set_idle_timers_active(False)
        if not getattr(self, "_closing_panel", False):
            prev = getattr(self, "_avp_preview", None)
            if prev is not None and hasattr(prev, "set_paused"):
                prev.set_paused(True)
            self._sync_avatar_overlap()
        super().hideEvent(event)

    def _sync_avatar_overlap(self) -> None:
        """Держать десктопного 3D-персонажа видимым поверх окна без автоскрытия.

        В режиме прозрачности кликов (по умолчанию) мышь проходит сквозь персонажа,
        так что он может спокойно жить поверх угла окна и оставаться на месте
        при активации панели.
        """
        av = getattr(self, "avatar", None)
        if av is None or getattr(self, "_closing_panel", False):
            return
        try:
            self._avatar_auto_hidden = False
            if bool(self.cfg.get("ui", {}).get("show_avatar", True)):
                if not av.isVisible():
                    av.show()
                av.raise_()
        except Exception:
            pass

    def _raise_panel(self) -> None:
        if getattr(self, "_was_maximized", False) or self.isMaximized():
            self.showMaximized()
        else:
            self.showNormal()
        self.raise_()
        self.activateWindow()
        self._sessions_refresh.start()

    def _quit_app(self) -> None:
        # The tray action quits Qt directly; do not rely on closeEvent for persistence.
        self._remember_geometry()
        self._really_quit = True
        self._closing_panel = True
        try:
            if getattr(self, "_ipc_raise", None) is not None:
                self._ipc_raise.stop()
        except Exception:
            pass
        self.bus.stop()
        NotificationBubble.close_all()
        if getattr(self, "_avp_preview", None) is not None:
            try:
                self._avp_preview.shutdown_web3d()
            except Exception:
                pass
        if self.avatar:
            try:
                self.avatar.shutdown_web3d()
            except Exception:
                pass
            self.avatar.close()
            self.avatar = None
        if self.island:
            try:
                self.island.close()
            except Exception:
                pass
            self.island = None
        if getattr(self, "_translator_popup", None) is not None:
            try:
                self._translator_popup.close()
            except Exception:
                pass
            self._translator_popup = None
        if getattr(self, "_quick_palette", None) is not None:
            try:
                self._quick_palette.close()
            except Exception:
                pass
            self._quick_palette = None
        if getattr(self, "_dictation_mgr", None) is not None:
            try:
                self._dictation_mgr.stop()
            except Exception:
                pass
        if getattr(self, "_help_controller", None) is not None:
            try:
                self._help_controller.deactivate()
            except Exception:
                pass
        if self.tray is not None:
            self.tray.hide()
        QApplication.quit()

    def closeEvent(self, event) -> None:  # noqa: N802
        if getattr(self, "_closing_panel", False):
            super().closeEvent(event)
            return
        self._remember_geometry()
        if getattr(self, "_help_controller", None) is not None:
            try:
                self._help_controller.deactivate()
            except Exception:
                pass
        if self._really_quit or not self.cb_tray.isChecked() or self.tray is None:
            # Qt delivers hide/activation events during close. Do not reopen
            # the avatar or touch its preview once WebEngine shutdown starts.
            self._closing_panel = True
            try:
                if getattr(self, "_ipc_raise", None) is not None:
                    self._ipc_raise.stop()
            except Exception:
                pass
            # v0.9.4: тихо останавливаем голос (уши и рот)
            try:
                if self._listener is not None:
                    self._listener.stop()
            except Exception:
                pass
            try:
                self.speaker.stop()
            except Exception:
                pass
            self.bus.stop()
            if getattr(self, "_avp_preview", None) is not None:
                try:
                    self._avp_preview.shutdown_web3d()
                except Exception:
                    pass
            if self.avatar:
                try:
                    # Avatar.closeEvent only shuts down the renderer. Hide
                    # and release it without nesting a native close event.
                    self.avatar.hide()
                    self.avatar.shutdown_web3d()
                except Exception:
                    pass
            if self.island:
                try:
                    self.island.close()
                except Exception:
                    pass
                self.island = None
            if getattr(self, "_translator_popup", None) is not None:
                try:
                    self._translator_popup.close()
                except Exception:
                    pass
                self._translator_popup = None
            if getattr(self, "_dictation_mgr", None) is not None:
                try:
                    self._dictation_mgr.stop()
                except Exception:
                    pass
            super().closeEvent(event)
            return
        event.ignore()
        self.hide()
        self._toast(APP_NAME, "Я свёрнут в трей и продолжаю работать. Кликните по иконке, чтобы открыть панель.", 4000)

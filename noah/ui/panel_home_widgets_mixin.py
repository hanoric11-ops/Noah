""" Panelhomewidgetsmixin feature mixin."""
from __future__ import annotations

from noah import APP_NAME
from noah.ui.panel_helpers import _qicon
from PySide6.QtWidgets import QWidget, QHBoxLayout, QPushButton, QLabel, QCheckBox, QSizePolicy
from PySide6.QtCore import Qt, QTimer, QSize


class _PanelHomeWidgetsMixin:
    """Panel implementation for dashboard home features."""

    def _home_widgets_switch_mode(self, mode: str) -> None:
        self._home_widgets_mode = mode if mode in ("tasks", "notes", "parked") else "tasks"
        if hasattr(self, "btn_hw_tab_tasks"):
            self.btn_hw_tab_tasks.setChecked(self._home_widgets_mode == "tasks")
        if hasattr(self, "btn_hw_tab_notes"):
            self.btn_hw_tab_notes.setChecked(self._home_widgets_mode == "notes")
        if hasattr(self, "btn_hw_tab_parked"):
            self.btn_hw_tab_parked.setChecked(self._home_widgets_mode == "parked")
        if hasattr(self, "home_task_input"):
            _phs = {
                "tasks": "Новая задача…",
                "notes": "Новая заметка или покупка…",
                "parked": "Отложить задачу (Park & Resume)…",
            }
            self.home_task_input.setPlaceholderText(_phs[self._home_widgets_mode])
        if hasattr(self, "btn_home_task_clear"):
            self.btn_home_task_clear.setVisible(self._home_widgets_mode == "tasks")
        self._render_home_widgets_list()

    def _home_widgets_submit(self) -> None:
        if not hasattr(self, "home_task_input"):
            return
        txt = self.home_task_input.text().strip()
        if not txt:
            return
        self.home_task_input.clear()
        if self._home_widgets_mode == "notes":
            self.bus.send({"type": "home.action", "action": "note_add", "text": txt})
        elif self._home_widgets_mode == "parked":
            self.bus.send({"type": "home.action", "action": "park_task", "title": txt})
        else:
            self.bus.send({"type": "home.action", "action": "task_add", "title": txt})

    def _home_widgets_clear_done(self) -> None:
        self.bus.send({"type": "home.action", "action": "tasks_clear_done"})

    def _home_weather_refresh(self) -> None:
        city = self.home_weather_city.text().strip() if hasattr(self, "home_weather_city") else ""
        if hasattr(self, "home_weather_lab"):
            self.home_weather_lab.setText("Обновляю погоду…")
        self.bus.send({"type": "home.action", "action": "weather", "city": city, "force": True})

    def _home_cleanup_clicked(self) -> None:
        if hasattr(self, "sys_cleanup_lab"):
            self.sys_cleanup_lab.setText("Проверяю временные папки…")
        self.bus.send({"type": "home.action", "action": "cleanup_scan"})

    def _home_reminder_done_clicked(self) -> None:
        items = sorted(self._reminders_cache or [], key=lambda r: float(r.get("due_ts") or 0.0))
        if not items:
            return
        rid = items[0].get("id")
        if rid is not None:
            self.bus.send({"type": "home.action", "action": "reminder_done", "id": int(rid)})

    def _render_home_widgets_list(self) -> None:
        lay = getattr(self, "home_widgets_list_layout", None)
        if lay is None:
            return
        while lay.count():
            it = lay.takeAt(0)
            w = it.widget()
            if w is not None:
                w.hide()
                w.setParent(None)
                w.deleteLater()

        cache = getattr(self, "_home_widgets_cache", {}) or {}
        if hasattr(self, "home_tasks_badge"):
            self.home_tasks_badge.setText(str(cache.get("tasks_summary") or "0 из 0"))

        mode = getattr(self, "_home_widgets_mode", "tasks")
        if mode == "parked":
            items = list(cache.get("parked") or [])
            if not items:
                lbl = QLabel("Отложенных задач пока нет — добавьте выше (Park & Resume).")
                lbl.setObjectName("statLabel")
                lbl.setWordWrap(True)
                lay.addWidget(lbl)
                return
            for entry in items[:6]:
                eid = str(entry.get("id") or "")
                title = str(entry.get("title") or "")
                st = str(entry.get("status") or "parked")
                row_w = QWidget()
                row_w.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Minimum)
                rh = QHBoxLayout(row_w)
                rh.setContentsMargins(0, 0, 0, 0)
                rh.setSpacing(6)
                lbl = QLabel(("✓ " if st == "resumed" else "⏸ ") + title)
                lbl.setTextFormat(Qt.PlainText)
                lbl.setObjectName("sysLine")
                lbl.setWordWrap(True)
                lbl.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Minimum)
                if st == "resumed":
                    lbl.setStyleSheet("color: #34d399;")
                lbl.setToolTip(str(entry.get("context") or entry.get("note") or title))
                btn_res = QPushButton()
                _r_ic = _qicon("play")
                if _r_ic is not None:
                    btn_res.setIcon(_r_ic)
                    btn_res.setIconSize(QSize(11, 11))
                else:
                    btn_res.setText(">")
                btn_res.setObjectName("miniGhost")
                btn_res.setCursor(Qt.PointingHandCursor)
                btn_res.setFixedSize(24, 22)
                btn_res.setStyleSheet("padding: 0px;")
                btn_res.setToolTip("Возобновить задачу (Resume)")
                btn_res.clicked.connect(
                    lambda _c=False, item_id=eid: self.bus.send({"type": "home.action", "action": "resume_task", "id": item_id})
                )
                btn_del = QPushButton()
                _d_ic = _qicon("close")
                if _d_ic is not None:
                    btn_del.setIcon(_d_ic)
                    btn_del.setIconSize(QSize(11, 11))
                else:
                    btn_del.setText("×")
                btn_del.setObjectName("miniGhost")
                btn_del.setCursor(Qt.PointingHandCursor)
                btn_del.setFixedSize(22, 22)
                btn_del.setStyleSheet("padding: 0px;")
                btn_del.setToolTip("Удалить")
                btn_del.clicked.connect(
                    lambda _c=False, item_id=eid: self.bus.send({"type": "home.action", "action": "delete_parked", "id": item_id})
                )
                rh.addWidget(lbl, 1)
                rh.addWidget(btn_res, 0, Qt.AlignTop)
                rh.addWidget(btn_del, 0, Qt.AlignTop)
                lay.addWidget(row_w)
            QTimer.singleShot(0, lambda: getattr(self, "_home_left", None) is not None and self._home_left._fit_content_width())
            return

        items = list(cache.get("notes" if mode == "notes" else "tasks") or [])
        if not items:
            lbl = QLabel("Заметок пока нет." if mode == "notes" else "Задач пока нет — добавьте выше.")
            lbl.setObjectName("statLabel")
            lbl.setWordWrap(True)
            lay.addWidget(lbl)
            QTimer.singleShot(0, lambda: getattr(self, "_home_left", None) is not None and self._home_left._fit_content_width())
            return

        for entry in items[:6]:
            eid = str(entry.get("id") or "")
            label = str(entry.get("text" if mode == "notes" else "title") or "")
            done = bool(entry.get("done"))
            row_w = QWidget()
            row_w.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Minimum)
            rh = QHBoxLayout(row_w)
            rh.setContentsMargins(0, 0, 0, 0)
            rh.setSpacing(6)
            cb = QCheckBox("")
            cb.setChecked(done)
            cb.setFixedSize(20, 20)
            cb.setCursor(Qt.PointingHandCursor)
            txt_lbl = QLabel(label)
            txt_lbl.setTextFormat(Qt.PlainText)
            txt_lbl.setWordWrap(True)
            txt_lbl.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Minimum)
            txt_lbl.setCursor(Qt.PointingHandCursor)
            txt_lbl.setObjectName("sysLine")
            if done:
                txt_lbl.setStyleSheet("color: #7e88ad; text-decoration: line-through;")
            txt_lbl.mousePressEvent = lambda _e, box=cb: box.toggle()
            toggle_act = "note_toggle" if mode == "notes" else "task_toggle"
            del_act = "note_delete" if mode == "notes" else "task_delete"
            cb.toggled.connect(
                lambda _c=False, act=toggle_act, item_id=eid: self.bus.send({"type": "home.action", "action": act, "id": item_id})
            )
            btn_del = QPushButton()
            _td_ic = _qicon("close")
            if _td_ic is not None:
                btn_del.setIcon(_td_ic)
                btn_del.setIconSize(QSize(11, 11))
            else:
                btn_del.setText("×")
            btn_del.setObjectName("miniGhost")
            btn_del.setCursor(Qt.PointingHandCursor)
            btn_del.setFixedSize(22, 22)
            btn_del.setStyleSheet("padding: 0px;")
            btn_del.setToolTip("Удалить")
            btn_del.clicked.connect(
                lambda _c=False, act=del_act, item_id=eid: self.bus.send({"type": "home.action", "action": act, "id": item_id})
            )
            rh.addWidget(cb, 0, Qt.AlignTop)
            rh.addWidget(txt_lbl, 1)
            rh.addWidget(btn_del, 0, Qt.AlignTop)
            lay.addWidget(row_w)
        def _refit_home_cards():
            lay.invalidate()
            lay.activate()
            cards = getattr(self, "_home_widgets_cards", []) or []
            if len(cards) > 1:
                tc = cards[1]
                if tc.layout() is not None:
                    tc.layout().invalidate()
                    tc.layout().activate()
                tc.updateGeometry()
            hg = getattr(self, "_home_widgets_grid", None)
            if hg is not None and cards:
                cols = int(hg.property("cols") or 1)
                while hg.count():
                    hg.takeAt(0)
                for idx, card in enumerate(cards):
                    hg.addWidget(card, idx // max(1, cols), idx % max(1, cols))
                hg.invalidate()
                hg.activate()
            if getattr(self, "_home_left", None) is not None:
                c = self._home_left.widget()
                if c is not None and c.layout() is not None:
                    c.layout().invalidate()
                    c.layout().activate()
                self._home_left._fit_content_width()
        _refit_home_cards()
        QTimer.singleShot(0, _refit_home_cards)

    def _apply_home_widgets(self, msg: dict) -> None:
        cache = dict(getattr(self, "_home_widgets_cache", {}) or {})
        for k in ("tasks", "notes", "parked", "tasks_done", "tasks_total", "tasks_summary", "notes_total", "parked_total"):
            if k in msg:
                cache[k] = msg[k]
        if isinstance(msg.get("media"), dict):
            cache["media"] = dict(msg["media"])
        if isinstance(msg.get("weather"), dict):
            cache["weather"] = dict(msg["weather"])
        if isinstance(msg.get("system"), dict):
            cache["system"] = dict(msg["system"])
        if isinstance(msg.get("cleanup"), dict):
            cache["cleanup"] = dict(msg["cleanup"])
        self._home_widgets_cache = cache

        if msg.get("action") in ("resume_task", "resume_parked") and msg.get("ok") and msg.get("summary"):
            try:
                self._toast("Park & Resume", str(msg["summary"]), 5000)
            except Exception:
                pass

        if any(k in msg for k in ("tasks", "notes", "parked", "tasks_summary")):
            self._render_home_widgets_list()

        media = cache.get("media")
        if isinstance(media, dict):
            if hasattr(self, "home_media_title"):
                title = str(media.get("title") or "").strip()
                artist = str(media.get("artist") or "").strip()
                if title and artist:
                    self.home_media_title.setText(f"{artist} — {title}")
                elif title:
                    self.home_media_title.setText(title)
                else:
                    self.home_media_title.setText(str(media.get("status_text") or "Сейчас ничего не играет"))
            if hasattr(self, "home_media_meta"):
                app_s = str(media.get("source_app") or "").strip()
                st_word = "Играет" if media.get("playing") else ("На паузе" if media.get("title") else "Ожидание")
                err_s = str(msg.get("error") or media.get("error") or "").strip()
                if msg.get("action") == "media" and msg.get("ok") is False and err_s:
                    meta = err_s[:120]
                else:
                    meta = f"{st_word}" + (f" · {app_s}" if app_s else "")
                self.home_media_meta.setText(meta)
            if self.island is not None:
                try:
                    self.island.model.set_media(media)
                    self.island.refresh_display()
                except Exception:
                    pass

        act_name = str(msg.get("action") or "")
        if act_name == "reminder_done" and msg.get("ok"):
            self.bus.send({"type": "reminders.list"})
        elif act_name == "keep_awake" and self.island is None and msg.get("summary"):
            self._toast(APP_NAME, str(msg["summary"]), 3000)

        if self.island is not None:
            try:
                if act_name == "volume_step":
                    if msg.get("ok", True) and msg.get("level") is not None:
                        self.island.model.push_hud(
                            "🔊", f"Громкость {int(msg['level'])}%", "Колесо мыши по Островку",
                            ttl_sec=2.0, accent="#d8aff4",
                        )
                    else:
                        error = str(msg.get("error") or msg.get("message") or "Не удалось изменить громкость.")
                        self.island.model.push_hud(
                            "⚠", "Громкость", error[:52],
                            ttl_sec=2.2, accent="#F59E0B",
                        )
                    self.island.refresh_display()
                elif act_name == "brightness_step":
                    if msg.get("ok") and msg.get("level") is not None:
                        self.island.model.push_hud(
                            "☀", f"Яркость {int(msg['level'])}%", "Колесо справа / Shift+колесо",
                            ttl_sec=2.0, accent="#FBBF24",
                        )
                    else:
                        self.island.model.push_hud(
                            "⚠", "Яркость", str(msg.get("error") or "Недоступно")[:52],
                            ttl_sec=2.2, accent="#F59E0B",
                        )
                    self.island.refresh_display()
                elif act_name == "keep_awake":
                    self.island.model.set_keep_awake(
                        bool(msg.get("enabled")),
                        str(msg.get("remaining_str") or ""),
                    )
                elif act_name in ("offline_keep_awake_on", "offline_keep_awake_off"):
                    self.island.model.set_keep_awake(
                        bool(msg.get("enabled", act_name == "offline_keep_awake_on")),
                        str(msg.get("remaining_str") or ""),
                    )
                elif act_name == "app_mixer_set":
                    if not msg.get("ok"):
                        self.island.model.push_hud(
                            "⚠", "Микшер", str(msg.get("error") or "Не удалось изменить звук.")[:85],
                            ttl_sec=3.0, accent="#F59E0B",
                        )
                        self.island.refresh_display()
                    elif not isinstance(msg.get("sessions"), list):
                        self.bus.send({"type": "home.action", "action": "app_mixer_list"})

                if isinstance(msg.get("shelf"), list):
                    self.island.model.set_shelf_items(msg["shelf"])
                if isinstance(msg.get("timers"), list):
                    self.island.model.sync_timers(
                        msg["timers"],
                        finished=msg.get("finished") if isinstance(msg.get("finished"), list) else None,
                    )
                elif isinstance(msg.get("finished"), list):
                    self.island.model.notify_finished_timers(msg["finished"])
                if isinstance(msg.get("telemetry"), dict):
                    self.island.model.set_telemetry(msg["telemetry"])
                if isinstance(msg.get("sessions"), list):
                    self.island.model.set_audio_sessions(msg["sessions"])
                if isinstance(msg.get("clipboard_items"), list):
                    self.island.model.set_clipboard_items(msg["clipboard_items"])
                if isinstance(msg.get("hud"), dict):
                    hd = msg["hud"]
                    self.island.model.push_hud(
                        str(hd.get("badge") or "✦"),
                        str(hd.get("title") or "Ной"),
                        str(hd.get("text") or ""),
                        ttl_sec=float(hd.get("ttl_sec") or 2.4),
                        accent=str(hd.get("accent") or "#d8aff4"),
                    )
                self.island.refresh_display()
            except Exception:
                pass

        weather = cache.get("weather")
        if isinstance(weather, dict) and hasattr(self, "home_weather_lab"):
            self.home_weather_lab.setText(str(weather.get("summary") or "Укажите город или нажмите ↻."))
            w_city = str(weather.get("city") or "").strip()
            if w_city and hasattr(self, "home_weather_city") and not self.home_weather_city.text().strip():
                self.home_weather_city.setText(w_city)

        sys_m = cache.get("system")
        if isinstance(sys_m, dict):
            if hasattr(self, "sys_gpu_lab"):
                gname = sys_m.get("gpu_name")
                gutil = sys_m.get("gpu_util_pct")
                vused = sys_m.get("gpu_vram_used_gb")
                vtot = sys_m.get("gpu_vram_total_gb")
                if gname:
                    util_txt = f" · {gutil:.0f}%" if gutil is not None else ""
                    vram_txt = f" · VRAM {vused:.1f}/{vtot:.1f} ГБ" if (vused is not None and vtot) else ""
                    self.sys_gpu_lab.setText(f"GPU: {gname}{util_txt}{vram_txt}")
                else:
                    self.sys_gpu_lab.setText("GPU: встроенная графика / режим CPU")
            if hasattr(self, "sys_disk_lab") and sys_m.get("disk_free_gb") is not None:
                d_free = float(sys_m.get("disk_free_gb") or 0.0)
                d_tot = sys_m.get("disk_total_gb")
                if d_tot is not None:
                    self.sys_disk_lab.setText(f"Диск: свободно {d_free:.0f} из {float(d_tot):.0f} ГБ")
                else:
                    self.sys_disk_lab.setText(f"Диск: свободно {d_free:.0f} ГБ")
            if hasattr(self, "sys_mood_lab") and sys_m.get("mood_line"):
                self.sys_mood_lab.setText(str(sys_m.get("mood_line")))

        cleanup = cache.get("cleanup")
        if isinstance(cleanup, dict) and hasattr(self, "sys_cleanup_lab"):
            self.sys_cleanup_lab.setText(str(cleanup.get("summary") or ""))

""" Panelavatarpersonamixin feature mixin."""
from __future__ import annotations

import logging

log = logging.getLogger("noah.ui.panel")

from noah import APP_NAME
from pathlib import Path
from PySide6.QtWidgets import QVBoxLayout, QHBoxLayout, QLineEdit, QPushButton, QLabel, QFormLayout, QDialog, QFileDialog
from PySide6.QtCore import QPoint, QTimer, Qt
from noah import config as cfgmod


class _PanelAvatarPersonaMixin:
    """Panel implementation for avatar/persona/island lifecycle."""

    def _open_n8n_setup_dialog(self, detail: str = "") -> None:
        """Дружественное окно настройки n8n вместо красной ошибки при недоступном сервисе."""
        try:
            from noah.actions import n8n as _n8n_mod
        except Exception:
            return
        dlg = QDialog(self)
        dlg.setWindowTitle("Подключение n8n")
        dlg.setMinimumWidth(460)
        lay = QVBoxLayout(dlg)
        info = QLabel(
            str(detail or "").strip()
            or "Локальный сервис n8n сейчас не отвечает. Укажите адрес и API-ключ, "
               "либо запустите установленный n8n CLI или контейнер Docker."
        )
        info.setWordWrap(True)
        lay.addWidget(info)
        form = QFormLayout()
        cur_cfg = (cfgmod.load().get("n8n") or {})
        ed_url = QLineEdit(str(cur_cfg.get("base_url") or "http://127.0.0.1:5678"))
        ed_key = QLineEdit(str(cur_cfg.get("api_key") or ""))
        ed_key.setEchoMode(QLineEdit.Password)
        ed_key.setPlaceholderText("необязательно для локального n8n без авторизации")
        form.addRow("Адрес n8n (URL):", ed_url)
        form.addRow("API-ключ:", ed_key)
        lay.addLayout(form)
        status_lbl = QLabel("")
        status_lbl.setWordWrap(True)
        status_lbl.setTextFormat(Qt.PlainText)
        lay.addWidget(status_lbl)
        btns = QHBoxLayout()
        btn_test = QPushButton("Проверить и сохранить")
        btn_close = QPushButton("Закрыть")
        btn_close.setObjectName("ghost")
        btns.addStretch(1)
        btns.addWidget(btn_test)
        btns.addWidget(btn_close)
        lay.addLayout(btns)

        from queue import Empty, Queue
        from threading import Thread

        results = Queue(maxsize=1)
        timer = QTimer(dlg)
        timer.setInterval(50)

        def _complete_probe() -> None:
            try:
                url, key, ok, reason = results.get_nowait()
            except Empty:
                return
            timer.stop()
            for widget in (btn_test, ed_url, ed_key):
                widget.setEnabled(True)
            if not ok:
                status_lbl.setText(f"Настройки не изменены. {reason}")
                return
            try:
                _n8n_mod.save_config(base_url=url, api_key=key)
                self.cfg = cfgmod.load()
            except Exception:
                status_lbl.setText("Не удалось сохранить настройки n8n.")
                return
            self.bus.send({"type": "config.updated"})
            self._toast(APP_NAME, "n8n подключён и сохранён.", 4000)
            dlg.accept()
            self.bus.send({"type": "quick.run", "name": "n8n", "args": {"action": "workflows"}})

        def _save_and_test() -> None:
            url = ed_url.text().strip() or "http://127.0.0.1:5678"
            key = ed_key.text().strip()
            for widget in (btn_test, ed_url, ed_key):
                widget.setEnabled(False)
            status_lbl.setText("Проверяем доступ к API n8n…")

            def _probe() -> None:
                try:
                    ok, reason = _n8n_mod.probe_connection(url, key)
                except Exception:
                    ok, reason = False, "Не удалось проверить доступ к n8n."
                results.put_nowait((url, key, ok, reason))

            Thread(target=_probe, name="noah-n8n-probe", daemon=True).start()
            timer.start()

        timer.timeout.connect(_complete_probe)
        dlg.finished.connect(timer.stop)
        btn_test.clicked.connect(_save_and_test)
        btn_close.clicked.connect(dlg.reject)
        try:
            dlg.exec()
        finally:
            timer.stop()
            dlg.deleteLater()

    def _speaker_started(self) -> None:
        try:
            self.voice_mouth_busy.emit(True)
        except Exception:
            pass
        self.bus.send({"type": "voice.mouth_start"})

    def _speaker_idle(self) -> None:
        try:
            self.voice_mouth_busy.emit(False)
        except Exception:
            pass
        self.bus.send({"type": "voice.mouth_end"})

    def _on_mouth_busy(self, busy: bool) -> None:
        if self.avatar is not None and hasattr(self.avatar, "set_speaking"):
            self.avatar.set_speaking(bool(busy))
            if busy and getattr(self.avatar, "emotion", "") == "neutral":
                if hasattr(self.avatar, "set_emotion"):
                    self.avatar.set_emotion("happy", duration_s=2.8)
        if self.avatar is not None and hasattr(self.avatar, "set_audio_beat"):
            self.avatar.set_audio_beat(0.55 if busy else 0.0)
        if self.island is not None:
            try:
                self.island.model.set_speaking(bool(busy), 0.72 if busy else 0.0)
                self.island.refresh_display()
            except Exception:
                pass

    def _apply_teach_state(self, msg: dict) -> None:
        """Показать или обновить оверлей пошагового обучения Teach Me + живой фокус на UI."""
        try:
            active = bool(msg.get("active"))
            ov = getattr(self, "_teach_overlay", None)
            if not active:
                if getattr(self, "_teach_expanded_island", False) and self.island is not None:
                    self._teach_expanded_island = False
                    try:
                        if not self.island.model.pinned and hasattr(self.island, "_set_expanded"):
                            self.island._set_expanded(False)
                    except Exception:
                        pass
                if ov is not None:
                    ov.apply_state(msg)
                return
            lang = str(msg.get("lang") or getattr(self, "_ui_lang", "ru") or "ru")
            if ov is None:
                from noah.teach_overlay import create_spotlight_overlay
                ov = create_spotlight_overlay()
                ov.next_requested.connect(
                    lambda: self.bus.send({"type": "teach.action", "action": "next", "lang": getattr(self, "_ui_lang", "ru")})
                )
                ov.prev_requested.connect(
                    lambda: self.bus.send({"type": "teach.action", "action": "prev", "lang": getattr(self, "_ui_lang", "ru")})
                )
                ov.close_requested.connect(
                    lambda: self.bus.send({"type": "teach.action", "action": "stop"})
                )
                self._teach_overlay = ov
            if hasattr(ov, "set_language"):
                ov.set_language(lang)

            cur = dict(msg.get("current") or {})
            step_id = str(cur.get("step_id") or "")
            hint = str(cur.get("target_hint") or "")
            island_tab = str(cur.get("island_tab") or "").strip()
            expand_island = bool(cur.get("expand_island"))

            def _global_rect(w):
                if w is None or not hasattr(w, "isVisible") or not w.isVisible():
                    return None
                try:
                    tl = w.mapToGlobal(QPoint(0, 0))
                    return [int(tl.x()), int(tl.y()), max(40, int(w.width())), max(32, int(w.height()))]
                except Exception:
                    return None

            if hint == "island" or expand_island or island_tab:
                if self.island is None:
                    self._show_island(True)
                isl = self.island
                if isl is not None:
                    try:
                        if island_tab and hasattr(isl, "set_active_tab"):
                            isl.set_active_tab(island_tab)
                        elif island_tab and hasattr(isl.model, "set_active_tab"):
                            isl.model.set_active_tab(island_tab)
                        if expand_island and not getattr(isl, "_expanded", False):
                            self._teach_expanded_island = True
                            if hasattr(isl, "_set_expanded"):
                                isl._set_expanded(True)
                        elif hasattr(isl, "refresh_display"):
                            isl.refresh_display()
                        isl.show()
                        isl.raise_()
                        live_r = _global_rect(isl)
                        if live_r is not None:
                            cur["rect"] = live_r
                    except Exception:
                        pass
            else:
                if getattr(self, "_teach_expanded_island", False) and self.island is not None:
                    self._teach_expanded_island = False
                    try:
                        if not self.island.model.pinned and hasattr(self.island, "_set_expanded"):
                            self.island._set_expanded(False)
                    except Exception:
                        pass
                if self.isVisible():
                    target_w = None
                    try:
                        if step_id == "chat" or hint == "chat_input":
                            self._switch_page(self.PAGE_CHAT)
                            target_w = getattr(self, "input", None)
                        elif step_id == "memory":
                            self._switch_page(self.PAGE_MEMORY)
                            target_w = getattr(self, "sidebar", None)
                        elif step_id in ("settings_island", "qr"):
                            self._switch_page(self.PAGE_SETTINGS)
                            if hasattr(self, "_settings_tabs") and self._settings_tabs is not None:
                                self._settings_tabs.setCurrentIndex(1)
                                target_w = self._settings_tabs
                        elif step_id in ("canvas", "kanban") and hasattr(self, "PAGE_AUTOMATION"):
                            self._switch_page(self.PAGE_AUTOMATION)
                            target_w = getattr(self, "stack", None)
                        elif hint == "sidebar":
                            target_w = getattr(self, "sidebar", None)
                        elif hint == "center":
                            target_w = getattr(self, "stack", None)
                    except Exception:
                        target_w = None
                    live_r = _global_rect(target_w)
                    if live_r is not None:
                        cur["rect"] = live_r

            msg_for_ov = dict(msg)
            msg_for_ov["lang"] = lang
            msg_for_ov["current"] = cur
            ov.apply_state(msg_for_ov)
            try:
                ov.raise_()
            except Exception:
                pass
        except Exception as exc:
            log.debug("teach overlay error: %s", exc)

    def _speaker_emotion(self, emotion: str) -> None:
        try:
            self.voice_avatar_emotion.emit(str(emotion or "neutral"))
        except Exception:
            pass

    def _on_avatar_emotion_gui(self, emotion: str) -> None:
        if self.avatar is not None and hasattr(self.avatar, "set_emotion"):
            self.avatar.set_emotion(str(emotion or "neutral"), duration_s=3.5)

    def _refresh_persona_combo(self, items: list | None = None,
                               active: str | None = None) -> None:
        if not hasattr(self, "cmb_persona"):
            return
        if items is None or active is None:
            try:
                from noah import personas as _personas_mod
                items = _personas_mod.list_personas()
                active = _personas_mod.active_slug()
            except Exception:
                items = items or []
                active = active or ""
        self.cmb_persona.blockSignals(True)
        try:
            self.cmb_persona.clear()
            self.cmb_persona.addItem("По умолчанию (обычный Ной)", "")
            for it in items:
                slug = str(it.get("slug") or "")
                name = str(it.get("name") or slug)
                if slug:
                    self.cmb_persona.addItem(name, slug)
            idx = self.cmb_persona.findData(str(active or ""))
            self.cmb_persona.setCurrentIndex(idx if idx >= 0 else 0)
        finally:
            self.cmb_persona.blockSignals(False)

    def _persona_changed(self, _idx: int) -> None:
        if not hasattr(self, "cmb_persona"):
            return
        slug = str(self.cmb_persona.currentData() or "").strip()
        if slug:
            self.bus.send({"type": "persona.set", "slug": slug})
        else:
            self.bus.send({"type": "persona.off"})

    def _persona_import(self) -> None:
        try:
            path, _ = QFileDialog.getOpenFileName(
                self,
                "Импорт карточки персонажа",
                str(Path.home()),
                "Карточки персонажей (*.json *.png);;Все файлы (*)",
            )
        except Exception:
            path = ""
        if path:
            self.bus.send({"type": "persona.import", "path": path})

    def _persona_off(self) -> None:
        self.bus.send({"type": "persona.off"})

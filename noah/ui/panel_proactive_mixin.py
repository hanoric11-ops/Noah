""" Panelproactivemixin feature mixin."""
from __future__ import annotations

from noah import APP_NAME
from PySide6.QtWidgets import QPushButton
from PySide6.QtCore import Qt, QSize
from noah.ui.icons import followup_label
from noah.ui.panel_helpers import _qicon
from noah import i18n as i18nmod


class _PanelProactiveMixin:
    """Panel implementation for chat, proactive UI, and session workflows."""

    def _set_chat_followups(self, items: list | None) -> None:
        """Показать или скрыть контекстные проактивные кнопки продолжения диалога."""
        if not hasattr(self, "chat_followups_bar") or not hasattr(self, "chat_followups_flow"):
            return
        self._followup_buttons = []
        while self.chat_followups_flow.count():
            it = self.chat_followups_flow.takeAt(0)
            w = it.widget() if it is not None else None
            if w is not None:
                w.hide()
                w.deleteLater()

        allowed = bool(((self.cfg.get("companion_life") or {}).get("proactive_chat_followups", True)))
        clean = [x for x in (items or []) if isinstance(x, dict) and x.get("label") and x.get("prompt")]
        if not allowed or not clean:
            self.chat_followups_bar.setVisible(False)
            return

        for entry in clean[:3]:
            label, name = followup_label(str(entry["label"]))
            icon = _qicon(name) if name else None
            lbl = label if len(label) <= 32 else label[:31].rstrip() + "…"
            pr = str(entry["prompt"])
            b = QPushButton(lbl)
            b.setObjectName("heroChipBtn")
            if icon is not None:
                b.setIcon(icon)
                b.setIconSize(QSize(13, 13))
            b.setCursor(Qt.PointingHandCursor)
            b.setAccessibleName(label)
            b.setToolTip(self._aurora_text("aurora.followup_insert") + "\n" + pr[:180])
            b.clicked.connect(lambda _=False, prompt=pr: self._stage_aurora_followup(prompt))
            self.chat_followups_flow.addWidget(b)
            self._followup_buttons.append(b)
        self.chat_followups_bar.setVisible(True)

    def _stage_aurora_followup(self, prompt: str) -> None:
        prompt = " ".join(str(prompt).split())
        if not prompt:
            return
        draft = self.input.text()
        # Move to the end rather than replacing the current selection.
        self.input.end(False)
        separator = " " if draft and not draft[-1].isspace() else ""
        self.input.insert(separator + prompt)
        self.input.setFocus(Qt.ShortcutFocusReason)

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

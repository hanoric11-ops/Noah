"""Panel navigation home feature mixin.

Methods operate on the shared Panel instance; public UI and bus contracts stay
owned by the facade while implementation is grouped by responsibility."""
from __future__ import annotations

from noah import APP_NAME, BASE_DIR, RESOURCE_DIR, __version__

from noah.ui.theme import (
    ACCENT,
    ACCENT_2,
    ACCENT_LIGHT,
    ACCENT_TEXT,
    BG0,
    BG1,
    BG2,
    BG3,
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

from noah.ui.panel_helpers import (
    _EDGE_M, _edge_flags, _ht_code, greet_word, make_tray_icon, sphere_pixmap,
    FlowLayout, _qicon, _WheelGuard, _fit_combo_popup, _no_wheel,
    _LazyRequests, requests, STATE_LABELS, RISK_LABELS,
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

from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtCore import (Qt, Signal, QObject, QTimer, QPoint, QEvent, QUrl,
                            QDir, QRect, QPointF, QRectF, QSize, QStandardPaths)

from noah.ui.panel_components import AuroraHistoryDelegate, AuroraModelCombo, AuroraTranscript
from noah.ui.panel_components import (
    _AdaptiveScrollArea, Backdrop, CursorGlow, NotificationBubble, TitleBar,
    _KeyTestWorker, _ModelPickWorker, BusBridge,
)

from noah import config as cfgmod

from noah import i18n as i18nmod

import os

import psutil

import time

from noah.ui import tooltips as ui_tooltips
import logging
log = logging.getLogger("noah.ui.panel")

class _PanelNavigationHomeMixin:
    """Implementation slice composed into :class:`noah.ui.panel.Panel`."""

    def _key_help_dialog(self) -> None:
        """«Как получить бесплатный ключ» — пошагово, с кликабельными ссылками."""
        dlg = QDialog(self)
        dlg.setWindowTitle("Как получить бесплатный API-ключ")
        dlg.resize(640, 520)
        v = QVBoxLayout(dlg)
        tb = QTextBrowser()
        tb.setOpenExternalLinks(True)
        tb.setHtml(
            "<h3>Бесплатные ключи — за две минуты</h3>"
            "<p><b>Вариант 1 · BigModel (open.bigmodel.cn) — лучший для GLM</b><br>"
            "1. Откройте <a href='https://open.bigmodel.cn'>open.bigmodel.cn</a> и "
            "зарегистрируйтесь (номер телефона).<br>"
            "2. Слева «API Keys» → "
            "<a href='https://open.bigmodel.cn/usercenter/apikeys'>usercenter/apikeys</a> "
            "→ создать ключ. ВАЖНО: это обычный раздел API, НЕ «GLM Coding Plan» — "
            "ключи Coding Plan с обычным API не работают (отсюда и «код 1113»).<br>"
            "3. Скопируйте ключ (32 знака) → в Ное: провайдер «glm_bigmodel», вставьте "
            "ключ → «Проверить». Модели glm-4.7-flash и glm-4.5-flash там бесплатны — "
            "«Подобрать» найдёт их сама.</p>"
            "<p><b>Вариант 2 · OpenRouter</b><br>"
            "1. Войдите на <a href='https://openrouter.ai'>openrouter.ai</a> → "
            "<a href='https://openrouter.ai/settings/keys'>Settings → Keys</a> → Create Key.<br>"
            "2. Ключ sk-or-… вставьте в Ное, провайдер «openrouter». Бесплатная модель — "
            "z-ai/glm-4.5-air:free (кнопка «Подобрать» подставит сама).</p>"
            "<p><b>Вариант 3 · Groq — самый щедрый бесплатный лимит</b><br>"
            "1. <a href='https://console.groq.com/keys'>console.groq.com/keys</a> → "
            "Create API Key (ключ gsk_…).<br>"
            "2. Провайдер «groq» — модель подберётся сама.</p>"
            "<p><b>Почему «код 1113 / недостаточно баланса»?</b> Ваш ключ создан в разделе "
            "GLM Coding Plan (подписка для программирования) — эти ключи обслуживают только "
            "Claude Code и подобные инструменты, а не обычный API. Создайте ключ в обычном "
            "разделе (вариант 1) — и всё заработает бесплатно.</p>"
        )
        v.addWidget(tb, 1)
        row = QHBoxLayout()
        row.addStretch(1)
        close = QPushButton("Понятно")
        close.setCursor(Qt.PointingHandCursor)
        close.clicked.connect(dlg.accept)
        row.addWidget(close)
        v.addLayout(row)
        dlg.exec()

    def _build_stack(self) -> QWidget:
        wrap = QWidget()
        wv = QVBoxLayout(wrap)
        wv.setContentsMargins(0, 0, 0, 0)
        wv.setSpacing(0)

        self._subtab_bar = QFrame()
        self._subtab_bar.setObjectName("subtabBar")
        self._subtab_layout = QHBoxLayout(self._subtab_bar)
        self._subtab_layout.setContentsMargins(18, 8, 18, 8)
        self._subtab_layout.setSpacing(6)
        self._subtab_buttons: list[QPushButton] = []
        self._subtab_cur_hub: int | None = None
        self._subtab_bar.hide()
        wv.addWidget(self._subtab_bar)

        self.stack = QStackedWidget()
        self.stack.addWidget(self._home_page())       # 0
        self.stack.addWidget(self._chat_page())       # 1
        self.stack.addWidget(self._remind_page())     # 2
        self.stack.addWidget(self._memory_page())     # 3
        self.stack.addWidget(self._actions_page())    # 4
        self.stack.addWidget(self._settings_page())   # 5
        self.stack.addWidget(self._log_page())        # 6
        # v0.9.0 «Личный Ной»: новые личные разделы
        self.stack.addWidget(self._users_page())      # 7
        self.stack.addWidget(self._contacts_page())   # 8
        self.stack.addWidget(self._skills_page())     # 9
        self.stack.addWidget(self._projects_page())   # 10
        self.stack.addWidget(self._files_page())      # 11
        self.stack.addWidget(self._mind_page())       # 12 «Разум»
        self.stack.addWidget(self._studio_page())     # 13 «Студия»
        self.stack.addWidget(self._appgen_page())     # 14 «Приложения»
        self.stack.addWidget(self._archmap_page())    # 15 «Архитектура»
        self.stack.addWidget(self._security_page())   # 16 «Безопасность»
        self.stack.addWidget(self._automation_page()) # 17 «Авто и Офис»
        self.stack.addWidget(self._search_agents_page())  # 18 «Поиск и Агенты»
        self.stack.addWidget(self._mind_pro_page())   # 19 «Разум PRO»
        self.stack.addWidget(self._avatar_page())     # 20 «Персонаж»
        self.stack.addWidget(self._support_page())    # 21 «Поддержка»
        self.stack.addWidget(QWidget())  # 22: legacy Aurora route, delegated to PAGE_CHAT
        self.stack.addWidget(self._build_aurora_tools_page())  # 23
        wv.addWidget(self.stack, 1)
        return wrap

    def _refresh_subtab_bar(self, idx: int) -> None:
        if not hasattr(self, "_subtab_bar"):
            return
        sidebar = getattr(self, "_sidebar_widget", None)
        if sidebar is not None and sidebar.isHidden():
            self._subtab_bar.hide()
            return
        hub_map = getattr(self, "_page_to_hub", {})
        subs_map = getattr(self, "_hub_subpages", {})
        hub = hub_map.get(idx, idx)
        subs = subs_map.get(hub) or []
        if len(subs) <= 1:
            self._subtab_bar.hide()
            return
        if self._subtab_cur_hub != hub:
            self._subtab_cur_hub = hub
            while self._subtab_layout.count():
                item = self._subtab_layout.takeAt(0)
                w = item.widget()
                if w is not None:
                    w.hide()
                    w.setParent(None)
                    w.deleteLater()
            self._subtab_buttons = []
            for pid, picon, plbl in subs:
                sb = QPushButton(plbl)
                sb.setObjectName("subtab")
                sb.setCheckable(True)
                sb.setProperty("page", pid)
                sb.setCursor(Qt.PointingHandCursor)
                _ic = _qicon(picon)
                if _ic is not None:
                    sb.setIcon(_ic)
                    sb.setIconSize(QSize(15, 15))
                sb.clicked.connect(lambda _=False, i=pid: self._switch_page(i))
                self._subtab_layout.addWidget(sb)
                self._subtab_buttons.append(sb)
            self._subtab_layout.addStretch(1)
        for sb in self._subtab_buttons:
            sb.setChecked(int(sb.property("page") or 0) == idx)
        self._subtab_layout.activate()
        self._subtab_bar.updateGeometry()
        self._subtab_bar.show()
        self._subtab_bar.update()

    def _switch_page(self, idx: int) -> None:
        if not 0 <= idx < self.stack.count():
            return
        welcome = idx == self.PAGE_AURORA
        unified = getattr(self, "_aurora_dialogue_view", None) is not None
        if unified and idx in (self.PAGE_AURORA, self.PAGE_CHAT):
            idx = self.PAGE_CHAT
            self._set_aurora_dialogue(welcome)
        if idx != self.PAGE_SETTINGS and getattr(self, "_settings_revealed", None) is not None:
            self._dismiss_settings_reveal()
        self.stack.setCurrentIndex(idx)
        self._sync_aurora_navigation(idx)
        self._remember_aurora_tool(idx)
        backdrop = getattr(self, "_aurora_backdrop", None)
        if backdrop is not None:
            backdrop.set_aurora_section(welcome=welcome, dialogue=idx == self.PAGE_CHAT)
        titlebar = getattr(self, "titlebar", None)
        if titlebar is not None:
            titlebar.set_aurora_landing(idx == self.PAGE_CHAT and unified)
        hub = getattr(self, "_page_to_hub", {}).get(idx, idx)
        for b in self.nav_buttons:
            b.setChecked(int(b.property("page") or 0) == hub)
        self._refresh_subtab_bar(idx)
        prev = getattr(self, "_avp_preview", None)
        if prev is not None and hasattr(prev, "set_paused"):
            prev.set_paused(idx != self.PAGE_AVATAR)
        if idx == self.PAGE_HOME:
            self.bus.send({"type": "stats.get"})
            self.bus.send({"type": "home.action", "action": "snapshot"})
            self._refresh_home()
            self._reflow_home_outer()
            self._reflow_home_grids()
        elif idx == self.PAGE_REMIND:
            self.bus.send({"type": "reminders.list"})
            self.bus.send({"type": "notifications.list"})
        elif idx == self.PAGE_ACTIONS:
            self.bus.send({"type": "actions.list"})
        elif idx == self.PAGE_LOG:
            if hasattr(self, "log_view") and not self.log_view.toPlainText().strip():
                self._load_journal_into_view()
        elif idx == self.PAGE_CHAT:
            self._sessions_refresh.start()
        elif idx == self.PAGE_USERS:
            self._refresh_users()
        elif idx == self.PAGE_CONTACTS:
            self.bus.send({"type": "personal.list", "kind": "contacts"})
        elif idx == self.PAGE_SKILLS:
            self.bus.send({"type": "personal.list", "kind": "skills"})
            self.bus.send({"type": "skills.plugins"})
            self._load_system_skills()
        elif idx == self.PAGE_PROJECTS:
            self.bus.send({"type": "personal.list", "kind": "projects"})
        elif idx == self.PAGE_MEMORY:
            self.bus.send({"type": "personal.list", "kind": "prefs"})
            self.bus.send({"type": "mind.action", "action": "what_i_know"})
            self.bus.send({"type": "stats.get"})
            self._reflow_memory_grids()
        elif idx == self.PAGE_FILES:
            self.bus.send({"type": "files.status"})
            if self.files_search.text().strip():
                self.bus.send({"type": "files.search",
                               "query": self.files_search.text().strip(),
                               "current_dir": self.fs_address.text().strip()})
        elif idx == self.PAGE_MIND:
            self._refresh_mind()
        elif idx == self.PAGE_STUDIO:
            self.bus.send({"type": "studio.action", "action": "status"})
        elif idx == self.PAGE_APPGEN:
            self.bus.send({"type": "appgen.action", "action": "list"})
        elif idx == self.PAGE_ARCHMAP:
            self.bus.send({"type": "archmap.action", "action": "status"})
        elif idx == self.PAGE_SECURITY:
            self.bus.send({"type": "security.action", "action": "status"})
        elif idx == self.PAGE_AUTOMATION:
            self.bus.send({"type": "automation.action", "action": "status"})
        elif idx == self.PAGE_SEARCH_AGENTS:
            self.bus.send({"type": "search_agents.action", "action": "browser_status"})
        elif idx == self.PAGE_MIND_PRO:
            self.bus.send({"type": "mind_pro.action", "action": "status"})
        elif idx == self.PAGE_AVATAR:
            self._refresh_avatar_page()
        elif idx == self.PAGE_SUPPORT:
            self._refresh_support_page()
        elif idx == self.PAGE_SETTINGS:
            self.bus.send({"type": "relay.status"})
        elif idx == getattr(self, "PAGE_AURORA_TOOLS", -1):
            self._aurora_tools_classic.setChecked(not self._sidebar_widget.isHidden())
            self._aurora_tools_controls.setChecked(not self._command_dock.isHidden())
            self._filter_aurora_tools(self._aurora_tools_search.text())
        if getattr(self, "_ui_lang", "ru") == "ru":
            try:
                _ptitle = dict(getattr(self, "PAGE_LABELS", ()) or ()).get(idx, "")
                ui_tooltips.apply_tooltips_to_tree(self.stack.widget(idx), page_title=str(_ptitle))
                if getattr(self, "_subtab_bar", None) is not None:
                    ui_tooltips.apply_tooltips_to_tree(self._subtab_bar, page_title=str(_ptitle))
            except Exception:
                pass






















    def _apply_translator_result(self, msg: dict) -> None:
        try:
            if getattr(self, "_translator_popup", None) is None:
                from noah.screen_translator import create_translation_popup
                pop = create_translation_popup()
                pop.refresh_requested.connect(lambda l: self._translate_screen_clicked(l, choose_region=False))
                if hasattr(pop, "region_requested"):
                    pop.region_requested.connect(lambda l: self._translate_screen_clicked(l, choose_region=True))
                pop.speak_requested.connect(
                    lambda t: self.speaker.say(t, force=True) if (self.speaker is not None and t) else None
                )
                self._translator_popup = pop
            self._translator_popup.set_result(msg)
        except Exception as exc:
            txt = str(msg.get("translated_text") or msg.get("source_text") or msg.get("error") or "")
            if txt:
                self._show_banner("Экранный переводчик", txt[:320], 9000)
            log.debug("translator popup fallback: %s", exc)

    def _open_quick_palette(self) -> None:
        try:
            if getattr(self, "_quick_palette", None) is None:
                from noah.quick_palette import create_quick_palette_widget
                self._quick_palette = create_quick_palette_widget(self._execute_palette_cmd)
            self._quick_palette.open_centered()
        except Exception as exc:
            log.debug("quick palette error: %s", exc)
            self._focus_search()

    def _execute_palette_cmd(self, cmd: dict) -> None:
        cid = str(cmd.get("id") or "")
        payload = cmd.get("payload") if isinstance(cmd.get("payload"), dict) else {}
        if cid and cid not in ("calc.result", "chat.ask"):
            self.bus.send({"type": "palette.action", "action": "record", "command_id": cid})
        kind = str(payload.get("kind") or "")
        if kind == "copy":
            txt = str(payload.get("text") or "")
            if txt:
                cb = QApplication.clipboard()
                if cb is not None:
                    cb.setText(txt)
                    self._toast("Палитра команд", f"Скопировано: {txt}", 3000)
            return
        if kind == "nav":
            attr = str(payload.get("page") or "")
            idx = getattr(self, attr, None)
            if isinstance(idx, int):
                self._switch_page(idx)
            return
        if kind == "ui":
            uc = str(payload.get("cmd") or "")
            if uc == "dictate":
                self._dictate_clicked("active_window")
            elif uc == "translate_screen":
                self._translate_screen_clicked(getattr(self, "_ui_lang", "ru"))
            elif uc == "open_viewer":
                self._open_review_viewer()
            elif uc == "shortcut_cheatsheet":
                self._open_shortcut_cheatsheet()
            elif uc == "help_mode":
                self._toggle_help_mode()
            elif uc == "island_pin":
                if self.island is None:
                    self._show_island(True)
                    if self.island is not None:
                        if hasattr(self, "cb_island"):
                            self.cb_island.blockSignals(True)
                            self.cb_island.setChecked(True)
                            self.cb_island.blockSignals(False)
                        self._on_island_settings_changed({"island_enabled": True})
                if self.island is not None:
                    self.island._toggle_pin()
            elif uc == "island_minimal":
                if self.island is None:
                    self._show_island(True)
                    if self.island is not None and hasattr(self, "cb_island"):
                        self.cb_island.blockSignals(True)
                        self.cb_island.setChecked(True)
                        self.cb_island.blockSignals(False)
                if self.island is not None:
                    nxt = not bool(self.island.model.minimal_mode)
                    self.island.model.set_minimal_mode(nxt)
                    self._on_island_settings_changed({"island_enabled": True, "island_minimal": nxt})
                    self.island.refresh_display()
            elif uc == "island_pet":
                if self.island is None:
                    self._show_island(True)
                    if self.island is not None and hasattr(self, "cb_island"):
                        self.cb_island.blockSignals(True)
                        self.cb_island.setChecked(True)
                        self.cb_island.blockSignals(False)
                if self.island is not None:
                    nxt = not bool(self.island.model.pet_enabled)
                    self.island.model.set_pet_enabled(nxt)
                    self._on_island_settings_changed({"island_enabled": True, "island_pet": nxt})
                    self.island.refresh_display()
            elif uc == "color_picker":
                self._island_pick_color()
            return
        if kind == "action":
            self.bus.send({
                "type": "quick.run",
                "name": str(payload.get("name") or ""),
                "args": dict(payload.get("args") or {}),
            })
            return
        if kind == "bus":
            bmsg = dict(payload.get("msg") or {})
            if bmsg:
                if bmsg.get("type") == "teach.action" and not bmsg.get("lang"):
                    bmsg["lang"] = getattr(self, "_ui_lang", "ru")
                self.bus.send(bmsg)
            return
        if kind == "chat":
            qtxt = str(payload.get("text") or "").strip()
            if qtxt:
                self._switch_page(self.PAGE_CHAT)
                if hasattr(self, "input") and self.input is not None:
                    self.input.setText(qtxt)
                    self._send()
                elif hasattr(self, "chat_in"):
                    self.chat_in.setPlainText(qtxt)
                    self._send()

    def _send_review_to_chat(self, text: str, attachments: list[str] | None = None) -> None:
        self._switch_page(self.PAGE_CHAT)
        if attachments:
            self._add_attachments([str(p) for p in attachments if p])
        qtxt = str(text or "").strip()
        if qtxt and hasattr(self, "input") and self.input is not None:
            self.input.setText(qtxt)
            self._send()
        elif attachments:
            self._send()

    def _open_review_viewer(
        self,
        path: str | Path | None = None,
        image_path: str | Path | None = None,
    ) -> None:
        try:
            from noah.ui.artifact_viewer import InteractiveReviewViewer
            target_path = path or (self._last_artifact_path or None)
            dlg = InteractiveReviewViewer(
                self,
                initial_path=target_path,
                initial_image=image_path,
                on_send_to_chat=self._send_review_to_chat,
            )
            self._review_viewer = dlg
            dlg.show()
            dlg.raise_()
            dlg.activateWindow()
        except Exception as exc:
            log.debug("review viewer open error: %s", exc)
            self._toast("Просмотрщик", f"Не удалось открыть просмотрщик: {exc}", 4000)

    def _open_shortcut_cheatsheet(self) -> None:
        try:
            from noah.ui.artifact_viewer import ShortcutCheatsheetDialog
            dlg = ShortcutCheatsheetDialog(self)
            dlg.exec()
        except Exception as exc:
            log.debug("shortcut cheatsheet error: %s", exc)

    def _toggle_help_mode(self) -> None:
        try:
            from noah.ui.artifact_viewer import ScreenHelpController
            if self._help_controller is None:
                self._help_controller = ScreenHelpController(
                    self,
                    toggle_button=getattr(self.titlebar, "help_btn", None),
                )
            active = self._help_controller.toggle()
            if active:
                self._toast(
                    "Режим подсказок",
                    "Кликните по любому элементу окна, чтобы узнать зачем он (Esc — выход).",
                    4500,
                )
        except Exception as exc:
            log.debug("help mode error: %s", exc)

    @property
    def _ss_watching_val(self) -> bool:
        return bool(getattr(self, "_ss_watching_v", False))

    @property
    def _ss_interval_val(self) -> int:
        return int(getattr(self, "_ss_interval_v", 20))

    @property
    def _brain_name(self) -> str:
        return str(getattr(self, "_brain_v", "подключение…"))

    def _reflow_aurora_chat_actions(self, width: int, *, translated: bool = False) -> None:
        buttons = getattr(self, "_aurora_chat_action_buttons", ())
        if not buttons:
            return
        scale = max(.8, self._ui_scale / 100)
        # Estimate the expanded row from actual translated text metrics.  Do
        # not measure the currently elided combo or icon-only buttons: that
        # would make a resize alternate between compact and full layouts.
        history = self._aurora_history_toggle
        expanded_width = (history.fontMetrics().horizontalAdvance(history.text())
                          + round(280 * scale) + round(90 * scale))
        for button, key in buttons:
            if button.isHidden():
                continue
            expanded_width += (button.fontMetrics().horizontalAdvance(self._aurora_text(key))
                               + round((56 if not button.icon().isNull() else 34) * scale))
        compact = width < max(round(850 * scale), expanded_width)
        if (self._aurora_chat_compact == compact and self._aurora_chat_action_scale == scale
                and not translated):
            return
        self._aurora_chat_compact = compact
        self._aurora_chat_action_scale = scale
        for button, key in buttons:
            label = self._aurora_text(key)
            button.setAccessibleName(label)
            if button in (self._aurora_transcript_trigger, self._aurora_chat_options, self._aurora_new_chat):
                shortcut = {self._aurora_transcript_trigger: "Ctrl+F",
                            self._aurora_new_chat: "Ctrl+N"}.get(button)
                button.setToolTip(f"{label} ({shortcut})" if shortcut else label)
            icon_only = compact and not button.icon().isNull()
            if button.property("auroraCompact") != icon_only:
                button.setProperty("auroraCompact", icon_only)
                button.style().unpolish(button)
                button.style().polish(button)
            size = round((18 if compact else 16) * scale)
            button.setIconSize(QSize(size, size))
            button.setMinimumHeight(round(36 * scale))
            button.setMinimumWidth(round(40 * scale) if icon_only else 0)
            button.setMaximumWidth(round(40 * scale) if icon_only else 16777215)
            button.setText("" if icon_only else label)
        self.chat_model_cb.setMaximumWidth(round((182 if compact else 280) * scale))
        self.chat_model_cb.setMinimumHeight(round(36 * scale))
        history.setMinimumHeight(round(36 * scale))

    def _sync_aurora_new_chat_button(self, history_shown: bool) -> None:
        self._aurora_new_chat.setVisible(not history_shown)
        self._reflow_aurora_chat_actions(self._chat_panel.width())

    def _resize_aurora_send_button(self) -> None:
        scale = max(.8, min(1.4, self._ui_scale / 100))
        welcome = bool(getattr(self, "_aurora_welcome", False))
        height = round(42 * scale)
        # Qt drops the rounded outline when a radius no longer fits a
        # fixed-width control. Scale both sides of the welcome button.
        self.send_btn.setMaximumWidth(height if welcome else 16777215)
        self.send_btn.setMinimumWidth(height if welcome else round(96 * scale))
        self.send_btn.setFixedHeight(height)
        size = round(16 * scale)
        self.send_btn.setIconSize(QSize(size, size))

    def _resize_aurora_composer(self) -> None:
        scale = max(.8, min(1.4, self._ui_scale / 100))
        height = round(42 * scale)
        for button in (self.attach_btn, self.dictate_chat_btn):
            button.setFixedSize(round(44 * scale), height)
            icon = round(18 * scale)
            button.setIconSize(QSize(icon, icon))
        self.input.setMinimumWidth(round(140 * scale))
        self.input.setFixedHeight(height)
        self._aurora_followup_close.setFixedSize(round(24 * scale), round(24 * scale))
        find_size = round(16 * scale)
        for button in (self._aurora_transcript_previous, self._aurora_transcript_next,
                       self._aurora_transcript_close, self._aurora_followup_close):
            button.setIconSize(QSize(find_size, find_size))
        self._resize_aurora_send_button()
        self.cancel_btn.setMinimumWidth(round(78 * scale))
        self.cancel_btn.setFixedHeight(height)
        icon = round(16 * scale)
        self.cancel_btn.setIconSize(QSize(icon, icon))
        for button in getattr(self, "_aurora_buttons", {}).values():
            icon = round(22 * scale)
            button.setIconSize(QSize(icon, icon))

    def _add_aurora_transcript_actions(self, menu: QMenu) -> None:
        transcript_actions = []
        for key, handler in (("aurora.export_copy", self._copy_aurora_transcript),
                             ("aurora.export_save", self._save_aurora_transcript)):
            action = menu.addAction(self._aurora_text(key))
            self._reg_i18n(action, key)
            action.triggered.connect(handler)
            transcript_actions.append(action)

        def update_actions() -> None:
            available = any(self._aurora_export_records())
            for action in transcript_actions:
                action.setEnabled(available)

        menu.aboutToShow.connect(update_actions)

    def _build_aurora_transcript_search(self, parent: QWidget) -> QFrame:
        bar = QFrame(parent)
        bar.setObjectName("auroraToolGroup")
        row = QHBoxLayout(bar)
        row.setContentsMargins(8, 6, 8, 6)
        row.setSpacing(6)
        search = QLineEdit()
        key = "aurora.transcript_search"
        search.setPlaceholderText(self._aurora_text(key))
        search.setClearButtonEnabled(True)
        self._reg_i18n(search, key, "placeholder")
        self._reg_i18n(search, key, "accessible")
        search.setAccessibleName(self._aurora_text(key))
        self._aurora_transcript_query = search
        row.addWidget(search, 1)
        key = "aurora.transcript_no_match"
        self._aurora_transcript_no_match = self._reg_i18n(QLabel(self._aurora_text(key)), key)
        self._aurora_transcript_no_match.setObjectName("pageSub")
        row.addWidget(self._aurora_transcript_no_match)
        self._aurora_transcript_counter = QLabel()
        self._aurora_transcript_counter.setObjectName("auroraToolCount")
        row.addWidget(self._aurora_transcript_counter)
        for name, symbol, key, callback in (
            ("previous", "↑", "aurora.transcript_previous",
             lambda: self._refresh_aurora_transcript_search(reveal=True, step=-1)),
            ("next", "↓", "aurora.transcript_next",
             lambda: self._refresh_aurora_transcript_search(reveal=True, step=1)),
            ("close", "×", "aurora.transcript_close", self._close_aurora_transcript_search),
        ):
            button = QPushButton(symbol)
            button.setObjectName("auroraChatControl")
            icon = _qicon({"previous": "chevron-up", "next": "chevron-down", "close": "close"}[name])
            if icon is not None:
                button.setText("")
                button.setIcon(icon)
            button.setMinimumWidth(40)
            button.setAccessibleName(self._aurora_text(key))
            button.setToolTip(self._aurora_text(key))
            self._reg_i18n(button, key, "accessible")
            self._reg_i18n(button, key, "tooltip")
            button.clicked.connect(callback)
            setattr(self, f"_aurora_transcript_{name}", button)
            row.addWidget(button)
        self._aurora_transcript_position = None
        self._aurora_transcript_match_cache = None
        self._aurora_transcript_find = bar
        search.textChanged.connect(self._aurora_transcript_query_changed)
        search.returnPressed.connect(lambda: self._refresh_aurora_transcript_search(reveal=True, step=1))
        escape = QShortcut(Qt.Key_Escape, bar)
        escape.setContext(Qt.WidgetWithChildrenShortcut)
        escape.activated.connect(self._close_aurora_transcript_search)
        for key, step in (("F3", 1), ("Shift+F3", -1)):
            shortcut = QShortcut(QKeySequence(key), bar)
            shortcut.setContext(Qt.WidgetWithChildrenShortcut)
            shortcut.activated.connect(lambda direction=step:
                                       self._refresh_aurora_transcript_search(reveal=True, step=direction))
        find = QShortcut(QKeySequence.StandardKey.Find, parent)
        find.setContext(Qt.WidgetWithChildrenShortcut)
        find.activated.connect(self._focus_aurora_transcript_search)
        bar.hide()
        return bar

    def _chat_page(self) -> QWidget:
        w = QWidget()
        h = QHBoxLayout(w)
        h.setContentsMargins(18, 12, 18, 10)
        h.setSpacing(16)

        side = QFrame()
        side.setObjectName("auroraHistory")
        side.setMinimumWidth(168)
        side.setMaximumWidth(228)
        self.chat_side = side
        sv = QVBoxLayout(side)
        sv.setContentsMargins(12, 14, 12, 12)
        sv.setSpacing(8)
        new_btn = QPushButton("Новый диалог")
        _nb_ic = _qicon("message")
        if _nb_ic is not None:
            new_btn.setIcon(_nb_ic)
            new_btn.setIconSize(QSize(16, 16))
        new_btn.setCursor(Qt.PointingHandCursor)
        new_btn.clicked.connect(self._start_aurora_new_chat)
        new_btn.setToolTip("Ctrl+N")
        self._reg_i18n(new_btn, "chat.new_btn", "text")
        sv.addWidget(new_btn)
        cap = QLabel("ИСТОРИЯ ДИАЛОГОВ")
        cap.setObjectName("auroraHistoryHeading")
        self._reg_i18n(cap, "chat.history_group", "text")
        history_header = QHBoxLayout()
        cap.setWordWrap(True)
        history_header.addWidget(cap, 1)
        self._aurora_history_count = QLabel()
        self._aurora_history_count.setObjectName("auroraHistoryCount")
        self._aurora_history_count.hide()
        history_header.addWidget(self._aurora_history_count, 0, Qt.AlignVCenter)
        sv.addLayout(history_header)
        search = QLineEdit()
        key = "chat.history_search"
        search.setPlaceholderText(self._aurora_text(key))
        search.setAccessibleName(search.placeholderText())
        self._reg_i18n(search, key, "placeholder")
        self._reg_i18n(search, key, "accessible")
        search.setClearButtonEnabled(True)
        self._aurora_history_search = search
        sv.addWidget(search)
        empty = self._reg_i18n(QLabel(), "chat.history_no_match")
        empty.setObjectName("navGroup")
        empty.setWordWrap(True)
        empty.setText(self._aurora_text("chat.history_no_match"))
        empty.hide()
        self._aurora_history_no_match = empty
        sv.addWidget(empty)
        key = "aurora.history_empty"
        self._aurora_history_empty = self._reg_i18n(QLabel(self._aurora_text(key)), key)
        self._aurora_history_empty.setObjectName("pageSub")
        self._aurora_history_empty.setWordWrap(True)
        self._aurora_history_empty.setAlignment(Qt.AlignCenter)
        sv.addWidget(self._aurora_history_empty)
        self.sessions_list = QListWidget()
        self.sessions_list.setItemDelegate(AuroraHistoryDelegate(self.sessions_list))
        self.sessions_list.setUniformItemSizes(True)
        self.sessions_list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.sessions_list.setTextElideMode(Qt.ElideRight)
        self.sessions_list.itemClicked.connect(self._on_session_clicked)
        self.sessions_list.itemActivated.connect(self._on_session_clicked)
        search.textChanged.connect(self._filter_aurora_history)
        search.returnPressed.connect(self._open_filtered_aurora_history)
        escape = QShortcut(Qt.Key_Escape, search)
        escape.setContext(Qt.WidgetShortcut)
        escape.activated.connect(self._leave_aurora_history_search)
        escape_result = QShortcut(Qt.Key_Escape, self.sessions_list)
        escape_result.setContext(Qt.WidgetShortcut)
        escape_result.activated.connect(self._focus_aurora_history)
        for key, last in ((Qt.Key_Down, False), (Qt.Key_Up, True)):
            jump = QShortcut(key, search)
            jump.setContext(Qt.WidgetShortcut)
            jump.activated.connect(lambda end=last: self._focus_aurora_history_result(last=end))
        # v0.19.0: правый клик по диалогу — меню «Удалить диалог»
        self.sessions_list.setContextMenuPolicy(Qt.CustomContextMenu)
        self.sessions_list.customContextMenuRequested.connect(self._session_menu)
        sv.addWidget(self.sessions_list, 1)
        key = "aurora.history_actions"
        history_actions = self._reg_i18n(QPushButton(self._aurora_text(key)), key)
        history_actions.setObjectName("auroraExport")
        history_menu = QMenu(history_actions)
        self._add_aurora_transcript_actions(history_menu)
        history_menu.addSeparator()
        self._aurora_history_menu = history_menu
        remove_all = history_menu.addAction(self._aurora_text("chat.delete_all"))
        self._reg_i18n(remove_all, "chat.delete_all")
        remove_all.triggered.connect(self._delete_all_sessions)
        history_actions.setMenu(history_menu)
        sv.addWidget(history_actions)
        h.addWidget(side)

        chatw = QWidget()
        self._chat_panel = chatw
        chatw.setAcceptDrops(True)
        chatw.installEventFilter(self)
        cv = QVBoxLayout(chatw)
        cv.setContentsMargins(0, 0, 0, 0)
        cv.setSpacing(10)

        # Open-WebUI UX: верхняя панель выбора модели, безлимита, режима агента, ветки и артефакта
        top_bar = FlowLayout(margin=0, spacing=8, combo_padding=0, center_rows=True)
        history = self._reg_i18n(QPushButton(), "aurora.history_toggle")
        history.setText(self._aurora_text("aurora.history_toggle"))
        history.setObjectName("auroraChatControl")
        history.setCheckable(True)
        history.setToolTip("Ctrl+H")
        history.setChecked(self.cfg.get("ui", {}).get("aurora_chat_history", True) is not False)
        side.setVisible(history.isChecked())
        history.toggled.connect(side.setVisible)
        self._aurora_history_toggle = history
        top_bar.addWidget(history)
        key = "chat.new_btn"
        new_chat = QPushButton(self._aurora_text(key))
        new_chat.setObjectName("auroraChatControl")
        new_chat.setCursor(Qt.PointingHandCursor)
        icon = _qicon("plus")
        if icon is not None:
            new_chat.setIcon(icon)
        new_chat.clicked.connect(self._start_aurora_new_chat)
        self._aurora_new_chat = new_chat
        top_bar.addWidget(new_chat)
        new_chat.setVisible(not history.isChecked())
        history.toggled.connect(lambda shown: self._sync_aurora_new_chat_button(shown))
        self.chat_model_cb = AuroraModelCombo()
        self._reg_i18n(self.chat_model_cb, "aurora.model", "accessible")
        self.chat_model_cb.setAccessibleName(self._aurora_text("aurora.model"))
        self.chat_model_cb.setMinimumWidth(130)
        _fit_combo_popup(self.chat_model_cb, min_width=130)
        self.chat_model_cb.setToolTip("Быстрое переключение активной модели прямо в диалоге")
        self.chat_model_cb.addItem("auto")
        _no_wheel(self.chat_model_cb)
        self.chat_model_cb.currentTextChanged.connect(self._on_chat_model_picked)
        self.chat_model_cb.currentTextChanged.connect(self.chat_model_cb.setToolTip)
        top_bar.addWidget(self.chat_model_cb)

        self.chat_unlimited_cb = QCheckBox("Безлимит")
        self.chat_unlimited_cb.setToolTip("Разрешить тяжёлые модели и длинную генерацию без жёстких ограничений")
        _unlim_init = bool(((self.cfg.get("brains") or {}).get("unlimited_heavy_mode", False)))
        self.chat_unlimited_cb.setChecked(_unlim_init)
        self.chat_unlimited_cb.toggled.connect(self._on_chat_unlimited_toggled)
        self._reg_i18n(self.chat_unlimited_cb, "chat.unlimited", "text")


        self.agent_mode_cb = QCheckBox("Агент-планировщик")
        self.agent_mode_cb.setToolTip("Запускать Planner + AgentPool для многошаговых задач")
        self._reg_i18n(self.agent_mode_cb, "chat.agent_mode", "text")


        self.regen_btn = QPushButton("Вариант")
        self.regen_btn.setObjectName("auroraChatControl")
        _rg_ic = _qicon("refresh")
        if _rg_ic is not None:
            self.regen_btn.setIcon(_rg_ic)
            self.regen_btn.setIconSize(QSize(14, 14))
        self.regen_btn.setCursor(Qt.PointingHandCursor)
        self.regen_btn.setToolTip("Сгенерировать альтернативный вариант ответа (ветка диалога)")
        self.regen_btn.clicked.connect(self._regen_last_prompt)
        top_bar.addWidget(self.regen_btn)

        self.artifact_toggle_btn = QPushButton("Артефакт")
        self.artifact_toggle_btn.setObjectName("auroraChatControl")
        _ar_ic = _qicon("code")
        if _ar_ic is not None:
            self.artifact_toggle_btn.setIcon(_ar_ic)
            self.artifact_toggle_btn.setIconSize(QSize(14, 14))
        self.artifact_toggle_btn.setCursor(Qt.PointingHandCursor)
        self.artifact_toggle_btn.setToolTip("Показать/скрыть панель превью кода, HTML, SVG или диаграмм")
        self.artifact_toggle_btn.clicked.connect(self._toggle_artifact_panel)
        top_bar.addWidget(self.artifact_toggle_btn)

        self.copy_last_btn = QPushButton("Копировать")
        self.copy_last_btn.setObjectName("auroraChatControl")
        _cp_ic = _qicon("copy")
        if _cp_ic is not None:
            self.copy_last_btn.setIcon(_cp_ic)
            self.copy_last_btn.setIconSize(QSize(14, 14))
        self.copy_last_btn.setCursor(Qt.PointingHandCursor)
        self.copy_last_btn.setToolTip("Скопировать последний ответ Ноя в буфер обмена")
        self.copy_last_btn.clicked.connect(self._copy_last_reply)
        top_bar.addWidget(self.copy_last_btn)
        key = "aurora.transcript_search"
        find_button = QPushButton(self._aurora_text(key))
        find_icon = _qicon("search")
        if find_icon is not None:
            find_button.setIcon(find_icon)
        find_button.setObjectName("auroraChatControl")
        find_button.setToolTip("Ctrl+F")
        find_button.clicked.connect(self._focus_aurora_transcript_search)
        top_bar.addWidget(find_button)
        key = "aurora.chat_options"
        options = QPushButton(self._aurora_text(key))
        options_icon = _qicon("settings")
        if options_icon is not None:
            options.setIcon(options_icon)
        options.setObjectName("auroraChatControl")
        options.setCheckable(True)
        top_bar.addWidget(options)
        cv.addLayout(top_bar)

        options_panel = QFrame()
        options_panel.setObjectName("auroraToolGroup")
        options_flow = FlowLayout(options_panel, margin=9, spacing=14, center_rows=True)
        options_flow.addWidget(self.chat_unlimited_cb)
        options_flow.addWidget(self.agent_mode_cb)
        key = "aurora.conversation_export"
        conversation_actions = self._reg_i18n(QPushButton(self._aurora_text(key)), key)
        conversation_actions.setObjectName("auroraExport")
        conversation_menu = QMenu(conversation_actions)
        self._add_aurora_transcript_actions(conversation_menu)
        conversation_actions.setMenu(conversation_menu)
        self._aurora_conversation_menu = conversation_menu
        options_flow.addWidget(conversation_actions)
        options.toggled.connect(options_panel.setVisible)
        self._aurora_chat_options = options
        self._aurora_transcript_trigger = find_button
        self._aurora_chat_action_buttons = (
            (new_chat, "chat.new_btn"),
            (self.regen_btn, "chat.regen"), (self.artifact_toggle_btn, "chat.artifact"),
            (self.copy_last_btn, "chat.copy"), (find_button, "aurora.transcript_search"),
            (options, "aurora.chat_options"),
        )
        self._aurora_chat_compact = None
        self._aurora_chat_action_scale = None
        self._reflow_aurora_chat_actions(chatw.width())
        self._aurora_chat_options_panel = options_panel
        options_panel.hide()
        cv.addWidget(options_panel)
        cv.addWidget(self._build_aurora_transcript_search(w))

        chat_split = QSplitter(Qt.Horizontal)
        self.chat_split = chat_split
        self.chat_view = AuroraTranscript()
        self.chat_view.setMinimumWidth(260)
        self.chat_view.setOpenExternalLinks(False)
        self.chat_view.setOpenLinks(False)
        self.chat_view.anchorClicked.connect(self._on_chat_anchor_clicked)
        self.chat_view.setAcceptDrops(True)
        self.chat_view.installEventFilter(self)
        self.chat_view.setObjectName("auroraTranscript")
        self.chat_view.document().setDocumentMargin(14)
        key = "aurora.jump_latest"
        jump = self.chat_view.add_latest_button(self._aurora_text(key))
        self._reg_i18n(jump, key, "tooltip")
        self._reg_i18n(jump, key, "accessible")
        title_key, hint_key = "aurora.chat_empty_title", "aurora.chat_empty_hint"
        heading, hint = self.chat_view.add_empty_state(self._aurora_text(title_key), self._aurora_text(hint_key))
        self._reg_i18n(heading, "aurora.chat_empty_title")
        self._reg_i18n(hint, "aurora.chat_empty_hint")
        chat_split.addWidget(self.chat_view)

        self.artifact_panel = QFrame()
        self.artifact_panel.setObjectName("auroraArtifact")
        self.artifact_panel.setMinimumWidth(220)
        apv = QVBoxLayout(self.artifact_panel)
        apv.setContentsMargins(10, 10, 10, 10)
        apv.setSpacing(6)
        ap_head = QHBoxLayout()
        title = self._card_title("Артефакт ответа", "chat.artifact_title")
        title.setWordWrap(True)
        ap_head.addWidget(title, 1)
        key = "aurora.artifact_close"
        close_art = QPushButton()
        close_art.setObjectName("auroraSmallClose")
        close_art.setFixedSize(28, 28)
        icon = _qicon("close")
        if icon is not None:
            close_art.setIcon(icon)
        else:
            close_art.setText("×")
        close_art.setAccessibleName(self._aurora_text(key))
        close_art.setToolTip(self._aurora_text(key))
        self._reg_i18n(close_art, key, "accessible")
        self._reg_i18n(close_art, key, "tooltip")
        close_art.clicked.connect(self._close_aurora_artifact_panel)
        ap_head.addWidget(close_art)
        apv.addLayout(ap_head)
        actions = FlowLayout(spacing=6, center_rows=True)
        self._aurora_artifact_actions = []
        for key, icon_name, action in (
            ("aurora.artifact_copy", "copy", self._copy_aurora_artifact),
            ("chat.artifact_browser", "globe", self._open_artifact_in_browser),
        ):
            button = self._reg_i18n(QPushButton(self._aurora_text(key)), key)
            button.setObjectName("auroraChatControl")
            button.setCursor(Qt.PointingHandCursor)
            icon = _qicon(icon_name)
            if icon is not None:
                button.setIcon(icon)
            button.clicked.connect(action)
            actions.addWidget(button)
            self._aurora_artifact_actions.append(button)
        apv.addLayout(actions)
        key = "aurora.artifact_empty"
        empty_art = self._reg_i18n(QLabel(self._aurora_text(key)), key)
        empty_art.setObjectName("pageSub")
        empty_art.setWordWrap(True)
        empty_art.setAlignment(Qt.AlignCenter)
        self._aurora_artifact_empty = empty_art
        apv.addWidget(empty_art, 1)
        self.artifact_view = QTextBrowser()
        self.artifact_view.setOpenExternalLinks(False)
        self.artifact_view.setOpenLinks(False)
        self.artifact_view.setObjectName("auroraArtifactView")
        apv.addWidget(self.artifact_view, 1)
        self.artifact_panel.setVisible(False)
        self._last_artifact_raw = ""
        self._sync_aurora_artifact_actions()
        self._last_user_prompt = ""
        chat_split.addWidget(self.artifact_panel)
        chat_split.setSizes([720, 320])
        cv.addWidget(chat_split, 1)

        self.attach_bar = QFrame()
        self.attach_bar.setObjectName("auroraToolGroup")
        ab_lay = QVBoxLayout(self.attach_bar)
        ab_lay.setContentsMargins(10, 6, 10, 8)
        ab_lay.setSpacing(4)
        attach_header = QHBoxLayout()
        self.attach_lbl = QLabel()
        self.attach_lbl.setObjectName("pageSub")
        attach_header.addWidget(self.attach_lbl, 1)
        key = "aurora.attach_clear"
        self.attach_clear_btn = self._reg_i18n(QPushButton(self._aurora_text(key)), key)
        self.attach_clear_btn.setObjectName("auroraCategory")
        self.attach_clear_btn.setCursor(Qt.PointingHandCursor)
        self.attach_clear_btn.clicked.connect(self._clear_attachments)
        attach_header.addWidget(self.attach_clear_btn)
        ab_lay.addLayout(attach_header)
        self._aurora_attachment_flow = FlowLayout(margin=0, spacing=6, center_rows=True)
        ab_lay.addLayout(self._aurora_attachment_flow)
        key = "aurora.attach_missing"
        warning = self._reg_i18n(QLabel(self._aurora_text(key)), key)
        warning.setObjectName("auroraAttachmentWarning")
        warning.setWordWrap(True)
        warning.hide()
        self._aurora_attachment_warning = warning
        ab_lay.addWidget(warning)
        self.attach_bar.hide()

        self.chat_followups_bar = QFrame()
        self.chat_followups_bar.setObjectName("chatFollowupsBar")
        cf_lay = QHBoxLayout(self.chat_followups_bar)
        cf_lay.setContentsMargins(10, 6, 8, 6)
        cf_lay.setSpacing(8)
        key = "aurora.followup_heading"
        cf_lbl = self._reg_i18n(QLabel(self._aurora_text(key)), key)
        cf_lbl.setObjectName("auroraFollowupHeading")
        cf_lay.addWidget(cf_lbl, 0)
        self.chat_followups_flow = FlowLayout(margin=0, spacing=6, center_rows=True)
        cf_lay.addLayout(self.chat_followups_flow, 1)
        self._followup_buttons: list[QPushButton] = []
        cf_close = QPushButton()
        _cfc_ic = _qicon("close")
        if _cfc_ic is not None:
            cf_close.setIcon(_cfc_ic)
            cf_close.setIconSize(QSize(12, 12))
        else:
            cf_close.setText("✕")
        cf_close.setObjectName("auroraSmallClose")
        cf_close.setCursor(Qt.PointingHandCursor)
        cf_close.setFixedSize(24, 24)
        self._aurora_followup_close = cf_close
        key = "aurora.followup_hide"
        cf_close.setToolTip(self._aurora_text(key))
        cf_close.setAccessibleName(self._aurora_text(key))
        self._reg_i18n(cf_close, key, "tooltip")
        self._reg_i18n(cf_close, key, "accessible")
        cf_close.clicked.connect(lambda: self.chat_followups_bar.setVisible(False))
        cf_lay.addWidget(cf_close, 0)
        self.chat_followups_bar.setVisible(False)
        cv.addWidget(self.chat_followups_bar)

        self.chat_typing_bar = QFrame()
        self.chat_typing_bar.setObjectName("chatTypingBar")
        ct_lay = QHBoxLayout(self.chat_typing_bar)
        ct_lay.setContentsMargins(12, 5, 12, 5)
        ct_lay.setSpacing(8)
        self.chat_typing_lbl = QLabel("✦ Ной обдумывает ответ…")
        self.chat_typing_lbl.setObjectName("chatTypingLabel")
        ct_lay.addWidget(self.chat_typing_lbl, 1)
        self.chat_typing_bar.setVisible(False)
        cv.addWidget(self.chat_typing_bar)

        composer = QFrame()
        composer.setObjectName("auroraComposer")
        row = QHBoxLayout(composer)
        row.setContentsMargins(8, 5, 8, 5)
        row.setSpacing(8)
        self.attach_btn = QPushButton()
        _at_ic = _qicon("paperclip")
        if _at_ic is not None:
            self.attach_btn.setIcon(_at_ic)
            self.attach_btn.setIconSize(QSize(18, 18))
        else:
            self.attach_btn.setText("📎")
        self.attach_btn.setObjectName("ghost")
        self.attach_btn.setCursor(Qt.PointingHandCursor)
        self.attach_btn.setStyleSheet("padding: 0px;")
        self.attach_btn.setToolTip("Прикрепить файл, документ или изображение (можно также перетащить или вставить Ctrl+V)")
        self.attach_btn.clicked.connect(self._attach_files_clicked)
        self.dictate_chat_btn = QPushButton()
        _dc_ic = _qicon("mic")
        if _dc_ic is not None:
            self.dictate_chat_btn.setIcon(_dc_ic)
            self.dictate_chat_btn.setIconSize(QSize(18, 18))
        else:
            self.dictate_chat_btn.setText("📝")
        self.dictate_chat_btn.setObjectName("ghost")
        self.dictate_chat_btn.setCursor(Qt.PointingHandCursor)
        self.dictate_chat_btn.setStyleSheet("padding: 0px;")
        self.dictate_chat_btn.setToolTip("Надиктовать текст в поле ввода (Ctrl+Shift+D для вставки в любое окно)")
        self.dictate_chat_btn.clicked.connect(lambda: self._dictate_clicked("chat"))
        self.input = QLineEdit()
        self._aurora_input = self.input  # compatibility: there is only one draft widget
        self.input.setPlaceholderText("Команды /, агенты @, или файл (Ctrl+V) — Enter отправит")
        self.input.setAcceptDrops(True)
        self.input.installEventFilter(self)
        self.input.returnPressed.connect(self._send_from_composer)
        _slash_comp = QCompleter(
            ["/agent ", "/план ", "/код ", "/схема ", "/стиль ",
             "@researcher ", "@coder ", "@planner ", "@reviewer ", "@executor "],
            self.input,
        )
        _slash_comp.setCaseSensitivity(Qt.CaseInsensitive)
        _slash_comp.setCompletionMode(QCompleter.PopupCompletion)
        self.input.setCompleter(_slash_comp)
        self.send_btn = QPushButton(i18nmod.tr("btn.send", getattr(self, "_ui_lang", "ru")))
        _sn_ic = _qicon("send")
        if _sn_ic is not None:
            self.send_btn.setIcon(_sn_ic)
            self.send_btn.setIconSize(QSize(15, 15))
        self.send_btn.setObjectName("auroraSend")
        self.send_btn.setCursor(Qt.PointingHandCursor)
        self.send_btn.setStyleSheet("padding: 8px 12px;")
        self.send_btn.clicked.connect(self._send_from_composer)
        self.cancel_btn = QPushButton(i18nmod.tr("btn.stop", getattr(self, "_ui_lang", "ru")))
        _cn_ic = _qicon("stop")
        if _cn_ic is not None:
            self.cancel_btn.setIcon(_cn_ic)
            self.cancel_btn.setIconSize(QSize(14, 14))
        self.cancel_btn.setObjectName("danger")
        self.cancel_btn.setCursor(Qt.PointingHandCursor)
        self.cancel_btn.setStyleSheet("padding: 8px 10px;")
        self.cancel_btn.setToolTip("Остановить текущую генерацию ответа и речь")
        self.cancel_btn.clicked.connect(self._cancel_chat)
        self.cancel_btn.setVisible(False)
        self._resize_aurora_composer()
        row.addWidget(self.attach_btn)
        row.addWidget(self.dictate_chat_btn)
        row.addWidget(self.input, 1)
        row.addWidget(self.cancel_btn)
        row.addWidget(self.send_btn)
        composer_group = QWidget()
        composer_stack = QVBoxLayout(composer_group)
        composer_stack.setContentsMargins(0, 0, 0, 0)
        composer_stack.setSpacing(7)
        composer_stack.addWidget(self.attach_bar)
        composer_stack.addWidget(composer)
        self._chat_composer = composer_group
        self._conversation_composer_slot = QVBoxLayout()
        self._conversation_composer_slot.setContentsMargins(0, 0, 0, 0)
        self._conversation_composer_slot.addWidget(composer_group)
        cv.addLayout(self._conversation_composer_slot)

        h.addWidget(chatw, 1)
        self._aurora_dialogue_view = QStackedWidget()
        self._aurora_conversation_page = w
        self._aurora_welcome_page = self._build_aurora_page()
        self._aurora_dialogue_view.addWidget(w)
        self._aurora_dialogue_view.addWidget(self._aurora_welcome_page)
        shortcut = QShortcut(QKeySequence.StandardKey.New, self._aurora_dialogue_view)
        shortcut.setContext(Qt.WidgetWithChildrenShortcut)
        shortcut.activated.connect(self._start_aurora_new_chat)
        return self._aurora_dialogue_view

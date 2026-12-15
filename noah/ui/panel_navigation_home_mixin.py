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

from PySide6.QtCore import (Qt, Signal, QObject, QTimer, QPoint, QEvent, QUrl,
                            QDir, QRect, QPointF, QRectF, QSize, QStandardPaths)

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
        wv.addWidget(self.stack, 1)
        return wrap

    def _refresh_subtab_bar(self, idx: int) -> None:
        if not hasattr(self, "_subtab_bar"):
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
        self.stack.setCurrentIndex(idx)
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
        if getattr(self, "_ui_lang", "ru") == "ru":
            try:
                _ptitle = dict(getattr(self, "PAGE_LABELS", ()) or ()).get(idx, "")
                ui_tooltips.apply_tooltips_to_tree(self.stack.widget(idx), page_title=str(_ptitle))
                if getattr(self, "_subtab_bar", None) is not None:
                    ui_tooltips.apply_tooltips_to_tree(self._subtab_bar, page_title=str(_ptitle))
            except Exception:
                pass

    def _card(self) -> QFrame:
        c = QFrame()
        c.setObjectName("card")
        return c

    def _card_title(self, text: str, key: str = "") -> QLabel:
        lab = QLabel(text.upper())
        lab.setObjectName("groupTitle")
        if key:
            self._reg_i18n(lab, key, "text")
        return lab

    def _stat_card(self, icon: str, title: str,
                   page: int | None = None, title_key: str = "") -> tuple[QFrame, QLabel]:
        """Карточка статистики. v0.9.1: page → карточка кликабельная
        («кликабельность в командном центре» — просьба хозяина)."""
        c = self._card()
        if page is not None:
            c = self._clickable(c, page)
        h = QHBoxLayout(c)
        h.setContentsMargins(16, 14, 16, 14)
        h.setSpacing(12)
        chip = QLabel()
        chip.setObjectName("iconChip")
        _ic = _qicon(icon)
        if _ic is not None:
            chip.setPixmap(_ic.pixmap(22, 22))
        else:
            chip.setText(icon)
        chip.setFixedSize(40, 40)
        chip.setAlignment(Qt.AlignCenter)
        h.addWidget(chip)
        col = QVBoxLayout()
        col.setSpacing(0)
        val = QLabel("0")
        val.setObjectName("statValue")
        cap = QLabel(title)
        cap.setObjectName("statLabel")
        cap.setWordWrap(True)
        if title_key:
            self._reg_i18n(cap, title_key, "text")
        col.addWidget(val)
        col.addWidget(cap)
        h.addLayout(col, 1)
        return c, val

    def _clickable(self, card: QFrame, page: int) -> QFrame:
        """Делает карточку кликабельной: щелчок открывает раздел."""
        card.setCursor(Qt.PointingHandCursor)
        card.setToolTip("Открыть раздел")
        card.mousePressEvent = lambda ev: (
            self._switch_page(page) if ev.button() == Qt.LeftButton else None)
        return card

    def _home_page(self) -> QWidget:
        w = QWidget()
        outer = QBoxLayout(QBoxLayout.LeftToRight, w)
        outer.setContentsMargins(18, 16, 18, 16)
        outer.setSpacing(14)
        self._home_outer_box = outer

        # ---------------- центральная колонка (прокручиваемая)
        scroll = _AdaptiveScrollArea()
        content = QWidget()
        cv = QVBoxLayout(content)
        cv.setContentsMargins(2, 0, 8, 2)
        cv.setSpacing(14)

        # герой
        hero = self._card()
        hero.setObjectName("heroCard")
        hero_box = QVBoxLayout(hero)
        hero_box.setContentsMargins(20, 18, 20, 16)
        hero_box.setSpacing(12)
        # v0.9.3: FlowLayout — на узком окне кнопка «＋ Диалог» переносится
        # под текст, ничего не обрезается
        hv = FlowLayout(margin=0, spacing=16)
        logo = QLabel()
        logo.setPixmap(sphere_pixmap(52))
        hv.addWidget(logo)
        hcol = QVBoxLayout()
        hcol.setSpacing(2)
        _h_prof = self.cfg.get("profiles", {}) or {}
        _h_act = str(_h_prof.get("active") or getattr(self, "_profile_v", "default") or "default")
        name = str(((_h_prof.get("data") or {}).get(_h_act, {}) or {}).get("user_name")
                   or self.cfg.get("user_name") or "").strip()
        self.hero_title = QLabel(f"{greet_word()}{', ' + name if name else ''}")
        self.hero_title.setObjectName("heroTitle")
        self.hero_title.setWordWrap(True)
        self.hero_sub = QLabel("Все системы в норме. Чем займёмся?")
        self.hero_sub.setObjectName("heroSub")
        self.hero_sub.setWordWrap(True)
        self._reg_i18n(self.hero_sub, "home.hero_sub", "text")
        hcol.addWidget(self.hero_title)
        hcol.addWidget(self.hero_sub)
        hv.addLayout(hcol)
        self.hero_model_chip = QLabel("модель: auto")
        self.hero_model_chip.setObjectName("chip")
        self.hero_model_chip.setToolTip("Активный локальный/облачный мозг Ноя")
        hv.addWidget(self.hero_model_chip)
        start_btn = QPushButton("Новый диалог")
        _st_ic = _qicon("message")
        if _st_ic is not None:
            start_btn.setIcon(_st_ic)
            start_btn.setIconSize(QSize(16, 16))
        start_btn.setToolTip("Начать новый диалог")
        start_btn.setCursor(Qt.PointingHandCursor)
        start_btn.setFixedHeight(40)
        start_btn.clicked.connect(self._new_session)
        self._reg_i18n(start_btn, "home.new_chat", "text")
        hv.addWidget(start_btn)
        hero_box.addLayout(hv)

        qflow = FlowLayout(margin=0, spacing=8)
        for q_lbl, q_key, q_prompt, q_tip in (
            ("⚡ Сводка дня", "home.chip_summary", "Сделай краткую сводку моего дня, активных задач и ближайших напоминаний.", "Быстро получить обзор задач, заметок и напоминаний"),
            ("💻 Состояние ПК", "home.chip_pc", "Проверь загрузку процессора, оперативной памяти и свободное место на диске.", "Проверить ресурсы системы одним кликом"),
            ("👁 Что на экране?", "home.chip_screen", "Посмотри на экран и расскажи, что там сейчас открыто.", "Локальный анализ экрана зрением Ноя"),
            ("📝 План дел", "home.chip_plan", "Помоги составить чёткий план дел на сегодня по приоритетам.", "Быстро спланировать задачи на день"),
        ):
            qb = QPushButton(q_lbl)
            qb.setObjectName("heroChipBtn")
            qb.setCursor(Qt.PointingHandCursor)
            qb.setToolTip(q_tip)
            qb.clicked.connect(lambda _=False, pr=q_prompt: self._quick_ask_prompt(pr))
            self._reg_i18n(qb, q_key, "text")
            qflow.addWidget(qb)
        hero_box.addLayout(qflow)
        cv.addWidget(hero)

        # Проактивная забота Ноя — живой пульс, настроение и 1-клик подсказки
        pro_card = self._card()
        pro_card.setObjectName("proactiveCard")
        pv = QVBoxLayout(pro_card)
        pv.setContentsMargins(18, 13, 18, 13)
        pv.setSpacing(8)
        phead = FlowLayout(margin=0, spacing=8)
        phead.addWidget(self._card_title("Проактивный Ной", "home.proactive_title"))
        self.proactive_mood_chip = QLabel("настроение: спокойное · 82%")
        self.proactive_mood_chip.setObjectName("chip")
        self.proactive_mood_chip.setToolTip("Текущее настроение и уровень энергии компаньона Ноя")
        phead.addWidget(self.proactive_mood_chip)
        self.proactive_budget_chip = QLabel("импульсы: 0/6")
        self.proactive_budget_chip.setObjectName("chip")
        self.proactive_budget_chip.setToolTip("Сколько бережных проактивных подсказок уже было сегодня и дневной лимит")
        phead.addWidget(self.proactive_budget_chip)
        self.proactive_refresh_btn = QPushButton("✦ Предложить сейчас")
        self.proactive_refresh_btn.setObjectName("miniGhost")
        self.proactive_refresh_btn.setCursor(Qt.PointingHandCursor)
        self.proactive_refresh_btn.setFixedHeight(28)
        self.proactive_refresh_btn.setToolTip("Попросить Ноя оценить обстановку и предложить полезный шаг прямо сейчас")
        self.proactive_refresh_btn.clicked.connect(
            lambda: self.bus.send({"type": "companion_life.action", "action": "pulse_now", "force": True})
        )
        self._reg_i18n(self.proactive_refresh_btn, "home.proactive_suggest", "text")
        phead.addWidget(self.proactive_refresh_btn)
        self._proactive_dnd_active = False
        self.proactive_dnd_btn = QPushButton("Пауза 1ч")
        _dnd_ic = _qicon("moon")
        if _dnd_ic is not None:
            self.proactive_dnd_btn.setIcon(_dnd_ic)
            self.proactive_dnd_btn.setIconSize(QSize(13, 13))
        self.proactive_dnd_btn.setObjectName("miniGhost")
        self.proactive_dnd_btn.setCursor(Qt.PointingHandCursor)
        self.proactive_dnd_btn.setFixedHeight(28)
        self.proactive_dnd_btn.setToolTip("Включить бережный тихий режим (без фоновых подсказок) на 60 минут")
        self.proactive_dnd_btn.clicked.connect(self._on_proactive_dnd_clicked)
        self._reg_i18n(self.proactive_dnd_btn, "home.proactive_dnd", "text")
        phead.addWidget(self.proactive_dnd_btn)
        pv.addLayout(phead)

        pbody = QVBoxLayout()
        pbody.setContentsMargins(0, 0, 0, 0)
        pbody.setSpacing(6)
        self.proactive_hint_title = QLabel("Наблюдаю за обстановкой")
        self.proactive_hint_title.setWordWrap(True)
        self.proactive_hint_title.setStyleSheet("font-weight:700; color:#e0f2fe; font-size:13px;")
        self._reg_i18n(self.proactive_hint_title, "home.proactive_idle_t", "text")
        self.proactive_hint_lbl = QLabel("В фоне бережно слежу за нагрузкой ПК, задачами и временем отдыха — вне игр и тихих часов.")
        self.proactive_hint_lbl.setObjectName("statLabel")
        self.proactive_hint_lbl.setWordWrap(True)
        self._reg_i18n(self.proactive_hint_lbl, "home.proactive_idle_d", "text")
        pbody.addWidget(self.proactive_hint_title)
        pbody.addWidget(self.proactive_hint_lbl)
        pacts = FlowLayout(margin=0, spacing=8)
        self.proactive_act_btn = QPushButton("✦ Выполнить")
        self.proactive_act_btn.setObjectName("heroChipBtn")
        self.proactive_act_btn.setCursor(Qt.PointingHandCursor)
        self.proactive_act_btn.setVisible(False)
        self.proactive_act_btn.clicked.connect(self._on_home_proactive_act_clicked)
        self._reg_i18n(self.proactive_act_btn, "home.proactive_act", "text")
        pacts.addWidget(self.proactive_act_btn)
        self.proactive_dismiss_btn = QPushButton("✕ Не сейчас")
        self.proactive_dismiss_btn.setObjectName("miniGhost")
        self.proactive_dismiss_btn.setCursor(Qt.PointingHandCursor)
        self.proactive_dismiss_btn.setFixedHeight(28)
        self.proactive_dismiss_btn.setToolTip("Скрыть текущую подсказку и учесть, чтобы не предлагать подобное лишний раз")
        self.proactive_dismiss_btn.setVisible(False)
        self.proactive_dismiss_btn.clicked.connect(self._on_home_proactive_dismiss_clicked)
        self._reg_i18n(self.proactive_dismiss_btn, "home.proactive_dismiss", "text")
        pacts.addWidget(self.proactive_dismiss_btn)
        pbody.addLayout(pacts)
        pv.addLayout(pbody)
        cv.addWidget(pro_card)

        # 4 карточки статистики (v0.9.2: перестраиваются 4-в-ряд / 2×2, не прячутся)
        self._stat_grid = QGridLayout()
        self._stat_grid.setSpacing(12)
        self.card_dialogs, self.val_dialogs = self._stat_card("chat", "диалогов", self.PAGE_CHAT, "home.stat_dialogs")
        self.card_messages, self.val_messages = self._stat_card("inbox", "сообщений", self.PAGE_MEMORY, "home.stat_messages")
        self.card_reminders, self.val_reminders = self._stat_card("clock", "напоминаний", self.PAGE_REMIND, "home.stat_reminders")
        self.card_actions, self.val_actions = self._stat_card("zap", "умений", self.PAGE_ACTIONS, "home.stat_actions")
        self._stat_cards = [self.card_dialogs, self.card_messages,
                            self.card_reminders, self.card_actions]
        for col, card in enumerate(self._stat_cards):
            self._stat_grid.addWidget(card, 0, col)
        self._stat_wide = None
        cv.addLayout(self._stat_grid)

        # память + система (v0.9.3: сетка — на узком окне карточки
        # встают стопкой, а не обрезаются)
        row2 = QGridLayout()
        row2.setSpacing(12)
        row2.setProperty("cols", 2)
        self._row2_grid = row2
        mem_card = self._clickable(self._card(), self.PAGE_MEMORY)
        mv = QVBoxLayout(mem_card)
        mv.setContentsMargins(16, 14, 16, 14)
        mv.setSpacing(4)
        mv.addWidget(self._card_title("Память"))
        mh = QHBoxLayout()
        mchip = QLabel()
        mchip.setObjectName("iconChip")
        _mic = _qicon("brain")
        if _mic is not None:
            mchip.setPixmap(_mic.pixmap(22, 22))
        else:
            mchip.setText("B")
        mchip.setFixedSize(40, 40)
        mchip.setAlignment(Qt.AlignCenter)
        mh.addWidget(mchip)
        mcol = QVBoxLayout()
        mcol.setSpacing(0)
        self.val_memory = QLabel("0")
        self.val_memory.setObjectName("statValue")
        self.mem_label = QLabel("записей · 0 смен экрана")
        self.mem_label.setObjectName("statLabel")
        self.mem_label.setWordWrap(True)
        mcol.addWidget(self.val_memory)
        mcol.addWidget(self.mem_label)
        mh.addLayout(mcol, 1)
        mv.addLayout(mh)
        row2.addWidget(mem_card, 0, 0)

        sys_card = self._clickable(self._card(), self.PAGE_SETTINGS)
        sv = QVBoxLayout(sys_card)
        sv.setContentsMargins(16, 14, 16, 14)
        sv.setSpacing(6)
        sv.addWidget(self._card_title("Система"))
        # v0.9.3: FlowLayout — блоки CPU/RAM/аптайм переносятся, минимум
        # ширины карточки становится маленьким (раньше строка требовала ~390px
        # и обрезалась на узком окне)
        srow = FlowLayout(spacing=14)

        def sys_block(chip_text: str, value_text: str, caption: str, icon_name: str = ""):
            chip = QLabel()
            chip.setObjectName("iconChip")
            _sic = _qicon(icon_name) if icon_name else None
            if _sic is not None:
                chip.setPixmap(_sic.pixmap(20, 20))
            else:
                chip.setText(chip_text)
            chip.setFixedSize(40, 40)
            chip.setAlignment(Qt.AlignCenter)
            srow.addWidget(chip)
            colv = QVBoxLayout()
            colv.setSpacing(0)
            val = QLabel(value_text)
            val.setObjectName("statValue")
            cap2 = QLabel(caption)
            cap2.setObjectName("statLabel")
            colv.addWidget(val)
            colv.addWidget(cap2)
            srow.addLayout(colv)
            return val

        self.sys_cpu = sys_block("⚙", "0%", "CPU", "settings")
        self.sys_uptime = sys_block("◷", "0 ч", "аптайм", "clock")
        sv.addLayout(srow)
        self.sys_ram_lab = QLabel("RAM: —")
        self.sys_ram_lab.setObjectName("statLabel")
        self.sys_ram_lab.setWordWrap(True)
        self.sys_ram_lab.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        sv.addWidget(self.sys_ram_lab)
        self.sys_gpu_lab = QLabel("GPU: проверяю…")
        self.sys_gpu_lab.setObjectName("statLabel")
        self.sys_gpu_lab.setWordWrap(True)
        sv.addWidget(self.sys_gpu_lab)
        self.sys_disk_lab = QLabel("Диск: проверяю…")
        self.sys_disk_lab.setObjectName("statLabel")
        self.sys_disk_lab.setWordWrap(True)
        sv.addWidget(self.sys_disk_lab)
        self.sys_mood_lab = QLabel("Система работает ровно — ресурсов с запасом.")
        self.sys_mood_lab.setObjectName("sysLine")
        self.sys_mood_lab.setWordWrap(True)
        sv.addWidget(self.sys_mood_lab)
        scl_row = QHBoxLayout()
        scl_row.setContentsMargins(0, 2, 0, 0)
        scl_row.setSpacing(6)
        self.sys_cleanup_lab = QLabel("Временные: не проверялись")
        self.sys_cleanup_lab.setObjectName("statLabel")
        self.sys_cleanup_lab.setWordWrap(True)
        self.sys_cleanup_lab.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Minimum)
        self.btn_home_cleanup = QPushButton("Проверить")
        self.btn_home_cleanup.setObjectName("miniGhost")
        self.btn_home_cleanup.setCursor(Qt.PointingHandCursor)
        self.btn_home_cleanup.setFixedHeight(26)
        self.btn_home_cleanup.setToolTip("Подсчитать размер временных файлов и crash-логов (ничего не удаляет)")
        self.btn_home_cleanup.clicked.connect(self._home_cleanup_clicked)
        scl_row.addWidget(self.sys_cleanup_lab, 1)
        scl_row.addWidget(self.btn_home_cleanup, 0, Qt.AlignTop)
        sv.addLayout(scl_row)
        sv.addStretch(1)
        row2.addWidget(sys_card, 0, 1)
        self._row2_cards = [mem_card, sys_card]
        cv.addLayout(row2)

        # зрение
        vis_card = self._clickable(self._card(), self.PAGE_SETTINGS)
        vh = QHBoxLayout(vis_card)
        vh.setContentsMargins(16, 14, 16, 14)
        vh.setSpacing(12)
        vchip = QLabel()
        vchip.setObjectName("iconChip")
        _vic = _qicon("eye")
        if _vic is not None:
            vchip.setPixmap(_vic.pixmap(26, 26))
        else:
            vchip.setText("E")
        vchip.setFixedSize(38, 38)
        vchip.setAlignment(Qt.AlignCenter)
        vh.addWidget(vchip)
        vcol = QVBoxLayout()
        vcol.setSpacing(1)
        self.vision_state = QLabel("Зрение подключается…")
        self.vision_state.setObjectName("heroSub")
        self.vision_state.setWordWrap(True)
        self.vision_state.setStyleSheet("font-weight:700; color:#ffffff;")
        vdesc = QLabel("Включите — и можно спросить «что тут на экране?» в любой момент. Всё распознаётся локально.")
        vdesc.setObjectName("statLabel")
        vdesc.setWordWrap(True)
        vcol.addWidget(self.vision_state)
        vcol.addWidget(vdesc)
        vh.addLayout(vcol, 1)
        self.vision_toggle = QPushButton("Вкл")
        self.vision_toggle.setObjectName("ghost")
        self.vision_toggle.setToolTip("Включить/выключить зрение — Ной будет посматривать на экран и сможет ответить на вопрос «что тут на экране?»")
        self.vision_toggle.setCursor(Qt.PointingHandCursor)
        self.vision_toggle.setFixedWidth(78)
        self.vision_toggle.clicked.connect(self._toggle_vision)
        vh.addWidget(self.vision_toggle)
        cv.addWidget(vis_card)

        # что Ной знает
        know_card = self._clickable(self._card(), self.PAGE_MEMORY)
        kv = QVBoxLayout(know_card)
        kv.setContentsMargins(16, 14, 16, 14)
        kv.setSpacing(8)
        khead = FlowLayout(spacing=8)
        khead.addWidget(self._card_title("Что Ной о тебе знает"))
        edit_btn = QPushButton("Изменить  →")
        edit_btn.setObjectName("miniGhost")
        edit_btn.setCursor(Qt.PointingHandCursor)
        edit_btn.setFixedHeight(30)
        edit_btn.clicked.connect(lambda: self._switch_page(self.PAGE_MEMORY))
        khead.addWidget(edit_btn)
        kv.addLayout(khead)
        self.know_chips = FlowLayout(spacing=8)
        self._update_know_chips()
        kv.addLayout(self.know_chips)
        cv.addWidget(know_card)

        # Блок 1: живые виджеты Командного центра (Медиа / Задачи & Заметки / Погода)
        hw_grid = QGridLayout()
        hw_grid.setSpacing(12)
        hw_grid.setProperty("cols", 3)
        self._home_widgets_grid = hw_grid

        media_card = self._card()
        mdv = QVBoxLayout(media_card)
        mdv.setContentsMargins(16, 14, 16, 14)
        mdv.setSpacing(6)
        mhead = QHBoxLayout()
        mhead.addWidget(self._card_title("Сейчас играет"))
        mhead.addStretch(1)
        self.btn_home_media_refresh = QPushButton()
        _mr_ic = _qicon("refresh")
        if _mr_ic is not None:
            self.btn_home_media_refresh.setIcon(_mr_ic)
            self.btn_home_media_refresh.setIconSize(QSize(13, 13))
        else:
            self.btn_home_media_refresh.setText("↻")
        self.btn_home_media_refresh.setObjectName("miniGhost")
        self.btn_home_media_refresh.setCursor(Qt.PointingHandCursor)
        self.btn_home_media_refresh.setFixedSize(28, 26)
        self.btn_home_media_refresh.setToolTip("Обновить статус плеера")
        self.btn_home_media_refresh.clicked.connect(
            lambda: self.bus.send({"type": "home.action", "action": "media", "force": True}))
        mhead.addWidget(self.btn_home_media_refresh)
        mdv.addLayout(mhead)
        self.home_media_title = QLabel("Сейчас ничего не играет")
        self.home_media_title.setObjectName("sysLine")
        self.home_media_title.setWordWrap(True)
        self.home_media_title.setStyleSheet("font-weight:700; color:#f1f5f9;")
        mdv.addWidget(self.home_media_title)
        self.home_media_meta = QLabel("Системный медиа-контроль готов")
        self.home_media_meta.setObjectName("statLabel")
        self.home_media_meta.setWordWrap(True)
        mdv.addWidget(self.home_media_meta, 1)
        mctrl = QHBoxLayout()
        mctrl.setSpacing(6)
        self.btn_home_media_prev = QPushButton()
        _prv_ic = _qicon("skip-back")
        if _prv_ic is not None:
            self.btn_home_media_prev.setIcon(_prv_ic)
            self.btn_home_media_prev.setIconSize(QSize(13, 13))
        else:
            self.btn_home_media_prev.setText("<<")
        self.btn_home_media_play = QPushButton("Пауза / Старт")
        _pl_ic = _qicon("play")
        if _pl_ic is not None:
            self.btn_home_media_play.setIcon(_pl_ic)
            self.btn_home_media_play.setIconSize(QSize(13, 13))
        self.btn_home_media_next = QPushButton()
        _nxt_ic = _qicon("skip-next")
        if _nxt_ic is not None:
            self.btn_home_media_next.setIcon(_nxt_ic)
            self.btn_home_media_next.setIconSize(QSize(13, 13))
        else:
            self.btn_home_media_next.setText(">>")
        for mb, cmd in (
            (self.btn_home_media_prev, "prev"),
            (self.btn_home_media_play, "play_pause"),
            (self.btn_home_media_next, "next"),
        ):
            mb.setObjectName("miniGhost")
            mb.setCursor(Qt.PointingHandCursor)
            mb.setFixedHeight(28)
            if mb is not self.btn_home_media_play:
                mb.setFixedWidth(34)
                mb.setStyleSheet("padding: 0px;")
            mb.clicked.connect(
                lambda _chk=False, c=cmd: self.bus.send({"type": "home.action", "action": "media", "command": c}))
        mctrl.addWidget(self.btn_home_media_prev)
        mctrl.addWidget(self.btn_home_media_play, 1)
        mctrl.addWidget(self.btn_home_media_next)
        mdv.addLayout(mctrl)
        hw_grid.addWidget(media_card, 0, 0)

        tasks_card = self._card()
        tkv = QVBoxLayout(tasks_card)
        tkv.setContentsMargins(16, 14, 16, 14)
        tkv.setSpacing(6)
        thead = QHBoxLayout()
        thead.setSpacing(6)
        thead.addWidget(self._card_title("Задачи"))
        self.home_tasks_badge = QLabel("0 из 0")
        self.home_tasks_badge.setObjectName("chip")
        thead.addWidget(self.home_tasks_badge)
        thead.addStretch(1)
        self.btn_hw_tab_tasks = QPushButton("Список")
        self.btn_hw_tab_notes = QPushButton("Заметки")
        self.btn_hw_tab_parked = QPushButton("Отложено")
        for tb, mode_k in (
            (self.btn_hw_tab_tasks, "tasks"),
            (self.btn_hw_tab_notes, "notes"),
            (self.btn_hw_tab_parked, "parked"),
        ):
            tb.setObjectName("miniGhost")
            tb.setCheckable(True)
            tb.setCursor(Qt.PointingHandCursor)
            tb.setFixedHeight(26)
            tb.clicked.connect(lambda _chk=False, mk=mode_k: self._home_widgets_switch_mode(mk))
            thead.addWidget(tb)
        self.btn_hw_tab_tasks.setChecked(True)
        tkv.addLayout(thead)

        tinp = QHBoxLayout()
        tinp.setSpacing(6)
        self.home_task_input = QLineEdit()
        self.home_task_input.setMinimumWidth(0)
        self.home_task_input.setPlaceholderText("Новая задача…")
        self.home_task_input.returnPressed.connect(self._home_widgets_submit)
        self.btn_home_task_add = QPushButton()
        _ta_ic = _qicon("plus")
        if _ta_ic is not None:
            self.btn_home_task_add.setIcon(_ta_ic)
            self.btn_home_task_add.setIconSize(QSize(14, 14))
        else:
            self.btn_home_task_add.setText("+")
        self.btn_home_task_add.setObjectName("miniGhost")
        self.btn_home_task_add.setCursor(Qt.PointingHandCursor)
        self.btn_home_task_add.setFixedSize(30, 28)
        self.btn_home_task_add.setStyleSheet("padding: 0px;")
        self.btn_home_task_add.clicked.connect(self._home_widgets_submit)
        self.btn_home_task_clear = QPushButton("Очист.")
        self.btn_home_task_clear.setObjectName("miniGhost")
        self.btn_home_task_clear.setCursor(Qt.PointingHandCursor)
        self.btn_home_task_clear.setFixedHeight(28)
        self.btn_home_task_clear.setToolTip("Убрать выполненные задачи")
        self.btn_home_task_clear.clicked.connect(self._home_widgets_clear_done)
        tinp.addWidget(self.home_task_input, 1)
        tinp.addWidget(self.btn_home_task_add)
        tinp.addWidget(self.btn_home_task_clear)
        tkv.addLayout(tinp)

        self.home_widgets_list_layout = QVBoxLayout()
        self.home_widgets_list_layout.setContentsMargins(0, 2, 0, 0)
        self.home_widgets_list_layout.setSpacing(4)
        self.home_widgets_empty_lab = QLabel("Пока пусто — добавьте задачу или заметку.")
        self.home_widgets_empty_lab.setObjectName("statLabel")
        self.home_widgets_empty_lab.setWordWrap(True)
        self.home_widgets_list_layout.addWidget(self.home_widgets_empty_lab)
        tkv.addLayout(self.home_widgets_list_layout)
        tkv.addStretch(1)
        hw_grid.addWidget(tasks_card, 0, 1)

        weather_card = self._card()
        wv = QVBoxLayout(weather_card)
        wv.setContentsMargins(16, 14, 16, 14)
        wv.setSpacing(6)
        whead = QHBoxLayout()
        whead.addWidget(self._card_title("Погода"))
        whead.addStretch(1)
        self.btn_home_weather_refresh = QPushButton()
        _wr_ic = _qicon("refresh")
        if _wr_ic is not None:
            self.btn_home_weather_refresh.setIcon(_wr_ic)
            self.btn_home_weather_refresh.setIconSize(QSize(13, 13))
        else:
            self.btn_home_weather_refresh.setText("↻")
        self.btn_home_weather_refresh.setObjectName("miniGhost")
        self.btn_home_weather_refresh.setCursor(Qt.PointingHandCursor)
        self.btn_home_weather_refresh.setFixedSize(28, 26)
        self.btn_home_weather_refresh.setToolTip("Запросить погоду для выбранного города")
        self.btn_home_weather_refresh.clicked.connect(self._home_weather_refresh)
        whead.addWidget(self.btn_home_weather_refresh)
        wv.addLayout(whead)
        self.home_weather_city = QLineEdit()
        self.home_weather_city.setMinimumWidth(0)
        self.home_weather_city.setPlaceholderText("Город (например, Москва)")
        _w_prof = self.cfg.get("profiles", {}) or {}
        _w_act = str(_w_prof.get("active") or "default")
        _w_city = str(((_w_prof.get("data") or {}).get(_w_act, {}) or {}).get("user_city")
                      or self.cfg.get("user_city") or "").strip()
        if _w_city:
            self.home_weather_city.setText(_w_city)
        self.home_weather_city.returnPressed.connect(self._home_weather_refresh)
        wv.addWidget(self.home_weather_city)
        self.home_weather_lab = QLabel("Укажите город или нажмите ↻ для прогноза.")
        self.home_weather_lab.setObjectName("sysLine")
        self.home_weather_lab.setWordWrap(True)
        self.home_weather_lab.setAlignment(Qt.AlignTop)
        wv.addWidget(self.home_weather_lab, 1)
        hw_grid.addWidget(weather_card, 0, 2)

        self._home_widgets_cards = [media_card, tasks_card, weather_card]
        for hwc in self._home_widgets_cards:
            hwc.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Minimum)
        cv.addLayout(hw_grid)

        # 2х2: диалоги / напоминания / действия / дорожная карта
        # (v0.9.3: перестраивается 2×2 ↔ стопка по свободному месту)
        grid2 = QGridLayout()
        grid2.setSpacing(12)
        grid2.setProperty("cols", 2)
        self._grid2 = grid2
        d_card = self._clickable(self._card(), self.PAGE_CHAT)
        dv = QVBoxLayout(d_card)
        dv.setContentsMargins(16, 14, 16, 14)
        dv.setSpacing(6)
        dhead = QHBoxLayout()
        dhead.addWidget(self._card_title("Диалоги"))
        dhead.addStretch(1)
        all_btn = QPushButton("Все  →")
        all_btn.setObjectName("miniGhost")
        all_btn.setCursor(Qt.PointingHandCursor)
        all_btn.setFixedHeight(28)
        all_btn.clicked.connect(lambda: self._switch_page(self.PAGE_CHAT))
        dhead.addWidget(all_btn)
        dv.addLayout(dhead)
        self.home_recent = QListWidget()
        self.home_recent.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.home_recent.setTextElideMode(Qt.ElideRight)
        self.home_recent.itemClicked.connect(self._on_recent_clicked)
        dv.addWidget(self.home_recent, 1)
        grid2.addWidget(d_card, 0, 0)

        r_card = self._clickable(self._card(), self.PAGE_REMIND)
        rv2 = QVBoxLayout(r_card)
        rv2.setContentsMargins(16, 14, 16, 14)
        rv2.setSpacing(6)
        rhead = QHBoxLayout()
        rhead.addWidget(self._card_title("Напоминания"))
        rhead.addStretch(1)
        self.btn_home_rem_done = QPushButton("✓ Выполнено")
        self.btn_home_rem_done.setObjectName("miniGhost")
        self.btn_home_rem_done.setCursor(Qt.PointingHandCursor)
        self.btn_home_rem_done.setFixedHeight(26)
        self.btn_home_rem_done.setToolTip("Отметить ближайшее напоминание выполненным")
        self.btn_home_rem_done.clicked.connect(self._home_reminder_done_clicked)
        self.btn_home_rem_done.hide()
        rhead.addWidget(self.btn_home_rem_done)
        rv2.addLayout(rhead)
        self.home_remind = QLabel("Пока ничего не запланировано.")
        self.home_remind.setObjectName("sysLine")
        self.home_remind.setWordWrap(True)
        self.home_remind.setAlignment(Qt.AlignTop)
        rv2.addWidget(self.home_remind, 1)
        grid2.addWidget(r_card, 0, 1)

        a_card = self._clickable(self._card(), self.PAGE_LOG)
        av2 = QVBoxLayout(a_card)
        av2.setContentsMargins(16, 14, 16, 14)
        av2.setSpacing(6)
        ahead = QHBoxLayout()
        ahead.addWidget(self._card_title("Действия"))
        ahead.addStretch(1)
        aj = QPushButton("Журнал  →")
        aj.setObjectName("miniGhost")
        aj.setCursor(Qt.PointingHandCursor)
        aj.setFixedHeight(28)
        aj.clicked.connect(lambda: self._switch_page(self.PAGE_LOG))
        ahead.addWidget(aj)
        av2.addLayout(ahead)
        self.home_log = QLabel("—")
        self.home_log.setObjectName("miniLog")
        self.home_log.setWordWrap(True)
        self.home_log.setAlignment(Qt.AlignTop)
        av2.addWidget(self.home_log, 1)
        grid2.addWidget(a_card, 1, 0)

        rd_card = self._clickable(self._card(), self.PAGE_MIND)
        rdv = QVBoxLayout(rd_card)
        rdv.setContentsMargins(16, 14, 16, 14)
        rdv.setSpacing(6)
        rdv.addWidget(self._card_title("Дорожная карта"))
        self.home_road = QLabel(
            f"✓ v{__version__} · Голос (TTS/STT) и живой 3D-аватар VRM/GLB\n"
            "✓ Надзиратель — белый список сети, socket-guard и DLP\n"
            "✓ Разум и Саморазвитие — граф знаний, пул агентов, песочница\n"
            "• Умения — Плагины, Офис, Студия, Приложения, Мобильный пульт")
        self.home_road.setObjectName("sysLine")
        self.home_road.setWordWrap(True)
        self.home_road.setAlignment(Qt.AlignTop)
        rdv.addWidget(self.home_road, 1)
        grid2.addWidget(rd_card, 1, 1)
        grid2.setRowStretch(0, 1)
        grid2.setRowStretch(1, 1)
        self._grid2_cards = [d_card, r_card, a_card, rd_card]
        self._home_tiles = {
            "dialogs": self.card_dialogs,
            "messages": self.card_messages,
            "reminders": self.card_reminders,
            "actions": self.card_actions,
            "memory": mem_card,
            "system": sys_card,
            "vision": vis_card,
            "knowledge": know_card,
            "recent_dialogs": d_card,
            "recent_reminders": r_card,
            "recent_actions": a_card,
            "roadmap": rd_card,
        }
        cv.addLayout(grid2, 1)

        scroll.setWidget(content)
        scroll.setMinimumWidth(280)
        self._home_left = scroll
        outer.addWidget(scroll, 1)

        # ---------------- правая колонка (в прокрутке: на низком окне
        # кнопки «Быстрые действия» не сжимаются и не обрезаются)
        right_scroll = _AdaptiveScrollArea()
        right_scroll.setMinimumWidth(274)
        right_scroll.setMaximumWidth(356)
        right = QWidget()
        rv = QVBoxLayout(right)
        rv.setContentsMargins(0, 0, 2, 0)
        rv.setSpacing(12)

        st_card = self._card()
        stv = QVBoxLayout(st_card)
        stv.setContentsMargins(16, 14, 16, 14)
        stv.setSpacing(8)
        stv.addWidget(self._card_title("Состояние"))
        self.rc_state = QLabel("● Ной в сети")
        self.rc_state.setObjectName("sysLine")
        self.rc_state.setStyleSheet("color:#34d399; font-weight:600;")
        stv.addWidget(self.rc_state)
        self.rc_cpu_bar = QProgressBar()
        self.rc_cpu_bar.setTextVisible(False)   # проценты — в подписи рядом, не в полосе
        self.rc_cpu_lab = QLabel("CPU  0%")
        self.rc_cpu_lab.setObjectName("sysLine")
        self.rc_ram_bar = QProgressBar()
        self.rc_ram_bar.setTextVisible(False)   # иначе цифра рисуется внутри 10px полосы и режется
        self.rc_ram_lab = QLabel("RAM")
        self.rc_ram_lab.setObjectName("sysLine")
        for wdg in (self.rc_cpu_lab, self.rc_cpu_bar, self.rc_ram_lab, self.rc_ram_bar):
            stv.addWidget(wdg)
        rv.addWidget(st_card)

        qa_card = self._card()
        qav = QVBoxLayout(qa_card)
        qav.setContentsMargins(16, 14, 16, 14)
        qav.setSpacing(8)
        qav.addWidget(self._card_title("Быстрые действия", "home.quick_actions"))
        qgrid = QGridLayout()
        qgrid.setSpacing(8)
        quick = (("chat", "Новый чат", self._new_session),
                 ("camera", "Скриншот", lambda: self.bus.send({"type": "quick.run", "name": "take_screenshot"})),
                 ("eye", "Зрение", self._toggle_vision),
                 ("lock", "Блокировка", lambda: self.bus.send({"type": "quick.run", "name": "lock_screen"})),
                 ("moon", "Сон", self._sleep_confirm),
                 ("globe", "Браузер", lambda: self.bus.send({"type": "quick.run", "name": "start_program", "args": {"program": "браузер"}})),
                 ("refresh", "n8n потоки", lambda: self.bus.send({"type": "quick.run", "name": "n8n", "args": {"action": "workflows"}})),
                 ("search", "Вакансии", lambda: self.bus.send({"type": "quick.run", "name": "job_search", "args": {"action": "status"}})),
                 ("shield", "Здоровье", lambda: self.bus.send({"type": "quick.run", "name": "cleanup_status"})),
                 ("journal", "Журнал", lambda: self._switch_page(self.PAGE_LOG)),
                 ("translate", "Перевод", lambda: self._translate_screen_clicked(getattr(self, "_ui_lang", "ru"))),
                 ("dictate", "Диктовка", lambda: self._dictate_clicked("active_window")),
                 ("code", "Создать код", lambda: self._switch_page(self.PAGE_APPGEN)),
                 ("sparkle", "Студия", lambda: self._switch_page(self.PAGE_STUDIO)))
        for i, (icon, label, cb) in enumerate(quick):
            b = QPushButton(label)
            b.setObjectName("chipBtn")
            b.setMinimumHeight(34)
            b.setCursor(Qt.PointingHandCursor)
            _ic = _qicon(icon)
            if _ic is not None:
                b.setIcon(_ic)
                b.setIconSize(QSize(15, 15))
            b.clicked.connect(cb)
            qgrid.addWidget(b, i // 2, i % 2)
        qav.addLayout(qgrid)
        self.home_quick_out = QLabel("")
        self.home_quick_out.setTextFormat(Qt.PlainText)
        self.home_quick_out.setObjectName("miniLog")
        self.home_quick_out.setWordWrap(True)
        self.home_quick_out.hide()
        qav.addWidget(self.home_quick_out)
        rv.addWidget(qa_card)

        rec_card = self._card()
        recv = QVBoxLayout(rec_card)
        recv.setContentsMargins(16, 14, 16, 14)
        recv.setSpacing(6)
        recv.addWidget(self._card_title("Недавние диалоги", "home.recent_chats"))
        self.recent_list = QListWidget()
        self.recent_list.setMinimumHeight(110)
        self.recent_list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.recent_list.setTextElideMode(Qt.ElideRight)
        self.recent_list.itemClicked.connect(self._on_recent_clicked)
        recv.addWidget(self.recent_list, 1)
        rv.addWidget(rec_card, 1)

        right_scroll.setWidget(right)
        outer.addWidget(right_scroll)   # ширина плавает 240–300, сама не прячется
        self._home_right = right_scroll
        return w

    def _update_know_chips(self) -> None:
        # noah-fix-295-unbound: значения по умолчанию — при пустом профиле
        # функция падала: UnboundLocalError: local variable 'name'
        name = ""
        # v0.9.3: чипы ПЕРЕИСПОЛЬЗУЮТСЯ (setText вместо deleteLater+создание):
        # раньше свежесозданные QLabel до активации раскладки рисовались
        # дефолтными 640×480 — стопка полупрозрачных плашек заливала карточку
        olds: list[QLabel] = []
        while self.know_chips.count():
            item = self.know_chips.takeAt(0)
            widget = item.widget()
            if widget:
                w = widget  # теперь тип уже известен как QLabel (не None)
                w.hide()
                olds.append(w)
        name = (self.cfg.get("profiles", {}).get("data", {}).get(
            self._profile_v, {}).get("user_name", "").strip()
            or self.cfg.get("user_name", "").strip())
        st = getattr(self, "_stats_cache", {}) or {}
        prefs_n = len(self._prefs_cache)
        chips = [f"Профиль: {self._profile_v}",
                 f"Имя: {name or 'не сказано'}",
                 f"Мозг: {self._brain_name}",
                 f"Зрение: {'вкл' if self._ss_watching_val else 'выкл'}",
                 f"Вкусов: {prefs_n}",
                 f"Контактов: {st.get('contacts_count', 0)}",
                 f"Навыков: {st.get('skills_count', 0)}",
                 f"Проектов: {st.get('projects_count', 0)}",
                 f"В индексе: {st.get('files_indexed', 0)}"]
        for text in chips:
            if olds:
                lab = olds.pop(0)
                lab.setText(text)
                self.know_chips.addWidget(lab)
                lab.show()
            else:
                lab = QLabel(text)
                lab.setObjectName("chip")
                self.know_chips.addWidget(lab)
        for w in olds:
            w.deleteLater()
        # немедленная активация раскладки карточки — без вспышки старой геометрии
        pw = self.know_chips.parentWidget()
        if pw is not None and pw.layout() is not None:
            pw.layout().activate()

    def _toggle_vision(self) -> None:
        cfg = cfgmod.load()
        ss = cfg.setdefault("screensense", {})
        ss["enabled"] = not bool(ss.get("enabled", True))
        cfgmod.save(cfg)
        self.bus.send({"type": "config.updated"})
        self.vision_state.setText("Переключаю зрение…")
        QTimer.singleShot(500, lambda: self.bus.send({"type": "stats.get"}))
        QTimer.singleShot(1200, lambda: self.bus.send({"type": "stats.get"}))

    def _sleep_confirm(self) -> None:
        box = QMessageBox(self)
        box.setWindowTitle("Сон компьютера")
        box.setIcon(QMessageBox.Question)
        box.setText("Усыпить компьютер сейчас?")
        yes = box.addButton("Усыпить", QMessageBox.YesRole)
        box.addButton("Отмена", QMessageBox.NoRole)
        box.exec()
        if box.clickedButton() is yes:
            self.bus.send({"type": "quick.run", "name": "sleep_pc"})

    def _sensor_tick(self) -> None:
        """v0.30.2: короткий опрос CPU — пропускаем при скрытом окне для экономии idle CPU."""
        try:
            if not self.isVisible() or self.isMinimized():
                return
            self._cpu_last = psutil.cpu_percent(interval=None)
        except Exception:
            pass

    def _update_sensors(self) -> None:
        """v0.30.1: сенсоры нагрузки (CPU/RAM/аптайм) обновляются ВСЕГДА,
        независимо от текущей страницы. Раньше _refresh_home ранним
        возвратом на PAGE_HOME пропускал обновление на других страницах —
        датчик показывал 0%/—, хотя система отаботка шла Normal.

        v0.30.2: CPU берём из _cpu_last (обновлённого таймером 500 мс),
        а не из прямого вызова cpu_percent — окно дельты короткое.
        """
        try:
            cpu = self._cpu_last if hasattr(self, "_cpu_last") else 0.0
            if cpu <= 0.0:
                cpu = psutil.cpu_percent(interval=None)
            mem = psutil.virtual_memory()
            self.rc_cpu_bar.setValue(int(cpu))
            self.rc_cpu_lab.setText(f"CPU  {cpu:.0f}%")
            self.rc_ram_bar.setValue(int(mem.percent))
            _used_g = mem.used / (2**30)
            _tot_g = mem.total / (2**30)
            self.rc_ram_lab.setText(
                f"RAM  {mem.percent:.0f}% · {_used_g:.1f} из {_tot_g:.1f} ГБ")
            self.sys_cpu.setText(f"{cpu:.0f}%")
            self.sys_ram_lab.setText(f"{_used_g:.1f}/{_tot_g:.1f} ГБ")
            disk_seq = int(getattr(self, "_sensor_disk_seq", 0))
            self._sensor_disk_seq = (disk_seq + 1) % 5
            if disk_seq == 0:
                try:
                    import shutil as _sh
                    du = _sh.disk_usage(os.path.abspath(os.sep))
                    if hasattr(self, "sys_disk_lab"):
                        free_g = du.free / (1024 ** 3)
                        tot_g = du.total / (1024 ** 3)
                        self.sys_disk_lab.setText(f"Диск: свободно {free_g:.0f} из {tot_g:.0f} ГБ")
                except Exception:
                    pass
            try:
                up = time.time() - psutil.boot_time()
                self.sys_uptime.setText(f"{up / 3600:.1f} ч")
            except Exception:
                pass
            if self.island is not None and not getattr(self.island, "_user_hidden", False):
                try:
                    self.island.model.set_system_hint(f"CPU {cpu:.0f}% · {time.strftime('%H:%M')}")
                    if getattr(self.island, "_expanded", False) and str(getattr(self.island.model, "active_tab", "")) == "stats":
                        try:
                            from noah.island_tools import get_telemetry_sampler
                            tel = get_telemetry_sampler().sample(include_gpu=True, include_disk=True)
                            self.island.model.set_telemetry(tel)
                        except Exception:
                            pass
                    self.island.refresh_display()
                except Exception:
                    pass
        except Exception:
            pass

    def _boot_tick(self, step: str = "") -> None:
        """v0.30.1: отсчёт стартовой загрузки — каждый ответ ядра на
        начальный запрос приближает готовность. Потом полоска закрывается.
        """
        if self._boot_done or self._boot_pending <= 0:
            return
        self._boot_pending -= 1
        frac = 1.0 - self._boot_pending / 4.0
        self._dl_emit("progress", p=frac,
                      note=f"Данные ядра: {'%d/4' % (4 - self._boot_pending)}"
                           if step else "")
        if self._boot_pending <= 0:
            self._boot_done = True
            self._dl_emit("done", note="Готов — данные Ной подняты.")
            QTimer.singleShot(800, self._maybe_start_autoprovision)

    def _boot_force_done(self) -> None:
        """v0.30.1: таймаут стартового бара — ядро не ответило за 15 с."""
        if self._boot_done:
            return
        self._boot_pending = 0
        self._boot_done = True
        self._dl_emit("error", note="Ядро не ответило на стартовый запрос — "
                     "проверяйте, запущена ли служба Ной.")

    def _refresh_home(self) -> None:
        # сенсоры нагрузки — ВСЕГДА (независимо от страницы, см. #8)
        self._update_sensors()
        if not self.isVisible() or self.stack.currentIndex() != self.PAGE_HOME:
            return
        self.bus.send({"type": "stats.get"})
        self.bus.send({"type": "home.action", "action": "snapshot"})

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
                            ttl_sec=2.0, accent="#38BDF8",
                        )
                    else:
                        error = str(msg.get("error") or msg.get("message") or "Не удалось изменить громкость.")
                        self.island.model.push_hud(
                            "⚠", "Громкость", error[:52],
                            ttl_sec=2.2, accent="#F59E0B",
                        )
                    self.island.refresh_display()
                elif act_name == "brightness_step" and msg.get("level") is not None:
                    if msg.get("ok", True):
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
                        act_name == "offline_keep_awake_on",
                        str(msg.get("remaining_str") or ""),
                    )
                elif act_name == "app_mixer_set" and msg.get("ok") and not isinstance(msg.get("sessions"), list):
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
                        accent=str(hd.get("accent") or "#38BDF8"),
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

    def _chat_page(self) -> QWidget:
        w = QWidget()
        h = QHBoxLayout(w)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(0)

        side = QFrame()
        side.setObjectName("sidebar")
        # v0.9.2: история диалогов больше НЕ прячется на узком окне —
        # плавно сжимается до 168 px и возвращается до 260
        side.setMinimumWidth(168)
        side.setMaximumWidth(260)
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
        new_btn.clicked.connect(self._new_session)
        self._reg_i18n(new_btn, "chat.new_btn", "text")
        sv.addWidget(new_btn)
        cap = QLabel("ИСТОРИЯ ДИАЛОГОВ")
        cap.setObjectName("navGroup")
        self._reg_i18n(cap, "chat.history_group", "text")
        sv.addWidget(cap)
        self.sessions_list = QListWidget()
        self.sessions_list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.sessions_list.setTextElideMode(Qt.ElideRight)
        self.sessions_list.itemClicked.connect(self._on_session_clicked)
        # v0.19.0: правый клик по диалогу — меню «Удалить диалог»
        self.sessions_list.setContextMenuPolicy(Qt.CustomContextMenu)
        self.sessions_list.customContextMenuRequested.connect(self._session_menu)
        sv.addWidget(self.sessions_list, 1)
        # v0.19.0: удалить ВСЕ диалоги — сдержанная опасная кнопка с подтверждением
        del_all_btn = QPushButton("Удалить все диалоги")
        del_all_btn.setObjectName("danger")
        del_all_btn.setStyleSheet("padding: 7px 12px; font-size: 12px;")
        del_all_btn.setCursor(Qt.PointingHandCursor)
        del_all_btn.setToolTip("Стереть ВСЮ историю диалогов этого профиля.\n"
                               "Сначала спросим подтверждение — действие\n"
                               "необратимо (диалоги других профилей не трогаем).")
        del_all_btn.clicked.connect(self._delete_all_sessions)
        self._reg_i18n(del_all_btn, "chat.delete_all", "text")
        sv.addWidget(del_all_btn)
        h.addWidget(side)

        chatw = QWidget()
        self._chat_panel = chatw
        chatw.setAcceptDrops(True)
        chatw.installEventFilter(self)
        cv = QVBoxLayout(chatw)
        cv.setContentsMargins(16, 14, 16, 14)
        cv.setSpacing(10)

        # Open-WebUI UX: верхняя панель выбора модели, безлимита, режима агента, ветки и артефакта
        top_bar = FlowLayout(margin=0, spacing=8)
        self.chat_model_cb = QComboBox()
        self.chat_model_cb.setMinimumWidth(130)
        self.chat_model_cb.setToolTip("Быстрое переключение активной модели прямо в диалоге")
        self.chat_model_cb.addItem("auto")
        _no_wheel(self.chat_model_cb)
        self.chat_model_cb.currentTextChanged.connect(self._on_chat_model_picked)
        top_bar.addWidget(self.chat_model_cb)

        self.chat_unlimited_cb = QCheckBox("Безлимит")
        self.chat_unlimited_cb.setToolTip("Разрешить тяжёлые модели и длинную генерацию без жёстких ограничений")
        _unlim_init = bool(((self.cfg.get("brains") or {}).get("unlimited_heavy_mode", False)))
        self.chat_unlimited_cb.setChecked(_unlim_init)
        self.chat_unlimited_cb.toggled.connect(self._on_chat_unlimited_toggled)
        self._reg_i18n(self.chat_unlimited_cb, "chat.unlimited", "text")
        top_bar.addWidget(self.chat_unlimited_cb)

        self.agent_mode_cb = QCheckBox("Агент-планировщик")
        self.agent_mode_cb.setToolTip("Запускать Planner + AgentPool для многошаговых задач")
        self._reg_i18n(self.agent_mode_cb, "chat.agent_mode", "text")
        top_bar.addWidget(self.agent_mode_cb)

        self.regen_btn = QPushButton("Вариант")
        self.regen_btn.setObjectName("ghost")
        _rg_ic = _qicon("refresh")
        if _rg_ic is not None:
            self.regen_btn.setIcon(_rg_ic)
            self.regen_btn.setIconSize(QSize(14, 14))
        self.regen_btn.setCursor(Qt.PointingHandCursor)
        self.regen_btn.setToolTip("Сгенерировать альтернативный вариант ответа (ветка диалога)")
        self.regen_btn.clicked.connect(self._regen_last_prompt)
        self._reg_i18n(self.regen_btn, "chat.regen", "text")
        top_bar.addWidget(self.regen_btn)

        self.artifact_toggle_btn = QPushButton("Артефакт")
        self.artifact_toggle_btn.setObjectName("ghost")
        _ar_ic = _qicon("code")
        if _ar_ic is not None:
            self.artifact_toggle_btn.setIcon(_ar_ic)
            self.artifact_toggle_btn.setIconSize(QSize(14, 14))
        self.artifact_toggle_btn.setCursor(Qt.PointingHandCursor)
        self.artifact_toggle_btn.setToolTip("Показать/скрыть панель превью кода, HTML, SVG или диаграмм")
        self.artifact_toggle_btn.clicked.connect(self._toggle_artifact_panel)
        self._reg_i18n(self.artifact_toggle_btn, "chat.artifact", "text")
        top_bar.addWidget(self.artifact_toggle_btn)

        self.copy_last_btn = QPushButton("Копировать")
        self.copy_last_btn.setObjectName("ghost")
        _cp_ic = _qicon("copy")
        if _cp_ic is not None:
            self.copy_last_btn.setIcon(_cp_ic)
            self.copy_last_btn.setIconSize(QSize(14, 14))
        self.copy_last_btn.setCursor(Qt.PointingHandCursor)
        self.copy_last_btn.setToolTip("Скопировать последний ответ Ноя в буфер обмена")
        self.copy_last_btn.clicked.connect(self._copy_last_reply)
        self._reg_i18n(self.copy_last_btn, "chat.copy", "text")
        top_bar.addWidget(self.copy_last_btn)
        cv.addLayout(top_bar)

        chat_split = QSplitter(Qt.Horizontal)
        self.chat_split = chat_split
        self.chat_view = QTextBrowser()
        self.chat_view.setMinimumWidth(260)
        self.chat_view.setOpenExternalLinks(False)
        self.chat_view.setOpenLinks(False)
        self.chat_view.anchorClicked.connect(self._on_chat_anchor_clicked)
        self.chat_view.setAcceptDrops(True)
        self.chat_view.installEventFilter(self)
        self.chat_view.setStyleSheet(
            f"background:rgba(9,14,24,0.84); border:1px solid {BORDER}; border-radius:14px; padding:8px;")
        chat_split.addWidget(self.chat_view)

        self.artifact_panel = QFrame()
        self.artifact_panel.setObjectName("card")
        self.artifact_panel.setMinimumWidth(220)
        apv = QVBoxLayout(self.artifact_panel)
        apv.setContentsMargins(10, 10, 10, 10)
        apv.setSpacing(6)
        ap_head = QHBoxLayout()
        ap_head.addWidget(self._card_title("Артефакт ответа", "chat.artifact_title"))
        ap_head.addStretch(1)
        b_art_open = QPushButton("В браузер")
        b_art_open.setObjectName("ghost")
        b_art_open.setCursor(Qt.PointingHandCursor)
        b_art_open.clicked.connect(self._open_artifact_in_browser)
        self._reg_i18n(b_art_open, "chat.artifact_browser", "text")
        ap_head.addWidget(b_art_open)
        apv.addLayout(ap_head)
        self.artifact_view = QTextBrowser()
        self.artifact_view.setOpenExternalLinks(False)
        self.artifact_view.setOpenLinks(False)
        self.artifact_view.setStyleSheet(
            f"background:#070b12; border:1px solid {BORDER}; border-radius:10px; padding:8px;")
        apv.addWidget(self.artifact_view, 1)
        self.artifact_panel.setVisible(False)
        self._last_artifact_raw = ""
        self._last_user_prompt = ""
        chat_split.addWidget(self.artifact_panel)
        chat_split.setSizes([720, 320])
        cv.addWidget(chat_split, 1)

        self.attach_bar = QFrame()
        self.attach_bar.setStyleSheet(
            "background:rgba(6,182,212,0.12); border:1px solid rgba(56,189,248,0.32); border-radius:10px;")
        ab_lay = QHBoxLayout(self.attach_bar)
        ab_lay.setContentsMargins(10, 5, 8, 5)
        ab_lay.setSpacing(8)
        self.attach_lbl = QLabel("")
        self.attach_lbl.setWordWrap(True)
        self.attach_lbl.setStyleSheet("border:none; background:transparent;")
        self.attach_clear_btn = QPushButton()
        _ac_ic = _qicon("close")
        if _ac_ic is not None:
            self.attach_clear_btn.setIcon(_ac_ic)
            self.attach_clear_btn.setIconSize(QSize(12, 12))
        else:
            self.attach_clear_btn.setText("✕")
        self.attach_clear_btn.setObjectName("ghost")
        self.attach_clear_btn.setCursor(Qt.PointingHandCursor)
        self.attach_clear_btn.setFixedSize(26, 26)
        self.attach_clear_btn.setStyleSheet("padding: 0px;")
        self.attach_clear_btn.setToolTip("Убрать прикреплённые файлы")
        self.attach_clear_btn.clicked.connect(self._clear_attachments)
        ab_lay.addWidget(self.attach_lbl, 1)
        ab_lay.addWidget(self.attach_clear_btn, 0)
        self.attach_bar.setVisible(False)
        cv.addWidget(self.attach_bar)

        self.chat_followups_bar = QFrame()
        self.chat_followups_bar.setObjectName("chatFollowupsBar")
        cf_lay = QHBoxLayout(self.chat_followups_bar)
        cf_lay.setContentsMargins(10, 6, 8, 6)
        cf_lay.setSpacing(8)
        cf_lbl = QLabel("✦ Дальше:")
        cf_lbl.setStyleSheet("color:#7dd3fc; font-size:11px; font-weight:700; border:none; background:transparent;")
        cf_lay.addWidget(cf_lbl, 0)
        self.chat_followups_flow = FlowLayout(margin=0, spacing=6)
        cf_lay.addLayout(self.chat_followups_flow, 1)
        self._followup_buttons: list[QPushButton] = []
        cf_close = QPushButton()
        _cfc_ic = _qicon("close")
        if _cfc_ic is not None:
            cf_close.setIcon(_cfc_ic)
            cf_close.setIconSize(QSize(12, 12))
        else:
            cf_close.setText("✕")
        cf_close.setObjectName("ghost")
        cf_close.setCursor(Qt.PointingHandCursor)
        cf_close.setFixedSize(24, 24)
        cf_close.setStyleSheet("padding: 0px;")
        cf_close.setToolTip("Скрыть предложенные продолжения")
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

        row = QHBoxLayout()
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
        self.attach_btn.setFixedSize(44, 42)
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
        self.dictate_chat_btn.setFixedSize(44, 42)
        self.dictate_chat_btn.setStyleSheet("padding: 0px;")
        self.dictate_chat_btn.setToolTip("Надиктовать текст в поле ввода (Ctrl+Shift+D для вставки в любое окно)")
        self.dictate_chat_btn.clicked.connect(lambda: self._dictate_clicked("chat"))
        self.input = QLineEdit()
        self.input.setMinimumWidth(140)
        self.input.setPlaceholderText("Команды /, агенты @, или файл (Ctrl+V) — Enter отправит")
        self.input.setFixedHeight(42)
        self.input.setAcceptDrops(True)
        self.input.installEventFilter(self)
        self.input.returnPressed.connect(self._send)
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
        self.send_btn.setCursor(Qt.PointingHandCursor)
        self.send_btn.setMinimumWidth(96)
        self.send_btn.setFixedHeight(42)
        self.send_btn.setStyleSheet("padding: 8px 12px;")
        self.send_btn.clicked.connect(lambda _=False: self._send())
        self.cancel_btn = QPushButton(i18nmod.tr("btn.stop", getattr(self, "_ui_lang", "ru")))
        _cn_ic = _qicon("stop")
        if _cn_ic is not None:
            self.cancel_btn.setIcon(_cn_ic)
            self.cancel_btn.setIconSize(QSize(14, 14))
        self.cancel_btn.setObjectName("danger")
        self.cancel_btn.setCursor(Qt.PointingHandCursor)
        self.cancel_btn.setMinimumWidth(78)
        self.cancel_btn.setFixedHeight(42)
        self.cancel_btn.setStyleSheet("padding: 8px 10px;")
        self.cancel_btn.setToolTip("Остановить текущую генерацию ответа и речь")
        self.cancel_btn.clicked.connect(self._cancel_chat)
        self.cancel_btn.setVisible(False)
        row.addWidget(self.attach_btn)
        row.addWidget(self.dictate_chat_btn)
        row.addWidget(self.input, 1)
        row.addWidget(self.cancel_btn)
        row.addWidget(self.send_btn)
        cv.addLayout(row)

        self._append_bubble("noah",
                            f"Привет! Я — Ной, ваш живой ассистент (v{__version__}).\n"
                            "Могу, например:\n"
                            "• «что на экране?» — я посмотрю и расскажу (локально)\n"
                            "• «открой калькулятор» / «запусти браузер»\n"
                            "• «сколько места на диске?» / «какая батарея?»\n"
                            "• «напомни через час позвонить в сервис»",
                            brain="система")
        h.addWidget(chatw, 1)
        return w

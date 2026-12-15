""" Panelhomedashboardmixin feature mixin."""
from __future__ import annotations

from noah import __version__
from noah.ui.panel_helpers import greet_word, sphere_pixmap, FlowLayout, _qicon
from PySide6.QtWidgets import QWidget, QVBoxLayout, QHBoxLayout, QBoxLayout, QGridLayout, QLineEdit, QPushButton, QLabel, QProgressBar, QMessageBox, QFrame, QListWidget, QSizePolicy
from PySide6.QtCore import Qt, QTimer, QSize
from noah.ui.panel_components import _AdaptiveScrollArea
from noah import config as cfgmod
import os
import psutil
import time


class _PanelHomeDashboardMixin:
    """Panel implementation for dashboard home features."""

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

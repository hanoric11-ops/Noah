""" Paneltoolspagesmixin feature mixin."""
from __future__ import annotations

from noah import APP_NAME
from noah.ui.panel_helpers import FlowLayout, _no_wheel, RISK_LABELS
from pathlib import Path
from PySide6.QtWidgets import QWidget, QVBoxLayout, QHBoxLayout, QLineEdit, QPushButton, QLabel, QCheckBox, QComboBox, QPlainTextEdit, QGroupBox, QListWidget, QListWidgetItem, QSizePolicy
from PySide6.QtGui import QColor
from PySide6.QtCore import Qt
from noah import config as cfgmod


class _PanelToolsPagesMixin:
    """Methods composed into the desktop panel for this feature area."""

    def _automation_page(self) -> QWidget:
        w, v = self._wrap_scroll_page(
            "Автоматизация (n8n) и Веб-офис (Univer)",
            "Автообнаружение и запуск n8n, локальный движок правил «Триггер → Действие» "
            "и локальный табличный/текстовый веб-редактор Univer.",
            title_key="automation.title",
            sub_key="automation.sub",
        )
        c = self._card()
        cv = QVBoxLayout(c)
        cv.setContentsMargins(16, 14, 16, 14)
        cv.setSpacing(8)
        r_rule = FlowLayout(margin=0, spacing=8)
        self.auto_rule_name = QLineEdit()
        self.auto_rule_name.setPlaceholderText("Имя правила или ID воркфлоу")
        self.auto_rule_name.setMinimumWidth(240)
        self._reg_i18n(self.auto_rule_name, "automation.name_ph", "placeholder")
        self.auto_rule_trig = QComboBox()
        self.auto_rule_trig.addItems(["manual", "webhook", "schedule"])
        self.auto_rule_trig.setSizeAdjustPolicy(QComboBox.AdjustToContents)
        self.auto_rule_trig.setMinimumWidth(130)
        self.auto_rule_trig.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        _no_wheel(self.auto_rule_trig)
        self.auto_rule_act = QLineEdit()
        self.auto_rule_act.setPlaceholderText("Действие Ноя (напр. brain_ipw)")
        self.auto_rule_act.setMinimumWidth(240)
        self._reg_i18n(self.auto_rule_act, "automation.act_ph", "placeholder")
        r_rule.addWidget(self.auto_rule_name)
        r_rule.addWidget(self.auto_rule_trig)
        r_rule.addWidget(self.auto_rule_act)
        cv.addLayout(r_rule)
        r = FlowLayout(margin=0, spacing=8)
        for lbl, key, act in (
            ("↻ Статус n8n", "automation.status", "status"),
            ("▶ Запустить n8n", "automation.setup", "setup"),
            ("📋 Правила", "automation.rules", "rules"),
            ("🔗 Воркфлоу", "automation.workflows", "workflows"),
            ("🕘 История n8n", "automation.executions", "executions"),
            ("➕ Добавить правило", "automation.add_rule", "add_rule"),
            ("🗑 Удалить правило", "automation.del_rule", "delete_rule"),
            ("▶ Выполнить правило", "automation.trig_rule", "trigger_rule"),
            ("📊 Веб-офис (Univer)", "automation.office_url", "office_url"),
            ("📂 Файлы офиса", "automation.office_list", "office_list"),
        ):
            b = QPushButton(lbl)
            b.setObjectName("ghost")
            b.setProperty("automation_action", act)
            b.setCursor(Qt.PointingHandCursor)
            self._reg_i18n(b, key, "text")
            b.clicked.connect(lambda _=False, a=act: self.bus.send({
                "type": "automation.action",
                "action": a,
                "name": self.auto_rule_name.text().strip(),
                "workflow_id": self.auto_rule_name.text().strip() if a == "executions" else "",
                "trigger": self.auto_rule_trig.currentText() if hasattr(self, "auto_rule_trig") else "manual",
                "action_name": self.auto_rule_act.text().strip() or "brain_ipw",
            }))
            r.addWidget(b)
        b_n8n_cfg = QPushButton("⚙ Настроить n8n")
        b_n8n_cfg.setObjectName("ghost")
        b_n8n_cfg.setCursor(Qt.PointingHandCursor)
        b_n8n_cfg.setToolTip("Указать URL внешнего/локального сервера n8n и API-ключ")
        b_n8n_cfg.clicked.connect(lambda: self._open_n8n_setup_dialog())
        r.addWidget(b_n8n_cfg)
        cv.addLayout(r)
        self.automation_out = QPlainTextEdit()
        self.automation_out.setReadOnly(True)
        self.automation_out.setMinimumHeight(200)
        cv.addWidget(self.automation_out)
        v.addWidget(c)

        # Блок 4: Визуальный конструктор многошаговых сценариев (Workflow Builder)
        wf_card = self._card()
        wfv = QVBoxLayout(wf_card)
        wfv.setContentsMargins(16, 14, 16, 14)
        wfv.setSpacing(8)
        wfv.addWidget(self._card_title("Визуальный конструктор сценариев (Workflow Builder)"))
        wf_row = FlowLayout(margin=0, spacing=8)
        self.wf_tpl_cmb = QComboBox()
        self.wf_tpl_cmb.addItem("Шаблон: Контроль здоровья ПК", "system_health_watch")
        self.wf_tpl_cmb.addItem("Шаблон: Сводка дня и Companion Life", "companion_pulse")
        self.wf_tpl_cmb.addItem("Шаблон: Быстрый аудит проекта", "dev_quick_audit")
        self.wf_tpl_cmb.setSizeAdjustPolicy(QComboBox.AdjustToContents)
        self.wf_tpl_cmb.setMinimumWidth(240)
        self.wf_tpl_cmb.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)
        _no_wheel(self.wf_tpl_cmb)
        wf_row.addWidget(self.wf_tpl_cmb)
        for lbl, wact in (
            ("➕ Из шаблона", "wf_create_template"),
            ("➕ Добавить шаг", "wf_add_step"),
            ("▶ Запустить цепочку", "wf_run"),
            ("↻ Список", "wf_list"),
            ("📜 История", "wf_history"),
            ("📤 Сохранить шаблон n8n (JSON)", "wf_export_n8n"),
            ("🗑 Удалить сценарий", "wf_delete"),
        ):
            wb = QPushButton(lbl)
            wb.setObjectName("ghost")
            wb.setCursor(Qt.PointingHandCursor)
            wb.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
            wb.clicked.connect(lambda _=False, a=wact: self.bus.send({
                "type": "automation.action",
                "action": a,
                "name": (
                    self.auto_rule_name.text().strip()
                    or (
                        getattr(self, "_active_wf_name", "")
                        if a in ("wf_add_step", "wf_run", "wf_export_n8n", "wf_delete")
                        else ""
                    )
                ),
                "template_id": str(self.wf_tpl_cmb.currentData() or "system_health_watch"),
                "action_name": self.auto_rule_act.text().strip() or "brain_ipw",
                "step_title": self.auto_rule_act.text().strip() or "Шаг",
            }))
            wf_row.addWidget(wb)
        wfv.addLayout(wf_row)
        try:
            from noah.workflow_builder import create_workflow_canvas
            self.wf_canvas = create_workflow_canvas(wf_card)
            wfv.addWidget(self.wf_canvas)
        except Exception:
            self.wf_canvas = None
        v.addWidget(wf_card)

        # ---- Блок 11: Канбан-доска идей и сценариев (workflows.json) ----
        kb_card = self._card()
        kbv = QVBoxLayout(kb_card)
        kbv.setContentsMargins(16, 14, 16, 14)
        kbv.setSpacing(8)
        kbv.addWidget(self._card_title("Канбан-доска: Идея → План → В работе → Готово"))
        kb_ctrl = FlowLayout(margin=0, spacing=8)
        self.kb_title_ed = QLineEdit()
        self.kb_title_ed.setPlaceholderText("Новая идея или задача для доски…")
        self.kb_title_ed.setMinimumWidth(220)
        self.kb_col_cmb = QComboBox()
        for col_k, col_lbl in (("idea", "Идея"), ("plan", "План"), ("doing", "В работе"), ("done", "Готово")):
            self.kb_col_cmb.addItem(col_lbl, col_k)
        _no_wheel(self.kb_col_cmb)
        btn_kb_add = QPushButton("＋ Карточка")
        btn_kb_add.setObjectName("primary")
        btn_kb_add.setCursor(Qt.PointingHandCursor)
        btn_kb_add.clicked.connect(self._kanban_add_clicked)
        btn_kb_move = QPushButton("↪ Перенести в колонку")
        btn_kb_move.setObjectName("ghost")
        btn_kb_move.setCursor(Qt.PointingHandCursor)
        btn_kb_move.clicked.connect(self._kanban_move_clicked)
        btn_kb_del = QPushButton("✕ Удалить")
        btn_kb_del.setObjectName("danger")
        btn_kb_del.setCursor(Qt.PointingHandCursor)
        btn_kb_del.clicked.connect(self._kanban_del_clicked)
        btn_kb_ref = QPushButton("↻ Обновить")
        btn_kb_ref.setObjectName("ghost")
        btn_kb_ref.setCursor(Qt.PointingHandCursor)
        btn_kb_ref.clicked.connect(lambda: self.bus.send({"type": "automation.action", "action": "wf_kanban_board"}))
        kb_ctrl.addWidget(self.kb_title_ed)
        kb_ctrl.addWidget(self.kb_col_cmb)
        kb_ctrl.addWidget(btn_kb_add)
        kb_ctrl.addWidget(btn_kb_move)
        kb_ctrl.addWidget(btn_kb_del)
        kb_ctrl.addWidget(btn_kb_ref)
        kbv.addLayout(kb_ctrl)

        kb_cols_row = QHBoxLayout()
        kb_cols_row.setSpacing(8)
        self._kanban_lists: dict[str, QListWidget] = {}
        for col_k, col_lbl in (("idea", "💡 Идея"), ("plan", "🗺 План"), ("doing", "⚙ В работе"), ("done", "✅ Готово")):
            col_box = QVBoxLayout()
            col_box.setSpacing(4)
            col_box.addWidget(QLabel(col_lbl))
            lst = QListWidget()
            lst.setMaximumHeight(130)
            lst.itemClicked.connect(lambda _it, ck=col_k: self._kanban_select_col(ck))
            self._kanban_lists[col_k] = lst
            col_box.addWidget(lst)
            kb_cols_row.addLayout(col_box, 1)
        kbv.addLayout(kb_cols_row)
        self._kanban_active_col = "idea"
        v.addWidget(kb_card)
        v.addStretch(1)
        return w

    def _kanban_select_col(self, col_k: str) -> None:
        self._kanban_active_col = str(col_k or "idea")

    def _kanban_selected_card_id(self) -> str:
        lists = getattr(self, "_kanban_lists", {}) or {}
        act_col = getattr(self, "_kanban_active_col", "idea")
        ordered = [act_col] + [k for k in lists if k != act_col]
        for ck in ordered:
            lst = lists.get(ck)
            if lst is not None and lst.currentItem() is not None:
                cid = str(lst.currentItem().data(Qt.UserRole) or "")
                if cid:
                    return cid
        return ""

    def _kanban_add_clicked(self) -> None:
        ttl = self.kb_title_ed.text().strip() if hasattr(self, "kb_title_ed") else ""
        if not ttl:
            return
        col = str(self.kb_col_cmb.currentData() or "idea")
        self.kb_title_ed.clear()
        self.bus.send({"type": "automation.action", "action": "wf_kanban_add", "title": ttl, "column": col})

    def _kanban_move_clicked(self) -> None:
        cid = self._kanban_selected_card_id()
        if not cid:
            return
        col = str(self.kb_col_cmb.currentData() or "plan")
        self.bus.send({"type": "automation.action", "action": "wf_kanban_move", "card_id": cid, "column": col})

    def _kanban_del_clicked(self) -> None:
        cid = self._kanban_selected_card_id()
        if not cid:
            return
        self.bus.send({"type": "automation.action", "action": "wf_kanban_delete", "card_id": cid})

    def _fill_kanban_board(self, kb: dict) -> None:
        lists = getattr(self, "_kanban_lists", {}) or {}
        cols = kb.get("columns") if isinstance(kb, dict) else {}
        if not isinstance(cols, dict):
            return
        selected = self._kanban_selected_card_id()
        for ck, lst in lists.items():
            lst.clear()
            for card in (cols.get(ck) or [])[:30]:
                it = QListWidgetItem(str(card.get("title") or ""))
                it.setData(Qt.UserRole, str(card.get("id") or ""))
                lst.addItem(it)
                if selected and it.data(Qt.UserRole) == selected:
                    lst.setCurrentItem(it)
                    self._kanban_select_col(ck)

    def _search_agents_page(self) -> QWidget:
        w, v = self._wrap_scroll_page(
            "Умный поиск (FTS5 + DeepDoc) и Агенты-руки",
            "Полнотекстовый FTS5-поиск по файлам, индексация DOCX/PDF/MD в RAG, "
            "автономный браузер Browser-use, автообнаружение CLI, GUI OCR и SkillForge.",
            title_key="search_agents.title",
            sub_key="search_agents.sub",
        )
        c = self._card()
        cv = QVBoxLayout(c)
        cv.setContentsMargins(16, 14, 16, 14)
        cv.setSpacing(8)
        self.sa_query = QLineEdit()
        self.sa_query.setPlaceholderText("Запрос для FTS5-поиска или задача для браузер-агента…")
        self._reg_i18n(self.sa_query, "search_agents.query_ph", "placeholder")
        cv.addWidget(self.sa_query)
        doc_row = QHBoxLayout()
        self.sa_doc_path = QLineEdit()
        self.sa_doc_path.setPlaceholderText("Путь к документу (.md, .txt, .docx, .pdf) для DeepDoc RAG…")
        self._reg_i18n(self.sa_doc_path, "search_agents.doc_ph", "placeholder")
        b_sa_browse = QPushButton("📄 Файл…")
        b_sa_browse.setObjectName("ghost")
        b_sa_browse.setCursor(Qt.PointingHandCursor)
        self._reg_i18n(b_sa_browse, "btn.browse", "text")
        b_sa_browse.clicked.connect(lambda: self._browse_into(
            self.sa_doc_path, mode="file", caption="Документ для индексации",
            filt="Documents (*.md *.txt *.docx *.pdf *.py);;All Files (*)",
        ))
        b_sa_folder = QPushButton("📁 Папка…")
        b_sa_folder.setObjectName("ghost")
        b_sa_folder.setCursor(Qt.PointingHandCursor)
        b_sa_folder.clicked.connect(lambda: self._browse_into(
            self.sa_doc_path, mode="dir", caption="Папка проекта или документов для RAG / Code-агента",
        ))
        doc_row.addWidget(self.sa_doc_path, 1)
        doc_row.addWidget(b_sa_browse)
        doc_row.addWidget(b_sa_folder)
        cv.addLayout(doc_row)
        r = FlowLayout(margin=0, spacing=8)
        for lbl, key, act in (
            ("🔎 FTS5 поиск", "search_agents.fts", "fts_search"),
            ("📑 В RAG (DeepDoc)", "search_agents.ingest", "ingest_doc"),
            ("📁 Добавить папку в RAG", "search_agents.rag_add", "rag_add_folder"),
            ("↻ Обновить папки RAG", "search_agents.rag_sync", "rag_sync"),
            ("📋 Папки RAG", "search_agents.rag_list", "rag_list"),
            ("🗑 Убрать папку RAG", "search_agents.rag_remove", "rag_remove"),
            ("📚 Поиск по папкам RAG", "search_agents.rag_query", "rag_query"),
            ("🧭 Code-агент: обзор", "search_agents.code_inspect", "code_inspect"),
            ("📝 Code-агент: план", "search_agents.code_plan", "code_plan"),
            ("🧪 Code-агент: проверки", "search_agents.code_check", "code_check"),
            ("🚀 Запустить в браузере", "search_agents.browser_run", "browser_search"),
            ("🌐 Browser статус", "search_agents.browser", "browser_status"),
            ("⬇ Установить Browser-use", "search_agents.browser_install", "browser_install"),
            ("⌨ CLI утилиты", "search_agents.cli", "cli_discover"),
            ("👁 GUI снимок", "search_agents.gui", "gui_observe"),
            ("✨ Предложить навык", "search_agents.skill", "skill_suggest"),
        ):
            b = QPushButton(lbl)
            b.setObjectName("ghost")
            b.setCursor(Qt.PointingHandCursor)
            self._reg_i18n(b, key, "text")
            b.clicked.connect(lambda _=False, a=act: self._run_search_agent_action(a))
            r.addWidget(b)
        for lbl, comp, act in (
            ("🎭 SillyTavern мост", "sillytavern", "bridge_config"),
            ("🔄 Карточки ST⇄Ной", "sillytavern", "sync_cards"),
            ("🐍 Ouroboros статус", "ouroboros", "status"),
            ("📦 Песочница Ouroboros", "ouroboros", "prepare_workspace"),
        ):
            bc = QPushButton(lbl)
            bc.setObjectName("ghost")
            bc.setCursor(Qt.PointingHandCursor)
            bc.clicked.connect(lambda _=False, cp=comp, a=act: self.bus.send({
                "type": "companion.action",
                "companion": cp,
                "action": a,
                "target": "search_agents",
                "prompt": self.sa_query.text().strip(),
                "workspace": self.sa_doc_path.text().strip(),
            }))
            r.addWidget(bc)
        cv.addLayout(r)
        self.search_agents_out = QPlainTextEdit()
        self.search_agents_out.setReadOnly(True)
        self.search_agents_out.setMinimumHeight(210)
        cv.addWidget(self.search_agents_out)
        v.addWidget(c)
        v.addStretch(1)
        return w

    def _run_search_agent_action(self, act: str) -> None:
        if hasattr(self, "search_agents_out"):
            if act == "browser_install":
                self.search_agents_out.setPlainText(
                    "⏳ Устанавливаю browser-use и Chromium-движок в отдельную среду\n"
                    "(при первом запуске это может занять 1–2 минуты — пожалуйста, подождите)..."
                )
            elif act == "browser_search":
                self.search_agents_out.setPlainText(
                    "⏳ Запускаю автономный браузер (browser-use) и выполняю задачу..."
                )
            elif act == "browser_status":
                self.search_agents_out.setPlainText("⏳ Проверяю статус browser-use...")
        doc_path = self.sa_doc_path.text().strip()
        q_txt = self.sa_query.text().strip()
        if act in ("rag_query", "rag_add_folder", "rag_remove"):
            resolved_path = doc_path
        else:
            resolved_path = doc_path or q_txt
        self.bus.send({
            "type": "search_agents.action",
            "action": act,
            "query": q_txt,
            "path": resolved_path,
        })

    def _mind_pro_page(self) -> QWidget:
        w, v = self._wrap_scroll_page(
            "Разум PRO: Мозги, Безлимит, Дообучение и Код-ревью",
            "Адаптивный роутинг под тип задачи, выгрузка LLM из VRAM для Студии, "
            "безлимитный режим, QLoRA/Unsloth датасет + журнал и двухфазное код-ревью.",
            title_key="mind_pro.title",
            sub_key="mind_pro.sub",
        )
        c = self._card()
        cv = QVBoxLayout(c)
        cv.setContentsMargins(16, 14, 16, 14)
        cv.setSpacing(8)
        top_flags = FlowLayout(margin=0, spacing=12)
        self.mp_unlimited = QCheckBox("Безлимитный режим тяжёлых операций (unlimited_heavy_mode)")
        self.mp_unlimited.setChecked(bool(((self.cfg.get("brains") or {}).get("unlimited_heavy_mode", False))))
        self._reg_i18n(self.mp_unlimited, "mind_pro.unlimited", "text")
        self.mp_unlimited.toggled.connect(self._on_mp_unlimited_toggled)
        top_flags.addWidget(self.mp_unlimited)
        self.mp_review_use_llm = QCheckBox("LLM-глубина Code Review")
        self._reg_i18n(self.mp_review_use_llm, "mind_pro.use_llm", "text")
        top_flags.addWidget(self.mp_review_use_llm)
        cv.addLayout(top_flags)
        file_row = QHBoxLayout()
        self.mp_review_path = QLineEdit()
        self.mp_review_path.setPlaceholderText("Путь к .py/.js файлу для код-ревью или скрипту train_unsloth.py…")
        self._reg_i18n(self.mp_review_path, "mind_pro.file_ph", "placeholder")
        b_mp_browse = QPushButton("📄 Обзор…")
        b_mp_browse.setObjectName("ghost")
        b_mp_browse.setCursor(Qt.PointingHandCursor)
        self._reg_i18n(b_mp_browse, "btn.browse", "text")
        b_mp_browse.clicked.connect(lambda: self._browse_into(
            self.mp_review_path, mode="file", caption="Файл для Code Review / обучения",
            filt="Code & Scripts (*.py *.js *.ts *.java *.json);;All Files (*)",
        ))
        file_row.addWidget(self.mp_review_path, 1)
        file_row.addWidget(b_mp_browse)
        cv.addLayout(file_row)
        r = FlowLayout(margin=0, spacing=8)
        for lbl, key, act, dry in (
            ("↻ Статус мозгов и GPU", "mind_pro.status", "status", False),
            ("🧹 Освободить VRAM", "mind_pro.release_vram", "release_vram", False),
            ("📦 Экспорт QLoRA + журнал", "mind_pro.ft_prepare", "finetune_prepare", False),
            ("🧪 Пробный прогон QLoRA", "mind_pro.ft_dry", "finetune_launch", True),
            ("🚀 Запустить QLoRA/Unsloth", "mind_pro.ft_launch", "finetune_launch", False),
            ("🔬 Код-ревью файла", "mind_pro.code_review", "code_review", False),
            ("🧠 Консолидировать память", "mind_pro.consolidate", "consolidate", False),
            ("🛡 Чекпоинты", "mind_pro.checkpoints", "checkpoints", False),
        ):
            b = QPushButton(lbl)
            b.setObjectName("ghost")
            b.setCursor(Qt.PointingHandCursor)
            self._reg_i18n(b, key, "text")
            b.clicked.connect(lambda _=False, a=act, dr=dry: self.bus.send({
                "type": "mind_pro.action",
                "action": a,
                "path": self.mp_review_path.text().strip(),
                "script_path": (
                    self.mp_review_path.text().strip()
                    if (
                        self.mp_review_path.text().strip().endswith(".py")
                        and (
                            any(tok in Path(self.mp_review_path.text().strip()).name.lower()
                                for tok in ("train", "qlora", "unsloth", "finetune"))
                            or not getattr(self, "_mp_script_path", "")
                        )
                    )
                    else str(getattr(self, "_mp_script_path", "") or "")
                ),
                "dry_run": dr,
                "use_llm": self.mp_review_use_llm.isChecked() if hasattr(self, "mp_review_use_llm") else False,
                "unlimited": self.mp_unlimited.isChecked(),
            }))
            r.addWidget(b)
        cv.addLayout(r)
        self.mind_pro_out = QPlainTextEdit()
        self.mind_pro_out.setReadOnly(True)
        self.mind_pro_out.setMinimumHeight(175)
        cv.addWidget(self.mind_pro_out)
        v.addWidget(c)
        v.addStretch(1)
        return w

    def _actions_page(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(22, 20, 22, 20)
        v.setSpacing(12)
        cap = QLabel("Действия — все умения Ной")
        cap.setObjectName("page")
        self._reg_i18n(cap, "actions.title", "text")
        v.addWidget(cap)
        sub = QLabel("Каждое действие помечено уровнем риска: «безопасно» выполняется сразу, "
                     "«с подтверждением» — только после вашего разрешения. Вы можете задать "
                     "индивидуальное правило для любого действия ниже.")
        sub.setObjectName("pageSub")
        sub.setWordWrap(True)
        self._reg_i18n(sub, "actions.sub", "text")
        v.addWidget(sub)
        self._build_os_control_autonomy(v)
        self.actions_filter = QLineEdit()
        self.actions_filter.setPlaceholderText("Поиск действия по названию или описанию (например: job, models, appgen, exo)…")
        self.actions_filter.setClearButtonEnabled(True)
        self.actions_filter.textChanged.connect(self._filter_actions_list)
        self._reg_i18n(self.actions_filter, "actions.filter_ph", "placeholder")
        v.addWidget(self.actions_filter)
        self.actions_list = QListWidget()
        self.actions_list.setWordWrap(True)
        self.actions_list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.actions_list.currentItemChanged.connect(self._on_action_selected)
        v.addWidget(self.actions_list, 1)

        prow = QHBoxLayout()
        prow.setSpacing(8)
        plab = QLabel("Правило для выбранного:")
        plab.setObjectName("pageSub")
        self._reg_i18n(plab, "actions.rule_lbl", "text")
        self.cmb_action_policy = QComboBox()
        self.cmb_action_policy.addItem("По умолчанию (auto)", "auto")
        self.cmb_action_policy.addItem("Всегда разрешать (safe)", "safe")
        self.cmb_action_policy.addItem("Всегда спрашивать (confirm)", "confirm")
        self.cmb_action_policy.addItem("Запретить (deny)", "deny")
        _no_wheel(self.cmb_action_policy)
        b_apply = QPushButton("Применить правило")
        b_apply.setCursor(Qt.PointingHandCursor)
        b_apply.clicked.connect(self._apply_action_policy)
        self._reg_i18n(b_apply, "actions.rule_apply", "text")
        prow.addWidget(plab)
        prow.addWidget(self.cmb_action_policy, 1)
        prow.addWidget(b_apply)
        v.addLayout(prow)
        return w

    def _build_os_control_autonomy(self, parent_layout) -> None:
        """Expose only catalogued low-risk reversible OS operations as opt-in autonomy."""
        group = QGroupBox("Ограниченная автономность управления ОС")
        layout = QVBoxLayout(group)
        layout.setSpacing(6)
        description = QLabel(
            "Автоматически могут выполняться только явно отмеченные обратимые операции "
            "текущего пользователя без повышения прав. Инвентаризация, статусы защиты "
            "и остальные операции всегда требуют отдельного подтверждения. "
            "Mind/EvolutionEngine эти полномочия не получают."
        )
        description.setWordWrap(True)
        description.setObjectName("pageSub")
        layout.addWidget(description)

        mode_row = QHBoxLayout()
        mode_row.addWidget(QLabel("Режим:"))
        self.cmb_os_control_autonomy = QComboBox()
        self.cmb_os_control_autonomy.addItem("Только отдельные подтверждения", "confirm_only")
        self.cmb_os_control_autonomy.addItem("Ограниченный — разрешённые ниже операции", "bounded")
        _no_wheel(self.cmb_os_control_autonomy)
        mode_row.addWidget(self.cmb_os_control_autonomy, 1)
        layout.addLayout(mode_row)

        try:
            from noah.actions.os_control import auto_allowlist_options
            options = auto_allowlist_options()
        except Exception:
            options = ()
        current_cfg = getattr(self, "cfg", {})
        os_cfg = current_cfg.get("os_control") if isinstance(current_cfg, dict) else {}
        if not isinstance(os_cfg, dict):
            os_cfg = {}
        configured = os_cfg.get("auto_allowlist") or []
        configured_ids = (
            {str(item).strip() for item in configured}
            if isinstance(configured, (list, tuple, set)) else set()
        )
        valid_ids = {spec.operation_id for spec in options}

        self.os_control_allowlist_checkboxes = {}
        for spec in options:
            checkbox = QCheckBox(f"{spec.title} ({spec.operation_id})")
            checkbox.setChecked(spec.operation_id in configured_ids)
            checkbox.setToolTip(
                f"Область: {spec.scope}. Права: {spec.required_privilege}. "
                "Подтверждение нельзя заменить общим правилом для действия."
            )
            self.os_control_allowlist_checkboxes[spec.operation_id] = checkbox
            layout.addWidget(checkbox)
        if not valid_ids:
            unavailable = QLabel("Нет операций, подходящих для автономного режима.")
            unavailable.setObjectName("pageSub")
            layout.addWidget(unavailable)

        save_button = QPushButton("Сохранить полномочия ОС")
        save_button.setCursor(Qt.PointingHandCursor)
        save_button.clicked.connect(self._apply_os_control_autonomy)
        layout.addWidget(save_button)
        parent_layout.addWidget(group)

        mode = str(os_cfg.get("autonomy_mode") or "confirm_only").strip().lower()
        if mode not in {"bounded", "confirm_only"}:
            mode = "confirm_only"
        mode_index = self.cmb_os_control_autonomy.findData(mode)
        if mode_index >= 0:
            self.cmb_os_control_autonomy.setCurrentIndex(mode_index)

    def _apply_os_control_autonomy(self) -> None:
        mode = str(self.cmb_os_control_autonomy.currentData() or "confirm_only")
        if mode not in {"bounded", "confirm_only"}:
            mode = "confirm_only"
        try:
            from noah.actions.os_control import configure_autonomy_policy
        except Exception:
            self._toast(APP_NAME, "Каталог полномочий ОС недоступен; настройки не изменены.", 5000)
            return
        checkboxes = getattr(self, "os_control_allowlist_checkboxes", {})
        selected_ids = [
            operation_id
            for operation_id, checkbox in checkboxes.items()
            if checkbox.isChecked()
        ]

        try:
            cfg = cfgmod.load()
        except Exception:
            cfg = None
        if not isinstance(cfg, dict):
            self._toast(APP_NAME, "Не удалось прочитать настройки; полномочия ОС не изменены.", 5000)
            return
        try:
            cfg = configure_autonomy_policy(cfg, mode, selected_ids)
        except Exception:
            self._toast(APP_NAME, "Не удалось проверить разрешённые операции; полномочия ОС не изменены.", 5000)
            return
        try:
            cfgmod.save(cfg)
        except Exception:
            self._toast(APP_NAME, "Не удалось сохранить настройки; полномочия ОС не обновлены.", 5000)
            return
        self.cfg = cfg
        self.bus.send({"type": "config.updated"})
        self.bus.send({"type": "actions.list"})
        self._toast(APP_NAME, "Ограниченные полномочия ОС сохранены.", 4000)

    def _on_action_selected(self, cur, _prev=None) -> None:
        if cur is None:
            return
        name = str(cur.data(Qt.UserRole) or "")
        if not name:
            return
        pol = str(((self.cfg.get("actions") or {}).get("overrides") or {}).get(name, "auto") or "auto")
        idx = self.cmb_action_policy.findData(pol)
        if idx >= 0:
            self.cmb_action_policy.setCurrentIndex(idx)

    def _apply_action_policy(self) -> None:
        it = self.actions_list.currentItem()
        if it is None:
            self._toast(APP_NAME, "Сначала выберите действие в списке.", 4000)
            return
        name = str(it.data(Qt.UserRole) or "")
        if not name:
            return
        pol = str(self.cmb_action_policy.currentData() or "auto")
        if pol == "safe" and bool(it.data(Qt.UserRole + 1)):
            self._toast(APP_NAME, "Для этого действия общий safe не снимает проверку каждой операции.", 5000)
            return
        cfg = cfgmod.load()
        ov = cfg.setdefault("actions", {}).setdefault("overrides", {})
        if pol == "auto":
            ov.pop(name, None)
        else:
            ov[name] = pol
        cfgmod.save(cfg)
        self.cfg = cfg
        self.bus.send({"type": "config.updated"})
        self.bus.send({"type": "actions.list"})
        self._toast(APP_NAME, f"Правило для «{name}»: {self.cmb_action_policy.currentText()}", 4000)

    def _filter_actions_list(self, _text: str = "") -> None:
        self._fill_actions(list(getattr(self, "_actions_cache", []) or []))

    def _fill_actions(self, items: list[dict]) -> None:
        self._actions_cache = items
        q = str(self.actions_filter.text() if hasattr(self, "actions_filter") else "").strip().lower()
        cur_name = ""
        if self.actions_list.currentItem() is not None:
            cur_name = str(self.actions_list.currentItem().data(Qt.UserRole) or "")
        self.actions_list.clear()
        risk_colors = {"safe": "#34d399", "confirm": "#fbbf24", "динамический": "#8fd7ff", "deny": "#fca5a5"}
        pol_labels = {"safe": "правило: разрешено всегда",
                      "confirm": "правило: спрашивать всегда",
                      "deny": "правило: запрещено"}
        overrides = ((self.cfg.get("actions") or {}).get("overrides") or {})
        reselect = None
        for a in items:
            name = str(a.get("name") or "")
            desc_s = str(a.get("description") or "")
            if q and q not in name.lower() and q not in desc_s.lower():
                continue
            risk = a.get("risk", "динамический")
            pol = str(a.get("policy") or overrides.get(name, "auto") or "auto")
            policy_locked = bool(a.get("policy_locked", False))
            disp_risk = pol if pol in ("safe", "confirm", "deny") else risk
            color = risk_colors.get(disp_risk, "#d8cff2")
            badge = f" · [{pol_labels[pol]}]" if pol in pol_labels else ""
            title = f"{name}   ·   {RISK_LABELS.get(risk, risk)}{badge}"
            row = QListWidgetItem(f"{title}\n   {a.get('description', '')}")
            row.setData(Qt.UserRole, name)
            row.setData(Qt.UserRole + 1, policy_locked)
            row.setForeground(QColor(color))
            row.setToolTip(
                f"Действие: {name}\n"
                f"Риск: {RISK_LABELS.get(risk, risk)} · Политика: {pol}\n"
                + ("Ограничение: общий safe не понижает риск операции.\n" if policy_locked else "")
                + f"Что делает: {desc_s or 'Встроенное умение Ноя.'}"
            )
            self.actions_list.addItem(row)
            if name == cur_name:
                reselect = row
        if reselect is not None:
            self.actions_list.setCurrentItem(reselect)

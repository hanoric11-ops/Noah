"""Core settings-tab builders."""
from __future__ import annotations

from noah.ui.panel_helpers import _no_wheel
from pathlib import Path
from uuid import uuid4
from PySide6.QtWidgets import QHBoxLayout, QLineEdit, QPushButton, QLabel, QCheckBox, QComboBox, QFormLayout, QGroupBox, QFileDialog, QSizePolicy, QSpinBox
from PySide6.QtCore import Qt
from noah import supervisor as supervisor_mod


class _PanelSettingsCoreMixin:
    """Construct the profile, model, routing, privacy, and integration sections."""

    def _build_settings_identity_profiles(self, iv):
        gb_me = QGroupBox("Знакомство")
        self._reg_i18n(gb_me, "settings.gb.me", "title")
        flm = QFormLayout(gb_me)
        _prof = self.cfg.get("profiles", {})
        _prof_data = (_prof.get("data") or {}).get(str(_prof.get("active") or "default")) or {}
        _pname = str(_prof_data.get("user_name") or self.cfg.get("user_name", ""))
        self.ed_user_name = QLineEdit(_pname)
        self.ed_user_name.setPlaceholderText("Как к вам обращаться (например, Илья)")
        self._reg_i18n(self.ed_user_name, "settings.ph.user_name", "placeholder")
        self._reg_form_row(flm, "Ваше имя:", self.ed_user_name, "settings.lbl.user_name")
        iv.addWidget(gb_me)

        # Фаза 5 «Профили»: для нескольких людей за одним ПК
        gb_prof = QGroupBox("Профили — если за компьютером сидят несколько людей")
        self._reg_i18n(gb_prof, "settings.gb.prof", "title")
        flp = QFormLayout(gb_prof)
        self.cb_profile = QComboBox()
        self.cb_profile.addItems(self._profiles_known or ["default"])
        self.cb_profile.setCurrentText(self._profile_v)
        _no_wheel(self.cb_profile)
        self.btn_profile_switch = QPushButton("Переключить")
        self.btn_profile_switch.setObjectName("ghost")
        self.btn_profile_switch.setCursor(Qt.PointingHandCursor)
        self.btn_profile_switch.clicked.connect(lambda: self.bus.send(
            {"type": "profile.switch", "name": self.cb_profile.currentText()}))
        prow = QHBoxLayout()
        prow.addWidget(self.cb_profile, 1)
        prow.addWidget(self.btn_profile_switch)
        flp.addRow("Активный профиль:", prow)
        self.cb_ask_profile = QCheckBox("При запуске спрашивать, кто за компьютером")
        self.cb_ask_profile.setChecked(bool(_prof.get("ask_on_start", False)))
        flp.addRow(self.cb_ask_profile)
        self.cb_wizard = QCheckBox("Анкета-знакомство при первом запуске профиля "
                                   "(вопросы о вкусах — для рекомендаций)")
        self.cb_wizard.setChecked(bool(_prof.get("wizard_on_start", True)))
        flp.addRow(self.cb_wizard)
        prof_hint = QLabel(
            "У каждого профиля СВОИ диалоги, память, напоминания, имя и город — "
            "знания и привычки не перемешаются. Переключать можно прямо в диалоге: "
            "«я Аня», «меня зовут Аня», «профиль Аня», или кнопкой «Профиль» в меню "
            "слева, или вопросом «кто за компьютером?». Напоминания срабатывают "
            "только у активного профиля.")
        prof_hint.setObjectName("pageSub")
        prof_hint.setWordWrap(True)
        flp.addRow(prof_hint)
        iv.addWidget(gb_prof)
        self._settings_extra.append(gb_prof)

    def _build_settings_local_brain(self, iv):
        gb_local = QGroupBox("Локальный мозг (Ollama / llama.cpp PrismML) — основной")
        self._reg_i18n(gb_local, "settings.gb.local", "title")
        fl = QFormLayout(gb_local)
        self.cmb_local_provider = QComboBox()
        self.cmb_local_provider.addItems(["ollama", "llamacpp"])
        self.cmb_local_provider.setCurrentText(str(self.cfg["brains"]["local"].get("provider", "ollama")))
        _no_wheel(self.cmb_local_provider)
        self.cmb_local_provider.setToolTip(
            "ollama — внешний сервис Ollama; llamacpp — встроенный адаптивный llama-server "
            "(поддержка обычных GGUF и Ternary-Bonsai-2.5-27B Q2_0 с оффлоадом в RAM).")
        self._reg_form_row(fl, "Движок локально:", self.cmb_local_provider, "settings.lbl.local_engine")
        self.cmb_local_flavor = QComboBox()
        self.cmb_local_flavor.addItems(["auto", "prismml", "stock"])
        self.cmb_local_flavor.setCurrentText(str(self.cfg["brains"]["local"].get("flavor", "auto")))
        _no_wheel(self.cmb_local_flavor)
        self.cmb_local_flavor.setToolTip(
            "auto — предпочитает форк PrismML-Eng/llama.cpp (если есть) и совместим со стоковым; "
            "prismml — форк PrismML с быстрым Q2_0/MTP; stock — стандартный llama.cpp.")
        _flav_row = QHBoxLayout()
        _flav_row.addWidget(self.cmb_local_flavor, 1)
        self.btn_setup_prismml = QPushButton("Скачать PrismML")
        self.btn_setup_prismml.setObjectName("ghost")
        self.btn_setup_prismml.setCursor(Qt.PointingHandCursor)
        self.btn_setup_prismml.setToolTip(
            "Скачать прекомпилированный адаптивный бинарник PrismML-Eng/llama.cpp "
            "(CUDA 12.4 / Vulkan / CPU под Windows или Linux)")
        self.btn_setup_prismml.clicked.connect(self._setup_prismml_clicked)
        self._reg_i18n(self.btn_setup_prismml, "settings.btn.prismml", "text")
        _flav_row.addWidget(self.btn_setup_prismml, 0)
        self._reg_form_row(fl, "Сборка llama.cpp:", _flav_row, "settings.lbl.local_flavor")
        self.ed_vram_cap = QLineEdit(str(self.cfg["brains"].get("vram_cap_gb", 8.0)))
        self.ed_vram_cap.setPlaceholderText("8.0 (лимит VRAM на массовых ПК с оффлоадом в RAM)")
        self._reg_form_row(fl, "Потолок VRAM (ГБ):", self.ed_vram_cap, "settings.lbl.vram_cap")
        self.ed_base_url = QLineEdit(self.cfg["brains"]["local"]["base_url"])

        def _sync_local_base_url(prov: str) -> None:
            p_low = str(prov or "").strip().lower()
            cur = self.ed_base_url.text().strip()
            ollama_defs = {"", "http://localhost:11434", "http://127.0.0.1:11434"}
            llama_defs = {"", "http://127.0.0.1:8080/v1", "http://localhost:8080/v1", "http://127.0.0.1:8080"}
            if p_low == "llamacpp" and cur.rstrip("/") in ollama_defs:
                self.ed_base_url.setText("http://127.0.0.1:8080/v1")
            elif p_low == "ollama" and cur.rstrip("/") in llama_defs:
                self.ed_base_url.setText("http://localhost:11434")

        self.cmb_local_provider.currentTextChanged.connect(_sync_local_base_url)
        _sync_local_base_url(self.cmb_local_provider.currentText())
        self.cb_model = QComboBox()
        self.cb_model.setEditable(True)
        self.cb_model.addItem("auto")
        local_cfg = self.cfg["brains"]["local"]
        model_field = "model" if self.cmb_local_provider.currentText() == "llamacpp" else "preferred_model"
        self.cb_model.setCurrentText(str(local_cfg.get(model_field) or "auto"))
        _no_wheel(self.cb_model)
        self.ed_num_ctx = QLineEdit(str(self.cfg["brains"]["local"].get("num_ctx", 8192)))
        self._reg_form_row(fl, "Адрес сервера:", self.ed_base_url, "settings.lbl.server_url")
        row = QHBoxLayout()
        self.refresh_btn = QPushButton("Обновить список")
        self.refresh_btn.setObjectName("ghost")
        self.refresh_btn.clicked.connect(self._refresh_models)
        self.cmb_local_provider.currentTextChanged.connect(self._local_engine_changed)
        self.ed_base_url.editingFinished.connect(self._refresh_models)
        self._reg_i18n(self.refresh_btn, "settings.btn.refresh_list", "text")
        row.addWidget(self.cb_model, 1)
        row.addWidget(self.refresh_btn)
        self._reg_form_row(fl, "Модель:", row, "settings.lbl.model")
        self.btn_local_recommendations = QPushButton("Подбор моделей и оценка скорости…")
        self.btn_local_recommendations.setObjectName("ghost")
        self.btn_local_recommendations.setToolTip("Сравнить оценки llmfit и явно выбрать установленную модель")
        self.btn_local_recommendations.clicked.connect(self._show_local_recommendations)
        fl.addRow(self.btn_local_recommendations)
        # подсказка: модели зрения не годятся для диалога (зацикливаются)
        self.local_model_hint = QLabel("")
        self.local_model_hint.setObjectName("pageSub")
        self.local_model_hint.setWordWrap(True)
        fl.addRow(self.local_model_hint)
        self.lbl_model_sources = QLabel(
            "Источники моделей и движка: "
            "HuggingFace (https://huggingface.co/Qwen · bartowski · prism-ml/Ternary-Bonsai-2.5-27B-GGUF · "
            "notmax123/BlueV3-onnx · istupakov/gigaam-v3-onnx · https://hf-mirror.com) · "
            "GitHub (https://github.com/PrismML-Eng/llama.cpp · https://github.com/ggml-org/llama.cpp · "
            "https://github.com/hanoric11-ops/Noah)"
        )
        self.lbl_model_sources.setObjectName("pageSub")
        self.lbl_model_sources.setWordWrap(True)
        self.lbl_model_sources.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Minimum)
        self.lbl_model_sources.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.lbl_model_sources.setToolTip(
            "Прямые проверенные источники локальных моделей (HuggingFace + hf-mirror) и движков llama.cpp (GitHub). "
            "Полная карта ссылок (HF / GitHub / 3D) также доступна в разделе «Безопасность»."
        )
        fl.addRow("Источники моделей:", self.lbl_model_sources)

        def _local_model_hint_update(text: str) -> None:
            t = str(text or "").lower()
            if any(v in t for v in ("moondream", "llava", "minicpm-v", "bakllava")):
                self.local_model_hint.setText(
                    f"⚠ «{text}» — модель ЗРЕНИЯ: она описывает картинки, но почти не умеет "
                    "вести диалог (зацикливается, выдаёт бессвязный текст). Для разговоров "
                    "поставьте чат-модель: ollama pull qwen3:4b (2,6 ГБ) — и выберите её здесь. "
                    "Moondream оставьте для «Модели зрения» ниже.")
                self.local_model_hint.setStyleSheet("color:#fbbf24;")
            else:
                self.local_model_hint.setText("")
                self.local_model_hint.setStyleSheet("")

        self.cb_model.currentTextChanged.connect(_local_model_hint_update)
        _local_model_hint_update(self.cb_model.currentText())
        self.ed_num_predict = QLineEdit(str(self.cfg["brains"]["local"].get("num_predict", 3072)))
        self.ed_num_predict.setPlaceholderText("3072 (или до 16384) — предел длины ответа. Больше — длинные ответы не обрываются")
        context_row = QHBoxLayout()
        context_row.addWidget(self.ed_num_ctx, 1)
        self.btn_detect_context = QPushButton("Определить и выбрать…")
        self.btn_detect_context.setToolTip("Узнать лимит модели и выбрать размер контекста в токенах")
        self.btn_detect_context.clicked.connect(self._choose_local_context)
        context_row.addWidget(self.btn_detect_context)
        self._reg_form_row(fl, "Контекст (num_ctx):", context_row, "settings.lbl.num_ctx")
        self._reg_form_row(fl, "Максимум ответа (токены):", self.ed_num_predict, "settings.lbl.num_predict")
        # Выбор слоёв GPU (brains.local.num_gpu) для Ollama и llama.cpp
        self.cmb_num_gpu = QComboBox()
        self.cmb_num_gpu.setEditable(True)
        _no_wheel(self.cmb_num_gpu)
        for _lbl_g, _val_g in (
            ("Авто (GPU если есть, -1)", -1),
            ("Только процессор (CPU, 0)", 0),
            ("Частично (16 слоёв на GPU)", 16),
            ("Много (24 слоя на GPU)", 24),
            ("Максимум на GPU (все слои, 99)", 99),
        ):
            self.cmb_num_gpu.addItem(_lbl_g, _val_g)
        try:
            _cur_ng = int(self.cfg["brains"]["local"].get("num_gpu", -1))
        except (TypeError, ValueError):
            _cur_ng = -1
        _ng_idx = self.cmb_num_gpu.findData(_cur_ng)
        if _ng_idx >= 0:
            self.cmb_num_gpu.setCurrentIndex(_ng_idx)
        else:
            self.cmb_num_gpu.setCurrentText(str(_cur_ng))
        self.cmb_num_gpu.setToolTip(
            "Сколько слоёв локальной модели переносить на видеокарту:\n"
            "• -1 (Авто) — движок сам решает по видеопамяти;\n"
            "• 0 — только процессор (экономит всю видеопамять);\n"
            "• 16 / 24 / 99 — принудительно (можно ввести своё число).")
        self._reg_form_row(fl, "Слои на видеокарте (num_gpu):", self.cmb_num_gpu, "settings.lbl.num_gpu")
        _hw_row = QHBoxLayout()
        self.lbl_hw_status = QLabel("")
        self.lbl_hw_status.setObjectName("pageSub")
        self.lbl_hw_status.setWordWrap(True)
        self.btn_hw_refresh = QPushButton("Обновить")
        self.btn_hw_refresh.setObjectName("ghost")
        self.btn_hw_refresh.setCursor(Qt.PointingHandCursor)
        self.btn_hw_refresh.setToolTip("Перепроверить видеокарту, свободную VRAM и ускорители")
        self.btn_hw_refresh.clicked.connect(lambda: self._refresh_hw_status(force=True))
        self._reg_i18n(self.btn_hw_refresh, "btn.refresh", "text")
        _hw_row.addWidget(self.lbl_hw_status, 1)
        _hw_row.addWidget(self.btn_hw_refresh, 0)
        self._reg_form_row(fl, "Железо и VRAM:", _hw_row, "settings.lbl.hw_vram")
        self._refresh_hw_status(force=False)
        self.cmb_setup_profile = QComboBox()
        _no_wheel(self.cmb_setup_profile)
        for _prof_lbl, _prof_val in (
            ("Умный автоподбор под ваш ПК (рекомендуется)", "recommended"),
            ("Лёгкий режим (CPU / до 2.6 ГБ)", "lite"),
            ("Максимальное качество (16+ ГБ RAM / GPU)", "performance"),
            ("Ручной / только облако (без автозагрузки)", "manual"),
        ):
            self.cmb_setup_profile.addItem(_prof_lbl, _prof_val)
        _cur_sp = str(self.cfg["brains"].get("setup_profile", "recommended") or "recommended").strip().lower()
        _sp_idx = self.cmb_setup_profile.findData(_cur_sp)
        self.cmb_setup_profile.setCurrentIndex(_sp_idx if _sp_idx >= 0 else 0)
        self.cmb_setup_profile.setToolTip(
            "Профиль подбора локальных ИИ-моделей при первом запуске или переподборе."
        )
        self._reg_form_row(fl, "Профиль моделей ИИ:", self.cmb_setup_profile, "settings.lbl.setup_profile")

        _mdir_row = QHBoxLayout()
        self.ed_models_dir = QLineEdit(str(self.cfg["brains"].get("models_dir", "") or ""))
        self.ed_models_dir.setPlaceholderText("Автовыбор лучшего диска (или укажите свой путь, например D:\\Noah\\models)")
        self.btn_models_dir_browse = QPushButton("Обзор…")
        self.btn_models_dir_browse.setObjectName("ghost")
        self.btn_models_dir_browse.setCursor(Qt.PointingHandCursor)

        def _pick_models_dir() -> None:
            start_dir = self.ed_models_dir.text().strip() or str(Path.home())
            chosen = QFileDialog.getExistingDirectory(self, "Папка для хранения моделей ИИ", start_dir)
            if chosen:
                self.ed_models_dir.setText(chosen)

        self.btn_models_dir_browse.clicked.connect(_pick_models_dir)
        self._reg_i18n(self.btn_models_dir_browse, "btn.browse", "text")
        _mdir_row.addWidget(self.ed_models_dir, 1)
        _mdir_row.addWidget(self.btn_models_dir_browse, 0)
        self._reg_form_row(fl, "Папка моделей ИИ:", _mdir_row, "settings.lbl.models_dir")

        _prov_row = QHBoxLayout()
        self.lbl_storage_dir = QLabel(self._format_storage_label())
        self.lbl_storage_dir.setObjectName("pageSub")
        self.lbl_storage_dir.setWordWrap(True)
        self.btn_autoprovision = QPushButton("Подобрать и скачать всё")
        self.btn_autoprovision.setObjectName("ghost")
        self.btn_autoprovision.setCursor(Qt.PointingHandCursor)
        self.btn_autoprovision.setToolTip(
            "Проверить ресурсы ПК и диски, выбрать оптимальный диск и автоматически "
            "скачать локальную модель чата, модель зрения (VLM) и движок llama-server"
        )
        self.btn_autoprovision.clicked.connect(lambda: self._maybe_start_autoprovision(manual=True))
        self._reg_i18n(self.btn_autoprovision, "settings.btn.autoprovision", "text")
        _prov_row.addWidget(self.lbl_storage_dir, 1)
        _prov_row.addWidget(self.btn_autoprovision, 0)
        self._reg_form_row(fl, "Хранилище и комплект:", _prov_row, "settings.lbl.storage")
        # v0.8.0 «Скорость»: без размышлений и с коротким контекстом
        self.cb_fast = QCheckBox("Быстрый режим: без размышлений, короткий контекст — ответ за 1–3 с")
        self.cb_fast.setChecked(bool(self.cfg["brains"]["local"].get("fast", True)))
        self._reg_i18n(self.cb_fast, "settings.cb.fast", "text")
        fl.addRow(self.cb_fast)
        fast_hint = QLabel(
            "Быстрый режим отключает скрытые «размышления» qwen3 (они съедали до 80% времени), "
            "сокращает контекст и подкачивает модель в память заранее (прогрев при старте). "
            "Ответы приходят потоково — первые слова видны уже через секунду. "
            "Для скорости 1–3 с на процессоре поставьте qwen3:4b (ollama pull qwen3:4b): "
            "модели 7b–8b физически не могут отвечать за 3 секунды на процессоре.")
        fast_hint.setObjectName("pageSub")
        fast_hint.setWordWrap(True)
        fl.addRow(fast_hint)
        iv.addWidget(gb_local)

    def _build_settings_cloud_brain(self, iv):
        gb_cloud = QGroupBox("Облачный мозг (ускорение, бесплатный тариф)")
        self._reg_i18n(gb_cloud, "settings.gb.cloud", "title")
        flc = QFormLayout(gb_cloud)
        self.cb_cloud_on = QCheckBox("Включить облако (нужен бесплатный API-ключ)")
        self.cb_cloud_on.setChecked(bool(self.cfg["brains"]["cloud"].get("enabled")))
        self._reg_i18n(self.cb_cloud_on, "settings.cb.cloud_on", "text")
        self.cmb_provider = QComboBox()
        self.cmb_provider.addItems(["groq", "openrouter", "glm", "glm_bigmodel"])
        self.cmb_provider.setCurrentText(self.cfg["brains"]["cloud"].get("provider", "groq"))
        _no_wheel(self.cmb_provider)
        self.ed_api_key = QLineEdit(self.cfg["brains"]["cloud"].get("api_key", ""))
        self.ed_api_key.setPlaceholderText("Вставьте ключ (хранится только на вашем ПК)")
        self._autostrip(self.ed_api_key)
        self.ed_cloud_model = QLineEdit(self.cfg["brains"]["cloud"].get("model", ""))
        self.cmb_provider.currentTextChanged.connect(
            lambda p: self._sync_model_default(p, self.ed_cloud_model))
        self._sync_model_default(self.cmb_provider.currentText(), self.ed_cloud_model)
        flc.addRow(self.cb_cloud_on)
        self._reg_form_row(flc, "Провайдер:", self.cmb_provider, "settings.lbl.provider")
        cloud_key_row = QHBoxLayout()
        cloud_key_row.addWidget(self.ed_api_key, 1)
        cloud_key_row.addWidget(self._mk_test_btn(
            "cloud", self.cmb_provider, self.ed_api_key, self.ed_cloud_model))
        self._reg_form_row(flc, "API-ключ:", cloud_key_row, "settings.lbl.api_key")
        cloud_model_row = QHBoxLayout()
        cloud_model_row.addWidget(self.ed_cloud_model, 1)
        cloud_model_row.addWidget(self._mk_pick_btn(
            "cloud", self.cmb_provider, self.ed_api_key, self.ed_cloud_model))
        self._reg_form_row(flc, "Модель:", cloud_model_row, "settings.lbl.model")
        cloud_hint = QLabel(
            "Ной сам опознаёт платформу по виду ключа (gsk_… — Groq, sk-or-… — OpenRouter, "
            "32 шестнадцатеричных знака — bigmodel.cn, «32 знака.хвост» — Z.ai) и при ошибке "
            "сам перебирает бесплатные модели и родственный эндпоинт. Кнопка «Подобрать» "
            "спрашивает у API список моделей и подставляет бесплатную. Если видите «код 1113 / "
            "недостаточно баланса» — ключ создан в разделе GLM Coding Plan (там ключи "
            "НЕ работают с обычным API): создайте ключ в разделе обычного API (z.ai → API Keys) "
            "или возьмите его на open.bigmodel.cn.")
        cloud_hint.setObjectName("pageSub")
        cloud_hint.setWordWrap(True)
        flc.addRow(cloud_hint)
        key_help_row = QHBoxLayout()
        self.btn_key_help = QPushButton("Как получить бесплатный ключ")
        self.btn_key_help.setObjectName("ghost")
        self.btn_key_help.setCursor(Qt.PointingHandCursor)
        self.btn_key_help.setToolTip("Пошаговая инструкция: где именно создавать ключ, "
                                     "чтобы GLM-flash работал бесплатно (и почему бывает код 1113)")
        self.btn_key_help.clicked.connect(self._key_help_dialog)
        self._reg_i18n(self.btn_key_help, "settings.btn.key_help", "text")
        key_help_row.addWidget(self.btn_key_help)
        key_help_row.addStretch(1)
        flc.addRow(key_help_row)
        iv.addWidget(gb_cloud)

    def _build_settings_specialists(self, iv, spec_boxes):
        # мозги-специалисты (Фаза 4.6 «Три мозга») — поиск и саморазвитие
        spec_cfg = self.cfg["brains"].get("specialists", {})
        self._spec_widgets: dict[str, dict] = {}
        spec_roles = (
            ("search", "Поиск в интернете",
             "Обрабатывает результаты «поищи в интернете». Например: glm-4.5-flash, z-ai/glm-4.5-air:free или локальная GGUF (llamacpp)"),
            ("selfdev", "Саморазвитие",
             "Разбирает отчёты «проверь себя». Например: bonsai-2.5-27b-q2 (llamacpp), glm-4.5-flash или z-ai/glm-4.5-air:free"),
        )
        for role, title, hint in spec_roles:
            sc = spec_cfg.get(role, {})
            gb = QGroupBox(f"Мозг-специалист: {title}")
            self._reg_i18n(gb, f"settings.gb.spec_{role}", "title")
            fls2 = QFormLayout(gb)
            cb_on = QCheckBox("Включить этого специалиста")
            cb_on.setChecked(bool(sc.get("enabled", False)))
            fls2.addRow(cb_on)
            cmb = QComboBox()
            cmb.addItems(["llamacpp", "glm", "glm_bigmodel", "openrouter", "groq"])
            cmb.setCurrentText(str(sc.get("provider", "glm")))
            _no_wheel(cmb)
            fls2.addRow("Провайдер:", cmb)
            ed_key = QLineEdit(str(sc.get("api_key", "")))
            ed_key.setPlaceholderText("API-ключ (для облака) или пусто для локального llamacpp")
            self._autostrip(ed_key)
            ed_model = QLineEdit(str(sc.get("model", "")))
            ed_model.setPlaceholderText(hint)
            cmb.currentTextChanged.connect(
                lambda p, w=ed_model: self._sync_model_default(p, w))
            self._sync_model_default(cmb.currentText(), ed_model)
            ed_base = QLineEdit(str(sc.get("base_url", "")))
            ed_base.setPlaceholderText("Свой адрес (например http://127.0.0.1:8081 для отдельного llama-server)")
            key_row = QHBoxLayout()
            key_row.addWidget(ed_key, 1)
            key_row.addWidget(self._mk_test_btn(role, cmb, ed_key, ed_model, ed_base))
            fls2.addRow("API-ключ:", key_row)
            model_row = QHBoxLayout()
            model_row.addWidget(ed_model, 1)
            model_row.addWidget(self._mk_pick_btn(role, cmb, ed_key, ed_model, ed_base))
            fls2.addRow("Модель:", model_row)
            fls2.addRow("Свой адрес:", ed_base)
            hl = QLabel("Модель выбирать на сайте не нужно — Ной подберёт её сам: по виду ключа "
                        "опознаёт платформу (gsk_… — Groq, sk-or-… — OpenRouter, 32 знака — "
                        "bigmodel.cn), кнопкой «Подобрать» спрашивает у API список моделей, а при "
                        "ошибке сам перебирает бесплатные (glm-4.7-flash, glm-4.5-flash — бесплатны). "
                        "Ключ хранится только на вашем ПК; если специалист выключен или сбойнул — "
                        "роль подхватит основной мозг.")
            hl.setObjectName("pageSub")
            hl.setWordWrap(True)
            fls2.addRow(hl)
            iv.addWidget(gb)
            spec_boxes.append(gb)
            self._settings_extra.append(gb)
            self._spec_widgets[role] = {"enabled": cb_on, "provider": cmb,
                                        "key": ed_key, "model": ed_model,
                                        "base_url": ed_base}

    def _build_settings_routing(self, iv):
        gb_route = QGroupBox("Маршрутизация, поведение и безопасность")
        self._reg_i18n(gb_route, "settings.gb.route", "title")
        flr = QFormLayout(gb_route)
        self.cmb_route = QComboBox()
        self.cmb_route.addItems(["local_first", "cloud_first", "local_only"])
        self.cmb_route.setCurrentText(self.cfg["brains"].get("route_mode", "local_first"))
        _no_wheel(self.cmb_route)
        self._reg_form_row(flr, "Режим:", self.cmb_route, "settings.lbl.route_mode")
        _hx_cfg = self.cfg.get("helix", {}) or {}
        _hx_sw = _hx_cfg.get("switchyard", {}) or {}
        self.cmb_helix_guardrails = QComboBox()
        for _glbl, _gval in (
            ("Стандартный (блокировка инъекций в каналах и гостях)", "standard"),
            ("Строгий (строгая фильтрация jailbreak и PII)", "strict"),
            ("Выкл (только базовый Надзиратель)", "off"),
        ):
            self.cmb_helix_guardrails.addItem(_glbl, _gval)
        _gidx = self.cmb_helix_guardrails.findData(str(_hx_cfg.get("guardrails_mode", "standard")))
        self.cmb_helix_guardrails.setCurrentIndex(_gidx if _gidx >= 0 else 0)
        _no_wheel(self.cmb_helix_guardrails)
        flr.addRow("NeMo Guardrails:", self.cmb_helix_guardrails)
        self.cmb_helix_switchyard = QComboBox()
        for _slbl, _sval in (
            ("Выкл (классический роутер Ноя)", "off"),
            ("capability_router (сложное → сильная, простое → быстрая)", "capability_router"),
            ("stage_router (сначала быстрая → эскалация по уверенности)", "stage_router"),
            ("random_routing (A/B распределение 80/20)", "random_routing"),
        ):
            self.cmb_helix_switchyard.addItem(_slbl, _sval)
        _cur_sw = str(_hx_sw.get("strategy", "capability_router")) if _hx_sw.get("enabled") else "off"
        _sidx = self.cmb_helix_switchyard.findData(_cur_sw)
        self.cmb_helix_switchyard.setCurrentIndex(_sidx if _sidx >= 0 else 0)
        _no_wheel(self.cmb_helix_switchyard)
        flr.addRow("NeMo Switchyard:", self.cmb_helix_switchyard)
        self.cb_confirm_all = QCheckBox("Подтверждать ВСЕ действия (включая чтение)")
        self.cb_confirm_all.setChecked(bool(self.cfg.get("actions", {}).get("confirm_all")))
        self._reg_i18n(self.cb_confirm_all, "settings.cb.confirm_all", "text")
        flr.addRow(self.cb_confirm_all)
        self.cb_privacy = QCheckBox("Блокировать облако, если в сообщении есть номер карты")
        self.cb_privacy.setChecked(bool(self.cfg.get("privacy", {}).get("block_cloud_on_card_numbers", True)))
        self._reg_i18n(self.cb_privacy, "settings.cb.privacy", "text")
        flr.addRow(self.cb_privacy)
        self.cb_auto_adapt = QCheckBox("Автоадаптация белых списков (безопасные API из настроек)")
        try:
            _aa_def = bool((self.cfg.get("security") or {}).get("auto_adapt_whitelist", supervisor_mod.is_auto_adapt_enabled()))
        except Exception:
            _aa_def = True
        self.cb_auto_adapt.setChecked(_aa_def)
        self._reg_i18n(self.cb_auto_adapt, "settings.cb.auto_adapt", "text")
        flr.addRow(self.cb_auto_adapt)
        self.cb_allow_safe_sites = QCheckBox("Доступ ко всем безопасным сайтам (кроме фишинга и опасных зон)")
        try:
            _as_def = bool((self.cfg.get("security") or {}).get("allow_all_safe_sites", supervisor_mod.is_allow_all_safe_sites()))
        except Exception:
            _as_def = False
        self.cb_allow_safe_sites.setChecked(_as_def)
        self._reg_i18n(self.cb_allow_safe_sites, "settings.cb.allow_safe_sites", "text")
        flr.addRow(self.cb_allow_safe_sites)
        _guard_simple_row = QHBoxLayout()
        self.lbl_guard_summary = QLabel("🛡 Страж активен")
        self.lbl_guard_summary.setObjectName("pageSub")
        self.lbl_guard_summary.setWordWrap(True)
        btn_open_guard = QPushButton("Белые списки →")
        btn_open_guard.setObjectName("miniGhost")
        btn_open_guard.setCursor(Qt.PointingHandCursor)
        btn_open_guard.clicked.connect(lambda: self._switch_page(self.PAGE_SECURITY))
        self._reg_i18n(btn_open_guard, "settings.btn.open_guard", "text")
        _guard_simple_row.addWidget(self.lbl_guard_summary, 1)
        _guard_simple_row.addWidget(btn_open_guard)
        self._reg_form_row(flr, "Сетевой щит:", _guard_simple_row, "settings.lbl.net_shield")
        iv.addWidget(gb_route)

    def _build_settings_selfdev_usage(self, iv):
        # Саморазвитие: приоритет фонового анализа при работе ПК + ночной режим
        _mcfg = self.cfg.get("mind", {})
        gb_selfdev = QGroupBox("Саморазвитие (приоритет фона при работе ПК + ночной режим)")
        self._reg_i18n(gb_selfdev, "settings.gb.selfdev", "title")
        flsd = QFormLayout(gb_selfdev)
        self.cmb_selfdev_mode = QComboBox()
        for _sm_lbl, _sm_val in (
            ("Фон (приоритет при простое ПК), ночью дополнительно", "background_first"),
            ("Только в фоне при работе ПК (ночь отключена)", "background_only"),
            ("Только ночью (23:00–07:00)", "night_only"),
        ):
            self.cmb_selfdev_mode.addItem(_sm_lbl, _sm_val)
        _cur_sm = str(_mcfg.get("selfdev_mode", "background_first"))
        _sm_idx = self.cmb_selfdev_mode.findData(_cur_sm)
        self.cmb_selfdev_mode.setCurrentIndex(_sm_idx if _sm_idx >= 0 else 0)
        _no_wheel(self.cmb_selfdev_mode)
        flsd.addRow("Режим самоанализа:", self.cmb_selfdev_mode)
        self.ed_selfdev_idle = QLineEdit(str(_mcfg.get("idle_wait_sec", 180)))
        self.ed_selfdev_idle.setPlaceholderText("180 — секунд тишины в чате перед фоновым запуском")
        flsd.addRow("Пауза простоя, с:", self.ed_selfdev_idle)
        self.ed_selfdev_port = QLineEdit(str(self.cfg["brains"]["local"].get("selfdev_port", 8081)))
        self.ed_selfdev_port.setPlaceholderText("8081 — отдельный порт локального llama-server для selfdev")
        flsd.addRow("Порт selfdev llama.cpp:", self.ed_selfdev_port)
        sd_hint = QLabel(
            "Компьютер не обязан работать всю ночь: по умолчанию Ной запускает "
            "самоанализ в фоне во время обычной работы ПК (когда вы не пишете в чат) "
            "и, если ПК остался включён ночью, делает дополнительный прогон 23:00–07:00.")
        sd_hint.setObjectName("pageSub")
        sd_hint.setWordWrap(True)
        flsd.addRow(sd_hint)
        iv.addWidget(gb_selfdev)
        self._settings_extra.append(gb_selfdev)

        # Учёт активности требует отдельного явного согласия пользователя.
        _usage_cfg = _mcfg.get("usage_patterns") or {}
        if not isinstance(_usage_cfg, dict):
            _usage_cfg = {}
        gb_usage = QGroupBox("Учёт активности (отдельное согласие, по умолчанию выключен)")
        fl_usage = QFormLayout(gb_usage)
        self.cb_usage_enabled = QCheckBox(
            "Даю согласие на локальный учёт использования Noah и приложений"
        )
        self.cb_usage_enabled.setChecked(bool(_usage_cfg.get("enabled", False)))
        self.cb_usage_enabled.setToolTip(
            "Без этого согласия новые данные не собираются."
        )
        fl_usage.addRow(self.cb_usage_enabled)

        self.cb_usage_paused = QCheckBox(
            "Пауза: временно прекратить новый сбор, сохранив уже собранные сводки"
        )
        self.cb_usage_paused.setChecked(bool(_usage_cfg.get("paused", False)))
        fl_usage.addRow(self.cb_usage_paused)

        self.cb_usage_monitor_apps = QCheckBox(
            "Учитывать активные приложения (имя процесса и активное время)"
        )
        self.cb_usage_monitor_apps.setChecked(
            bool(_usage_cfg.get("monitor_os_apps", True))
        )
        fl_usage.addRow(self.cb_usage_monitor_apps)

        _excluded_apps = _usage_cfg.get("excluded_apps", [])
        if isinstance(_excluded_apps, str):
            _excluded_apps = _excluded_apps.split(",")
        if not isinstance(_excluded_apps, (list, tuple, set)):
            _excluded_apps = []
        self.ed_usage_excluded_apps = QLineEdit(
            ", ".join(str(app).strip() for app in _excluded_apps if str(app).strip())
        )
        self.ed_usage_excluded_apps.setPlaceholderText(
            "например: firefox.exe, chrome.exe, code"
        )
        self.ed_usage_excluded_apps.setToolTip(
            "Имена процессов через запятую; исключения влияют на новый учёт приложений, "
            "а сохранённую историю не удаляют."
        )
        fl_usage.addRow("Не учитывать приложения:", self.ed_usage_excluded_apps)

        self.sp_usage_idle = QSpinBox()
        self.sp_usage_idle.setRange(30, 3600)
        self.sp_usage_idle.setSuffix(" с")
        try:
            self.sp_usage_idle.setValue(
                max(30, min(3600, int(_usage_cfg.get("idle_after_seconds", 120))))
            )
        except (TypeError, ValueError, OverflowError):
            self.sp_usage_idle.setValue(120)
        fl_usage.addRow("Порог простоя:", self.sp_usage_idle)

        self.sp_usage_retention = QSpinBox()
        self.sp_usage_retention.setRange(7, 365)
        self.sp_usage_retention.setSuffix(" дней")
        try:
            self.sp_usage_retention.setValue(
                max(7, min(365, int(_usage_cfg.get("retention_days", 90))))
            )
        except (TypeError, ValueError, OverflowError):
            self.sp_usage_retention.setValue(90)
        fl_usage.addRow("Срок хранения:", self.sp_usage_retention)

        _usage_hint = QLabel(
            "Сохраняются только ID используемых функций Noah и, если включено, "
            "имя foreground-процесса с грубой оценкой активного времени. Не читаются "
            "заголовки окон, сайты/URL, нажатия клавиш, файлы, переписки, буфер обмена "
            "или снимки экрана. Данные хранятся отдельно для каждого профиля; анализ "
            "агрегатов выполняется только локальной моделью. Пауза оставляет историю; "
            "отключение согласия прекращает новый сбор и анализ, а сохранённая история "
            "остаётся до срока хранения или ручного удаления."
        )
        _usage_hint.setObjectName("pageSub")
        _usage_hint.setWordWrap(True)
        fl_usage.addRow(_usage_hint)

        self.lbl_usage_status = QLabel("")
        self.lbl_usage_status.setObjectName("pageSub")
        self.lbl_usage_status.setWordWrap(True)
        fl_usage.addRow(self.lbl_usage_status)

        self.btn_usage_clear = QPushButton("Удалить сохранённые данные…")
        self.btn_usage_clear.setObjectName("ghost")
        self.btn_usage_clear.setCursor(Qt.PointingHandCursor)
        self.btn_usage_clear.clicked.connect(self._usage_clear_clicked)
        fl_usage.addRow("Удаление:", self.btn_usage_clear)

        def _refresh_usage_status(*_args) -> None:
            if not self.cb_usage_enabled.isChecked():
                status = "Статус: согласие выключено — новые данные не собираются."
            elif self.cb_usage_paused.isChecked():
                status = "Статус: пауза — сохранённая история остаётся доступна локальному анализу."
            elif self.cb_usage_monitor_apps.isChecked():
                status = "Статус: сбор включён — учитываются функции Noah и активные приложения."
            else:
                status = "Статус: сбор включён — учитываются только ID функций Noah."
            self.lbl_usage_status.setText(status)

        self.cb_usage_enabled.toggled.connect(_refresh_usage_status)
        self.cb_usage_paused.toggled.connect(_refresh_usage_status)
        self.cb_usage_monitor_apps.toggled.connect(_refresh_usage_status)
        _refresh_usage_status()
        iv.addWidget(gb_usage)
        return gb_selfdev, gb_usage

    def _build_settings_exo_cluster(self, iv) -> None:
        """Настройки явно включаемого узла Exo; сетевой опрос только по кнопке."""
        exo_cfg = ((self.cfg.get("brains") or {}).get("exo") or {})
        group = QGroupBox("Локальный кластер Exo (экспериментально)")
        self._reg_i18n(group, "settings.gb.exo", "title")
        form = QFormLayout(group)
        self.cb_exo_enabled = QCheckBox("Разрешить отправку запросов на настроенные узлы")
        self.cb_exo_enabled.setChecked(bool(exo_cfg.get("enabled", False)))
        form.addRow(self.cb_exo_enabled)

        self.ed_exo_nodes = QLineEdit(", ".join(str(x) for x in (exo_cfg.get("nodes") or [])))
        self.ed_exo_nodes.setPlaceholderText("HTTPS URL с IP-адресами узлов, через запятую; DNS-имена пока не поддерживаются")
        form.addRow("HTTPS-узлы:", self.ed_exo_nodes)

        self.ed_exo_api_key = QLineEdit(str(exo_cfg.get("api_key") or ""))
        self.ed_exo_api_key.setEchoMode(QLineEdit.Password)
        self.ed_exo_api_key.setPlaceholderText("Bearer-токен удалённого узла; не передавать по HTTP")
        form.addRow("Токен узла:", self.ed_exo_api_key)

        self.btn_exo_status = QPushButton("Проверить подключение")
        self.btn_exo_status.clicked.connect(
            lambda: self.bus.send({"type": "quick.run", "name": "exo_status"})
        )
        form.addRow(self.btn_exo_status)
        hint = QLabel(
            "По умолчанию выключено. Проверка узлов выполняется только по кнопке. "
            "Удалённые узлы требуют HTTPS и Bearer-токен; запрос отправляется только "
            "после подтверждения. Не добавляйте узел, которому не доверяете."
        )
        hint.setObjectName("pageSub")
        hint.setWordWrap(True)
        form.addRow(hint)
        iv.addWidget(group)
        self._settings_extra.append(group)

    def _build_settings_core_sections(self, w, iv):
        _spec_boxes: list = []
        self._build_settings_identity_profiles(iv)
        self._build_settings_local_brain(iv)
        self._build_settings_exo_cluster(iv)
        self._build_settings_cloud_brain(iv)
        self._build_settings_specialists(iv, _spec_boxes)
        self._build_settings_routing(iv)
        gb_selfdev, gb_usage = self._build_settings_selfdev_usage(iv)

        # Интеграции: Почта IMAP/SMTP (Яндекс, Mail.ru, Gmail, несколько ящиков) и VirusTotal API
        _ecfg = self.cfg.get("email", {})
        _sec_vt = (self.cfg.get("security", {}) or {}).get("virustotal", {}) or {}
        gb_integ = QGroupBox("Почта (IMAP / SMTP — Яндекс, Mail.ru, Gmail, несколько ящиков) и безопасность")
        self._reg_i18n(gb_integ, "settings.gb.integ", "title")
        flin = QFormLayout(gb_integ)
        self.cb_email_on = QCheckBox("Включить почту (стандартный IMAP/SMTP для чтения и отправки писем)")
        self.cb_email_on.setChecked(bool(_ecfg.get("enabled", True)))
        flin.addRow(self.cb_email_on)

        self._email_accounts_data: list[dict] = [
            dict(a) for a in (_ecfg.get("accounts") or []) if isinstance(a, dict)
        ]
        if not self._email_accounts_data and (_ecfg.get("address") or _ecfg.get("password")):
            self._email_accounts_data.append({
                **{k: v for k, v in _ecfg.items() if k not in {"accounts", "active_account", "enabled"}},
                "id": str(_ecfg.get("address") or _ecfg.get("preset") or "yandex"),
            })

        _acc_row = QHBoxLayout()
        self.cmb_email_accounts = QComboBox()
        _no_wheel(self.cmb_email_accounts)
        _btn_acc_add = QPushButton("＋ Добавить ящик")
        _btn_acc_add.setObjectName("miniGhost")
        _btn_acc_add.setCursor(Qt.PointingHandCursor)
        _btn_acc_del = QPushButton("🗑")
        _btn_acc_del.setObjectName("miniGhost")
        _btn_acc_del.setCursor(Qt.PointingHandCursor)
        _btn_acc_del.setToolTip("Удалить выбранный почтовый ящик")
        _acc_row.addWidget(self.cmb_email_accounts, 1)
        _acc_row.addWidget(_btn_acc_add)
        _acc_row.addWidget(_btn_acc_del)
        flin.addRow("Почтовые ящики:", _acc_row)

        self.cmb_email_preset = QComboBox()
        self.cmb_email_preset.addItems(["yandex", "mailru", "gmail", "custom"])
        self.cmb_email_preset.setCurrentText(str(_ecfg.get("preset", "yandex")))
        _no_wheel(self.cmb_email_preset)
        flin.addRow("Почтовый сервис:", self.cmb_email_preset)
        self.ed_email_addr = QLineEdit(str(_ecfg.get("address", "")))
        self.ed_email_addr.setPlaceholderText("user@yandex.ru / user@gmail.com")
        flin.addRow("Email (логин):", self.ed_email_addr)
        self.ed_email_pass = QLineEdit(str(_ecfg.get("password", "")))
        self.ed_email_pass.setEchoMode(QLineEdit.Password)
        self.ed_email_pass.setPlaceholderText("Пароль приложения (Яндекс ID / Google App Password)")
        flin.addRow("Пароль приложения:", self.ed_email_pass)
        self.ed_email_imap = QLineEdit(str(_ecfg.get("imap_host", "imap.yandex.ru")))
        self.ed_email_smtp = QLineEdit(str(_ecfg.get("smtp_host", "smtp.yandex.ru")))
        flin.addRow("IMAP-сервер:", self.ed_email_imap)
        flin.addRow("SMTP-сервер:", self.ed_email_smtp)

        def _mail_port_value(raw, default: int) -> int:
            if raw is None or raw == "":
                return default
            if isinstance(raw, (int, str)) and not isinstance(raw, bool):
                try:
                    port = int(raw)
                    if 1 <= port <= 65535:
                        return port
                except ValueError:
                    pass
            # Keep invalid settings visibly invalid until the user fixes them.
            return 0

        self.sp_email_imap_port = QSpinBox()
        self.sp_email_smtp_port = QSpinBox()
        for field, key, default in ((self.sp_email_imap_port, "imap_port", 993),
                                    (self.sp_email_smtp_port, "smtp_port", 465)):
            field.setRange(0, 65535)
            field.setSpecialValueText("Исправьте порт")
            field.setValue(_mail_port_value(_ecfg.get(key), default))
            _no_wheel(field)
        self.cb_email_imap_ssl = QCheckBox("Прямой TLS (иначе STARTTLS)")
        self.cb_email_imap_ssl.setChecked(bool(_ecfg.get("use_ssl", True)))
        self.cmb_email_smtp_tls = QComboBox()
        for label, mode in (("Авто по порту", "auto"), ("Прямой TLS", "implicit"), ("STARTTLS", "starttls")):
            self.cmb_email_smtp_tls.addItem(label, mode)
        _no_wheel(self.cmb_email_smtp_tls)
        self.cmb_email_smtp_tls.setCurrentIndex(self.cmb_email_smtp_tls.findData(_ecfg.get("smtp_tls_mode") or "auto"))
        flin.addRow("Порт IMAP:", self.sp_email_imap_port)
        flin.addRow("Защита IMAP:", self.cb_email_imap_ssl)
        flin.addRow("Порт SMTP:", self.sp_email_smtp_port)
        flin.addRow("Защита SMTP:", self.cmb_email_smtp_tls)

        def _refresh_mail_accounts_combo(select_idx: int = 0) -> None:
            self.cmb_email_accounts.blockSignals(True)
            self.cmb_email_accounts.clear()
            if not self._email_accounts_data:
                self.cmb_email_accounts.addItem("(основной ящик)", -1)
            else:
                for i, acc in enumerate(self._email_accounts_data):
                    addr = str(acc.get("address") or "(новый ящик)")
                    pr = str(acc.get("preset") or "custom")
                    self.cmb_email_accounts.addItem(f"[{pr}] {addr}", i)
                if 0 <= select_idx < len(self._email_accounts_data):
                    self.cmb_email_accounts.setCurrentIndex(select_idx)
            self.cmb_email_accounts.blockSignals(False)

        loaded_mail_idx = -1

        def _load_mail_account_fields(idx: int) -> None:
            nonlocal loaded_mail_idx
            loaded_mail_idx = idx
            if not (0 <= idx < len(self._email_accounts_data)):
                return
            acc = self._email_accounts_data[idx]
            self.cmb_email_preset.blockSignals(True)
            self.cmb_email_preset.setCurrentText(str(acc.get("preset") or "yandex"))
            self.cmb_email_preset.blockSignals(False)
            self.ed_email_addr.setText(str(acc.get("address") or ""))
            self.ed_email_pass.setText(str(acc.get("password") or ""))
            self.ed_email_imap.setText(str(acc.get("imap_host") or "imap.yandex.ru"))
            self.ed_email_smtp.setText(str(acc.get("smtp_host") or "smtp.yandex.ru"))
            self.sp_email_imap_port.setValue(_mail_port_value(acc.get("imap_port"), 993))
            self.sp_email_smtp_port.setValue(_mail_port_value(acc.get("smtp_port"), 465))
            self.cb_email_imap_ssl.setChecked(bool(acc.get("use_ssl", True)))
            mode = str(acc.get("smtp_tls_mode") or "auto").strip().lower()
            self.cmb_email_smtp_tls.setCurrentIndex(self.cmb_email_smtp_tls.findData(mode))

        def _on_mail_account_selected(combo_idx: int) -> None:
            data_idx = self.cmb_email_accounts.itemData(combo_idx)
            if not isinstance(data_idx, int) or data_idx == loaded_mail_idx:
                return
            if 0 <= loaded_mail_idx < len(self._email_accounts_data):
                old = self._mail_account_from_fields(self._email_accounts_data[loaded_mail_idx])
                self._email_accounts_data[loaded_mail_idx] = old
                self.cmb_email_accounts.setItemText(loaded_mail_idx, f"[{old['preset']}] {old['address'] or '(новый ящик)'}")
            _load_mail_account_fields(data_idx)

        def _add_mail_account() -> None:
            cur_addr = self.ed_email_addr.text().strip()
            cur_pass = self.ed_email_pass.text()
            if cur_addr or cur_pass:
                existing = self.cmb_email_accounts.currentData()
                if not isinstance(existing, int) or not 0 <= existing < len(self._email_accounts_data):
                    existing = next((i for i, a in enumerate(self._email_accounts_data)
                                     if cur_addr and str(a.get("address") or "").lower() == cur_addr.lower()), None)
                previous = self._email_accounts_data[existing] if existing is not None else {}
                entry = self._mail_account_from_fields(previous)
                if existing is not None:
                    self._email_accounts_data[existing] = entry
                else:
                    self._email_accounts_data.append(entry)
            new_idx = len(self._email_accounts_data)
            self._email_accounts_data.append({
                "id": uuid4().hex,
                "preset": "gmail",
                "address": "",
                "password": "",
                "imap_host": "imap.gmail.com",
                "imap_port": 993,
                "smtp_host": "smtp.gmail.com",
                "smtp_port": 465,
                "use_ssl": True,
            })
            _refresh_mail_accounts_combo(new_idx)
            _load_mail_account_fields(new_idx)

        def _del_mail_account() -> None:
            idx = self.cmb_email_accounts.currentData()
            if isinstance(idx, int) and 0 <= idx < len(self._email_accounts_data):
                self._email_accounts_data.pop(idx)
                _refresh_mail_accounts_combo(max(0, idx - 1))
                if self._email_accounts_data:
                    _load_mail_account_fields(max(0, idx - 1))
                else:
                    _load_mail_account_fields(-1)
                    self.ed_email_addr.clear()
                    self.ed_email_pass.clear()
                self._save_settings(silent=True)

        wanted = str(_ecfg.get("active_account") or _ecfg.get("address") or "").strip().lower()
        active_idx = next((i for field in ("id", "address") for i, acc in enumerate(self._email_accounts_data)
                           if wanted and wanted == str(acc.get(field) or "").strip().lower()), 0)
        _refresh_mail_accounts_combo(active_idx)
        _load_mail_account_fields(active_idx if self._email_accounts_data else -1)
        self.cmb_email_accounts.currentIndexChanged.connect(_on_mail_account_selected)
        _btn_acc_add.clicked.connect(_add_mail_account)
        _btn_acc_del.clicked.connect(_del_mail_account)

        def _apply_mail_preset(pr: str) -> None:
            if pr == "yandex":
                self.ed_email_imap.setText("imap.yandex.ru")
                self.ed_email_smtp.setText("smtp.yandex.ru")
                self.ed_email_addr.setPlaceholderText("user@yandex.ru")
            elif pr == "mailru":
                self.ed_email_imap.setText("imap.mail.ru")
                self.ed_email_smtp.setText("smtp.mail.ru")
                self.ed_email_addr.setPlaceholderText("user@mail.ru")
            elif pr == "gmail":
                self.ed_email_imap.setText("imap.gmail.com")
                self.ed_email_smtp.setText("smtp.gmail.com")
                self.ed_email_addr.setPlaceholderText("user@gmail.com")

        self.cmb_email_preset.currentTextChanged.connect(_apply_mail_preset)
        self.ed_vt_key = QLineEdit(str(_sec_vt.get("api_key", "")))
        self.ed_vt_key.setEchoMode(QLineEdit.Password)
        self.ed_vt_key.setPlaceholderText("Необязательный API-ключ VirusTotal (только для проверки SHA-256 хэшей)")
        self._autostrip(self.ed_vt_key)
        flin.addRow("VirusTotal API-ключ:", self.ed_vt_key)
        integ_hint = QLabel(
            "Пароль приложения хранится только локально в config.json. Отправка писем "
            "всегда требует подтверждения и проходит DLP-проверку на секреты/карты. "
            "Ключи Telegram, Discord, Gmail и VirusTotal полностью сохраняются.")
        integ_hint.setObjectName("pageSub")
        integ_hint.setWordWrap(True)
        flin.addRow(integ_hint)
        iv.addWidget(gb_integ)
        self._settings_extra.append(gb_integ)

        ss = self.cfg.get("screensense", {})
        gb_ss = QGroupBox("Зрение — Ной видит ваш экран (всё локально, никуда не уходит)")
        self._reg_i18n(gb_ss, "settings.gb.ss", "title")
        fls = QFormLayout(gb_ss)
        self.cb_ss_on = QCheckBox("Следить за экраном (лёгкие карликовые снимки, без нагрузки)")
        self.cb_ss_on.setChecked(bool(ss.get("enabled", True)))
        self._reg_i18n(self.cb_ss_on, "settings.cb.ss_on", "text")
        fls.addRow(self.cb_ss_on)
        self.ed_ss_interval = QLineEdit(str(ss.get("watch_interval_sec", 20)))
        self.ed_ss_interval.setPlaceholderText("секунд между «взглядами» (не меньше 5)")
        self._reg_form_row(fls, "Период взгляда, с:", self.ed_ss_interval, "settings.lbl.ss_interval")
        self.cb_vision_on = QCheckBox("Понимать экран локальной моделью зрения (GGUF VLM / Ollama)")
        self.cb_vision_on.setChecked(bool(ss.get("vision_enabled", True)))
        self._reg_i18n(self.cb_vision_on, "settings.cb.vision_on", "text")
        fls.addRow(self.cb_vision_on)
        self.cb_vision_model = QComboBox()
        self.cb_vision_model.setEditable(True)
        self.cb_vision_model.addItems([
            "auto",
            "qwen25-vl-3b-vision",
            "smolvlm-500m-vision",
            "moondream",
            "llava:7b",
            "minicpm-v",
            "llava:13b",
        ])
        self.cb_vision_model.setCurrentText(str(ss.get("vision_model", "auto")))
        _no_wheel(self.cb_vision_model)
        self._reg_form_row(fls, "Модель зрения:", self.cb_vision_model, "settings.lbl.vision_model")
        hint = QLabel("По умолчанию «auto»: Ной сам подбирает под ваше железо локальную VLM-модель "
                      "(SmolVLM 500M или Qwen2.5-VL 3B) через встроенный llama-server — без Ollama. "
                      "Пока модель не скачана, автоматически работает локальный OCR.")
        hint.setObjectName("pageSub")
        hint.setWordWrap(True)
        fls.addRow(hint)
        iv.addWidget(gb_ss)
        self._settings_extra.append(gb_ss)
        return _spec_boxes, gb_selfdev, gb_usage, gb_integ, gb_ss

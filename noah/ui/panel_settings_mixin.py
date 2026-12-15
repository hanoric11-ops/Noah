"""Panel settings feature mixin.

Methods operate on the shared Panel instance; public UI and bus contracts stay
owned by the facade while implementation is grouped by responsibility."""
from __future__ import annotations

from noah.supervisor import ALLOWED_HOSTS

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

from PySide6.QtGui import (
    QFont, QIcon, QPixmap, QPainter, QColor, QRadialGradient, QShortcut,
    QKeySequence, QDesktopServices, QCursor, QPainterPath, QPen,
)

from PySide6.QtCore import (Qt, Signal, QObject, QTimer, QPoint, QEvent, QUrl,
                            QDir, QRect, QPointF, QRectF, QSize, QStandardPaths)

from noah.ui.panel_components import (
    _AdaptiveScrollArea, Backdrop, CursorGlow, NotificationBubble, TitleBar,
    _KeyTestWorker, _ModelPickWorker, BusBridge,
)

from . import avatar_lib as alib

from noah import backup as backupmod

from noah import i18n as i18nmod

from noah import journal

import os

from noah import supervisor as supervisor_mod

class _PanelSettingsMixin:
    """Implementation slice composed into :class:`noah.ui.panel.Panel`."""

    def _settings_page(self) -> QWidget:
        self._test_btns: dict[str, QPushButton] = {}
        self._test_workers: list[_KeyTestWorker] = []
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(22, 20, 22, 20)
        v.setSpacing(10)

        # v0.35.0 (чекап): простой режим настроек — показываем только
        # основное, второстепенное — за «Подробно». Чтобы раздел не
        # захлёстнул пользователя кучей полей.
        self._settings_extra: list = []
        _simple_row = QHBoxLayout()
        self.cb_settings_simple = QCheckBox("Простые настройки — только основное")
        self.cb_settings_simple.setChecked(True)
        self.cb_settings_simple.setToolTip(
            "В простом режиме скрываются продвинутые параметры (профили, специалисты, "
            "бэкапы и whitelist host). Вкладка «Островок, Обучение и Мобильный» доступна всегда.")
        self.cb_settings_simple.toggled.connect(self._toggle_settings_simple)
        self._reg_i18n(self.cb_settings_simple, "settings.simple_mode", "text")
        _simple_row.addWidget(self.cb_settings_simple)
        _simple_row.addStretch(1)
        v.addLayout(_simple_row)

        self._settings_tabs = QTabWidget()
        self._settings_tabs.setObjectName("settingsTabs")

        def _mk_settings_tab():
            sc = _AdaptiveScrollArea()
            cnt = QWidget()
            lay = QVBoxLayout(cnt)
            lay.setContentsMargins(12, 12, 12, 12)
            lay.setSpacing(10)
            sc.setWidget(cnt)
            return sc, cnt, lay

        _t0_sc, _t0_cnt, iv_main = _mk_settings_tab()
        _t1_sc, _t1_cnt, iv_isl = _mk_settings_tab()
        _t2_sc, _t2_cnt, iv_voice = _mk_settings_tab()
        _t3_sc, _t3_cnt, iv_sys = _mk_settings_tab()
        iv = iv_main  # для совместимости создания секций; ниже раскладываем по вкладкам
        _spec_boxes: list = []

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
        _no_wheel(self.cb_model)
        self.ed_num_ctx = QLineEdit(str(self.cfg["brains"]["local"].get("num_ctx", 8192)))
        self._reg_form_row(fl, "Адрес сервера:", self.ed_base_url, "settings.lbl.server_url")
        row = QHBoxLayout()
        self.refresh_btn = QPushButton("Обновить список")
        self.refresh_btn.setObjectName("ghost")
        self.refresh_btn.clicked.connect(self._refresh_models)
        self._reg_i18n(self.refresh_btn, "settings.btn.refresh_list", "text")
        row.addWidget(self.cb_model, 1)
        row.addWidget(self.refresh_btn)
        self._reg_form_row(fl, "Модель:", row, "settings.lbl.model")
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
        self._reg_form_row(fl, "Контекст (num_ctx):", self.ed_num_ctx, "settings.lbl.num_ctx")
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
            _spec_boxes.append(gb)
            self._settings_extra.append(gb)
            self._spec_widgets[role] = {"enabled": cb_on, "provider": cmb,
                                        "key": ed_key, "model": ed_model,
                                        "base_url": ed_base}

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
                "id": str(_ecfg.get("address") or _ecfg.get("preset") or "yandex"),
                "preset": str(_ecfg.get("preset") or "yandex"),
                "address": str(_ecfg.get("address") or ""),
                "password": str(_ecfg.get("password") or ""),
                "imap_host": str(_ecfg.get("imap_host") or "imap.yandex.ru"),
                "imap_port": int(_ecfg.get("imap_port") or 993),
                "smtp_host": str(_ecfg.get("smtp_host") or "smtp.yandex.ru"),
                "smtp_port": int(_ecfg.get("smtp_port") or 465),
                "use_ssl": bool(_ecfg.get("use_ssl", True)),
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

        def _load_mail_account_fields(idx: int) -> None:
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

        def _on_mail_account_selected(combo_idx: int) -> None:
            data_idx = self.cmb_email_accounts.itemData(combo_idx)
            if isinstance(data_idx, int) and data_idx >= 0:
                _load_mail_account_fields(data_idx)

        def _add_mail_account() -> None:
            cur_addr = self.ed_email_addr.text().strip()
            cur_pass = self.ed_email_pass.text()
            cur_preset = self.cmb_email_preset.currentText().strip() or "yandex"
            if cur_addr or cur_pass:
                entry = {
                    "id": cur_addr or f"acc-{len(self._email_accounts_data) + 1}",
                    "preset": cur_preset,
                    "address": cur_addr,
                    "password": cur_pass,
                    "imap_host": self.ed_email_imap.text().strip() or "imap.yandex.ru",
                    "imap_port": 993,
                    "smtp_host": self.ed_email_smtp.text().strip() or "smtp.yandex.ru",
                    "smtp_port": 465,
                    "use_ssl": True,
                }
                existing = next((i for i, a in enumerate(self._email_accounts_data)
                                 if str(a.get("address") or "").lower() == cur_addr.lower() and cur_addr), None)
                if existing is not None:
                    self._email_accounts_data[existing] = entry
                else:
                    self._email_accounts_data.append(entry)
            new_idx = len(self._email_accounts_data)
            self._email_accounts_data.append({
                "id": f"gmail-{new_idx + 1}",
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
                    self.ed_email_addr.clear()
                    self.ed_email_pass.clear()
                self._save_settings(silent=True)

        _refresh_mail_accounts_combo(0)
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

        # v0.30.5 «Голос и уши — полный набор»: движок речи, будилка,
        # уши и громкость — всё в одном месте, без перезапуска.
        vcfg = self.cfg.get("voice", {})
        gb_voice = QGroupBox("Голос и уши (рот + будилка + распознавание)")
        self._reg_i18n(gb_voice, "settings.gb.voice", "title")
        flv = QFormLayout(gb_voice)
        # Движок речи (v0.36.4): ОДИН — Blue TTS v3, студийное качество.
        # Kokoro удалён из проекта полностью (требование хозяина), поэтому
        # выбора движка больше нет: вместо выпадающего списка — честная
        # надпись, что именно говорит, и кнопка «Послушать» ниже.
        self.cmb_tts_engine = None            # совместимость: старый код панели
        self.lbl_tts_engine = QLabel(
            "Blue TTS v3 — студийное качество (99M, 44.1 кГц, MOS 4.43/5).\n"
            "Работает локально на выбранном устройстве (GPU CUDA/DirectML или процессор int8).\n"
            "Это единственный движок речи — Kokoro удалён из проекта.")
        self.lbl_tts_engine.setWordWrap(True)
        self.lbl_tts_engine.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Minimum)
        self._reg_form_row(flv, "Движок речи:", self.lbl_tts_engine, "settings.lbl.tts_engine")
        # Устройства ушей (STT) и речи (TTS)
        self.cmb_stt_device = QComboBox()
        _no_wheel(self.cmb_stt_device)
        for _lbl_sd, _val_sd in (
            ("Авто (GPU если есть, иначе CPU)", "auto"),
            ("Процессор (CPU)", "cpu"),
            ("Видеокарта NVIDIA (CUDA)", "cuda"),
            ("Видеокарта Windows (DirectML)", "dml"),
        ):
            self.cmb_stt_device.addItem(_lbl_sd, _val_sd)
        _cur_sd = str(vcfg.get("stt_device", "auto") or "auto").strip().lower()
        _sd_idx = self.cmb_stt_device.findData(_cur_sd)
        self.cmb_stt_device.setCurrentIndex(_sd_idx if _sd_idx >= 0 else 0)
        self.cmb_stt_device.setToolTip(
            "Где считать распознавание речи:\n"
            "• auto — GPU (CUDA для Whisper/GigaAM, DirectML для GigaAM) или CPU;\n"
            "• cpu — всегда на процессоре (экономит видеопамять для LLM);\n"
            "• cuda / dml — принудительно на видеокарте с откатом на CPU при ошибке.")
        self._reg_form_row(flv, "Устройство ушей (STT):", self.cmb_stt_device, "settings.lbl.stt_dev")

        self.cmb_tts_device = QComboBox()
        _no_wheel(self.cmb_tts_device)
        for _lbl_td, _val_td in (
            ("Авто (GPU CUDA/DirectML, иначе CPU int8)", "auto"),
            ("Процессор (CPU int8, экономит VRAM)", "cpu"),
            ("Видеокарта NVIDIA (CUDA, fp32)", "cuda"),
            ("Видеокарта Windows (DirectML, fp32)", "dml"),
        ):
            self.cmb_tts_device.addItem(_lbl_td, _val_td)
        _cur_td = str(vcfg.get("tts_device", "auto") or "auto").strip().lower()
        _td_idx = self.cmb_tts_device.findData(_cur_td)
        self.cmb_tts_device.setCurrentIndex(_td_idx if _td_idx >= 0 else 0)
        self.cmb_tts_device.setToolTip(
            "Где синтезировать голос Blue TTS v3:\n"
            "• auto — CUDA / DirectML если доступны, иначе быстрый CPU int8;\n"
            "• cpu — процессор int8 (не занимает видеопамять мозга);\n"
            "• cuda / dml — видеокарта (максимальная скорость синтеза, fp32).")
        self._reg_form_row(flv, "Устройство речи (TTS):", self.cmb_tts_device, "settings.lbl.tts_dev")
        # Будилка
        self.cb_wake = QCheckBox("Будилка «Ной» — постоянное слушание микрофона")
        self.cb_wake.setChecked(bool(vcfg.get("wake_enabled", True)))
        self.cb_wake.setToolTip(
            "Ной постоянно слушает микрофон и реагирует на имя «Ной».\n"
            "Сказали «Ной» — уши открываются, дальше говорите команду.\n"
            "Все локально, звук не уходит с компьютера.")
        self._reg_i18n(self.cb_wake, "settings.cb.wake", "text")
        flv.addRow(self.cb_wake)
        self.ed_wake_word = QLineEdit(str(vcfg.get("wake_word", "ной") or "ной"))
        self.ed_wake_word.setPlaceholderText("Ной")
        self.ed_wake_word.setToolTip(
            "Имя-будильник. Можно любое слово: «Ной», «Алиса», «Компьютер».")
        self._reg_form_row(flv, "Имя-будильник:", self.ed_wake_word, "settings.lbl.wake_word")
        self.ed_silence = QLineEdit(str(vcfg.get("silence_finish_s", 2.0)))
        self.ed_silence.setToolTip(
            "Пауза, которая завершает команду (как у Алисы — 1.5–2 с).\n"
            "Чем меньше — быстрее ответ, но длинные фразы могут рубиться.")
        self._reg_form_row(flv, "Пауза конца команды, с:", self.ed_silence, "settings.lbl.silence")
        self.ed_followup = QLineEdit(str(vcfg.get("followup_s", 8.0)))
        self.ed_followup.setToolTip(
            "Сколько секунд после ответа Ноя можно спросить БЕЗ имени\n"
            "(как у Алисы: спросил — ответила — сразу уточняешь).")
        self._reg_form_row(flv, "Без имени после ответа, с:", self.ed_followup, "settings.lbl.followup")
        # Уши (STT)
        self.cmb_stt_model = QComboBox()
        self.cmb_stt_model.setEditable(True)
        _no_wheel(self.cmb_stt_model)
        self.cmb_stt_model.addItems(["auto", "tiny", "base", "small", "medium", "large-v3"])
        _sm = str(vcfg.get("stt_model", "auto") or "auto").strip().lower()
        if _sm not in ("auto", "tiny", "base", "small", "medium", "large-v3"):
            _sm = "auto"
        self.cmb_stt_model.setCurrentText(_sm)
        self.cmb_stt_model.setToolTip(
            "Модель ушей (faster-whisper). «auto» — выбирает сам:\n"
            "small (≥8 ГБ ОЗУ) или base. tiny/base — быстрее, но менее точно.\n"
            "GigaAM-v3 (Сбер) используется автоматически, если файлы на диске.")
        self._reg_form_row(flv, "Модель ушей:", self.cmb_stt_model, "settings.lbl.stt_model")
        self.cb_stt_gigaam = QCheckBox("Быстрые уши GigaAM-v3 (Сбер, ONNX — 16–30× быстрее whisper)")
        self.cb_stt_gigaam.setChecked(bool(vcfg.get("stt_gigaam", True)))
        self.cb_stt_gigaam.setToolTip(
            "GigaAM-v3 распознаёт за 0.1–0.2 с (whisper — 2–3 с).\n"
            "Файлы модели качаются отдельно; если их нет — Ной работает на whisper.")
        self._reg_i18n(self.cb_stt_gigaam, "settings.cb.gigaam", "text")
        flv.addRow(self.cb_stt_gigaam)
        # Громкость
        self.ed_app_vol = QLineEdit(str(vcfg.get("app_volume", 1.0)))
        self.ed_app_vol.setToolTip(
            "Громкость приложения в микшере Windows (0.0–1.0).\n"
            "Если Ной тих в системе — поднимите до 1.0.")
        self._reg_form_row(flv, "Громкость приложения:", self.ed_app_vol, "settings.lbl.app_vol")
        self.ed_voice_vol = QLineEdit(str(vcfg.get("volume", 1.0)))
        self.ed_voice_vol.setToolTip(
            "Громкость голоса Ноя (0.0–1.0). 1.0 — максимальная.")
        self._reg_form_row(flv, "Громкость голоса:", self.ed_voice_vol, "settings.lbl.voice_vol")
        # v0.30.6: скорость речи — человечный голос должен говорить
        # в естественном темпе, а не ровно и монотонно
        self.ed_voice_speed = QLineEdit(str(vcfg.get("voice_speed", 0.94)))
        self.ed_voice_speed.setToolTip(
            "Скорость речи Ноя (0.7–1.4).\n"
            "0.94 — спокойный естественный темп. 0.8 — медленнее;\n"
            "1.1–1.3 — быстрее, бодрее. Blue TTS v3 делает паузы на\n"
            "предложениях и запятых; эта настройка тонко регулирует темп.")
        self._reg_form_row(flv, "Скорость речи:", self.ed_voice_speed, "settings.lbl.voice_speed")
        # Stage 1.7: опциональный внешний OpenAI-совместимый сервер Speaches (мультиязычный TTS/STT)
        _sp = vcfg.get("speaches") if isinstance(vcfg.get("speaches"), dict) else {}
        self.cb_speaches_on = QCheckBox("Speaches OpenAI TTS/STT сервер (мультиязычные голоса)")
        self.cb_speaches_on.setChecked(bool(_sp.get("enabled", False)))
        self.cb_speaches_on.setToolTip(
            "Если запущен локальный сервер Speaches (http://127.0.0.1:8000), "
            "мультиязычная речь идёт через /v1/audio/speech с автооткатом на Blue TTS v3.")
        self._reg_i18n(self.cb_speaches_on, "settings.cb.speaches_on", "text")
        flv.addRow(self.cb_speaches_on)
        self.ed_speaches_url = QLineEdit(str(_sp.get("base_url") or "http://127.0.0.1:8000"))
        self.ed_speaches_url.setPlaceholderText("http://127.0.0.1:8000")
        flv.addRow("Speaches URL:", self.ed_speaches_url)
        _sp_row = QHBoxLayout()
        self.ed_speaches_model = QLineEdit(str(_sp.get("tts_model") or "speaches-ai/Kokoro-82M-v1.0-ONNX"))
        self.ed_speaches_model.setPlaceholderText("speaches-ai/Kokoro-82M-v1.0-ONNX")
        self.ed_speaches_voice = QLineEdit(str(_sp.get("tts_voice") or "af_heart"))
        self.ed_speaches_voice.setPlaceholderText("af_heart")
        _sp_row.addWidget(self.ed_speaches_model, 2)
        _sp_row.addWidget(self.ed_speaches_voice, 1)
        flv.addRow("Speaches модель / голос:", _sp_row)
        _vdiag_row = FlowLayout(margin=0, spacing=8)
        self.btn_qwen3_check = QPushButton("🎙 Qwen3-TTS: проверка / клон")
        self.btn_qwen3_check.setObjectName("ghost")
        self.btn_qwen3_check.setCursor(Qt.PointingHandCursor)
        self.btn_qwen3_check.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        self.btn_qwen3_check.setToolTip(
            "Проверить готовность Qwen3-TTS 0.6B / qwentts.cpp и профили клонирования голоса."
        )
        self.btn_qwen3_check.clicked.connect(
            lambda: self.bus.send({"type": "voice.qwen3_status"})
        )
        self.btn_qwen3_install = QPushButton("⬇ Qwen3-TTS")
        self.btn_qwen3_install.setObjectName("ghost")
        self.btn_qwen3_install.setCursor(Qt.PointingHandCursor)
        self.btn_qwen3_install.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        self.btn_qwen3_install.setToolTip("Установить опциональный Python-бэкенд qwen-tts для клонирования и VoiceDesign.")
        self.btn_qwen3_install.clicked.connect(
            lambda: self.bus.send({"type": "voice.qwen3_install"})
        )
        self.btn_voice_latency = QPushButton("⏱ Замер задержки речи")
        self.btn_voice_latency.setObjectName("ghost")
        self.btn_voice_latency.setCursor(Qt.PointingHandCursor)
        self.btn_voice_latency.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        self.btn_voice_latency.setToolTip(
            "Показать задержки голосового цикла (STT -> LLM TTFT -> первый звук TTS)."
        )
        self.btn_voice_latency.clicked.connect(
            lambda: self.bus.send({"type": "voice.latency_report"})
        )
        _vdiag_row.addWidget(self.btn_qwen3_check)
        _vdiag_row.addWidget(self.btn_qwen3_install)
        _vdiag_row.addWidget(self.btn_voice_latency)
        flv.addRow("Студия и задержки:", _vdiag_row)
        iv.addWidget(gb_voice)

        gb_ui = QGroupBox("Облик и поведение")
        self._reg_i18n(gb_ui, "settings.gb.ui", "title")
        flu = QFormLayout(gb_ui)
        # Stage 1.7: язык интерфейса и речи (привязан к активному профилю)
        self.cmb_ui_lang = QComboBox()
        _no_wheel(self.cmb_ui_lang)
        for _lcode, _linfo in i18nmod.SUPPORTED_LANGUAGES.items():
            self.cmb_ui_lang.addItem(f"{_linfo['native']} ({_lcode})", _lcode)
        _cur_lang = i18nmod.get_language(self.cfg)
        _lidx = self.cmb_ui_lang.findData(_cur_lang)
        self.cmb_ui_lang.setCurrentIndex(_lidx if _lidx >= 0 else 0)
        self.cmb_ui_lang.setToolTip(
            "Язык интерфейса, ответов модели, распознавания и синтеза речи.\n"
            "Привязывается к текущему профилю пользователя.")
        self.cmb_ui_lang.currentIndexChanged.connect(
            lambda _i=0: self._on_ui_lang_combo_changed()
        )
        self._reg_form_row(flu, "Язык / Language:", self.cmb_ui_lang, "settings.lbl.ui_lang")
        # v0.9.0: масштаб интерфейса — подгонять экран под себя
        self.cmb_scale = QComboBox()
        self.cmb_scale.addItems(["90 %", "100 %", "110 %", "125 %"])
        _scale_now = int(self.cfg.get("ui", {}).get("scale", 100))
        self.cmb_scale.setCurrentIndex({90: 0, 100: 1, 110: 2, 125: 3}.get(_scale_now, 1))
        _no_wheel(self.cmb_scale)
        self.cmb_scale.setToolTip("Масштаб интерфейса: крупнее текст и кнопки — для "
                                  "удобства, мельче — чтобы всё влезало. Применяется сразу.")
        self._reg_form_row(flu, "Масштаб интерфейса:", self.cmb_scale, "settings.lbl.scale")
        self.cb_avatar = QCheckBox("Показывать эмблему-аватар поверх всех окон")
        self.cb_avatar.setChecked(bool(self.cfg.get("ui", {}).get("show_avatar", True)))
        self.cb_avatar.toggled.connect(self._show_avatar)
        self._reg_i18n(self.cb_avatar, "settings.cb.avatar", "text")
        flu.addRow(self.cb_avatar)
        self.cb_avatar_pin = QCheckBox("Эмблема запоминает своё место на экране")
        self.cb_avatar_pin.setChecked(bool(self.cfg.get("ui", {}).get("avatar_pin_pos", True)))
        self._reg_i18n(self.cb_avatar_pin, "settings.cb.avatar_pin", "text")
        flu.addRow(self.cb_avatar_pin)
        # v0.36.4 «Библиотека аватаров»: не один самурай, а ВЫБОР из
        # каталога Grab3D (CC0 1.0) — с ним хоть самурай, хоть андроид,
        # хоть рыцарь, эльф, пират, робот… Список строится по
        # noah/ui/avatar_lib.py; выбор помнится в ui.avatar_style и в
        # манифесте библиотеки (data/avatars/manifest.json).
        self.cmb_avatar_style = QComboBox()
        _no_wheel(self.cmb_avatar_style)
        self.cmb_avatar_style.setMaxVisibleItems(18)
        for _m in alib.list_models():
            _mark = "" if _m.get("ready") else " — не установлен"
            self.cmb_avatar_style.addItem(f"{_m['name']}{_mark}", _m["style"])
        _style = str(self.cfg.get("ui", {}).get("avatar_style", "android"))
        _idx = self.cmb_avatar_style.findData(_style)
        if _idx >= 0:
            self.cmb_avatar_style.setCurrentIndex(_idx)
        self.cmb_avatar_style.currentIndexChanged.connect(self._avatar_style_changed)
        self._reg_form_row(flu, "Аватар (библиотека):", self.cmb_avatar_style, "settings.lbl.avatar_lib")
        self.cmb_avatar_style.setToolTip(
            "Библиотека Grab3D — 3D-модели персонажей под CC0 1.0 "
            "(общественное достояние, без регистрации и без указания автора). "
            "Выбрали модель — нажмите «Установить выбранный аватар»: Ной "
            "скачает портрет (мгновенно) и модель GLB (12–29 МБ) для спрайтов.")
        self.lbl_avatar_lib = QLabel("")
        self.lbl_avatar_lib.setWordWrap(True)
        flu.addRow(self.lbl_avatar_lib)
        _avatar_row = FlowLayout(margin=0, spacing=8)
        self.btn_avatar_install = QPushButton("Установить выбранный аватар")
        self.btn_avatar_install.setObjectName("ghost")
        self.btn_avatar_install.setCursor(Qt.PointingHandCursor)
        self.btn_avatar_install.clicked.connect(lambda _=False: self._avatar_install())
        self._reg_i18n(self.btn_avatar_install, "settings.btn.avatar_install", "text")
        _avatar_row.addWidget(self.btn_avatar_install)
        self.btn_avatar_import_vrm = QPushButton("Импорт .vrm / .glb…")
        self.btn_avatar_import_vrm.setObjectName("ghost")
        self.btn_avatar_import_vrm.setCursor(Qt.PointingHandCursor)
        self.btn_avatar_import_vrm.setToolTip(
            "Импортировать свою 3D-модель (.vrm, .glb, .gltf, .obj, .fbx) для живого 3D-аватара."
        )
        self.btn_avatar_import_vrm.clicked.connect(self._avatar_import_vrm)
        self._reg_i18n(self.btn_avatar_import_vrm, "settings.btn.avatar_import", "text")
        _avatar_row.addWidget(self.btn_avatar_import_vrm)
        self._reg_form_row(flu, "Библиотека:", _avatar_row, "settings.lbl.library")
        self.cmb_avatar_renderer = QComboBox()
        self.cmb_avatar_renderer.setMinimumWidth(0)
        self.cmb_avatar_renderer.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        _no_wheel(self.cmb_avatar_renderer)
        for _rlbl, _rval in (
            ("Авто (3D WebEngine + QPainter откат)", "auto"),
            ("Живой 3D (WebEngine + Three.js / VRM)", "web3d"),
            ("Лёгкий 2D (QPainter)", "qpainter"),
        ):
            self.cmb_avatar_renderer.addItem(_rlbl, _rval)
        _cur_rend = str(self.cfg.get("ui", {}).get("avatar_renderer", "auto") or "auto").strip().lower()
        _ridx = self.cmb_avatar_renderer.findData(_cur_rend)
        self.cmb_avatar_renderer.setCurrentIndex(_ridx if _ridx >= 0 else 0)
        self.cmb_avatar_renderer.currentIndexChanged.connect(self._avatar_renderer_changed)
        self._reg_form_row(flu, "Рендер аватара:", self.cmb_avatar_renderer, "settings.lbl.avatar_renderer")
        _btn_open_studio = QPushButton("🎭 Открыть Студию персонажа и галерею (40+ моделей)…")
        _btn_open_studio.setObjectName("ghost")
        _btn_open_studio.setCursor(Qt.PointingHandCursor)
        _btn_open_studio.clicked.connect(lambda: self._switch_page(self.PAGE_AVATAR))
        self._reg_i18n(_btn_open_studio, "settings.btn.open_studio", "text")
        flu.addRow("", _btn_open_studio)
        # совместимость со старым кодом/тестами: кнопка «Самурай» — это
        # установка выбранной модели (раньше проект знал только самурая)
        self.btn_samurai = self.btn_avatar_install
        try:
            self._update_avatar_lib_label()
        except Exception:
            pass
        # Карточка личности / персонажа
        _pers_row = QHBoxLayout()
        self.cmb_persona = QComboBox()
        _no_wheel(self.cmb_persona)
        self.cmb_persona.setToolTip(
            "Карточка личности (JSON/PNG chara_card): меняет характер, "
            "тон и манеру диалога Ноя, не отменяя правил безопасности и действий.")
        self.cmb_persona.currentIndexChanged.connect(self._persona_changed)
        _pers_row.addWidget(self.cmb_persona, 1)
        self.btn_persona_import = QPushButton("Импорт…")
        self.btn_persona_import.setObjectName("ghost")
        self.btn_persona_import.setCursor(Qt.PointingHandCursor)
        self.btn_persona_import.setToolTip("Импортировать карточку персонажа (.json или .png)")
        self.btn_persona_import.clicked.connect(self._persona_import)
        self._reg_i18n(self.btn_persona_import, "settings.btn.persona_import", "text")
        _pers_row.addWidget(self.btn_persona_import)
        self.btn_persona_off = QPushButton("Сбросить")
        self.btn_persona_off.setObjectName("ghost")
        self.btn_persona_off.setCursor(Qt.PointingHandCursor)
        self.btn_persona_off.clicked.connect(self._persona_off)
        self._reg_i18n(self.btn_persona_off, "settings.btn.persona_reset", "text")
        _pers_row.addWidget(self.btn_persona_off)
        self._reg_form_row(flu, "Личность (персонаж):", _pers_row, "settings.lbl.persona")
        try:
            self._refresh_persona_combo()
        except Exception:
            pass
        # v0.9.1: свет рядом с курсором (наш вариант огонька, как у Киры)
        self.cb_glow = QCheckBox("Мягкое свечение рядом с курсором (наш фирменный «огонёк»)")
        self.cb_glow.setChecked(bool(self.cfg.get("ui", {}).get("cursor_glow", True)))
        self.cb_glow.setToolTip("Светлое пятно в фиолете Ной мягко едет за курсором.")
        self._reg_i18n(self.cb_glow, "settings.cb.glow", "text")
        flu.addRow(self.cb_glow)
        # v0.9.2: облачко уведомления у аватара (висит до закрытия)
        self.cb_bubble = QCheckBox("Уведомления облачком у аватара — висят, пока сам не закроешь (✕)")
        self.cb_bubble.setChecked(bool(self.cfg.get("ui", {}).get("notify_bubble", True)))
        self.cb_bubble.setToolTip("Облачко появляется у аватара даже когда панель свёрнута в трей. "
                                  "Закрыть можно крестиком или голосом — «закрой напоминание» "
                                  "(кнопка «Говорить» уже работает).")
        self._reg_i18n(self.cb_bubble, "settings.cb.bubble", "text")
        flu.addRow(self.cb_bubble)
        # v0.36.4 «Говорящий Ной»: всё локально (Blue TTS v3 + GigaAM/whisper)
        self.cb_voice_rem = QCheckBox("Озвучивать напоминания голосом (локальный синтез речи, без интернета)")
        self.cb_voice_rem.setChecked(bool(self.cfg.get("ui", {}).get("voice_reminders", True)))
        self.cb_voice_rem.setToolTip("Сработавшее напоминание Ной произнесёт вслух локальным "
                                     "голосом Blue TTS v3 — работает даже когда панель свёрнута в трей.")
        self._reg_i18n(self.cb_voice_rem, "settings.cb.voice_rem", "text")
        flu.addRow(self.cb_voice_rem)
        self.cb_voice_in = QCheckBox("Голосовой ввод — кнопка «Говорить» (локальное распознавание речи)")
        self.cb_voice_in.setChecked(bool(self.cfg.get("ui", {}).get("voice_input", False)))
        self.cb_voice_in.setToolTip("Нажали «Говорить» — говорите фразу, она уйдёт в диалог. "
                                    "Распознавание локальное (GigaAM-v3 / faster-whisper). "
                                    "«Закрой это напоминание» закрывает облачко без клавиатуры.")
        self._reg_i18n(self.cb_voice_in, "settings.cb.voice_in", "text")
        flu.addRow(self.cb_voice_in)
        # v0.36.4 «Студийный голос»: рот — Blue TTS v3 (15 голосов,
        # процессор), уши — GigaAM-v3 (быстрые) + whisper (запасной).
        # Установка не нужна: модели докачиваются сами (один раз).
        _vrow = QHBoxLayout()
        self.cmb_voice = QComboBox()
        _no_wheel(self.cmb_voice)
        self.cmb_voice.setToolTip("Голос Ной — Blue TTS v3 (ONNX Runtime,\n"
                                  "локально, 44.1 кГц, 15 голосов).\n"
                                  "Смена — с следующей фразы.")
        self.btn_voice_test = QPushButton("Послушать")
        self.btn_voice_test.setToolTip("Произнести тестовую фразу выбранным голосом")
        self.btn_voice_test.clicked.connect(self._voice_test)
        self._reg_i18n(self.btn_voice_test, "settings.btn.voice_listen", "text")
        # Полная проверка голосового тракта «уши → модель → речь» в отдельном окне
        # с живым уровнем микрофона (как Noah_VoiceDiag.bat, но прямо из панели).
        self.btn_voice_diag = QPushButton("Диагностика")
        self.btn_voice_diag.setToolTip("Открыть окно диагностики голоса: "
                                       "микрофон, уши, рот, отчёт в файл")
        self.btn_voice_diag.clicked.connect(self._voice_diag)
        self._reg_i18n(self.btn_voice_diag, "settings.btn.voice_diag", "text")
        _vrow.addWidget(self.cmb_voice, 1)
        _vrow.addWidget(self.btn_voice_test, 0)
        _vrow.addWidget(self.btn_voice_diag, 0)
        self._reg_form_row(flu, "Голос:", _vrow, "settings.lbl.voice")
        self.lbl_voice_status = QLabel()
        self.lbl_voice_status.setObjectName("pageSub")
        self.lbl_voice_status.setWordWrap(True)
        flu.addRow(self.lbl_voice_status)
        self._fill_voice_combo()
        self._update_voice_status()
        # v0.9.8 «Голос хозяина»: выбор устройства вывода и микрофона из тех,
        # что подключены к системе (а не только дефолт Windows), и кнопка
        # «Тест звука», которая играет ЗАШИТЫЕ в архив сэмплы — гарантия,
        # что владелец хоть что-то услышит независимо от голосового движка.
        self.cmb_audio_out = QComboBox()
        self._audio_out_ids: list = []
        self._fill_audio_devices()
        self.cmb_audio_out.setToolTip("Куда Ной говорит. «По умолчанию (Windows)» —\n"
                                      "то устройство, что стоит в Windows «По умолчанию».\n"
                                      "Если у вас несколько динамиков/наушников/HDMI —\n"
                                      "выберите тот, на котором точно есть звук.")
        _no_wheel(self.cmb_audio_out)
        _abtn = QPushButton("Тест звука")
        _abtn.setToolTip("Проиграть ЭТАЛОННЫЙ звук (тон 440 Гц) на выбранном\n"
                         "устройстве. Если не слышно — проблема НЕ в Ной,\n"
                         "а в Windows/громкости/устройстве. Сэмплы зашиты\n"
                         "в архив — голосовой движок для теста не нужен.")
        _abtn.clicked.connect(self._audio_test)
        self._reg_i18n(_abtn, "settings.btn.audio_test", "text")
        _arow = QHBoxLayout()
        _arow.addWidget(self.cmb_audio_out, 1)
        _arow.addWidget(_abtn, 0)
        self._reg_form_row(flu, "Устройство вывода:", _arow, "settings.lbl.audio_out")
        self.cmb_audio_in = QComboBox()
        self._audio_in_ids: list = []
        self._fill_audio_in_devices()
        self.cmb_audio_in.setToolTip("Откуда Ной слушает (микрофон). «По умолчанию\n"
                                     "(Windows)» — тот, что стоит в системе.")
        _no_wheel(self.cmb_audio_in)
        self._reg_form_row(flu, "Микрофон:", self.cmb_audio_in, "settings.lbl.audio_in")
        # Создаём видимую карточку «Островок, Обучение и Мобильный пульт»
        gb_island_teach = QGroupBox("Плавающий Островок, Обучение (Teach Me) и Мобильный пульт")
        self._reg_i18n(gb_island_teach, "settings.gb.island", "title")
        fit = QFormLayout(gb_island_teach)
        self.cb_island = QCheckBox("Показывать плавающий Островок Ноя сверху экрана")
        self.cb_island.setChecked(bool(self.cfg.get("ui", {}).get("island_enabled", True)))
        self.cb_island.setToolTip("Компактная капсула поверх окон: вкладки Обзор/Полка/Таймеры/ПК/Буфер, микшер, пипетка и PairDrop.")
        self._reg_i18n(self.cb_island, "settings.cb.island", "text")
        fit.addRow(self.cb_island)

        self.cb_island_minimal = QCheckBox("Минималистичный режим Островка (узкая капсула в покое)")
        self.cb_island_minimal.setChecked(bool(self.cfg.get("ui", {}).get("island_minimal", False)))
        self._reg_i18n(self.cb_island_minimal, "settings.cb.island_min", "text")
        fit.addRow(self.cb_island_minimal)

        self.cb_island_pet = QCheckBox("Питомец «Микро-Ной» в Островке (реагирует на работу и подтверждения)")
        self.cb_island_pet.setChecked(bool(self.cfg.get("ui", {}).get("island_pet", True)))
        self._reg_i18n(self.cb_island_pet, "settings.cb.island_pet", "text")
        fit.addRow(self.cb_island_pet)

        self.cb_island_fs_hide = QCheckBox("Автоскрывать Островок в полноэкранных играх и видео")
        self.cb_island_fs_hide.setChecked(bool(self.cfg.get("ui", {}).get("island_auto_hide_fs", True)))
        self._reg_i18n(self.cb_island_fs_hide, "settings.cb.island_fs_hide", "text")
        fit.addRow(self.cb_island_fs_hide)

        self.cmb_island_screen = QComboBox()
        _no_wheel(self.cmb_island_screen)
        self.cmb_island_screen.addItem("Основной экран", "primary")
        self.cmb_island_screen.addItem("Экран под курсором (мульти-монитор)", "cursor")
        _ism = str(self.cfg.get("ui", {}).get("island_screen_mode") or "primary")
        _idx_sm = self.cmb_island_screen.findData(_ism)
        self.cmb_island_screen.setCurrentIndex(_idx_sm if _idx_sm >= 0 else 0)
        self._reg_form_row(fit, "Экран Островка:", self.cmb_island_screen, "settings.lbl.island_screen")

        _isl_btns = FlowLayout(margin=0, spacing=8)
        btn_isl_raise = QPushButton("✦ Показать / поднять Островок сейчас")
        btn_isl_raise.setObjectName("ghost")
        btn_isl_raise.setCursor(Qt.PointingHandCursor)
        btn_isl_raise.clicked.connect(lambda: (self.cb_island.setChecked(True), self._show_island(True)))
        self._reg_i18n(btn_isl_raise, "settings.btn.island_raise", "text")
        _isl_btns.addWidget(btn_isl_raise)

        self.cmb_teach_recipe = QComboBox()
        self.cmb_teach_recipe.setSizeAdjustPolicy(QComboBox.AdjustToContents)
        _no_wheel(self.cmb_teach_recipe)
        for _tid, _tlbl in (
            ("first_run", "Знакомство с Ноем за 5 шагов"),
            ("island_pro", "Островок Ноя Pro (колесо, PairDrop, Pomodoro)"),
            ("pairdrop_mobile", "Пульт на телефоне и PairDrop"),
            ("workflow_builder", "Конструктор сценариев и Канбан"),
        ):
            self.cmb_teach_recipe.addItem(_tlbl, _tid)
        _isl_btns.addWidget(self.cmb_teach_recipe)

        btn_teach_go = QPushButton("✨ Запустить обучение (прожектор)")
        btn_teach_go.setObjectName("primary")
        btn_teach_go.setCursor(Qt.PointingHandCursor)
        btn_teach_go.clicked.connect(
            lambda: self.bus.send({
                "type": "teach.action",
                "action": "start",
                "recipe": str(self.cmb_teach_recipe.currentData() or "first_run"),
                "lang": getattr(self, "_ui_lang", "ru"),
            })
        )
        self._reg_i18n(btn_teach_go, "settings.btn.teach_start", "text")
        _isl_btns.addWidget(btn_teach_go)

        btn_mob_open = QPushButton("📱 Открыть мобильный пульт (LAN / QR)")
        btn_mob_open.setObjectName("ghost")
        btn_mob_open.setCursor(Qt.PointingHandCursor)
        btn_mob_open.clicked.connect(self._open_mobile_remote_clicked)
        self._reg_i18n(btn_mob_open, "settings.btn.mobile_open", "text")
        _isl_btns.addWidget(btn_mob_open)
        self._reg_form_row(fit, "Быстрые действия:", _isl_btns, "settings.lbl.island_actions")

        self.lbl_mobile_lan = QLabel("")
        self.lbl_mobile_lan.setObjectName("pageSub")
        self.lbl_mobile_lan.setWordWrap(True)
        try:
            from noah.remote import DEFAULT_PORT, lan_ip_candidates
            _rp = int(((self.cfg.get("remote") or {}).get("port")) or DEFAULT_PORT)
            _lip = lan_ip_candidates()[0]
            self.lbl_mobile_lan.setText(f"Локальный адрес пульта для телефона в одной Wi-Fi сети: http://{_lip}:{_rp}/")
        except Exception:
            pass
        fit.addRow(self.lbl_mobile_lan)
        iv_isl.addWidget(gb_island_teach)

        self.cb_tray = QCheckBox("Сворачивать в трей при закрытии панели (Ной продолжает работать)")
        self.cb_tray.setChecked(bool(self.cfg.get("ui", {}).get("close_to_tray", True)))
        self._reg_i18n(self.cb_tray, "settings.cb.tray", "text")
        flu.addRow(self.cb_tray)
        self.cb_weather_auto = QCheckBox("Загружать погоду на Главной автоматически при запуске")
        self.cb_weather_auto.setChecked(bool(self.cfg.get("ui", {}).get("home_weather_auto", False)))
        self._reg_i18n(self.cb_weather_auto, "settings.cb.weather_auto", "text")
        flu.addRow(self.cb_weather_auto)
        self.cb_companion_life = QCheckBox("Companion Life — бережная фоновая забота (тихие часы, пауза в играх)")
        self.cb_companion_life.setChecked(bool((self.cfg.get("companion_life") or {}).get("enabled", True)))
        self.cb_companion_life.setToolTip("Мягкие редкие уведомления (утро/вечер, отдых для глаз, перегруз ОЗУ/диска) строго вне игр и тихих часов.")
        self._reg_i18n(self.cb_companion_life, "settings.cb.companion_life", "text")
        flu.addRow(self.cb_companion_life)
        self.cb_proactive_followups = QCheckBox("Проактивные подсказки следующего шага в чате")
        self.cb_proactive_followups.setChecked(bool((self.cfg.get("companion_life") or {}).get("proactive_chat_followups", True)))
        self.cb_proactive_followups.setToolTip("Показывать 2–3 контекстных чипа продолжения под ответом Ноя.")
        self._reg_i18n(self.cb_proactive_followups, "settings.cb.proactive_followups", "text")
        flu.addRow(self.cb_proactive_followups)
        self.cb_proactive_avatar = QCheckBox("Живая инициатива аватара в простое (маячок и лёгкие жесты)")
        self.cb_proactive_avatar.setChecked(bool((self.cfg.get("companion_life") or {}).get("proactive_avatar_initiative", True)))
        self.cb_proactive_avatar.setToolTip("Аватар мягко подсвечивает маячок при советах Ноя и делает редкие живые жесты в простое.")
        self._reg_i18n(self.cb_proactive_avatar, "settings.cb.proactive_avatar", "text")
        flu.addRow(self.cb_proactive_avatar)
        self.cb_autostart = QCheckBox("Запускать Ной вместе с системой (скрыто, в трее)")
        try:
            from noah.actions.system import autostart_enabled
            self.cb_autostart.setChecked(autostart_enabled())
        except Exception:
            self.cb_autostart.setChecked(False)
        self._reg_i18n(self.cb_autostart, "settings.cb.autostart", "text")
        flu.addRow(self.cb_autostart)
        iv_isl.addWidget(gb_ui)

        # v0.9.0: проводник — файловый индекс
        _fcfg = self.cfg.get("files", {})
        gb_files = QGroupBox("Проводник — мгновенный поиск файлов (локально, без нагрузки)")
        self._reg_i18n(gb_files, "settings.gb.files", "title")
        flf = QFormLayout(gb_files)
        self.cb_index = QCheckBox("Строить индекс файлов в фоне (Рабочий стол, Загрузки, "
                                  "Документы, Игры и ваши папки)")
        self.cb_index.setChecked(bool(_fcfg.get("index_enabled", True)))
        flf.addRow(self.cb_index)
        self.ed_index_roots = QLineEdit(", ".join(str(r) for r in (_fcfg.get("index_roots") or [])))
        self.ed_index_roots.setPlaceholderText("Доп. папки через запятую, например: D:\\Игры, E:\\Работа")
        flf.addRow("Свои папки:", self.ed_index_roots)
        files_hint = QLabel(
            "Индекс строится в фоне с паузами — система не нагружается. Поиск «найди файл "
            "отчёт» в чате и раздел «Проводник» отвечают мгновенно, локальный мозг не тратится "
            "на перебор диска. Ничего не отправляется в интернет.")
        files_hint.setObjectName("pageSub")
        files_hint.setWordWrap(True)
        flf.addRow(files_hint)
        iv.addWidget(gb_files)

        # v0.9.5 «Надзиратель»: статус стража (правила — в коде, отключать их
        # из настроек НЕЛЬЗЯ — это и есть неприкосновенный блок)
        gb_super = QGroupBox("Надзиратель — внутренняя служба безопасности (всегда на страже)")
        self._reg_i18n(gb_super, "settings.gb.super", "title")
        fsv = QFormLayout(gb_super)
        _sv_rep = (f"Следит за собой в этом процессе (PID {os.getpid()}): белый список "
                   f"сети ({len(ALLOWED_HOSTS)} адресов), "
                   "досмотр исходящего текста, поиск копий себя. Журнал — data/supervisor.db. "
                   "Правила живут в коде (noah/supervisor.py) и НЕ меняются из настроек — "
                   "Ной не сможет их обойти правкой конфига.")
        _sv_hint = QLabel(_sv_rep)
        _sv_hint.setObjectName("pageSub")
        _sv_hint.setWordWrap(True)
        fsv.addRow(_sv_hint)
        _sv_row = QHBoxLayout()
        btn_sv_report = QPushButton("Отчёт надзирателя в чат")
        btn_sv_report.setToolTip("Надзиратель напишет в диалог: нарушения, копии, журнал")
        btn_sv_report.clicked.connect(
            lambda: self._quick_chat("отчёт надзирателя"))
        _sv_row.addWidget(btn_sv_report, 1)
        fsv.addRow(_sv_row)
        _sec_row = QHBoxLayout()
        self.ed_sec_check = QLineEdit()
        self.ed_sec_check.setPlaceholderText("URL (https://github.com/...) или путь к файлу")
        btn_sec_url = QPushButton("Проверить URL")
        btn_sec_url.setCursor(Qt.PointingHandCursor)
        btn_sec_url.clicked.connect(self._security_check_url_clicked)
        btn_sec_file = QPushButton("Реверс-аудит файла")
        btn_sec_file.setCursor(Qt.PointingHandCursor)
        btn_sec_file.clicked.connect(self._security_reverse_audit_clicked)
        _sec_row.addWidget(self.ed_sec_check, 1)
        _sec_row.addWidget(btn_sec_url)
        _sec_row.addWidget(btn_sec_file)
        fsv.addRow("Быстрая проверка:", _sec_row)
        self.lbl_sec_check = QLabel("")
        self.lbl_sec_check.setObjectName("pageSub")
        self.lbl_sec_check.setWordWrap(True)
        fsv.addRow(self.lbl_sec_check)
        iv.addWidget(gb_super)

        # v0.9.5 «Бэкапы»: авто-снапшот при каждом обновлении + вручную
        gb_bak = QGroupBox("Бэкапы — страховка после каждого обновления")
        self._reg_i18n(gb_bak, "settings.gb.bak", "title")
        fbk = QFormLayout(gb_bak)
        _bak_root = backupmod.resolve_backup_root()
        _bak_list = backupmod.list_backups(_bak_root)
        _bak_names = [b["name"] for b in _bak_list[:10]]
        _bak_keep = int((self.cfg.get("backup", {}) or {}).get("keep", 5) or 5)
        self.cmb_backup = QComboBox()
        self.cmb_backup.addItems(_bak_names)
        _no_wheel(self.cmb_backup)
        self.cmb_backup.setToolTip(f"Последние бэкапы (хранятся {_bak_keep}). Обновление Ной "
                                   "снимает бэкап автоматически при первом запуске.")
        fbk.addRow("Последние бэкапы:", self.cmb_backup)
        _bak_row = QHBoxLayout()
        btn_bak_new = QPushButton("Создать бэкап сейчас")
        btn_bak_new.setToolTip("Снимок config.json и всех баз (диалоги, напоминания, "
                               "личное) в папку backups/")
        btn_bak_new.clicked.connect(self._backup_now)
        btn_bak_restore = QPushButton("Восстановить")
        btn_bak_restore.setToolTip("Файлы бэкапа лягут на место при следующем запуске Ной")
        btn_bak_restore.clicked.connect(self._backup_restore)
        _bak_row.addWidget(btn_bak_new, 1)
        _bak_row.addWidget(btn_bak_restore, 1)
        fbk.addRow(_bak_row)
        _bak_hint = QLabel(f"Бэкап создаётся автоматически при каждом обновлении (храним "
                           f"{_bak_keep} шт., сейчас в backups/ — {len(_bak_list)}). "
                           f"Восстановление произойдёт при следующем запуске Ной, до открытия "
                           f"баз — даже сломанная база не помешает откату.")
        _bak_hint.setObjectName("pageSub")
        _bak_hint.setWordWrap(True)
        fbk.addRow(_bak_hint)
        iv.addWidget(gb_bak)
        self._settings_extra.append(gb_bak)

        # Удалённый доступ вне дома через минимальный VPS-релей
        gb_relay = QGroupBox("Удалённый доступ вне дома (VPS-релей)")
        self._reg_i18n(gb_relay, "settings.gb.relay", "title")
        frl = QFormLayout(gb_relay)
        _rcfg = ((self.cfg.get("remote") or {}).get("relay") or {})
        self.cb_relay_on = QCheckBox("Включить исходящий VPS-туннель (без белого IP)")
        self.cb_relay_on.setChecked(bool(_rcfg.get("enabled", False)))
        frl.addRow(self.cb_relay_on)
        self.ed_relay_url = QLineEdit(str(_rcfg.get("url") or ""))
        self.ed_relay_url.setPlaceholderText("<домен-релея> или wss://<домен-релея>/ws/pc")
        frl.addRow("Адрес релея:", self.ed_relay_url)
        self.ed_relay_secret = QLineEdit(str(_rcfg.get("secret") or ""))
        self.ed_relay_secret.setEchoMode(QLineEdit.Password)
        self.ed_relay_secret.setPlaceholderText("NOAH_RELAY_SECRET")
        frl.addRow("Секрет релея:", self.ed_relay_secret)
        self.ed_relay_client_key = QLineEdit(str(_rcfg.get("client_key") or ""))
        self.ed_relay_client_key.setEchoMode(QLineEdit.Password)
        self.ed_relay_client_key.setPlaceholderText("X-Relay-Key (необязательно)")
        frl.addRow("Ключ клиента релея:", self.ed_relay_client_key)
        _rl_row = FlowLayout(margin=0, spacing=8)
        self.ed_relay_node = QLineEdit(str(_rcfg.get("node_id") or "default"))
        self.ed_relay_node.setPlaceholderText("default")
        self.ed_relay_node.setMinimumWidth(180)
        btn_relay_conn = QPushButton("Разрешить хост и подключить")
        btn_relay_conn.setCursor(Qt.PointingHandCursor)
        btn_relay_conn.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        btn_relay_conn.clicked.connect(self._relay_reconnect_clicked)
        btn_pair_mobile = QPushButton("Конфиг для телефона")
        btn_pair_mobile.setCursor(Qt.PointingHandCursor)
        btn_pair_mobile.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        btn_pair_mobile.clicked.connect(self._copy_mobile_pairing_clicked)
        _rl_row.addWidget(self.ed_relay_node)
        _rl_row.addWidget(btn_relay_conn)
        _rl_row.addWidget(btn_pair_mobile)
        frl.addRow("ID узла / запуск:", _rl_row)
        self.lbl_relay_status = QLabel("Статус релея: выключен (резерв — Telegram Bot API).")
        self.lbl_relay_status.setObjectName("pageSub")
        self.lbl_relay_status.setWordWrap(True)
        frl.addRow(self.lbl_relay_status)
        iv.addWidget(gb_relay)
        self._settings_extra.append(gb_relay)

        # Панель белого списка сетевых host.
        # Базовые host защищены в коде; пользователь может добавить/убрать host —
        # каждое изменение логируется.
        gb_hosts = QGroupBox("Белый список сетевых host — Страж")
        self._reg_i18n(gb_hosts, "settings.gb.hosts", "title")
        fhl = QFormLayout(gb_hosts)
        _hosts = supervisor_mod.get_allowed_hosts()
        _base_names = {x for x, _y in supervisor_mod.ALLOWED_HOSTS}
        _base = [h for h, _w in _hosts if h in _base_names]
        _extra = [h for h, _w in _hosts if h not in _base_names]
        _hosts_txt = "\n".join(f"{h} — {w}" if w else h for h, w in _hosts)
        _hf_row = QHBoxLayout()
        self.ed_host_filter = QLineEdit()
        self.ed_host_filter.setPlaceholderText("Фильтр по домену (github, openai, hh.ru…)")
        self.ed_host_filter.setClearButtonEnabled(True)
        self.ed_host_filter.textChanged.connect(self._filter_hosts_view)
        btn_host_adapt = QPushButton("⚡ Автоадаптация")
        btn_host_adapt.setObjectName("miniGhost")
        btn_host_adapt.setCursor(Qt.PointingHandCursor)
        btn_host_adapt.clicked.connect(self._adapt_hosts_clicked)
        _hf_row.addWidget(self.ed_host_filter, 1)
        _hf_row.addWidget(btn_host_adapt)
        fhl.addRow("Поиск / адаптация:", _hf_row)
        self.ed_hosts = QPlainTextEdit(_hosts_txt)
        self.ed_hosts.setReadOnly(True)
        self.ed_hosts.setMaximumHeight(140)
        fhl.addRow("Текущий whitelist (только чтение):", self.ed_hosts)
        self.lbl_hosts_hint = QLabel(
            f"Адреса, куда Ной может иметь дело: {len(_base)} базовых (код, не меняются) "
            f"+ {len(_extra)} адаптировано/добавлено. Любое добавление логируется в "
            "data/supervisor.db и journal.log (кто/когда/host)."
        )
        self.lbl_hosts_hint.setObjectName("pageSub")
        self.lbl_hosts_hint.setWordWrap(True)
        fhl.addRow(self.lbl_hosts_hint)
        _h_row1 = QHBoxLayout()
        self.ed_host_add = QLineEdit()
        self.ed_host_add.setPlaceholderText("host, например: my-api.example.com")
        btn_host_add = QPushButton("Добавить host")
        btn_host_add.setCursor(Qt.PointingHandCursor)
        btn_host_add.clicked.connect(self._host_add_clicked)
        _h_row1.addWidget(self.ed_host_add, 1)
        _h_row1.addWidget(btn_host_add)
        fhl.addRow("Добавить host:", _h_row1)
        _h_row2 = QHBoxLayout()
        self.ed_host_remove = QLineEdit()
        self.ed_host_remove.setPlaceholderText("host для удаления из добавленного")
        btn_host_remove = QPushButton("Убрать host")
        btn_host_remove.setCursor(Qt.PointingHandCursor)
        btn_host_remove.clicked.connect(self._host_remove_clicked)
        _h_row2.addWidget(self.ed_host_remove, 1)
        _h_row2.addWidget(btn_host_remove)
        fhl.addRow("Убрать host (только добавленные):", _h_row2)
        iv.addWidget(gb_hosts)
        self._settings_extra.append(gb_hosts)

        self.lbl_settings_saved = QLabel("Изменения сохраняются и применяются автоматически.")
        self.lbl_settings_saved.setObjectName("pageSub")
        self.lbl_settings_saved.setWordWrap(True)
        self._reg_i18n(self.lbl_settings_saved, "settings.saved_hint", "text")

        # Распределяем группы по 4 вкладкам для наглядности (без бесконечной ленты)
        for _g_mv in (gb_voice, gb_ss):
            iv.removeWidget(_g_mv)
            iv_voice.addWidget(_g_mv)
        if _g_mv is not None and gb_ss in self._settings_extra:
            self._settings_extra.remove(gb_ss)

        for _g_mv in (gb_relay,):
            iv.removeWidget(_g_mv)
            iv_isl.addWidget(_g_mv)
            if _g_mv in self._settings_extra:
                self._settings_extra.remove(_g_mv)

        for _g_mv in (*_spec_boxes, gb_selfdev, gb_usage, gb_integ, gb_files, gb_super, gb_bak, gb_hosts):
            iv.removeWidget(_g_mv)
            iv_sys.addWidget(_g_mv)

        for _tl in (iv_main, iv_isl, iv_voice, iv_sys):
            _tl.addStretch(1)
        for _cnt in (_t0_cnt, _t1_cnt, _t2_cnt, _t3_cnt):
            for _fl_w in _cnt.findChildren(QFormLayout):
                _fl_w.setFieldGrowthPolicy(QFormLayout.ExpandingFieldsGrow)
                _fl_w.setRowWrapPolicy(QFormLayout.WrapLongRows)
            for _cmb_w in _cnt.findChildren(QComboBox):
                if _cmb_w.sizeAdjustPolicy() != QComboBox.AdjustToContents:
                    _cmb_w.setMinimumWidth(0)
                    _cmb_w.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

        self._settings_tabs.addTab(_t0_sc, "Основные и Мозг")
        self._settings_tabs.addTab(_t1_sc, "Островок, Обучение и Мобильный")
        self._settings_tabs.addTab(_t2_sc, "Голос и Зрение")
        self._settings_tabs.addTab(_t3_sc, "Ядро, Файлы и Защита")
        self._settings_tabs.currentChanged.connect(self._fit_active_settings_tab)
        self._reg_i18n(self._settings_tabs, "settings.tab.main", "tab:0")
        self._reg_i18n(self._settings_tabs, "settings.tab.island", "tab:1")
        self._reg_i18n(self._settings_tabs, "settings.tab.voice", "tab:2")
        self._reg_i18n(self._settings_tabs, "settings.tab.sys", "tab:3")
        v.addWidget(self._settings_tabs, 1)
        v.addWidget(self.lbl_settings_saved)

        # Простой режим при старте действительно скрывает расширенные блоки
        self._toggle_settings_simple(self.cb_settings_simple.isChecked())
        try:
            self._refresh_hosts_ui()
        except Exception:
            pass

        # Автосохранение всех настроек с задержкой 500 мс (без лишней кнопки)
        self._settings_autosave = QTimer(self)
        self._settings_autosave.setSingleShot(True)
        self._settings_autosave.setInterval(500)
        self._settings_autosave.timeout.connect(lambda: self._save_settings(silent=True))
        self._bind_settings_autosave()
        return w

    def _bind_settings_autosave(self) -> None:
        """Подключить автосохранение ко всем виджетам настроек."""
        edits = [
            self.ed_user_name, self.ed_vram_cap, self.ed_base_url, self.ed_num_ctx,
            self.ed_num_predict, self.ed_api_key, self.ed_cloud_model,
            self.ed_selfdev_idle, self.ed_selfdev_port,
            self.ed_usage_excluded_apps,
            self.ed_email_addr, self.ed_email_pass, self.ed_email_imap, self.ed_email_smtp,
            self.ed_vt_key,
            self.ed_ss_interval, self.ed_wake_word, self.ed_silence,
            self.ed_followup, self.ed_app_vol, self.ed_voice_vol,
            self.ed_voice_speed, self.ed_index_roots,
            self.ed_speaches_url, self.ed_speaches_model, self.ed_speaches_voice,
            self.ed_relay_url, self.ed_relay_secret, self.ed_relay_client_key, self.ed_relay_node,
        ]
        for w in self._spec_widgets.values():
            edits.extend([w["key"], w["model"], w["base_url"]])
        for ed in edits:
            ed.textChanged.connect(self._schedule_settings_save)

        checks = [
            self.cb_ask_profile, self.cb_wizard, self.cb_fast, self.cb_cloud_on,
            self.cb_usage_enabled, self.cb_usage_paused, self.cb_usage_monitor_apps,
            self.cb_email_on,
            self.cb_confirm_all, self.cb_privacy, self.cb_auto_adapt, self.cb_allow_safe_sites, self.cb_ss_on, self.cb_vision_on,
            self.cb_wake, self.cb_stt_gigaam, self.cb_speaches_on, self.cb_relay_on,
            self.cb_avatar, self.cb_avatar_pin,
            self.cb_glow, self.cb_bubble, self.cb_voice_rem, self.cb_voice_in,
            self.cb_tray, self.cb_island, self.cb_island_minimal, self.cb_island_pet,
            self.cb_island_fs_hide, self.cb_weather_auto, self.cb_companion_life,
            self.cb_proactive_followups, self.cb_proactive_avatar,
            self.cb_autostart, self.cb_index,
        ]
        for w in self._spec_widgets.values():
            checks.append(w["enabled"])
        for cb in checks:
            cb.toggled.connect(self._schedule_settings_save)

        combos = [
            self.cmb_local_provider, self.cmb_local_flavor,
            self.cb_model, self.cmb_num_gpu, self.cmb_provider, self.cmb_route,
            self.cmb_helix_guardrails, self.cmb_helix_switchyard,
            self.cmb_selfdev_mode, self.cmb_email_preset,
            self.cb_vision_model, self.cmb_stt_model,
            self.cmb_stt_device, self.cmb_tts_device, self.cmb_ui_lang, self.cmb_scale,
            self.cmb_avatar_style, self.cmb_island_screen, self.cmb_voice, self.cmb_audio_out,
            self.cmb_audio_in,
        ]
        for w in self._spec_widgets.values():
            combos.append(w["provider"])
        for cmb in combos:
            cmb.currentIndexChanged.connect(self._schedule_settings_save)
            if cmb.isEditable():
                cmb.editTextChanged.connect(self._schedule_settings_save)
        for spin in (self.sp_usage_idle, self.sp_usage_retention):
            spin.valueChanged.connect(self._schedule_settings_save)

    def _schedule_settings_save(self, *_args) -> None:
        if hasattr(self, "_settings_autosave"):
            self._settings_autosave.start()

    def _usage_clear_clicked(self) -> None:
        box = QMessageBox(self)
        box.setWindowTitle("Удалить данные активности")
        box.setIcon(QMessageBox.Warning)
        box.setText(
            "Удалить сохранённые сводки активности и выводы текущего профиля?"
        )
        box.setInformativeText(
            "Это действие нельзя отменить. Согласие и настройки не меняются; "
            "если учёт включён, новый сбор продолжится после удаления."
        )
        delete_button = box.addButton("Удалить данные", QMessageBox.YesRole)
        box.addButton("Отмена", QMessageBox.NoRole)
        box.exec()
        if box.clickedButton() is not delete_button:
            return
        if hasattr(self, "lbl_usage_status"):
            self.lbl_usage_status.setText("Удаляю данные активности текущего профиля…")
        if not self.bus.send({"type": "usage.clear"}):
            if hasattr(self, "lbl_usage_status"):
                self.lbl_usage_status.setText(
                    "Не удалось отправить запрос ядру. Повторите попытку."
                )

    def _log_page(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(22, 20, 22, 20)
        v.setSpacing(12)
        cap = QLabel("Журнал действий")
        cap.setObjectName("page")
        v.addWidget(cap)
        # v0.9.17: чёрный ящик на виду — путь, открыть папку, показать в окне
        self._journal_path = journal.path()
        _jlbl = QLabel(f"Чёрный ящик: {self._journal_path} — при любом сбое "
                       f"этот файл и отчёты data/crash_*.log можно прислать, "
                       f"и причина будет видна.")
        _jlbl.setObjectName("pageSub")
        _jlbl.setWordWrap(True)
        v.addWidget(_jlbl)
        _jrow = FlowLayout(margin=0, spacing=8)
        btn_j_open = QPushButton("Открыть папку журналов")
        btn_j_open.setCursor(Qt.PointingHandCursor)
        btn_j_open.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        btn_j_open.clicked.connect(self._open_journal_folder)
        btn_j_show = QPushButton("Показать журнал в этом окне")
        btn_j_show.setCursor(Qt.PointingHandCursor)
        btn_j_show.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        btn_j_show.clicked.connect(self._load_journal_into_view)
        _jrow.addWidget(btn_j_show)
        _jrow.addWidget(btn_j_open)
        v.addLayout(_jrow)
        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setStyleSheet(
            "font-family: 'Cascadia Code', 'Consolas', monospace; font-size: 12px;")
        self.log_view.setPlaceholderText("Здесь появится журнал всех действий Ной с результатами…")
        v.addWidget(self.log_view)
        return w

    def _open_journal_folder(self) -> None:
        """Открыть папку с журналом и crash-отчётами (для отправки в диагностику)."""
        try:
            journal.log("панель", "пользователь открыл папку журналов")
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self._journal_path.parent)))
        except Exception as e:
            journal.error("панель", "не удалось открыть папку журналов", exc=e)

    def _load_journal_into_view(self) -> None:
        """Показать последние 200 строк журнала прямо на этой странице."""
        try:
            self.log_view.setPlainText(journal.tail(200))
        except Exception as e:
            self.log_view.setPlainText(f"журнал недоступен: {e}")

    def _page_scroll(self, inner: QWidget) -> QWidget:
        """Обёртка-прокрутка: ничего не теряется на маленьких окнах."""
        sc = QScrollArea()
        sc.setWidgetResizable(True)
        sc.setFrameShape(QFrame.NoFrame)
        sc.setWidget(inner)
        return sc

    def _scroll_page(self, inner: QWidget) -> QWidget:
        """Обернуть страницу в прозрачную прокрутку: вместо сжатия/обрезания
        содержимого на невысоком окне появляется вертикальная прокрутка
        (v0.9.3 — «разделы не должны прятаться»)."""
        sa = _AdaptiveScrollArea()
        sa.setObjectName("pageScroll")
        sa.setWidget(inner)
        return sa

"""Settings UI section builders extracted from the settings page."""
from __future__ import annotations

from noah.ui.panel_helpers import FlowLayout, _no_wheel, _qicon
from PySide6.QtWidgets import QHBoxLayout, QLineEdit, QPushButton, QLabel, QCheckBox, QComboBox, QFormLayout, QGroupBox, QSizePolicy, QSlider
from PySide6.QtCore import Qt
from . import avatar_lib as alib
from noah import i18n as i18nmod
import time


class _PanelSettingsSectionsMixin:
    """Build settings UI sections while retaining shared Panel state."""

    def _build_settings_voice_section(self, iv):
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
        return gb_voice

    def _build_settings_aurora_section(self, layout) -> None:
        key = "aurora.appearance"
        box = self._reg_i18n(QGroupBox(self._aurora_text(key)), key, "title")
        form = QFormLayout(box)
        config = self.cfg.get("ui", {})
        self.cb_glow = self._reg_i18n(QCheckBox(self._aurora_text("settings.cb.glow")), "settings.cb.glow")
        self.cb_glow.setChecked(bool(config.get("cursor_glow", True)))
        key = "aurora.motion"
        self.cb_aurora_motion = self._reg_i18n(QCheckBox(self._aurora_text(key)), key)
        self.cb_aurora_motion.setChecked(bool(config.get("aurora_motion", True)))
        self.cb_aurora_motion.toggled.connect(self._aurora_backdrop.set_ambient_motion)

        strength = QSlider(Qt.Horizontal)
        strength.setRange(0, 100)
        strength.setSingleStep(5)
        strength.setMaximumWidth(510)
        strength.setPageStep(20)
        try:
            strength.setValue(int(config.get("aurora_artwork", 100)))
        except (TypeError, ValueError, OverflowError):
            strength.setValue(100)
        self.sl_aurora_artwork = strength
        key = "aurora.artwork_strength"
        strength.setAccessibleName(self._aurora_text(key))
        self._reg_i18n(strength, key, "accessible")
        display = QLabel(f"{strength.value()}%")
        display.setObjectName("auroraToolCount")
        value_row = QHBoxLayout()
        value_row.addWidget(strength, 1)
        value_row.addWidget(display)
        value_row.addStretch(1)
        strength.valueChanged.connect(lambda value: display.setText(f"{value}%"))
        strength.valueChanged.connect(self._aurora_backdrop.set_scene_strength)
        self._reg_form_row(form, self._aurora_text(key), value_row, key)
        form.addRow(self.cb_aurora_motion)
        form.addRow(self.cb_glow)
        layout.addWidget(box)

    def _build_settings_appearance_section(self, iv_isl):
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

        btn_mob_open = QPushButton("Открыть мобильный пульт (LAN / QR)")
        btn_mob_open.setObjectName("ghost")
        btn_mob_open.setCursor(Qt.PointingHandCursor)
        btn_mob_open.clicked.connect(self._open_mobile_remote_clicked)
        self._reg_i18n(btn_mob_open, "settings.btn.mobile_open", "text")
        _isl_btns.addWidget(btn_mob_open)
        btn_api_key = QPushButton("Создать API-ключ Noah для приложений")
        key_icon = _qicon("lock")
        if key_icon is not None:
            btn_api_key.setIcon(key_icon)
        btn_api_key.setObjectName("ghost")
        btn_api_key.setCursor(Qt.PointingHandCursor)
        btn_api_key.clicked.connect(self._create_noah_external_api_key)
        _isl_btns.addWidget(btn_api_key)
        btn_api_revoke = QPushButton("Отозвать ключ приложения…")
        btn_api_revoke.setObjectName("ghost")
        btn_api_revoke.setCursor(Qt.PointingHandCursor)
        btn_api_revoke.clicked.connect(self._revoke_noah_external_api_key)
        _isl_btns.addWidget(btn_api_revoke)
        self._reg_form_row(fit, "Быстрые действия:", _isl_btns, "settings.lbl.island_actions")

        self.lbl_mobile_lan = QLabel("")
        self.lbl_mobile_lan.setObjectName("pageSub")
        self.lbl_mobile_lan.setWordWrap(True)
        try:
            from noah.remote import effective_remote_port, lan_ip_candidates
            _rp = effective_remote_port(self.cfg)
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

    def _restore_managed_api(self) -> None:
        from pathlib import Path
        from PySide6.QtCore import QSettings
        from PySide6.QtWidgets import QApplication
        from noah.paths import app_data_dir
        from noah.remote import effective_remote_port
        from noah.remote.managed_api import ManagedApi, PROFILE_NAME

        if (getattr(self, "_managed_api", None) or
                not QSettings("Noah", "ManagedAPI").value("enabled", False, type=bool)):
            return
        try:
            upstream = effective_remote_port(self.cfg)
            service = ManagedApi(Path(app_data_dir()) / PROFILE_NAME, upstream)
            service.start()
        except (OSError, TypeError, ValueError):
            return
        self._managed_api = service
        QApplication.instance().aboutToQuit.connect(self._stop_managed_api)

    def _stop_managed_api(self) -> None:
        service = getattr(self, "_managed_api", None)
        if service:
            self._managed_api = None
            service.stop()

    def _show_managed_api(self) -> None:
        import os
        import threading
        from pathlib import Path
        from PySide6.QtCore import QSettings, QTimer
        from PySide6.QtWidgets import QInputDialog, QMessageBox
        from noah.paths import app_data_dir
        from noah.remote.managed_api import PROFILE_NAME, enroll_device, read_profile, relay_origin
        from noah.remote.relay_client import register_relay_host

        settings = QSettings("Noah", "ManagedAPI")
        profile = Path(app_data_dir()) / PROFILE_NAME
        if getattr(self, "_managed_enrolling", False):
            QMessageBox.information(self, "Внешний API", "Ной получает публичный адрес. Подождите немного.")
            return
        if not settings.value("enabled", False, type=bool):
            try:
                if profile.is_file():
                    url, _, _ = read_profile(profile)
                else:
                    raw = os.environ.get("NOAH_MANAGED_RELAY_URL", "")
                    if not raw:
                        raw, ok = QInputDialog.getText(self, "Релей Ноя", "HTTPS-адрес общего релея:")
                        if not ok:
                            return
                    url = relay_origin(raw.strip())
                if QMessageBox.question(self, "Опубликовать API Ноя?",
                        f"Подключиться к {url}? Релей сможет читать запросы и ответы. Пульт не публикуется.",
                        QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
                    return
                if not register_relay_host(url, who="owner_managed_api").get("ok"):
                    raise ValueError("Relay host denied")
            except (OSError, TypeError, ValueError):
                QMessageBox.warning(self, "Внешний API", "Проверьте HTTPS-адрес и разрешение хоста в Надзирателе.")
                return
            if not profile.is_file():
                self._managed_enrolling = True
                result = []

                def enroll():
                    try:
                        enroll_device(profile, url)
                    except Exception:
                        result.append(False)
                    else:
                        result.append(True)

                def finish():
                    if not result:
                        QTimer.singleShot(200, self, finish)
                        return
                    self._managed_enrolling = False
                    if not result[0]:
                        QMessageBox.warning(self, "Внешний API", "Релей не выдал адрес. Проверьте, доступен ли он и разрешено ли автоматическое подключение устройств.")
                        return
                    settings.setValue("enabled", True)
                    settings.sync()
                    self._show_managed_api()

                threading.Thread(target=enroll, daemon=True).start()
                QTimer.singleShot(200, self, finish)
                return
            settings.setValue("enabled", True)
            settings.sync()
        self._restore_managed_api()
        service = getattr(self, "_managed_api", None)
        dialog = QMessageBox(self)
        dialog.setWindowTitle("Внешний API через релей Ноя")
        issue = dialog.addButton("Создать API-ключ", QMessageBox.ActionRole)

        def refresh():
            address = service.base_url if service else ""
            dialog.setText(service.status if service else "Шлюз не запущен. Проверьте профиль и компоненты Ноя.")
            dialog.setInformativeText(address)
            issue.setEnabled(bool(address))

        refresh()
        timer = QTimer(dialog)
        timer.timeout.connect(refresh)
        timer.start(500)
        stop = dialog.addButton("Выключить", QMessageBox.ActionRole)
        dialog.addButton(QMessageBox.Close)
        dialog.exec()
        timer.stop()
        if dialog.clickedButton() is issue:
            self._create_noah_external_api_key()
        elif dialog.clickedButton() is stop:
            settings.setValue("enabled", False)
            settings.sync()
            self._stop_managed_api()

    def _restore_noah_public_api(self) -> None:
        from PySide6.QtCore import QSettings, QTimer
        from PySide6.QtWidgets import QApplication
        from pathlib import Path
        from noah.paths import app_data_dir
        from noah.remote import effective_remote_port
        from noah.remote.ssh_public_api import PublicApiTunnel

        settings = QSettings("Noah", "PublicAPI")
        current = getattr(self, "_noah_public_tunnel", None)
        if not settings.value("enabled", False, type=bool) or (current and current.running):
            return
        try:
            upstream = effective_remote_port(self.cfg)
        except (ValueError, TypeError):
            return
        tunnel = PublicApiTunnel(Path(app_data_dir()) / "public_api_ssh", upstream,
                                 settings.value("host", "", type=str))
        self._noah_public_tunnel = tunnel
        if not hasattr(self, "_noah_public_timer"):
            self._noah_public_timer = QTimer(self)
            self._noah_public_timer.timeout.connect(self._update_noah_public_api)
            self._noah_public_timer.start(500)
        QApplication.instance().aboutToQuit.connect(tunnel.close)
        tunnel.start()

    def _update_noah_public_api(self) -> None:
        from PySide6.QtCore import QSettings
        tunnel = getattr(self, "_noah_public_tunnel", None)
        settings = QSettings("Noah", "PublicAPI")
        if (settings.value("enabled", False, type=bool) and tunnel and tunnel.expected_host
                and settings.value("host", "", type=str) != tunnel.expected_host):
            settings.setValue("host", tunnel.expected_host)
            settings.sync()
        button = getattr(self, "_noah_public_api_button", None)
        if button is not None:
            if settings.value("enabled", False, type=bool) and tunnel:
                button.setText("Внешний API: " + tunnel.status)
            else:
                button.setText("Включить внешний API без аккаунта")

    def _show_noah_public_api(self) -> None:
        from PySide6.QtCore import QSettings
        from PySide6.QtWidgets import QMessageBox
        settings = QSettings("Noah", "PublicAPI")
        tunnel = getattr(self, "_noah_public_tunnel", None)
        if settings.value("enabled", False, type=bool):
            dialog = QMessageBox(self)
            dialog.setWindowTitle("Внешний API Ноя")
            dialog.setText(tunnel.status if tunnel else "Шлюз не запущен.")
            if tunnel and tunnel.base_url:
                dialog.setInformativeText(tunnel.base_url)
            issue = dialog.addButton("Создать API-ключ", QMessageBox.ActionRole)
            issue.setEnabled(bool(tunnel and tunnel.base_url))
            retry = dialog.addButton("Повторить запуск", QMessageBox.ActionRole)
            retry.setEnabled(not tunnel or not tunnel.running)
            replace = None
            if tunnel and tunnel.identity_missing and not tunnel.running:
                replace = dialog.addButton("Получить новый адрес", QMessageBox.ActionRole)
            stop = dialog.addButton("Выключить внешний API", QMessageBox.ActionRole)
            dialog.addButton(QMessageBox.Close)
            dialog.exec()
            if dialog.clickedButton() is issue:
                self._create_noah_external_api_key()
            elif dialog.clickedButton() is retry:
                self._restore_noah_public_api()
            elif replace is not None and dialog.clickedButton() is replace:
                confirmed = QMessageBox.question(
                    self, "Получить новый адрес?",
                    "Прежний адрес не восстановится без прежнего ключа устройства. "
                    "Ной запросит новый адрес, который нужно будет указать во внешнем клиенте. "
                    "Существующие API-ключи не удаляются. Продолжить?",
                    QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
                )
                if confirmed == QMessageBox.Yes:
                    settings.remove("host")
                    settings.sync()
                    self._noah_public_tunnel = None
                    self._restore_noah_public_api()
                    self._update_noah_public_api()
            elif dialog.clickedButton() is stop:
                settings.setValue("enabled", False)
                settings.sync()
                if tunnel:
                    tunnel.stop()
                self._update_noah_public_api()
            return
        result = QMessageBox.question(
            self, "Включить внешний API?",
            "Ной опубликует только список моделей и чат по API-ключу. Пульт останется закрытым. "
            "Ной добавит выданный релеем домен в белый список Надзирателя, если политика это разрешает. "
            "Нужен системный OpenSSH Client. Релей srv.us не требует аккаунта, но завершает HTTPS "
            "на своей стороне и может видеть ключ и содержимое запросов. При первом подключении "
            "Ной запомнит предъявленный SSH-ключ сервера; при его изменении соединение будет отклонено. "
            "Доступ будет восстанавливаться при открытии Ноя, пока вы не выключите этот режим. Продолжить?",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
        )
        if result == QMessageBox.Yes:
            settings.setValue("enabled", True)
            settings.sync()
            self._restore_noah_public_api()
            self._update_noah_public_api()

    def _show_noah_funnel_setup(self) -> None:
        """Expose only the API gateway after explicit owner opt-in."""
        import re
        import threading
        from PySide6.QtWidgets import QApplication, QInputDialog, QMessageBox
        from noah.remote import effective_remote_port
        from noah.remote.funnel_gateway import DEFAULT_PORT as GATEWAY_PORT, FunnelGateway

        command = f"tailscale funnel --bg http://127.0.0.1:{GATEWAY_PORT}"
        guide = QMessageBox(self)
        guide.setWindowTitle("Tailscale Funnel без VPS: настройка с нуля")
        guide.setTextFormat(Qt.PlainText)
        guide.setText(
            "Публичный HTTPS-адрес без аренды VPS и без настройки роутера. "
            "В интернете будет доступен только API списка моделей и чата, не пульт Ноя."
        )
        guide.setInformativeText(
            "1. Установите Tailscale с tailscale.com/download. Откройте его и войдите в свою учётную запись.\n\n"
            "2. Нажмите ниже «Запустить шлюз и скопировать команду». Откройте PowerShell от имени "
            "администратора, вставьте команду и нажмите Enter. Если Tailscale покажет ссылку для разрешения "
            "Funnel и HTTPS, откройте её, подтвердите настройку и повторите команду.\n"
            f"{command}\n\n"
            "3. Скопируйте из вывода Tailscale адрес, начинающийся на https:// и заканчивающийся на .ts.net. "
            "Вернитесь сюда и выберите «Указать публичный адрес». Затем создайте API-ключ в Ное "
            "и перенесите Base URL, ключ и модель в сторонний OpenAI-совместимый сервис.\n\n"
            "Ной и его локальный пульт должны работать. Шлюз нужно снова включить после перезапуска Ноя; "
            "имя Tailscale от этого не меняется. Для отключения нажмите «Остановить шлюз». "
            "Чтобы снять публикацию в Tailscale, выполните tailscale funnel --https=443 off, "
            "если этот слушатель настроен для Ноя. Не публикуйте порт 8800."
        )
        start = guide.addButton("Запустить шлюз и скопировать команду", QMessageBox.ActionRole)
        address = guide.addButton("Указать публичный адрес", QMessageBox.ActionRole)
        running = getattr(self, "_noah_funnel_gateway", None)
        address.setEnabled(running is not None)
        stop = guide.addButton("Остановить шлюз", QMessageBox.ActionRole)
        stop.setEnabled(running is not None)
        guide.addButton(QMessageBox.Close)
        guide.exec()
        clicked = guide.clickedButton()
        if clicked is start:
            if running is None:
                try:
                    upstream = effective_remote_port(self.cfg)
                    gateway = FunnelGateway(upstream)
                    threading.Thread(target=gateway.serve_forever, name="noah-funnel-gateway", daemon=True).start()
                    self._noah_funnel_gateway = gateway
                except (OSError, ValueError):
                    QMessageBox.warning(self, "Шлюз не запущен", "Проверьте порт пульта и освободите локальный порт 8879.")
                    return
            QApplication.clipboard().setText(command)
            QMessageBox.information(self, "Команда скопирована", "Вставьте команду в PowerShell администратора. Затем вернитесь сюда и укажите адрес .ts.net.")
        elif clicked is stop:
            self._noah_funnel_gateway = None
            self._noah_funnel_base = ""
            running.shutdown()
            running.server_close()
        elif clicked is address:
            value, ok = QInputDialog.getText(self, "Адрес Tailscale Funnel", "Публичный HTTPS-адрес из Tailscale:")
            if ok:
                value = value.strip().lower().rstrip("/")
                if not re.fullmatch(r"https://[a-z0-9-]+\.[a-z0-9-]+\.ts\.net", value):
                    QMessageBox.warning(self, "Неверный адрес", "Введите HTTPS-адрес Funnel на .ts.net, без пути и порта.")
                    return
                self._noah_funnel_base = value + "/v1"
                QMessageBox.information(self, "Адрес принят", "Теперь создайте API-ключ. Проверка из стороннего сервиса подтвердит доступность.")

    def _show_noah_relay_setup_help(self) -> None:
        """Self-contained setup instructions, including in packaged builds."""
        from PySide6.QtWidgets import QApplication, QDialog, QHBoxLayout, QPlainTextEdit, QPushButton, QVBoxLayout

        install = (
            "sudo apt update\n"
            "sudo apt install -y docker.io docker-compose-v2 openssl curl\n"
            "sudo systemctl enable --now docker\n"
            "sudo docker compose version"
        )
        command = "sudo bash relay/setup-https.sh relay.example.com"
        guide = QDialog(self)
        guide.setWindowTitle("Публичный HTTPS-релей: инструкция с нуля")
        guide.resize(700, 560)
        layout = QVBoxLayout(guide)
        text = QPlainTextEdit(guide)
        text.setReadOnly(True)
        text.setPlainText(
            "ЗАЧЕМ ЭТО НУЖНО\n"
            "VPS — компьютер в интернете, который вы арендуете у хостинга. На нём работает "
            "только релей. Сам Ной и модель остаются на вашем ПК. Домашний роутер настраивать "
            "не нужно. Для внешних запросов Ной и релей должны быть запущены. "
            "Если вам уже дали адрес релея и секрет, сразу переходите к шагу 7.\n\n"
            "1. СОЗДАЙТЕ СЕРВЕР\n"
            "В панели любого VPS-хостинга выберите обычный сервер с публичным IPv4 и Ubuntu 24.04 LTS. "
            "Скопируйте публичный IP из карточки сервера. В сетевом экране хостинга разрешите входящие "
            "TCP 80 и 443; если на самом VPS включён firewall, разрешите их и там. "
            "Для SSH используйте выданные хостингом пользователя и ключ. Не меняйте настройки SSH "
            "и не открывайте порт Ноя 8800 или порт релея 8780.\n\n"
            "2. ПРИВЯЖИТЕ ДОМЕН\n"
            "Домен покупается отдельно или используется уже имеющийся. В панели DNS вашего домена "
            "добавьте запись: тип A, имя relay, значение — публичный IPv4 сервера. "
            "Например, для example.com адресом станет relay.example.com. Это пример, замените его своим. "
            "Не добавляйте AAAA, если IPv6 на VPS не настроен. Обновление DNS может занять время.\n\n"
            "3. ОТКРОЙТЕ ТЕРМИНАЛ VPS И УСТАНОВИТЕ ИНСТРУМЕНТЫ\n"
            "Проще всего нажать «Консоль» в панели хостинга. Или откройте PowerShell на ПК и введите "
            "ssh ПОЛЬЗОВАТЕЛЬ@IP_СЕРВЕРА, подставив данные хостинга. Следующие команды вводите после "
            "входа на VPS, а не в локальном PowerShell. Для Ubuntu 24.04:\n"
            f"{install}\n"
            "Последняя команда должна вывести версию Docker Compose. Если вошли как root и sudo "
            "не установлен, выполняйте команды без sudo. Не запускайте следующий шаг, если установка завершилась ошибкой.\n\n"
            "4. СКАЧАЙТЕ ИСХОДНИКИ НОЯ НА VPS\n"
            "На GitHub откройте репозиторий Noah и выберите Code → Download ZIP. Для закрытого "
            "репозитория нужен доступ. Передайте ZIP на VPS через SFTP, распакуйте его там и откройте "
            "в терминале полученную папку. Команда ls relay/setup-https.sh должна показать файл. "
            "Если файла нет, проверьте, что скачали версию исходников с HTTPS-релеем.\n\n"
            "5. ЗАПУСТИТЕ РЕЛЕЙ\n"
            "В той же папке выполните команду, заменив relay.example.com своим поддоменом:\n"
            f"{command}\n"
            "Скрипт запускает релей и Caddy, который получает HTTPS-сертификат. Если 80/443 уже заняты "
            "другим веб-сервером, не отключайте его вслепую: попросите администратора настроить прокси.\n\n"
            "6. ПРОВЕРЬТЕ АДРЕС И ВОЗЬМИТЕ СЕКРЕТ\n"
            "Откройте в браузере https://ВАШ_ДОМЕН/health. В ответе должны быть ok: true и service: noah-relay. "
            "Если адрес не открывается, проверьте DNS, порты 80/443 и дождитесь сертификата. "
            "На VPS выполните sudo grep '^NOAH_RELAY_SECRET=' relay/.https-relay.env и скопируйте "
            "только значение после знака =. Не отправляйте секрет или скриншот команды другим людям.\n\n"
            "7. ПОДКЛЮЧИТЕ НОЙ И СТОРОННИЙ СЕРВИС\n"
            "В Ное нажмите «Создать API-ключ Noah для приложений» → «Подключить релей». Введите "
            "https://ВАШ_ДОМЕН (без /health) и секрет релея. После выпуска ключа возьмите из Ноя "
            "Base URL, API key и Model и вставьте их в настройки стороннего OpenAI-совместимого клиента. "
            "Секрет релея туда не вводите. Запустите проверку подключения в клиенте."
        )
        layout.addWidget(text)
        controls = QHBoxLayout()
        for title, value in (("Копировать команды Docker", install), ("Копировать запуск релея", command)):
            btn = QPushButton(title, guide)
            btn.clicked.connect(lambda _checked=False, value=value: QApplication.clipboard().setText(value))
            controls.addWidget(btn)
        close = QPushButton("Закрыть", guide)
        close.clicked.connect(guide.accept)
        controls.addStretch()
        controls.addWidget(close)
        layout.addLayout(controls)
        guide.exec()

    def _create_noah_external_api_key(self) -> None:
        """Create a one-time displayed key for OpenAI-compatible client apps."""
        from PySide6.QtWidgets import QInputDialog, QMessageBox
        from noah import api_keys
        from noah.remote.relay_client import external_api_relay_base
        from urllib.parse import quote

        relay_cfg = ((self.cfg.get("remote") or {}).get("relay") or {})
        public_base = external_api_relay_base(relay_cfg.get("url") or "")
        external = bool(public_base and str(relay_cfg.get("secret") or "").strip())
        funnel_base = getattr(self, "_noah_funnel_base", "") if getattr(self, "_noah_funnel_gateway", None) else ""
        from PySide6.QtCore import QSettings
        tunnel = getattr(self, "_noah_public_tunnel", None)
        managed = getattr(self, "_managed_api", None)
        if QSettings("Noah", "ManagedAPI").value("enabled", False, type=bool):
            if not managed or not managed.base_url:
                QMessageBox.warning(self, "Внешний API недоступен", "Дождитесь подключения релея Ноя.")
                return
            funnel_base = managed.base_url
        elif QSettings("Noah", "PublicAPI").value("enabled", False, type=bool):
            if not tunnel or not tunnel.base_url:
                QMessageBox.warning(self, "Внешний API недоступен", "Проверьте состояние подключения в разделе «Внешний API».")
                return
            funnel_base = tunnel.base_url
        configure_relay = False
        if not external and not funnel_base:
            prompt = QMessageBox(self)
            prompt.setWindowTitle("Подключение внешнего приложения")
            prompt.setText(
                "Для подключения стороннего сервиса из интернета нужен публичный HTTPS-релей. Если он уже запущен, "
                "достаточно ввести его адрес и секрет один раз. "
                "Если релея ещё нет, откройте инструкцию прямо здесь."
            )
            connect_btn = prompt.addButton("Подключить релей", QMessageBox.AcceptRole)
            local_btn = prompt.addButton("Только этот ПК", QMessageBox.ActionRole)
            help_btn = prompt.addButton("Как запустить релей", QMessageBox.HelpRole)
            prompt.addButton(QMessageBox.Cancel)
            while True:
                prompt.exec()
                if prompt.clickedButton() is not help_btn:
                    break
                self._show_noah_relay_setup_help()
            if prompt.clickedButton() is connect_btn:
                from PySide6.QtWidgets import QLineEdit

                url, ok = QInputDialog.getText(
                    self, "Публичный HTTPS-релей", "Адрес релея (https://домен):",
                    text=str(relay_cfg.get("url") or ""),
                )
                if not ok:
                    return
                public_base = external_api_relay_base(url)
                if not public_base:
                    QMessageBox.warning(self, "Неподходящий адрес", "Укажите публичный HTTPS-домен релея.")
                    return
                secret, ok = QInputDialog.getText(self, "Секрет релея", "NOAH_RELAY_SECRET:", QLineEdit.Password)
                if not ok or not secret.strip():
                    return
                relay_cfg = dict(relay_cfg, url=public_base, secret=secret.strip(), enabled=True)
                external = configure_relay = True
            elif prompt.clickedButton() is not local_btn:
                return
        name, ok = QInputDialog.getText(self, "API-ключ Noah", "Имя приложения или устройства:")
        if not ok:
            return
        from noah.brains.local_catalog import api_model_providers
        from noah.brains import Router
        from noah.config import load as load_cfg

        try:
            cfg = load_cfg() or {}
            brains = cfg.get("brains") or {}
            router = Router(brains, cfg.get("privacy"))
            local_cfg = brains.get("local") or {}
            engine = str(local_cfg.get("provider") or "ollama").lower()
            providers = api_model_providers(router, local_cfg)
            model_ids = list(providers)
        except (OSError, ValueError, TypeError):
            model_ids = []
        if not model_ids:
            QMessageBox.warning(self, "Нет доступных моделей",
                "Запустите выбранный сервер Ollama или llama.cpp, обновите список моделей в настройках и повторите выпуск ключа.")
            return
        chosen_model, ok = QInputDialog.getItem(
            self, "Модель для ключа", "Разрешить этому ключу только модель:", model_ids, 0, False,
        )
        if not ok:
            return
        expiry_labels = ["Без срока действия", "1 день", "30 дней", "90 дней", "1 год"]
        expiry_seconds = {
            "Без срока действия": None,
            "1 день": 24 * 60 * 60,
            "30 дней": 30 * 24 * 60 * 60,
            "90 дней": 90 * 24 * 60 * 60,
            "1 год": 365 * 24 * 60 * 60,
        }
        expiry_label, ok = QInputDialog.getItem(
            self, "Срок действия ключа", "Когда ключ должен истечь:", expiry_labels, 1, False,
        )
        if not ok:
            return
        if external and not funnel_base:
            try:
                if configure_relay or not relay_cfg.get("enabled"):
                    from noah.config import load as load_cfg, save as save_cfg
                    fresh_cfg = load_cfg()
                    fresh_relay = fresh_cfg.setdefault("remote", {}).setdefault("relay", {})
                    fresh_relay.update(relay_cfg)
                    fresh_relay["enabled"] = True
                    save_cfg(fresh_cfg)
                    self.cfg = fresh_cfg
                    if hasattr(self, "cb_relay_on"):
                        self.cb_relay_on.setChecked(True)
                    if configure_relay:
                        if hasattr(self, "ed_relay_url"):
                            self.ed_relay_url.setText(relay_cfg["url"])
                        if hasattr(self, "ed_relay_secret"):
                            self.ed_relay_secret.setText(relay_cfg["secret"])
                if configure_relay:
                    from noah.remote.relay_client import extract_relay_host
                    host = extract_relay_host(public_base)
                    if host:
                        self.bus.send({"type": "supervisor.host_add", "host": host, "who": "owner_relay"})
                self.bus.send({"type": "relay.reconnect"})
            except Exception as exc:
                QMessageBox.warning(self, "Не удалось включить релей", str(exc))
                return
        try:
            result = api_keys.create_key(
                name, scopes=["models:read", "chat:complete"], models=[chosen_model],
                expires_in=expiry_seconds[expiry_label],
                model_engine=engine if providers[chosen_model] is not router.cloud else "",
            )
        except (TypeError, ValueError, OSError) as exc:
            QMessageBox.warning(self, "Не удалось создать ключ", str(exc))
            return
        try:
            from noah.remote import effective_remote_port
            port = effective_remote_port(self.cfg)
        except Exception:
            port = 8800
        msg = QMessageBox(self)
        msg.setWindowTitle("API-ключ создан")
        msg.setIcon(QMessageBox.Information)
        expires_at = result.get("expires_at")
        expiry_text = (expiry_label if expires_at else "без срока действия")
        base_url = f"http://127.0.0.1:{port}/v1"
        if funnel_base:
            base_url = funnel_base
        elif external:
            node_id = quote(str(relay_cfg.get("node_id") or "default"), safe="-_.")
            key_id = quote(str(result["id"]), safe="-_.")
            base_url = f"{public_base.rstrip('/')}/n/{node_id}/k/{key_id}/v1"
        setup_text = (
            f"Base URL: {base_url}\n"
            f"API key: {result['key']}\n"
            f"Model: {chosen_model}"
        )
        access_note = (
            "Noah запросил подключение релея. Вставьте эти три значения в сторонний OpenAI-совместимый клиент "
            "и запустите проверку подключения, если она доступна."
            if external and not funnel_base else
            "Проверьте подключение стороннего сервиса по указанному публичному адресу." if funnel_base else
            "Только для приложений на этом ПК. Этот адрес недоступен сторонним сервисам из интернета."
        )
        msg.setText(
            "Скопируйте параметры сейчас: полный секрет больше не будет показан.\n\n"
            f"{setup_text}\n"
            f"Срок действия: {expiry_text}\n"
            "Доступ: только чат и список моделей.\n\n"
            f"{access_note}"
        )
        msg.setTextInteractionFlags(Qt.TextSelectableByMouse | Qt.TextSelectableByKeyboard)
        copy_btn = msg.addButton("Скопировать настройки", QMessageBox.ActionRole)
        msg.addButton(QMessageBox.Close)
        msg.exec()
        if msg.clickedButton() is copy_btn:
            try:
                from PySide6.QtWidgets import QApplication
                QApplication.clipboard().setText(setup_text)
            except Exception:
                pass

    def _revoke_noah_external_api_key(self) -> None:
        """Revoke a generated external API key without revealing its secret."""
        from PySide6.QtWidgets import QInputDialog, QMessageBox
        from noah import api_keys
        now = int(time.time())
        entries = [k for k in api_keys.list_keys()
                   if not k.get("revoked") and
                   (not k.get("expires_at") or int(k["expires_at"]) > now)]
        if not entries:
            QMessageBox.information(self, "API-ключи Noah", "Нет действующих ключей.")
            return
        labels = []
        for key in entries:
            models = ", ".join(key.get("models") or []) or "все доступные модели"
            expiry = f"до {key['expires_at']}" if key.get("expires_at") else "без срока"
            labels.append(f"{len(labels) + 1}. {key.get('name')} — {key.get('prefix')}… — {models} — {expiry}")
        label, ok = QInputDialog.getItem(self, "Отозвать API-ключ", "Ключ:", labels, 0, False)
        if not ok:
            return
        idx = labels.index(label)
        if QMessageBox.question(self, "Подтверждение", f"Отозвать ключ «{entries[idx].get('name')}»?") != QMessageBox.Yes:
            return
        try:
            revoked = api_keys.revoke_key(str(entries[idx].get("id") or ""))
        except OSError:
            QMessageBox.warning(self, "API-ключ Noah", "Не удалось сохранить отзыв ключа. Проверьте доступ к каталогу данных Ноя.")
            return
        if not revoked:
            QMessageBox.warning(self, "API-ключ Noah", "Не удалось подтвердить отзыв: ключ не найден.")
            return
        QMessageBox.information(self, "API-ключ Noah", "Ключ отозван для новых запросов. Уже принятые запросы могут завершиться.")

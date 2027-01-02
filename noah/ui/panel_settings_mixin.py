"""Panel settings feature mixin.

Methods operate on the shared Panel instance; public UI and bus contracts stay
owned by the facade while implementation is grouped by responsibility."""
from __future__ import annotations

from noah.supervisor import ALLOWED_HOSTS
from noah.ui.settings_search import settings_match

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
from noah import config as cfgmod

import os
import time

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
        self._settings_revealed = None
        header = QHBoxLayout()
        key = "nav.settings"
        title = self._reg_i18n(QLabel(self._aurora_text(key)), key)
        title.setObjectName("page")
        header.addWidget(title, 1)
        v.addLayout(header)
        _simple_row = QHBoxLayout()
        self.cb_settings_simple = QCheckBox("Простые настройки — только основное")
        self.cb_settings_simple.setChecked(bool(self.cfg.get("ui", {}).get("settings_simple", True)))
        self.cb_settings_simple.setToolTip(i18nmod.tr("settings.simple_tip", getattr(self, "_ui_lang", "ru")))
        self._reg_i18n(self.cb_settings_simple, "settings.simple_tip", "tooltip")
        self.cb_settings_simple.toggled.connect(self._toggle_settings_simple)
        self._reg_i18n(self.cb_settings_simple, "settings.simple_mode", "text")
        _simple_row.addWidget(self.cb_settings_simple)
        self._settings_search = QLineEdit()
        self._settings_search.setClearButtonEnabled(True)
        self._reg_i18n(self._settings_search, "settings.search.placeholder", "placeholder")
        self._settings_search.setPlaceholderText(i18nmod.tr("settings.search.placeholder", getattr(self, "_ui_lang", "ru")))
        self._reg_i18n(self._settings_search, "settings.search.placeholder", "accessible")
        self._settings_search.setAccessibleName(self._settings_search.placeholderText())
        _simple_row.addWidget(self._settings_search, 1)
        self._settings_result_count = QLabel()
        self._settings_result_count.setObjectName("auroraToolCount")
        self._settings_result_count.hide()
        _simple_row.addWidget(self._settings_result_count)
        v.addLayout(_simple_row)
        self._settings_matches = QListWidget()
        self._settings_matches.setMaximumHeight(140)
        self._settings_matches.setObjectName("auroraSettingsResults")
        self._settings_matches.hide()
        v.addWidget(self._settings_matches)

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
        _t4_sc, _t4_cnt, iv_access = _mk_settings_tab()
        iv = iv_main  # для совместимости создания секций; ниже раскладываем по вкладкам

        _spec_boxes, gb_selfdev, gb_usage, gb_integ, gb_ss = self._build_settings_core_sections(w, iv)

        gb_voice = self._build_settings_voice_section(iv)

        gb_mobile = self._build_mobile_pairing_section()
        iv_isl.addWidget(gb_mobile)
        self._build_settings_aurora_section(iv_isl)
        self._build_settings_appearance_section(iv_isl)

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
        btn_relay_help = QPushButton("Как запустить публичный HTTPS-релей")
        btn_relay_help.clicked.connect(self._show_noah_relay_setup_help)
        frl.addRow(btn_relay_help)
        btn_funnel = QPushButton("Без VPS: Tailscale Funnel")
        btn_funnel.clicked.connect(self._show_noah_funnel_setup)
        frl.addRow(btn_funnel)
        managed_api = QPushButton("Внешний API через релей Ноя")
        managed_api.clicked.connect(self._show_managed_api)
        frl.addRow(managed_api)
        self._noah_public_api_button = QPushButton("Включить внешний API без аккаунта")
        self._noah_public_api_button.clicked.connect(self._show_noah_public_api)
        frl.addRow(self._noah_public_api_button)
        self._update_noah_public_api()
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
        self._build_access_overview(iv_access)
        self._settings_tabs.addTab(_t4_sc, "Доступ и приватность")
        self._settings_tabs.currentChanged.connect(self._fit_active_settings_tab)
        self._reg_i18n(self._settings_tabs, "settings.tab.main", "tab:0")
        self._reg_i18n(self._settings_tabs, "settings.tab.island", "tab:1")
        self._reg_i18n(self._settings_tabs, "settings.tab.voice", "tab:2")
        self._reg_i18n(self._settings_tabs, "settings.tab.sys", "tab:3")
        self._reg_i18n(self._settings_tabs, "settings.tab.access", "tab:4")
        self._settings_search_sections = []
        aliases = {
            gb_mobile: "qr телефон смартфон андроид подключение прямой эфир управление экран phone android pairing screen control",
            gb_relay: "base url https api ключ внешний доступ relay api key funnel ssh",
            gb_bak: "резервная копия восстановление backup restore",
            gb_hosts: "сеть домен разрешения network domain allowlist whitelist",
            gb_voice: "микрофон динамик голос звук microphone speaker audio stt tts",
            gb_ss: "зрение экран screenshot screen vision",
            self._privacy_pause_btn: "приватность пауза разрешения privacy permissions pause",
            self.ed_user_name: "имя пользователь name profile",
            self.cb_island_minimal: "островок мобильный телефон обучение island mobile teach",
            self.cb_aurora_motion: "фон робот анимация оформление background backdrop theme motion",
            self.ed_num_ctx: "контекст токены модель context tokens model ollama llama cpp",
        }
        for tab, layout in enumerate((iv_main, iv_isl, iv_voice, iv_sys, iv_access)):
            for pos in range(layout.count()):
                group = layout.itemAt(pos).widget()
                if isinstance(group, QGroupBox):
                    keywords = " ".join(text for target, text in aliases.items()
                                        if target is group or group.isAncestorOf(target))
                    self._settings_search_sections.append((tab, group, keywords))
        self._settings_starters = self._build_settings_starters((
            ("aurora.settings_name", "users", self.ed_user_name),
            ("aurora.settings_look", "sparkle", self.cb_aurora_motion),
            ("aurora.settings_audio", "mic", gb_voice),
            ("aurora.settings_mobile", "phone", gb_mobile),
            ("aurora.settings_privacy", "shield", self._privacy_pause_btn),
        ))
        v.addWidget(self._settings_starters)
        self._settings_tabs.currentChanged.connect(self._dismiss_settings_reveal)
        self._settings_highlight = None
        self._settings_highlight_timer = QTimer(w)
        self._settings_highlight_timer.setSingleShot(True)
        self._settings_highlight_timer.timeout.connect(self._clear_settings_highlight)
        find = QShortcut(QKeySequence.StandardKey.Find, w)
        find.setContext(Qt.WidgetWithChildrenShortcut)
        find.activated.connect(self._focus_settings_search)
        for key, action in (
            (Qt.Key_Down, lambda: self._step_settings_match(1)),
            (Qt.Key_Up, lambda: self._step_settings_match(-1)),
            (Qt.Key_Escape, self._settings_search.clear),
        ):
            shortcut = QShortcut(key, self._settings_search)
            shortcut.setContext(Qt.WidgetShortcut)
            shortcut.activated.connect(action)
        self._settings_search.textChanged.connect(self._find_settings_sections)
        self._settings_search.returnPressed.connect(self._open_settings_match)
        self._settings_matches.itemClicked.connect(self._open_settings_match)
        self._settings_matches.itemActivated.connect(self._open_settings_match)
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
        if self.cmb_local_provider.currentText() == "llamacpp":
            self._refresh_models()
        self.cb_settings_simple.toggled.connect(self._schedule_settings_save)
        return w

    def _build_mobile_pairing_section(self) -> QGroupBox:
        title_key = "aurora.settings_mobile"
        group = self._reg_i18n(QGroupBox(self._aurora_text(title_key)), title_key, "title")
        group.setObjectName("mobilePairingSection")
        column = QVBoxLayout(group)
        column.setSpacing(9)

        def hint(text):
            label = QLabel(text)
            label.setObjectName("pageSub")
            label.setWordWrap(True)
            column.addWidget(label)
            return label

        hint("Для первого подключения телефон и ПК должны быть в одной доверенной локальной сети. "
             "Откройте в NoahMobile «Сканировать QR» — адрес и токен вводить не нужно.")
        basic = QPushButton("Подключить телефон по QR")
        basic.setObjectName("primary")
        basic.clicked.connect(self._show_mobile_pairing_qr)
        basic_row = FlowLayout(margin=0, spacing=8)
        basic_row.addWidget(basic)
        column.addLayout(basic_row)
        hint("Обычное подключение: чат и файлы, без доступа к экрану и вводу на ПК.")

        heading = QLabel("Временный доступ к экрану")
        heading.setObjectName("groupTitle")
        column.addWidget(heading)
        hint("Просмотр не даёт управлять ПК. Управление мышью и клавиатурой требует отдельного "
             "подтверждения на ПК. Доступ к экрану действует до 10 минут после подключения.")
        screen = QPushButton("QR с прямым эфиром (10 мин)")
        screen.setObjectName("ghost")
        screen.clicked.connect(lambda: self._show_mobile_pairing_qr(screen=True))
        control = QPushButton("QR с управлением ПК (10 мин)")
        control.setObjectName("ghost")
        control.clicked.connect(lambda: self._show_mobile_pairing_qr(control=True))
        grants = FlowLayout(margin=0, spacing=8)
        grants.addWidget(screen)
        grants.addWidget(control)
        column.addLayout(grants)
        note = self._mobile_screen_availability_note(screen, control)
        if note is not None:
            column.addWidget(note)

        stop = QPushButton("Остановить экран и управление")
        stop.setObjectName("ghost")
        stop.clicked.connect(self._revoke_mobile_screen)
        revoke = QPushButton("Отключить QR-телефоны")
        revoke.setObjectName("danger")
        revoke.clicked.connect(self._revoke_mobile_pairing)
        actions = FlowLayout(margin=0, spacing=8)
        actions.addWidget(stop)
        actions.addWidget(revoke)
        column.addLayout(actions)
        hint("Остановить экран — сохранить чат и файлы. Отключить телефоны — завершить все QR-сеансы.")
        return group

    @staticmethod
    def _mobile_screen_availability_note(*buttons: QPushButton) -> QLabel | None:
        from noah.remote.screen_rtc import screen_rtc_unavailable_reason

        reason = screen_rtc_unavailable_reason()
        if not reason:
            return None
        for button in buttons:
            button.setEnabled(False)
            button.setToolTip(reason)
        note = QLabel(reason)
        note.setWordWrap(True)
        return note

    def _build_settings_starters(self, actions) -> QWidget:
        panel = QWidget()
        column = QVBoxLayout(panel)
        column.setContentsMargins(0, 0, 0, 0)
        key = "aurora.settings_starters"
        title = self._reg_i18n(QLabel(self._aurora_text(key)), key)
        title.setObjectName("groupTitle")
        column.addWidget(title)
        row = FlowLayout(spacing=8, center_rows=True)
        self._settings_starter_buttons = {}
        for key, icon_name, target in actions:
            for index, (_tab, group, _) in enumerate(self._settings_search_sections):
                if target is not group and not group.isAncestorOf(target):
                    continue
                button = self._reg_i18n(QPushButton(self._aurora_text(key)), key)
                button.setObjectName("auroraStarter")
                button.setCursor(Qt.PointingHandCursor)
                icon = _qicon(icon_name)
                if icon is not None:
                    button.setIcon(icon)
                button.clicked.connect(lambda _checked=False, match=index: self._open_settings_section(match))
                row.addWidget(button)
                self._settings_starter_buttons[key] = button
                break
        column.addLayout(row)
        return panel

    def _dismiss_settings_reveal(self, *_args) -> None:
        target = self._settings_revealed
        if target is not None:
            self._settings_revealed = None
            target.setVisible(not self.cb_settings_simple.isChecked())
            self._fit_active_settings_tab()

    def _focus_settings_search(self) -> None:
        self._settings_search.setFocus(Qt.ShortcutFocusReason)
        self._settings_search.selectAll()

    def _step_settings_match(self, step: int) -> None:
        results = self._settings_matches
        if results.isHidden() or not results.count():
            return
        row = (results.currentRow() + step) % results.count()
        item = results.item(row)
        if item.data(Qt.ItemDataRole.UserRole) is not None:
            results.setCurrentRow(row)
            results.scrollToItem(item)

    def _find_settings_sections(self, query: str) -> None:
        results = self._settings_matches
        results.clear()
        self._settings_starters.setVisible(not query.strip())
        self._settings_result_count.setVisible(bool(query.strip()))
        if not query.strip():
            results.hide()
            return
        for index, (tab, group, keywords) in enumerate(self._settings_search_sections):
            # Search captions only, never saved values (keys, paths or addresses).
            captions = [widget.text() for widget in group.findChildren(QCheckBox)]
            for form in group.findChildren(QFormLayout):
                for row in range(form.rowCount()):
                    cell = form.itemAt(row, QFormLayout.ItemRole.LabelRole)
                    label = cell.widget() if cell is not None else None
                    if isinstance(label, QLabel):
                        captions.append(label.text())
            if settings_match(query, group.title(), keywords, *captions):
                title = f"{self._settings_tabs.tabText(tab)} → {group.title()}"
                item = QListWidgetItem(title)
                item.setData(Qt.ItemDataRole.UserRole, index)
                item.setToolTip(title)
                results.addItem(item)
        self._settings_result_count.setText(str(results.count()))
        if results.count():
            results.setCurrentRow(0)
        else:
            item = QListWidgetItem(i18nmod.tr("settings.search.empty", getattr(self, "_ui_lang", "ru")))
            item.setFlags(Qt.ItemFlag.NoItemFlags)
            results.addItem(item)
        results.show()

    def _open_settings_match(self, item=None) -> None:
        item = item if item is not None else self._settings_matches.currentItem()
        index = item.data(Qt.ItemDataRole.UserRole) if item is not None else None
        if index is None:
            return
        self._open_settings_section(index)

    def _open_settings_section(self, index: int) -> None:
        tab, target, _ = self._settings_search_sections[index]
        self._dismiss_settings_reveal()
        self._settings_tabs.setCurrentIndex(tab)
        if target in self._settings_extra and self.cb_settings_simple.isChecked():
            self._settings_revealed = target
            target.show()
            self._fit_active_settings_tab()
        self._settings_search.clear()
        scroll = self._settings_tabs.widget(tab)
        self._clear_settings_highlight()
        self._settings_highlight = target
        self._style_settings_target(target, True)
        self._settings_highlight_timer.start(1800)
        QTimer.singleShot(0, target, lambda: self._scroll_to_settings_group(scroll, target))

    @staticmethod
    def _scroll_to_settings_group(scroll, target) -> None:
        if not scroll.isVisible() or not target.isVisible():
            return
        y = target.mapTo(scroll.widget(), QPoint()).y()
        scroll.verticalScrollBar().setValue(max(0, y - 8))

    @staticmethod
    def _style_settings_target(target, active: bool) -> None:
        target.setProperty("auroraSettingTarget", active)
        target.style().unpolish(target)
        target.style().polish(target)
        target.update()

    def _clear_settings_highlight(self) -> None:
        if self._settings_highlight is not None:
            self._style_settings_target(self._settings_highlight, False)
            self._settings_highlight = None

    def _build_access_overview(self, layout) -> None:
        """Single-page, read-only overview of currently enabled privacy access."""
        box = QGroupBox("Что сейчас разрешено Ною")
        box_layout = QVBoxLayout(box)
        box_layout.setSpacing(8)
        intro = QLabel(
            "Сводка настроек доступа. Это не означает, что микрофон или экран "
            "активны прямо сейчас: показаны только включённые режимы и разрешения."
        )
        intro.setObjectName("pageSub")
        intro.setWordWrap(True)
        box_layout.addWidget(intro)
        self._access_overview_label = QLabel()
        self._access_overview_label.setObjectName("pageSub")
        self._access_overview_label.setWordWrap(True)
        box_layout.addWidget(self._access_overview_label)
        row = QHBoxLayout()
        refresh = QPushButton("Обновить сводку")
        refresh.clicked.connect(self._refresh_access_overview)
        row.addWidget(refresh)
        voice = QPushButton("Настройки голоса и зрения")
        voice.clicked.connect(lambda: self._settings_tabs.setCurrentIndex(2))
        row.addWidget(voice)
        security = QPushButton("Настройки защиты")
        security.clicked.connect(lambda: self._settings_tabs.setCurrentIndex(3))
        row.addWidget(security)
        try:
            _privacy_cfg = (cfgmod.load() or {}).get("privacy") or {}
            _restore = _privacy_cfg.get("pause_restore") if isinstance(_privacy_cfg, dict) else None
            required = {"wake_enabled", "voice_input", "screen_enabled"}
            self._privacy_pause_snapshot = (
                {key: bool(_restore[key]) for key in required}
                if isinstance(_restore, dict) and required.issubset(_restore) else None
            )
        except Exception:
            self._privacy_pause_snapshot = None
        self._privacy_pause_btn = QPushButton(
            "Возобновить микрофон и экран" if self._privacy_pause_snapshot
            else "Поставить микрофон и экран на паузу"
        )
        self._privacy_pause_btn.setToolTip(
            "Отключает wake word, голосовой ввод по кнопке и наблюдение за экраном. "
            "Повторное нажатие восстанавливает настройки, сохранённые перед паузой."
        )
        self._privacy_pause_btn.clicked.connect(self._toggle_privacy_pause)
        row.addWidget(self._privacy_pause_btn)
        journal_btn = QPushButton("Открыть журнал действий")
        journal_btn.clicked.connect(lambda: self._switch_page(self.PAGE_LOG))
        row.addWidget(journal_btn)
        row.addStretch(1)
        box_layout.addLayout(row)
        layout.addWidget(box)
        layout.addStretch(1)
        self._refresh_access_overview()

    def _toggle_privacy_pause(self) -> None:
        """Pause microphone and screen watching together; second click restores prior flags."""
        try:
            cfg = cfgmod.load() or {}
            privacy_cfg = cfg.get("privacy")
            if not isinstance(privacy_cfg, dict):
                privacy_cfg = {}
                cfg["privacy"] = privacy_cfg
            if getattr(self, "_privacy_pause_snapshot", None) is None:
                voice_cfg = cfg.get("voice") or {}
                ui_cfg = cfg.get("ui") or {}
                screen_cfg = cfg.get("screensense") or {}
                next_snapshot = {
                    "wake_enabled": bool(voice_cfg.get("wake_enabled", True)),
                    "voice_input": bool(ui_cfg.get("voice_input", False)),
                    "screen_enabled": bool(screen_cfg.get("enabled", True)),
                }
                privacy_cfg["pause_restore"] = dict(next_snapshot)
                cfg.setdefault("voice", {})["wake_enabled"] = False
                cfg.setdefault("ui", {})["voice_input"] = False
                cfg.setdefault("screensense", {})["enabled"] = False
                paused = True
            else:
                snapshot = self._privacy_pause_snapshot
                privacy_cfg.pop("pause_restore", None)
                cfg.setdefault("voice", {})["wake_enabled"] = snapshot["wake_enabled"]
                cfg.setdefault("ui", {})["voice_input"] = snapshot["voice_input"]
                cfg.setdefault("screensense", {})["enabled"] = snapshot["screen_enabled"]
                next_snapshot = None
                paused = False
            cfgmod.save(cfg)
            self._privacy_pause_snapshot = next_snapshot
            # The settings are already saved as one change. Reflect them without
            # firing the checkbox autosave handlers and sending partial updates.
            for attr, section, key, default in (
                ("cb_wake", "voice", "wake_enabled", True),
                ("cb_voice_in", "ui", "voice_input", False),
                ("cb_ss_on", "screensense", "enabled", True),
            ):
                checkbox = getattr(self, attr, None)
                if checkbox is not None:
                    was_blocked = checkbox.blockSignals(True)
                    try:
                        checkbox.setChecked(bool(cfg.get(section, {}).get(key, default)))
                    finally:
                        checkbox.blockSignals(was_blocked)
            self._set_ears_state(bool(cfg.get("voice", {}).get("wake_enabled", True)))
            if hasattr(self, "bus"):
                self.bus.send({"type": "voice.wake_toggle",
                               "enabled": bool(cfg.get("voice", {}).get("wake_enabled", True))})
                self.bus.send({"type": "config.updated"})
            listener = getattr(self, "_listener", None)
            if paused and listener is not None and getattr(listener, "listening", False):
                listener.stop()
                self._speak_state(False)
            self._privacy_pause_btn.setText(
                "Возобновить микрофон и экран" if paused
                else "Поставить микрофон и экран на паузу"
            )
            journal.log("приватность", "микрофон и экран поставлены на паузу" if paused
                        else "настройки микрофона и экрана восстановлены")
            self._refresh_access_overview()
        except Exception as exc:
            journal.error("приватность", "не удалось переключить паузу микрофона и экрана", exc=exc)
            QMessageBox.warning(self, "Приватность", f"Не удалось применить настройку: {type(exc).__name__}")

    def _refresh_access_overview(self) -> None:
        """Refresh the non-secret privacy/access summary from persisted settings."""
        try:
            cfg = cfgmod.load() or {}
            voice_cfg = cfg.get("voice") or {}
            ui_cfg = cfg.get("ui") or {}
            screen_cfg = cfg.get("screensense") or {}
            wake = bool(voice_cfg.get("wake_enabled", True))
            wake_runtime = getattr(self, "_wake_runtime_enabled", None)
            listener = getattr(self, "_listener", None)
            manual_mic = bool(getattr(listener, "listening", False)) if listener is not None else False
            voice_input = bool(ui_cfg.get("voice_input", False))
            screen_watch = bool(screen_cfg.get("enabled", True))
            try:
                from noah.api_keys import list_keys
                active_keys = [key for key in list_keys()
                               if not key.get("revoked") and
                               (not key.get("expires_at") or int(key["expires_at"]) > time.time())]
            except Exception:
                active_keys = None
            keys_text = ("не удалось прочитать" if active_keys is None else
                         f"{len(active_keys)} активных" if active_keys else "нет активных")
            lines = [
                f"Wake word: {'разрешён' if wake else 'выключен'}; состояние ядра: "
                f"{'слушает' if wake_runtime else 'не слушает' if wake_runtime is False else 'ещё не получено'}.",
                f"Голосовой ввод по кнопке: {'разрешён' if voice_input else 'выключен'}; "
                f"сейчас захватывает микрофон: {'да' if manual_mic else 'нет'}.",
                f"Наблюдение за экраном: {'включено в настройках' if screen_watch else 'выключено'}.",
                f"Внешние API-ключи Noah: {keys_text}; инструменты/действия через них не разрешены.",
                "Сетевые порты и UPnP эта панель автоматически не открывает.",
            ]
            self._access_overview_label.setText("\n".join(lines))
        except Exception as exc:
            self._access_overview_label.setText(f"Не удалось обновить сводку: {type(exc).__name__}")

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
            self.cb_glow, self.cb_aurora_motion, self.cb_bubble, self.cb_voice_rem, self.cb_voice_in,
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
        self.sl_aurora_artwork.valueChanged.connect(self._schedule_settings_save)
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
        _jlbl = QLabel(f"Локальный журнал событий: {self._journal_path}. Он не является "
                       f"полным аудитом прочитанных/изменённых данных; сообщения и содержимое "
                       f"экрана сюда не записываются. При сбое приложите этот файл и отчёт "
                       f"data/crash/crash_*.log.")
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
        filter_row = QHBoxLayout()
        self._activity_filter = QComboBox()
        self._activity_filter.addItems([
            "Все события", "Ошибки", "Доступ и сеть", "Голос и экран", "Действия и инструменты",
        ])
        self._activity_filter.currentIndexChanged.connect(self._render_activity_log)
        filter_row.addWidget(self._activity_filter)
        self._activity_search = QLineEdit()
        self._activity_search.setPlaceholderText("Фильтр по подсистеме или тексту события…")
        self._activity_search.textChanged.connect(self._render_activity_log)
        filter_row.addWidget(self._activity_search, 1)
        v.addLayout(filter_row)
        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setStyleSheet(
            "font-family: 'Cascadia Code', 'Consolas', monospace; font-size: 12px;")
        self.log_view.setPlaceholderText("Здесь появится журнал событий…")
        v.addWidget(self.log_view)
        self._activity_lines: list[str] = []
        return w

    def _open_journal_folder(self) -> None:
        """Открыть папку с журналом и crash-отчётами (для отправки в диагностику)."""
        try:
            journal.log("панель", "пользователь открыл папку журналов")
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self._journal_path.parent)))
        except Exception as e:
            journal.error("панель", "не удалось открыть папку журналов", exc=e)

    def _load_journal_into_view(self) -> None:
        """Load a privacy-safe event tail, then render the selected Activity View filter."""
        try:
            self._activity_lines = journal.tail(1000).splitlines()
            self._render_activity_log()
        except Exception as e:
            self.log_view.setPlainText(f"журнал недоступен: {e}")

    def _render_activity_log(self, *_args) -> None:
        """Filter the local event log without modifying or uploading its contents."""
        lines = list(getattr(self, "_activity_lines", []))
        category = self._activity_filter.currentIndex() if hasattr(self, "_activity_filter") else 0
        query = self._activity_search.text().strip().casefold() if hasattr(self, "_activity_search") else ""
        groups = {
            1: (" [!]", "ошибка", "error", "сбой"),
            2: ("api", "ключ", "доступ", "remote", "relay", "пульт", "сеть"),
            3: ("голос", "микрофон", "экран", "зрение", "voice", "screensense"),
            4: ("действие", "инструмент", "action", "tool", "команда"),
        }
        markers = groups.get(category, ())
        visible = [line for line in lines
                   if (not markers or any(marker in line.casefold() for marker in markers))
                   and (not query or query in line.casefold())]
        self.log_view.setPlainText("\\n".join(visible[-1000:]) if visible
                                   else "Нет событий по выбранному фильтру.")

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

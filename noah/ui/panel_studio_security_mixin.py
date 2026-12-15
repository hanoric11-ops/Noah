"""Security page and leftovers-cleanup controls for the panel."""
from __future__ import annotations

from noah.ui.theme import BG2, BORDER
from noah import APP_NAME
from noah.ui.panel_helpers import FlowLayout
from pathlib import Path
from PySide6.QtWidgets import QWidget, QVBoxLayout, QHBoxLayout, QLineEdit, QPushButton, QLabel, QCheckBox, QMessageBox, QPlainTextEdit, QListWidget, QListWidgetItem, QSizePolicy
from PySide6.QtCore import Qt
from noah import supervisor as supervisor_mod


class _PanelStudioSecurityMixin:
    """Build and operate the studio security page."""

    def _security_page(self) -> QWidget:
        w, v = self._wrap_scroll_page(
            "Безопасность, Песочница и Обслуживание",
            "Единый центр: статус Надзирателя (DLP + whitelist + автоадаптация), Песочница, "
            "аудит кода, URL и файлов, скан хвостов/карантин, бэкапы ОС и игровых сейвов.",
            title_key="security.title",
            sub_key="security.sub",
        )
        # Живая панель Надзирателя и сетевого белого списка
        g_card = self._card()
        gv = QVBoxLayout(g_card)
        gv.setContentsMargins(16, 14, 16, 14)
        gv.setSpacing(8)
        gv.addWidget(self._card_title("🛡 Надзиратель и сетевой белый список"))
        self.lbl_sec_guard_status = QLabel("Загрузка статуса Надзирателя…")
        self.lbl_sec_guard_status.setObjectName("heroSub")
        self.lbl_sec_guard_status.setWordWrap(True)
        gv.addWidget(self.lbl_sec_guard_status)

        g_top = FlowLayout(margin=0, spacing=8)
        self.cb_sec_auto_adapt = QCheckBox("Автоадаптация белых списков (безопасные сервисы из настроек)")
        try:
            self.cb_sec_auto_adapt.setChecked(supervisor_mod.is_auto_adapt_enabled())
        except Exception:
            self.cb_sec_auto_adapt.setChecked(True)
        self.cb_sec_auto_adapt.toggled.connect(self._sec_auto_adapt_toggled)
        g_top.addWidget(self.cb_sec_auto_adapt)
        self.cb_sec_allow_safe_sites = QCheckBox("Доступ ко всем безопасным сайтам (кроме фишинга и опасных зон)")
        try:
            self.cb_sec_allow_safe_sites.setChecked(supervisor_mod.is_allow_all_safe_sites())
        except Exception:
            self.cb_sec_allow_safe_sites.setChecked(False)
        self.cb_sec_allow_safe_sites.toggled.connect(self._sec_allow_safe_toggled)
        g_top.addWidget(self.cb_sec_allow_safe_sites)
        btn_adapt_now = QPushButton("⚡ Адаптировать сейчас")
        btn_adapt_now.setObjectName("ghost")
        btn_adapt_now.setCursor(Qt.PointingHandCursor)
        btn_adapt_now.clicked.connect(self._adapt_hosts_clicked)
        g_top.addWidget(btn_adapt_now)
        btn_blocks = QPushButton("🚫 Блокировки")
        btn_blocks.setObjectName("ghost")
        btn_blocks.setCursor(Qt.PointingHandCursor)
        btn_blocks.clicked.connect(self._show_whitelist_blocks)
        g_top.addWidget(btn_blocks)
        btn_ext_links = QPushButton("🔗 Ссылки (HF / GitHub / 3D)")
        btn_ext_links.setObjectName("ghost")
        btn_ext_links.setCursor(Qt.PointingHandCursor)
        btn_ext_links.clicked.connect(self._show_external_links_clicked)
        g_top.addWidget(btn_ext_links)
        gv.addLayout(g_top)

        g_cand = QHBoxLayout()
        self.ed_sec_host = QLineEdit()
        self.ed_sec_host.setPlaceholderText("Домен или URL для проверки / добавления (например: api.groq.com)")
        self.ed_sec_host.setMinimumWidth(180)
        g_cand.addWidget(self.ed_sec_host, 1)
        btn_assess = QPushButton("🔎 Проверить домен")
        btn_assess.setObjectName("ghost")
        btn_assess.setCursor(Qt.PointingHandCursor)
        btn_assess.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        btn_assess.clicked.connect(self._sec_assess_host_clicked)
        g_cand.addWidget(btn_assess)
        btn_sec_add = QPushButton("➕ Добавить в whitelist")
        btn_sec_add.setCursor(Qt.PointingHandCursor)
        btn_sec_add.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        btn_sec_add.clicked.connect(self._sec_add_host_clicked)
        g_cand.addWidget(btn_sec_add)
        gv.addLayout(g_cand)
        v.addWidget(g_card)

        c = self._card()
        cv = QVBoxLayout(c)
        cv.setContentsMargins(16, 14, 16, 14)
        cv.setSpacing(8)
        url_row = QHBoxLayout()
        self.ed_sec_url = QLineEdit()
        self.ed_sec_url.setPlaceholderText("URL или домен для аудита безопасности (https://…)")
        self.ed_sec_url.setMinimumWidth(180)
        self._reg_i18n(self.ed_sec_url, "security.url_ph", "placeholder")
        b_url_chk = QPushButton("🌐 Проверить URL")
        b_url_chk.setObjectName("ghost")
        b_url_chk.setCursor(Qt.PointingHandCursor)
        b_url_chk.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        self._reg_i18n(b_url_chk, "security.audit_url", "text")
        b_url_chk.clicked.connect(lambda: self.bus.send({
            "type": "security.action", "action": "audit_url",
            "url": self.ed_sec_url.text().strip(),
        }))
        url_row.addWidget(self.ed_sec_url, 1)
        url_row.addWidget(b_url_chk)
        cv.addLayout(url_row)

        file_row = QHBoxLayout()
        self.ed_sec_audit_path = QLineEdit()
        self.ed_sec_audit_path.setPlaceholderText("Путь к файлу или архиву для анализа…")
        self.ed_sec_audit_path.setMinimumWidth(180)
        self._reg_i18n(self.ed_sec_audit_path, "security.file_ph", "placeholder")
        b_sec_browse = QPushButton("📁 Обзор…")
        b_sec_browse.setObjectName("ghost")
        b_sec_browse.setCursor(Qt.PointingHandCursor)
        b_sec_browse.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        self._reg_i18n(b_sec_browse, "btn.browse", "text")
        b_sec_browse.clicked.connect(
            lambda: self._browse_into(self.ed_sec_audit_path, mode="file", caption="Файл для аудита")
        )
        b_file_chk = QPushButton("🧪 Проверить файл")
        b_file_chk.setObjectName("ghost")
        b_file_chk.setCursor(Qt.PointingHandCursor)
        b_file_chk.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        self._reg_i18n(b_file_chk, "security.audit_file", "text")
        b_file_chk.clicked.connect(lambda: self.bus.send({
            "type": "security.action", "action": "audit_file",
            "path": self.ed_sec_audit_path.text().strip(),
        }))
        file_row.addWidget(self.ed_sec_audit_path, 1)
        file_row.addWidget(b_sec_browse)
        file_row.addWidget(b_file_chk)
        cv.addLayout(file_row)

        r = FlowLayout(margin=0, spacing=8)
        for lbl, key, act in (
            ("🛡 Статус защиты", "security.status", "status"),
            ("⚡ Отчёт адаптации", "security.adapt", "adapt_whitelist"),
            ("🔍 Аудит кода", "security.audit", "audit"),
            ("🧹 Скан хвостов", "security.leftovers", "leftovers_scan"),
            ("💾 Бэкап ОС", "security.backup", "os_backup"),
            ("🎮 Сейвы игр", "security.saves", "game_saves"),
        ):
            b = QPushButton(lbl)
            b.setObjectName("ghost")
            b.setCursor(Qt.PointingHandCursor)
            self._reg_i18n(b, key, "text")
            b.clicked.connect(lambda _=False, a=act: self.bus.send({
                "type": "security.action", "action": a,
            }))
            r.addWidget(b)
        b_game_coach = QPushButton("🎯 Игровой коуч")
        b_game_coach.setObjectName("ghost")
        b_game_coach.setCursor(Qt.PointingHandCursor)
        b_game_coach.setToolTip("Определить игру, снять экран и дать честную подсказку.")
        b_game_coach.clicked.connect(lambda: self.bus.send({
            "type": "game_coach.action", "action": "coach",
        }))
        r.addWidget(b_game_coach)

        b_bug_hunters = QPushButton("🐞 Охотники за багами")
        b_bug_hunters.setObjectName("ghost")
        b_bug_hunters.setCursor(Qt.PointingHandCursor)
        b_bug_hunters.setToolTip(
            "Запустить 3 параллельных read-only охотников за багами и собрать HTML-отчёт."
        )
        b_bug_hunters.clicked.connect(lambda: self.bus.send({
            "type": "security.action",
            "action": "bug_hunters",
            "path": self.ed_sec_audit_path.text().strip() or ".",
            "count": 3,
        }))
        r.addWidget(b_bug_hunters)

        self.btn_sec_open_artifact = QPushButton("📊 Открыть HTML-отчёт")
        self.btn_sec_open_artifact.setObjectName("ghost")
        self.btn_sec_open_artifact.setCursor(Qt.PointingHandCursor)
        self.btn_sec_open_artifact.setEnabled(False)
        self.btn_sec_open_artifact.setToolTip(
            "Открыть последний HTML-отчёт в интерактивном просмотрщике с комментариями."
        )
        self.btn_sec_open_artifact.clicked.connect(
            lambda: self._open_review_viewer(self._last_artifact_path or None)
        )
        r.addWidget(self.btn_sec_open_artifact)
        self.btn_sec_clean_leftovers = QPushButton("♻️ Убрать найденные в карантин")
        self.btn_sec_clean_leftovers.setObjectName("ghost")
        self.btn_sec_clean_leftovers.setCursor(Qt.PointingHandCursor)
        self.btn_sec_clean_leftovers.setEnabled(False)
        self._reg_i18n(self.btn_sec_clean_leftovers, "security.leftovers_clean", "text")
        self.btn_sec_clean_leftovers.clicked.connect(self._sec_clean_leftovers_clicked)
        r.addWidget(self.btn_sec_clean_leftovers)
        for lbl, comp, act in (
            ("🔬 Инспекция System Informer", "system_informer", "inspect"),
            ("🚀 Запустить System Informer", "system_informer", "start"),
            ("⚙ Winhance советы", "winhance", "advise"),
            ("🛠 Запустить Winhance", "winhance", "start"),
        ):
            bc = QPushButton(lbl)
            bc.setObjectName("ghost")
            bc.setCursor(Qt.PointingHandCursor)
            bc.clicked.connect(lambda _=False, cp=comp, a=act: self.bus.send({
                "type": "companion.action",
                "companion": cp,
                "action": a,
                "target": "security",
            }))
            r.addWidget(bc)
        cv.addLayout(r)
        self.security_out = QPlainTextEdit()
        self.security_out.setReadOnly(True)
        self.security_out.setMinimumHeight(220)
        self.security_out.setPlaceholderText(
            "Здесь появится отчёт Надзирателя, проверка доменов, журнал заблокированных запросов или аудит кода…"
        )
        cv.addWidget(self.security_out)

        self.sec_leftovers_box = QWidget()
        self.sec_leftovers_box.setVisible(False)
        lo_box = QVBoxLayout(self.sec_leftovers_box)
        lo_box.setContentsMargins(0, 6, 0, 0)
        lo_box.setSpacing(6)
        lo_hdr = FlowLayout(margin=0, spacing=8)
        self.lbl_sec_leftovers_hdr = QLabel("Кандидаты в карантин (отметьте галочкой нужные папки):")
        self.lbl_sec_leftovers_hdr.setObjectName("pageSub")
        self.lbl_sec_leftovers_hdr.setWordWrap(True)
        lo_hdr.addWidget(self.lbl_sec_leftovers_hdr)
        self.btn_sec_leftovers_all = QPushButton("☑ Выбрать все")
        self.btn_sec_leftovers_all.setObjectName("ghost")
        self.btn_sec_leftovers_all.setCursor(Qt.PointingHandCursor)
        self.btn_sec_leftovers_all.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        self.btn_sec_leftovers_all.clicked.connect(lambda: self._sec_leftovers_select_all(True))
        lo_hdr.addWidget(self.btn_sec_leftovers_all)
        self.btn_sec_leftovers_none = QPushButton("☐ Снять все")
        self.btn_sec_leftovers_none.setObjectName("ghost")
        self.btn_sec_leftovers_none.setCursor(Qt.PointingHandCursor)
        self.btn_sec_leftovers_none.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        self.btn_sec_leftovers_none.clicked.connect(lambda: self._sec_leftovers_select_all(False))
        lo_hdr.addWidget(self.btn_sec_leftovers_none)
        lo_box.addLayout(lo_hdr)
        self.sec_leftovers_list = QListWidget()
        self.sec_leftovers_list.setObjectName("leftoversList")
        self.sec_leftovers_list.setMinimumHeight(180)
        self.sec_leftovers_list.setMaximumHeight(320)
        self.sec_leftovers_list.setWordWrap(True)
        self.sec_leftovers_list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.sec_leftovers_list.setStyleSheet(
            f"QListWidget {{ background: {BG2}; border: 1px solid {BORDER}; border-radius: 10px; padding: 4px; }}"
        )
        self.sec_leftovers_list.itemChanged.connect(self._sec_leftovers_selection_changed)
        lo_box.addWidget(self.sec_leftovers_list)
        self.lbl_sec_leftovers_summary = QLabel("")
        self.lbl_sec_leftovers_summary.setObjectName("pageSub")
        self.lbl_sec_leftovers_summary.setWordWrap(True)
        lo_box.addWidget(self.lbl_sec_leftovers_summary)
        cv.addWidget(self.sec_leftovers_box)
        v.addWidget(c)

        hx_card = self._card()
        hxv = QVBoxLayout(hx_card)
        hxv.setContentsMargins(16, 14, 16, 14)
        hxv.setSpacing(8)
        hxv.addWidget(self._card_title("🧬 NeMo Helix: Guardrails, Agent Hardener, Compass & Evals"))
        self.ed_helix_input = QLineEdit()
        self.ed_helix_input.setPlaceholderText("Текст/промпт для проверки Guardrails, PII-скана или Prompt Master…")
        hxv.addWidget(self.ed_helix_input)
        hx_row = FlowLayout(margin=0, spacing=8)
        for lbl, act in (
            ("🧬 Статус Helix", "status"),
            ("⚔ Hardener (War-Game)", "harden"),
            ("🧭 Compass (Трейсы)", "compass"),
            ("📊 Evals (Closed-Book)", "eval"),
            ("✍ Eval Author", "author_eval"),
            ("🔍 PII/Secret Скан", "pii_scan"),
            ("🛡 Проверить Guardrail", "guardrail"),
            ("✨ Prompt Master", "prompt_master"),
        ):
            bhx = QPushButton(lbl)
            bhx.setObjectName("ghost")
            bhx.setCursor(Qt.PointingHandCursor)
            bhx.clicked.connect(lambda _=False, a=act: self.bus.send({
                "type": "helix.action",
                "action": a,
                "text": self.ed_helix_input.text().strip(),
                "prompt": self.ed_helix_input.text().strip(),
                "target": self.ed_helix_input.text().strip(),
            }))
            hx_row.addWidget(bhx)
        hxv.addLayout(hx_row)
        v.addWidget(hx_card)

        v.addStretch(1)
        return w

    def _sec_fmt_bytes(num: int) -> str:
        val = float(max(0, int(num or 0)))
        for unit in ("Б", "КБ", "МБ", "ГБ"):
            if val < 1024 or unit == "ГБ":
                return f"{val:.1f} {unit}" if unit in ("МБ", "ГБ") else f"{int(val)} {unit}"
            val /= 1024.0
        return f"{int(val)} Б"

    def _sec_leftovers_select_all(self, checked: bool) -> None:
        lst = getattr(self, "sec_leftovers_list", None)
        if lst is None:
            return
        state = Qt.Checked if checked else Qt.Unchecked
        lst.blockSignals(True)
        try:
            for i in range(lst.count()):
                it = lst.item(i)
                if it is not None and (it.flags() & Qt.ItemIsUserCheckable):
                    it.setCheckState(state)
        finally:
            lst.blockSignals(False)
        self._sec_leftovers_update_summary()

    def _sec_leftovers_selection_changed(self, _item=None) -> None:
        self._sec_leftovers_update_summary()

    def _sec_leftovers_update_summary(self) -> None:
        lst = getattr(self, "sec_leftovers_list", None)
        lbl = getattr(self, "lbl_sec_leftovers_summary", None)
        if lst is None or lbl is None:
            return
        total_dirs = 0
        checked_dirs = 0
        total_bytes = 0
        checked_bytes = 0
        for i in range(lst.count()):
            it = lst.item(i)
            if it is None or not (it.flags() & Qt.ItemIsUserCheckable):
                continue
            sz = int(it.data(Qt.UserRole + 1) or 0)
            total_dirs += 1
            total_bytes += sz
            if it.checkState() == Qt.Checked:
                checked_dirs += 1
                checked_bytes += sz
        lbl.setText(
            f"Отмечено к переносу в карантин: {checked_dirs} из {total_dirs} папок "
            f"({self._sec_fmt_bytes(checked_bytes)} из {self._sec_fmt_bytes(total_bytes)})."
        )

    def _sec_leftovers_populate(self, items: list[dict]) -> None:
        lst = getattr(self, "sec_leftovers_list", None)
        box = getattr(self, "sec_leftovers_box", None)
        if lst is None or box is None:
            return
        lst.blockSignals(True)
        try:
            lst.clear()
            for entry in items or []:
                if not isinstance(entry, dict):
                    continue
                kind = str(entry.get("kind") or "dir")
                path = str(entry.get("path") or "").strip()
                name = str(entry.get("name") or (Path(path).name if path else "?"))
                if kind == "dir" and path:
                    sz = int(entry.get("size") or 0)
                    files = int(entry.get("files") or 0)
                    age = int(entry.get("age_days") or 0)
                    meta = (
                        f"{self._sec_fmt_bytes(sz)} · {files} ф. · {age} дн."
                        if (sz > 0 or files > 0 or age > 0)
                        else "папка-хвост"
                    )
                    li = QListWidgetItem(f"{name} — {meta}  ·  {path}")
                    li.setFlags((li.flags() | Qt.ItemIsUserCheckable | Qt.ItemIsEnabled) & ~Qt.ItemIsSelectable)
                    li.setCheckState(Qt.Unchecked)
                    li.setData(Qt.UserRole, path)
                    li.setData(Qt.UserRole + 1, sz)
                    li.setToolTip(path)
                    lst.addItem(li)
                elif kind == "registry" and path:
                    li = QListWidgetItem(f"[реестр, только отчёт] {name}  ·  {path}")
                    li.setFlags(Qt.ItemIsEnabled)
                    li.setToolTip(path)
                    lst.addItem(li)
        finally:
            lst.blockSignals(False)
        box.setVisible(lst.count() > 0)
        self._sec_leftovers_update_summary()

    def _sec_clean_leftovers_clicked(self) -> None:
        all_paths = list(getattr(self, "_sec_leftover_paths", []) or [])
        if not all_paths:
            self._toast(APP_NAME, "Сначала запустите скан хвостов программ.", 3000)
            return
        lst = getattr(self, "sec_leftovers_list", None)
        if lst is not None and lst.count() > 0:
            paths = []
            for i in range(lst.count()):
                it = lst.item(i)
                if it is not None and (it.flags() & Qt.ItemIsUserCheckable) and it.checkState() == Qt.Checked:
                    p = str(it.data(Qt.UserRole) or "").strip()
                    if p:
                        paths.append(p)
            if not paths:
                self._toast(
                    APP_NAME,
                    "Отметьте галочками хотя бы одну папку в списке кандидатов выше.",
                    4500,
                )
                return
        else:
            paths = all_paths
        preview_names = [Path(p).name for p in paths[:8]]
        tail_more = f"\n…и ещё {len(paths) - 8}" if len(paths) > 8 else ""
        reply = QMessageBox.question(
            self,
            "Карантинная очистка",
            f"Перенести выбранные папки-хвосты ({len(paths)}) в архив-карантин?\n\n"
            + "\n".join(f"• {nm}" for nm in preview_names)
            + tail_more,
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if reply == QMessageBox.Yes:
            self.bus.send({
                "type": "security.action",
                "action": "leftovers_clean",
                "paths": paths,
            })

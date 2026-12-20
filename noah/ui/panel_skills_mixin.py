""" Panelskillsmixin feature mixin."""
from __future__ import annotations

from noah.ui.panel_helpers import FlowLayout, _fit_combo_popup, _no_wheel
from PySide6.QtWidgets import QWidget, QVBoxLayout, QHBoxLayout, QLineEdit, QPushButton, QLabel, QComboBox, QFormLayout, QPlainTextEdit, QListWidget, QListWidgetItem, QScrollArea, QFileDialog, QSizePolicy
from PySide6.QtCore import Qt, QTimer


class _PanelSkillsMixin:
    """Panel methods for skills and plugins."""

    def _skills_page(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(22, 20, 22, 20)
        v.setSpacing(12)
        cap = QLabel("Навыки")
        cap.setObjectName("page")
        v.addWidget(cap)
        sub = QLabel("Навык — это цепочка шагов: открыть программу/папку, сказать фразу, "
                     "поискать в интернете, поставить напоминание. Создавайте навыки здесь — "
                     "или попросите в чате: «создай навык: утром открыть погоду и напомнить "
                     "про таблетки» — Ной соберёт его сам. Запуск: «запусти навык Имя».")
        sub.setObjectName("pageSub")
        sub.setWordWrap(True)
        v.addWidget(sub)

        card = self._card()
        cv = QVBoxLayout(card)
        cv.setContentsMargins(16, 14, 16, 14)
        cv.setSpacing(8)
        cv.addWidget(self._card_title("Мои навыки"))
        self.skills_list = QListWidget()
        self.skills_list.setWordWrap(True)
        self.skills_list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        cv.addWidget(self.skills_list, 1)
        row = QHBoxLayout()
        b_run = QPushButton("▶ Запустить")
        b_run.setCursor(Qt.PointingHandCursor)
        b_run.clicked.connect(self._skill_run_clicked)
        b_del = QPushButton("Удалить")
        b_del.setObjectName("danger")
        b_del.setCursor(Qt.PointingHandCursor)
        b_del.clicked.connect(self._skill_delete)
        row.addWidget(b_run)
        row.addWidget(b_del)
        row.addStretch(1)
        cv.addLayout(row)
        v.addWidget(card, 1)

        # v0.32.4 / v0.38.1: системные навыки SKILL.md — каталогизированы по категориям,
        # предназначениям, поиску и сортировке (read-only: тело не выполняется, только показываем).
        scard = self._card()
        scv = QVBoxLayout(scard)
        scv.setContentsMargins(16, 14, 16, 14)
        scv.setSpacing(8)
        scv.addWidget(self._card_title("Системные навыки (SKILL.md) — каталог"))

        sfilt = FlowLayout(margin=0, spacing=8)
        self.skills_sys_search = QLineEdit()
        self.skills_sys_search.setPlaceholderText("Поиск по навыкам (название, тема, инструмент)…")
        self.skills_sys_search.setMinimumWidth(220)
        self.skills_sys_search.textChanged.connect(self._apply_system_skills_filter)
        self.skills_sys_cat = QComboBox()
        _no_wheel(self.skills_sys_cat)
        self.skills_sys_cat.setSizeAdjustPolicy(QComboBox.AdjustToContents)
        self.skills_sys_cat.addItem("Все категории", "")
        self.skills_sys_cat.currentIndexChanged.connect(self._apply_system_skills_filter)
        self.skills_sys_purpose = QComboBox()
        _no_wheel(self.skills_sys_purpose)
        self.skills_sys_purpose.setSizeAdjustPolicy(QComboBox.AdjustToContents)
        self.skills_sys_purpose.addItem("Все назначения", "")
        self.skills_sys_purpose.currentIndexChanged.connect(self._apply_system_skills_filter)
        self.skills_sys_sort = QComboBox()
        _no_wheel(self.skills_sys_sort)
        self.skills_sys_sort.setSizeAdjustPolicy(QComboBox.AdjustToContents)
        self.skills_sys_sort.setMinimumWidth(220)
        self.skills_sys_sort.addItem("Сортировка: по категориям", "category")
        self.skills_sys_sort.addItem("Сортировка: по названию (А–Я)", "title")
        self.skills_sys_sort.addItem("Сортировка: по назначению", "purpose")
        self.skills_sys_sort.currentIndexChanged.connect(self._apply_system_skills_filter)
        for _fw in (self.skills_sys_search, self.skills_sys_cat, self.skills_sys_purpose, self.skills_sys_sort):
            sfilt.addWidget(_fw)
        scv.addLayout(sfilt)

        self.system_skills_list = QListWidget()
        self.system_skills_list.setMinimumHeight(240)
        self.system_skills_list.setWordWrap(True)
        self.system_skills_list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.system_skills_list.setUniformItemSizes(False)
        self.system_skills_list.itemClicked.connect(lambda _it: self._show_system_skill())
        scv.addWidget(self.system_skills_list, 1)
        b_refresh = QPushButton("↻ Обновить")
        b_refresh.setObjectName("ghost")
        b_refresh.setCursor(Qt.PointingHandCursor)
        b_refresh.clicked.connect(self._load_system_skills)
        b_hotplug = QPushButton("↻ Перечитать плагины")
        b_hotplug.setObjectName("ghost")
        b_hotplug.setCursor(Qt.PointingHandCursor)
        b_hotplug.clicked.connect(self._reload_skills_hotplug)
        b_refresh.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        b_hotplug.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        b_show = QPushButton("Показать инструкции")
        b_show.setCursor(Qt.PointingHandCursor)
        b_show.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        b_show.clicked.connect(self._show_system_skill)
        srow = FlowLayout(margin=0, spacing=8)
        srow.addWidget(b_refresh)
        srow.addWidget(b_hotplug)
        srow.addWidget(b_show)
        scv.addLayout(srow)
        self.system_skills_status = QLabel("")
        self.system_skills_status.setObjectName("pageSub")
        self.system_skills_status.setWordWrap(True)
        scv.addWidget(self.system_skills_status)
        self.system_skills_body_scroll = QScrollArea()
        self.system_skills_body_scroll.setWidgetResizable(True)
        self.system_skills_body_scroll.setMaximumHeight(240)
        self.system_skills_body_scroll.setVisible(False)
        self.system_skills_body = QLabel("")
        self.system_skills_body.setObjectName("pageSub")
        self.system_skills_body.setWordWrap(True)
        self.system_skills_body.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.system_skills_body.setVisible(False)
        self.system_skills_body_scroll.setWidget(self.system_skills_body)
        scv.addWidget(self.system_skills_body_scroll)
        v.addWidget(scard)

        # Кликабельные плагины (hot-plug без перезапуска)
        pcard = self._card()
        pv = QVBoxLayout(pcard)
        pv.setContentsMargins(16, 14, 16, 14)
        pv.setSpacing(8)
        pv.addWidget(self._card_title("Плагины (hot-plug, без перезапуска)"))
        self.plugins_list = QListWidget()
        self.plugins_list.setMinimumHeight(130)
        self.plugins_list.setWordWrap(True)
        self.plugins_list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.plugins_list.itemClicked.connect(self._on_plugin_clicked)
        self.plugins_list.itemDoubleClicked.connect(lambda _it: self._plugin_toggle_clicked())
        pv.addWidget(self.plugins_list, 1)
        prow = FlowLayout(spacing=8)
        self.btn_plugin_toggle = QPushButton("Вкл / Выкл")
        self.btn_plugin_toggle.setObjectName("ghost")
        self.btn_plugin_toggle.setCursor(Qt.PointingHandCursor)
        self.btn_plugin_toggle.clicked.connect(self._plugin_toggle_clicked)
        self.btn_plugin_install = QPushButton("＋ Подключить плагин…")
        self.btn_plugin_install.setObjectName("ghost")
        self.btn_plugin_install.setCursor(Qt.PointingHandCursor)
        self.btn_plugin_install.clicked.connect(self._plugin_install_clicked)
        self.btn_plugin_uninstall = QPushButton("Удалить плагин")
        self.btn_plugin_uninstall.setObjectName("danger")
        self.btn_plugin_uninstall.setCursor(Qt.PointingHandCursor)
        self.btn_plugin_uninstall.clicked.connect(self._plugin_uninstall_clicked)
        b_plug_ref = QPushButton("↻ Обновить")
        b_plug_ref.setObjectName("ghost")
        b_plug_ref.setCursor(Qt.PointingHandCursor)
        b_plug_ref.clicked.connect(self._reload_skills_hotplug)
        for _pb in (self.btn_plugin_toggle, self.btn_plugin_install, self.btn_plugin_uninstall, b_plug_ref):
            prow.addWidget(_pb)
        pv.addLayout(prow)
        self.plugins_detail = QLabel("Нажмите на плагин в списке, чтобы увидеть его описание, навыки и переключить статус.")
        self.plugins_detail.setObjectName("pageSub")
        self.plugins_detail.setWordWrap(True)
        pv.addWidget(self.plugins_detail)
        v.addWidget(pcard)

        form = self._card()
        fv = QFormLayout(form)
        fv.setContentsMargins(16, 12, 16, 12)
        self.sk_name = QLineEdit()
        self.sk_name.setPlaceholderText("Имя навыка (например, «Утро»)")
        self.sk_steps = QPlainTextEdit()
        self.sk_steps.setPlaceholderText(
            "По одной строке на шаг:\n"
            "открыть: C:\\Games\nоткрыть: хром\nсказать: Доброе утро!\n"
            "поиск: новости сегодня\nнапомнить: выпить таблетки | 18:30")
        self.sk_steps.setFixedHeight(132)
        fv.addRow("Имя:", self.sk_name)
        fv.addRow("Шаги:", self.sk_steps)
        row2 = QHBoxLayout()
        b_add = QPushButton("Создать навык")
        b_add.setCursor(Qt.PointingHandCursor)
        b_add.clicked.connect(self._skill_add_clicked)
        row2.addWidget(b_add)
        row2.addStretch(1)
        fv.addRow(row2)
        v.addWidget(form)
        self.skills_result = QLabel("")
        self.skills_result.setObjectName("pageSub")
        self.skills_result.setWordWrap(True)
        v.addWidget(self.skills_result)
        QTimer.singleShot(0, self._load_system_skills)
        # v0.9.3: страница в прокрутке — на невысоком окне ничего не сжимается
        return self._scroll_page(w)

    def _fill_skills(self, items: list[dict]) -> None:
        self._skills_cache = items
        self.skills_list.clear()
        for s in items:
            steps = (s.get("steps") or [])[:5]
            prev = " → ".join(
                str(st.get("target") or st.get("text") or st.get("query") or "?") for st in steps)
            who = "Ной" if s.get("author") == "Ной" else "вы"
            it = QListWidgetItem(f"🧩  {s.get('name', '?')}  ({who})\n     {prev}")
            it.setData(Qt.UserRole, s.get("id"))
            self.skills_list.addItem(it)
        if not items:
            self.skills_result.setText(
                "Навыков ещё нет — создайте первый ниже или попросите Ной в чате.")
        else:
            self.skills_result.setText(
                f"Навыков: {len(items)}. Запуск из чата: «запусти навык Имя».")

    def _skill_add_clicked(self) -> None:
        name = self.sk_name.text().strip()
        steps_raw = self.sk_steps.toPlainText().strip()
        if not name or not steps_raw:
            self.skills_result.setText("Нужны имя навыка и хотя бы один шаг.")
            return
        self.bus.send({"type": "skills.add", "name": name, "steps": steps_raw,
                       "author": "вы"})
        self.sk_name.clear()
        self.sk_steps.clear()
        self.skills_result.setText(f"Навык «{name}» отправлен — он появится в списке.")

    def _skill_current(self) -> dict | None:
        it = self.skills_list.currentItem()
        if it is None:
            return None
        sid = int(it.data(Qt.UserRole) or 0)
        return next((s for s in self._skills_cache if int(s.get("id", 0)) == sid), None)

    def _skill_run_clicked(self) -> None:
        s = self._skill_current()
        if s:
            self.bus.send({"type": "skills.run", "id": s.get("id")})

    def _skill_delete(self) -> None:
        s = self._skill_current()
        if s:
            self.bus.send({"type": "skills.delete", "id": s.get("id")})

    def _reload_skills_hotplug(self) -> None:
        """Hot-plug перезагрузка навыков и плагинов через шину."""
        self.bus.send({"type": "skills.reload"})
        self._load_system_skills()

    def _fill_plugins(self, items: list[dict], total: int | None = None) -> None:
        """Заполнить список hot-plug плагинов в разделе Навыки."""
        lst = getattr(self, "plugins_list", None)
        if lst is None or not isinstance(lst.count(), int):
            self._plugins_cache = [dict(x) for x in (items or [])]
            return
        cur_name = ""
        if lst.currentItem() is not None:
            cur_name = str(lst.currentItem().data(Qt.UserRole) or "")
        lbl = getattr(self, "plugins_detail", None)
        cur_detail = lbl.text() if lbl is not None else ""
        if cur_name == "" and cur_detail.startswith("Сначала выберите плагин") and (
            [(str(p.get("path") or p.get("name") or ""), bool(p.get("enabled", True))) for p in getattr(self, "_plugins_cache", [])]
            == [(str(p.get("path") or p.get("name") or ""), bool(p.get("enabled", True))) for p in (items or [])]
        ):
            return
        self._plugins_cache = [dict(x) for x in (items or [])]
        lst.clear()
        reselect = None
        for pl in self._plugins_cache:
            name = str(pl.get("name") or "?")
            ver = str(pl.get("version") or "1.0.0")
            enabled = bool(pl.get("enabled", True))
            badge = "🟢 ВКЛ" if enabled else "⚪ ВЫКЛ"
            desc = str(pl.get("description") or "").strip()
            sks = ", ".join(str(s) for s in (pl.get("skills") or []))
            source_label = "встроенный" if pl.get("builtin") else "пользовательский"
            line = f"{badge}  {name}  (v{ver}, {source_label})"
            if desc:
                line += f"\n     {desc}"
            if sks:
                line += f"\n     Навыки: {sks}"
            it = QListWidgetItem(line)
            identity = str(pl.get("path") or name)
            it.setData(Qt.UserRole, identity)
            it.setToolTip(f"{name} v{ver} — {'включён' if enabled else 'выключен'}")
            lst.addItem(it)
            if identity == cur_name:
                reselect = it
        if reselect is not None:
            lst.setCurrentItem(reselect)
            self._on_plugin_clicked(reselect)
        elif lst.count() > 0:
            lst.setCurrentRow(0)
            self._on_plugin_clicked(lst.item(0))
        else:
            lbl = getattr(self, "plugins_detail", None)
            if lbl is not None and not lbl.text().startswith("Сначала выберите плагин"):
                lbl.setText("Пользовательских плагинов (plugin.json) пока нет — подключите папку кнопкой выше.")

    def _plugin_current(self) -> dict | None:
        lst = getattr(self, "plugins_list", None)
        if lst is None:
            return None
        it = lst.currentItem()
        if it is None:
            return None
        name = str(it.data(Qt.UserRole) or "")
        return next((p for p in getattr(self, "_plugins_cache", []) if str(p.get("path") or p.get("name") or "") == name), None)

    def _on_plugin_clicked(self, item: QListWidgetItem | None = None) -> None:
        name = str(item.data(Qt.UserRole) or "") if item is not None else ""
        pl = next((p for p in getattr(self, "_plugins_cache", []) if str(p.get("path") or p.get("name") or "") == name), None)
        if pl is None:
            pl = self._plugin_current()
        lbl = getattr(self, "plugins_detail", None)
        if pl is None or lbl is None:
            return
        st = "включён" if pl.get("enabled", True) else "отключён"
        sks = ", ".join(str(s) for s in (pl.get("skills") or [])) or "—"
        lbl.setText(f"Плагин «{pl.get('name')}» v{pl.get('version', '1.0.0')} [{st}] · "
                    f"Навыки: {sks} · {pl.get('description') or ''} ({pl.get('path') or ''})")

    def _plugin_toggle_clicked(self) -> None:
        pl = self._plugin_current()
        if not pl:
            if hasattr(self, "plugins_detail"):
                self.plugins_detail.setText("Сначала выберите плагин в списке.")
            return
        new_state = not bool(pl.get("enabled", True))
        self.bus.send({"type": "skills.toggle", "name": pl.get("name"), "enabled": new_state,
                       "source": pl.get("path")})

    def _plugin_install_clicked(self) -> None:
        d = QFileDialog.getExistingDirectory(self, "Выберите папку плагина (с plugin.json или SKILL.md)")
        if d:
            self.bus.send({"type": "skills.install", "path": d})

    def _plugin_uninstall_clicked(self) -> None:
        pl = self._plugin_current()
        if not pl:
            if hasattr(self, "plugins_detail"):
                self.plugins_detail.setText("Сначала выберите плагин для удаления.")
            return
        if pl.get("builtin"):
            self.plugins_detail.setText("Встроенный источник нельзя удалить; его можно отключить.")
            return
        self.bus.send({"type": "skills.uninstall", "name": pl.get("name"), "source": pl.get("path")})

    def _load_system_skills(self) -> None:
        """Системные навыки SKILL.md — читаем реестр напрямую и раскладываем по категориям."""
        status_lbl = getattr(self, "system_skills_status", None) or self.skills_result
        try:
            from noah.skills import SkillRegistry
            reg = SkillRegistry()
            items = reg.list_skills()
            cats = reg.categories_summary()
            purps = reg.purposes_summary()
            try:
                self._fill_plugins(reg.list_plugins(), total=len(items))
            except Exception:
                pass
        except Exception as exc:
            self.system_skills_list.clear()
            self.system_skills_body.setVisible(False)
            if hasattr(self, "system_skills_body_scroll"):
                self.system_skills_body_scroll.setVisible(False)
            status_lbl.setText(f"Системные навыки недоступны: {exc}")
            return

        self._system_skills_cache = items
        if hasattr(self, "skills_sys_cat"):
            cur_cat = str(self.skills_sys_cat.currentData() or "")
            self.skills_sys_cat.blockSignals(True)
            self.skills_sys_cat.clear()
            self.skills_sys_cat.addItem(f"Все категории ({len(items)})", "")
            for c in cats:
                if int(c.get("count") or 0) > 0:
                    self.skills_sys_cat.addItem(
                        f"{c.get('icon', '')} {c['label']} ({c['count']})".strip(),
                        c["id"],
                    )
            idx_c = self.skills_sys_cat.findData(cur_cat)
            self.skills_sys_cat.setCurrentIndex(idx_c if idx_c >= 0 else 0)
            self.skills_sys_cat.blockSignals(False)
            _fit_combo_popup(self.skills_sys_cat, min_width=190)

        if hasattr(self, "skills_sys_purpose"):
            cur_p = str(self.skills_sys_purpose.currentData() or "")
            self.skills_sys_purpose.blockSignals(True)
            self.skills_sys_purpose.clear()
            self.skills_sys_purpose.addItem("Все назначения", "")
            for p in purps:
                if int(p.get("count") or 0) > 0:
                    self.skills_sys_purpose.addItem(f"{p['label']} ({p['count']})", p["id"])
            idx_p = self.skills_sys_purpose.findData(cur_p)
            self.skills_sys_purpose.setCurrentIndex(idx_p if idx_p >= 0 else 0)
            self.skills_sys_purpose.blockSignals(False)
            _fit_combo_popup(self.skills_sys_purpose, min_width=240)

        if hasattr(self, "skills_sys_sort"):
            _fit_combo_popup(self.skills_sys_sort, min_width=210)

        self._apply_system_skills_filter()

    def _apply_system_skills_filter(self, *_args) -> None:
        status_lbl = getattr(self, "system_skills_status", None) or self.skills_result
        items = list(getattr(self, "_system_skills_cache", []) or [])
        cat = str(self.skills_sys_cat.currentData() or "") if hasattr(self, "skills_sys_cat") else ""
        purp = str(self.skills_sys_purpose.currentData() or "") if hasattr(self, "skills_sys_purpose") else ""
        q = self.skills_sys_search.text().strip().lower() if hasattr(self, "skills_sys_search") else ""
        sort_by = str(self.skills_sys_sort.currentData() or "category") if hasattr(self, "skills_sys_sort") else "category"

        filtered = []
        for s in items:
            if cat and s.get("category") != cat:
                continue
            if purp and s.get("purpose") != purp:
                continue
            if q:
                hay = " ".join(
                    str(s.get(k) or "") for k in ("name", "title", "description", "category_label", "purpose_label")
                ).lower()
                if q not in hay:
                    continue
            filtered.append(s)

        if sort_by == "title":
            filtered.sort(key=lambda s: str(s.get("title") or s.get("name") or "").lower())
        elif sort_by == "purpose":
            filtered.sort(key=lambda s: (str(s.get("purpose_label") or ""), str(s.get("title") or s.get("name") or "").lower()))
        else:
            try:
                from noah.skills import SKILL_CATEGORIES
                order = {row[0]: i for i, row in enumerate(SKILL_CATEGORIES)}
            except Exception:
                order = {}
            filtered.sort(key=lambda s: (
                order.get(str(s.get("category") or ""), 99),
                str(s.get("title") or s.get("name") or "").lower(),
            ))

        self.system_skills_list.clear()
        last_cat = None
        grouped = (sort_by == "category" and not cat and len(filtered) > 0)
        for s in filtered:
            if grouped and s.get("category") != last_cat:
                last_cat = s.get("category")
                cat_cnt = sum(1 for x in filtered if x.get("category") == last_cat)
                hdr = QListWidgetItem(
                    f"── {s.get('category_icon', '📁')} {str(s.get('category_label') or last_cat).upper()} ({cat_cnt}) ──"
                )
                hdr.setFlags(Qt.NoItemFlags)
                hdr.setData(Qt.UserRole, "")
                self.system_skills_list.addItem(hdr)
            _title = str(s.get("title") or s.get("name", "?"))
            _desc = str(s.get("description", "") or "")
            _cat_badge = f"{s.get('category_icon', '📘')} {s.get('category_label', '')}".strip()
            _purp_badge = str(s.get("purpose_label") or "")
            _meta = f"[{_cat_badge} · {_purp_badge}]" if (_cat_badge and _purp_badge) else ""
            it = QListWidgetItem(f"{s.get('category_icon', '📘')}  {_title}   {_meta}\n     {_desc}")
            it.setData(Qt.UserRole, s.get("name"))
            it.setToolTip(f"{s.get('name', '')} · {_cat_badge} · {_purp_badge}\n{_desc}")
            self.system_skills_list.addItem(it)

        if not items:
            status_lbl.setText("Системных навыков (SKILL.md) нет.")
        elif not filtered:
            status_lbl.setText("По выбранным фильтрам навыки не найдены. Сбросьте поиск или категорию.")
        else:
            status_lbl.setText(
                f"Показано системных навыков (SKILL.md): {len(filtered)} из {len(items)}. "
                "Кликните по навыку, чтобы открыть инструкции."
            )

    def _show_system_skill(self) -> None:
        it = self.system_skills_list.currentItem()
        if it is None:
            return
        name = str(it.data(Qt.UserRole) or "").strip()
        if not name:
            return
        try:
            from noah.skills import SkillRegistry
            reg = SkillRegistry()
            sk = reg.get_skill(name)
        except Exception as exc:
            self.system_skills_body.setText(f"Ошибка: {exc}")
            self.system_skills_body.setVisible(True)
            if hasattr(self, "system_skills_body_scroll"):
                self.system_skills_body_scroll.setVisible(True)
            return
        if not sk:
            self.system_skills_body.setText(f"Навык «{name}» не найден.")
            self.system_skills_body.setVisible(True)
            if hasattr(self, "system_skills_body_scroll"):
                self.system_skills_body_scroll.setVisible(True)
            return
        _title = str(sk.get("title") or sk["name"])
        _cat = str(sk.get("category_label") or "")
        _purp = str(sk.get("purpose_label") or "")
        self.system_skills_body.setText(
            f"{_title} ({sk['name']})\n"
            + (f"Категория: {_cat} · Назначение: {_purp}\n" if _cat or _purp else "")
            + f"{sk['description']}\n\n"
            + f"Инструкции:\n{sk['body']}"
        )
        self.system_skills_body.setVisible(True)
        if hasattr(self, "system_skills_body_scroll"):
            self.system_skills_body_scroll.setVisible(True)

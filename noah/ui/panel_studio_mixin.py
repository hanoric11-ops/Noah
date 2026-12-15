""" Panelstudiomixin feature mixin."""
from __future__ import annotations

from noah.ui.theme import BG2, BORDER
from noah import APP_NAME
from noah.ui.panel_helpers import FlowLayout, _no_wheel
from pathlib import Path
from PySide6.QtWidgets import QWidget, QVBoxLayout, QHBoxLayout, QLineEdit, QPushButton, QLabel, QCheckBox, QProgressBar, QComboBox, QFormLayout, QMessageBox, QPlainTextEdit, QListWidget, QListWidgetItem, QFileDialog, QSizePolicy, QSpinBox
from PySide6.QtGui import QDesktopServices
from PySide6.QtCore import Qt, QUrl
from noah.ui.panel_components import _AdaptiveScrollArea
import os
from noah import supervisor as supervisor_mod


class _PanelStudioMixin:
    """Methods composed into the desktop panel for this feature area."""

    def _reg_i18n(self, widget, key: str, kind: str = "text"):
        """Зарегистрировать виджет для живой смены языка через _apply_ui_language."""
        if not hasattr(self, "_i18n_bindings") or self._i18n_bindings is None:
            self._i18n_bindings = []
        self._i18n_bindings.append((widget, key, kind))
        return widget

    def _reg_form_row(self, fl_obj: QFormLayout, label_txt: str, field, key: str = ""):
        """Добавить строку в QFormLayout с локализуемым QLabel слева."""
        lbl = QLabel(label_txt)
        fl_obj.addRow(lbl, field)
        if key:
            self._reg_i18n(lbl, key, "text")
        return lbl

    def _browse_into(self, line_edit: QLineEdit, mode: str = "file",
                     caption: str = "Выбор пути", filt: str = "All Files (*)") -> None:
        """Открыть диалог выбора файла или папки и записать путь в QLineEdit."""
        start_dir = line_edit.text().strip() or str(Path.home())
        if mode == "dir":
            chosen = QFileDialog.getExistingDirectory(self, caption, start_dir)
        else:
            chosen, _ = QFileDialog.getOpenFileName(self, caption, start_dir, filt)
        if chosen:
            line_edit.setText(chosen)

    def _wrap_scroll_page(self, title: str, subtitle: str,
                          title_key: str = "", sub_key: str = ""):
        w = QWidget()
        outer = QVBoxLayout(w)
        outer.setContentsMargins(22, 20, 22, 20)
        outer.setSpacing(12)
        scroll = _AdaptiveScrollArea()
        content = QWidget()
        v = QVBoxLayout(content)
        v.setContentsMargins(0, 0, 8, 2)
        v.setSpacing(12)
        cap = QLabel(title)
        cap.setObjectName("page")
        cap.setWordWrap(True)
        if title_key:
            self._reg_i18n(cap, title_key, "text")
        v.addWidget(cap)
        sub = QLabel(subtitle)
        sub.setObjectName("pageSub")
        sub.setWordWrap(True)
        if sub_key:
            self._reg_i18n(sub, sub_key, "text")
        v.addWidget(sub)
        scroll.setWidget(content)
        outer.addWidget(scroll, 1)
        return w, v

    def _studio_page(self) -> QWidget:
        w, v = self._wrap_scroll_page(
            "Студия (картинки, видео, книги)",
            "Генерация изображений, видео, фильмов, текстов и многоглавых книг (.md/.docx/.pdf/.fb2) "
            "с автовыгрузкой VRAM под тяжёлые движки ComfyUI и MoneyPrinterTurbo.",
            title_key="studio.title",
            sub_key="studio.sub",
        )
        c1 = self._card()
        cv1 = QVBoxLayout(c1)
        cv1.setContentsMargins(16, 14, 16, 14)
        cv1.setSpacing(8)
        cv1.addWidget(self._card_title("Создать медиа или книгу"))
        self.studio_prompt = QLineEdit()
        self.studio_prompt.setPlaceholderText("Промпт / тема книги, фильма, текста или ролика…")
        self._reg_i18n(self.studio_prompt, "studio.prompt_ph", "placeholder")
        cv1.addWidget(self.studio_prompt)
        r1 = QHBoxLayout()
        self.studio_book_title = QLineEdit()
        self.studio_book_title.setPlaceholderText("Название книги (для экспорта книги)")
        self.studio_book_title.setMinimumWidth(180)
        self._reg_i18n(self.studio_book_title, "studio.title_ph", "placeholder")
        self.studio_chapters_lbl = QLabel("Глав:")
        self.studio_chapters_lbl.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        self._reg_i18n(self.studio_chapters_lbl, "studio.chapters_lbl", "text")
        self.studio_chapters = QSpinBox()
        self.studio_chapters.setRange(1, 20)
        self.studio_chapters.setValue(3)
        self.studio_chapters.setMinimumWidth(68)
        self.studio_chapters.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        self.studio_book_fmt = QComboBox()
        self.studio_book_fmt.addItems(["md", "docx", "pdf", "fb2"])
        self.studio_book_fmt.setSizeAdjustPolicy(QComboBox.AdjustToContents)
        self.studio_book_fmt.setMinimumWidth(82)
        self.studio_book_fmt.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        _no_wheel(self.studio_book_fmt)
        r1.addWidget(self.studio_book_title, 2)
        r1.addWidget(self.studio_chapters_lbl)
        r1.addWidget(self.studio_chapters)
        r1.addWidget(self.studio_book_fmt)
        cv1.addLayout(r1)
        r2 = FlowLayout(margin=0, spacing=8)
        self._studio_action_btns: list[QPushButton] = []
        for lbl, key, act in (
            ("🎨 Картинка", "studio.image", "image"),
            ("🎬 Видео", "studio.video", "video"),
            ("🎞 Фильм", "studio.movie", "movie"),
            ("📝 Текст", "studio.text", "text"),
            ("📚 Книга", "studio.book", "book"),
            ("↻ Галерея и движки", "", "status"),
        ):
            b = QPushButton(lbl)
            b.setObjectName("ghost")
            b.setCursor(Qt.PointingHandCursor)
            if key:
                self._reg_i18n(b, key, "text")
            b.clicked.connect(lambda _=False, a=act: self._studio_send(a))
            r2.addWidget(b)
            if act in ("image", "video", "movie", "text", "book"):
                self._studio_action_btns.append(b)
        b_comfy = QPushButton("▶ ComfyUI")
        b_comfy.setObjectName("ghost")
        b_comfy.setCursor(Qt.PointingHandCursor)
        b_comfy.clicked.connect(lambda: self._studio_send_engine("comfyui", "start"))
        r2.addWidget(b_comfy)
        b_comfy_inst = QPushButton("⬇ Установить ComfyUI")
        b_comfy_inst.setObjectName("ghost")
        b_comfy_inst.setCursor(Qt.PointingHandCursor)
        b_comfy_inst.setToolTip("Установить ComfyUI в папку движков Студии (git clone + pip)")
        b_comfy_inst.clicked.connect(lambda: self._studio_send_engine("comfyui", "install"))
        r2.addWidget(b_comfy_inst)
        b_mp = QPushButton("▶ MoneyPrinter")
        b_mp.setObjectName("ghost")
        b_mp.setCursor(Qt.PointingHandCursor)
        b_mp.clicked.connect(lambda: self._studio_send_engine("moneyprinter", "start"))
        r2.addWidget(b_mp)
        b_mp_inst = QPushButton("⬇ Установить MoneyPrinter")
        b_mp_inst.setObjectName("ghost")
        b_mp_inst.setCursor(Qt.PointingHandCursor)
        b_mp_inst.setToolTip("Установить MoneyPrinterTurbo в папку движков Студии (git clone + pip)")
        b_mp_inst.clicked.connect(lambda: self._studio_send_engine("moneyprinter", "install"))
        r2.addWidget(b_mp_inst)
        self._studio_action_btns.extend([b_comfy, b_comfy_inst, b_mp, b_mp_inst])
        cv1.addLayout(r2)
        self.studio_prog = QProgressBar()
        self.studio_prog.setRange(0, 100)
        self.studio_prog.setValue(0)
        self.studio_prog.setTextVisible(False)
        self.studio_prog.hide()
        cv1.addWidget(self.studio_prog)
        self.studio_out = QPlainTextEdit()
        self.studio_out.setReadOnly(True)
        self.studio_out.setMinimumHeight(140)
        cv1.addWidget(self.studio_out)
        gal_row = QHBoxLayout()
        gal_lbl = QLabel("Локальная галерея (двойной клик откроет файл):")
        gal_lbl.setObjectName("pageSub")
        self._reg_i18n(gal_lbl, "studio.gallery", "text")
        gal_row.addWidget(gal_lbl, 1)
        b_gal_open = QPushButton("📂 Открыть файл")
        b_gal_open.setObjectName("ghost")
        b_gal_open.setCursor(Qt.PointingHandCursor)
        self._reg_i18n(b_gal_open, "btn.open", "text")
        b_gal_open.clicked.connect(self._studio_open_selected)
        gal_row.addWidget(b_gal_open)
        cv1.addLayout(gal_row)
        self.studio_gallery_list = QListWidget()
        self.studio_gallery_list.setMinimumHeight(120)
        self.studio_gallery_list.itemDoubleClicked.connect(lambda _it: self._studio_open_selected())
        cv1.addWidget(self.studio_gallery_list)
        v.addWidget(c1)
        v.addStretch(1)
        return w

    def _studio_set_busy(self, busy: bool) -> None:
        for b in getattr(self, "_studio_action_btns", []) or []:
            try:
                b.setEnabled(not busy)
            except Exception:
                pass

    def _studio_send_engine(self, engine: str, sub: str = "start") -> None:
        self._studio_set_busy(True)
        if hasattr(self, "studio_prog"):
            self.studio_prog.setValue(10)
            self.studio_prog.show()
        if hasattr(self, "studio_out"):
            verb = "Устанавливаю" if sub == "install" else "Запускаю"
            self.studio_out.setPlainText(f"{verb} движок {engine}…")
        self.bus.send({
            "type": "studio.action",
            "action": "engine",
            "sub": sub,
            "engine": engine,
        })

    def _studio_open_selected(self) -> None:
        lst = getattr(self, "studio_gallery_list", None)
        if lst is None or lst.currentItem() is None:
            self._toast(APP_NAME, "Выберите файл в галерее Студии.", 3000)
            return
        it = lst.currentItem()
        p = str(it.data(Qt.UserRole) or "").strip()
        if not p:
            txt = it.text()
            if "(" in txt and txt.endswith(")"):
                p = txt.rsplit("(", 1)[-1][:-1].strip()
        if p and p.startswith(("http://", "https://")):
            QDesktopServices.openUrl(QUrl(p))
        elif p and Path(p).exists():
            QDesktopServices.openUrl(QUrl.fromLocalFile(p))
        elif p:
            self.bus.send({"type": "studio.action", "action": "open", "path": p})

    def _studio_send(self, action: str) -> None:
        if action in ("image", "video", "movie", "text", "book", "engine"):
            self._studio_set_busy(True)
        if hasattr(self, "studio_prog"):
            if action in ("image", "video", "movie", "text", "book", "engine"):
                self.studio_prog.setValue(8)
                self.studio_prog.show()
            else:
                self.studio_prog.hide()
        if hasattr(self, "studio_out") and action != "status":
            self.studio_out.setPlainText("Выполняю запрос в Студии…")
        ch = int(self.studio_chapters.value()) if hasattr(self, "studio_chapters") else 3
        prompt_val = self.studio_prompt.text().strip()
        self.bus.send({
            "type": "studio.action",
            "action": action,
            "prompt": prompt_val,
            "script": prompt_val,
            "title": self.studio_book_title.text().strip(),
            "chapters": ch,
            "fmt": self.studio_book_fmt.currentText(),
        })

    def _appgen_page(self) -> QWidget:
        w, v = self._wrap_scroll_page(
            "Генератор приложений (Appgen)",
            "Full-stack генерация через LLM + двухфазное код-ревью, окно прогресса, "
            "живой раннер с логами, автоисправление ошибок, темы и ветки дизайна.",
            title_key="appgen.title",
            sub_key="appgen.sub",
        )
        c = self._card()
        cv = QVBoxLayout(c)
        cv.setContentsMargins(16, 14, 16, 14)
        cv.setSpacing(8)
        cv.addWidget(self._card_title("Проект и управление"))
        r_in = FlowLayout(margin=0, spacing=8)
        self.appgen_name = QLineEdit()
        self.appgen_name.setPlaceholderText("Имя приложения (пусто — придумаю сам из описания)")
        self.appgen_name.setMinimumWidth(240)
        self._reg_i18n(self.appgen_name, "appgen.name_ph", "placeholder")
        self.appgen_kind = QComboBox()
        self.appgen_kind.addItems(["web", "fullstack", "python"])
        _no_wheel(self.appgen_kind)
        self.appgen_tpl = QComboBox()
        self.appgen_tpl.addItems(["default", "landing", "dashboard", "portfolio", "tool", "store"])
        _no_wheel(self.appgen_tpl)
        self.appgen_theme = QComboBox()
        self.appgen_theme.addItems(["ocean", "emerald", "sunset", "dark", "light"])
        _no_wheel(self.appgen_theme)
        r_in.addWidget(self.appgen_name)
        r_in.addWidget(self.appgen_kind)
        r_in.addWidget(self.appgen_tpl)
        r_in.addWidget(self.appgen_theme)
        cv.addLayout(r_in)
        self.appgen_desc = QLineEdit()
        self.appgen_desc.setPlaceholderText("ТЗ / описание: что должно делать приложение…")
        self._reg_i18n(self.appgen_desc, "appgen.prompt_ph", "placeholder")
        cv.addWidget(self.appgen_desc)
        self.appgen_design_query = QLineEdit()
        self.appgen_design_query.setPlaceholderText(
            "UI/UX Pro Max запрос (напр. fintech dark glassmorphism dashboard, необязательно)…"
        )
        cv.addWidget(self.appgen_design_query)
        self.appgen_prog = QProgressBar()
        self.appgen_prog.setRange(0, 100)
        self.appgen_prog.setValue(0)
        self.appgen_prog.setTextVisible(False)
        cv.addWidget(self.appgen_prog)
        rb = FlowLayout(margin=0, spacing=8)
        for lbl, key, act in (
            ("⚡ Создать", "appgen.generate", "generate"),
            ("▶ Запустить", "appgen.start", "start"),
            ("■ Стоп", "appgen.stop", "stop"),
            ("🎨 Применить тему", "", "style"),
            ("✨ UI/UX Дизайн", "", "ui_ux_design"),
            ("📜 Логи", "", "logs"),
            ("🛠 Исправить ошибку", "", "autofix"),
            ("🌿 Сохранить ветку", "", "branch"),
            ("↻ Список", "appgen.list", "list"),
        ):
            b = QPushButton(lbl)
            b.setObjectName("ghost")
            b.setCursor(Qt.PointingHandCursor)
            if key:
                self._reg_i18n(b, key, "text")
            b.clicked.connect(lambda _=False, a=act: self._appgen_send(a))
            rb.addWidget(b)
        self.appgen_open_url_btn = QPushButton("🌐 Открыть в браузере")
        self.appgen_open_url_btn.setObjectName("ghost")
        self.appgen_open_url_btn.setCursor(Qt.PointingHandCursor)
        self.appgen_open_url_btn.setEnabled(False)
        self.appgen_open_url_btn.clicked.connect(self._appgen_open_url)
        rb.addWidget(self.appgen_open_url_btn)
        b_app_dir = QPushButton("📂 Папка")
        b_app_dir.setObjectName("ghost")
        b_app_dir.setCursor(Qt.PointingHandCursor)
        b_app_dir.setToolTip("Открыть папку с созданными приложениями")
        b_app_dir.clicked.connect(self._appgen_open_folder)
        rb.addWidget(b_app_dir)
        cv.addLayout(rb)
        apps_hdr = QLabel("Созданные приложения (клик — выбрать, двойной клик — запустить):")
        apps_hdr.setObjectName("pageSub")
        cv.addWidget(apps_hdr)
        self.appgen_apps_list = QListWidget()
        self.appgen_apps_list.setMinimumHeight(92)
        self.appgen_apps_list.setMaximumHeight(130)
        self.appgen_apps_list.setStyleSheet(
            f"QListWidget {{ background: {BG2}; border: 1px solid {BORDER}; border-radius: 10px; padding: 4px; }}"
        )
        self.appgen_apps_list.itemClicked.connect(self._appgen_select_item)
        self.appgen_apps_list.itemDoubleClicked.connect(
            lambda it: (self._appgen_select_item(it), self._appgen_send("start"))
        )
        cv.addWidget(self.appgen_apps_list)
        self.appgen_out = QPlainTextEdit()
        self.appgen_out.setReadOnly(True)
        self.appgen_out.setMinimumHeight(180)
        cv.addWidget(self.appgen_out)
        v.addWidget(c)
        v.addStretch(1)
        return w

    def _appgen_select_item(self, it) -> None:
        if it is None:
            return
        slug = str(it.data(Qt.UserRole) or it.text().split(" ", 1)[0]).strip()
        self.appgen_name.setText(slug)
        self._appgen_last_url = ""
        try:
            from noah.actions.appgen import _path
            app_dir = _path(slug)
            self._appgen_last_dir = app_dir
            idx = os.path.join(app_dir, "index.html")
            if os.path.isfile(idx):
                self._appgen_last_entry = idx
                if hasattr(self, "appgen_open_url_btn"):
                    self.appgen_open_url_btn.setEnabled(True)
            else:
                self._appgen_last_entry = ""
                if hasattr(self, "appgen_open_url_btn"):
                    self.appgen_open_url_btn.setEnabled(False)
        except Exception:
            pass

    def _appgen_open_url(self) -> None:
        url = str(getattr(self, "_appgen_last_url", "") or "").strip()
        if url:
            QDesktopServices.openUrl(QUrl(url))
            return
        entry = str(getattr(self, "_appgen_last_entry", "") or "").strip()
        if entry and Path(entry).is_file():
            QDesktopServices.openUrl(QUrl.fromLocalFile(entry))
            return
        slug = self.appgen_name.text().strip()
        if slug:
            try:
                from noah.actions.appgen import _path
                idx = os.path.join(_path(slug), "index.html")
                if os.path.isfile(idx):
                    QDesktopServices.openUrl(QUrl.fromLocalFile(idx))
                    return
            except Exception:
                pass
        self._toast(APP_NAME, "Сначала создайте или запустите приложение.", 3000)

    def _appgen_open_folder(self) -> None:
        try:
            from noah.actions.appgen import _apps_dir, _path
            slug = self.appgen_name.text().strip()
            target = _path(slug) if (slug and os.path.isdir(_path(slug))) else _apps_dir()
            QDesktopServices.openUrl(QUrl.fromLocalFile(target))
        except Exception as exc:
            self._toast(APP_NAME, f"Не удалось открыть папку: {exc}", 3000)

    def _appgen_send(self, action: str) -> None:
        slug = self.appgen_name.text().strip()
        if action in ("start", "stop", "logs", "autofix", "style", "branch", "files") and not slug:
            if hasattr(self, "appgen_out"):
                self.appgen_out.setPlainText("Сначала выберите приложение из списка или введите его имя.")
            return
        if hasattr(self, "appgen_prog") and action == "generate":
            self.appgen_prog.setValue(5)
        if hasattr(self, "appgen_out") and action not in ("list", "logs"):
            self.appgen_out.setPlainText("Выполняю операцию…")
        msg = {
            "type": "appgen.action",
            "action": action,
            "name": slug,
            "slug": slug,
            "description": self.appgen_desc.text().strip(),
            "design_query": (
                self.appgen_design_query.text().strip()
                if hasattr(self, "appgen_design_query") else ""
            ),
            "kind": self.appgen_kind.currentText(),
            "template": self.appgen_tpl.currentText(),
            "theme": self.appgen_theme.currentText() if hasattr(self, "appgen_theme") else "ocean",
        }
        if action == "branch":
            msg["sub"] = "save"
            msg["branch"] = "variant-1"
        self.bus.send(msg)

    def _archmap_page(self) -> QWidget:
        w, v = self._wrap_scroll_page(
            "Карта архитектуры (Archmap)",
            "Построение графа зависимостей проекта или текстового описания в SVG, PNG "
            "и интерактивный оффлайновый HTML-просмотрщик с zoom/pan и инспектором.",
            title_key="archmap.title",
            sub_key="archmap.sub",
        )
        c = self._card()
        cv = QVBoxLayout(c)
        cv.setContentsMargins(16, 14, 16, 14)
        cv.setSpacing(8)
        repo_row = QHBoxLayout()
        self.archmap_repo = QLineEdit()
        self.archmap_repo.setPlaceholderText("Путь к локальной папке или GitHub URL (пусто — пакет Ноя)")
        self._reg_i18n(self.archmap_repo, "archmap.root_ph", "placeholder")
        b_repo_browse = QPushButton("📁 Обзор…")
        b_repo_browse.setObjectName("ghost")
        b_repo_browse.setCursor(Qt.PointingHandCursor)
        self._reg_i18n(b_repo_browse, "btn.browse", "text")
        b_repo_browse.clicked.connect(
            lambda: self._browse_into(self.archmap_repo, mode="dir", caption="Выберите папку проекта")
        )
        repo_row.addWidget(self.archmap_repo, 1)
        repo_row.addWidget(b_repo_browse)
        cv.addLayout(repo_row)
        self.archmap_desc = QLineEdit()
        self.archmap_desc.setPlaceholderText("Или описание: Gateway -> Auth -> Postgres; Worker -> Redis")
        cv.addWidget(self.archmap_desc)
        r = FlowLayout(margin=0, spacing=8)
        b_gen = QPushButton("🗺 Построить (SVG + HTML)")
        b_gen.setObjectName("ghost")
        b_gen.setCursor(Qt.PointingHandCursor)
        self._reg_i18n(b_gen, "archmap.build", "text")
        b_gen.clicked.connect(self._archmap_build_clicked)
        b_svg = QPushButton("🖼 Открыть SVG")
        b_svg.setObjectName("ghost")
        b_svg.setCursor(Qt.PointingHandCursor)
        self._reg_i18n(b_svg, "archmap.svg", "text")
        b_svg.clicked.connect(self._open_archmap_svg)
        b_open = QPushButton("🌐 Открыть HTML-карту")
        b_open.setObjectName("ghost")
        b_open.setCursor(Qt.PointingHandCursor)
        self._reg_i18n(b_open, "archmap.html", "text")
        b_open.clicked.connect(self._open_archmap_html)
        r.addWidget(b_gen)
        r.addWidget(b_svg)
        r.addWidget(b_open)
        cv.addLayout(r)
        self._archmap_html_path = ""
        self._archmap_svg_path = ""
        self.archmap_out = QPlainTextEdit()
        self.archmap_out.setReadOnly(True)
        self.archmap_out.setMinimumHeight(180)
        cv.addWidget(self.archmap_out)
        v.addWidget(c)
        v.addStretch(1)
        return w

    def _archmap_build_clicked(self) -> None:
        if hasattr(self, "archmap_out"):
            self.archmap_out.setPlainText("Строю карту архитектуры…")
        self.bus.send({
            "type": "archmap.action",
            "action": "generate",
            "fmt": "svg",
            "repo_path": self.archmap_repo.text().strip(),
            "description": self.archmap_desc.text().strip(),
        })

    def _open_archmap_html(self) -> None:
        p = str(getattr(self, "_archmap_html_path", "") or "")
        if p and Path(p).is_file():
            QDesktopServices.openUrl(QUrl.fromLocalFile(p))
        else:
            self._toast(APP_NAME, "Сначала постройте карту архитектуры.", 4000)

    def _open_archmap_svg(self) -> None:
        p = str(getattr(self, "_archmap_svg_path", "") or "")
        if p and Path(p).is_file():
            QDesktopServices.openUrl(QUrl.fromLocalFile(p))
        else:
            self._toast(APP_NAME, "Сначала постройте карту архитектуры (SVG).", 4000)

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

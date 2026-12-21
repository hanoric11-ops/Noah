""" Panelstudiomixin feature mixin."""
from __future__ import annotations

from noah.ui.theme import BG2, BORDER
from noah import APP_NAME
from noah.ui.panel_helpers import FlowLayout, _no_wheel
from pathlib import Path
from PySide6.QtWidgets import QWidget, QVBoxLayout, QHBoxLayout, QLineEdit, QPushButton, QLabel, QCheckBox, QProgressBar, QComboBox, QFormLayout, QMessageBox, QPlainTextEdit, QListWidget, QListWidgetItem, QFileDialog, QInputDialog, QSizePolicy, QSpinBox
from PySide6.QtGui import QDesktopServices
from PySide6.QtCore import Qt, QUrl
from noah.ui.panel_components import _AdaptiveScrollArea
import os
from noah import supervisor as supervisor_mod


from noah.ui.panel_studio_security_mixin import _PanelStudioSecurityMixin


class _PanelStudioMixin(_PanelStudioSecurityMixin):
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
        b_collect = QPushButton("Получить по ID")
        b_collect.setObjectName("ghost")
        b_collect.clicked.connect(self._studio_collect_result)
        gal_row.addWidget(b_collect)
        cv1.addLayout(gal_row)
        self.studio_gallery_list = QListWidget()
        self.studio_gallery_list.setMinimumHeight(120)
        self.studio_gallery_list.itemDoubleClicked.connect(lambda _it: self._studio_open_selected())
        cv1.addWidget(self.studio_gallery_list)
        v.addWidget(c1)
        v.addStretch(1)
        return w

    def _studio_collect_result(self) -> None:
        prompt_id, accepted = QInputDialog.getText(self, "Результат ComfyUI", "ID ранее запущенного задания:")
        if accepted and prompt_id.strip():
            self.bus.send({"type": "studio.action", "action": "collect", "prompt_id": prompt_id.strip()})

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
            ("Сравнить с ревизией", "", "revision_diff"),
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
        if self.appgen_name.text().strip():
            self._appgen_send("preview")
            return
        self._toast(APP_NAME, "Сначала выберите приложение для локального превью.", 3000)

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
        if action in ("start", "stop", "logs", "autofix", "style", "branch", "files", "revision_diff", "preview") and not slug:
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

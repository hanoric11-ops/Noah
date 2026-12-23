""" Panelprofilecontrolsmixin feature mixin."""
from __future__ import annotations

from noah import APP_NAME, __version__
from noah.ui.panel_helpers import greet_word, _qicon
from PySide6.QtWidgets import QWidget, QVBoxLayout, QHBoxLayout, QLineEdit, QPushButton, QLabel, QMessageBox, QMenu, QStackedWidget, QInputDialog, QDialog
from PySide6.QtCore import Qt, QPoint
from noah.personal import WIZARD_STEPS
from noah import backup as backupmod
from noah import i18n as i18nmod
import re


class _PanelProfileControlsMixin:
    """Panel methods for profilecontrols controls."""

    def _quick_chat(self, text: str) -> None:
        """Отправить фразу в диалог от имени пользователя (кнопки Настроек)."""
        self._switch_page(self.PAGE_CHAT)
        self.input.setText(text)
        self._send()

    def _backup_now(self) -> None:
        """«Создать бэкап сейчас» — снапшот конфига и баз в backups/."""
        try:
            root = backupmod.resolve_backup_root()
            z = backupmod.create_backup(root, tag="manual",
                                        version=__version__)
            backupmod.rotate(root)
            self._toast(APP_NAME, f"Бэкап создан: {z.name}", 6000)
            self.cmb_backup.blockSignals(True)
            self.cmb_backup.clear()
            self.cmb_backup.addItems([b["name"] for b in
                                      backupmod.list_backups(root)[:10]])
            self.cmb_backup.blockSignals(False)
        except Exception as e:
            QMessageBox(self).critical(self, APP_NAME, f"Бэкап не удался: {e}")

    def _backup_restore(self) -> None:
        """«Восстановить» — помечаем бэкап; разложится при следующем запуске."""
        name = self.cmb_backup.currentText()
        if not name:
            self._toast(APP_NAME, "Бэкапов пока нет — создайте хотя бы один.", 5000)
            return
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Warning)
        box.setWindowTitle(APP_NAME)
        box.setText(f"Восстановить бэкап «{name}»?\n\nТекущие config.json и базы "
                    "будут заменены файлами из бэкапа при СЛЕДУЮЩЕМ запуске Ной "
                    "(до открытия баз — даже сломанная база не помешает). "
                    "Сейчас Ной можно закрыть кнопкой «Выйти и восстановить».")
        box.setStandardButtons(QMessageBox.Yes | QMessageBox.No)
        if box.exec() != QMessageBox.Yes:
            return
        root = backupmod.resolve_backup_root()
        if not backupmod.request_restore(root, name):
            QMessageBox(self).critical(self, APP_NAME,
                                       "Бэкап не найден в папке backups/.")
            return
        self._toast(APP_NAME, "Пометка поставлена. Восстановление — при "
                              "следующем запуске Ной.", 7000)

    def _speak_state(self, listening: bool) -> None:
        btn = getattr(self, "_side_speak", None)
        code = getattr(self, "_ui_lang", "ru")
        if btn is not None:
            if listening:
                _ic_st = _qicon("stop")
                if _ic_st is not None:
                    btn.setIcon(_ic_st)
                btn.setText(i18nmod.tr("btn.stop", code))
                btn.setToolTip("Слушаю… скажите фразу — она уйдёт в диалог. "
                               "Повторное нажатие — стоп.")
            else:
                _ic_mc = _qicon("mic")
                if _ic_mc is not None:
                    btn.setIcon(_ic_mc)
                btn.setText(i18nmod.tr("btn.speak", code))
                btn.setToolTip("Нажмите и скажите фразу — уйдёт в диалог. "
                               "«Закрой это напоминание» тоже работает.")
        if listening:
            self._switch_page(self.PAGE_CHAT)
            self.input.setFocus()
        else:
            self.input.setPlaceholderText(i18nmod.tr("chat.placeholder", code))

    def _profile_menu(self) -> None:
        """Меню кнопки «Профиль»: список известных + «Новый профиль…»."""
        menu = QMenu(self)
        self._populate_profile_menu(menu)
        menu.exec(self.profile_btn.mapToGlobal(
            QPoint(0, -menu.sizeHint().height() - 6)))

    def _populate_profile_menu(self, menu: QMenu) -> None:
        for name in self._profiles_known[:8]:
            act = menu.addAction(("●  " if name == self._profile_v else "○  ") + name)
            act.triggered.connect(
                lambda _=False, n=name: self.bus.send({"type": "profile.switch", "name": n}))
        menu.addSeparator()
        menu.addAction("＋ Новый профиль…").triggered.connect(self._profile_create)

    def _profile_create(self) -> None:
        name, ok = QInputDialog.getText(
            self, "Новый профиль",
            "Имя человека (например, Аня):\n\nУ профиля будут свои диалоги, память "
            "и напоминания. Переключаться можно и фразой в диалоге: «я Аня».")
        if ok and name.strip():
            self.bus.send({"type": "profile.switch", "name": name.strip()[:40]})

    def _set_profile(self, name, known=None, user_name="") -> None:
        """Обновляет кнопки/чипы после смены профиля (или при старте)."""
        old_profile = self._profile_v
        if name:
            self._profile_v = str(name)
        if old_profile != self._profile_v and hasattr(self, "search_agents_out"):
            self.search_agents_out.clear()
        if old_profile != self._profile_v and hasattr(self, "_aurora_pinned_pages"):
            self._aurora_pin_editor.menu().close()
            self._aurora_recent_pages.clear()
            self._refresh_recent_aurora_tools()
            self._restore_aurora_pins()
        if known:
            self._profiles_known = [str(k) for k in known]
        # панель хранит свой cfg — синхронизируем активный профиль для сохранений
        prof = self.cfg.setdefault("profiles", {})
        prof["active"] = self._profile_v
        prof.setdefault("data", {}).setdefault(self._profile_v, {})
        if user_name:
            prof["data"][self._profile_v]["user_name"] = str(user_name)
        if getattr(self, "_sidebar_collapsed", False):
            self.profile_btn.setToolTip(f"Профиль: {self._profile_v}")
        else:
            self.profile_btn.setText(f"Профиль: {self._profile_v}")
        if getattr(self, "clear_btn", None) is not None:
            self.clear_btn.setText(f"Стереть диалоги профиля «{self._profile_v}»")
            self.clear_btn.adjustSize()
        nm = str(user_name or prof["data"][self._profile_v].get("user_name") or "")
        if not nm and self._profile_v != "default":
            nm = self._profile_v
        self.hero_title.setText(f"{greet_word()}{', ' + nm if nm else ''}")
        self._update_know_chips()

    def _maybe_ask_profile(self, msg: dict) -> None:
        """«Кто за компьютером?» при запуске — если включено в Настройках."""
        if self._profile_asked:
            return
        if not bool(self.cfg.get("profiles", {}).get("ask_on_start", False)):
            return
        known = [str(k) for k in (msg.get("profiles_known") or self._profiles_known) if str(k)]
        if not known:
            return
        self._profile_asked = True
        box = QMessageBox(self)
        box.setWindowTitle("Кто за компьютером?")
        box.setIcon(QMessageBox.Question)
        box.setText("Кто сейчас за компьютером?")
        box.setInformativeText("У каждого профиля свои диалоги, память и напоминания.")
        buttons = []
        for name in known[:6]:
            b = box.addButton(name, QMessageBox.ActionRole)
            buttons.append((name, b))
        other = box.addButton("Другой…", QMessageBox.ActionRole)
        box.addButton("Пропустить", QMessageBox.ActionRole)
        box.exec()
        clicked = box.clickedButton()
        if clicked is other:
            self._profile_create()
            return
        for name, b in buttons:
            if b is clicked:
                self.bus.send({"type": "profile.switch", "name": name})
                return

    def _maybe_offer_wizard(self) -> None:
        """Анкета при первом запуске профиля: последовательные вопросы."""
        if self._wizard_shown:
            return
        if not bool(self.cfg.get("profiles", {}).get("wizard_on_start", True)):
            return
        data = (self.cfg.get("profiles", {}).get("data", {}) or {}).get(self._profile_v, {}) or {}
        if data.get("wizard_done"):
            return
        # не показываем, если профиль уже наполнен (имя и предпочтения есть)
        if data.get("user_name") and self._prefs_cache:
            return
        self._run_wizard()

    def _run_wizard(self, force: bool = False) -> None:
        """Знакомство v0.9.1: ТРИ окна вместо четырнадцати и без дублей.

        Хозяин: «знакомство уж слишком большее, питомцы, еда, прочее можно
        убрать… остальные окна можно скомпоновать в 2-3 окна». Теперь:
        1) имя + город, 2) вкусы (кино/игры/музыка), 3) дело (работа/интересы).
        Дубли лечились здесь же: раньше имя и город спрашивались дважды,
        потому что в списке категорий они тоже сидели.
        """
        self._wizard_shown = True
        wiz = QDialog(self)
        wiz.setWindowTitle("Давайте познакомимся")
        wiz.setModal(True)
        wiz.setMinimumSize(560, 420)
        stack = QStackedWidget(wiz)
        v0 = QVBoxLayout(wiz)
        v0.setContentsMargins(0, 0, 0, 0)
        v0.addWidget(stack)

        fields: list[tuple[str, QLineEdit]] = []

        def _page(title: str, sub: str, tri: list[tuple[str, str, str]]) -> QWidget:
            pg = QWidget()
            pv = QVBoxLayout(pg)
            pv.setContentsMargins(28, 22, 28, 18)
            pv.setSpacing(8)
            big = QLabel(title)
            big.setObjectName("page")
            big.setWordWrap(True)
            pv.addWidget(big)
            s = QLabel(sub)
            s.setObjectName("pageSub")
            s.setWordWrap(True)
            pv.addWidget(s)
            for key, ftitle, ph in tri:
                lab = QLabel(ftitle)
                lab.setObjectName("navGroup")
                pv.addSpacing(4)
                pv.addWidget(lab)
                ed = QLineEdit()
                ed.setPlaceholderText(ph)
                ed.setMinimumHeight(36)
                pv.addWidget(ed)
                fields.append((key, ed))
            pv.addStretch(1)
            return pg

        for title, sub, tri in WIZARD_STEPS:
            stack.addWidget(_page(title, sub, tri))

        nav = QHBoxLayout()
        nav.setContentsMargins(28, 0, 28, 16)
        self._wiz_result = QLabel("")
        self._wiz_result.setObjectName("pageSub")
        nav.addWidget(self._wiz_result, 1)
        dots = QLabel("")
        dots.setObjectName("pageSub")
        nav.addWidget(dots)
        nav.addSpacing(12)
        b_skip = QPushButton("Пропустить всё")
        b_skip.setObjectName("ghost")
        b_skip.setCursor(Qt.PointingHandCursor)
        nav.addWidget(b_skip)
        b_back = QPushButton("← Назад")
        b_back.setObjectName("ghost")
        b_back.setCursor(Qt.PointingHandCursor)
        nav.addWidget(b_back)
        b_next = QPushButton("Далее  →")
        b_next.setCursor(Qt.PointingHandCursor)
        nav.addWidget(b_next)
        v0.addLayout(nav)

        def _show(i: int) -> None:
            stack.setCurrentIndex(max(0, min(i, stack.count() - 1)))
            cur = stack.currentIndex()
            b_back.setEnabled(cur > 0)
            last = cur == stack.count() - 1
            b_next.setText("Завершить ✨" if last else "Далее  →")
            dots.setText("·  ".join("●" if k == cur else "○"
                                    for k in range(stack.count())))

        def _next() -> None:
            # значения остаются в полях страниц — считаем всё в конце (_finish)
            if stack.currentIndex() == stack.count() - 1:
                _finish(False)
            else:
                _show(stack.currentIndex() + 1)

        def _finish(skipped: bool) -> None:
            prefs: dict[str, list[str]] = {}
            name_val = ""
            city_val = ""
            for key, ed in fields:
                val = ed.text().strip()
                if not val:
                    continue
                if key == "имя":
                    name_val = val
                elif key == "город":
                    city_val = val
                else:
                    prefs[key] = [p.strip() for p in re.split(r"[,;]", val) if p.strip()]
            if name_val or city_val or prefs:
                self.bus.send({"type": "wizard.save", "name": name_val,
                               "city": city_val, "prefs": prefs})
                self._wiz_result.setText("Сохраняю…")
                wiz.accept()
            else:
                if skipped:
                    self.bus.send({"type": "wizard.save", "name": "", "city": "",
                                   "prefs": {}})
                    wiz.accept()
                else:
                    wiz.reject()

        b_next.clicked.connect(_next)
        b_back.clicked.connect(lambda: _show(stack.currentIndex() - 1))
        b_skip.clicked.connect(lambda: _finish(True))
        _show(0)
        wiz.exec()

"""Panel mixin for accounts screens and workflows."""
from __future__ import annotations

from html import escape
from uuid import uuid4

from noah.ui.contact_search import filter_contacts
from noah.ui.panel_helpers import (
    _EDGE_M, _edge_flags, _ht_code, greet_word, make_tray_icon, sphere_pixmap,
    FlowLayout, _qicon, _WheelGuard, _fit_combo_popup, _no_wheel,
    _LazyRequests, requests, STATE_LABELS, RISK_LABELS,
)

from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QBoxLayout, QGridLayout,
    QTextBrowser, QLineEdit, QPushButton, QLabel, QCheckBox, QProgressBar,
    QComboBox, QCompleter, QFormLayout, QMessageBox, QPlainTextEdit, QGroupBox,
    QSystemTrayIcon, QMenu, QStackedWidget, QFrame, QListWidget,
    QListWidgetItem, QScrollArea, QSizeGrip, QInputDialog, QDialog,
    QFileDialog, QTreeView, QFileSystemModel, QSplitter, QHeaderView, QLayout,
    QSizePolicy, QSlider, QSpinBox, QTabWidget,
)

from PySide6.QtCore import (Qt, Signal, QObject, QTimer, QPoint, QEvent, QUrl,
                            QDir, QRect, QPointF, QRectF, QSize, QStandardPaths)

class _PanelAccountsMixin:
    """Feature-specific panel handlers; state remains owned by Panel."""

    def _users_page(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(22, 20, 22, 20)
        v.setSpacing(12)
        cap = QLabel("Пользователи")
        cap.setObjectName("page")
        v.addWidget(cap)
        sub = QLabel("Кто бывает за этим компьютером. У каждого профиля — свои диалоги, "
                     "память, предпочтения, контакты, навыки и напоминания. Создавайте, "
                     "редактируйте и удаляйте профили здесь; быстро переключиться — кнопка "
                     "«Профиль» внизу меню или фразой «я Имя» в диалоге.")
        sub.setObjectName("pageSub")
        sub.setWordWrap(True)
        v.addWidget(sub)

        card = self._card()
        cv = QVBoxLayout(card)
        cv.setContentsMargins(16, 14, 16, 14)
        cv.setSpacing(8)
        cv.addWidget(self._card_title("Профили на этом ПК"))
        self.users_list = QListWidget()
        self.users_list.setWordWrap(True)
        self.users_list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.users_list.setTextElideMode(Qt.ElideNone)
        self.users_list.itemDoubleClicked.connect(lambda _it: self._user_edit())
        cv.addWidget(self.users_list, 1)
        # v0.9.3: ряд кнопок переносится (FlowLayout) — на узком окне
        # кнопки уходят на вторую строку вместо обрезания
        row = FlowLayout(spacing=8)
        b_new = QPushButton("Создать")
        _nu_ic = _qicon("plus")
        if _nu_ic is not None:
            b_new.setIcon(_nu_ic)
            b_new.setIconSize(QSize(14, 14))
        b_new.setCursor(Qt.PointingHandCursor)
        b_new.clicked.connect(self._profile_create)
        b_edit = QPushButton("Редактировать")
        b_edit.setObjectName("ghost")
        b_edit.setCursor(Qt.PointingHandCursor)
        b_edit.clicked.connect(self._user_edit)
        b_switch = QPushButton("Сделать активным")
        b_switch.setObjectName("ghost")
        b_switch.setCursor(Qt.PointingHandCursor)
        b_switch.clicked.connect(self._user_switch)
        b_del = QPushButton("Удалить")
        b_del.setObjectName("danger")
        b_del.setCursor(Qt.PointingHandCursor)
        b_del.clicked.connect(self._user_delete)
        for b in (b_new, b_edit, b_switch, b_del):
            row.addWidget(b)
        cv.addLayout(row)
        v.addWidget(card, 1)

        urow = QHBoxLayout()
        self.users_result = QLabel("Дважды щёлкните по профилю, чтобы отредактировать.")
        self.users_result.setObjectName("pageSub")
        self.users_result.setWordWrap(True)
        urow.addWidget(self.users_result, 1)
        b_wiz = QPushButton("Анкета знакомства")
        b_wiz.setObjectName("ghost")
        b_wiz.setToolTip("Пройти анкету заново для активного профиля — Ной уточнит имя, город и вкусы")
        b_wiz.setCursor(Qt.PointingHandCursor)
        b_wiz.clicked.connect(lambda: self._run_wizard(force=True))
        urow.addWidget(b_wiz)
        v.addLayout(urow)
        # v0.9.3: страница в прокрутке — на невысоком окне ничего не сжимается
        return self._scroll_page(w)

    def _refresh_users(self) -> None:
        lst = self.users_list
        lst.clear()
        _uic = _qicon("users")
        for name in self._profiles_known:
            d = (self.cfg.get("profiles", {}).get("data", {}) or {}).get(name, {}) or {}
            nm = str(d.get("user_name") or "")
            mark = "● " if name == self._profile_v else "○ "
            title = f"{mark}{name}" + (f"  —  {nm}" if nm and nm != name else "")
            item = QListWidgetItem(title if _uic is not None else f"● {title}")
            if _uic is not None:
                item.setIcon(_uic)
            item.setData(Qt.UserRole, name)
            if name == self._profile_v:
                item.setToolTip("Активный профиль — сейчас работает он")
            lst.addItem(item)
        self.users_result.setText(
            f"Активен профиль «{self._profile_v}». Всего профилей: {len(self._profiles_known)}.")

    def _current_user(self) -> str:
        it = self.users_list.currentItem()
        return str(it.data(Qt.UserRole)) if it else self._profile_v

    def _user_edit(self) -> None:
        name = self._current_user()
        d = (self.cfg.get("profiles", {}).get("data", {}) or {}).get(name, {}) or {}
        dlg = QDialog(self)
        dlg.setWindowTitle(f"Профиль «{name}»")
        form = QFormLayout(dlg)
        ed_name = QLineEdit(name)
        ed_user = QLineEdit(str(d.get("user_name") or ""))
        ed_user.setPlaceholderText("Как зовут человека (для обращений)")
        ed_city = QLineEdit(str(d.get("user_city") or ""))
        ed_city.setPlaceholderText("Город (для погоды)")
        form.addRow("Имя профиля:", ed_name)
        form.addRow("Имя человека:", ed_user)
        form.addRow("Город:", ed_city)
        row = QHBoxLayout()
        ok = QPushButton("Сохранить")
        ok.setCursor(Qt.PointingHandCursor)
        cancel = QPushButton("Отмена")
        cancel.setObjectName("ghost")
        cancel.setCursor(Qt.PointingHandCursor)
        cancel.clicked.connect(dlg.reject)
        ok.clicked.connect(dlg.accept)
        row.addWidget(ok)
        row.addWidget(cancel)
        form.addRow(row)
        if dlg.exec() != QDialog.Accepted:
            return
        new_name = ed_name.text().strip()[:40]
        if not new_name:
            self.users_result.setText("Имя профиля не может быть пустым.")
            return
        self.bus.send({"type": "profiles.edit", "old": name, "new": new_name,
                       "user_name": ed_user.text().strip(), "user_city": ed_city.text().strip()})

    def _user_switch(self) -> None:
        name = self._current_user()
        if name == self._profile_v:
            self.users_result.setText(f"Профиль «{name}» уже активен.")
            return
        self.bus.send({"type": "profile.switch", "name": name})

    def _user_delete(self) -> None:
        name = self._current_user()
        box = QMessageBox(self)
        box.setWindowTitle("Удалить профиль")
        box.setIcon(QMessageBox.Warning)
        box.setText(f"Удалить профиль «{name}»?")
        box.setInformativeText(
            "Будут удалены ЕГО диалоги, напоминания, предпочтения, контакты, навыки и "
            "проекты. Диалоги и данные других профилей останутся на месте. Это необратимо.")
        yes = box.addButton("Удалить", QMessageBox.YesRole)
        box.addButton("Отмена", QMessageBox.NoRole)
        box.exec()
        if box.clickedButton() is yes:
            self.bus.send({"type": "profiles.delete", "name": name})

    def _contacts_page(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(22, 20, 22, 14)
        v.setSpacing(12)
        cap = QLabel("Контакты")
        cap.setObjectName("page")
        v.addWidget(cap)
        sub = QLabel("Личная книга контактов профиля. Выгрузка в vCard (.vcf) — формат, "
                     "который понимают Android, iPhone и Outlook: перешлите файл на телефон "
                     "(мессенджером, кабелем, облаком) и откройте его там — контакты добавятся "
                     "в телефонную книгу. Файл с телефона можно так же вернуть сюда.")
        sub.setObjectName("pageSub")
        sub.setWordWrap(True)
        v.addWidget(sub)

        card = self._card()
        cv = QVBoxLayout(card)
        cv.setContentsMargins(16, 14, 16, 14)
        cv.setSpacing(8)
        cv.addWidget(self._card_title("Телефонная книга"))
        self._contacts_cache = []
        self._editing_contact_id = None
        self._contact_pending = None
        self._contact_deadline = QTimer(w)
        self._contact_deadline.setSingleShot(True)
        self._contact_deadline.timeout.connect(self._contact_timeout)
        controls = FlowLayout(spacing=8)
        self._contact_query = QLineEdit()
        self._contact_query.setPlaceholderText("Имя, телефон, почта или заметка")
        self._contact_query.setAccessibleName(self._contact_query.placeholderText())
        self._contact_query.setClearButtonEnabled(True)
        controls.addWidget(self._contact_query)
        self._contact_order = QComboBox()
        self._contact_order.setAccessibleName("Сортировка контактов")
        self._contact_order.addItems(["По имени", "Сначала новые"])
        controls.addWidget(self._contact_order)
        cv.addLayout(controls)
        self._contact_count = QLabel("Контактов пока нет")
        self._contact_count.setObjectName("pageSub")
        self._contact_count.setWordWrap(True)
        cv.addWidget(self._contact_count)
        self.contacts_list = QListWidget()
        self.contacts_list.setWordWrap(True)
        self.contacts_list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.contacts_list.setTextElideMode(Qt.ElideNone)
        self.contacts_list.itemActivated.connect(lambda _it: self._contact_edit())
        self.contacts_list.setMinimumHeight(115)
        self.contacts_list.setMaximumHeight(190)
        cv.addWidget(self.contacts_list, 1)
        v.addWidget(card, 1)

        form = self._card()
        fv = QFormLayout(form)
        fv.setContentsMargins(16, 12, 16, 12)
        self._contact_form = form
        self._contact_mode = QLabel("Новый контакт")
        self._contact_mode.setObjectName("groupTitle")
        self._contact_mode.setWordWrap(True)
        self._contact_mode.setTextFormat(Qt.PlainText)
        fv.addRow(self._contact_mode)
        self.ct_name = QLineEdit()
        self.ct_name.setPlaceholderText("Имя (например, Ирина)")
        self.ct_phone = QLineEdit()
        self.ct_phone.setPlaceholderText("Телефон 8-913-…")
        self.ct_email = QLineEdit()
        self.ct_email.setPlaceholderText("Почта (необязательно)")
        self.ct_note = QLineEdit()
        self.ct_note.setPlaceholderText("Заметка (необязательно)")
        fv.addRow("Имя:", self.ct_name)
        fv.addRow("Телефон:", self.ct_phone)
        fv.addRow("Почта:", self.ct_email)
        fv.addRow("Заметка:", self.ct_note)
        row = FlowLayout(margin=0, spacing=8)
        for field, limit in zip(self._contact_fields(), (80, 40, 80, 200)):
            field.setMaxLength(limit)
        b_add = QPushButton("Добавить контакт")
        self._contact_save_button = b_add
        b_add.setCursor(Qt.PointingHandCursor)
        b_add.clicked.connect(self._contact_add_clicked)
        b_edit = QPushButton("Изменить")
        b_edit.setObjectName("ghost")
        b_edit.setToolTip("Изменить выбранный контакт из книги")
        b_edit.setCursor(Qt.PointingHandCursor)
        b_edit.clicked.connect(self._contact_edit)
        b_del = QPushButton("Удалить")
        b_del.setObjectName("danger")
        b_del.setCursor(Qt.PointingHandCursor)
        b_del.clicked.connect(self._contact_delete)
        self._contact_edit_button = b_edit
        self._contact_delete_button = b_del
        self._contact_cancel_button = QPushButton("Отменить редактирование")
        self._contact_cancel_button.setObjectName("ghost")
        self._contact_cancel_button.clicked.connect(self._contact_cancel)
        for button in (b_add, self._contact_cancel_button):
            row.addWidget(button)
        selection_actions = FlowLayout(spacing=8)
        selection_actions.addWidget(b_edit)
        selection_actions.addWidget(b_del)
        cv.addLayout(selection_actions)
        fv.addRow(row)
        v.addWidget(form)

        self.contacts_result = QLabel("Подсказка: «добавь контакт Ирина 8-913-…» работает и в чате.")
        self.contacts_result.setObjectName("pageSub")
        self.contacts_result.setWordWrap(True)
        self.contacts_result.setTextFormat(Qt.PlainText)
        v.addWidget(self.contacts_result)
        self._contact_query.textChanged.connect(self._render_contacts)
        self._contact_order.currentIndexChanged.connect(self._render_contacts)
        self.contacts_list.currentItemChanged.connect(self._sync_contact_controls)
        self._sync_contact_controls()
        # v0.9.3: кнопки выгрузки — в переносящемся ряду (FlowLayout),
        # чтобы на узком окне уходили на новую строку, а не обрезались
        brow = FlowLayout(spacing=8)
        b_vcf = QPushButton("⇪ На телефон (vCard)")
        b_vcf.setCursor(Qt.PointingHandCursor)
        b_vcf.setToolTip("Выгрузить контакты в .vcf (формат Android/iPhone/Outlook) и открыть папку с файлом")
        b_vcf.clicked.connect(lambda: self.bus.send(
            {"type": "contacts.export", "format": "vcf"}))
        b_json = QPushButton("Копия (JSON)")
        b_json.setObjectName("ghost")
        b_json.setToolTip("Резервная копия всех контактов в JSON-файл")
        b_json.setCursor(Qt.PointingHandCursor)
        b_json.clicked.connect(lambda: self.bus.send(
            {"type": "contacts.export", "format": "json"}))
        b_imp = QPushButton("⇩ Импорт из файла…")
        b_imp.setObjectName("ghost")
        b_imp.setCursor(Qt.PointingHandCursor)
        b_imp.clicked.connect(self._contact_import)
        for b in (b_vcf, b_json, b_imp):
            brow.addWidget(b)
        v.addLayout(brow)
        # v0.9.3: страница в прокрутке — на невысоком окне ничего не сжимается
        self._contact_scroll = self._scroll_page(w)
        return self._contact_scroll

    def _fill_contacts(self, items: list[dict]) -> None:
        self._contacts_cache = items
        self._render_contacts()

    def _render_contacts(self, *_args) -> None:
        selected_item = self.contacts_list.currentItem()
        selected_id = selected_item.data(Qt.UserRole) if selected_item is not None else None
        query = self._contact_query.text().strip()
        visible = filter_contacts(self._contacts_cache, query, newest=self._contact_order.currentIndex() == 1)
        self.contacts_list.clear()
        icon = _qicon("contact")
        for contact in visible:
            line = "  ·  ".join(str(contact[key]) for key in ("name", "phone", "email", "note") if contact.get(key))
            item = QListWidgetItem(icon, line) if icon is not None else QListWidgetItem(line)
            item.setToolTip(f"<span>{escape(line)}</span>")
            item.setData(Qt.UserRole, contact.get("id"))
            self.contacts_list.addItem(item)
            if contact.get("id") == selected_id:
                self.contacts_list.setCurrentItem(item)
        total = len(self._contacts_cache)
        self._contact_count.setText(
            "Контактов пока нет" if not total else "Совпадений нет" if not visible else
            f"Показано: {len(visible)} из {total}" if query else f"Контактов: {total}")
        self._sync_contact_controls()

    def _contact_fields(self):
        return self.ct_name, self.ct_phone, self.ct_email, self.ct_note

    def _contact_values(self) -> tuple[str, ...]:
        return tuple(field.text() for field in self._contact_fields())

    def _sync_contact_controls(self, *_args) -> None:
        busy = self._contact_pending is not None
        selected = self.contacts_list.currentItem() is not None
        editing = self._editing_contact_id is not None
        self._contact_edit_button.setEnabled(selected and not busy)
        self._contact_delete_button.setEnabled(selected and not busy)
        self._contact_save_button.setEnabled(not busy)
        self._contact_save_button.setText("Сохранить изменения" if editing else "Добавить контакт")
        self._contact_cancel_button.setVisible(editing)
        self._contact_cancel_button.setEnabled(not busy)

    def _contact_reset_form(self) -> None:
        self._editing_contact_id = None
        self._contact_original = ("", "", "", "")
        self._contact_mode.setText("Новый контакт")
        for field in self._contact_fields():
            field.clear()
        self._sync_contact_controls()

    def _reset_contacts_for_profile(self) -> None:
        self._contact_deadline.stop()
        self._contact_pending = None
        self._contacts_cache = []
        self._contact_query.clear()
        self.contacts_result.clear()
        self._contact_reset_form()
        self._render_contacts()

    def _contact_can_discard(self) -> bool:
        original = getattr(self, "_contact_original", ("", "", "", ""))
        return self._contact_values() == original or QMessageBox.question(
            self, "Контакты", "Отменить несохранённые изменения?",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
        ) == QMessageBox.Yes

    def _contact_cancel(self) -> None:
        if self._contact_pending is None and self._contact_can_discard():
            self._contact_reset_form()
            self.contacts_result.clear()
            self.ct_name.setFocus()

    def _contact_add_clicked(self) -> None:
        if self._contact_pending is not None:
            return
        draft = self._contact_values()
        name, phone, email, note = (value.strip() for value in draft)
        if not name:
            self.contacts_result.setText("Введите имя контакта.")
            self.ct_name.setFocus()
            return
        payload = {"type": "contacts.add", "name": name, "phone": phone, "email": email, "note": note,
                   "strict": True}
        if self._editing_contact_id is not None:
            payload["id"] = self._editing_contact_id
        self._send_contact_change(payload, draft)

    def _send_contact_change(self, payload: dict, draft: tuple[str, ...] | None = None) -> None:
        rid = uuid4().hex
        self._contact_pending = (rid, payload["type"], payload.get("id"), draft)
        self._sync_contact_controls()
        self.contacts_result.setText("Сохраняем изменения…")
        self._contact_deadline.start(15_000)
        self.bus.send({**payload, "rid": rid, "profile": self._profile_v})

    def _contact_timeout(self) -> None:
        self._contact_pending = None
        self._sync_contact_controls()
        self.contacts_result.setText("Нет ответа. Проверьте список перед повтором — изменение могло сохраниться.")
        self.bus.send({"type": "personal.list", "kind": "contacts"})

    def _complete_contact_change(self, msg: dict) -> None:
        pending = self._contact_pending
        if not pending or msg.get("rid") != pending[0]:
            return
        _, action, cid, draft = pending
        self._contact_deadline.stop()
        self._contact_pending = None
        if msg.get("ok"):
            if action == "contacts.add":
                if self._contact_values() == draft:
                    self._contact_reset_form()
                else:
                    # The user typed while saving: keep those edits attached to the saved record.
                    self._editing_contact_id = msg.get("id") or cid
                    self._contact_original = draft
                    self._contact_mode.setText(f"Редактирование: {draft[0].strip()}")
            elif cid == self._editing_contact_id:
                self._contact_reset_form()
        self._sync_contact_controls()

    def _contact_current(self) -> dict | None:
        item = self.contacts_list.currentItem()
        if item is None:
            return None
        cid = item.data(Qt.UserRole)
        return next((c for c in self._contacts_cache if c.get("id") == cid), None)

    def _contact_edit(self) -> None:
        contact = self._contact_current()
        if not contact or self._contact_pending is not None or contact.get("id") == self._editing_contact_id:
            return
        profile = self._profile_v
        if not self._contact_can_discard() or profile != self._profile_v:
            return
        self._editing_contact_id = contact["id"]
        for field, key in zip(self._contact_fields(), ("name", "phone", "email", "note")):
            field.setText(str(contact.get(key) or ""))
        self._contact_original = self._contact_values()
        self._contact_mode.setText(f"Редактирование: {self.ct_name.text()}")
        self.contacts_result.clear()
        self._sync_contact_controls()
        self.ct_name.setFocus()
        self._contact_scroll.ensureWidgetVisible(self._contact_form, 0, 8)

    def _contact_delete(self) -> None:
        contact = self._contact_current()
        if not contact or self._contact_pending is not None:
            return
        profile = self._profile_v
        answer = QMessageBox.question(
            self, "Контакты", f"<span>Удалить контакт «{escape(str(contact['name']))}»?</span>",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
        )
        if answer == QMessageBox.Yes and self._profile_v == profile and self._contact_pending is None:
            self._send_contact_change({"type": "contacts.delete", "id": contact["id"]})

    def _contact_import(self) -> None:
        path, _f = QFileDialog.getOpenFileName(
            self, "Импорт контактов", "", "Контакты (*.vcf *.json);;Все файлы (*)")
        if path:
            self.bus.send({"type": "contacts.import", "path": path})

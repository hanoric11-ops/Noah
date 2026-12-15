"""Panel mixin for accounts screens and workflows."""
from __future__ import annotations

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
        self.contacts_list = QListWidget()
        self.contacts_list.setWordWrap(True)
        self.contacts_list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.contacts_list.setTextElideMode(Qt.ElideNone)
        self.contacts_list.itemDoubleClicked.connect(lambda _it: self._contact_edit())
        cv.addWidget(self.contacts_list, 1)
        v.addWidget(card, 1)

        form = self._card()
        fv = QFormLayout(form)
        fv.setContentsMargins(16, 12, 16, 12)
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
        b_add = QPushButton("Добавить / сохранить")
        b_add.setToolTip("Добавить контакт; при правке или совпадении имени — контакт обновится")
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
        row.addWidget(b_add)
        row.addWidget(b_edit)
        row.addWidget(b_del)
        fv.addRow(row)
        v.addWidget(form)

        self.contacts_result = QLabel("Подсказка: «добавь контакт Ирина 8-913-…» работает и в чате.")
        self.contacts_result.setObjectName("pageSub")
        self.contacts_result.setWordWrap(True)
        v.addWidget(self.contacts_result)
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
        return self._scroll_page(w)

    def _fill_contacts(self, items: list[dict]) -> None:
        self._contacts_cache = items
        self.contacts_list.clear()
        _cic = _qicon("contact")
        for c in items:
            line = c.get("name", "")
            if c.get("phone"):
                line += f"  ·  {c['phone']}"
            if c.get("email"):
                line += f"  ·  {c['email']}"
            if c.get("note"):
                line += f"  ({c['note']})"
            it = QListWidgetItem(line if _cic is not None else f"• {line}")
            if _cic is not None:
                it.setIcon(_cic)
            it.setToolTip(line)
            it.setData(Qt.UserRole, c.get("id"))
            self.contacts_list.addItem(it)
        if not items:
            self.contacts_result.setText(
                "Контактов пока нет — добавьте ниже, фразой в чате или импортом .vcf с телефона.")
        else:
            self.contacts_result.setText(f"Контактов в книге: {len(items)} "
                                         "(это личная книга активного профиля).")

    def _contact_add_clicked(self) -> None:
        name = self.ct_name.text().strip()
        if not name:
            self.contacts_result.setText("Введите хотя бы имя контакта.")
            return
        payload: dict = {
            "type": "contacts.add",
            "name": name,
            "phone": self.ct_phone.text().strip(),
            "email": self.ct_email.text().strip(),
            "note": self.ct_note.text().strip(),
        }
        edit_id = getattr(self, "_editing_contact_id", None)
        if edit_id:
            payload["id"] = int(edit_id)
        self.bus.send(payload)
        self._editing_contact_id = None
        for e in (self.ct_name, self.ct_phone, self.ct_email, self.ct_note):
            e.clear()

    def _contact_current(self) -> dict | None:
        it = self.contacts_list.currentItem()
        if it is None:
            return None
        cid = int(it.data(Qt.UserRole) or 0)
        return next((c for c in self._contacts_cache if int(c.get("id", 0)) == cid), None)

    def _contact_edit(self) -> None:
        c = self._contact_current()
        if not c:
            self.contacts_result.setText("Выберите контакт в списке.")
            return
        self._editing_contact_id = int(c.get("id") or 0) or None
        self.ct_name.setText(c.get("name", ""))
        self.ct_phone.setText(c.get("phone", ""))
        self.ct_email.setText(c.get("email", ""))
        self.ct_note.setText(c.get("note", ""))
        self.contacts_result.setText(
            "Данные контакта — в форме ниже. Нажмите «Добавить / сохранить», "
            "чтобы сохранить изменения (в том числе при смене имени).")

    def _contact_delete(self) -> None:
        c = self._contact_current()
        if not c:
            self.contacts_result.setText("Выберите контакт в списке для удаления.")
            return
        cid = c.get("id")
        if getattr(self, "_editing_contact_id", None) == cid:
            self._editing_contact_id = None
            for e in (self.ct_name, self.ct_phone, self.ct_email, self.ct_note):
                e.clear()
        self.bus.send({"type": "contacts.delete", "id": cid})

    def _contact_import(self) -> None:
        path, _f = QFileDialog.getOpenFileName(
            self, "Импорт контактов", "", "Контакты (*.vcf *.json);;Все файлы (*)")
        if path:
            self.bus.send({"type": "contacts.import", "path": path})

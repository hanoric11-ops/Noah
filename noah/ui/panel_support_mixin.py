"""Panel mixin for support screens and workflows."""
from __future__ import annotations

from noah import APP_NAME, BASE_DIR, RESOURCE_DIR, __version__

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

from noah import config as cfgmod

from noah import journal

from noah import support as supportmod

class _PanelSupportMixin:
    """Feature-specific panel handlers; state remains owned by Panel."""

    def _support_page(self) -> QWidget:
        w, v = self._wrap_scroll_page(
            "Поддержка ПО и отчёты разработчику",
            f"Автоматический сбор и отправка журналов сбоев и ошибок (включая голос, "
            f"мозги, 3D-персонажа и все разделы), а также форма прямого обращения "
            f"на почту разработчика: {(supportmod.support_recipient() or 'адрес не настроен')}.",
            title_key="support.title",
            sub_key="support.sub",
        )
        # Карточка 1: Канал доставки и авто-отчёты
        c_cfg = self._card()
        cv1 = QVBoxLayout(c_cfg)
        cv1.setContentsMargins(16, 14, 16, 14)
        cv1.setSpacing(8)
        cv1.addWidget(self._card_title(f"Канал доставки ({(supportmod.support_recipient() or 'адрес не настроен')}) и авто-отчёты"))

        row_tr = QHBoxLayout()
        row_tr.setSpacing(8)
        self.sup_transport_lbl = QLabel("Определяю настроенную почту…")
        self.sup_transport_lbl.setWordWrap(True)
        self.sup_transport_lbl.setObjectName("subtitle")
        row_tr.addWidget(self.sup_transport_lbl, 1)
        b_mail_cfg = QPushButton("⚙ Настроить почту")
        b_mail_cfg.setObjectName("ghost")
        b_mail_cfg.setCursor(Qt.PointingHandCursor)
        b_mail_cfg.clicked.connect(lambda: self._switch_page(self.PAGE_SETTINGS))
        self._reg_i18n(b_mail_cfg, "support.mail_cfg", "text")
        row_tr.addWidget(b_mail_cfg)
        cv1.addLayout(row_tr)

        s_cfg = supportmod.support_settings(self.cfg)
        self.sup_auto_cb = QCheckBox(
            f"Автоматически отправлять отчёт о сбоях на {(supportmod.support_recipient() or 'адрес не настроен')}"
        )
        self.sup_auto_cb.setChecked(bool(s_cfg.get("auto_send_errors", False)))
        self.sup_auto_cb.setEnabled(bool(supportmod.support_recipient()))
        cv1.addWidget(self.sup_auto_cb)

        self.sup_logs_cb = QCheckBox(
            "Прикладывать санитизированный журнал, crash-логи и параметры ПК"
        )
        self.sup_logs_cb.setChecked(bool(s_cfg.get("include_logs", False)))
        cv1.addWidget(self.sup_logs_cb)
        _sup_logs_note = QLabel(
            "Известные форматы секретов маскируются. Перед отправкой проверьте текст отчёта сами."
        )
        _sup_logs_note.setObjectName("pageSub")
        _sup_logs_note.setWordWrap(True)
        cv1.addWidget(_sup_logs_note)

        row_cnt = QHBoxLayout()
        row_cnt.setSpacing(8)
        self.sup_contact_ed = QLineEdit()
        self.sup_contact_ed.setText(str(s_cfg.get("sender_contact") or ""))
        self.sup_contact_ed.setPlaceholderText("Ваш email или Telegram для обратного ответа (необязательно)…")
        row_cnt.addWidget(self.sup_contact_ed, 1)
        b_save_sup = QPushButton("💾 Сохранить")
        b_save_sup.setObjectName("ghost")
        b_save_sup.setCursor(Qt.PointingHandCursor)
        b_save_sup.clicked.connect(self._support_save_settings)
        row_cnt.addWidget(b_save_sup)
        cv1.addLayout(row_cnt)
        v.addWidget(c_cfg)

        # Карточка 2: Написать письмо в поддержку
        c_mail = self._card()
        cv2 = QVBoxLayout(c_mail)
        cv2.setContentsMargins(16, 14, 16, 14)
        cv2.setSpacing(8)
        cv2.addWidget(self._card_title(f"Написать письмо разработчику ({(supportmod.support_recipient() or 'адрес не настроен')})"))

        row_meta = QHBoxLayout()
        row_meta.setSpacing(8)
        self.sup_cat_cb = QComboBox()
        self.sup_cat_cb.addItems([
            "Ошибка в разделе",
            "Сбой или зависание",
            "Голос и микрофон",
            "Модели и GPU",
            "3D-персонаж",
            "Предложение по улучшению",
            "Другое",
        ])
        self.sup_cat_cb.setMinimumWidth(190)
        _no_wheel(self.sup_cat_cb)
        row_meta.addWidget(self.sup_cat_cb)
        self.sup_subject_ed = QLineEdit()
        self.sup_subject_ed.setPlaceholderText("Тема письма (например: Ошибка при запуске голоса / модели)…")
        row_meta.addWidget(self.sup_subject_ed, 1)
        cv2.addLayout(row_meta)

        self.sup_body_ed = QPlainTextEdit()
        self.sup_body_ed.setPlaceholderText(
            "Опишите, что произошло, что вы нажимали перед ошибкой и какой результат ожидали…"
        )
        self.sup_body_ed.setMinimumHeight(110)
        cv2.addWidget(self.sup_body_ed)

        self.sup_attach_diag_cb = QCheckBox(
            "Приложить диагностический пакет (ошибки, журнал и параметры ПК)"
        )
        self.sup_attach_diag_cb.setChecked(False)
        cv2.addWidget(self.sup_attach_diag_cb)

        btns = FlowLayout(margin=0, spacing=8)
        b_send = QPushButton("✉ Отправить обращение" if supportmod.support_recipient() else "Сохранить локальный черновик")
        b_send.setObjectName("accent")
        b_send.setCursor(Qt.PointingHandCursor)
        b_send.clicked.connect(self._support_send_letter)
        btns.addWidget(b_send)

        b_mailto = QPushButton("🌐 Открыть в почтовике (mailto:)")
        b_mailto.setObjectName("ghost")
        b_mailto.setCursor(Qt.PointingHandCursor)
        b_mailto.clicked.connect(self._support_open_mailto)
        self._reg_i18n(b_mailto, "support.mailto", "text")
        btns.addWidget(b_mailto)

        b_prev = QPushButton("👁 Предпросмотр лога")
        b_prev.setObjectName("ghost")
        b_prev.setCursor(Qt.PointingHandCursor)
        b_prev.clicked.connect(self._support_preview_diag)
        self._reg_i18n(b_prev, "support.preview", "text")
        btns.addWidget(b_prev)

        b_copy = QPushButton("📋 Скопировать отчёт")
        b_copy.setObjectName("ghost")
        b_copy.setCursor(Qt.PointingHandCursor)
        b_copy.clicked.connect(self._support_copy_diag)
        self._reg_i18n(b_copy, "support.copy", "text")
        btns.addWidget(b_copy)
        cv2.addLayout(btns)

        self.sup_status_lbl = QLabel("")
        self.sup_status_lbl.setWordWrap(True)
        self.sup_status_lbl.setObjectName("subtitle")
        cv2.addWidget(self.sup_status_lbl)

        self.sup_preview_out = QPlainTextEdit()
        self.sup_preview_out.setReadOnly(True)
        self.sup_preview_out.setMinimumHeight(140)
        self.sup_preview_out.setPlaceholderText(
            "Здесь отображается собираемый диагностический пакет или текст выбранного отчёта…"
        )
        cv2.addWidget(self.sup_preview_out)
        v.addWidget(c_mail)

        # Карточка 3: Журнал авто-отчётов и писем
        c_hist = self._card()
        cv3 = QVBoxLayout(c_hist)
        cv3.setContentsMargins(16, 14, 16, 14)
        cv3.setSpacing(8)
        cv3.addWidget(self._card_title("История отчётов об ошибках и обращений"))

        hbtns = FlowLayout(margin=0, spacing=8)
        for lbl, slot in (
            ("↻ Обновить", self._refresh_support_page),
            ("📤 Доотправить очередь", self._support_flush_outbox),
            ("🧪 Проверить фиксацию ошибки", self._support_test_error),
            ("🗑 Очистить историю", self._support_clear_history),
        ):
            hb = QPushButton(lbl)
            hb.setObjectName("ghost")
            hb.setCursor(Qt.PointingHandCursor)
            hb.clicked.connect(slot)
            hbtns.addWidget(hb)
        cv3.addLayout(hbtns)

        self.sup_history_list = QListWidget()
        self.sup_history_list.setMinimumHeight(160)
        self.sup_history_list.itemClicked.connect(self._support_history_clicked)
        cv3.addWidget(self.sup_history_list)
        v.addWidget(c_hist)

        v.addStretch(1)
        return w

    def _refresh_support_page(self) -> None:
        self.cfg = cfgmod.load()
        self._apply_support_status({
            "settings": supportmod.support_settings(self.cfg),
            "transport": supportmod.detect_transport_status(self.cfg),
            "history": supportmod.list_history(60),
        })
        self.bus.send({"type": "support.status"})

    def _apply_support_status(self, payload: dict) -> None:
        s_cfg = payload.get("settings") or {}
        if hasattr(self, "sup_auto_cb") and "auto_send_errors" in s_cfg:
            self.sup_auto_cb.blockSignals(True)
            self.sup_auto_cb.setChecked(bool(s_cfg.get("auto_send_errors", False)))
            self.sup_auto_cb.blockSignals(False)
        if hasattr(self, "sup_logs_cb") and "include_logs" in s_cfg:
            self.sup_logs_cb.blockSignals(True)
            self.sup_logs_cb.setChecked(bool(s_cfg.get("include_logs", False)))
            self.sup_logs_cb.blockSignals(False)
        if hasattr(self, "sup_contact_ed") and "sender_contact" in s_cfg:
            if not self.sup_contact_ed.hasFocus():
                self.sup_contact_ed.setText(str(s_cfg.get("sender_contact") or ""))
        tr = payload.get("transport") or {}
        if hasattr(self, "sup_transport_lbl") and tr:
            if tr.get("mode") == "local":
                state = "Только локальные черновики"
            elif tr.get("ready"):
                state = "Почта настроена; автоотправка " + ("включена" if s_cfg.get("auto_send_errors") else "выключена")
            else:
                state = "Локальная очередь и черновики mailto"
            self.sup_transport_lbl.setText(f"{state} — {tr.get('label', '')}")
        if hasattr(self, "sup_history_list") and "history" in payload:
            self.sup_history_list.clear()
            _st_map = {
                "sent_smtp": "✔ Отправлено SMTP",
                "sent_gmail": "✔ Отправлено Gmail",
                "mailto_opened": "🌐 Открыто mailto",
                "queued_outbox": "⏳ В очереди",
                "local_draft": "Локальный черновик",
                "error": "⚠ Ошибка отправки",
            }
            for it in payload.get("history") or []:
                st_lbl = _st_map.get(str(it.get("status") or ""), str(it.get("status") or "?"))
                line = (
                    f"[{it.get('ts', '?')}] {st_lbl} | {it.get('category', '')} | "
                    f"{it.get('subject', '')} — {it.get('info', '')}"
                )
                item = QListWidgetItem(line)
                item.setData(Qt.UserRole, str(it.get("report_file") or ""))
                self.sup_history_list.addItem(item)

    def _support_save_settings(self) -> None:
        self.bus.send({
            "type": "support.save_settings",
            "auto_send_errors": self.sup_auto_cb.isChecked(),
            "include_logs": self.sup_logs_cb.isChecked(),
            "include_hardware": self.sup_logs_cb.isChecked(),
            "sender_contact": self.sup_contact_ed.text().strip(),
        })
        self._toast(APP_NAME, "Настройки поддержки сохранены.", 3500)

    def _support_send_letter(self) -> None:
        subj = self.sup_subject_ed.text().strip()
        body = self.sup_body_ed.toPlainText().strip()
        if not subj and not body:
            self._toast(APP_NAME, "Напишите тему или текст обращения перед отправкой.", 4500)
            return
        cat = self.sup_cat_cb.currentText()
        if hasattr(self, "sup_status_lbl"):
            self.sup_status_lbl.setText(f"Отправляю обращение на {(supportmod.support_recipient() or 'адрес не настроен')}…")
        self.bus.send({
            "type": "support.send",
            "category": cat,
            "subject": subj or f"[Ной] {cat}",
            "message": body,
            "include_diag": self.sup_attach_diag_cb.isChecked(),
            "contact": self.sup_contact_ed.text().strip(),
            "open_mailto": True,
        })

    def _support_open_mailto(self) -> None:
        cat = self.sup_cat_cb.currentText()
        subj = self.sup_subject_ed.text().strip() or f"[Ной v{__version__}] {cat}"
        body = self.sup_body_ed.toPlainText().strip()
        if self.sup_attach_diag_cb.isChecked():
            pkg = supportmod.collect_diagnostic_package(
                category=cat,
                summary=body or subj,
                contact=self.sup_contact_ed.text().strip(),
            )
            self.sup_preview_out.setPlainText(pkg)
            full_text = pkg
        else:
            full_text = supportmod.sanitize_report_text(body, self.cfg)
        url = supportmod.compose_mailto_url(subj, full_text)
        if not url:
            self._toast(APP_NAME, "Адрес поддержки не настроен. Можно сохранить обращение локально.", 4500)
            return
        QDesktopServices.openUrl(QUrl(url))
        self._toast(APP_NAME, f"Открываю почтовый клиент для {(supportmod.support_recipient() or 'адрес не настроен')}.", 4500)

    def _support_preview_diag(self) -> None:
        self.bus.send({
            "type": "support.preview",
            "category": self.sup_cat_cb.currentText(),
            "subject": self.sup_subject_ed.text().strip(),
            "message": self.sup_body_ed.toPlainText().strip(),
            "contact": self.sup_contact_ed.text().strip(),
        })

    def _support_copy_diag(self) -> None:
        txt = self.sup_preview_out.toPlainText().strip()
        if not txt:
            txt = supportmod.collect_diagnostic_package(
                category=self.sup_cat_cb.currentText(),
                summary=self.sup_body_ed.toPlainText().strip() or self.sup_subject_ed.text().strip(),
                contact=self.sup_contact_ed.text().strip(),
            )
            self.sup_preview_out.setPlainText(txt)
        cb = QApplication.clipboard()
        if cb is not None:
            cb.setText(txt)
        self._toast(APP_NAME, "Диагностический отчёт скопирован в буфер обмена.", 3500)

    def _support_flush_outbox(self) -> None:
        self.bus.send({"type": "support.flush"})

    def _support_test_error(self) -> None:
        journal.error("проверка_поддержки", "тестовая фиксация сбоя пользователем", "проверка тракта Поддержки ПО")
        QTimer.singleShot(400, self._refresh_support_page)
        self._toast(APP_NAME, f"Тестовая ошибка зафиксирована (цель: {(supportmod.support_recipient() or 'адрес не настроен')}).", 5000)

    def _support_clear_history(self) -> None:
        self.bus.send({"type": "support.clear"})

    def _support_history_clicked(self, item: QListWidgetItem) -> None:
        rf = str(item.data(Qt.UserRole) or "").strip()
        if rf and Path(rf).is_file():
            try:
                self.sup_preview_out.setPlainText(Path(rf).read_text(encoding="utf-8", errors="replace"))
            except Exception as exc:
                self.sup_preview_out.setPlainText(f"Не удалось прочитать файл отчёта: {exc}")

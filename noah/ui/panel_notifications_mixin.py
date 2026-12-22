"""Panel notifications feature mixin.

Methods operate on the shared Panel instance; public UI and bus contracts stay
owned by the facade while implementation is grouped by responsibility."""
from __future__ import annotations

from noah import APP_NAME, BASE_DIR, RESOURCE_DIR, __version__

from noah.ui.theme import (
    ACCENT,
    ACCENT_2,
    ACCENT_LIGHT,
    ACCENT_TEXT,
    BG0,
    BG1,
    BG2,
    BG3,
    BORDER,
    BORDER_STRONG,
    ERR_RED,
    OK_GREEN,
    QSS,
    TEXT0,
    TEXT1,
    TEXT2,
    WARN_AMBER,
    _QSS_TEMPLATE,
    make_qss,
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

import html

from noah.ui.panel_helpers import (
    _EDGE_M, _edge_flags, _ht_code, greet_word, make_tray_icon, sphere_pixmap,
    FlowLayout, _qicon, _WheelGuard, _fit_combo_popup, _no_wheel,
    _LazyRequests, requests, STATE_LABELS, RISK_LABELS,
)

import re

class _PanelNotificationsMixin:
    """Implementation slice composed into :class:`noah.ui.panel.Panel`."""

    def _build_tray(self) -> None:
        if not QSystemTrayIcon.isSystemTrayAvailable():
            self.tray = None
            return
        self.tray = QSystemTrayIcon(make_tray_icon(), self)
        self.tray.setToolTip(f"{APP_NAME} — живой ассистент")
        menu = QMenu()
        act_open = menu.addAction("Открыть панель")
        act_open.triggered.connect(self._raise_panel)
        self.act_avatar = menu.addAction("Эмблема: показывать")
        self.act_avatar.setCheckable(True)
        self.act_avatar.setChecked(bool(self.cfg.get("ui", {}).get("show_avatar", True)))
        self.act_avatar.toggled.connect(self._toggle_avatar_from_tray)
        self.act_island = menu.addAction("Островок сверху: показывать")
        self.act_island.setCheckable(True)
        self.act_island.setChecked(bool(self.cfg.get("ui", {}).get("island_enabled", True)))
        self.act_island.toggled.connect(self._toggle_island_from_tray)
        menu.addSeparator()
        act_quit = menu.addAction("Выход")
        act_quit.triggered.connect(self._quit_app)
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(self._on_tray_activated)
        self.tray.show()

    def _on_tray_activated(self, reason) -> None:
        if reason == QSystemTrayIcon.Trigger:
            self._raise_panel()

    def _toggle_avatar_from_tray(self, show: bool) -> None:
        self.cb_avatar.setChecked(show)

    def _toggle_island_from_tray(self, show: bool) -> None:
        val = bool(show)
        if hasattr(self, "cb_island"):
            self.cb_island.blockSignals(True)
            self.cb_island.setChecked(val)
            self.cb_island.blockSignals(False)
        self._show_island(val)
        self._on_island_settings_changed({"island_enabled": val})

    def _on_clip(self) -> None:
        """Новое копирование (Ctrl+C) — событие с лёгким debounce против гонок OpenClipboard."""
        try:
            if not self.cfg.get("ui", {}).get("clip_history", True):
                return
            if self._clip is None:
                return
            deb = getattr(self, "_clip_debounce", None)
            if deb is not None:
                deb.start()
                return
            self._flush_clip_event()
        except Exception:
            pass

    def _flush_clip_event(self) -> None:
        """Прочитать текстовый буфер после отпускания OpenClipboard сторонним приложением."""
        try:
            if not self.cfg.get("ui", {}).get("clip_history", True):
                return
            if self._clip is None:
                return
            md = self._clip.mimeData() if hasattr(self._clip, "mimeData") else None
            if md is not None and hasattr(md, "hasText") and not md.hasText():
                return
            text = self._clip.text()
            if text and text != self._clip_last:
                self._clip_last = text
                self.bus.send({"type": "clip.copied", "text": text})
                if self.island is not None and hasattr(self.island.model, "prepend_clipboard_text"):
                    self.island.model.prepend_clipboard_text(text)
                    self.island.refresh_display()
        except Exception:
            pass

    def _toast(self, title: str, text: str, msecs: int = 8000) -> None:
        if self.tray is not None:
            self.tray.showMessage(title, text, QSystemTrayIcon.Information, msecs)

    def _build_banner(self) -> None:
        """Плавающая плашка в углу окна: уведомление видно, даже если
        Windows скрыл сообщение в трее (раньше напоминание «просто пропало»)."""
        b = QFrame(self)
        b.setStyleSheet(
            f"QFrame {{ background: {BG2}; border: 1px solid {BORDER_STRONG}; "
            f"border-radius: 12px; }}")
        bv = QVBoxLayout(b)
        bv.setContentsMargins(14, 10, 14, 12)
        bv.setSpacing(4)
        self._banner_title = QLabel("Ной")
        self._banner_title.setStyleSheet(
            "font-weight: 700; font-size: 14px; color: #ffffff; background: transparent; border: none;")
        self._banner_text = QLabel("")
        self._banner_text.setWordWrap(True)
        self._banner_text.setStyleSheet(
            f"color: {TEXT1}; font-size: 13px; background: transparent; border: none;")
        bv.addWidget(self._banner_title)
        bv.addWidget(self._banner_text)
        self._banner = b
        b.hide()
        self._banner_timer = QTimer(self)
        self._banner_timer.setSingleShot(True)
        self._banner_timer.timeout.connect(b.hide)

    def _show_banner(self, title: str, text: str, msecs: int = 12000) -> None:
        if self._banner is None:
            return
        self._banner_title.setText(title)
        self._banner_text.setText(text)
        w = min(430, max(300, self.width() - 90))
        self._banner.resize(w, self._banner.sizeHint().height())
        self._banner.move(self._banner_x(w), self._banner_y())
        self._banner.show()
        self._banner.raise_()
        self._banner_timer.start(msecs)

    def _banner_x(self, w: int | None = None) -> int:
        """X баннера: при узком окне уходим влево от сайдбара-иконок."""
        w = w if w is not None else (self._banner.width() if self._banner else 300)
        side = self._sidebar_widget.width() if getattr(self, "_sidebar_widget", None) else 0
        return max(side + 8, self.width() - w - 18)

    def _banner_y(self) -> int:
        return self.titlebar.height() + 12

    @staticmethod
    def _esc(text: str) -> str:
        raw = str(text or "")
        # Open-WebUI UX: стильное отображение тройных code-блоков ```lang ... ``` + инлайн-код + жирный
        def _fmt_inline(seg: str) -> str:
            out: list[str] = []
            for idx_p, chunk in enumerate(re.split(r"(`[^`\n]+`)", seg)):
                if idx_p % 2 == 1 and len(chunk) >= 2:
                    code_txt = html.escape(chunk[1:-1])
                    out.append(
                        f'<code style="background:#261a33;color:#e4c5fb;'
                        f'border:1px solid rgba(216, 175, 244,0.22);border-radius:4px;'
                        f'padding:1px 5px;font-family:Consolas,monospace;font-size:12px;">'
                        f'{code_txt}</code>'
                    )
                else:
                    esc = html.escape(chunk)
                    esc = re.sub(
                        r"\*\*([^*\n]{1,160}?)\*\*",
                        r'<b style="color:#ffffff;">\1</b>',
                        esc,
                    )
                    out.append(esc.replace("\n", "<br>"))
            return "".join(out)

        parts: list[str] = []
        pos = 0
        for m in re.finditer(r"```([a-zA-Z0-9_+#.-]*)[ \t]*\r?\n([\s\S]*?)```", raw):
            if m.start() > pos:
                parts.append(_fmt_inline(raw[pos:m.start()]))
            lang = html.escape(m.group(1) or "code")
            code_body = html.escape(m.group(2).rstrip())
            parts.append(
                f'<div style="margin:7px 0;background:#120c19;border:1px solid rgba(216, 175, 244,0.22);'
                f'border-radius:10px;padding:9px 11px;">'
                f'<div style="color:#dbc0ee;font-size:10px;font-weight:700;letter-spacing:0.6px;margin-bottom:4px;">{lang}</div>'
                f'<pre style="margin:0;white-space:pre-wrap;font-family:Consolas,monospace;'
                f'font-size:12px;color:#e9dbf1;">{code_body}</pre></div>'
            )
            pos = m.end()
        if pos < len(raw):
            parts.append(_fmt_inline(raw[pos:]))
        return "".join(parts)

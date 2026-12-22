"""Reusable Qt widgets and workers used by the desktop panel."""
from __future__ import annotations

import html

import json

import logging

import os
import math

import re

import sys

import threading

import time

from pathlib import Path

from PySide6.QtCore import (Qt, Signal, QObject, QTimer, QPoint, QEvent, QUrl, QRectF,
                            QDir, QRect, QPointF, QRectF, QSize, QStandardPaths)

from PySide6.QtGui import (
    QFont, QFontMetrics, QIcon, QPixmap, QPainter, QColor, QRadialGradient, QShortcut,
    QKeySequence, QDesktopServices, QCursor, QPainterPath, QPen, QTextCursor, QTextTable,
)

from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QBoxLayout, QGridLayout,
    QTextBrowser, QLineEdit, QPushButton, QLabel, QCheckBox, QProgressBar,
    QComboBox, QCompleter, QFormLayout, QMessageBox, QPlainTextEdit, QGroupBox,
    QSystemTrayIcon, QMenu, QStackedWidget, QFrame, QListWidget,
    QListWidgetItem, QScrollArea, QSizeGrip, QInputDialog, QDialog,
    QFileDialog, QTreeView, QFileSystemModel, QSplitter, QHeaderView, QLayout,
    QSizePolicy, QSlider, QSpinBox, QTabWidget, QStyle, QStyleOptionComboBox, QStyleOptionViewItem, QStylePainter, QStyledItemDelegate,
)

from noah.ui import icons as _icons

from noah.ui import tooltips as ui_tooltips

import psutil

from noah import APP_NAME, BASE_DIR, RESOURCE_DIR, __version__

from noah import config as cfgmod

from noah import backup as backupmod

from noah import i18n as i18nmod

from noah import ipc as ipcmod

from noah import voice as voicemod

from noah import voice_engine as ve  # noqa: E402  — свой движок речи (v0.20.0)

from noah import hardware as hwmod

from noah import journal  # v0.9.17: чёрный ящик — панель тоже пишет шаги

from noah import support as supportmod  # поддержка ПО и отчёты разработчику

from noah import supervisor as supervisor_mod  # v0.33: белый список host в настройках

from noah.supervisor import ALLOWED_HOSTS

from noah.bus import BusClient

from noah.personal import PREF_CATEGORIES, WIZARD_STEPS

from .avatar import Avatar

from . import avatar_lib as alib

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

from noah.ui.panel_helpers import (
    _EDGE_M, _edge_flags, _ht_code, greet_word, make_tray_icon, sphere_pixmap,
    FlowLayout, _qicon, _WheelGuard, _fit_combo_popup, _no_wheel,
)
from noah.ui.panel_helpers import (
    _qicon, sphere_pixmap, _ht_code, _edge_flags, STATE_LABELS, RISK_LABELS,
)
import logging
log = logging.getLogger("noah.ui.panel")

class _AdaptiveScrollArea(QScrollArea):
    """QScrollArea, прижимающий ширину контента к ширине viewport без обрезки справа."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)

    def _fit_content_width(self) -> None:
        try:
            w = self.widget()
            vp = self.viewport()
            if w is None or vp is None:
                return
            vw = vp.width()
            if vw > 40:
                w.setMinimumWidth(vw)
                w.setMaximumWidth(vw)
                lay = w.layout()
                if lay is not None:
                    lay.invalidate()
                    lay.activate()
                w.updateGeometry()
                need_h = max(
                    vp.height(),
                    lay.heightForWidth(vw) if (lay is not None and lay.hasHeightForWidth()) else 0,
                    w.minimumSizeHint().height(),
                )
                if w.width() != vw or w.height() < need_h:
                    w.resize(vw, need_h)
        except RuntimeError:
            pass

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._fit_content_width()

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        QTimer.singleShot(0, self._fit_content_width)

class AuroraModelCombo(QComboBox):
    """Leave room for other chat actions while keeping model IDs recognizable."""

    def paintEvent(self, event) -> None:  # noqa: N802
        option = QStyleOptionComboBox()
        self.initStyleOption(option)
        width = self.style().subControlRect(QStyle.CC_ComboBox, option, QStyle.SC_ComboBoxEditField, self).width()
        option.currentText = self.fontMetrics().elidedText(option.currentText, Qt.ElideMiddle, max(0, width - 10))
        painter = QStylePainter(self)
        painter.drawComplexControl(QStyle.CC_ComboBox, option)
        painter.drawControl(QStyle.CE_ComboBoxLabel, option)
        painter.end()


class AuroraHistoryDelegate(QStyledItemDelegate):
    """Lay out the title and quieter metadata on independent elided rows."""

    @staticmethod
    def metadata_role() -> int:
        return Qt.UserRole + 1

    @staticmethod
    def active_role():
        return Qt.UserRole + 2

    @staticmethod
    def search_role():
        return Qt.UserRole + 3

    @staticmethod
    def _secondary_font(font):
        font = QFont(font)
        if font.pixelSize() > 0:
            font.setPixelSize(max(9, round(font.pixelSize() * .84)))
        else:
            font.setPointSizeF(max(7, font.pointSizeF() * .84))
        return font

    def sizeHint(self, option, index):  # noqa: N802
        hint = super().sizeHint(option, index)
        metrics = QFontMetrics(self._secondary_font(option.font))
        return QSize(hint.width(), option.fontMetrics.height() + metrics.height() + 15)

    def paint(self, painter, option, index):
        opt = QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)
        title = opt.text
        opt.text = ""
        style = opt.widget.style() if opt.widget else QApplication.style()
        style.drawControl(QStyle.CE_ItemViewItem, opt, painter, opt.widget)
        painter.save()
        rect = opt.rect.adjusted(11, 5, -9, -5)
        painter.setClipRect(opt.rect)
        if index.data(self.active_role()):
            painter.setRenderHint(QPainter.Antialiasing)
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(ACCENT_LIGHT))
            painter.drawRoundedRect(opt.rect.x() + 3, rect.y() + 2, 3, max(1, rect.height() - 4), 1, 1)
        painter.setFont(opt.font)
        painter.setPen(QColor(TEXT0))
        title_metrics = QFontMetrics(opt.font)
        painter.drawText(rect, Qt.AlignTop | Qt.AlignLeft,
                         title_metrics.elidedText(title, Qt.ElideRight, max(0, rect.width())))
        rect.adjust(0, title_metrics.height() + 1, 0, 0)
        small = self._secondary_font(opt.font)
        painter.setFont(small)
        painter.setPen(QColor(TEXT2))
        info = str(index.data(self.metadata_role()) or "")
        painter.drawText(rect, Qt.AlignTop | Qt.AlignLeft,
                         QFontMetrics(small).elidedText(info, Qt.ElideRight, max(0, rect.width())))
        painter.restore()


class AuroraTranscript(QTextBrowser):
    """Keep native text selection and links, paint soft corners behind messages."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._card_fills = {}
        self._latest_button = None
        self._empty_panel = None
        self._follow_layout = QTimer(self)
        self._follow_layout.setSingleShot(True)
        self._follow_layout.timeout.connect(self._follow_maximum)
        scroll = self.verticalScrollBar()
        scroll.valueChanged.connect(self._position_latest_button)
        scroll.rangeChanged.connect(self._position_latest_button)
        scroll.rangeChanged.connect(self._restore_follow_after_range_change)
        scroll.actionTriggered.connect(self._follow_layout.stop)

    def add_empty_state(self, title: str, subtitle: str) -> tuple[QLabel, QLabel]:
        panel = QWidget(self.viewport())
        panel.setAttribute(Qt.WA_TransparentForMouseEvents)
        box = QVBoxLayout(panel)
        box.setContentsMargins(6, 6, 6, 6)
        box.setSpacing(7)
        heading = QLabel(title)
        heading.setObjectName("auroraEmptyTitle")
        hint = QLabel(subtitle)
        hint.setObjectName("pageSub")
        for label in (heading, hint):
            label.setWordWrap(True)
            label.setAlignment(Qt.AlignCenter)
            box.addWidget(label)
        self._empty_panel = panel
        self.document().contentsChanged.connect(self._position_empty_state)
        self._position_empty_state()
        return heading, hint

    def _position_empty_state(self) -> None:
        panel = getattr(self, "_empty_panel", None)
        if panel is None:
            return
        empty = self.document().isEmpty()
        if empty:
            area = self.viewport().rect()
            width = min(460, max(1, area.width() - 20))
            height = min(area.height(), panel.layout().heightForWidth(width))
            panel.setGeometry((area.width() - width) // 2, (area.height() - height) // 2, width, height)
        panel.setVisible(empty)

    def add_latest_button(self, text: str) -> QPushButton:
        button = QPushButton("↓", self.viewport())
        icon = _icons.qicon("chevron-down")
        if icon is not None:
            button.setText("")
            button.setIcon(icon)
        button.setAccessibleName(text)
        button.setToolTip(text)
        button.setMinimumSize(36, 36)
        button.setObjectName("auroraLatest")
        button.setCursor(Qt.PointingHandCursor)
        button.clicked.connect(self.jump_to_latest)
        self._latest_button = button
        self._position_latest_button()
        return button

    def _position_latest_button(self, *_args) -> None:
        button = getattr(self, "_latest_button", None)
        if button is None:
            return
        scroll = self.verticalScrollBar()
        button.setVisible(scroll.maximum() - scroll.value() > 36)
        if not button.isHidden():
            button.adjustSize()
            area = self.viewport().rect()
            button.move(max(0, area.width() - button.width() - 12),
                        max(0, area.height() - button.height() - 12))
            button.raise_()

    def viewportEvent(self, event) -> bool:  # noqa: N802
        result = super().viewportEvent(event)
        if event.type() == QEvent.Resize:
            self._position_latest_button()
            self._position_empty_state()
        return result

    def _follow_maximum(self) -> None:
        scroll = self.verticalScrollBar()
        scroll.setValue(scroll.maximum())

    def _restore_follow_after_range_change(self, _minimum: int, _maximum: int) -> None:
        if self._follow_layout.isActive():
            self._follow_maximum()

    def pause_following_layout(self) -> None:
        self._follow_layout.stop()

    def wheelEvent(self, event) -> None:  # noqa: N802
        self.pause_following_layout()
        super().wheelEvent(event)

    def resizeEvent(self, event) -> None:  # noqa: N802
        scroll = self.verticalScrollBar()
        follow = scroll.maximum() - scroll.value() <= 36 and not self.document().isEmpty()
        super().resizeEvent(event)
        if follow:
            self._follow_layout.start(24)
            self._follow_maximum()

    def keyPressEvent(self, event) -> None:  # noqa: N802
        self.pause_following_layout()
        super().keyPressEvent(event)

    def jump_to_latest(self) -> None:
        self._follow_maximum()
        self.setFocus()

    def replace_messages(self, text: str, *, follow_new_message: bool = False) -> None:
        scroll = self.verticalScrollBar()
        position = scroll.value()
        follow = follow_new_message or self._follow_layout.isActive() or scroll.maximum() - position <= 36
        if follow:
            self._follow_layout.start(24)
        cursor = self.textCursor()
        selection = cursor.selectedText()
        anchor, end = cursor.anchor(), cursor.position()
        if text:
            self.setHtml(text)
        else:
            self.clear()
        if selection and not follow_new_message and max(anchor, end) < self.document().characterCount():
            restored = QTextCursor(self.document())
            restored.setPosition(anchor)
            restored.setPosition(end, QTextCursor.KeepAnchor)
            if restored.selectedText() == selection:
                self.setTextCursor(restored)
        if follow and not self.textCursor().hasSelection():
            tail = QTextCursor(self.document())
            tail.movePosition(QTextCursor.End)
            self.setTextCursor(tail)
        # Force the document layout before restoring a position after setHtml.
        self.document().documentLayout().documentSize()
        scroll.setValue(scroll.maximum() if follow else position)

    def setHtml(self, text: str) -> None:  # noqa: N802
        super().setHtml(text)
        self._card_fills.clear()
        for table in self.document().rootFrame().childFrames():
            if not isinstance(table, QTextTable) or table.rows() != 1 or table.columns() != 1:
                continue
            cell = table.cellAt(0, 0)
            fmt = cell.format()
            fill = fmt.background().color()
            if not fill.isValid() or not fill.alpha():
                continue
            self._card_fills[table.firstPosition()] = fill
            fmt.clearBackground()
            cell.setFormat(fmt)
        self.viewport().update()

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self.viewport())
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(Qt.NoPen)
        layout = self.document().documentLayout()
        for table in self.document().rootFrame().childFrames():
            color = self._card_fills.get(table.firstPosition())
            if color is None:
                continue
            rect = layout.frameBoundingRect(table).translated(
                -self.horizontalScrollBar().value(), -self.verticalScrollBar().value())
            rect.adjust(-10, -7, 7, -13)
            rect.setRight(min(rect.right(), self.viewport().width() - 4))
            if rect.intersects(QRectF(event.rect())):
                painter.setBrush(color)
                painter.drawRoundedRect(rect, 16, 16)
        painter.end()
        super().paintEvent(event)


class Backdrop(QWidget):
    """Фон окна: тёмная слива и мягкое фиолетовое сияние Aurora."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._scene_dim_target = 181
        self._motion_enabled = True
        self._phase = 0.0
        self._scene_dim = self._scene_dim_target
        self._scene = QPixmap(str(RESOURCE_DIR / "assets" / "aurora" / "scene.jpg"))
        self._scene_cache = QPixmap()
        self._scene_target = QSize()
        self._scene_strength = 1.0
        self._ambient_timer = QTimer(self)
        self._ambient_timer.setInterval(80)
        self._ambient_timer.timeout.connect(self._advance_ambient)

    def _sync_ambient(self) -> None:
        if not self._scene.isNull() and self._motion_enabled and self.isVisible():
            if not self._ambient_timer.isActive():
                self._ambient_timer.start()
        else:
            self._ambient_timer.stop()

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self._sync_ambient()

    def hideEvent(self, event) -> None:  # noqa: N802
        self._ambient_timer.stop()
        super().hideEvent(event)

    def set_scene_strength(self, percent: int) -> None:
        try:
            value = min(100, max(0, int(percent)))
        except (TypeError, ValueError, OverflowError):
            value = 100
        self._scene_strength = value / 100.0
        self.update()

    def set_ambient_motion(self, enabled: bool) -> None:
        self._motion_enabled = bool(enabled)
        if not self._motion_enabled:
            self._phase = 0.0
            self._scene_dim = self._scene_dim_target
        self._sync_ambient()
        self.update()

    def set_aurora_section(self, *, welcome: bool = False, dialogue: bool = False) -> None:
        # Keep the same artwork and animation phase across navigation. Dense
        # sections get a slightly darker scrim than the conversation.
        self._scene_dim_target = 0 if welcome else 181 if dialogue else 198
        if not self._motion_enabled or not self.isVisible():
            self._scene_dim = self._scene_dim_target
        self.update()

    def _advance_ambient(self) -> None:
        self._phase = (self._phase + 0.033) % math.tau
        target = self._scene_dim_target
        if self._scene_dim != target:
            self._scene_dim += min(36, max(-36, target - self._scene_dim))
            self.update()
            return
        # After a fade, only the moving light's footprint needs repainting.
        center, radius = self._glow_geometry(self.rect())
        radius += 4
        self.update(QRect(center.x() - radius, center.y() - radius, 2 * radius, 2 * radius))

    def _glow_geometry(self, rect) -> tuple[QPoint, int]:
        return (
            QPoint(int(rect.width() * .82 + math.sin(self._phase) * 24),
                   int(rect.height() * .58 + math.cos(self._phase) * 14)),
            max(180, int(rect.width() * .30)),
        )

    def paintEvent(self, event) -> None:  # noqa: N802
        p = QPainter(self)
        r = self.rect()
        if not self._scene.isNull():
            p.fillRect(r, QColor(BG0))
            area = r.adjusted(0, 52, 0, 0)
            # Fit and cache at source aspect ratio; the robot never stretches.
            target = self._scene.size().scaled(area.size(), Qt.KeepAspectRatio)
            if target != self._scene_target:
                self._scene_target = target
                self._scene_cache = self._scene.scaled(target, Qt.KeepAspectRatio, Qt.SmoothTransformation)
            x = area.right() + 1 - target.width()
            y = area.y() + (area.height() - target.height()) // 2
            if self._scene_strength:
                p.setOpacity(self._scene_strength)
                p.drawPixmap(x, y, self._scene_cache)
                p.setOpacity(1.0)
            # Only the glow drifts. The artwork and text remain stationary.
            glow = QRadialGradient(*self._glow_geometry(r))
            glow.setColorAt(0, QColor(192, 127, 232, 25 if self._scene_dim_target == 0 else 18))
            glow.setColorAt(1, QColor(192, 127, 232, 0))
            p.fillRect(r, glow)
            if self._scene_dim:
                p.fillRect(r, QColor(18, 12, 25, self._scene_dim))
            return
        p.fillRect(r, QColor(BG1))
        g1 = QRadialGradient(QPoint(int(r.width() * 0.82), int(r.height() * 0.04)),
                             max(240, int(r.width() * 0.58)))
        g1.setColorAt(0.0, QColor(168, 111, 208, 34))
        g1.setColorAt(1.0, QColor(168, 111, 208, 0))
        p.fillRect(r, g1)
        g2 = QRadialGradient(QPoint(int(r.width() * 0.08), int(r.height() * 0.96)),
                             max(200, int(r.width() * 0.48)))
        g2.setColorAt(0.0, QColor(121, 80, 162, 38))
        g2.setColorAt(1.0, QColor(121, 80, 162, 0))
        p.fillRect(r, g2)
        p.end()

class CursorGlow(QWidget):
    """Мягкий фоновый отсвет рядом с курсором в палитре Aurora."""

    def __init__(self, parent):
        super().__init__(parent)
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WA_NoSystemBackground, True)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self._d = 320
        self.setFixedSize(self._d, self._d)
        self._target = QPoint(0, 0)
        self._has_target = False
        self._timer = QTimer(self)
        self._timer.setInterval(16)
        self._timer.timeout.connect(self._tick)

    def retarget(self, gpos: QPoint) -> None:
        p = self.parentWidget().mapFromGlobal(gpos)
        self._target = QPoint(p.x() - self._d // 2, p.y() - self._d // 2)
        if not self._has_target:
            self._has_target = True
            self.move(self._target)
            self.show()
            self.raise_()
        if not self._timer.isActive():
            self._timer.start()

    def _tick(self) -> None:
        cur = self.pos()
        nxt = cur + (self._target - cur) * 0.3
        if (nxt - self._target).manhattanLength() <= 2:
            nxt = self._target
            self._timer.stop()
        self.move(nxt)
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        g = QRadialGradient(QPoint(self._d // 2, self._d // 2), self._d // 2)
        g.setColorAt(0.0, QColor(196, 154, 227, 28))
        g.setColorAt(0.45, QColor(121, 80, 162, 14))
        g.setColorAt(1.0, QColor(121, 80, 162, 0))
        p.fillRect(self.rect(), g)
        p.end()

class NotificationBubble(QWidget):
    """v0.9.2 «облачко у аватара» — разговорное уведомление (просьба хозяина).

    • всплывает У АВАТАРА, как облачко в комиксе, и ВИСИТ, пока сам не
      закроешь крестиком на краю облачка (никаких авто-скрытий);
    • живёт ОТДЕЛЬНЫМ окном: панель может быть свёрнута в трей — облачко
      всё равно на экране (раньше напоминание «просто пропадало»);
    • несколько уведомлений собираются стопкой (максимум 4, старые уходят);
    • облачко можно перетащить мышью, если оно заслоняет что-то важное;
    • v0.9.4: напоминание ОЗВУЧИВАЕТСЯ голосом (Speaker), а закрывается
      крестиком ИЛИ фразой «закрой напоминание» (голосом/в чате — ядро
      шлёт notify.close_all, панель тут же убирает облачка).
    """

    MAX_BUBBLES = 4
    _stack: list["NotificationBubble"] = []   # живые облачка (снизу вверх)

    def __init__(self, title: str, text: str, anchor: QPoint | None = None):
        super().__init__(None)     # топ-уровень: не прячется вместе с панелью
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint
                            | Qt.Tool)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self._anchor = QPoint(anchor) if anchor is not None else None
        self._w = 330
        self._drag_off: QPoint | None = None

        body = QWidget(self)
        body.setObjectName("bubbleBody")
        bv = QVBoxLayout(body)
        bv.setContentsMargins(16, 12, 40, 26)   # справа место под крестик, снизу под хвостик
        bv.setSpacing(4)
        self.lab_title = QLabel(str(title or "").strip())
        self.lab_title.setStyleSheet(
            "color:#e9e4ff; font-weight:700; font-size:14px; background:transparent;")
        self.lab_title.setWordWrap(True)
        self.lab_text = QLabel(text)
        self.lab_text.setStyleSheet(
            f"color:{TEXT1}; font-size:13px; background:transparent;")
        self.lab_text.setWordWrap(True)
        bv.addWidget(self.lab_title)
        if text and text != title:
            bv.addWidget(self.lab_text)

        self.btn_close = QPushButton("✕", body)
        self.btn_close.setCursor(Qt.PointingHandCursor)
        self.btn_close.setFixedSize(26, 26)
        self.btn_close.setToolTip("Закрыть (облачко висит, пока сам не закроешь)")
        self.btn_close.setStyleSheet(
            "QPushButton { color:#efdcff; background:rgba(168, 111, 208,0.16); "
            "border:1px solid rgba(216, 175, 244,0.38); border-radius:13px; font-size:12px; }"
            "QPushButton:hover { background:rgba(168, 111, 208,0.40); color:#ffffff; }")
        self.btn_close.clicked.connect(self.close)

        self.setFixedWidth(self._w)
        body.setFixedWidth(self._w)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(body)
        self.body = body

    # ---------------------------------------------------------------- показ
    @classmethod
    def show_notification(cls, title: str, text: str,
                          anchor: QPoint | None = None) -> "NotificationBubble":
        b = cls(title, text, anchor)
        cls._stack.append(b)
        # стопка: максимум MAX_BUBBLES, лишние (старые) закрываем
        while len(cls._stack) > cls.MAX_BUBBLES:
            old = cls._stack.pop(0)
            try:
                old.close()
            except Exception:
                pass
        b.show()                       # позиция — в showEvent (нужен размер)
        return b

    @classmethod
    def close_all(cls) -> None:
        for b in list(cls._stack):
            try:
                b.close()
            except Exception:
                pass
        cls._stack.clear()

    @classmethod
    def bubbles(cls) -> list["NotificationBubble"]:
        return list(cls._stack)

    # ------------------------------------------------------------ геометрия
    def _tail_point(self) -> QPoint:
        """Точка экрана, к которой тянется хвостик (аватар или угол)."""
        return self._anchor

    def _place(self) -> None:
        h = self.sizeHint().height()
        self.resize(self._w, max(84, h))
        scr = None
        try:
            from PySide6.QtWidgets import QApplication
            scr = QApplication.screenAt(self._anchor) if self._anchor else None
            if scr is None:
                scr = QApplication.primaryScreen()
            geo = scr.availableGeometry()
        except Exception:
            geo = None
        # стопка: каждое следующее облачко — НАД предыдущим (не перекрываются)
        try:
            idx = NotificationBubble._stack.index(self)
        except ValueError:
            idx = 0
        shift = idx * (self.height() + 8)
        if self._anchor is not None and geo is not None:
            # облачко слева от аватара, хвостик — к его верхней части
            x = self._anchor.x() - self._w - 14
            y = self._anchor.y() + 26 - shift
            x = max(geo.left() + 8, min(x, geo.right() - self._w - 8))
            y = max(geo.top() + 8, min(y, geo.bottom() - self.height() - 8))
        elif geo is not None:
            x = geo.right() - self._w - 20
            y = geo.bottom() - self.height() - 48 - shift
            y = max(geo.top() + 8, y)
        else:
            x, y = 100, 100
        self.move(x, y)
        self.btn_close.move(self._w - 32, 8)
        self.raise_()

    def showEvent(self, event) -> None:  # noqa: N802
        self._place()
        super().showEvent(event)

    def _restack(self) -> None:
        """После закрытия одного облачка остальные уплотняются вниз."""
        for b in self._stack:
            b._place()

    # ------------------------------------------------------------ поведение
    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.LeftButton:
            self._drag_off = event.globalPosition().toPoint() - self.pos()

    def mouseMoveEvent(self, event) -> None:
        if self._drag_off is not None:
            self.move(event.globalPosition().toPoint() - self._drag_off)

    def mouseReleaseEvent(self, event) -> None:
        self._drag_off = None

    def closeEvent(self, event) -> None:  # noqa: N802
        if self in NotificationBubble._stack:
            NotificationBubble._stack.remove(self)
            self._restack()
        super().closeEvent(event)

    # ------------------------------------------------------------ отрисовка
    def paintEvent(self, event) -> None:  # noqa: N802
        """Скруглённое облачко с хвостиком к аватару — Spatial Obsidian & Cyan."""
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        body = QRectF(0.5, 0.5, self._w - 1, self.height() - 22)
        path = QPainterPath()
        path.addRoundedRect(body, 14, 14)
        # хвостик вправо-вниз — к аватару (или просто вниз, если якоря нет)
        tip_x, tip_y = self._w - 46, self.height() - 2
        tail = QPainterPath()
        tail.moveTo(self._w - 78, self.height() - 24)
        tail.lineTo(tip_x, tip_y)
        tail.lineTo(self._w - 40, self.height() - 20)
        tail.closeSubpath()
        for pp in (path, tail):
            p.fillPath(pp, QColor(BG2))
        p.setPen(QPen(QColor(196, 154, 227, 96), 1.2))
        p.drawPath(path)
        p.drawLine(QPointF(self._w - 78, self.height() - 24),
                   QPointF(tip_x, tip_y))
        p.drawLine(QPointF(tip_x, tip_y),
                   QPointF(self._w - 40, self.height() - 20))
        p.end()

class TitleBar(QFrame):
    """Шапка окна Spatial Shell: эмблема-сфера, центрированный глобальный поиск, Страж, окна."""

    def __init__(self, panel: QWidget):
        super().__init__(panel)
        self.setObjectName("titlebar")
        self.setFixedHeight(80)
        self.panel = panel

        rows = QVBoxLayout(self)
        rows.setContentsMargins(16, 6, 12, 6)
        rows.setSpacing(4)
        h = QHBoxLayout()
        h.setSpacing(6)
        rows.addLayout(h)
        self.primary_row = h
        self.utility_bar = QWidget()
        self.utility_row = QHBoxLayout(self.utility_bar)
        self.utility_row.setContentsMargins(0, 0, 0, 0)
        self.utility_row.setSpacing(6)
        rows.addWidget(self.utility_bar)

        self.start_btn = QPushButton()
        self.start_btn.setObjectName("auroraStart")
        start_icon = _icons.qicon("sparkle", 24, "#dfb8f9")
        if start_icon is not None:
            self.start_btn.setIcon(start_icon)
        else:
            self.start_btn.setText("✧")
        self.start_btn.setIconSize(QSize(24, 24))
        self.start_btn.setFixedSize(30, 30)
        self.start_btn.setCursor(Qt.PointingHandCursor)
        self.start_btn.setStyleSheet(
            "QPushButton { color: #dfb8f9; font-size: 28px; border: 1px solid transparent; "
            "border-radius: 6px; background: transparent; padding: 0; }"
            "QPushButton:hover, QPushButton:focus { border-color: #b78de0; }")
        start_text = i18nmod.tr("aurora.start", getattr(panel, "_ui_lang", "ru"))
        self.start_btn.setToolTip(f"{start_text} (Ctrl+0)")
        self.start_btn.setAccessibleName(start_text)
        self.start_btn.clicked.connect(panel._focus_aurora_start)
        h.addWidget(self.start_btn)
        brand = QLabel(APP_NAME)
        brand.setObjectName("brand")
        h.addWidget(brand)
        sub = QLabel("AI OS")
        sub.setObjectName("brandSub")
        self.sub = sub
        h.addWidget(sub)
        h.addStretch(1)
        sub.hide()  # Decorative subtitle; give the operational controls the space.

        self.search = QLineEdit()
        self.search.setObjectName("search")
        self.search.setPlaceholderText("⌘  Быстрый поиск по Ною…      Ctrl+K")
        self.search.setMinimumWidth(88)
        self.search.setMaximumWidth(440)
        self.search.setToolTip(self.search.placeholderText())
        self.search.setAccessibleName(self.search.placeholderText())
        self.search.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._on_search)
        self.search.returnPressed.connect(self._on_search_go)
        self.search.installEventFilter(self)
        self.utility_row.addWidget(self.search, 1)
        self.utility_row.addStretch(2)

        try:
            _n_hosts = len(supervisor_mod.get_allowed_hosts())
        except Exception:
            _n_hosts = 0
        self.status_pill = QPushButton("● Готов")
        self.status_pill.setObjectName("headerStatusPill")
        self.status_pill.setCursor(Qt.PointingHandCursor)
        self.status_pill.setToolTip("Текущее состояние Ноя (клик откроет Диалог)")
        self.status_pill.clicked.connect(lambda: panel._switch_page(panel.PAGE_CHAT))
        h.addWidget(self.status_pill)

        self.guard_btn = QPushButton(f"Страж: {_n_hosts}")
        self.guard_btn.setObjectName("guardBadge")
        _g_ic = _qicon("shield")
        if _g_ic is not None:
            self.guard_btn.setIcon(_g_ic)
            self.guard_btn.setIconSize(QSize(14, 14))
        self.guard_btn.setCursor(Qt.PointingHandCursor)
        self.guard_btn.setToolTip("Открыть раздел «Безопасность» и белые списки Стража")
        self.guard_btn.clicked.connect(lambda: panel._switch_page(panel.PAGE_SECURITY))
        self.utility_row.addWidget(self.guard_btn)

        self.viewer_btn = QPushButton("")
        self.viewer_btn.setObjectName("viewer_open_btn")
        _v_ic = _qicon("eye")
        if _v_ic is not None:
            self.viewer_btn.setIcon(_v_ic)
            self.viewer_btn.setIconSize(QSize(15, 15))
        else:
            self.viewer_btn.setText("👁")
        self.viewer_btn.setCursor(Qt.PointingHandCursor)
        self.viewer_btn.setFixedSize(34, 30)
        self.viewer_btn.setToolTip(
            "Интерактивный просмотр отчётов, Diff и визуальная разметка скриншота (Ctrl+Shift+V)"
        )
        self.viewer_btn.clicked.connect(lambda: panel._open_review_viewer())
        h.addWidget(self.viewer_btn)

        self.help_btn = QPushButton("?")
        self.help_btn.setObjectName("help_mode_btn")
        self.help_btn.setCheckable(True)
        self.help_btn.setCursor(Qt.PointingHandCursor)
        self.help_btn.setFixedSize(32, 30)
        self.help_btn.setToolTip(
            "Режим подсказок по экрану: клик по любой кнопке объяснит её (Ctrl+Shift+/)"
        )
        self.help_btn.clicked.connect(panel._toggle_help_mode)
        h.addWidget(self.help_btn)

        for text, icon_name, label, cb, name in (
            ("—", "window-minimize", "aurora.window_minimize", panel.showMinimized, "wbtn"),
            ("□", "window-maximize", "aurora.window_maximize", panel._toggle_maximize, "wbtn"),
            ("✕", "close", "aurora.window_close", panel._on_title_close, "wbtnClose"),
        ):
            b = QPushButton(text)
            icon = _icons.qicon(icon_name, 15)
            if icon is not None:
                b.setText("")
                b.setIcon(icon)
                b.setIconSize(QSize(15, 15))
            translated = panel._aurora_text(label)
            b.setAccessibleName(translated)
            b.setToolTip(translated)
            panel._reg_i18n(b, label, "accessible")
            panel._reg_i18n(b, label, "tooltip")
            b.setObjectName(name)
            b.setCursor(Qt.PointingHandCursor)
            b.setFixedSize(36, 30)
            b.clicked.connect(cb)
            h.addWidget(b)

        self.popup = QListWidget(panel)
        self.popup.setObjectName("searchPop")
        self.popup.setFocusPolicy(Qt.NoFocus)
        self.popup.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.popup.setTextElideMode(Qt.ElideRight)
        self.popup.hide()
        self.popup.itemClicked.connect(self._on_pick)

    def set_aurora_landing(self, landing: bool) -> None:
        self.utility_bar.setVisible(not landing)
        scale = max(.8, min(1.4, self.panel._ui_scale / 100))
        self.setFixedHeight(round((52 if landing else 80) * scale))
        self.viewer_btn.setVisible(not landing)
        self.help_btn.setVisible(not landing)
        if landing:
            self.popup.hide()

    # ---- ресайз-края: курсор и перетаскивание окна за шапку
    def eventFilter(self, obj, ev) -> bool:  # noqa: N802
        if obj is self.search and ev.type() == QEvent.FocusIn:
            self._on_search(self.search.text())
        if obj is self.search and ev.type() == QEvent.FocusOut:
            # Mouse clicks in the non-activating list must reach itemClicked.
            QTimer.singleShot(0, self._hide_unfocused_search)
        if obj is self.search and ev.type() == QEvent.KeyPress:
            if ev.key() == Qt.Key_Escape and self.popup.isVisible():
                self.popup.hide()
                return True
            if ev.key() in (Qt.Key_Up, Qt.Key_Down):
                if not self.popup.isVisible():
                    self._on_search(self.search.text())
                elif self.popup.currentRow() >= 0:
                    step = 1 if ev.key() == Qt.Key_Down else -1
                    self.popup.setCurrentRow((self.popup.currentRow() + step) % self.popup.count())
                return True
        return super().eventFilter(obj, ev)

    def mousePressEvent(self, ev) -> None:  # noqa: N802
        if ev.button() == Qt.LeftButton:
            handle = self.window().windowHandle()
            if handle is not None:
                handle.startSystemMove()
        super().mousePressEvent(ev)

    def mouseDoubleClickEvent(self, ev) -> None:  # noqa: N802
        self.panel._toggle_maximize()

    def resizeEvent(self, ev) -> None:  # noqa: N802
        super().resizeEvent(ev)
        if getattr(self, "sub", None) is not None:
            self.sub.setVisible(self.width() >= 900)

    def _hide_unfocused_search(self) -> None:
        if not self.search.hasFocus():
            self.popup.hide()

    def _matches(self, query: str):
        from noah.ui.aurora_search import match_score, split_scope

        p = self.panel
        scope, query = split_scope(query)
        scored = []

        def add(title, icon, callback, *aliases, label=None):
            score = match_score(query, title, *aliases) if query else 1
            if score:
                scored.append((score, label or title, icon, callback))

        if scope in (None, "workflow"):
            for key, icon, callback in p._aurora_search_routes():
                add(p._aurora_text(key), icon, callback, i18nmod.tr(key, "en"))
        if scope == "page" or (scope is None and query):
            for idx, label in p.PAGE_LABELS:
                key = p._PAGE_I18N_KEYS.get(idx)
                title = p._aurora_text(key) if key else label
                add(title, "list", lambda idx=idx: p._switch_page(idx), label,
                    i18nmod.tr(key, "en") if key else "")
        if scope == "session" or (scope is None and query):
            for sid, session in p._sessions.items():
                title = str(session.get("title") or p._aurora_text("nav.chat"))
                add(title, "chat", lambda sid=sid: p._open_session_by_id(sid) if sid in p._sessions else None,
                    label=f"{p._aurora_text('nav.chat')} · {title}")
        if scope == "action" or (scope is None and query):
            for action in p._actions_cache:
                name = str(action.get("name") or "")
                description = str(action.get("description") or "")
                if name:
                    add(name, "zap", lambda name=name: p._inspect_action_from_search(name),
                        description, label=f"{name} · {description}" if description else name)
        scored.sort(key=lambda row: -row[0])
        return [(title, icon, callback) for _, title, icon, callback in scored[:30]]

    def _on_search(self, text: str) -> None:
        if not self.search.isVisible():
            return
        found = self._matches(text)
        self.popup.clear()
        for title, icon_name, callback in found:
            icon = _qicon(icon_name)
            row = QListWidgetItem(icon, title) if icon is not None else QListWidgetItem(title)
            row.setToolTip(title)
            row.setData(Qt.UserRole, callback)
            self.popup.addItem(row)
        if found:
            self.popup.setCurrentRow(0)
        else:
            row = QListWidgetItem(self.panel._aurora_text("settings.search.empty"))
            row.setFlags(Qt.ItemIsEnabled)
            self.popup.addItem(row)
        anchor = self.search.mapTo(self.panel, QPoint(0, self.search.height()))
        bounds = self.panel.rect()
        row_height = max(1, self.popup.sizeHintForRow(0))
        width = min(bounds.width(), max(self.search.width(), round(420 * self.panel._ui_scale / 100)))
        below = bounds.bottom() - anchor.y() - 6
        above = anchor.y() - self.search.height() - bounds.top() - 6
        height = min(8, self.popup.count()) * row_height + 8
        open_above = below < height and above > below
        height = max(1, min(height, above if open_above else below))
        self.popup.setFixedSize(width, height)
        self.popup.move(max(bounds.left(), min(anchor.x(), bounds.right() - width + 1)),
                        anchor.y() - self.search.height() - 6 - height if open_above else anchor.y() + 6)
        self.popup.raise_()
        self.popup.show()

    def _on_search_go(self) -> None:
        if self.popup.isVisible():
            self._on_pick(self.popup.currentItem())
        else:
            self._on_search(self.search.text())

    def _on_pick(self, item: QListWidgetItem | None) -> None:
        callback = item.data(Qt.UserRole) if item is not None else None
        if not callable(callback):
            return
        self.search.blockSignals(True)
        try:
            self.search.clear()
        finally:
            self.search.blockSignals(False)
        self.popup.hide()
        callback()

class _KeyTestWorker(QObject):
    """Фоновая проверка API-ключа (кнопка «Проверить» в настройках).

    Работает в обычном потоке Python, результат возвращает сигналом —
    QMessageBox показывается только в GUI-потоке. Если Ной сам опознал
    платформу/модель и починил поля — в третьей части отчёта приходит fix.
    """
    done = Signal(str, str)  # tag, "kind|отчёт|fix_json"

    def __init__(self, tag: str, provider: str, api_key: str,
                 model: str = "", base_url: str = ""):
        super().__init__()
        self.tag, self.provider = tag, provider
        self.api_key, self.model, self.base_url = api_key, model, base_url

    def run(self) -> None:
        if str(self.provider or "").strip().lower() == "llamacpp":
            try:
                from noah import llama_server
                from noah.brains.llamacpp import LlamaCppProvider
                base = (self.base_url or "").strip() or f"http://127.0.0.1:{llama_server.DEFAULT_SELFDEV_PORT}"
                p = LlamaCppProvider(base_url=base, model=self.model or "auto", role=self.tag or "main")
                models = p._get_available_models()
                b = llama_server.find_server_binary()
                if models:
                    self.done.emit(self.tag, f"ok|Локальный llama-server на {base} доступен. Модели: {', '.join(models[:4])}|{{}}")
                elif b is not None:
                    fl = llama_server.detect_flavor(b)
                    self.done.emit(self.tag, f"ok|Бинарник llama-server найден ({fl}: {b.name}). Сервер запустится автоматически при обращении роли «{self.tag}».|{{}}")
                else:
                    self.done.emit(self.tag, "warn|llama-server не скачан. Нажмите «Скачать PrismML» в разделе «Локальный мозг» или используйте Ollama.|{}")
            except Exception as exc:
                self.done.emit(self.tag, f"err|Ошибка проверки llama.cpp: {exc}|{{}}")
            return
        from noah.brains.openai_cloud import test_connection
        kind, msg, fix = test_connection(self.provider, self.api_key,
                                         self.model, self.base_url)
        try:
            fix_s = json.dumps(fix or {}, ensure_ascii=False)
        except Exception:
            fix_s = "{}"
        self.done.emit(self.tag, f"{kind}|{msg}|{fix_s}")

class _ModelPickWorker(QObject):
    """Фоновый подбор модели: спрашивает у API список моделей (GET /models)
    и подставляет бесплатную (flash / :free / llama). Кнопка «Подобрать»."""
    done = Signal(str, str)  # tag, "kind|модель|инфо"

    def __init__(self, tag: str, provider: str, api_key: str, base_url: str = ""):
        super().__init__()
        self.tag, self.provider = tag, provider
        self.api_key, self.base_url = api_key, base_url

    def run(self) -> None:
        if str(self.provider or "").strip().lower() == "llamacpp":
            try:
                from noah import modelstore
                inst = modelstore.installed_models()
                if inst:
                    m = inst[0].model_id
                    self.done.emit(self.tag, f"ok|{m}|установлена локальная GGUF-модель ({len(inst)} шт.)")
                    return
                rec = modelstore.recommend()
                m = rec[0][0].id if rec else "bonsai-2.5-27b-q2"
                self.done.emit(self.tag, f"ok|{m}|рекомендованная GGUF-модель (до 8 ГБ VRAM / RAM offload)")
            except Exception as exc:
                self.done.emit(self.tag, f"warn|bonsai-2.5-27b-q2|локальный подбор ({exc})")
            return
        from noah.brains.openai_cloud import (fetch_models, pick_free_model,
                                              PRESETS, FREE_MODEL_CHAINS)
        ids, err = fetch_models(self.provider, self.api_key, self.base_url)
        if ids:
            m = pick_free_model(ids, self.provider) or ""
            self.done.emit(self.tag, f"ok|{m}|в списке API — {len(ids)} моделей")
            return
        m = (FREE_MODEL_CHAINS.get(self.provider)
             or [PRESETS.get(self.provider, {}).get("default_model", "")])[0]
        self.done.emit(self.tag,
                       f"warn|{m}|список моделей получить не удалось ({err}); "
                       "подставил бесплатную из встроенного списка")

class BusBridge(QObject):
    got = Signal(object)

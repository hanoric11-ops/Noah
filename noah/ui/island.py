"""Плавающий «Островок» Ноя (clean-room, Блок 1).

Состоит из двух чётко разделённых слоёв:
  1. IslandModel — чистая Python-модель приоритета состояний, форматирования и
     акцентов (работает и тестируется в headless-режиме без Qt/libGL).
  2. NoahIsland(QWidget) — компактная стеклянная капсула поверх окон у верхнего
     края экрана (ленивая сборка Qt-класса), которая раскрывается при наведении
     или клике и даёт быстрые действия (микрофон, медиа, напоминания, панель).
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field


@dataclass
class IslandModel:
    """Приоритизатор отображаемого состояния Островка (без зависимости от Qt)."""

    core_state: str = "idle"          # idle | listening | thinking | acting | speaking | waiting_confirm | offline
    detail: str = ""
    voice_partial: str = ""
    tool_name: str = ""
    wake_enabled: bool = True
    media: dict = field(default_factory=dict)
    upcoming_reminder: dict | None = None
    alert_title: str = ""
    alert_text: str = ""
    alert_expires_ts: float = 0.0
    user_name: str = ""

    def set_core_state(self, state: str, detail: str = "") -> None:
        self.core_state = str(state or "idle").strip().lower() or "idle"
        self.detail = str(detail or "").strip()
        if self.core_state == "idle":
            self.voice_partial = ""
            self.tool_name = ""

    def set_voice_partial(self, text: str) -> None:
        self.voice_partial = str(text or "").strip()
        if self.voice_partial and self.core_state == "idle":
            self.core_state = "listening"

    def set_media(self, media: dict | None) -> None:
        self.media = dict(media) if isinstance(media, dict) else {}

    def set_reminders(self, items: list[dict] | None) -> None:
        if not items:
            self.upcoming_reminder = None
            return
        ordered = sorted(
            (r for r in items if isinstance(r, dict)),
            key=lambda r: float(r.get("due_ts") or 0.0),
        )
        self.upcoming_reminder = dict(ordered[0]) if ordered else None

    def push_alert(self, title: str, text: str, ttl_sec: float = 12.0, now: float | None = None) -> None:
        cur = time.monotonic() if now is None else float(now)
        self.alert_title = str(title or "Ной").strip()
        self.alert_text = str(text or "").strip()
        self.alert_expires_ts = cur + max(2.0, float(ttl_sec))

    def clear_alert(self) -> None:
        self.alert_title = ""
        self.alert_text = ""
        self.alert_expires_ts = 0.0

    def compute_display(self, now: float | None = None) -> dict:
        """Рассчитать текущий компактный/расширенный вид по приоритетам."""
        cur = time.monotonic() if now is None else float(now)
        media_playing = bool(self.media.get("playing"))
        media_title = str(self.media.get("title") or "").strip()
        media_artist = str(self.media.get("artist") or "").strip()
        media_track = f"{media_artist} — {media_title}" if (media_artist and media_title) else (media_title or "Музыка")

        # 1. Подтверждение действия или срочное уведомление
        if self.core_state == "waiting_confirm":
            return {
                "mode": "alert",
                "badge": "⚠",
                "title": "Жду подтверждения",
                "subtitle": self.detail or "Откройте панель для выбора",
                "accent": "#F59E0B",
                "show_media_controls": media_playing,
                "reminder_id": None,
            }

        if self.alert_text and cur < float(self.alert_expires_ts or 0.0):
            return {
                "mode": "alert",
                "badge": "🔔",
                "title": self.alert_title or "Уведомление",
                "subtitle": self.alert_text[:90],
                "accent": "#F59E0B",
                "show_media_controls": media_playing,
                "reminder_id": None,
            }

        # 2. Голос / работа агента
        if self.core_state == "listening" or self.voice_partial:
            sub = self.voice_partial or self.detail or "Слушаю команду…"
            return {
                "mode": "voice",
                "badge": "🎤",
                "title": "Слушаю",
                "subtitle": sub[:80],
                "accent": "#10B981",
                "show_media_controls": media_playing,
                "reminder_id": None,
            }

        if self.core_state in ("thinking", "acting", "speaking"):
            labels = {
                "thinking": ("🧠", "Думаю…", "#8B5CF6"),
                "acting": ("⚙", f"Выполняю: {self.tool_name}" if self.tool_name else "Выполняю…", "#38BDF8"),
                "speaking": ("🔊", "Отвечаю голосом", "#2DD4BF"),
            }
            badge, title, accent = labels[self.core_state]
            return {
                "mode": "working",
                "badge": badge,
                "title": title,
                "subtitle": (self.detail or "Работаю над запросом")[:85],
                "accent": accent,
                "show_media_controls": media_playing,
                "reminder_id": None,
            }

        # 3. Активный медиа-трек
        if media_playing:
            return {
                "mode": "media",
                "badge": "♪",
                "title": media_track[:46],
                "subtitle": str(self.media.get("source_app") or "Сейчас играет")[:60],
                "accent": "#2DD4BF",
                "show_media_controls": True,
                "reminder_id": None,
            }

        # 4. Ближайшее напоминание
        if isinstance(self.upcoming_reminder, dict) and self.upcoming_reminder.get("text"):
            due_ts = float(self.upcoming_reminder.get("due_ts") or 0.0)
            when = time.strftime("%H:%M", time.localtime(due_ts)) if due_ts > 0 else "скоро"
            rtext = str(self.upcoming_reminder.get("text") or "").strip()
            rid = self.upcoming_reminder.get("id")
            return {
                "mode": "reminder",
                "badge": "⏰",
                "title": f"{when} · {rtext[:36]}",
                "subtitle": f"Напоминание: {rtext[:80]}",
                "accent": "#A78BFA",
                "show_media_controls": False,
                "reminder_id": int(rid) if rid is not None else None,
            }

        # 5. Спокойный режим
        mic_label = "Уши включены" if self.wake_enabled else "Уши выключены"
        return {
            "mode": "idle",
            "badge": "✦",
            "title": "Ной · Готов",
            "subtitle": f"{mic_label} · Нажмите, чтобы открыть панель",
            "accent": "#7C5CFF",
            "show_media_controls": False,
            "reminder_id": None,
        }


def create_island_widget(parent=None):
    """Создать PySide6-виджет плавающего Островка (ленивый импорт Qt)."""
    from PySide6.QtCore import QPoint, QRectF, Qt, QTimer, Signal
    from PySide6.QtGui import QColor, QCursor, QFont, QPainter, QPainterPath, QPen
    from PySide6.QtWidgets import QApplication, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

    class _NoahIslandWidget(QWidget):
        open_panel_requested = Signal()
        mic_toggle_requested = Signal()
        media_command_requested = Signal(str)
        reminder_done_requested = Signal(int)
        hide_requested = Signal()

        _COMPACT_W = 248
        _COMPACT_H = 36
        _EXPANDED_W = 396
        _EXPANDED_H = 78

        def __init__(self, p=None) -> None:
            super().__init__(p)
            self.model = IslandModel()
            self._expanded = False
            self._accent = "#7C5CFF"
            self._dragging = False
            self._moved = False
            self._drag_offset = QPoint(0, 0)
            self._user_offset_x = 0
            self._current_rem_id: int | None = None

            self.setWindowFlags(
                Qt.FramelessWindowHint
                | Qt.WindowStaysOnTopHint
                | Qt.Tool
                | Qt.WindowDoesNotAcceptFocus
            )
            self.setAttribute(Qt.WA_TranslucentBackground, True)
            self.setAttribute(Qt.WA_ShowWithoutActivating, True)
            self.setMouseTracking(True)
            self.setFixedSize(self._COMPACT_W, self._COMPACT_H)

            root = QVBoxLayout(self)
            root.setContentsMargins(14, 6, 14, 6)
            root.setSpacing(4)

            top_row = QHBoxLayout()
            top_row.setContentsMargins(0, 0, 0, 0)
            top_row.setSpacing(7)

            self._badge_lbl = QLabel("✦")
            self._badge_lbl.setFixedWidth(18)
            self._badge_lbl.setAlignment(Qt.AlignCenter)
            f_badge = QFont()
            f_badge.setPointSize(10)
            f_badge.setBold(True)
            self._badge_lbl.setFont(f_badge)

            self._title_lbl = QLabel("Ной · Готов")
            f_title = QFont()
            f_title.setPointSize(9)
            f_title.setBold(True)
            self._title_lbl.setFont(f_title)
            self._title_lbl.setStyleSheet("color: #F4F6FF; background: transparent;")

            self._btn_mic = QPushButton("🎤")
            self._btn_mic.setFixedSize(24, 22)
            self._btn_mic.setCursor(Qt.PointingHandCursor)
            self._btn_mic.setToolTip("Включить / выключить микрофон (Уши)")
            self._btn_mic.clicked.connect(self.mic_toggle_requested.emit)

            self._btn_open = QPushButton("⌘")
            self._btn_open.setFixedSize(24, 22)
            self._btn_open.setCursor(Qt.PointingHandCursor)
            self._btn_open.setToolTip("Открыть окно Ноя")
            self._btn_open.clicked.connect(self.open_panel_requested.emit)

            self._btn_style_small(self._btn_mic)
            self._btn_style_small(self._btn_open)

            top_row.addWidget(self._badge_lbl)
            top_row.addWidget(self._title_lbl, 1)
            top_row.addWidget(self._btn_mic)
            top_row.addWidget(self._btn_open)
            root.addLayout(top_row)

            self._extra_row = QWidget(self)
            extra = QHBoxLayout(self._extra_row)
            extra.setContentsMargins(0, 0, 0, 0)
            extra.setSpacing(6)

            self._sub_lbl = QLabel("")
            self._sub_lbl.setStyleSheet("color: #A5B0D6; font-size: 11px; background: transparent;")

            self._btn_prev = QPushButton("⏮")
            self._btn_play = QPushButton("⏯")
            self._btn_next = QPushButton("⏭")
            self._btn_done = QPushButton("✓")
            self._btn_hide = QPushButton("✕")
            for b in (self._btn_prev, self._btn_play, self._btn_next, self._btn_done, self._btn_hide):
                b.setFixedSize(24, 22)
                b.setCursor(Qt.PointingHandCursor)
                self._btn_style_small(b)

            self._btn_prev.setToolTip("Предыдущий трек")
            self._btn_play.setToolTip("Пауза / продолжить")
            self._btn_next.setToolTip("Следующий трек")
            self._btn_done.setToolTip("Отметить напоминание выполненным")
            self._btn_hide.setToolTip("Скрыть Островок")

            self._btn_prev.clicked.connect(lambda: self.media_command_requested.emit("prev"))
            self._btn_play.clicked.connect(lambda: self.media_command_requested.emit("play_pause"))
            self._btn_next.clicked.connect(lambda: self.media_command_requested.emit("next"))
            self._btn_done.clicked.connect(self._on_done_clicked)
            self._btn_hide.clicked.connect(self.hide_requested.emit)

            extra.addWidget(self._sub_lbl, 1)
            extra.addWidget(self._btn_prev)
            extra.addWidget(self._btn_play)
            extra.addWidget(self._btn_next)
            extra.addWidget(self._btn_done)
            extra.addWidget(self._btn_hide)
            self._extra_row.hide()
            root.addWidget(self._extra_row)

            self._collapse_timer = QTimer(self)
            self._collapse_timer.setSingleShot(True)
            self._collapse_timer.setInterval(450)
            self._collapse_timer.timeout.connect(self._maybe_collapse)

            self._tick_timer = QTimer(self)
            self._tick_timer.setInterval(2000)
            self._tick_timer.timeout.connect(self.refresh_display)
            self._tick_timer.start()

            self.place_default()
            self.refresh_display()

        @staticmethod
        def _btn_style_small(btn: QPushButton) -> None:
            btn.setStyleSheet(
                "QPushButton { background: rgba(255,255,255,0.08); color: #E8ECFF; "
                "border: 1px solid rgba(255,255,255,0.14); border-radius: 10px; font-size: 11px; }"
                "QPushButton:hover { background: rgba(124,92,255,0.38); border-color: #9D86FF; }"
            )

        def _on_done_clicked(self) -> None:
            if self._current_rem_id is not None:
                self.reminder_done_requested.emit(int(self._current_rem_id))

        def place_default(self) -> None:
            screen = QApplication.primaryScreen()
            if screen is None:
                return
            geo = screen.availableGeometry()
            x = geo.x() + (geo.width() - self.width()) // 2 + self._user_offset_x
            x = max(geo.x() + 12, min(geo.right() - self.width() - 12, x))
            y = geo.y() + 8
            self.move(x, y)

        def _set_expanded(self, expanded: bool) -> None:
            if self._expanded == expanded:
                return
            self._expanded = expanded
            w = self._EXPANDED_W if expanded else self._COMPACT_W
            h = self._EXPANDED_H if expanded else self._COMPACT_H
            self.setFixedSize(w, h)
            self._extra_row.setVisible(expanded)
            self.place_default()
            self.update()

        def _maybe_collapse(self) -> None:
            if not self.rect().contains(self.mapFromGlobal(QCursor.pos())):
                self._set_expanded(False)

        def refresh_display(self) -> None:
            d = self.model.compute_display()
            self._accent = str(d.get("accent") or "#7C5CFF")
            self._current_rem_id = d.get("reminder_id")
            self._badge_lbl.setText(str(d.get("badge") or "✦"))
            self._badge_lbl.setStyleSheet(f"color: {self._accent}; background: transparent;")
            self._title_lbl.setText(str(d.get("title") or "Ной"))
            self._sub_lbl.setText(str(d.get("subtitle") or ""))

            show_media = bool(d.get("show_media_controls")) or self._expanded
            self._btn_prev.setVisible(show_media)
            self._btn_play.setVisible(show_media)
            self._btn_next.setVisible(show_media)
            self._btn_done.setVisible(self._current_rem_id is not None)
            self._btn_mic.setStyleSheet(
                "QPushButton { background: rgba(16,185,129,0.28); color: #ECFDF5; "
                "border: 1px solid rgba(16,185,129,0.55); border-radius: 10px; font-size: 11px; }"
                if self.model.wake_enabled else
                "QPushButton { background: rgba(255,255,255,0.08); color: #9CA3AF; "
                "border: 1px solid rgba(255,255,255,0.12); border-radius: 10px; font-size: 11px; }"
            )
            self.update()

        def enterEvent(self, event) -> None:  # noqa: N802
            self._collapse_timer.stop()
            self._set_expanded(True)
            super().enterEvent(event)

        def leaveEvent(self, event) -> None:  # noqa: N802
            self._collapse_timer.start()
            super().leaveEvent(event)

        def mousePressEvent(self, event) -> None:  # noqa: N802
            if event.button() == Qt.LeftButton:
                self._dragging = True
                self._moved = False
                self._drag_offset = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
                event.accept()
                return
            super().mousePressEvent(event)

        def mouseMoveEvent(self, event) -> None:  # noqa: N802
            if self._dragging and (event.buttons() & Qt.LeftButton):
                pos = event.globalPosition().toPoint() - self._drag_offset
                screen = QApplication.primaryScreen()
                if screen is not None:
                    geo = screen.availableGeometry()
                    center_x = geo.x() + (geo.width() - self.width()) // 2
                    self._user_offset_x = pos.x() - center_x
                self.move(pos.x(), max(8, pos.y()))
                self._moved = True
                event.accept()
                return
            super().mouseMoveEvent(event)

        def mouseReleaseEvent(self, event) -> None:  # noqa: N802
            if event.button() == Qt.LeftButton and self._dragging:
                self._dragging = False
                if not self._moved:
                    self._set_expanded(not self._expanded)
                event.accept()
                return
            super().mouseReleaseEvent(event)

        def closeEvent(self, event) -> None:  # noqa: N802
            for t in (getattr(self, "_tick_timer", None), getattr(self, "_collapse_timer", None)):
                if t is not None:
                    try:
                        t.stop()
                    except Exception:
                        pass
            super().closeEvent(event)

        def paintEvent(self, event) -> None:  # noqa: N802
            p = QPainter(self)
            p.setRenderHint(QPainter.Antialiasing, True)
            rect = QRectF(self.rect()).adjusted(1.5, 1.5, -1.5, -1.5)
            path = QPainterPath()
            radius = rect.height() / 2.0 if not self._expanded else 22.0
            path.addRoundedRect(rect, radius, radius)

            p.fillPath(path, QColor(13, 16, 33, 232))
            ac = QColor(self._accent)
            ac.setAlpha(155)
            p.setPen(QPen(ac, 1.25))
            p.drawPath(path)

    return _NoahIslandWidget(parent)

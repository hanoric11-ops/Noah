"""Интерактивный режим просмотра, визуальной разметки и подсказок Ноя.

Содержит UI-компоненты, вдохновлённые режимами просмотра и взаимодействия dev-3.0
(Apache-2.0), адаптированные под PySide6 и интерфейс Ноя:
  1. ``InteractiveReviewViewer`` — просмотр HTML-отчётов/артефактов, Diff, Markdown
     и исходников с поиском (``Ctrl+F``), переключением темы и масштаба,
     упаковкой в ZIP и инлайн-ревью по выделению текста (``C`` → отправка
     замечаний Ною в чат по ``Ctrl+Enter``).
  2. ``AnnotatableImageCanvas`` — визуальный холст для скриншотов и картинок
     с инструментами ``Точка (P)``, ``Область (B)``, ``Стрелка (A)``, нумерацией
     маркеров, подписями и экспортом размеченного PNG прямо в чат Ноя.
  3. ``ShortcutCheatsheetDialog`` (``Ctrl+/``) — таблица горячих клавиш Ноя
     с живым поиском.
  4. ``ScreenHelpController`` (``Ctrl+Shift+/`` или кнопка ``?``) — режим
     интерактивных подсказок: перехватывает клик по любому элементу окна и
     объясняет простым языком, что это за элемент и какая у него клавиша.
"""
from __future__ import annotations

import html as _html
import math
import time
import webbrowser
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from PySide6.QtCore import QEvent, QObject, QPoint, QPointF, QRectF, Qt, QUrl
from PySide6.QtGui import (
    QBrush,
    QColor,
    QDesktopServices,
    QFont,
    QKeySequence,
    QPainter,
    QPen,
    QPixmap,
    QPolygonF,
    QShortcut,
)
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QSplitter,
    QTabWidget,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)


def _try_webengine_class():
    """Вернуть ``QWebEngineView`` если модуль доступен, иначе ``None``."""
    try:
        from PySide6.QtWebEngineWidgets import QWebEngineView
        return QWebEngineView
    except Exception:
        return None


# ─────────────────────────────────────────────────────────────────────────────
# Шпаргалка горячих клавиш (Ctrl+/)
# ─────────────────────────────────────────────────────────────────────────────

NOAH_SHORTCUTS: tuple[tuple[str, str, str], ...] = (
    ("Навигация", "Ctrl+Shift+K", "Открыть каталог инструментов и перейти к поиску"),
    ("Навигация", "F3 / Shift+F3", "Следующее / предыдущее совпадение в поиске по диалогу"),
    ("Навигация", "Ctrl+H", "Открыть историю диалогов и перейти к поиску по названиям"),
    ("Навигация", "Ctrl+K", "Глобальный поиск по диалогам, действиям и разделам"),
    ("Навигация", "Alt+Space / Ctrl+Shift+Space", "Быстрая палитра команд Ноя (Spotlight)"),
    ("Навигация", "Ctrl+1 .. Ctrl+9", "Быстрый переход между основными разделами"),
    ("Просмотр и ревью", "Ctrl+Shift+V", "Открыть интерактивный просмотрщик отчётов, Diff и скринов"),
    ("Навигация", "Ctrl+F", "Найти текст в текущем диалоге или настройку на открытой странице"),
    ("Просмотр и ревью", "Ctrl+F", "Поиск по открытому отчёту или файлу"),
    ("Просмотр и ревью", "C", "Добавить замечание к выделенному фрагменту текста"),
    ("Просмотр и ревью", "Ctrl+Enter", "Отправить собранные замечания / разметку Ною в чат"),
    ("Разметка скриншота", "P", "Инструмент «Точка» — поставить нумерованный маркер на экран"),
    ("Разметка скриншота", "B", "Инструмент «Область» — выделить прямоугольную зону"),
    ("Разметка скриншота", "A", "Инструмент «Стрелка» — указать стрелкой на элемент"),
    ("Разметка скриншота", "Ctrl+Z", "Отменить последний визуальный маркер"),
    ("Справка", "Ctrl+/", "Открыть эту шпаргалку горячих клавиш"),
    ("Справка", "Ctrl+Shift+/ (или ?)", "Режим подсказок по экрану — клик по кнопке объясняет её"),
    ("Справка", "Esc", "Выйти из режима подсказок или закрыть диалог"),
)


class ShortcutCheatsheetDialog(QDialog):
    """Окно шпаргалки горячих клавиш Ноя (``Ctrl+/``) с живым фильтром."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Горячие клавиши Ноя")
        self.resize(680, 520)
        self.setStyleSheet(
            "QDialog { background: #141821; color: #e8ecf5; }"
            "QLineEdit { background: #1c2230; color: #e8ecf5; border: 1px solid #2e384d;"
            " border-radius: 8px; padding: 7px 10px; font-size: 13px; }"
            "QListWidget { background: #181d29; color: #e8ecf5; border: 1px solid #2a3347;"
            " border-radius: 8px; padding: 4px; font-size: 13px; }"
            "QListWidget::item { padding: 7px 10px; border-bottom: 1px solid #22293a; }"
            "QPushButton { background: #242d40; color: #e8ecf5; border: 1px solid #35415c;"
            " border-radius: 8px; padding: 6px 14px; }"
            "QPushButton:hover { border-color: #5b8cff; }"
        )

        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 16, 16, 14)
        lay.setSpacing(10)

        hdr = QLabel("⌨️ Горячие клавиши и быстрые клики Ноя")
        hdr.setStyleSheet("font-size: 16px; font-weight: 700; color: #f1f5ff;")
        lay.addWidget(hdr)

        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("Фильтр: поиск по клавише или действию…")
        self.search_edit.textChanged.connect(self._populate)
        lay.addWidget(self.search_edit)

        self.list_widget = QListWidget()
        lay.addWidget(self.list_widget, 1)

        foot = QHBoxLayout()
        foot.addStretch(1)
        close_btn = QPushButton("Закрыть (Esc)")
        close_btn.clicked.connect(self.accept)
        foot.addWidget(close_btn)
        lay.addLayout(foot)

        self._populate("")

    def _populate(self, query: str) -> None:
        q = str(query or "").strip().lower()
        self.list_widget.clear()
        for cat, key, desc in NOAH_SHORTCUTS:
            blob = f"{cat} {key} {desc}".lower()
            if q and q not in blob:
                continue
            item = QListWidgetItem(f"[{cat}]  {key}   —   {desc}")
            self.list_widget.addItem(item)


# ─────────────────────────────────────────────────────────────────────────────
# Интерактивный режим подсказок по экрану (? / Ctrl+Shift+/)
# ─────────────────────────────────────────────────────────────────────────────

_WIDGET_HINTS: dict[str, tuple[str, str, str]] = {
    "help_mode_btn": (
        "Режим подсказок по экрану (?)",
        "Пока режим активен, клик по любой кнопке или полю показывает простое объяснение "
        "вместо выполнения действия. Нажмите ? ещё раз или Esc для выхода.",
        "Ctrl+Shift+/",
    ),
    "viewer_open_btn": (
        "Интерактивный просмотрщик (Отчёты / Diff / Разметка скрина)",
        "Открывает HTML-отчёты охотников за багами, аудит кода, диффы и снимки экрана. "
        "Можно выделять текст для замечаний или ставить маркеры (Точка/Область/Стрелка) "
        "прямо поверх скриншота и отправлять в чат Ною.",
        "Ctrl+Shift+V",
    ),
    "guard_btn": (
        "Тумблер Надзирателя (Guardian)",
        "Переключает режим защиты: отслеживает обращения в сеть и блокирует неизвестные домены.",
        "",
    ),
    "avatar_btn": (
        "Аватар Ноя",
        "Открывает или скрывает плавающего аватара Ноя поверх окон.",
        "",
    ),
    "global_search": (
        "Глобальный поиск",
        "Быстрый поиск по истории диалогов, доступным действиям и разделам интерфейса.",
        "Ctrl+K",
    ),
    "agent_mode_cb": (
        "Режим автономного агента",
        "Включает многошаговое выполнение задачи инструментами с отчётом каждого шага.",
        "",
    ),
}


def describe_widget_for_help(widget: QWidget | None) -> tuple[str, str, str]:
    """Подобрать `(заголовок, описание, клавиша)` для произвольного кликнутого виджета."""
    cur = widget
    depth = 0
    while cur is not None and depth < 6:
        oname = str(cur.objectName() or "").strip()
        if oname in _WIDGET_HINTS:
            return _WIDGET_HINTS[oname]
        title = ""
        if hasattr(cur, "text") and callable(cur.text):
            try:
                title = str(cur.text() or "").strip()
            except Exception:
                title = ""
        if not title:
            title = str(cur.accessibleName() or "").strip()
        tip = str(cur.toolTip() or cur.whatsThis() or cur.statusTip() or "").strip()
        if not tip:
            try:
                from noah.ui import tooltips as _ui_tips
                tip = _ui_tips.describe_widget_tooltip(cur)
            except Exception:
                tip = ""
        if tip or (title and len(title) >= 2 and isinstance(cur, QPushButton)):
            clean_title = title.replace("\n", " ").strip() or oname or cur.__class__.__name__
            desc = tip or (
                f"Элемент управления «{clean_title}» ({cur.__class__.__name__}). "
                "Кликните в обычном режиме, чтобы выполнить действие или перейти в раздел."
            )
            return clean_title, desc, ""
        cur = cur.parentWidget()
        depth += 1
    cls_name = widget.__class__.__name__ if widget is not None else "Виджет"
    return (
        cls_name,
        "Интерфейсный блок Ноя. Нажмите по конкретной кнопке, вкладке или полю, чтобы узнать его назначение.",
        "",
    )


class ScreenHelpController(QObject):
    """Контроллер режима подсказок: клик по экрану объясняет элемент вместо запуска."""

    def __init__(
        self,
        window: QWidget,
        *,
        toggle_button: QPushButton | None = None,
        on_state_changed: Callable[[bool], None] | None = None,
    ) -> None:
        super().__init__(window)
        self._window = window
        self._toggle_btn = toggle_button
        self._on_state_changed = on_state_changed
        self._active = False
        self._banner: QLabel | None = None
        self._popup: QDialog | None = None

    @property
    def active(self) -> bool:
        return self._active

    def set_toggle_button(self, btn: QPushButton | None) -> None:
        self._toggle_btn = btn

    def toggle(self) -> bool:
        if self._active:
            self.deactivate()
        else:
            self.activate()
        return self._active

    def activate(self) -> None:
        if self._active:
            return
        app = QApplication.instance()
        if app is not None:
            app.installEventFilter(self)
        self._active = True
        if self._toggle_btn is not None:
            self._toggle_btn.setChecked(True)
        self._show_banner()
        if self._on_state_changed is not None:
            self._on_state_changed(True)

    def deactivate(self) -> None:
        if not self._active:
            return
        app = QApplication.instance()
        if app is not None:
            try:
                app.removeEventFilter(self)
            except Exception:
                pass
        self._active = False
        if self._toggle_btn is not None:
            self._toggle_btn.setChecked(False)
        if self._banner is not None:
            self._banner.hide()
        if self._popup is not None:
            self._popup.close()
            self._popup = None
        if self._on_state_changed is not None:
            self._on_state_changed(False)

    def _show_banner(self) -> None:
        if self._banner is None:
            lbl = QLabel(
                "❓ Режим подсказок: кликните по любому элементу окна, чтобы узнать зачем он · Esc — выход",
                self._window,
            )
            lbl.setObjectName("screen_help_banner")
            lbl.setAlignment(Qt.AlignCenter)
            lbl.setStyleSheet(
                "background: #2244aa; color: #ffffff; font-weight: 600; font-size: 12px;"
                "padding: 6px 14px; border-radius: 8px; border: 1px solid #6b93ff;"
            )
            lbl.setAttribute(Qt.WA_TransparentForMouseEvents, True)
            self._banner = lbl
        w = max(360, min(680, self._window.width() - 48))
        self._banner.setFixedWidth(w)
        self._banner.adjustSize()
        x = max(12, (self._window.width() - self._banner.width()) // 2)
        y = max(48, self._window.height() - self._banner.height() - 18)
        self._banner.move(x, y)
        self._banner.show()
        self._banner.raise_()

    def _show_explain_popup(self, target: QWidget, global_pos: QPoint) -> None:
        title, desc, shortcut = describe_widget_for_help(target)
        if self._popup is not None:
            self._popup.close()
            self._popup = None

        dlg = QDialog(self._window, Qt.Tool | Qt.FramelessWindowHint)
        dlg.setObjectName("screen_help_popup")
        dlg.setStyleSheet(
            "QDialog#screen_help_popup { background: #161c29; color: #edf1fc;"
            " border: 1.5px solid #5b8cff; border-radius: 10px; }"
            "QPushButton { background: #263147; color: #edf1fc; border: 1px solid #3c4b69;"
            " border-radius: 6px; padding: 4px 10px; }"
        )
        lay = QVBoxLayout(dlg)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(6)

        t_lbl = QLabel(f"❓ {title}")
        t_lbl.setWordWrap(True)
        t_lbl.setStyleSheet("font-weight: 700; font-size: 13px; color: #8cb2ff;")
        lay.addWidget(t_lbl)

        d_lbl = QLabel(desc)
        d_lbl.setWordWrap(True)
        d_lbl.setMaximumWidth(340)
        d_lbl.setStyleSheet("font-size: 12px; color: #d9e0f0;")
        lay.addWidget(d_lbl)

        if shortcut:
            s_lbl = QLabel(f"⌨️ Клавиша: {shortcut}")
            s_lbl.setStyleSheet("font-size: 11px; color: #7ee2b8;")
            lay.addWidget(s_lbl)

        row = QHBoxLayout()
        row.addStretch(1)
        ok_btn = QPushButton("Понятно")
        ok_btn.clicked.connect(dlg.close)
        row.addWidget(ok_btn)
        exit_btn = QPushButton("Выйти из режима")
        exit_btn.clicked.connect(self.deactivate)
        row.addWidget(exit_btn)
        lay.addLayout(row)

        dlg.adjustSize()
        px = max(10, global_pos.x() + 12)
        py = max(10, global_pos.y() + 12)
        dlg.move(px, py)
        dlg.show()
        self._popup = dlg

    def _belongs_to_popup(self, w: QObject | None) -> bool:
        if self._popup is None or not isinstance(w, QWidget):
            return False
        return w is self._popup or self._popup.isAncestorOf(w)

    def _is_toggle_button(self, w: QObject | None) -> bool:
        if self._toggle_btn is None or not isinstance(w, QWidget):
            return False
        return w is self._toggle_btn or self._toggle_btn.isAncestorOf(w)

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:
        if not self._active:
            return False
        etype = event.type()
        if etype == QEvent.KeyPress and getattr(event, "key", lambda: 0)() == Qt.Key_Escape:
            self.deactivate()
            return True
        if etype == QEvent.MouseButtonPress and isinstance(obj, QWidget):
            if self._belongs_to_popup(obj) or self._is_toggle_button(obj):
                return False
            if obj is self._window or self._window.isAncestorOf(obj):
                gpos = (
                    event.globalPosition().toPoint()
                    if hasattr(event, "globalPosition")
                    else QPoint(120, 120)
                )
                self._show_explain_popup(obj, gpos)
                return True
        return False


# ─────────────────────────────────────────────────────────────────────────────
# Визуальная разметка скриншотов и изображений (Point / Box / Arrow)
# ─────────────────────────────────────────────────────────────────────────────

@dataclass
class ImageMarker:
    index: int
    tool: str  # "point" | "box" | "arrow"
    x1: float  # нормализовано 0.0..1.0
    y1: float
    x2: float
    y2: float
    note: str = ""

    def format_summary(self, width: int = 1, height: int = 1) -> str:
        px1, py1 = int(round(self.x1 * width)), int(round(self.y1 * height))
        px2, py2 = int(round(self.x2 * width)), int(round(self.y2 * height))
        kind_ru = {"point": "Точка", "box": "Область", "arrow": "Стрелка"}.get(self.tool, self.tool)
        if self.tool == "point":
            coord = f"{px1}×{py1}"
        else:
            coord = f"{px1}×{py1} → {px2}×{py2}"
        desc = self.note.strip() or "без подписи"
        return f"#{self.index} [{kind_ru} {coord}] — {desc}"


class AnnotatableImageCanvas(QWidget):
    """Холст картинки/скриншота с нумерованными маркерами ``P / B / A``."""

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        on_markers_changed: Callable[[], None] | None = None,
        prompt_for_note: bool = True,
    ) -> None:
        super().__init__(parent)
        self.setMinimumSize(420, 280)
        self.setMouseTracking(True)
        self._pixmap: QPixmap | None = None
        self._source_path: str = ""
        self._tool: str = "point"  # point | box | arrow
        self._markers: list[ImageMarker] = []
        self._selected_idx: int = -1
        self._dragging: bool = False
        self._drag_start: tuple[float, float] = (0.0, 0.0)
        self._drag_cur: tuple[float, float] = (0.0, 0.0)
        self._on_markers_changed = on_markers_changed
        self._prompt_for_note = prompt_for_note

    @property
    def tool(self) -> str:
        return self._tool

    @property
    def markers(self) -> list[ImageMarker]:
        return list(self._markers)

    @property
    def source_path(self) -> str:
        return self._source_path

    def set_tool(self, tool: str) -> None:
        t = str(tool or "point").lower().strip()
        if t in ("point", "box", "arrow"):
            self._tool = t
            self.update()

    def load_image(self, path: str | Path) -> bool:
        p = Path(path)
        pm = QPixmap(str(p))
        if pm.isNull():
            return False
        self._pixmap = pm
        self._source_path = str(p)
        self._markers.clear()
        self._selected_idx = -1
        self._notify()
        self.update()
        return True

    def set_pixmap(self, pm: QPixmap, source_label: str = "скриншот") -> None:
        if pm.isNull():
            return
        self._pixmap = pm
        self._source_path = source_label
        self._markers.clear()
        self._selected_idx = -1
        self._notify()
        self.update()

    def add_marker(
        self,
        tool: str,
        x1: float,
        y1: float,
        x2: float | None = None,
        y2: float | None = None,
        note: str = "",
    ) -> ImageMarker:
        def _clamp(v: float) -> float:
            return max(0.0, min(1.0, float(v)))

        m = ImageMarker(
            index=len(self._markers) + 1,
            tool=tool if tool in ("point", "box", "arrow") else "point",
            x1=_clamp(x1),
            y1=_clamp(y1),
            x2=_clamp(x1 if x2 is None else x2),
            y2=_clamp(y1 if y2 is None else y2),
            note=str(note or "").strip(),
        )
        self._markers.append(m)
        self._selected_idx = len(self._markers) - 1
        self._notify()
        self.update()
        return m

    def undo_marker(self) -> bool:
        if not self._markers:
            return False
        self._markers.pop()
        self._selected_idx = len(self._markers) - 1
        self._notify()
        self.update()
        return True

    def delete_marker(self, idx: int) -> bool:
        if 0 <= idx < len(self._markers):
            self._markers.pop(idx)
            for i, m in enumerate(self._markers, 1):
                m.index = i
            self._selected_idx = min(idx, len(self._markers) - 1)
            self._notify()
            self.update()
            return True
        return False

    def clear_markers(self) -> None:
        self._markers.clear()
        self._selected_idx = -1
        self._notify()
        self.update()

    def select_marker(self, idx: int) -> None:
        self._selected_idx = idx if 0 <= idx < len(self._markers) else -1
        self.update()

    def _notify(self) -> None:
        if self._on_markers_changed is not None:
            self._on_markers_changed()

    def _target_rect(self) -> QRectF:
        if self._pixmap is None or self._pixmap.isNull():
            return QRectF(self.rect())
        pw, ph = self._pixmap.width(), self._pixmap.height()
        ww, wh = max(1, self.width()), max(1, self.height())
        scale = min(ww / pw, wh / ph)
        dw, dh = pw * scale, ph * scale
        ox = (ww - dw) * 0.5
        oy = (wh - dh) * 0.5
        return QRectF(ox, oy, dw, dh)

    def _pos_to_norm(self, pt: QPointF) -> tuple[float, float]:
        r = self._target_rect()
        nx = (pt.x() - r.left()) / max(1.0, r.width())
        ny = (pt.y() - r.top()) / max(1.0, r.height())
        return max(0.0, min(1.0, nx)), max(0.0, min(1.0, ny))

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.LeftButton and self._pixmap is not None:
            pos = event.position() if hasattr(event, "position") else QPointF(event.pos())
            nx, ny = self._pos_to_norm(pos)
            self._dragging = True
            self._drag_start = (nx, ny)
            self._drag_cur = (nx, ny)
            self.update()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if self._dragging:
            pos = event.position() if hasattr(event, "position") else QPointF(event.pos())
            self._drag_cur = self._pos_to_norm(pos)
            self.update()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.LeftButton and self._dragging:
            self._dragging = False
            pos = event.position() if hasattr(event, "position") else QPointF(event.pos())
            x2, y2 = self._pos_to_norm(pos)
            x1, y1 = self._drag_start
            tool = self._tool
            if tool != "point" and math.hypot(x2 - x1, y2 - y1) < 0.012:
                tool = "point"
            note = ""
            if self._prompt_for_note:
                txt, ok = QInputDialog.getText(
                    self,
                    f"Маркер #{len(self._markers) + 1}",
                    "Что поправить / прокомментировать здесь?",
                )
                if not ok:
                    self.update()
                    return
                note = str(txt or "").strip()
            self.add_marker(tool, x1, y1, x2, y2, note=note)
            return
        super().mouseReleaseEvent(event)

    @staticmethod
    def _paint_markers_on(painter: QPainter, rect: QRectF, markers: list[ImageMarker], selected_idx: int) -> None:
        painter.setRenderHint(QPainter.Antialiasing, True)
        for idx, m in enumerate(markers):
            is_sel = idx == selected_idx
            color = QColor("#ffd166" if is_sel else "#ff5a36")
            x1 = rect.left() + m.x1 * rect.width()
            y1 = rect.top() + m.y1 * rect.height()
            x2 = rect.left() + m.x2 * rect.width()
            y2 = rect.top() + m.y2 * rect.height()

            pen = QPen(color, 3.2 if is_sel else 2.5)
            painter.setPen(pen)

            if m.tool == "box":
                bx = QRectF(min(x1, x2), min(y1, y2), abs(x2 - x1), abs(y2 - y1))
                painter.setBrush(QBrush(QColor(255, 90, 54, 34)))
                painter.drawRect(bx)
            elif m.tool == "arrow":
                painter.setBrush(Qt.NoBrush)
                painter.drawLine(QPointF(x1, y1), QPointF(x2, y2))
                ang = math.atan2(y2 - y1, x2 - x1)
                head = 13.0
                p1 = QPointF(x2 - head * math.cos(ang - math.pi / 6), y2 - head * math.sin(ang - math.pi / 6))
                p2 = QPointF(x2 - head * math.cos(ang + math.pi / 6), y2 - head * math.sin(ang + math.pi / 6))
                painter.setBrush(QBrush(color))
                painter.drawPolygon(QPolygonF([QPointF(x2, y2), p1, p2]))

            # Номер маркера в кружке
            badge_r = 12.0
            painter.setPen(QPen(QColor("#ffffff"), 2.0))
            painter.setBrush(QBrush(color))
            painter.drawEllipse(QPointF(x1, y1), badge_r, badge_r)
            painter.setPen(QColor("#111319" if is_sel else "#ffffff"))
            f = painter.font()
            f.setBold(True)
            f.setPointSize(9)
            painter.setFont(f)
            painter.drawText(
                QRectF(x1 - badge_r, y1 - badge_r, badge_r * 2, badge_r * 2),
                Qt.AlignCenter,
                str(m.index),
            )

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor("#10141c"))
        if self._pixmap is None or self._pixmap.isNull():
            painter.setPen(QColor("#8c99b2"))
            painter.drawText(
                self.rect(),
                Qt.AlignCenter,
                "Нажмите «📸 Последний снимок» или «📁 Картинка…»,\n"
                "затем кликните (P — точка, B — область, A — стрелка).",
            )
            return

        rect = self._target_rect()
        painter.drawPixmap(rect.toRect(), self._pixmap)

        draw_list = list(self._markers)
        if self._dragging and self._tool in ("box", "arrow"):
            draw_list.append(
                ImageMarker(
                    index=len(self._markers) + 1,
                    tool=self._tool,
                    x1=self._drag_start[0],
                    y1=self._drag_start[1],
                    x2=self._drag_cur[0],
                    y2=self._drag_cur[1],
                )
            )
        self._paint_markers_on(painter, rect, draw_list, self._selected_idx)

    def export_annotated_png(self, out_path: str | Path | None = None) -> Path | None:
        """Сохранить копию исходной картинки с врисованными маркерами в PNG."""
        if self._pixmap is None or self._pixmap.isNull():
            return None
        if out_path is None:
            from noah.artifacts import artifacts_dir
            target = artifacts_dir() / f"annotated_{time.strftime('%Y%m%d_%H%M%S')}.png"
        else:
            target = Path(out_path)
            target.parent.mkdir(parents=True, exist_ok=True)

        canvas = QPixmap(self._pixmap)
        p = QPainter(canvas)
        self._paint_markers_on(p, QRectF(0, 0, canvas.width(), canvas.height()), self._markers, -1)
        p.end()
        canvas.save(str(target), "PNG")
        return target

    def build_markers_prompt(self) -> str:
        if self._pixmap is None or self._pixmap.isNull():
            return ""
        w, h = self._pixmap.width(), self._pixmap.height()
        if not self._markers:
            return f"Посмотри на прикреплённый скриншот ({w}×{h})."
        lines = [f"Визуальные замечания по скриншоту ({w}×{h}):"]
        for m in self._markers:
            lines.append("  " + m.format_summary(w, h))
        return "\n".join(lines)


# ─────────────────────────────────────────────────────────────────────────────
# Единый интерактивный просмотрщик отчётов, Diff, Markdown и скриншотов
# ─────────────────────────────────────────────────────────────────────────────

class InteractiveReviewViewer(QDialog):
    """Интерактивный режим просмотра и кликового ревью Ноя."""

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        initial_path: str | Path | None = None,
        initial_image: str | Path | None = None,
        on_send_to_chat: Callable[[str, list[str]], None] | None = None,
        on_capture_screen: Callable[[], str | Path | None] | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Интерактивный просмотр, ревью и разметка — Ной")
        self.resize(1040, 700)
        self._on_send_to_chat = on_send_to_chat
        self._on_capture_screen = on_capture_screen
        self._current_path: Path | None = None
        self._dark_theme = True
        self._font_size = 13
        self._review_comments: list[tuple[str, str]] = []
        self._web_view = None

        self.setStyleSheet(
            "QDialog { background: #131722; color: #e8ecf5; }"
            "QTabWidget::pane { border: 1px solid #2a3346; border-radius: 8px; }"
            "QTabBar::tab { background: #1b2130; color: #b5c0d9; padding: 8px 14px;"
            " border-top-left-radius: 6px; border-top-right-radius: 6px; margin-right: 4px; }"
            "QTabBar::tab:selected { background: #263148; color: #ffffff; font-weight: 600; }"
            "QPushButton { background: #20283a; color: #e8ecf5; border: 1px solid #323e59;"
            " border-radius: 7px; padding: 6px 11px; }"
            "QPushButton:hover { border-color: #5b8cff; }"
            "QPushButton:checked { background: #2f6bff; border-color: #5b8cff; color: #fff; }"
            "QLineEdit { background: #191f2d; color: #e8ecf5; border: 1px solid #2e384d;"
            " border-radius: 7px; padding: 5px 9px; }"
            "QListWidget { background: #171c28; color: #e8ecf5; border: 1px solid #2a3346;"
            " border-radius: 7px; }"
        )

        root = QVBoxLayout(self)
        root.setContentsMargins(12, 12, 12, 12)
        root.setSpacing(8)

        self.tabs = QTabWidget()
        root.addWidget(self.tabs, 1)

        self._build_document_tab()
        self._build_image_tab()
        self._setup_shortcuts()
        try:
            from noah.ui import tooltips as _ui_tips
            _ui_tips.apply_tooltips_to_tree(self, page_title="Просмотрщик отчётов")
        except Exception:
            pass

        if initial_path:
            self.load_file(initial_path)
        else:
            self.text_browser.setHtml(
                "<div style='font-family:Segoe UI,Arial,sans-serif; padding:24px; color:#cbd5e1; line-height:1.6;'>"
                "<h2 style='color:#7dd3fc; margin-top:0;'>Интерактивный просмотрщик отчётов, Diff и разметки</h2>"
                "<p>Выберите документ или перейдите на вкладку <b>«Скрин и маркеры»</b> для визуального ревью:</p>"
                "<ul>"
                "<li><b>Открыть файл…</b> — загрузка HTML-отчётов, Markdown, исходников, логов и Diff-патчей.</li>"
                "<li><b>Выделение + C</b> — добавить замечание к выделенному фрагменту и отправить Ною (<b>Ctrl+Enter</b>).</li>"
                "<li><b>Вкладка «Скрин и маркеры»</b> — поставить точки (<b>P</b>), области (<b>B</b>) или стрелки (<b>A</b>) на скриншоте.</li>"
                "</ul>"
                "</div>"
            )
        if initial_image:
            self.canvas.load_image(initial_image)
            self.tabs.setCurrentIndex(1)

    def _build_document_tab(self) -> None:
        tab = QWidget()
        lay = QVBoxLayout(tab)
        lay.setContentsMargins(8, 8, 8, 8)
        lay.setSpacing(8)

        bar = QHBoxLayout()
        open_btn = QPushButton("📂 Открыть файл…")
        open_btn.clicked.connect(self._browse_doc_file)
        bar.addWidget(open_btn)

        self.browser_btn = QPushButton("🌐 В браузере")
        self.browser_btn.clicked.connect(self._open_in_browser)
        bar.addWidget(self.browser_btn)

        self.zip_btn = QPushButton("📦 В ZIP")
        self.zip_btn.clicked.connect(self._export_zip)
        bar.addWidget(self.zip_btn)

        self.find_edit = QLineEdit()
        self.find_edit.setPlaceholderText("🔍 Поиск (Ctrl+F)…")
        self.find_edit.setMaximumWidth(220)
        self.find_edit.returnPressed.connect(self._find_next)
        bar.addWidget(self.find_edit)

        find_btn = QPushButton("Найти")
        find_btn.clicked.connect(self._find_next)
        bar.addWidget(find_btn)

        bar.addStretch(1)

        dec_btn = QPushButton("A−")
        dec_btn.clicked.connect(lambda: self._scale_text(-1))
        bar.addWidget(dec_btn)

        inc_btn = QPushButton("A+")
        inc_btn.clicked.connect(lambda: self._scale_text(1))
        bar.addWidget(inc_btn)

        theme_btn = QPushButton("🌙 / ☀️")
        theme_btn.clicked.connect(self._toggle_doc_theme)
        bar.addWidget(theme_btn)

        comment_btn = QPushButton("💬 Коммент к выделению (C)")
        comment_btn.clicked.connect(self.add_comment_from_selection)
        bar.addWidget(comment_btn)
        lay.addLayout(bar)

        splitter = QSplitter(Qt.Vertical)

        self.doc_container = QWidget()
        self.doc_lay = QVBoxLayout(self.doc_container)
        self.doc_lay.setContentsMargins(0, 0, 0, 0)

        self.text_browser = QTextBrowser()
        self.text_browser.setOpenExternalLinks(True)
        self.text_browser.setFont(QFont("Consolas", self._font_size))
        self.text_browser.setStyleSheet(
            "QTextBrowser { background: #10141d; color: #e8ecf5; border: 1px solid #2a3346;"
            " border-radius: 8px; padding: 10px; }"
        )
        self.doc_lay.addWidget(self.text_browser)

        web_cls = _try_webengine_class()
        if web_cls is not None:
            try:
                wv = web_cls()
                wv.hide()
                self.doc_lay.addWidget(wv)
                self._web_view = wv
            except Exception:
                self._web_view = None

        splitter.addWidget(self.doc_container)

        # Панель собранных замечаний
        tray = QFrame()
        tlay = QVBoxLayout(tray)
        tlay.setContentsMargins(4, 4, 4, 4)
        tlay.setSpacing(6)

        thdr = QHBoxLayout()
        self.comments_lbl = QLabel("💬 Замечания к отчёту / тексту (0)")
        self.comments_lbl.setStyleSheet("font-weight: 600;")
        thdr.addWidget(self.comments_lbl)
        thdr.addStretch(1)

        clear_c_btn = QPushButton("Очистить")
        clear_c_btn.clicked.connect(self.clear_comments)
        thdr.addWidget(clear_c_btn)

        send_c_btn = QPushButton("📤 Отправить ревью Ною (Ctrl+Enter)")
        send_c_btn.setStyleSheet("background: #2f6bff; color: #fff; border-color: #2f6bff; font-weight: 600;")
        send_c_btn.clicked.connect(self.send_text_review_to_chat)
        thdr.addWidget(send_c_btn)
        tlay.addLayout(thdr)

        self.comments_list = QListWidget()
        self.comments_list.setMaximumHeight(130)
        tlay.addWidget(self.comments_list)
        splitter.addWidget(tray)
        splitter.setSizes([470, 170])

        lay.addWidget(splitter, 1)
        self.tabs.addTab(tab, "📊 Отчёт / Diff / Превью")

    def _build_image_tab(self) -> None:
        tab = QWidget()
        lay = QVBoxLayout(tab)
        lay.setContentsMargins(8, 8, 8, 8)
        lay.setSpacing(8)

        bar = QHBoxLayout()
        snap_btn = QPushButton("📸 Последний снимок")
        snap_btn.clicked.connect(self._load_latest_screen)
        bar.addWidget(snap_btn)

        open_img_btn = QPushButton("📁 Картинка…")
        open_img_btn.clicked.connect(self._browse_image_file)
        bar.addWidget(open_img_btn)

        self.tool_btns: dict[str, QPushButton] = {}
        for tid, title in (
            ("point", "📍 Точка (P)"),
            ("box", "▭ Область (B)"),
            ("arrow", "↗ Стрелка (A)"),
        ):
            b = QPushButton(title)
            b.setCheckable(True)
            b.setChecked(tid == "point")
            b.clicked.connect(lambda _chk=False, t=tid: self._select_canvas_tool(t))
            self.tool_btns[tid] = b
            bar.addWidget(b)

        undo_btn = QPushButton("↩ Отменить")
        undo_btn.clicked.connect(lambda: self.canvas.undo_marker())
        bar.addWidget(undo_btn)

        clr_btn = QPushButton("🗑 Очистить")
        clr_btn.clicked.connect(lambda: self.canvas.clear_markers())
        bar.addWidget(clr_btn)

        bar.addStretch(1)

        send_img_btn = QPushButton("📤 Отправить Ною с разметкой")
        send_img_btn.setStyleSheet("background: #2f6bff; color: #fff; border-color: #2f6bff; font-weight: 600;")
        send_img_btn.clicked.connect(self.send_annotated_image_to_chat)
        bar.addWidget(send_img_btn)
        lay.addLayout(bar)

        split = QSplitter(Qt.Horizontal)
        self.canvas = AnnotatableImageCanvas(on_markers_changed=self._refresh_marker_list)
        split.addWidget(self.canvas)

        right = QWidget()
        rlay = QVBoxLayout(right)
        rlay.setContentsMargins(4, 0, 0, 0)
        rlay.setSpacing(6)
        self.markers_lbl = QLabel("Маркеры (0)")
        self.markers_lbl.setStyleSheet("font-weight: 600;")
        rlay.addWidget(self.markers_lbl)

        self.markers_list = QListWidget()
        self.markers_list.currentRowChanged.connect(self.canvas.select_marker)
        rlay.addWidget(self.markers_list, 1)

        del_m_btn = QPushButton("Удалить выбранный маркер")
        del_m_btn.clicked.connect(self._delete_selected_marker)
        rlay.addWidget(del_m_btn)

        split.addWidget(right)
        split.setSizes([720, 260])
        lay.addWidget(split, 1)

        self.tabs.addTab(tab, "🖼 Скрин и маркеры (P / B / A)")

    def _setup_shortcuts(self) -> None:
        QShortcut(QKeySequence("Ctrl+F"), self).activated.connect(self.find_edit.setFocus)
        QShortcut(QKeySequence("C"), self).activated.connect(self.add_comment_from_selection)
        QShortcut(QKeySequence("P"), self).activated.connect(lambda: self._select_canvas_tool("point"))
        QShortcut(QKeySequence("B"), self).activated.connect(lambda: self._select_canvas_tool("box"))
        QShortcut(QKeySequence("A"), self).activated.connect(lambda: self._select_canvas_tool("arrow"))
        QShortcut(QKeySequence("Ctrl+Z"), self).activated.connect(lambda: self.canvas.undo_marker())
        QShortcut(QKeySequence("Ctrl+Return"), self).activated.connect(self._send_active_tab)

    def _send_active_tab(self) -> None:
        if self.tabs.currentIndex() == 1:
            self.send_annotated_image_to_chat()
        else:
            self.send_text_review_to_chat()

    def _select_canvas_tool(self, tool: str) -> None:
        self.canvas.set_tool(tool)
        for tid, btn in self.tool_btns.items():
            btn.setChecked(tid == tool)

    def _refresh_marker_list(self) -> None:
        self.markers_list.clear()
        markers = self.canvas.markers
        self.markers_lbl.setText(f"Маркеры ({len(markers)})")
        for m in markers:
            self.markers_list.addItem(m.format_summary(1000, 1000))

    def _delete_selected_marker(self) -> None:
        row = self.markers_list.currentRow()
        if row >= 0:
            self.canvas.delete_marker(row)

    def _browse_doc_file(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Открыть отчёт, код или Diff",
            str(Path.home()),
            "Документы и код (*.html *.htm *.md *.py *.diff *.patch *.txt *.json *.log);;Все файлы (*)",
        )
        if path:
            self.load_file(path)

    def _browse_image_file(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Открыть изображение или скриншот",
            str(Path.home()),
            "Изображения (*.png *.jpg *.jpeg *.webp *.bmp);;Все файлы (*)",
        )
        if path:
            self.canvas.load_image(path)
            self.tabs.setCurrentIndex(1)

    def _load_latest_screen(self) -> None:
        if self._on_capture_screen is not None:
            try:
                res = self._on_capture_screen()
                if res and Path(res).is_file():
                    self.canvas.load_image(res)
                    return
            except Exception:
                pass
        from noah.paths import app_data_dir
        scr_dir = Path(app_data_dir()) / "screen"
        if scr_dir.is_dir():
            files = sorted(
                (p for p in scr_dir.iterdir() if p.suffix.lower() in (".png", ".jpg", ".jpeg")),
                key=lambda p: p.stat().st_mtime,
                reverse=True,
            )
            if files:
                self.canvas.load_image(files[0])
                return
        QMessageBox.information(self, "Скриншот", "Сохранённые снимки экрана не найдены — выберите картинку вручную.")

    def load_file(self, path: str | Path) -> bool:
        p = Path(path)
        if not p.is_file():
            return False
        self._current_path = p
        self.setWindowTitle(f"{p.name} — Интерактивный просмотр Ноя")
        ext = p.suffix.lower()
        if ext in (".png", ".jpg", ".jpeg", ".webp", ".bmp"):
            self.canvas.load_image(p)
            self.tabs.setCurrentIndex(1)
            return True

        raw = p.read_text(encoding="utf-8", errors="replace")
        if ext in (".html", ".htm") and self._web_view is not None:
            self.text_browser.hide()
            self._web_view.setUrl(QUrl.fromLocalFile(str(p.resolve())))
            self._web_view.show()
        else:
            if self._web_view is not None:
                self._web_view.hide()
            self.text_browser.show()
            if ext == ".md":
                self.text_browser.setMarkdown(raw)
            elif ext in (".diff", ".patch"):
                self.text_browser.setHtml(self._format_diff_html(raw))
            else:
                self.text_browser.setPlainText(raw)
        self.tabs.setCurrentIndex(0)
        return True

    @staticmethod
    def _format_diff_html(raw: str) -> str:
        lines = []
        for ln in raw.splitlines():
            esc = _html.escape(ln)
            if ln.startswith("+") and not ln.startswith("+++"):
                lines.append(f'<div style="color:#4ade80;background:#10291b;">{esc}</div>')
            elif ln.startswith("-") and not ln.startswith("---"):
                lines.append(f'<div style="color:#f87171;background:#2d1418;">{esc}</div>')
            elif ln.startswith("@@"):
                lines.append(f'<div style="color:#60a5fa;font-weight:bold;">{esc}</div>')
            else:
                lines.append(f"<div>{esc or '&nbsp;'}</div>")
        return '<pre style="font-family:Consolas,monospace;">' + "".join(lines) + "</pre>"

    def _scale_text(self, delta: int) -> None:
        self._font_size = max(9, min(22, self._font_size + delta))
        f = self.text_browser.font()
        f.setPointSize(self._font_size)
        self.text_browser.setFont(f)
        if self._web_view is not None and self._web_view.isVisible():
            self._web_view.setZoomFactor(round(self._font_size / 13.0, 2))

    def _toggle_doc_theme(self) -> None:
        self._dark_theme = not self._dark_theme
        if self._dark_theme:
            self.text_browser.setStyleSheet(
                "QTextBrowser { background: #10141d; color: #e8ecf5; border: 1px solid #2a3346;"
                " border-radius: 8px; padding: 10px; }"
            )
        else:
            self.text_browser.setStyleSheet(
                "QTextBrowser { background: #ffffff; color: #161b26; border: 1px solid #cfd8e8;"
                " border-radius: 8px; padding: 10px; }"
            )

    def _find_next(self) -> None:
        q = self.find_edit.text().strip()
        if not q:
            return
        if self._web_view is not None and self._web_view.isVisible():
            self._web_view.findText(q)
        else:
            if not self.text_browser.find(q):
                cur = self.text_browser.textCursor()
                cur.movePosition(cur.MoveOperation.Start)
                self.text_browser.setTextCursor(cur)
                self.text_browser.find(q)

    def _open_in_browser(self) -> None:
        if self._current_path is None:
            return
        url = QUrl.fromLocalFile(str(self._current_path.resolve()))
        if not QDesktopServices.openUrl(url):
            webbrowser.open(url.toString())

    def _export_zip(self) -> None:
        if self._current_path is None or not self._current_path.is_file():
            QMessageBox.information(self, "Экспорт ZIP", "Сначала откройте файл отчёта.")
            return
        from noah.artifacts import export_artifact_zip
        zpath = export_artifact_zip(self._current_path)
        QMessageBox.information(self, "Экспорт ZIP", f"Архив сохранён:\n{zpath}")

    def _selected_text(self) -> str:
        if self._web_view is not None and self._web_view.isVisible():
            return str(self._web_view.selectedText() or "").strip()
        return str(self.text_browser.textCursor().selectedText() or "").replace("\u2029", "\n").strip()

    def add_review_comment(self, quote: str, note: str) -> None:
        q = str(quote or "").strip()[:220]
        n = str(note or "").strip()
        if not n:
            return
        self._review_comments.append((q, n))
        self.comments_lbl.setText(f"💬 Замечания к отчёту / тексту ({len(self._review_comments)})")
        prefix = f"«{q}» → " if q else ""
        self.comments_list.addItem(f"{len(self._review_comments)}. {prefix}{n}")

    def add_comment_from_selection(self) -> None:
        quote = self._selected_text()
        prompt_title = "Замечание к выделению" if quote else "Новое замечание"
        prompt_msg = f"Фрагмент:\n«{quote}»\n\nКомментарий:" if quote else "Комментарий к открытому файлу:"
        txt, ok = QInputDialog.getText(self, prompt_title, prompt_msg)
        if ok and str(txt or "").strip():
            self.add_review_comment(quote, str(txt).strip())

    def clear_comments(self) -> None:
        self._review_comments.clear()
        self.comments_list.clear()
        self.comments_lbl.setText("💬 Замечания к отчёту / тексту (0)")

    def build_text_review_prompt(self) -> str:
        if not self._review_comments:
            return ""
        name = self._current_path.name if self._current_path else "документу"
        lines = [f"Замечания к `{name}`:"]
        for i, (q, n) in enumerate(self._review_comments, 1):
            if q:
                lines.append(f"{i}. [«{q}»] — {n}")
            else:
                lines.append(f"{i}. {n}")
        return "\n".join(lines)

    def send_text_review_to_chat(self) -> None:
        msg = self.build_text_review_prompt()
        if not msg:
            QMessageBox.information(
                self,
                "Отправка ревью",
                "Выделите текст в отчёте и нажмите «💬 Коммент к выделению (C)».",
            )
            return
        if self._on_send_to_chat is not None:
            atts = [str(self._current_path)] if self._current_path and self._current_path.is_file() else []
            self._on_send_to_chat(msg, atts)
            self.accept()

    def send_annotated_image_to_chat(self) -> None:
        out_png = self.canvas.export_annotated_png()
        if out_png is None:
            QMessageBox.information(self, "Разметка", "Сначала загрузите скриншот или изображение.")
            return
        msg = self.canvas.build_markers_prompt()
        if self._on_send_to_chat is not None:
            self._on_send_to_chat(msg, [str(out_png)])
            self.accept()

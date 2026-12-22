"""Qt-facing, stateless helpers shared by the Noah panel."""
from __future__ import annotations

import time

from PySide6.QtCore import Qt, QPoint, QEvent, QRect, QSize
from PySide6.QtGui import QIcon, QPixmap, QPainter, QColor, QRadialGradient, QPen
from PySide6.QtWidgets import QLayout, QSizePolicy, QComboBox
from PySide6.QtCore import QObject

from noah.ui import icons as _icons

_EDGE_M = 8

def sphere_pixmap(d: int) -> QPixmap:
    """Квантовая бирюзово-индиговая сфера-эмблема Ной."""
    d = max(10, int(d))
    pm = QPixmap(d, d)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    g = QRadialGradient(QPoint(int(d * 0.34), int(d * 0.28)), int(d * 0.78))
    g.setColorAt(0.0, QColor("#f0e2fa"))
    g.setColorAt(0.32, QColor("#c49ae3"))
    g.setColorAt(0.72, QColor("#7950a2"))
    g.setColorAt(1.0, QColor("#21172d"))
    p.setBrush(g)
    p.setPen(QPen(QColor(103, 232, 249, 140), max(1.0, d * 0.04)))
    p.drawEllipse(1, 1, d - 2, d - 2)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(255, 255, 255, 190))
    p.drawEllipse(int(d * 0.22), int(d * 0.16), int(d * 0.18), int(d * 0.11))
    p.end()
    return pm

def make_tray_icon() -> QIcon:
    return QIcon(sphere_pixmap(128))

def greet_word() -> str:
    h = time.localtime().tm_hour
    if 5 <= h < 12:
        return "Доброе утро"
    if 12 <= h < 17:
        return "Добрый день"
    if 17 <= h < 23:
        return "Добрый вечер"
    return "Доброй ночи"

def _ht_code(pos: QPoint, w: int, h: int, maximized: bool) -> int:
    """WM_NCHITTEST-код для безрамочного окна: края и углы для ресайза."""
    m = 8   # v0.9.1: зона захвата шире — 6px было мелко для мыши
    if not maximized:
        left, right = pos.x() <= m, pos.x() >= w - m
        top, bottom = pos.y() <= m, pos.y() >= h - m
        if top and left:
            return 13
        if top and right:
            return 14
        if bottom and left:
            return 16
        if bottom and right:
            return 17
        if left:
            return 10
        if right:
            return 11
        if top:
            return 12
        if bottom:
            return 15
    return 0

def _edge_flags(pos: QPoint, w: int, h: int) -> str:
    """Какие края под курсором: подстрока из 'ltrb' (left/top/right/bottom)."""
    e = ""
    if pos.x() <= _EDGE_M:
        e += "l"
    if pos.x() >= w - _EDGE_M:
        e += "r"
    if pos.y() <= _EDGE_M:
        e += "t"
    if pos.y() >= h - _EDGE_M:
        e += "b"
    return e


def _qicon(name: str, size: int = 22):
    return _icons.qicon(name, size)

class FlowLayout(QLayout):
    """Раскладка с ПЕРЕНОСОМ строк (v0.9.3).

    Раньше длинные ряды (чипы «что Ной знает», быстрые папки проводника,
    ряды кнопок) жили в QHBoxLayout — их общая минимальная ширина была
    огромной, окно не могло сузиться, и содержимое обрезалось («разделы
    прячутся»). FlowLayout переносит элементы на новую строку, поэтому
    минимальная ширина равна самому широкому элементу — разделы плавно
    перестраиваются по свободному месту окна, ничего не пропадает.
    """

    def __init__(self, parent=None, margin: int = 0, spacing: int = 8, *, combo_padding: int = 68, center_rows: bool = False) -> None:
        super().__init__(parent)
        self.setContentsMargins(margin, margin, margin, margin)
        self._spacing = spacing
        self._combo_padding = combo_padding
        self._center_rows = center_rows
        self._items: list = []

    # --- служебное -------------------------------------------------------
    def addItem(self, item) -> None:  # noqa: N802
        self._items.append(item)

    def addLayout(self, lay) -> None:  # noqa: N802
        self.addChildLayout(lay)   # иначе под-раскладка не получит родителя и схлопнется в 0×0
        self._items.append(lay)

    def count(self) -> int:
        return len(self._items)

    def itemAt(self, i):  # noqa: N802
        return self._items[i] if 0 <= i < len(self._items) else None

    def takeAt(self, i):  # noqa: N802
        return self._items.pop(i) if 0 <= i < len(self._items) else None

    def invalidate(self) -> None:
        super().invalidate()

    def expandingDirections(self):  # noqa: N802
        return Qt.Orientations(Qt.Horizontal)

    # --- геометрия -------------------------------------------------------
    def _do_layout(self, rect, apply: bool):
        m = self.contentsMargins()
        left = rect.x() + m.left()
        x = left
        y = rect.y() + m.top()
        line_h = 0
        row = []

        def place_row():
            for item, item_x, width, height in row:
                offset = (line_h - height) // 2 if self._center_rows else 0
                item.setGeometry(QRect(QPoint(item_x, y + offset), QSize(width, height)))
            row.clear()

        right = rect.right() - m.right()
        avail = max(40, right - left + 1)
        for it in self._items:
            _iw = it.widget() if hasattr(it, "widget") else None
            if _iw is not None and _iw.isHidden():
                continue
            sh = it.sizeHint()
            base_w = sh.width()
            if _iw is not None and isinstance(_iw, QComboBox):
                base_w = min(base_w + self._combo_padding, _iw.maximumWidth())
            w = min(base_w, avail)
            h = it.heightForWidth(w) if it.hasHeightForWidth() else sh.height()
            nx = x + w
            if nx - 1 > right and x > left:        # не влез — новая строка
                if apply:
                    place_row()
                x = left
                y += line_h + self._spacing
                line_h = 0
                nx = x + w
            if apply:
                row.append((it, x, w, h))
            x = nx + self._spacing
            line_h = max(line_h, h)
        if apply:
            place_row()
        return y + line_h + m.bottom() - rect.y()

    def setGeometry(self, rect) -> None:  # noqa: N802
        super().setGeometry(rect)
        self._do_layout(rect, True)

    def sizeHint(self):  # noqa: N802
        return self.minimumSize()

    def minimumSize(self):  # noqa: N802
        # v0.9.3: берём ИМЕННО minimumSize (для переносящихся QLabel он мал),
        # а не sizeHint (полная ширина текста) — иначе минимум карточки-героя
        # снова выталкивал контент за пределы узкого окна
        m = self.contentsMargins()
        w = h = 0
        for it in self._items:
            s = it.minimumSize()
            if s.width() <= 0 or s.height() <= 0:
                s = it.sizeHint()
            w = max(w, min(s.width(), 220))
            h = max(h, s.height())
        return QSize(w + m.left() + m.right(), h + m.top() + m.bottom())

    def heightForWidth(self, w) -> int:  # noqa: N802
        return self._do_layout(QRect(0, 0, w, 0), False)

    def hasHeightForWidth(self) -> bool:  # noqa: N802
        return True

class _WheelGuard(QObject):
    """Глушит колесо мыши на выпадающих списках: значение меняется только
    кликом. Иначе при прокрутке страницы настроек случайно слетает модель."""

    def eventFilter(self, obj, event) -> bool:  # noqa: N802
        if event.type() == QEvent.Wheel:
            return True
        return super().eventFilter(obj, event)

def _fit_combo_popup(combo, min_width: int = 0) -> None:
    """Настраивает ширину выпадающего списка QComboBox так, чтобы пункты не обрезались слева/справа."""
    try:
        if not combo.isEditable():
            combo.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
            combo.setMinimumContentsLength(14)
        view = combo.view()
        if view is not None:
            view.setTextElideMode(Qt.ElideNone)
            view.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
            try:
                fm = combo.fontMetrics()
                max_w = max(
                    (fm.horizontalAdvance(combo.itemText(i)) for i in range(combo.count())),
                    default=120,
                )
            except Exception:
                max_w = 180
            target_w = max(int(min_width or 0), int(combo.width() or 0), min(max_w + 64, 480))
            view.setMinimumWidth(target_w)
        if min_width > 0:
            combo.setMinimumWidth(int(min_width))
    except Exception:
        pass

def _no_wheel(combo) -> None:
    """Подключает глушитель колеса к комбобоксу и его выпадающему списку."""
    guard = _WheelGuard(combo)
    combo.installEventFilter(guard)
    try:
        combo.view().installEventFilter(guard)
    except Exception:
        pass
    _fit_combo_popup(combo)


class _LazyRequests:
    """Первый доступ к атрибуту импортирует requests."""

    def __getattr__(self, name):
        if name == "_missing":
            return None
        import requests as _r
        return getattr(_r, name)

requests = _LazyRequests()

STATE_LABELS = {
    "idle": "Я онлайн и готов",
    "thinking": "Думаю…",
    "acting": "Выполняю действие…",
    "waiting_confirm": "Жду вашего подтверждения",
}
RISK_LABELS = {"safe": "безопасно", "confirm": "с подтверждением",
               "динамический": "зависит от ситуации"}

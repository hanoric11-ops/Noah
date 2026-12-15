"""Qt-facing, stateless helpers shared by the Noah panel."""
from __future__ import annotations

import time

from PySide6.QtCore import Qt, QPoint
from PySide6.QtGui import QIcon, QPixmap, QPainter, QColor, QRadialGradient, QPen

_EDGE_M = 8

def sphere_pixmap(d: int) -> QPixmap:
    """Квантовая бирюзово-индиговая сфера-эмблема Ной."""
    d = max(10, int(d))
    pm = QPixmap(d, d)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    g = QRadialGradient(QPoint(int(d * 0.34), int(d * 0.28)), int(d * 0.78))
    g.setColorAt(0.0, QColor("#e0f2fe"))
    g.setColorAt(0.32, QColor("#22d3ee"))
    g.setColorAt(0.72, QColor("#4f46e5"))
    g.setColorAt(1.0, QColor("#0f172a"))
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

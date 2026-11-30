"""Оверлей-аватар Ной 2.0: персонаж-андроид поверх рабочего стола.

Вместо абстрактного кружка — стилизованный андроид (в духе RK900 из
Detroit: Become Human), нарисованный средствами QPainter (никаких 3D —
лёгкий, работает даже на слабых ПК):

  • тёмный шлем со светящейся визор-полосой (глаз) цвета состояния;
  • LED-кольцо на виске — вращающийся сектор, как у андроидов Detroit;
  • плечи с пульсирующим ядром на груди;
  • тонкие вращающиеся орбиты позади и мягкое свечение состояния.

Поведение:
  • всегда поверх всех окон, без рамки, прозрачный фон;
  • перетаскивается мышью и ЗАПОМИНАЕТ место (data/avatar_pos.json);
  • клики проходят СКВОЗЬ мимо эмблемы: мышь «цепляется» только за сам
    силуэт (шлем + плечи), а по углам проходит насквозь к окнам под ней
    (маска QRegion, отключается в настройках ui.avatar_click_through);
  • двойной клик — открыть панель;
  • правый клик — меню (панель / скрыть аватар / выход);
  • анимация ставится на паузу, когда аватар скрыт (экономия ресурсов).

Цвета состояния: голубой — готов, фиолетовый — думает, янтарный — действует,
розовый — ждёт подтверждения, красный — ошибка. Материалы шлема и плеч
имеют фиолетовый отлив — в тон интерфейсу KIRA (v0.5.0).
"""
import json
import math
import time
from pathlib import Path

from PySide6.QtCore import Qt, QTimer, QPoint, QRectF, Signal
from PySide6.QtGui import QPainter, QColor, QRadialGradient, QPen, QBrush, QLinearGradient, QPainterPath, QRegion, QPixmap
from PySide6.QtWidgets import QWidget, QMenu, QApplication

from noah import DATA_DIR
from noah.ui import avatar_lib as alib

POS_FILE = Path(DATA_DIR) / "avatar_pos.json"

STATE_COLORS = {
    "idle":            QColor("#22d3ee"),   # голубой
    "thinking":        QColor("#a78bfa"),   # фиолетовый
    "acting":          QColor("#f59e0b"),   # янтарный
    "waiting_confirm": QColor("#f472b6"),   # розовый
    "error":           QColor("#ef4444"),   # красный
}


class Avatar(QWidget):
    openPanelRequested = Signal()
    hideRequested = Signal()
    quitRequested = Signal()

    def __init__(self, size: int = 150, fps: int = 20, parent=None):
        super().__init__(parent)
        self.setFixedSize(size, size)
        self.setWindowFlags(
            Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool
        )
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self._state = "idle"
        self._rot = 0.0          # угол LED-сектора и орбит
        self._t0 = time.time()
        self._drag_off = QPoint()
        self._dragging = False
        self._moved = False

        # v0.32.0: стиль аватару (android по умолчанию, samuarа — спрайты)
        self._style = "android"
        self._sprites: dict[str, QPixmap] = {}
        self._portrait: QPixmap | None = None
        self._load_style()

        self._apply_click_through()

        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self._timer.start(max(16, int(1000 / max(5, int(fps or 20)))))

    # ------------------------------------------------------------ маска кликов
    def _apply_click_through(self) -> None:
        """Мимо силуэта мышь проходит насквозь (маска: шлем + плечи)."""
        from noah import config as cfgmod
        try:
            enabled = bool(cfgmod.load().get("ui", {}).get("avatar_click_through", True))
        except Exception:
            enabled = True
        if not enabled:
            self.clearMask()
            return
        w, h = self.width(), self.height()
        head = QRegion(int(w * 0.06), 0, int(w * 0.88), int(h * 0.74), QRegion.Ellipse)
        body = QRegion(int(w * 0.08), int(h * 0.55), int(w * 0.84), int(h * 0.46), QRegion.Ellipse)
        self.setMask(head | body)

    # ------------------------------------------------------------ поведение
    def _tick(self) -> None:
        speed = {
            "idle": 0.7, "thinking": 2.6, "acting": 3.4,
            "waiting_confirm": 1.8, "error": 1.0,
        }.get(self._state, 0.9)
        self._rot = (self._rot + speed) % 360
        self.update()

    # ------------------------------------------------------------ стиль
    def _load_style(self) -> None:
        """v0.36.4: выбрать стиль аватару из библиотеки Grab3D.

        android — QPainter (встроено, без файлов).
        любая модель каталога — PNG-спрайты состояний (если их отрендерили
        из GLB), иначе портрет модели (превью Grab3D, ~30 КБ).
        Нет ни того, ни другого — честно падаем на android и пишем причину
        в журнал (не молчим).
        """
        style = alib.active_style()
        self._style = style
        self._portrait = None
        if style != "android":
            d = alib.sprite_dir(style)
            for state in alib.STATES:
                p = d / f"{state}.png"
                if p.exists():
                    try:
                        pm = QPixmap(str(p))
                        if not pm.isNull():
                            self._sprites[state] = pm
                    except Exception:
                        pass
            if len(self._sprites) < 3:
                self._sprites = {}
                pp = alib.portrait_path(style)
                if pp is not None:
                    try:
                        pm = QPixmap(str(pp))
                        if not pm.isNull():
                            self._portrait = pm
                    except Exception:
                        self._portrait = None
            if not self._sprites and self._portrait is None:
                try:
                    from noah import journal
                    journal.log("аватар", f"модель «{style}» не готова — "
                                         "нет ни спрайтов, ни портрета, "
                                         "показываю встроенного андроида")
                except Exception:
                    pass
                self._style = "android"

    def set_style(self, style: str) -> bool:
        """Сменить стиль аватару (через UI/настройки)."""
        if style == "android":
            self._style = "android"
            self._sprites = {}
            self._portrait = None
            self.update()
            return True
        if not alib.style_ready(style):
            return False
        self._style = style
        self._sprites = {}
        self._portrait = None
        self._load_style()
        self.update()
        return self._style == style

    def set_state(self, state: str) -> None:
        if state in STATE_COLORS:
            self._state = state
            self.update()

    def place_default(self) -> None:
        # восстановить запомненное место (если влезает в текущий экран)
        try:
            if POS_FILE.exists():
                pos = json.loads(POS_FILE.read_text(encoding="utf-8"))
                x, y = int(pos.get("x", 0)), int(pos.get("y", 0))
                screen = QApplication.primaryScreen().availableGeometry()
                if screen.left() - 50 <= x < screen.right() and screen.top() - 50 <= y < screen.bottom():
                    self.move(x, y)
                    return
        except Exception:
            pass
        screen = QApplication.primaryScreen().availableGeometry()
        self.move(screen.right() - self.width() - 40,
                  screen.bottom() - self.height() - 40)

    def _save_pos(self) -> None:
        try:
            POS_FILE.write_text(json.dumps({"x": self.x(), "y": self.y()}), encoding="utf-8")
        except Exception:
            pass

    def showEvent(self, event) -> None:
        if not self._timer.isActive():
            self._timer.start()
        super().showEvent(event)

    def hideEvent(self, event) -> None:
        self._timer.stop()  # скрытый аватар не тратит ресурсы
        super().hideEvent(event)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.LeftButton:
            self._dragging = True
            self._drag_off = event.globalPosition().toPoint() - self.pos()

    def mouseMoveEvent(self, event) -> None:
        if self._dragging:
            self.move(event.globalPosition().toPoint() - self._drag_off)
            self._moved = True

    def mouseReleaseEvent(self, event) -> None:
        if self._dragging and self._moved:
            self._save_pos()
        self._dragging = False
        self._moved = False

    def mouseDoubleClickEvent(self, event) -> None:
        self.openPanelRequested.emit()

    def contextMenuEvent(self, event) -> None:
        menu = QMenu(self)
        menu.addAction("Открыть панель", self.openPanelRequested.emit)
        menu.addAction("Скрыть аватар", self.hideRequested.emit)
        menu.addSeparator()
        menu.addAction("Выход из Ной", self.quitRequested.emit)
        menu.exec(event.globalPos())

    # ------------------------------------------------------------ отрисовка
    def paintEvent(self, _event) -> None:
        # v0.32.0: samuarа-стиль — спрайт по состоянию
        if self._style != "android" and self._sprites:
            pm = self._sprites.get(self._state) or self._sprites.get("idle")
            if pm is not None:
                p = QPainter(self)
                p.setRenderHint(QPainter.SmoothPixmapTransform, True)
                p.drawPixmap(0, 0, self.width(), self.height(), pm)
                p.end()
                return
        # v0.36.4: библиотека Grab3D без спрайтов — портрет модели.
        # Живость даёт не картинка, а рамка/свечение цвета состояния.
        if self._style != "android" and self._portrait is not None:
            p = QPainter(self)
            p.setRenderHint(QPainter.SmoothPixmapTransform, True)
            p.setRenderHint(QPainter.Antialiasing, True)
            w, h = self.width(), self.height()
            color = QColor(STATE_COLORS.get(self._state, STATE_COLORS["idle"]))
            t = time.time() - self._t0
            pulse = 0.35 + 0.20 * math.sin(t * 2.2)
            ring = QRadialGradient(w / 2, h / 2, w * 0.52)
            rc = QColor(color)
            rc.setAlphaF(pulse)
            r0 = QColor(color)
            r0.setAlphaF(0.0)
            ring.setColorAt(0.72, rc)
            ring.setColorAt(1.0, r0)
            p.setBrush(QBrush(ring))
            p.setPen(Qt.NoPen)
            p.drawEllipse(self.rect())
            # сам портрет — вписан в круг, чуть «дышит» по вертикали
            bob = math.sin(t * (2.6 if self._state == "thinking" else 1.4)) * (h * 0.008)
            pad = max(2.0, w * 0.045)
            target = QRectF(pad, pad + bob, w - 2 * pad, h - 2 * pad)
            path = QPainterPath()
            path.addEllipse(target)
            p.save()
            p.setClipPath(path)
            p.drawPixmap(target, self._portrait,
                         QRectF(self._portrait.rect()))
            p.restore()
            pen = QPen(color, max(1.6, w * 0.012))
            p.setPen(pen)
            p.setBrush(Qt.NoBrush)
            p.drawEllipse(target)
            p.end()
            return

        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        w, h = self.width(), self.height()
        cx = w / 2
        color = QColor(STATE_COLORS.get(self._state, STATE_COLORS["idle"]))
        t = time.time() - self._t0

        # лёгкое «дыхание» персонажа по вертикали
        bob = math.sin(t * (2.6 if self._state == "thinking" else 1.4)) * (h * 0.012)

        # 1) мягкое свечение позади (пульс)
        pulse = 0.28 + 0.16 * math.sin(t * 2.2)
        glow = QRadialGradient(cx, h * 0.52, w * 0.62)
        gc = QColor(color); gc.setAlphaF(pulse)
        gc2 = QColor(color); gc2.setAlphaF(0.0)
        glow.setColorAt(0.45, gc)
        glow.setColorAt(1.0, gc2)
        p.setBrush(QBrush(glow))
        p.setPen(Qt.NoPen)
        p.drawEllipse(self.rect())

        # 2) вращающиеся орбиты позади персонажа
        for k, (rr, alpha, dash_rot) in enumerate((
                (0.46, 90, 1.0), (0.40, 55, -1.6))):
            pen = QPen(QColor(color.red(), color.green(), color.blue(), alpha), max(1.0, w * 0.008))
            pen.setStyle(Qt.DashLine)
            p.setPen(pen)
            p.setBrush(Qt.NoBrush)
            p.save()
            p.translate(cx, h * 0.5)
            p.rotate(self._rot * dash_rot + k * 40)
            r = w * rr
            p.drawEllipse(int(-r), int(-r), int(r * 2), int(r * 2))
            p.restore()

        # 3) плечи/грудь
        p.setPen(Qt.NoPen)
        body_top = h * 0.70 + bob
        body = QLinearGradient(cx, body_top, cx, h)
        body.setColorAt(0.0, QColor("#2c2444"))   # фиолетовый отлив — палитра KIRA
        body.setColorAt(1.0, QColor("#171226"))
        p.setBrush(QBrush(body))
        path = QPainterPath()
        bw = w * 0.36          # полуширина плеч
        path.moveTo(cx - bw, h)
        path.cubicTo(cx - bw, body_top, cx - w * 0.16, body_top - h * 0.03, cx - w * 0.10, body_top)
        path.lineTo(cx + w * 0.10, body_top)
        path.cubicTo(cx + w * 0.16, body_top - h * 0.03, cx + bw, body_top, cx + bw, h)
        path.closeSubpath()
        p.drawPath(path)

        # тонкая световая кромка на плечах
        p.setPen(QPen(QColor(color.red(), color.green(), color.blue(), 120), max(1.0, w * 0.010)))
        p.setBrush(Qt.NoBrush)
        p.drawPath(path)

        # ядро на груди (пульсирует)
        core_r = w * (0.050 + 0.008 * math.sin(t * 3.1))
        core_g = QRadialGradient(cx, h * 0.87 + bob * 0.4, core_r * 2.4)
        c1 = QColor("white"); c1.setAlphaF(0.95)
        c2 = QColor(color); c2.setAlphaF(0.9)
        c3 = QColor(color); c3.setAlphaF(0.0)
        core_g.setColorAt(0.0, c1)
        core_g.setColorAt(0.35, c2)
        core_g.setColorAt(1.0, c3)
        p.setBrush(QBrush(core_g))
        p.setPen(Qt.NoPen)
        p.drawEllipse(QPoint(int(cx), int(h * 0.87 + bob * 0.4)), int(core_r * 2.2), int(core_r * 2.2))

        # 4) шея
        p.setBrush(QColor("#0f0c1a"))
        p.drawRect(int(cx - w * 0.055), int(h * 0.60 + bob), int(w * 0.11), int(h * 0.12))

        # 5) голова-шлем
        head_cy = h * 0.40 + bob
        hx, hy = w * 0.30, h * 0.30
        head_g = QLinearGradient(cx - hx, head_cy - hy, cx + hx, head_cy + hy)
        head_g.setColorAt(0.0, QColor("#3a3157"))   # шлем в тон тёмно-фиолетовой темы
        head_g.setColorAt(0.5, QColor("#221c38"))
        head_g.setColorAt(1.0, QColor("#120e20"))
        p.setBrush(QBrush(head_g))
        p.setPen(Qt.NoPen)
        p.drawEllipse(QPoint(int(cx), int(head_cy)), int(hx), int(hy))

        # обводка шлема цветом состояния (едва заметная)
        p.setPen(QPen(QColor(color.red(), color.green(), color.blue(), 70), max(1.0, w * 0.008)))
        p.setBrush(Qt.NoBrush)
        p.drawEllipse(QPoint(int(cx), int(head_cy)), int(hx), int(hy))

        # 6) визор — светящийся «глаз»
        vw, vh = hx * 1.18, hy * 0.34
        vis_g = QLinearGradient(cx - vw / 2, head_cy, cx + vw / 2, head_cy)
        vc = QColor(color)
        vis_g.setColorAt(0.0, QColor(vc.red(), vc.green(), vc.blue(), 60))
        vis_g.setColorAt(0.5, QColor(vc.red(), vc.green(), vc.blue(), 230))
        vis_g.setColorAt(1.0, QColor(vc.red(), vc.green(), vc.blue(), 60))
        p.setBrush(QBrush(vis_g))
        p.setPen(Qt.NoPen)
        p.drawRoundedRect(int(cx - vw / 2), int(head_cy - vh / 2), int(vw), int(vh), int(vh / 2), int(vh / 2))
        # белая сердцевина визора
        wc = QColor("white"); wc.setAlphaF(0.55 + 0.2 * math.sin(t * 2.0))
        p.setBrush(wc)
        p.drawRoundedRect(int(cx - vw * 0.30), int(head_cy - vh * 0.16), int(vw * 0.60), int(vh * 0.32),
                          int(vh * 0.16), int(vh * 0.16))

        # 7) LED-кольцо на виске (как у андроидов) — вращающийся сектор
        led_r = w * 0.052
        led_cx, led_cy = cx + hx * 0.80, head_cy - hy * 0.30
        p.setBrush(QColor("#0d0a17"))
        p.drawEllipse(QPoint(int(led_cx), int(led_cy)), int(led_r * 1.5), int(led_r * 1.5))
        pen = QPen(QColor(color), max(1.6, w * 0.014))
        pen.setCapStyle(Qt.RoundCap)
        p.setPen(pen)
        p.setBrush(Qt.NoBrush)
        p.drawArc(int(led_cx - led_r), int(led_cy - led_r), int(led_r * 2), int(led_r * 2),
                  int(-self._rot * 16), int(120 * 16))
        p.setPen(QPen(QColor(255, 255, 255, 140), max(1.0, w * 0.008)))
        p.drawArc(int(led_cx - led_r), int(led_cy - led_r), int(led_r * 2), int(led_r * 2),
                  int((-self._rot + 150) * 16), int(40 * 16))

        # 8) бегущая искра по внешней орбите
        orb_r = w * 0.46
        sa = math.radians(self._rot * 1.6)
        sx = cx + math.cos(sa) * orb_r
        sy = h * 0.5 + math.sin(sa) * orb_r
        p.setPen(Qt.NoPen)
        spark = QColor("white"); spark.setAlphaF(0.85)
        p.setBrush(spark)
        p.drawEllipse(QPoint(int(sx), int(sy)), int(max(1.5, w * 0.012)), int(max(1.5, w * 0.012)))
        p.end()

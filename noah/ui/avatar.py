"""Оверлей-аватар Ной: живой 3D (Three.js + VRM) и детализированный 2D (QPainter).

Особенности:
  • всегда поверх окон (в режиме оверлея), без рамки, прозрачный фон;
  • встроенные живые 3D/2D персонажи: «android» (Ной — Кибер-Андроид Core) и «aria-3d» (Ария — Астральный Оракул);
  • поддержка 39 моделей каталога Grab3D (CC0) и своих .vrm / .glb файлов с костями/авто-ригом;
  • живое поведение: дыхание, моргание, полноэкранное слежение взглядом за курсором,
    липсинк при речи, микроэмоции, жесты/действия и свободная прогулка вдоль края экрана;
  • перетаскивание мышью с запоминанием позиции (data/avatar_pos.json),
    регулируемый размер и ракурс («Портрет / По пояс / Полный рост»).
"""
import json
import math
import random
import time
from pathlib import Path
from urllib.parse import quote

from PySide6.QtCore import Qt, QTimer, QPoint, QPointF, QRectF, Signal
from PySide6.QtGui import (
    QPainter,
    QColor,
    QRadialGradient,
    QPen,
    QBrush,
    QPainterPath,
    QRegion,
    QPixmap,
)
try:
    from PySide6.QtGui import QCursor as _RawQCursor
except Exception:
    _RawQCursor = None
from PySide6.QtWidgets import QWidget, QMenu, QApplication

from noah import DATA_DIR
from noah.avatar_effects import PettingTracker, compute_audio_beat, is_edge_docked
from noah.ui import avatar_lib as alib
from noah.ui.avatar_lib import Web3DAssetServer

try:
    from PySide6.QtCore import QUrl as _RawQUrl
    from PySide6.QtWebEngineWidgets import QWebEngineView as _RawWebEngineView
    from PySide6.QtWebEngineCore import QWebEngineSettings as _RawWebEngineSettings
    _HAS_WEBENGINE = (
        isinstance(QWidget, type)
        and isinstance(_RawWebEngineView, type)
        and issubclass(_RawWebEngineView, QWidget)
    )
except Exception:
    _RawQUrl = None
    _RawWebEngineView = None
    _RawWebEngineSettings = None
    _HAS_WEBENGINE = False

POS_FILE = Path(DATA_DIR) / "avatar_pos.json"


def _set_transparent_attrs(widget) -> None:
    """Безопасно выставить флаги настоящей альфа-прозрачности (вкл. Windows WebEngine)."""
    for attr_name, val in (
        ("WA_TranslucentBackground", True),
        ("WA_NoSystemBackground", True),
        ("WA_OpaquePaintEvent", False),
    ):
        flag = getattr(Qt, attr_name, None)
        if flag is not None:
            try:
                widget.setAttribute(flag, val)
            except Exception:
                pass
    try:
        widget.setAutoFillBackground(False)
    except Exception:
        pass


class _AvatarMouseOverlay(QWidget):
    """Прозрачная прослойка над QWebEngineView: перехватывает клики, hover и drag окна."""

    def __init__(self, owner: "Avatar") -> None:
        super().__init__(owner)
        self._owner = owner
        _set_transparent_attrs(self)
        try:
            self.setMouseTracking(True)
        except Exception:
            pass

    def paintEvent(self, _event) -> None:  # noqa: N802
        try:
            p = QPainter(self)
            comp = getattr(QPainter, "CompositionMode_Source", None)
            if comp is not None:
                p.setCompositionMode(comp)
            p.fillRect(self.rect(), QColor(0, 0, 0, 0))
            p.end()
        except Exception:
            pass

    def mousePressEvent(self, event) -> None:  # noqa: N802
        self._owner.mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        self._owner.mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        self._owner.mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event) -> None:  # noqa: N802
        self._owner.mouseDoubleClickEvent(event)

    def contextMenuEvent(self, event) -> None:  # noqa: N802
        self._owner.contextMenuEvent(event)


STATE_COLORS = {
    "idle":            QColor("#22d3ee"),   # голубой
    "listening":       QColor("#38bdf8"),   # небесно-голубой (слушает)
    "thinking":        QColor("#a78bfa"),   # фиолетовый
    "acting":          QColor("#f59e0b"),   # янтарный
    "waiting_confirm": QColor("#f472b6"),   # розовый
    "error":           QColor("#ef4444"),   # красный
}

VALID_EMOTIONS = ("neutral", "happy", "curious", "focused", "alert")
VALID_CAMERA_MODES = ("portrait", "bust", "full")

_STATE_DEFAULT_EMOTION = {
    "idle": "neutral",
    "listening": "alert",
    "thinking": "curious",
    "acting": "focused",
    "waiting_confirm": "alert",
    "error": "alert",
}


def _sig(*types):
    """Создать PySide6 Signal с типом или безопасный заглушечный Signal() в тестах."""
    try:
        return Signal(*types)
    except TypeError:
        return Signal()


class Avatar(QWidget):
    openPanelRequested = _sig()
    openGalleryRequested = _sig()
    hideRequested = _sig()
    quitRequested = _sig()
    sizeChanged = _sig(int)
    cameraModeChanged = _sig(str)
    roamingChanged = _sig(bool)
    perchingChanged = _sig(bool)

    def __init__(self, size: int = 160, fps: int = 20, parent=None,
                 renderer: str | None = None, embedded: bool = False,
                 camera_mode: str = "portrait", roaming: bool | None = None,
                 perching: bool | None = None):
        super().__init__(parent)
        self._embedded = bool(embedded)
        size = max(80, min(360, int(size or 160)))
        self.setFixedSize(size, size)
        if not self._embedded:
            self.setWindowFlags(
                Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool
            )
        _set_transparent_attrs(self)
        try:
            self.setMouseTracking(True)
        except Exception:
            pass

        self._state = "idle"
        self._rot = 0.0
        self._t0 = time.time()
        self._drag_off = QPoint()
        self._dragging = False
        self._moved = False
        self._orbit_dragging = False
        self._orbit_last = None
        self._orbit_moved = False

        # Живость аватара: моргание, саккады взгляда, речь, наведение, микроэмоции и прогулка
        self._speaking = False
        self._speech_level = 0.0
        self._speech_target = 0.0
        self._emotion = "neutral"
        self._emotion_until = 0.0
        self._blink_t0 = 0.0
        self._blink_dur = 0.16
        self._blink_next_t = self._t0 + 2.8
        self._blink_double = False
        self._gaze_x = 0.0
        self._gaze_y = 0.0
        self._gaze_tx = 0.0
        self._gaze_ty = 0.0
        self._gaze_next_t = self._t0 + 1.5
        self._pointer_until = 0.0
        self._tilt_deg = 0.0
        self._last_cursor_xy: tuple[int, int] | None = None
        self._last_ptr_push_ts = 0.0
        self._last_ptr_nx = 0.0
        self._last_ptr_ny = 0.0
        self._last_orbit_push_ts = 0.0
        self._orbit_accum_dx = 0.0
        self._orbit_accum_dy = 0.0
        self._action_name = ""
        self._action_until = 0.0
        self._beat_level = 0.0
        self._sleeping = False
        self._pet_tracker = PettingTracker()
        self._idle_since_ts = self._t0

        # Свободное перемещение по экрану (roaming) для живого оверлея
        if roaming is None:
            try:
                from noah import config as cfgmod
                _ui_cfg = cfgmod.load().get("ui", {})
                roaming = bool(_ui_cfg.get("avatar_roaming", True))
            except Exception:
                roaming = True
        self._roaming_enabled = (not self._embedded) and bool(roaming)
        if perching is None:
            try:
                from noah import config as cfgmod
                _ui_cfg = cfgmod.load().get("ui", {})
                perching = bool(_ui_cfg.get("avatar_perch", True))
            except Exception:
                perching = True
        self._perch_enabled = (not self._embedded) and bool(perching)
        self._perch_window_title = ""
        self._roam_active = False
        self._roam_start_xy = (0, 0)
        self._roam_target_xy = (0, 0)
        self._roam_t0 = 0.0
        self._roam_dur = 3.2
        self._roam_next_t = self._t0 + random.uniform(9.0, 15.0)
        self._roam_last_move_push = 0.0

        cam_norm = str(camera_mode or "portrait").strip().lower()
        self._camera_mode = cam_norm if cam_norm in VALID_CAMERA_MODES else "portrait"

        # QtWebEngine + Three.js + @pixiv/three-vrm с откатом на QPainter
        self._web_view = None
        self._web_overlay = None
        self._web_server: Web3DAssetServer | None = None
        self._web_ready = False
        self._web_failed = False
        self._web_loaded_style = ""
        self._web_loaded_model = ""
        self._web_probe_retries = 0
        if renderer is None:
            try:
                from noah import config as cfgmod
                renderer = str(cfgmod.load().get("ui", {}).get("avatar_renderer", "auto") or "auto")
            except Exception:
                renderer = "auto"
        rnorm = str(renderer or "auto").strip().lower()
        self._renderer_pref = rnorm if rnorm in ("auto", "web3d", "qpainter") else "auto"

        # Стиль аватара (android / aria-3d / Grab3D / свой .vrm/.glb)
        self._style = "android"
        self._paused = False
        self._fps_2d = max(5, int(fps or 20))
        self._sprites: dict[str, QPixmap] = {}
        self._portrait: QPixmap | None = None
        self._load_style()
        self._sync_web3d_backend()

        self._apply_click_through()

        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self._timer_ms = self._desired_timer_interval()
        self._timer.start(self._timer_ms)

        # Отдельный лёгкий таймер полноэкранного слежения за курсором и плавной прогулки (~28 Гц)
        self._cursor_timer = QTimer(self)
        self._cursor_timer.timeout.connect(self._tick_cursor_and_roam)
        self._cursor_timer.start(35)

    def _desired_timer_interval(self) -> int:
        if self.renderer_mode() == "web3d":
            # В Web3D рендерит сам Three.js loop; Qt-таймер нужен лишь для затухания эмоций/речи
            return 200
        return max(16, int(1000 / self._fps_2d))

    def _sync_timer_rate(self) -> None:
        if not hasattr(self, "_timer") or self._timer is None:
            return
        ms = self._desired_timer_interval()
        if getattr(self, "_timer_ms", None) == ms:
            return
        self._timer_ms = ms
        if hasattr(self._timer, "setInterval"):
            self._timer.setInterval(ms)
        else:
            self._timer.start(ms)

    def set_paused(self, paused: bool) -> None:
        """Поставить на паузу анимацию и Web3D-рендер (для скрытых превью и экономии CPU/GPU)."""
        p = bool(paused)
        self._paused = p
        if p:
            self._timer.stop()
            if hasattr(self, "_cursor_timer") and self._cursor_timer is not None:
                self._cursor_timer.stop()
        elif not hasattr(self, "isVisible") or self.isVisible():
            self._timer_ms = self._desired_timer_interval()
            self._timer.start(self._timer_ms)
            if hasattr(self, "_cursor_timer") and self._cursor_timer is not None:
                self._cursor_timer.start(35)
        self._run_js(
            f"window.NoahAvatarAPI && window.NoahAvatarAPI.setPaused({'true' if p else 'false'});"
        )

    def _style_uses_web3d(self, style: str | None = None) -> bool:
        st = style if style is not None else self._style
        if alib.is_builtin(st):
            return True
        mp = alib.resolve_3d_model_path(st)
        return bool(mp is not None and mp.suffix.lower() in (".vrm", ".glb", ".gltf"))

    def renderer_mode(self) -> str:
        """Текущий активный режим отрисовки: 'web3d' или 'qpainter'."""
        if (
            self._web_view is not None
            and not self._web_failed
            and self._renderer_pref != "qpainter"
            and self._style_uses_web3d()
        ):
            return "web3d"
        return "qpainter"

    def set_renderer(self, renderer: str) -> str:
        """Переключить режим рендера на лету ('auto' | 'web3d' | 'qpainter')."""
        rnorm = str(renderer or "auto").strip().lower()
        self._renderer_pref = rnorm if rnorm in ("auto", "web3d", "qpainter") else "auto"
        if self._renderer_pref != "qpainter":
            self._web_failed = False
        self._sync_web3d_backend()
        self._apply_click_through()
        self.update()
        return self.renderer_mode()

    def set_size(self, size: int) -> None:
        """Изменить размер окна аватара на лету."""
        sz = max(80, min(360, int(size or 160)))
        self.setFixedSize(sz, sz)
        self._sync_web3d_geometry(sz, sz)
        self._apply_click_through()
        self.update()

    def _sync_web3d_geometry(self, w: int | None = None, h: int | None = None) -> None:
        vw = int(w if w is not None else self.width())
        vh = int(h if h is not None else self.height())
        if self._web_view is not None:
            try:
                self._web_view.setGeometry(0, 0, vw, vh)
            except Exception:
                pass
        if self._web_overlay is not None:
            try:
                self._web_overlay.setGeometry(0, 0, vw, vh)
            except Exception:
                pass

    def resizeEvent(self, event) -> None:  # noqa: N802
        self._sync_web3d_geometry()
        try:
            super().resizeEvent(event)
        except Exception:
            pass

    def set_camera_mode(self, mode: str) -> None:
        """Выбрать ракурс камеры ('portrait' | 'bust' | 'full')."""
        m = str(mode or "portrait").strip().lower()
        if m not in VALID_CAMERA_MODES:
            m = "portrait"
        self._camera_mode = m
        self._run_js(
            f"window.NoahAvatarAPI && window.NoahAvatarAPI.setCameraMode({json.dumps(m)});"
        )
        if self.renderer_mode() != "web3d":
            self.update()

    def trigger_nod(self) -> None:
        """Дружелюбный кивок при взаимодействии."""
        self._run_js("window.NoahAvatarAPI && window.NoahAvatarAPI.triggerNod();")

    def trigger_action(self, action: str, duration: float = 2.0) -> None:
        """Выполнить разовую живую анимацию ('wave' | 'celebrate' | 'stretch' | 'think' | 'nod')."""
        act = str(action or "wave").strip().lower()
        dur = max(0.6, min(6.0, float(duration or 2.0)))
        self._action_name = act
        self._action_until = time.time() + dur
        self._run_js(
            f"window.NoahAvatarAPI && window.NoahAvatarAPI.triggerAction({json.dumps(act)}, {dur:.2f});"
        )

    def set_roaming(self, enabled: bool) -> None:
        """Включить или выключить свободное перемещение живого аватара по экрану."""
        flag = bool(enabled) and (not self._embedded)
        self._roaming_enabled = flag
        if not flag and self._roam_active:
            self._roam_active = False
            self._push_web3d_moving(0.0, 0.0)
        self._roam_next_t = time.time() + 4.0

    def set_perching(self, enabled: bool) -> None:
        """Включить или выключить присаживание аватара на верхние кромки открытых окон."""
        self._perch_enabled = bool(enabled) and (not self._embedded)
        if not self._perch_enabled:
            self._perch_window_title = ""

    def _tick_cursor_and_roam(self) -> None:
        if getattr(self, "_paused", False):
            return
        now = time.time()
        self._poll_global_cursor(now)
        self._step_roaming(now)

    def _poll_global_cursor(self, now: float | None = None) -> None:
        """Полноэкранное слежение взглядом и головой за курсором во всех мониторах."""
        if _RawQCursor is None or not hasattr(self, "mapToGlobal"):
            return
        try:
            if hasattr(self, "isVisible") and not self.isVisible():
                return
            gpos = _RawQCursor.pos()
            gx, gy = int(gpos.x()), int(gpos.y())
        except Exception:
            return
        t = time.time() if now is None else float(now)
        last = getattr(self, "_last_cursor_xy", None)
        if last is not None and abs(gx - last[0]) < 2 and abs(gy - last[1]) < 2:
            return
        self._last_cursor_xy = (gx, gy)
        try:
            center = self.mapToGlobal(QPoint(self.width() // 2, self.height() // 2))
            scr = None
            if hasattr(QApplication, "screenAt"):
                scr = QApplication.screenAt(center)
            if scr is None and hasattr(QApplication, "primaryScreen"):
                scr = QApplication.primaryScreen()
            avail = scr.availableGeometry() if scr is not None else None
            scr_w = float(avail.width()) if avail is not None else 1920.0
            scr_h = float(avail.height()) if avail is not None else 1080.0
            dx = float(gx - center.x())
            dy = float(gy - center.y())
        except Exception:
            return
        nx = math.tanh(dx / max(220.0, scr_w * 0.28))
        # Qt: Y сверху вниз, в 3D: +1 = ВВЕРХ, -1 = ВНИЗ
        ny = -math.tanh(dy / max(180.0, scr_h * 0.28))
        self._gaze_tx = nx * 0.72
        self._gaze_ty = -ny * 0.55
        self._pointer_until = t + 2.8
        self._push_web3d_pointer(nx, ny)

    @staticmethod
    def _visible_panel_rects(self_widget) -> list:
        """Прямоугольники видимых окон панели (чтобы прогулка не закрывала кнопки и галерею)."""
        rects = []
        if not hasattr(QApplication, "topLevelWidgets"):
            return rects
        try:
            for wdg in QApplication.topLevelWidgets():
                if wdg is self_widget:
                    continue
                if hasattr(wdg, "isVisible") and not wdg.isVisible():
                    continue
                if hasattr(wdg, "isMinimized") and wdg.isMinimized():
                    continue
                if not hasattr(wdg, "geometry"):
                    continue
                g = wdg.geometry()
                if g.width() >= 420 and g.height() >= 320:
                    rects.append(g)
        except Exception:
            pass
        return rects

    def _pick_roam_target(self, avail, w: int, h: int, cur_pos):
        """Подобрать точку прогулки по краю экрана, избегая перекрытия открытой панели."""
        margin = 20
        min_x = avail.left() + margin
        max_x = max(min_x, avail.right() - w - margin)
        min_y = avail.top() + margin
        max_y = max(min_y, avail.bottom() - h - margin)

        panel_rects = self._visible_panel_rects(self)
        if getattr(self, "_perch_enabled", False) and random.random() < 0.58:
            try:
                from noah.ui.window_perch import (
                    ScreenBounds,
                    enumerate_desktop_windows,
                    select_perch_spot,
                )
                wins = enumerate_desktop_windows(exclude_titles=("Ной", "Noah"))
                scr_bounds = ScreenBounds(avail.left(), avail.top(), avail.right(), avail.bottom())
                avoid = [
                    (pr.left(), pr.top(), pr.right(), pr.bottom())
                    for pr in panel_rects
                ]
                spot = select_perch_spot(
                    wins,
                    scr_bounds,
                    w,
                    h,
                    cur_pos=(cur_pos.x(), cur_pos.y()),
                    avoid_rects=avoid,
                )
                if spot is not None:
                    self._perch_window_title = spot[2]
                    return spot[0], spot[1]
            except Exception:
                pass
        self._perch_window_title = ""
        cands: list[tuple[int, int]] = []
        for _ in range(18):
            roll = random.random()
            if roll < 0.50:
                tx = random.randint(min_x, max_x)
                ty = max(min_y, max_y - random.randint(0, 46))
            elif roll < 0.78:
                tx = max(min_x, max_x - random.randint(0, 36))
                ty = random.randint(min_y + int((max_y - min_y) * 0.25), max_y)
            else:
                tx = min_x + random.randint(0, 36)
                ty = random.randint(min_y + int((max_y - min_y) * 0.25), max_y)
            cands.append((tx, ty))
        # Крайние углы экрана всегда в запасе
        cands.extend([
            (max_x, max_y),
            (min_x, max_y),
            (max_x, min_y + int((max_y - min_y) * 0.6)),
            (min_x, min_y + int((max_y - min_y) * 0.6)),
        ])

        def _overlap_area(px: int, py: int) -> int:
            area = 0
            for pr in panel_rects:
                # Безопаснее держать оверлей вне центральной зоны панели, у края допускаем малый нахлёст
                ix1 = max(px, pr.left())
                iy1 = max(py, pr.top())
                ix2 = min(px + w, pr.right())
                iy2 = min(py + h, pr.bottom())
                if ix2 > ix1 and iy2 > iy1:
                    area += (ix2 - ix1) * (iy2 - iy1)
                    # Штраф за наезд ближе к центру панели
                    pcx, pcy = (pr.left() + pr.right()) / 2.0, (pr.top() + pr.bottom()) / 2.0
                    dist_c = math.hypot((px + w / 2.0) - pcx, (py + h / 2.0) - pcy)
                    if dist_c < min(pr.width(), pr.height()) * 0.36:
                        area += w * h * 3
            return area

        best_free = [pt for pt in cands if _overlap_area(pt[0], pt[1]) == 0 and math.hypot(pt[0] - cur_pos.x(), pt[1] - cur_pos.y()) >= 90]
        if best_free:
            # Предпочитаем уютный ближний/средний перелёт/шаг (110..420 px), а не через весь экран
            near = [pt for pt in best_free if 100 <= math.hypot(pt[0] - cur_pos.x(), pt[1] - cur_pos.y()) <= 440]
            return random.choice(near or best_free[:6])
        # Если панель на весь экран — выбираем точку с минимальным перекрытием центра (нижние углы)
        scored = sorted(
            cands,
            key=lambda pt: (_overlap_area(pt[0], pt[1]), abs(math.hypot(pt[0] - cur_pos.x(), pt[1] - cur_pos.y()) - 240.0)),
        )
        return scored[0]

    def _step_roaming(self, now: float) -> None:
        """Плавное безопасное перемещение оверлей-аватара вдоль краёв экрана."""
        if self._embedded or not getattr(self, "_roaming_enabled", False):
            return
        if self._dragging or self._orbit_dragging:
            if self._roam_active:
                self._roam_active = False
                self._push_web3d_moving(0.0, 0.0)
            return
        if not hasattr(QApplication, "primaryScreen") or not hasattr(self, "pos"):
            return
        try:
            if hasattr(self, "isVisible") and not self.isVisible():
                return
            # Если пользователь навёл курсор прямо на аватара — замираем пообщаться
            if _RawQCursor is not None and hasattr(self, "rect") and hasattr(self, "mapFromGlobal"):
                local_pt = self.mapFromGlobal(_RawQCursor.pos())
                if self.rect().adjusted(-18, -18, 18, 18).contains(local_pt):
                    if self._roam_active:
                        self._roam_active = False
                        self._push_web3d_moving(0.0, 0.0)
                    self._roam_next_t = max(self._roam_next_t, now + 6.0)
                    return
        except Exception:
            pass

        if self._state in ("listening", "waiting_confirm", "acting") or self._speaking:
            if self._roam_active:
                self._roam_active = False
                self._push_web3d_moving(0.0, 0.0)
            self._roam_next_t = max(self._roam_next_t, now + 5.0)
            return

        if not self._roam_active:
            if now < self._roam_next_t:
                return
            try:
                cur_pos = self.pos()
                scr = QApplication.screenAt(cur_pos) if hasattr(QApplication, "screenAt") else None
                if scr is None:
                    scr = QApplication.primaryScreen()
                if scr is None:
                    return
                avail = scr.availableGeometry()
                w, h = self.width(), self.height()
                tx, ty = self._pick_roam_target(avail, w, h, cur_pos)

                dist = math.hypot(tx - cur_pos.x(), ty - cur_pos.y())
                if dist < 90:
                    self._roam_next_t = now + 5.0
                    return
                # Ограничиваем разовый шаг прогулки, чтобы движение оставалось спокойным
                if dist > 480.0:
                    scale_d = 480.0 / dist
                    tx = int(round(cur_pos.x() + (tx - cur_pos.x()) * scale_d))
                    ty = int(round(cur_pos.y() + (ty - cur_pos.y()) * scale_d))
                    dist = math.hypot(tx - cur_pos.x(), ty - cur_pos.y())
                px_per_sec = max(52.0, min(84.0, float(self.width() or 150) * 0.46))
                self._roam_start_xy = (cur_pos.x(), cur_pos.y())
                self._roam_target_xy = (tx, ty)
                self._roam_t0 = now
                self._roam_px_per_sec = px_per_sec
                self._roam_dur = max(2.0, min(9.5, dist / px_per_sec))
                self._roam_active = True
            except Exception:
                self._roam_next_t = now + 12.0
            return

        # Анимация шага/перелёта (Ease-In-Out), синхронизированная со скоростью шага 3D-сцены
        u = (now - self._roam_t0) / max(0.2, self._roam_dur)
        if u >= 1.0:
            tx, ty = self._roam_target_xy
            try:
                self.move(int(tx), int(ty))
            except Exception:
                pass
            self._roam_active = False
            self._push_web3d_moving(0.0, 0.0, 0.0)
            self._roam_next_t = now + random.uniform(14.0, 24.0)
            return
        s = u * u * (3.0 - 2.0 * u)
        # Производная кубического smoothstep: мгновенная скорость в px/s
        ds_du = 6.0 * u * (1.0 - u)
        sx, sy = self._roam_start_xy
        tx, ty = self._roam_target_xy
        nx_pos = int(round(sx + (tx - sx) * s))
        ny_pos = int(round(sy + (ty - sy) * s))
        try:
            self.move(nx_pos, ny_pos)
        except Exception:
            pass
        if now - getattr(self, "_roam_last_move_push", 0.0) >= 0.06:
            self._roam_last_move_push = now
            dx_total = tx - sx
            dy_total = ty - sy
            dist_total = max(1.0, math.hypot(dx_total, dy_total))
            cur_px_s = (dist_total / max(0.2, self._roam_dur)) * max(0.2, ds_du)
            self._push_web3d_moving(dx_total / dist_total, -dy_total / dist_total, cur_px_s)

    def _sync_web3d_backend(self) -> None:
        """Поднять или скрыть QtWebEngine 3D-виджет в зависимости от настроек и стиля."""
        want_web = (
            _HAS_WEBENGINE
            and self._renderer_pref != "qpainter"
            and not self._web_failed
            and self._style_uses_web3d()
            and alib.web3d_ready()
        )
        if not want_web:
            if self._web_view is not None:
                try:
                    self._web_view.hide()
                except Exception:
                    pass
            if self._web_overlay is not None:
                try:
                    self._web_overlay.hide()
                except Exception:
                    pass
            return

        if self._web_view is None:
            try:
                srv = Web3DAssetServer()
                port = srv.start()
                view = _RawWebEngineView(self)
                view.setGeometry(0, 0, self.width(), self.height())
                page = view.page()
                if self._embedded:
                    view.setStyleSheet("background: #131129; border-radius: 14px;")
                    page.setBackgroundColor(QColor("#131129"))
                else:
                    _set_transparent_attrs(view)
                    view.setStyleSheet("background: transparent;")
                    page.setBackgroundColor(QColor(0, 0, 0, 0))
                if _RawWebEngineSettings is not None:
                    try:
                        st = view.settings()
                        st.setAttribute(_RawWebEngineSettings.WebGLEnabled, True)
                        st.setAttribute(_RawWebEngineSettings.Accelerated2dCanvasEnabled, True)
                        if hasattr(_RawWebEngineSettings, "ShowScrollBars"):
                            st.setAttribute(_RawWebEngineSettings.ShowScrollBars, False)
                    except Exception:
                        pass

                def _on_loaded(ok: bool) -> None:
                    if not ok:
                        self._fallback_to_qpainter("страница 3D-сцены не загрузилась")
                        return
                    self._web_ready = True
                    self._probe_webgl_and_sync()

                def _on_crashed(*_a) -> None:
                    self._fallback_to_qpainter("процесс WebEngine завершился — откат на QPainter")

                view.loadFinished.connect(_on_loaded)
                try:
                    view.renderProcessTerminated.connect(_on_crashed)
                except Exception:
                    pass

                overlay = _AvatarMouseOverlay(self)
                overlay.setGeometry(0, 0, self.width(), self.height())
                overlay.show()
                overlay.raise_()

                self._web_server = srv
                self._web_view = view
                self._web_overlay = overlay
                self._web_probe_retries = 0
                bg_mode = "stage" if self._embedded else "transparent"
                qurl = (
                    f"http://127.0.0.1:{port}/?style={quote(self._style)}"
                    f"&cam={quote(self._camera_mode)}&bg={bg_mode}"
                )
                mp = alib.resolve_3d_model_path(self._style)
                mtag = ""
                if mp is not None and mp.suffix.lower() in (".vrm", ".glb", ".gltf"):
                    murl = srv.model_url_for_path(mp)
                    if murl:
                        try:
                            mtag = str(mp.stat().st_mtime_ns)
                            murl = f"{murl}?t={mtag}"
                        except Exception:
                            mtag = str(mp)
                        qurl += f"&model={quote(murl)}"
                self._web_loaded_style = self._style
                self._web_loaded_model = f"{mp or ''}:{mtag}"
                view.load(_RawQUrl(qurl))
            except Exception as e:
                self._fallback_to_qpainter(f"ошибка инициализации WebEngine: {e}")
                return

        if self._web_view is not None and not self._web_failed:
            self._web_view.setGeometry(0, 0, self.width(), self.height())
            self._web_view.show()
            if self._web_overlay is not None:
                self._web_overlay.setGeometry(0, 0, self.width(), self.height())
                self._web_overlay.show()
                self._web_overlay.raise_()
            if self._web_ready:
                self._push_web3d_style()

    def _fallback_to_qpainter(self, reason: str) -> None:
        self._web_failed = True
        self._web_ready = False
        if self._web_view is not None:
            try:
                self._web_view.hide()
            except Exception:
                pass
        if self._web_overlay is not None:
            try:
                self._web_overlay.hide()
            except Exception:
                pass
        try:
            from noah import journal
            journal.log("аватар", reason)
        except Exception:
            pass
        self._apply_click_through()
        self.update()

    def _run_js(self, code: str, cb=None) -> None:
        if self._web_view is None or self._web_failed or not self._web_ready:
            return
        try:
            page = self._web_view.page()
            if cb is not None:
                page.runJavaScript(code, cb)
            else:
                page.runJavaScript(code)
        except Exception:
            pass

    def _cur_model_signature(self) -> tuple[str, str]:
        mp = alib.resolve_3d_model_path(self._style)
        if mp is not None and mp.suffix.lower() in (".vrm", ".glb", ".gltf"):
            try:
                return str(mp), str(mp.stat().st_mtime_ns)
            except Exception:
                return str(mp), ""
        return "", ""

    def _probe_webgl_and_sync(self) -> None:
        def _after_probe(status) -> None:
            if status in ("nogl", False):
                self._fallback_to_qpainter("WebGL недоступен в драйвере — откат на QPainter")
                return
            if status != "ok":
                retries = getattr(self, "_web_probe_retries", 0)
                if retries < 24 and self._web_ready and not self._web_failed:
                    self._web_probe_retries = retries + 1
                    QTimer.singleShot(150, self._probe_webgl_and_sync)
                    return
                self._fallback_to_qpainter("3D-сцена WebEngine не инициализировалась — откат на QPainter")
                return
            mp_str, mtag = self._cur_model_signature()
            cur_sig = f"{mp_str}:{mtag}"
            if self._style != getattr(self, "_web_loaded_style", "") or cur_sig != getattr(self, "_web_loaded_model", ""):
                self._push_web3d_style()
            self._push_web3d_state()
            self._push_web3d_emotion()
            self._push_web3d_speaking()
            self._sync_timer_rate()
            if getattr(self, "_paused", False):
                self._run_js("window.NoahAvatarAPI && window.NoahAvatarAPI.setPaused(true);")

        self._run_js(
            "window.NoahAvatarAPI ? (window.NoahAvatarAPI.hasWebGL() ? 'ok' : 'nogl') : 'pending'",
            _after_probe,
        )

    def _push_web3d_style(self) -> None:
        if self._web_server is None:
            return
        mp = alib.resolve_3d_model_path(self._style)
        murl = ""
        mtag = ""
        if mp is not None and mp.suffix.lower() in (".vrm", ".glb", ".gltf"):
            murl = self._web_server.model_url_for_path(mp)
            if murl:
                try:
                    mtag = str(mp.stat().st_mtime_ns)
                    murl = f"{murl}?t={mtag}"
                except Exception:
                    pass
        self._web_loaded_style = self._style
        self._web_loaded_model = f"{mp or ''}:{mtag}"
        self._run_js(
            f"window.NoahAvatarAPI && (window.NoahAvatarAPI.setCameraMode({json.dumps(self._camera_mode)}), "
            f"window.NoahAvatarAPI.setStyle({json.dumps(self._style)}, {json.dumps(murl)}));"
        )

    def _push_web3d_state(self) -> None:
        self._run_js(
            f"window.NoahAvatarAPI && window.NoahAvatarAPI.setState({json.dumps(self._state)});"
        )

    def _push_web3d_emotion(self) -> None:
        self._run_js(
            f"window.NoahAvatarAPI && window.NoahAvatarAPI.setEmotion({json.dumps(self._emotion)});"
        )

    def _push_web3d_speaking(self) -> None:
        self._run_js(
            f"window.NoahAvatarAPI && window.NoahAvatarAPI.setSpeaking("
            f"{'true' if self._speaking else 'false'}, {float(self._speech_level):.3f});"
        )

    def _push_web3d_beat(self) -> None:
        self._run_js(
            f"window.NoahAvatarAPI && window.NoahAvatarAPI.setBeat({float(self._beat_level):.3f});"
        )

    def _push_web3d_sleep(self) -> None:
        self._run_js(
            f"window.NoahAvatarAPI && window.NoahAvatarAPI.setSleeping({'true' if self._sleeping else 'false'});"
        )

    def _push_web3d_pointer(self, nx: float, ny: float) -> None:
        now = time.time()
        last_t = getattr(self, "_last_ptr_push_ts", 0.0)
        lnx = getattr(self, "_last_ptr_nx", 0.0)
        lny = getattr(self, "_last_ptr_ny", 0.0)
        if (now - last_t) < 0.028 and abs(nx - lnx) < 0.025 and abs(ny - lny) < 0.025:
            return
        self._last_ptr_push_ts = now
        self._last_ptr_nx = float(nx)
        self._last_ptr_ny = float(ny)
        self._run_js(
            f"window.NoahAvatarAPI && window.NoahAvatarAPI.setPointer({float(nx):.3f}, {float(ny):.3f});"
        )

    def _push_web3d_moving(self, vx: float, vy: float, px_per_sec: float = 0.0) -> None:
        self._run_js(
            f"window.NoahAvatarAPI && window.NoahAvatarAPI.setMoving({float(vx):.3f}, {float(vy):.3f}, {float(px_per_sec):.1f});"
        )

    def _push_web3d_orbit(self, dyaw: float, dpitch: float) -> None:
        now = time.time()
        self._orbit_accum_dx = getattr(self, "_orbit_accum_dx", 0.0) + float(dyaw)
        self._orbit_accum_dy = getattr(self, "_orbit_accum_dy", 0.0) + float(dpitch)
        if (now - getattr(self, "_last_orbit_push_ts", 0.0)) < 0.028:
            return
        self._last_orbit_push_ts = now
        dx_out, dy_out = self._orbit_accum_dx, self._orbit_accum_dy
        self._orbit_accum_dx = 0.0
        self._orbit_accum_dy = 0.0
        self._run_js(
            f"window.NoahAvatarAPI && window.NoahAvatarAPI.setOrbit({dx_out:.4f}, {dy_out:.4f});"
        )

    def reset_orbit(self) -> None:
        """Сбросить угол обзора 3D-сцены в предпросмотре."""
        self._run_js("window.NoahAvatarAPI && window.NoahAvatarAPI.resetOrbit();")

    def shutdown_web3d(self) -> None:
        """Остановить локальный asset-сервер 3D-аватара и освободить WebEngine."""
        self._web_ready = False
        self._web_loaded_style = ""
        self._web_loaded_model = ""
        if self._web_overlay is not None:
            try:
                self._web_overlay.hide()
                self._web_overlay.deleteLater()
            except Exception:
                pass
            self._web_overlay = None
        if self._web_view is not None:
            try:
                self._web_view.hide()
                self._web_view.stop()
                self._web_view.deleteLater()
            except Exception:
                pass
            self._web_view = None
        if self._web_server is not None:
            try:
                self._web_server.stop()
            except Exception:
                pass
            self._web_server = None

    def closeEvent(self, event) -> None:  # noqa: N802
        self.shutdown_web3d()
        try:
            super().closeEvent(event)
        except Exception:
            pass

    # ------------------------------------------------------------ маска кликов
    def _apply_click_through(self) -> None:
        """Мимо силуэта мышь проходит насквозь (отключается в настройках или в preview)."""
        if self._embedded:
            self.clearMask()
            return
        from noah import config as cfgmod
        try:
            enabled = bool(cfgmod.load().get("ui", {}).get("avatar_click_through", True))
        except Exception:
            enabled = True
        if not enabled:
            self.clearMask()
            return
        w, h = self.width(), self.height()
        if self.renderer_mode() == "web3d":
            self.clearMask()
            return
        if not alib.is_builtin(self._style):
            if self._sprites:
                self.clearMask()
            elif self._portrait is not None:
                pad = max(14, int(w * 0.17))
                self.setMask(QRegion(pad, pad, max(1, w - 2 * pad), max(1, h - 2 * pad), QRegion.Ellipse))
            else:
                self.clearMask()
            return
        pad = max(6, int(min(w, h) * 0.04))
        self.setMask(QRegion(pad, pad, max(1, w - 2 * pad), max(1, h - 2 * pad), QRegion.Ellipse))

    # ------------------------------------------------------------ поведение
    def _blink_factor(self, now: float | None = None) -> float:
        """Текущее закрытие глаз при моргании: 0.0 (открыто) .. 1.0 (закрыто)."""
        t = time.time() if now is None else float(now)
        if self._blink_t0 > 0.0:
            elapsed = t - self._blink_t0
            if 0.0 <= elapsed <= self._blink_dur:
                phase = elapsed / max(0.05, self._blink_dur)
                return math.sin(phase * math.pi)
        return 0.0

    def _step_liveness(self, now: float | None = None) -> None:
        """Обновить моргание, микросаккады взгляда, речь и наклон головы."""
        t = time.time() if now is None else float(now)
        if self._emotion_until > 0.0 and t >= self._emotion_until:
            self._emotion_until = 0.0
            self._emotion = _STATE_DEFAULT_EMOTION.get(self._state, "neutral")
            self._push_web3d_emotion()

        if t >= self._blink_next_t:
            self._blink_t0 = t
            self._blink_dur = 0.15 if self._state != "thinking" else 0.19
            if self._blink_double:
                self._blink_double = False
                self._blink_next_t = t + 0.28
            else:
                self._blink_double = (random.random() < 0.18)
                self._blink_next_t = t + random.uniform(3.0, 5.8)

        if t >= self._pointer_until and t >= self._gaze_next_t:
            if self._state == "thinking":
                self._gaze_tx = random.choice((-0.55, 0.55))
                self._gaze_ty = -0.35
                self._gaze_next_t = t + random.uniform(1.4, 2.6)
            elif self._state in ("waiting_confirm", "listening"):
                self._gaze_tx = random.uniform(-0.12, 0.12)
                self._gaze_ty = random.uniform(-0.08, 0.08)
                self._gaze_next_t = t + random.uniform(1.8, 3.2)
            else:
                self._gaze_tx = random.uniform(-0.42, 0.42)
                self._gaze_ty = random.uniform(-0.18, 0.18)
                self._gaze_next_t = t + random.uniform(1.6, 3.8)
        self._gaze_x += (self._gaze_tx - self._gaze_x) * 0.20
        self._gaze_y += (self._gaze_ty - self._gaze_y) * 0.20

        rel_t = t - self._t0
        if self._speaking:
            wave = (
                0.76
                + 0.16 * math.sin(rel_t * 14.5)
                + 0.10 * math.sin(rel_t * 23.1 + 1.1)
                + 0.06 * math.cos(rel_t * 8.9)
            )
            base_lvl = self._speech_target if self._speech_target > 0.05 else 0.72
            target_lvl = max(0.24, min(1.0, base_lvl * wave))
            self._speech_level += (target_lvl - self._speech_level) * 0.48
            target_tilt = math.sin(rel_t * 2.3) * 2.4 + math.cos(rel_t * 1.4) * 1.1
        else:
            self._speech_target = 0.0
            self._speech_level *= 0.72
            if self._speech_level < 0.02:
                self._speech_level = 0.0
            if self._emotion == "curious":
                target_tilt = 3.8 + math.sin(rel_t * 1.1) * 0.7
            elif self._state == "thinking":
                target_tilt = -2.2 + math.sin(rel_t * 1.17) * 0.85 + math.cos(rel_t * 0.53) * 0.45
            elif self._state == "listening":
                target_tilt = 1.6 + math.sin(rel_t * 0.95) * 0.8
            else:
                target_tilt = math.sin(rel_t * 0.73) * 0.95 + math.cos(rel_t * 0.41) * 0.55
        self._tilt_deg += (target_tilt - self._tilt_deg) * 0.16

    def _tick(self) -> None:
        if getattr(self, "_paused", False):
            return
        speed = {
            "idle": 0.7, "listening": 1.6, "thinking": 2.6, "acting": 3.4,
            "waiting_confirm": 1.8, "error": 1.0,
        }.get(self._state, 0.9)
        if self._speaking:
            speed = max(speed, 2.2)
        if self._beat_level > 0.05:
            speed = max(speed, 1.8 + self._beat_level * 2.2)
            self._beat_level = max(0.0, self._beat_level * 0.86)
        self._rot = (self._rot + speed) % 360
        self._step_liveness()
        # Edge-sleep: если оверлей прижат к краю экрана и в покое > 45 сек
        if not self._embedded and self._state == "idle" and not self._speaking and self._beat_level < 0.05:
            if (time.time() - getattr(self, "_idle_since_ts", self._t0)) >= 45.0 and not self._sleeping:
                try:
                    screen = QApplication.primaryScreen()
                    if screen is not None:
                        geo = screen.availableGeometry()
                        if is_edge_docked(
                            self.x(), self.y(), self.width(), self.height(),
                            geo.left(), geo.top(), geo.right(), geo.bottom(),
                        ):
                            self.set_sleep(True)
                except Exception:
                    pass
        self._sync_timer_rate()
        if self.renderer_mode() != "web3d":
            self.update()

    # ------------------------------------------------------------ стиль
    def _load_style(self) -> None:
        """Загрузить выбранный стиль аватара (встроенный / Grab3D / свой .vrm/.glb)."""
        style = alib.active_style()
        self._style = style
        self._portrait = None
        if not alib.is_builtin(style):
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
            mp = alib.resolve_3d_model_path(style)
            has_3d = bool(mp is not None and mp.suffix.lower() in (".vrm", ".glb", ".gltf"))
            if not self._sprites and self._portrait is None and not has_3d:
                try:
                    from noah import journal
                    journal.log("аватар", f"модель «{style}» не готова — "
                                         "нет ни спрайтов, ни портрета, ни 3D-модели, "
                                         "показываю встроенного андроида")
                except Exception:
                    pass
                self._style = "android"
        self._apply_click_through()

    def set_style(self, style: str) -> bool:
        """Сменить стиль аватару (через UI/настройки)."""
        if alib.is_builtin(style):
            self._style = style
            self._sprites = {}
            self._portrait = None
            self._sync_web3d_backend()
            self._apply_click_through()
            self.update()
            return True
        if not alib.style_ready(style):
            return False
        self._style = style
        self._sprites = {}
        self._portrait = None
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
        mp = alib.resolve_3d_model_path(style)
        has_3d = bool(mp is not None and mp.suffix.lower() in (".vrm", ".glb", ".gltf"))
        if not self._sprites and self._portrait is None and not has_3d:
            self._style = "android"
            self._sync_web3d_backend()
            self._apply_click_through()
            self.update()
            return False
        self._sync_web3d_backend()
        self._apply_click_through()
        self.update()
        return self._style == style

    def set_state(self, state: str) -> None:
        if state in STATE_COLORS:
            self._state = state
            if state == "idle":
                self._idle_since_ts = time.time()
            else:
                self._idle_since_ts = time.time()
                if self._sleeping:
                    self.set_sleep(False)
            if time.time() >= self._emotion_until:
                self._emotion_until = 0.0
                self._emotion = _STATE_DEFAULT_EMOTION.get(state, "neutral")
            self._push_web3d_state()
            self._push_web3d_emotion()
            if self.renderer_mode() != "web3d":
                self.update()

    def set_speaking(self, speaking: bool, level: float | None = None) -> None:
        """Включить/выключить реакцию аватара на речь (губы, волна, наклон)."""
        self._speaking = bool(speaking)
        self._idle_since_ts = time.time()
        if self._speaking and self._sleeping:
            self.set_sleep(False)
        if level is not None:
            lvl = max(0.0, min(1.0, float(level)))
            self._speech_target = lvl
            self._speech_level = lvl
        elif not self._speaking:
            self._speech_target = 0.0
            self._speech_level = 0.0
        else:
            self._speech_target = 0.72
        self._push_web3d_speaking()
        if self.renderer_mode() != "web3d":
            self.update()

    def set_audio_beat(self, level: float) -> float:
        """Передать нормализованный аудио-бит (0.0..1.0) для ритмичного танца аватара."""
        lvl = max(0.0, min(1.0, float(level)))
        self._beat_level = lvl
        self._idle_since_ts = time.time()
        if lvl > 0.05 and self._sleeping:
            self.set_sleep(False)
        self._push_web3d_beat()
        if self.renderer_mode() != "web3d":
            self._tilt_deg = math.sin(time.time() * 9.8) * lvl * 7.5
            self.update()
        return lvl

    def feed_audio_pcm(self, samples_i16: list[int] | tuple[int, ...] | bytes) -> float:
        """Вычислить аудио-бит через native_core.rms_i16 и применить к аватару."""
        beat = compute_audio_beat(samples_i16)
        return self.set_audio_beat(beat)

    def set_sleep(self, sleeping: bool) -> None:
        """Включить/выключить режим сна на краю экрана (Edge-Sleep)."""
        val = bool(sleeping)
        if self._sleeping == val:
            return
        self._sleeping = val
        if not val:
            self._idle_since_ts = time.time()
        self._push_web3d_sleep()
        if self.renderer_mode() != "web3d":
            self.update()

    def set_emotion(self, emotion: str, duration_s: float = 4.0) -> None:
        """Задать микроэмоцию аватара (neutral/happy/curious/focused/alert)."""
        em = str(emotion or "neutral").strip().lower()
        if em not in VALID_EMOTIONS:
            em = "neutral"
        self._emotion = em
        self._emotion_until = (time.time() + max(0.5, float(duration_s))) if em != "neutral" else 0.0
        self._push_web3d_emotion()
        if self.renderer_mode() != "web3d":
            self.update()

    @property
    def state(self) -> str:
        return self._state

    @property
    def emotion(self) -> str:
        return self._emotion

    @property
    def speaking(self) -> bool:
        return self._speaking

    def animation_snapshot(self) -> dict:
        """Текущие параметры живости (для отладки и автотестов)."""
        lvl = round(float(self._speech_level), 3)
        return {
            "state": self._state,
            "style": self._style,
            "renderer": self.renderer_mode(),
            "camera_mode": self._camera_mode,
            "speaking": bool(self._speaking),
            "mouth": lvl,
            "speech_level": lvl,
            "beat_level": round(float(self._beat_level), 3),
            "sleeping": bool(self._sleeping),
            "pet_count": int(self._pet_tracker.pet_count),
            "emotion": self._emotion,
            "blink": round(self._blink_factor(), 3),
            "gaze": (round(self._gaze_x, 3), round(self._gaze_y, 3)),
            "tilt_deg": round(self._tilt_deg, 2),
        }

    def place_default(self) -> None:
        if self._embedded:
            return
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
        if self._embedded:
            return
        try:
            POS_FILE.write_text(json.dumps({"x": self.x(), "y": self.y()}), encoding="utf-8")
        except Exception:
            pass

    def showEvent(self, event) -> None:  # noqa: N802
        if not getattr(self, "_paused", False):
            is_act = self._timer.isActive() if hasattr(self, "_timer") and hasattr(self._timer, "isActive") else False
            if not is_act and hasattr(self, "_timer"):
                self._timer_ms = self._desired_timer_interval()
                self._timer.start(self._timer_ms)
            if hasattr(self, "_cursor_timer") and self._cursor_timer is not None:
                c_act = self._cursor_timer.isActive() if hasattr(self._cursor_timer, "isActive") else False
                if not c_act:
                    self._cursor_timer.start(35)
        if self._web_view is None and self._renderer_pref != "qpainter" and not self._web_failed:
            self._sync_web3d_backend()
        super().showEvent(event)

    def hideEvent(self, event) -> None:  # noqa: N802
        self._timer.stop()
        if hasattr(self, "_cursor_timer") and self._cursor_timer is not None:
            self._cursor_timer.stop()
        super().hideEvent(event)

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.LeftButton:
            self._idle_since_ts = time.time()
            if self._sleeping:
                self.set_sleep(False)
            if self._roam_active:
                self._roam_active = False
                self._push_web3d_moving(0.0, 0.0)
            if self._embedded:
                self._orbit_dragging = True
                self._orbit_moved = False
                try:
                    self._orbit_last = event.position()
                except Exception:
                    self._orbit_last = None
            else:
                self.trigger_nod()
                self._dragging = True
                self._drag_off = event.globalPosition().toPoint() - self.pos()

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        try:
            pt = event.position()
            if self._embedded and self._orbit_dragging and self._orbit_last is not None:
                dx = float(pt.x() - self._orbit_last.x())
                dy = float(pt.y() - self._orbit_last.y())
                if abs(dx) > 1.5 or abs(dy) > 1.5:
                    self._orbit_moved = True
                    self._orbit_last = pt
                    self._push_web3d_orbit(dx * 0.018, dy * 0.011)
                    return
            nx = max(-1.0, min(1.0, (pt.x() / max(1.0, self.width())) * 2.0 - 1.0))
            ny = max(-1.0, min(1.0, (pt.y() / max(1.0, self.height())) * 2.0 - 1.0))
            self._gaze_tx = nx * 0.65
            self._gaze_ty = ny * 0.45
            self._pointer_until = time.time() + 2.5
            self._push_web3d_pointer(nx, -ny)
            if not self._dragging and self._pet_tracker.record(
                float(pt.x()), float(pt.y()), width=float(self.width()), height=float(self.height())
            ):
                if self._sleeping:
                    self.set_sleep(False)
                self.set_emotion("happy", duration_s=3.5)
                self._run_js("window.NoahAvatarAPI && window.NoahAvatarAPI.triggerPet && window.NoahAvatarAPI.triggerPet();")
        except Exception:
            pass
        if self._dragging and not self._embedded:
            self.move(event.globalPosition().toPoint() - self._drag_off)
            self._moved = True
            self._roam_next_t = time.time() + 22.0

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if self._embedded:
            if self._orbit_dragging and not self._orbit_moved:
                self.trigger_nod()
            self._orbit_dragging = False
            self._orbit_last = None
            self._orbit_moved = False
            return
        if self._dragging and self._moved:
            self._save_pos()
            self._roam_next_t = time.time() + 22.0
        self._dragging = False
        self._moved = False

    def mouseDoubleClickEvent(self, event) -> None:  # noqa: N802
        if self._embedded:
            self.reset_orbit()
            self.trigger_nod()
            return
        self.openPanelRequested.emit()

    def contextMenuEvent(self, event) -> None:  # noqa: N802
        if self._embedded:
            return
        menu = QMenu(self)
        menu.setStyleSheet(
            "QMenu { background:#141226; color:#f0eff7; border:1px solid #4c3b9e; "
            "border-radius:10px; padding:5px; } "
            "QMenu::item { padding:6px 14px; border-radius:6px; } "
            "QMenu::item:selected { background:#7c3aed; color:#ffffff; } "
            "QMenu::separator { height:1px; background:#2b274a; margin:4px 8px; }"
        )
        menu.addAction("Открыть панель Ноя", self.openPanelRequested.emit)
        menu.addAction("Галерея персонажей…", self.openGalleryRequested.emit)
        menu.addSeparator()
        act_roam = menu.addAction("Гулять по экрану")
        act_roam.setCheckable(True)
        act_roam.setChecked(bool(self._roaming_enabled))
        act_roam.triggered.connect(lambda checked=False: (
            self.set_roaming(bool(checked)),
            self.roamingChanged.emit(bool(checked)),
        ))
        act_perch = menu.addAction("Садиться на окна")
        act_perch.setCheckable(True)
        act_perch.setChecked(bool(getattr(self, "_perch_enabled", True)))
        act_perch.triggered.connect(lambda checked=False: (
            self.set_perching(bool(checked)),
            self.perchingChanged.emit(bool(checked)),
        ))
        act_menu = menu.addMenu("Анимация / действие")
        for lbl, act_id in (
            ("Помахать рукой", "wave"),
            ("Радостный жест", "celebrate"),
            ("Потянуться", "stretch"),
            ("Задуматься", "think"),
            ("Кивнуть", "nod"),
        ):
            act_menu.addAction(lbl, lambda _=False, a=act_id: self.trigger_action(a))
        menu.addSeparator()
        cam_menu = menu.addMenu("Ракурс 3D")
        for lbl, mode in (("Портрет (крупно)", "portrait"),
                          ("По пояс", "bust"),
                          ("В полный рост", "full")):
            act = cam_menu.addAction(lbl)
            act.setCheckable(True)
            act.setChecked(self._camera_mode == mode)
            act.triggered.connect(lambda _=False, m=mode: (
                self.set_camera_mode(m),
                self.cameraModeChanged.emit(m),
            ))
        sz_menu = menu.addMenu("Размер")
        cur_w = self.width()
        for lbl, px in (("Малый (120 px)", 120),
                        ("Средний (160 px)", 160),
                        ("Крупный (200 px)", 200),
                        ("Максимум (240 px)", 240)):
            act = sz_menu.addAction(lbl)
            act.setCheckable(True)
            act.setChecked(abs(cur_w - px) <= 15)
            act.triggered.connect(lambda _=False, s=px: (
                self.set_size(s),
                self.sizeChanged.emit(s),
            ))
        menu.addSeparator()
        menu.addAction("Скрыть аватар", self.hideRequested.emit)
        menu.addAction("Выход из Ной", self.quitRequested.emit)
        menu.exec(event.globalPos())

    # ------------------------------------------------------------ отрисовка 2D
    def paintEvent(self, _event) -> None:  # noqa: N802
        if self.renderer_mode() == "web3d":
            return
        now = time.time()
        blink = self._blink_factor(now)
        speak_lvl = self._speech_level if self._speaking else self._speech_level * 0.5

        if self._style == "aria-3d":
            self._paint_aria_2d(now, blink, speak_lvl)
            return
        if self._style in ("anime-girl", "anime-boy"):
            self._draw_anime_2d(now, blink, speak_lvl, is_girl=(self._style == "anime-girl"))
            return

        # 3D-модель (спрайты состояний) — соразмерна андроиду и с живой реакцией
        if not alib.is_builtin(self._style) and self._sprites:
            pm = self._sprites.get(self._state) or self._sprites.get("idle")
            if pm is not None:
                p = QPainter(self)
                try:
                    p.setCompositionMode(QPainter.CompositionMode_Source)
                    p.fillRect(self.rect(), Qt.transparent)
                    p.setCompositionMode(QPainter.CompositionMode_SourceOver)
                    p.setRenderHint(QPainter.SmoothPixmapTransform, True)
                    p.setRenderHint(QPainter.Antialiasing, True)
                    w, h = self.width(), self.height()
                    t = now - self._t0
                    breath = math.sin(t * (2.6 if self._state == "thinking" else 1.5))
                    bob = breath * (h * 0.012) - (h * 0.018 if self._emotion == "happy" else 0.0)
                    pad = max(12.0, w * (0.14 - speak_lvl * 0.012))
                    sx = 1.0 + breath * 0.012 + speak_lvl * 0.032
                    sy = (1.0 - breath * 0.008 + speak_lvl * 0.042) * (1.0 - 0.045 * blink)
                    dx = self._gaze_x * (w * 0.018)
                    dy = self._gaze_y * (h * 0.012)
                    target = QRectF(pad, pad, w - 2 * pad, h - 2 * pad)
                    p.save()
                    p.translate(w / 2 + dx, h / 2 + bob + dy)
                    p.rotate(self._tilt_deg * 0.85)
                    p.scale(sx, sy)
                    p.translate(-w / 2, -h / 2)
                    p.drawPixmap(target, pm, QRectF(pm.rect()))
                    if speak_lvl > 0.03:
                        color = QColor(STATE_COLORS.get(self._state, STATE_COLORS["idle"]))
                        mouth_y = h - pad * 0.72
                        bar_w = max(2.0, w * 0.018)
                        gap = w * 0.032
                        p.setPen(Qt.NoPen)
                        for bi in (-2, -1, 0, 1, 2):
                            weight = 1.0 - abs(bi) * 0.22
                            bh = max(2.0, h * 0.075 * speak_lvl * weight * (0.65 + 0.35 * abs(math.sin(t * 14.0 + bi * 1.1))))
                            bx = w / 2 + bi * gap - bar_w / 2
                            mc = QColor("white" if abs(bi) <= 1 else color)
                            mc.setAlphaF(min(0.95, 0.45 + speak_lvl * 0.5))
                            p.setBrush(mc)
                            p.drawRoundedRect(int(bx), int(mouth_y - bh / 2), int(bar_w), int(bh),
                                              int(bar_w / 2), int(bar_w / 2))
                    p.restore()
                finally:
                    if not hasattr(p, "isActive") or p.isActive():
                        p.end()
                return

        # Библиотека Grab3D без спрайтов — соразмерный живой портрет без голубого ореола и рамки
        if not alib.is_builtin(self._style) and self._style != "android" and self._portrait is not None:
            p = QPainter(self)
            try:
                p.setCompositionMode(QPainter.CompositionMode_Source)
                p.fillRect(self.rect(), Qt.transparent)
                p.setCompositionMode(QPainter.CompositionMode_SourceOver)
                p.setRenderHint(QPainter.SmoothPixmapTransform, True)
                p.setRenderHint(QPainter.Antialiasing, True)
                w, h = self.width(), self.height()
                t = now - self._t0
                breath = math.sin(t * (2.6 if self._state == "thinking" else 1.5))
                bob = breath * (h * 0.012) - (h * 0.018 if self._emotion == "happy" else 0.0)
                pad = max(14.0, w * (0.17 - speak_lvl * 0.012))
                sx = 1.0 + breath * 0.012 + speak_lvl * 0.032
                sy = (1.0 - breath * 0.008 + speak_lvl * 0.042) * (1.0 - 0.045 * blink)
                dx = self._gaze_x * (w * 0.018)
                dy = self._gaze_y * (h * 0.012)
                target = QRectF(pad, pad, w - 2 * pad, h - 2 * pad)
                path = QPainterPath()
                path.addEllipse(target)
                p.save()
                p.translate(w / 2 + dx, h / 2 + bob + dy)
                p.rotate(self._tilt_deg * 0.85)
                p.scale(sx, sy)
                p.translate(-w / 2, -h / 2)
                p.setClipPath(path)
                p.drawPixmap(target, self._portrait,
                             QRectF(self._portrait.rect()))
                if blink > 0.14:
                    p.setPen(Qt.NoPen)
                    lid = QColor(18, 16, 34)
                    lid.setAlphaF(min(0.42, blink * 0.38))
                    p.setBrush(lid)
                    lid_path = QPainterPath()
                    lid_path.addEllipse(QPointF(w / 2.0, pad + (h - 2 * pad) * 0.12),
                                        (w - 2 * pad) * 0.48, (h - 2 * pad) * 0.16 * blink)
                    p.drawPath(lid_path)
                p.setClipping(False)
                if speak_lvl > 0.03:
                    color = QColor(STATE_COLORS.get(self._state, STATE_COLORS["idle"]))
                    mouth_y = h - pad * 0.70
                    bar_w = max(2.0, w * 0.018)
                    gap = w * 0.032
                    p.setPen(Qt.NoPen)
                    for bi in (-2, -1, 0, 1, 2):
                        weight = 1.0 - abs(bi) * 0.22
                        bh = max(2.0, h * 0.075 * speak_lvl * weight * (0.65 + 0.35 * abs(math.sin(t * 14.0 + bi * 1.1))))
                        bx = w / 2 + bi * gap - bar_w / 2
                        mc = QColor("white" if abs(bi) <= 1 else color)
                        mc.setAlphaF(min(0.95, 0.45 + speak_lvl * 0.5))
                        p.setBrush(mc)
                        p.drawRoundedRect(int(bx), int(mouth_y - bh / 2), int(bar_w), int(bh),
                                          int(bar_w / 2), int(bar_w / 2))
                p.restore()
            finally:
                if not hasattr(p, "isActive") or p.isActive():
                    p.end()
            return

        self._draw_android(now, blink, speak_lvl)

    def _draw_android(self, now: float, blink: float, speak_lvl: float) -> None:
        """2D-откат встроенного аватара «Ной (Кибер-Андроид Core)»."""
        self._draw_sphere_2d(now, blink, speak_lvl, astral=False)

    def _paint_aria_2d(self, now: float, blink: float, speak_lvl: float) -> None:
        """2D-откат встроенного аватара «Ария (Астральный Оракул)»."""
        self._draw_sphere_2d(now, blink, speak_lvl, astral=True)

    def _draw_sphere_2d(self, now: float, blink: float, speak_lvl: float,
                        astral: bool = False) -> None:
        """Выразительный 2D-рендер Ноя (Кибер-Андроид) и Арии (Астральный Оракул)."""
        p = QPainter(self)
        try:
            self._draw_sphere_2d_impl(p, now, blink, speak_lvl, astral=astral)
        finally:
            if not hasattr(p, "isActive") or p.isActive():
                p.end()

    def _draw_2d_face(self, p: QPainter, cx: float, cy: float, dim: float,
                      t: float, blink: float, speak_lvl: float,
                      c_prim: QColor, c_acc: QColor, astral: bool) -> None:
        """Глаза со зрачками, веки, брови и рот-липсинк для 2D Ноя и Арии."""
        gx = self._gaze_x * (dim * 0.028)
        gy = self._gaze_y * (dim * 0.022)
        em = self._emotion

        eye_sep = dim * (0.115 if astral else 0.102)
        eye_y = cy - dim * 0.020
        eye_w = dim * (0.068 if astral else 0.056)
        eye_h = dim * (0.062 if astral else 0.048) * max(0.08, 1.0 - blink * 0.92)
        if em == "focused":
            eye_h *= 0.72
        elif em == "alert":
            eye_h *= 1.18

        c_white = QColor("#f0fdff")
        c_dark = QColor("#040814")
        c_iris = QColor(c_acc)

        # Глаза + зрачки + блики
        for side in (-1, 1):
            ex = cx + side * eye_sep
            p.setPen(QPen(c_prim, max(1.1, dim * 0.008)))
            p.setBrush(c_white)
            p.drawEllipse(QPointF(ex, eye_y), eye_w * 0.5, eye_h * 0.5)

            if blink < 0.72:
                pr = min(eye_w, eye_h) * 0.30
                px = ex + gx * 0.85
                py = eye_y + gy * 0.85
                p.setPen(Qt.NoPen)
                p.setBrush(c_iris)
                p.drawEllipse(QPointF(px, py), pr * 1.25, pr * 1.25)
                p.setBrush(c_dark)
                p.drawEllipse(QPointF(px, py), pr * 0.68, pr * 0.68)
                p.setBrush(QColor("#ffffff"))
                p.drawEllipse(QPointF(px + pr * 0.35, py - pr * 0.35), pr * 0.28, pr * 0.28)

            # Брови (реагируют на эмоции независимо)
            brow_y = eye_y - dim * 0.056
            dy_l = 0.0
            dy_r = 0.0
            if em == "happy":
                brow_y -= dim * 0.014
                dy_l = dim * 0.008 * side
                dy_r = -dim * 0.008 * side
            elif em == "curious":
                brow_y -= dim * (0.022 if side > 0 else -0.006)
                dy_l = -dim * 0.008
                dy_r = dim * 0.008
            elif em == "focused":
                brow_y += dim * 0.010
                dy_l = -dim * 0.012 * side
                dy_r = dim * 0.012 * side
            elif em == "alert":
                brow_y -= dim * 0.024

            bw = eye_w * 0.62
            p.setPen(QPen(c_acc if astral else c_prim, max(1.8, dim * 0.016), Qt.SolidLine, Qt.RoundCap))
            p.setBrush(Qt.NoBrush)
            p.drawLine(QPointF(ex - bw, brow_y + dy_l), QPointF(ex + bw, brow_y + dy_r))

        # Живой рот: липсинк (открытый эллипс) + эмоции (улыбка, удивление, фокус)
        mouth_y = cy + dim * 0.078
        syll = 0.65 + 0.35 * abs(math.sin(t * 14.5))
        open_h = dim * (0.006 + speak_lvl * 0.054 * syll + (0.024 if em == "alert" else 0.0))
        mouth_w = dim * (0.095 + (0.022 if em == "happy" else (-0.024 if em == "alert" else 0.0)))

        if speak_lvl > 0.05 or em == "alert":
            p.setPen(QPen(c_acc, max(1.6, dim * 0.014), Qt.SolidLine, Qt.RoundCap))
            p.setBrush(c_dark)
            p.drawEllipse(QPointF(cx, mouth_y), mouth_w * 0.55, max(2.0, open_h * 0.65))
        else:
            smile_path = QPainterPath()
            lift = -dim * 0.022 if em == "happy" else (dim * 0.006 if em == "focused" else -dim * 0.006)
            smile_path.moveTo(cx - mouth_w * 0.52, mouth_y + lift)
            smile_path.quadTo(cx, mouth_y - lift * 0.8, cx + mouth_w * 0.52, mouth_y + lift)
            p.setPen(QPen(c_acc, max(1.8, dim * 0.015), Qt.SolidLine, Qt.RoundCap))
            p.setBrush(Qt.NoBrush)
            p.drawPath(smile_path)

    def _draw_sphere_2d_impl(self, p: QPainter, now: float, blink: float,
                             speak_lvl: float, astral: bool = False) -> None:
        p.setCompositionMode(QPainter.CompositionMode_Source)
        p.fillRect(self.rect(), Qt.transparent)
        p.setCompositionMode(QPainter.CompositionMode_SourceOver)
        p.setRenderHint(QPainter.Antialiasing, True)

        w, h = self.width(), self.height()
        dim = min(w, h)
        cx, cy = w / 2.0, h / 2.0
        t = now - self._t0

        state_primary = {
            "idle": "#c084fc" if astral else "#22d3ee",
            "listening": "#38bdf8",
            "thinking": "#a78bfa",
            "acting": "#f59e0b",
            "waiting_confirm": "#f472b6",
            "error": "#ef4444",
        }.get(self._state, "#22d3ee")
        state_secondary = {
            "idle": "#f472b6" if astral else "#3b82f6",
            "listening": "#06b6d4",
            "thinking": "#6d28d9",
            "acting": "#ea580c",
            "waiting_confirm": "#9333ea",
            "error": "#991b1b",
        }.get(self._state, "#3b82f6")
        state_accent = "#67e8f9" if astral else "#a5f3fc"
        if self._emotion == "happy":
            state_accent = "#fde047" if astral else "#6ee7b7"

        c_prim = QColor(state_primary)
        c_sec = QColor(state_secondary)
        c_acc = QColor(state_accent)

        speed_mult = 1.0
        if self._state == "thinking":
            speed_mult = 1.85
        elif self._state == "acting":
            speed_mult = 2.25
        elif self._speaking:
            speed_mult = 1.55

        bob = math.sin(t * 1.45) * (dim * 0.014)
        cy_orb = cy + bob
        breath = 1.0 + 0.018 * math.sin(t * 2.1) + speak_lvl * 0.045

        # Внешнее гало
        halo_r = dim * 0.47
        halo = QRadialGradient(cx, cy_orb, halo_r)
        h_mid = QColor(c_prim); h_mid.setAlphaF(min(0.60, 0.24 + speak_lvl * 0.22))
        h_edge = QColor(c_sec); h_edge.setAlphaF(0.0)
        halo.setColorAt(0.24, h_mid)
        halo.setColorAt(1.0, h_edge)
        p.setPen(Qt.NoPen)
        p.setBrush(QBrush(halo))
        p.drawEllipse(QPointF(cx, cy_orb), halo_r, halo_r)

        p.save()
        p.translate(cx, cy_orb)
        p.rotate(self._tilt_deg * 0.9)
        p.translate(-cx, -cy_orb)

        if not astral:
            # НОЙ 2D — Квантовая Сфера в стиле Джарвиса: многослойный плазменный шар,
            # стеклянный блик, 48-лучевой эквалайзер и вращающиеся гироскопы.
            core_r = dim * 0.235 * breath
            orb_grad = QRadialGradient(cx - core_r * 0.28, cy_orb - core_r * 0.28, core_r * 1.25)
            orb_grad.setColorAt(0.0, QColor("#e0f7ff"))
            orb_grad.setColorAt(0.28, c_acc)
            orb_grad.setColorAt(0.72, c_prim)
            orb_grad.setColorAt(1.0, QColor("#0b1736"))
            p.setPen(QPen(c_acc, max(1.3, dim * 0.010)))
            p.setBrush(QBrush(orb_grad))
            p.drawEllipse(QPointF(cx, cy_orb), core_r, core_r)

            # Внутренний кристалл-пульсар
            kr = core_r * (0.44 + speak_lvl * 0.14 + 0.04 * math.sin(t * 3.8))
            inner_c = QColor("#ffffff")
            inner_c.setAlphaF(0.72)
            p.setPen(QPen(c_acc, max(1.0, dim * 0.008)))
            p.setBrush(inner_c)
            p.drawEllipse(QPointF(cx + self._gaze_x * dim * 0.018, cy_orb + self._gaze_y * dim * 0.014), kr, kr)

            # 32-лучевой голосовой эквалайзер
            eq_count = 32
            eq_base_r = dim * 0.268
            for i in range(eq_count):
                ang = (i / eq_count) * math.pi * 2.0 + t * 0.40 * speed_mult
                wave = 0.55 + 0.45 * math.sin(t * 14.0 + i * 1.15)
                bar_len = dim * (0.012 + speak_lvl * 0.062 * max(0.2, wave))
                x1 = cx + math.cos(ang) * eq_base_r
                y1 = cy_orb + math.sin(ang) * eq_base_r
                x2 = cx + math.cos(ang) * (eq_base_r + bar_len)
                y2 = cy_orb + math.sin(ang) * (eq_base_r + bar_len)
                bc = QColor(c_acc if i % 2 == 0 else c_prim)
                bc.setAlphaF(min(0.95, 0.38 + speak_lvl * 0.55))
                p.setPen(QPen(bc, max(1.2, dim * 0.010), Qt.SolidLine, Qt.RoundCap))
                p.drawLine(QPointF(x1, y1), QPointF(x2, y2))

            # 3 гироскопические орбиты + спутники
            p.setBrush(Qt.NoBrush)
            rot_base = (t * 48.0 * speed_mult) % 360.0
            for ring_r, lw, span1, span2, off, rcol in (
                (dim * 0.340, max(1.5, dim * 0.011), 130, 120, rot_base, c_prim),
                (dim * 0.388, max(1.2, dim * 0.009), 90, 90, -rot_base * 1.4, c_sec),
                (dim * 0.428, max(1.0, dim * 0.007), 56, 56, rot_base * 0.7, c_acc),
            ):
                rc = QColor(rcol)
                rc.setAlphaF(0.82)
                p.setPen(QPen(rc, lw, Qt.SolidLine, Qt.RoundCap))
                rect = QRectF(cx - ring_r, cy_orb - ring_r, ring_r * 2.0, ring_r * 2.0)
                p.drawArc(rect, int(off * 16), int(span1 * 16))
                p.drawArc(rect, int((off + 180.0) * 16), int(span2 * 16))
            p.restore()
            return

        # АРИЯ 2D — Астральный крылатый оракул с диадемой, крыльями и живым лицом
        core_r = dim * 0.245 * breath
        flap = math.sin(t * 2.8) * (dim * 0.025)
        for side in (-1, 1):
            for upper, dy_k in ((True, -0.05), (False, 0.06)):
                wing = QPainterPath()
                wx0 = cx + side * core_r * 0.92
                wy0 = cy_orb + dim * dy_k
                wx_tip = cx + side * dim * (0.43 if upper else 0.37)
                wy_tip = wy0 - (dim * 0.11 if upper else -dim * 0.07) - flap * (1 if upper else -0.6)
                wing.moveTo(wx0, wy0)
                wing.quadTo(cx + side * dim * 0.32, wy_tip - dim * 0.05, wx_tip, wy_tip)
                wing.quadTo(cx + side * dim * 0.30, wy0 + dim * 0.05, wx0, wy0 + dim * 0.03)
                wing.closeSubpath()
                wc = QColor(c_prim if upper else c_sec)
                wc.setAlphaF(0.68)
                p.setPen(QPen(c_acc, max(1.0, dim * 0.008)))
                p.setBrush(wc)
                p.drawPath(wing)

        # Корона-диадема над головой Арии
        p.setPen(QPen(c_acc, max(1.2, dim * 0.010)))
        p.setBrush(c_prim)
        for ci in (-1, 0, 1):
            cx_sp = cx + ci * dim * 0.072
            cy_sp = cy_orb - core_r * 1.04 + abs(ci) * dim * 0.015
            sp = QPainterPath()
            sp.moveTo(cx_sp - dim * 0.02, cy_sp + dim * 0.035)
            sp.lineTo(cx_sp, cy_sp - dim * (0.045 if ci == 0 else 0.028))
            sp.lineTo(cx_sp + dim * 0.02, cy_sp + dim * 0.035)
            sp.closeSubpath()
            p.drawPath(sp)

        # Жемчужно-астральная сфера
        orb_grad = QRadialGradient(cx - core_r * 0.25, cy_orb - core_r * 0.25, core_r * 1.2)
        orb_grad.setColorAt(0.0, QColor("#3b1d68"))
        orb_grad.setColorAt(0.65, c_sec)
        orb_grad.setColorAt(1.0, c_prim)
        p.setPen(QPen(c_acc, max(1.3, dim * 0.010)))
        p.setBrush(QBrush(orb_grad))
        p.drawEllipse(QPointF(cx, cy_orb), core_r, core_r)

        # Лицо Арии внутри сферы
        self._draw_2d_face(p, cx, cy_orb, dim, t, blink, speak_lvl, c_prim, c_acc, astral=True)

        # Голосовой эквалайзер вокруг короны + HUD кольца
        eq_count = 24
        eq_base_r = dim * 0.295
        for i in range(eq_count):
            ang = (i / eq_count) * math.pi * 2.0 + t * 0.35 * speed_mult
            wave = 0.55 + 0.45 * math.sin(t * 13.0 + i * 1.35)
            bar_len = dim * (0.012 + speak_lvl * 0.055 * max(0.2, wave))
            x1 = cx + math.cos(ang) * eq_base_r
            y1 = cy_orb + math.sin(ang) * eq_base_r
            x2 = cx + math.cos(ang) * (eq_base_r + bar_len)
            y2 = cy_orb + math.sin(ang) * (eq_base_r + bar_len)
            bc = QColor(c_acc if i % 2 == 0 else c_prim)
            bc.setAlphaF(min(0.92, 0.35 + speak_lvl * 0.55))
            p.setPen(QPen(bc, max(1.2, dim * 0.010), Qt.SolidLine, Qt.RoundCap))
            p.drawLine(QPointF(x1, y1), QPointF(x2, y2))

        p.setBrush(Qt.NoBrush)
        rot_base = (t * 44.0 * speed_mult) % 360.0
        for ring_r, lw, span1, span2, off, rcol in (
            (dim * 0.355, max(1.4, dim * 0.011), 120, 110, rot_base, c_prim),
            (dim * 0.402, max(1.1, dim * 0.008), 80, 80, -rot_base * 1.35, c_sec),
        ):
            rc = QColor(rcol)
            rc.setAlphaF(0.76)
            p.setPen(QPen(rc, lw, Qt.SolidLine, Qt.RoundCap))
            rect = QRectF(cx - ring_r, cy_orb - ring_r, ring_r * 2.0, ring_r * 2.0)
            p.drawArc(rect, int(off * 16), int(span1 * 16))
            p.drawArc(rect, int((off + 180.0) * 16), int(span2 * 16))
        p.restore()

    def _draw_anime_2d(self, now: float, blink: float, speak_lvl: float,
                       is_girl: bool = True) -> None:
        """2D-откат встроенных аниме-персонажей «Мира» и «Кай»."""
        p = QPainter(self)
        try:
            p.setCompositionMode(QPainter.CompositionMode_Source)
            p.fillRect(self.rect(), Qt.transparent)
            p.setCompositionMode(QPainter.CompositionMode_SourceOver)
            p.setRenderHint(QPainter.Antialiasing, True)

            w, h = self.width(), self.height()
            dim = min(w, h)
            cx, cy = w / 2.0, h / 2.0
            t = now - self._t0
            bob = math.sin(t * 1.65) * (dim * 0.014)
            cy_c = cy + bob
            breath = 1.0 + 0.015 * math.sin(t * 2.0) + speak_lvl * 0.03

            c_acc = QColor("#f472b6" if is_girl else "#38bdf8")
            c_hair = QColor("#f5c6e0" if is_girl else "#3b4868")
            c_hair_tip = QColor("#a78bfa" if is_girl else "#67e8f9")
            c_skin = QColor("#ffe4d6" if is_girl else "#f7dacb")
            c_cloth = QColor("#261f47" if is_girl else "#161f33")

            # Мягкое аурное гало
            halo = QRadialGradient(cx, cy_c, dim * 0.46)
            hm = QColor(c_acc); hm.setAlphaF(0.24 + speak_lvl * 0.22)
            he = QColor(c_hair_tip); he.setAlphaF(0.0)
            halo.setColorAt(0.25, hm)
            halo.setColorAt(1.0, he)
            p.setPen(Qt.NoPen)
            p.setBrush(QBrush(halo))
            p.drawEllipse(QPointF(cx, cy_c), dim * 0.46, dim * 0.46)

            p.save()
            p.translate(cx, cy_c)
            p.rotate(self._tilt_deg * 0.8)
            p.translate(-cx, -cy_c)

            head_r = dim * 0.235 * breath
            sway = math.sin(t * 2.1) * dim * 0.015
            # Хвостики (для Миры) или воротник (для Кая)
            if is_girl:
                p.setPen(QPen(c_hair_tip, max(1.0, dim * 0.008)))
                p.setBrush(c_hair)
                for side in (-1, 1):
                    tx = cx + side * head_r * 1.12 + sway * side
                    p.drawEllipse(QPointF(tx, cy_c + dim * 0.06), dim * 0.072, dim * 0.175)
                    # Ушки-ободок
                    ear = QPainterPath()
                    ear.moveTo(cx + side * dim * 0.09, cy_c - head_r * 0.72)
                    ear.lineTo(cx + side * dim * 0.19, cy_c - head_r * 1.24)
                    ear.lineTo(cx + side * dim * 0.22, cy_c - head_r * 0.62)
                    ear.closeSubpath()
                    p.setBrush(c_cloth)
                    p.drawPath(ear)

            # Плечи / воротник
            p.setPen(QPen(c_acc, max(1.1, dim * 0.008)))
            p.setBrush(c_cloth)
            p.drawRoundedRect(int(cx - dim * 0.19), int(cy_c + head_r * 0.72),
                              int(dim * 0.38), int(dim * 0.17), int(dim * 0.07), int(dim * 0.07))

            # Лицо
            p.setPen(QPen(QColor("#e9bfa9"), max(1.0, dim * 0.006)))
            p.setBrush(c_skin)
            p.drawEllipse(QPointF(cx, cy_c), head_r * 0.96, head_r * 1.02)

            # Волосы-шапка + чёлка
            p.setPen(Qt.NoPen)
            p.setBrush(c_hair)
            p.drawChord(QRectF(cx - head_r * 1.05, cy_c - head_r * 1.12, head_r * 2.10, head_r * 1.48),
                        0, 180 * 16)
            for bi in (-2, -1, 0, 1, 2):
                bx = cx + bi * dim * 0.055
                bang = QPainterPath()
                bang.moveTo(bx - dim * 0.032, cy_c - head_r * 0.52)
                bang.lineTo(bx + sway * 0.15 if is_girl else bx, cy_c - head_r * 0.14)
                bang.lineTo(bx + dim * 0.032, cy_c - head_r * 0.52)
                bang.closeSubpath()
                p.setBrush(c_hair_tip if bi % 2 == 0 else c_hair)
                p.drawPath(bang)

            # Аниме-глаза, румянец и рот-липсинк
            self._draw_2d_face(p, cx, cy_c + dim * 0.025, dim, t, blink, speak_lvl,
                               c_acc, c_acc if not is_girl else QColor("#c084fc"), astral=True)
            p.restore()
        finally:
            if not hasattr(p, "isActive") or p.isActive():
                p.end()


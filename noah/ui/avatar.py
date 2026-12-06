"""Оверлей-аватар Ной: живой 3D (Three.js + VRM) и детализированный 2D (QPainter).

Особенности:
  • всегда поверх окон (в режиме оверлея), без рамки, прозрачный фон;
  • встроенные 3D/2D персонажи: «android» (RK900 Кибер-андроид) и «aria-3d» (Ария);
  • поддержка 39 моделей каталога Grab3D (CC0) и своих .vrm / .glb файлов;
  • живое поведение: дыхание, моргание, саккады и слежение взглядом за курсором,
    липсинк при речи, микроэмоции и кивок по клику;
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
    QLinearGradient,
    QPainterPath,
    QRegion,
    QPixmap,
)
from PySide6.QtWidgets import QWidget, QMenu, QApplication

from noah import DATA_DIR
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

    def __init__(self, size: int = 160, fps: int = 20, parent=None,
                 renderer: str | None = None, embedded: bool = False,
                 camera_mode: str = "portrait"):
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

        # Живость аватара: моргание, саккады взгляда, речь, наведение и микроэмоции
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

        cam_norm = str(camera_mode or "portrait").strip().lower()
        self._camera_mode = cam_norm if cam_norm in VALID_CAMERA_MODES else "portrait"

        # QtWebEngine + Three.js + @pixiv/three-vrm с откатом на QPainter
        self._web_view = None
        self._web_overlay = None
        self._web_server: Web3DAssetServer | None = None
        self._web_ready = False
        self._web_failed = False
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
        elif not hasattr(self, "isVisible") or self.isVisible():
            self._timer_ms = self._desired_timer_interval()
            self._timer.start(self._timer_ms)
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
        if self._web_view is not None:
            try:
                self._web_view.setGeometry(0, 0, sz, sz)
            except Exception:
                pass
        if self._web_overlay is not None:
            try:
                self._web_overlay.setGeometry(0, 0, sz, sz)
            except Exception:
                pass
        self._apply_click_through()
        self.update()

    def set_camera_mode(self, mode: str) -> None:
        """Выбрать ракурс камеры ('portrait' | 'bust' | 'full')."""
        m = str(mode or "portrait").strip().lower()
        if m not in VALID_CAMERA_MODES:
            m = "portrait"
        self._camera_mode = m
        self._run_js(
            f"window.NoahAvatarAPI && window.NoahAvatarAPI.setCameraMode({json.dumps(m)});"
        )
        self.update()

    def trigger_nod(self) -> None:
        """Дружелюбный кивок при взаимодействии."""
        self._run_js("window.NoahAvatarAPI && window.NoahAvatarAPI.triggerNod();")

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
                bg_mode = "stage" if self._embedded else "transparent"
                qurl = (
                    f"http://127.0.0.1:{port}/?style={quote(self._style)}"
                    f"&cam={quote(self._camera_mode)}&bg={bg_mode}"
                )
                mp = alib.resolve_3d_model_path(self._style)
                if mp is not None and mp.suffix.lower() in (".vrm", ".glb", ".gltf"):
                    murl = srv.model_url_for_path(mp)
                    if murl:
                        qurl += f"&model={quote(murl)}"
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

    def _probe_webgl_and_sync(self) -> None:
        def _after_probe(has_gl) -> None:
            if has_gl is False:
                self._fallback_to_qpainter("WebGL недоступен в драйвере — откат на QPainter")
                return
            self._push_web3d_state()
            self._push_web3d_emotion()
            self._push_web3d_speaking()
            self._sync_timer_rate()
            if getattr(self, "_paused", False):
                self._run_js("window.NoahAvatarAPI && window.NoahAvatarAPI.setPaused(true);")

        self._run_js(
            "Boolean(window.NoahAvatarAPI && window.NoahAvatarAPI.hasWebGL())",
            _after_probe,
        )

    def _push_web3d_style(self) -> None:
        if self._web_server is None:
            return
        mp = alib.resolve_3d_model_path(self._style)
        murl = ""
        if mp is not None and mp.suffix.lower() in (".vrm", ".glb", ".gltf"):
            murl = self._web_server.model_url_for_path(mp)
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

    def _push_web3d_pointer(self, nx: float, ny: float) -> None:
        self._run_js(
            f"window.NoahAvatarAPI && window.NoahAvatarAPI.setPointer({float(nx):.3f}, {float(ny):.3f});"
        )

    def shutdown_web3d(self) -> None:
        """Остановить локальный asset-сервер 3D-аватара и освободить WebEngine."""
        self._web_ready = False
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
        head = QRegion(int(w * 0.14), int(h * 0.04), int(w * 0.72), int(h * 0.62), QRegion.Ellipse)
        body = QRegion(int(w * 0.08), int(h * 0.56), int(w * 0.84), int(h * 0.44), QRegion.Ellipse)
        self.setMask(head | body)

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
        self._rot = (self._rot + speed) % 360
        self._step_liveness()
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
            if time.time() >= self._emotion_until:
                self._emotion_until = 0.0
                self._emotion = _STATE_DEFAULT_EMOTION.get(state, "neutral")
            self._push_web3d_state()
            self._push_web3d_emotion()
            self.update()

    def set_speaking(self, speaking: bool, level: float | None = None) -> None:
        """Включить/выключить реакцию аватара на речь (губы, волна, наклон)."""
        self._speaking = bool(speaking)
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
        self.update()

    def set_emotion(self, emotion: str, duration_s: float = 4.0) -> None:
        """Задать микроэмоцию аватара (neutral/happy/curious/focused/alert)."""
        em = str(emotion or "neutral").strip().lower()
        if em not in VALID_EMOTIONS:
            em = "neutral"
        self._emotion = em
        self._emotion_until = (time.time() + max(0.5, float(duration_s))) if em != "neutral" else 0.0
        self._push_web3d_emotion()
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
            is_act = self._timer.isActive() if hasattr(self._timer, "isActive") else False
            if not is_act:
                self._timer_ms = self._desired_timer_interval()
                self._timer.start(self._timer_ms)
        if self._web_view is None and self._renderer_pref != "qpainter" and not self._web_failed:
            self._sync_web3d_backend()
        super().showEvent(event)

    def hideEvent(self, event) -> None:  # noqa: N802
        self._timer.stop()
        super().hideEvent(event)

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.LeftButton:
            self.trigger_nod()
            if not self._embedded:
                self._dragging = True
                self._drag_off = event.globalPosition().toPoint() - self.pos()

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        try:
            pt = event.position()
            nx = max(-1.0, min(1.0, (pt.x() / max(1.0, self.width())) * 2.0 - 1.0))
            ny = max(-1.0, min(1.0, (pt.y() / max(1.0, self.height())) * 2.0 - 1.0))
            self._gaze_tx = nx * 0.65
            self._gaze_ty = ny * 0.45
            self._pointer_until = time.time() + 1.8
            self._push_web3d_pointer(nx, -ny)
        except Exception:
            pass
        if self._dragging and not self._embedded:
            self.move(event.globalPosition().toPoint() - self._drag_off)
            self._moved = True

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if self._dragging and self._moved:
            self._save_pos()
        self._dragging = False
        self._moved = False

    def mouseDoubleClickEvent(self, event) -> None:  # noqa: N802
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
                if blink > 0.12:
                    lid = QColor(14, 12, 26, int(min(170, blink * 155)))
                    p.fillRect(QRectF(pad, pad, w - 2 * pad, (h - 2 * pad) * 0.32 * blink), lid)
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
        """Портрет кибер-андроида (RK900 CyberLife) на QPainter — светлый пиджак, живые глаза, LED на виске."""
        p = QPainter(self)
        try:
            self._draw_android_impl(p, now, blink, speak_lvl)
        finally:
            if not hasattr(p, "isActive") or p.isActive():
                p.end()

    def _draw_android_impl(self, p: QPainter, now: float, blink: float, speak_lvl: float) -> None:
        p.setCompositionMode(QPainter.CompositionMode_Source)
        p.fillRect(self.rect(), Qt.transparent)
        p.setCompositionMode(QPainter.CompositionMode_SourceOver)
        p.setRenderHint(QPainter.Antialiasing, True)
        w, h = self.width(), self.height()
        cx = w / 2.0
        color = QColor(STATE_COLORS.get(self._state, STATE_COLORS["idle"]))
        if self._emotion == "happy":
            color = QColor("#34d399")
        t = now - self._t0
        bob = math.sin(t * (2.6 if self._state == "thinking" else 1.4)) * (h * 0.011)

        # 1) мягкое свечение позади + живая голографическая дуга состояния
        pulse = 0.22 + 0.12 * math.sin(t * 2.4) + speak_lvl * 0.20
        glow = QRadialGradient(cx, h * 0.48, w * 0.50)
        gc = QColor(color); gc.setAlphaF(min(0.80, pulse))
        gc2 = QColor(color); gc2.setAlphaF(0.0)
        glow.setColorAt(0.30, gc)
        glow.setColorAt(1.0, gc2)
        p.setBrush(QBrush(glow))
        p.setPen(Qt.NoPen)
        p.drawEllipse(self.rect())

        arc_col = QColor(color)
        arc_col.setAlphaF(0.42 if self._state == "idle" else 0.78)
        p.setPen(QPen(arc_col, max(1.4, w * 0.011), Qt.SolidLine, Qt.RoundCap))
        p.setBrush(Qt.NoBrush)
        arc_pad = w * 0.075
        p.drawArc(
            QRectF(arc_pad, arc_pad, w - 2 * arc_pad, h - 2 * arc_pad),
            int((self._rot * 0.6) * 16),
            int(110 * 16),
        )

        # 2) Плечи / светлый кибер-пиджак RK900
        body_top = h * 0.68 + bob
        jacket = QLinearGradient(cx, body_top, cx, h)
        jacket.setColorAt(0.0, QColor("#f1f5f9"))
        jacket.setColorAt(1.0, QColor("#cbd5e1"))
        p.setBrush(QBrush(jacket))
        body_path = QPainterPath()
        bw = w * 0.37
        body_path.moveTo(cx - bw, h)
        body_path.cubicTo(cx - bw, body_top, cx - w * 0.16, body_top - h * 0.03, cx - w * 0.09, body_top)
        body_path.lineTo(cx + w * 0.09, body_top)
        body_path.cubicTo(cx + w * 0.16, body_top - h * 0.03, cx + bw, body_top, cx + bw, h)
        body_path.closeSubpath()
        p.drawPath(body_path)

        # Тёмный V-вырез, синий галстук RK900 и зажим поверх тёмной манишки
        p.setBrush(QColor("#0f172a"))
        vpath = QPainterPath()
        vpath.moveTo(cx - w * 0.075, body_top - h * 0.005)
        vpath.lineTo(cx + w * 0.075, body_top - h * 0.005)
        vpath.lineTo(cx, h * 0.96)
        vpath.closeSubpath()
        p.drawPath(vpath)

        tie_g = QLinearGradient(cx, body_top, cx, h * 0.96)
        tie_g.setColorAt(0.0, QColor("#2563eb"))
        tie_g.setColorAt(1.0, QColor("#1e3a8a"))
        p.setBrush(QBrush(tie_g))
        tie_path = QPainterPath()
        tie_path.moveTo(cx - w * 0.024, body_top + h * 0.004)
        tie_path.lineTo(cx + w * 0.024, body_top + h * 0.004)
        tie_path.lineTo(cx + w * 0.030, h * 0.88)
        tie_path.lineTo(cx, h * 0.945)
        tie_path.lineTo(cx - w * 0.030, h * 0.88)
        tie_path.closeSubpath()
        p.drawPath(tie_path)

        p.setBrush(QColor("#cbd5e1"))
        p.drawRoundedRect(QRectF(cx - w * 0.006, h * 0.81 + bob * 0.4, w * 0.036, max(1.5, h * 0.011)), 1, 1)

        # Высокий воротник-стойка и светящиеся кибер-швы RK900
        p.setPen(QPen(QColor("#1e293b"), max(2.0, w * 0.025), Qt.SolidLine, Qt.RoundCap))
        p.setBrush(Qt.NoBrush)
        p.drawArc(QRectF(cx - w * 0.09, body_top - h * 0.02, w * 0.18, h * 0.08),
                  195 * 16, 150 * 16)
        p.setPen(QPen(color, max(1.1, w * 0.007), Qt.SolidLine, Qt.RoundCap))
        p.drawArc(QRectF(cx - w * 0.092, body_top - h * 0.024, w * 0.184, h * 0.075),
                  198 * 16, 144 * 16)
        for side in (-1, 1):
            p.drawLine(QPointF(cx + side * w * 0.12, body_top + h * 0.012),
                       QPointF(cx + side * w * 0.30, body_top + h * 0.065))

        # Светящийся треугольник CyberLife и индекс-полоска на груди справа
        p.setPen(QPen(color, max(1.4, w * 0.011)))
        p.setBrush(Qt.NoBrush)
        tx = cx + w * 0.14
        ty = h * 0.84 + bob * 0.3
        tr = w * 0.034
        tri = QPainterPath()
        tri.moveTo(tx - tr, ty - tr * 0.7)
        tri.lineTo(tx + tr, ty - tr * 0.7)
        tri.lineTo(tx, ty + tr * 1.0)
        tri.closeSubpath()
        p.drawPath(tri)
        p.drawLine(QPointF(tx - tr * 0.9, ty + tr * 1.35), QPointF(tx + tr * 0.9, ty + tr * 1.35))

        # 3) Шея с мягкой тенью подбородка
        p.setPen(Qt.NoPen)
        neck_g = QLinearGradient(cx, h * 0.54 + bob, cx, body_top + 4)
        neck_g.setColorAt(0.0, QColor("#d9c2b8"))
        neck_g.setColorAt(1.0, QColor("#f2e3da"))
        p.setBrush(QBrush(neck_g))
        p.drawRoundedRect(QRectF(cx - w * 0.068, h * 0.55 + bob, w * 0.136, h * 0.15), 4, 4)

        # 4) Голова + волосы + живые черты лица
        head_cy = h * 0.39 + bob
        hx, hy = w * 0.225, h * 0.255
        p.save()
        p.translate(cx, head_cy)
        p.rotate(self._tilt_deg)
        p.translate(-cx, -head_cy)

        # Уши
        p.setBrush(QColor("#e8d3c8"))
        for side in (-1, 1):
            p.drawEllipse(QPointF(cx + side * hx * 0.98, head_cy + hy * 0.08), w * 0.028, h * 0.055)

        # Затылок/объём каштановых волос Коннора
        p.setBrush(QColor("#261b16"))
        p.drawEllipse(QPointF(cx, head_cy - hy * 0.24), hx * 1.06, hy * 0.96)

        # Лицо (скульптурный мягкий овал)
        face_g = QLinearGradient(cx - hx, head_cy - hy, cx + hx, head_cy + hy)
        face_g.setColorAt(0.0, QColor("#faf0ea"))
        face_g.setColorAt(0.65, QColor("#f0ded4"))
        face_g.setColorAt(1.0, QColor("#ddc4b8"))
        p.setBrush(QBrush(face_g))
        face = QPainterPath()
        face.moveTo(cx - hx * 0.94, head_cy - hy * 0.20)
        face.cubicTo(cx - hx * 0.98, head_cy - hy * 0.95, cx + hx * 0.98, head_cy - hy * 0.95, cx + hx * 0.94, head_cy - hy * 0.20)
        face.cubicTo(cx + hx * 0.88, head_cy + hy * 0.55, cx + hx * 0.42, head_cy + hy * 0.98, cx, head_cy + hy * 1.00)
        face.cubicTo(cx - hx * 0.42, head_cy + hy * 0.98, cx - hx * 0.88, head_cy + hy * 0.55, cx - hx * 0.94, head_cy - hy * 0.20)
        p.drawPath(face)

        # Каштановая причёска на боковой пробор + фирменная прядь Коннора
        hair_g = QLinearGradient(cx, head_cy - hy * 1.25, cx, head_cy - hy * 0.35)
        hair_g.setColorAt(0.0, QColor("#4f3b31"))
        hair_g.setColorAt(1.0, QColor("#241914"))
        p.setBrush(QBrush(hair_g))
        hair_path = QPainterPath()
        hair_path.moveTo(cx - hx * 0.96, head_cy - hy * 0.16)
        hair_path.cubicTo(cx - hx * 1.06, head_cy - hy * 0.98, cx - hx * 0.30, head_cy - hy * 1.26, cx + hx * 0.24, head_cy - hy * 1.18)
        hair_path.cubicTo(cx + hx * 0.88, head_cy - hy * 1.05, cx + hx * 1.06, head_cy - hy * 0.55, cx + hx * 0.95, head_cy - hy * 0.16)
        hair_path.cubicTo(cx + hx * 0.72, head_cy - hy * 0.52, cx + hx * 0.42, head_cy - hy * 0.34, cx + hx * 0.32, head_cy - hy * 0.28)
        hair_path.cubicTo(cx + hx * 0.24, head_cy - hy * 0.46, cx - hx * 0.14, head_cy - hy * 0.56, cx - hx * 0.52, head_cy - hy * 0.64)
        hair_path.cubicTo(cx - hx * 0.78, head_cy - hy * 0.56, cx - hx * 0.90, head_cy - hy * 0.32, cx - hx * 0.96, head_cy - hy * 0.16)
        p.drawPath(hair_path)

        # Тёплый блик на волосах
        p.setPen(QPen(QColor(214, 185, 165, 80), max(1.5, w * 0.014), Qt.SolidLine, Qt.RoundCap))
        p.setBrush(Qt.NoBrush)
        p.drawArc(QRectF(cx - hx * 0.75, head_cy - hy * 1.08, hx * 1.48, hy * 0.78), 35 * 16, 105 * 16)

        # Живые глаза (склера + градиентная радужка + зрачок + двойной блик + моргание)
        eye_y = head_cy - hy * 0.06
        eye_dx = hx * 0.42
        ew, eh = hx * 0.26, hy * 0.13
        open_k = max(0.08, 1.0 - blink * 0.92)
        gx = self._gaze_x * (ew * 0.18)
        gy = self._gaze_y * (eh * 0.25)
        for side in (-1, 1):
            ex = cx + side * eye_dx
            # Склера
            p.setBrush(QColor("#f8fafc"))
            p.setPen(Qt.NoPen)
            p.drawEllipse(QPointF(ex, eye_y), ew, eh * open_k)
            if open_k > 0.25:
                ir = min(ew * 0.58, eh * 0.92)
                ix = ex + gx
                iy = eye_y + gy
                ir_g = QRadialGradient(ix, iy, ir)
                ir_g.setColorAt(0.0, QColor("#38bdf8"))
                ir_g.setColorAt(0.65, QColor("#0284c7"))
                ir_g.setColorAt(1.0, QColor("#0c4a6e"))
                p.setBrush(QBrush(ir_g))
                p.drawEllipse(QPointF(ix, iy), ir, ir * min(1.0, open_k * 1.15))
                p.setBrush(QColor("#090d16"))
                p.drawEllipse(QPointF(ix, iy), ir * 0.46, ir * 0.46 * min(1.0, open_k * 1.15))
                p.setBrush(QColor("#ffffff"))
                p.drawEllipse(QPointF(ix - ir * 0.32, iy - ir * 0.32), ir * 0.23, ir * 0.23)
                p.setBrush(QColor(255, 255, 255, 175))
                p.drawEllipse(QPointF(ix + ir * 0.24, iy + ir * 0.22), ir * 0.11, ir * 0.11)
            # Ресничная линия верхнего века
            p.setPen(QPen(QColor("#1e293b"), max(1.2, w * 0.011), Qt.SolidLine, Qt.RoundCap))
            p.drawArc(QRectF(ex - ew, eye_y - eh * open_k, ew * 2, eh * 2 * open_k),
                      15 * 16, 150 * 16)

        # Брови (реакция на эмоции)
        brow_lift = -hy * (0.04 if self._emotion in ("happy", "alert") else 0.0)
        p.setPen(QPen(QColor("#2c1f19"), max(1.6, w * 0.015), Qt.SolidLine, Qt.RoundCap))
        for side in (-1, 1):
            bx = cx + side * eye_dx
            extra = -hy * 0.045 if (self._emotion == "curious" and side == 1) else 0.0
            by = eye_y - eh * 1.85 + brow_lift + extra
            tilt = (0.06 if self._emotion == "focused" else -0.02) * side
            p.drawLine(QPointF(bx - ew * 0.85, by + ew * tilt), QPointF(bx + ew * 0.85, by - ew * tilt))

        # Нос (тонкая тень переносицы и кончика)
        p.setPen(QPen(QColor(175, 140, 128, 155), max(1.0, w * 0.008), Qt.SolidLine, Qt.RoundCap))
        p.drawLine(QPointF(cx, head_cy - hy * 0.02), QPointF(cx - w * 0.01, head_cy + hy * 0.24))
        p.drawArc(QRectF(cx - w * 0.022, head_cy + hy * 0.21, w * 0.044, h * 0.022), 200 * 16, 140 * 16)

        # Губы (мягкая улыбка или живой открытый рот при речи)
        mouth_y = head_cy + hy * 0.54
        mw = hx * 0.34
        if speak_lvl > 0.05:
            mh = hy * (0.04 + 0.14 * speak_lvl)
            p.setPen(QPen(QColor("#9d6e6c"), max(1.2, w * 0.010)))
            p.setBrush(QColor("#2c1519"))
            p.drawEllipse(QPointF(cx, mouth_y), mw * 0.82, mh)
            if speak_lvl > 0.25:
                p.setPen(Qt.NoPen)
                p.setBrush(QColor(245, 240, 238, 190))
                p.drawRoundedRect(QRectF(cx - mw * 0.48, mouth_y - mh * 0.65, mw * 0.96, mh * 0.35), 2, 2)
        else:
            smile = hy * (0.058 if self._emotion == "happy" else 0.022)
            p.setPen(QPen(QColor("#a87b78"), max(1.6, w * 0.014), Qt.SolidLine, Qt.RoundCap))
            mpath = QPainterPath()
            mpath.moveTo(cx - mw, mouth_y - smile * 0.4)
            mpath.quadTo(cx, mouth_y + smile, cx + mw, mouth_y - smile * 0.4)
            p.drawPath(mpath)

        # Фирменное LED-кольцо CyberLife на правом виске
        led_r = w * 0.038
        led_cx, led_cy = cx + hx * 0.78, head_cy - hy * 0.34
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#0d0a17"))
        p.drawEllipse(QPointF(led_cx, led_cy), led_r * 1.4, led_r * 1.4)
        pen = QPen(color, max(1.5, w * 0.013))
        pen.setCapStyle(Qt.RoundCap)
        p.setPen(pen)
        p.setBrush(Qt.NoBrush)
        p.drawArc(int(led_cx - led_r), int(led_cy - led_r), int(led_r * 2), int(led_r * 2),
                  int(-self._rot * 16), int(140 * 16))
        p.setPen(QPen(QColor(255, 255, 255, 160), max(1.0, w * 0.007)))
        p.drawArc(int(led_cx - led_r), int(led_cy - led_r), int(led_r * 2), int(led_r * 2),
                  int((-self._rot + 165) * 16), int(45 * 16))
        p.restore()

    def _paint_aria_2d(self, now: float, blink: float, speak_lvl: float) -> None:
        """Женственный стилизованный 2D-портрет «Ария» (без мужского шлема)."""
        p = QPainter(self)
        try:
            self._paint_aria_2d_impl(p, now, blink, speak_lvl)
        finally:
            if not hasattr(p, "isActive") or p.isActive():
                p.end()

    def _paint_aria_2d_impl(self, p: QPainter, now: float, blink: float, speak_lvl: float) -> None:
        p.setCompositionMode(QPainter.CompositionMode_Source)
        p.fillRect(self.rect(), Qt.transparent)
        p.setCompositionMode(QPainter.CompositionMode_SourceOver)
        p.setRenderHint(QPainter.Antialiasing, True)
        w, h = self.width(), self.height()
        cx = w / 2.0
        color = QColor(STATE_COLORS.get(self._state, STATE_COLORS["thinking"]))
        if self._emotion == "happy":
            color = QColor("#f472b6")
        t = now - self._t0
        bob = math.sin(t * (2.6 if self._state == "thinking" else 1.4)) * (h * 0.011)

        # Мягкий неоновый ореол Арии
        pulse = 0.22 + 0.11 * math.sin(t * 2.2) + speak_lvl * 0.18
        aglow = QRadialGradient(cx, h * 0.48, w * 0.50)
        agc = QColor(color); agc.setAlphaF(min(0.75, pulse))
        agc2 = QColor(color); agc2.setAlphaF(0.0)
        aglow.setColorAt(0.30, agc)
        aglow.setColorAt(1.0, agc2)
        p.setBrush(QBrush(aglow))
        p.setPen(Qt.NoPen)
        p.drawEllipse(self.rect())

        # Задние локоны волос (глубокий индиго-сливовый)
        head_cy = h * 0.39 + bob
        hx, hy = w * 0.215, h * 0.245
        p.setPen(Qt.NoPen)
        back_hair = QLinearGradient(cx, head_cy - hy * 1.1, cx, h * 0.85)
        back_hair.setColorAt(0.0, QColor("#3b2868"))
        back_hair.setColorAt(1.0, QColor("#1c1236"))
        p.setBrush(QBrush(back_hair))
        hair_bg = QPainterPath()
        hair_bg.moveTo(cx - hx * 1.24, h * 0.72)
        hair_bg.cubicTo(cx - hx * 1.38, head_cy, cx - hx * 1.15, head_cy - hy * 1.22, cx, head_cy - hy * 1.22)
        hair_bg.cubicTo(cx + hx * 1.15, head_cy - hy * 1.22, cx + hx * 1.38, head_cy, cx + hx * 1.24, h * 0.72)
        hair_bg.quadTo(cx, h * 0.78, cx - hx * 1.24, h * 0.72)
        p.drawPath(hair_bg)

        # Плечи и жакет Арии
        body_top = h * 0.69 + bob
        jacket = QLinearGradient(cx, body_top, cx, h)
        jacket.setColorAt(0.0, QColor("#433470"))
        jacket.setColorAt(1.0, QColor("#1f173b"))
        p.setBrush(QBrush(jacket))
        body_path = QPainterPath()
        bw = w * 0.33
        body_path.moveTo(cx - bw, h)
        body_path.cubicTo(cx - bw, body_top, cx - w * 0.14, body_top - h * 0.025, cx - w * 0.08, body_top)
        body_path.lineTo(cx + w * 0.08, body_top)
        body_path.cubicTo(cx + w * 0.14, body_top - h * 0.025, cx + bw, body_top, cx + bw, h)
        body_path.closeSubpath()
        p.drawPath(body_path)

        # Сияющий ромб-кристалл на груди
        p.setPen(QPen(color, max(1.4, w * 0.011)))
        p.setBrush(Qt.NoBrush)
        cr = w * 0.030
        cy_gem = h * 0.85 + bob * 0.3
        gem = QPainterPath()
        gem.moveTo(cx, cy_gem - cr)
        gem.lineTo(cx + cr, cy_gem)
        gem.lineTo(cx, cy_gem + cr)
        gem.lineTo(cx - cr, cy_gem)
        gem.closeSubpath()
        p.drawPath(gem)

        # Изящная шея и тонкий светящийся кибер-чокер Арии
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#f5dfd6"))
        p.drawRoundedRect(QRectF(cx - w * 0.055, h * 0.55 + bob, w * 0.11, h * 0.15), 4, 4)
        p.setPen(QPen(QColor("#2c1d4d"), max(1.8, w * 0.014), Qt.SolidLine, Qt.RoundCap))
        p.setBrush(Qt.NoBrush)
        p.drawLine(QPointF(cx - w * 0.055, h * 0.625 + bob), QPointF(cx + w * 0.055, h * 0.625 + bob))
        p.setPen(Qt.NoPen)
        p.setBrush(color)
        p.drawEllipse(QPointF(cx, h * 0.625 + bob), w * 0.013, w * 0.013)

        # Голова с лёгким наклоном
        p.save()
        p.translate(cx, head_cy)
        p.rotate(self._tilt_deg)
        p.translate(-cx, -head_cy)

        # Передние пряди волос поверх плеч + светящиеся серьги-капли Арии
        p.setBrush(QBrush(back_hair))
        for side in (-1, 1):
            lock = QPainterPath()
            lock.moveTo(cx + side * hx * 0.94, head_cy + hy * 0.05)
            lock.cubicTo(cx + side * hx * 1.10, head_cy + hy * 0.55,
                       cx + side * hx * 0.98, h * 0.72,
                       cx + side * hx * 0.76, h * 0.78)
            lock.cubicTo(cx + side * hx * 0.88, head_cy + hy * 0.55,
                       cx + side * hx * 0.88, head_cy + hy * 0.10,
                       cx + side * hx * 0.94, head_cy + hy * 0.05)
            p.drawPath(lock)
            p.setBrush(color)
            p.drawEllipse(QPointF(cx + side * hx * 0.96, head_cy + hy * 0.30), w * 0.013, h * 0.025)
            p.setBrush(QBrush(back_hair))

        face_g = QLinearGradient(cx - hx, head_cy - hy, cx + hx, head_cy + hy)
        face_g.setColorAt(0.0, QColor("#fdf0eb"))
        face_g.setColorAt(0.7, QColor("#f5dbd2"))
        face_g.setColorAt(1.0, QColor("#e6c2b7"))
        p.setBrush(QBrush(face_g))
        face = QPainterPath()
        face.moveTo(cx - hx * 0.92, head_cy - hy * 0.22)
        face.cubicTo(cx - hx * 0.94, head_cy - hy * 0.92, cx + hx * 0.94, head_cy - hy * 0.92, cx + hx * 0.92, head_cy - hy * 0.22)
        face.cubicTo(cx + hx * 0.86, head_cy + hy * 0.54, cx + hx * 0.34, head_cy + hy * 0.96, cx, head_cy + hy * 0.98)
        face.cubicTo(cx - hx * 0.34, head_cy + hy * 0.96, cx - hx * 0.86, head_cy + hy * 0.54, cx - hx * 0.92, head_cy - hy * 0.22)
        p.drawPath(face)

        # Нежный румянец
        p.setBrush(QColor(244, 130, 146, 52))
        for side in (-1, 1):
            p.drawEllipse(QPointF(cx + side * hx * 0.54, head_cy + hy * 0.22), hx * 0.22, hy * 0.11)

        # Передние пряди и косая чёлка
        p.setBrush(QBrush(back_hair))
        bang = QPainterPath()
        bang.moveTo(cx - hx * 1.05, head_cy - hy * 0.10)
        bang.cubicTo(cx - hx * 1.08, head_cy - hy * 1.10, cx + hx * 1.08, head_cy - hy * 1.10, cx + hx * 1.05, head_cy - hy * 0.10)
        bang.cubicTo(cx + hx * 0.80, head_cy - hy * 0.65, cx + hx * 0.18, head_cy - hy * 0.42, cx - hx * 0.05, head_cy - hy * 0.58)
        bang.cubicTo(cx - hx * 0.32, head_cy - hy * 0.45, cx - hx * 0.82, head_cy - hy * 0.65, cx - hx * 1.05, head_cy - hy * 0.10)
        p.drawPath(bang)

        # Кибер-ободок со светящимися узлами
        p.setPen(QPen(color, max(1.5, w * 0.012), Qt.SolidLine, Qt.RoundCap))
        p.setBrush(Qt.NoBrush)
        p.drawArc(QRectF(cx - hx * 1.06, head_cy - hy * 0.98, hx * 2.12, hy * 1.40), 25 * 16, 130 * 16)
        p.setPen(Qt.NoPen)
        p.setBrush(color)
        for side in (-1, 1):
            p.drawEllipse(QPointF(cx + side * hx * 1.01, head_cy - hy * 0.36), w * 0.016, w * 0.016)

        # Глаза с ресницами и градиентной фиолетово-циановой радужкой
        eye_y = head_cy - hy * 0.04
        eye_dx = hx * 0.41
        ew, eh = hx * 0.27, hy * 0.145
        open_k = max(0.08, 1.0 - blink * 0.92)
        gx = self._gaze_x * (ew * 0.18)
        gy = self._gaze_y * (eh * 0.24)
        for side in (-1, 1):
            ex = cx + side * eye_dx
            p.setBrush(QColor("#ffffff"))
            p.setPen(Qt.NoPen)
            p.drawEllipse(QPointF(ex, eye_y), ew, eh * open_k)
            if open_k > 0.25:
                ir = min(ew * 0.60, eh * 0.92)
                ix = ex + gx
                iy = eye_y + gy
                ir_g = QRadialGradient(ix, iy, ir)
                ir_g.setColorAt(0.0, QColor("#a78bfa"))
                ir_g.setColorAt(0.65, QColor("#7c3aed"))
                ir_g.setColorAt(1.0, QColor("#3b1d7a"))
                p.setBrush(QBrush(ir_g))
                p.drawEllipse(QPointF(ix, iy), ir, ir * min(1.0, open_k * 1.15))
                p.setBrush(QColor("#090d16"))
                p.drawEllipse(QPointF(ix, iy), ir * 0.44, ir * 0.44 * min(1.0, open_k * 1.15))
                p.setBrush(QColor("#ffffff"))
                p.drawEllipse(QPointF(ix - ir * 0.30, iy - ir * 0.30), ir * 0.24, ir * 0.24)
                p.setBrush(QColor(255, 255, 255, 180))
                p.drawEllipse(QPointF(ix + ir * 0.22, iy + ir * 0.20), ir * 0.11, ir * 0.11)
            p.setPen(QPen(QColor("#1e1336"), max(1.4, w * 0.012), Qt.SolidLine, Qt.RoundCap))
            p.drawArc(QRectF(ex - ew * 1.04, eye_y - eh * open_k, ew * 2.08, eh * 2 * open_k),
                      10 * 16, 160 * 16)

        # Брови
        p.setPen(QPen(QColor("#2c1d4d"), max(1.2, w * 0.011), Qt.SolidLine, Qt.RoundCap))
        for side in (-1, 1):
            bx = cx + side * eye_dx
            extra = -hy * 0.04 if (self._emotion == "curious" and side == 1) else 0.0
            by = eye_y - eh * 1.85 + extra
            p.drawArc(QRectF(bx - ew * 0.9, by - eh * 0.4, ew * 1.8, eh * 0.9), 20 * 16, 140 * 16)

        # Носик
        p.setPen(QPen(QColor(185, 138, 132, 130), max(1.0, w * 0.007), Qt.SolidLine, Qt.RoundCap))
        p.drawArc(QRectF(cx - w * 0.018, head_cy + hy * 0.20, w * 0.036, h * 0.018), 200 * 16, 140 * 16)

        # Губы (лук Купидона и живая артикуляция)
        mouth_y = head_cy + hy * 0.54
        mw = hx * 0.31
        if speak_lvl > 0.05:
            mh = hy * (0.04 + 0.14 * speak_lvl)
            p.setPen(QPen(QColor("#c85a77"), max(1.2, w * 0.010)))
            p.setBrush(QColor("#381523"))
            p.drawEllipse(QPointF(cx, mouth_y), mw * 0.78, mh)
            if speak_lvl > 0.25:
                p.setPen(Qt.NoPen)
                p.setBrush(QColor(250, 244, 246, 200))
                p.drawRoundedRect(QRectF(cx - mw * 0.42, mouth_y - mh * 0.62, mw * 0.84, mh * 0.32), 2, 2)
        else:
            smile = hy * (0.068 if self._emotion == "happy" else 0.036)
            p.setPen(QPen(QColor("#c85a77"), max(1.6, w * 0.014), Qt.SolidLine, Qt.RoundCap))
            mpath = QPainterPath()
            mpath.moveTo(cx - mw, mouth_y - smile * 0.45)
            mpath.quadTo(cx, mouth_y + smile, cx + mw, mouth_y - smile * 0.45)
            p.drawPath(mpath)
            # Лёгкая дуга верхней губы (лук Купидона)
            p.setPen(QPen(QColor("#b94b69"), max(1.1, w * 0.009), Qt.SolidLine, Qt.RoundCap))
            top_m = QPainterPath()
            top_m.moveTo(cx - mw * 0.72, mouth_y - smile * 0.35)
            top_m.quadTo(cx - mw * 0.25, mouth_y - smile * 0.75, cx, mouth_y - smile * 0.38)
            top_m.quadTo(cx + mw * 0.25, mouth_y - smile * 0.75, cx + mw * 0.72, mouth_y - smile * 0.35)
            p.drawPath(top_m)

        p.restore()

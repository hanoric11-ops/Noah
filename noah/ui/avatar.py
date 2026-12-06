"""Оверлей-аватар Ной: живой 3D (Three.js + VRM) и детализированный 2D (QPainter).

Особенности:
  • всегда поверх окон (в режиме оверлея), без рамки, прозрачный фон;
  • встроенные 3D/2D аватары в стиле J.A.R.V.I.S.: «android» (Сфера Ноя Core) и «aria-3d» (Сфера Ария Astral);
  • поддержка 39 моделей каталога Grab3D (CC0) и своих .vrm / .glb файлов с костями/авто-ригом;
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
        self._orbit_dragging = False
        self._orbit_last = None
        self._orbit_moved = False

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

    def _push_web3d_pointer(self, nx: float, ny: float) -> None:
        self._run_js(
            f"window.NoahAvatarAPI && window.NoahAvatarAPI.setPointer({float(nx):.3f}, {float(ny):.3f});"
        )

    def _push_web3d_orbit(self, dyaw: float, dpitch: float) -> None:
        self._run_js(
            f"window.NoahAvatarAPI && window.NoahAvatarAPI.setOrbit({float(dyaw):.4f}, {float(dpitch):.4f});"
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
            self._pointer_until = time.time() + 1.8
            self._push_web3d_pointer(nx, -ny)
        except Exception:
            pass
        if self._dragging and not self._embedded:
            self.move(event.globalPosition().toPoint() - self._drag_off)
            self._moved = True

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
        """2D-откат встроенного аватара «Сфера Ноя (Core)» в стиле J.A.R.V.I.S."""
        self._draw_sphere_2d(now, blink, speak_lvl, astral=False)

    def _paint_aria_2d(self, now: float, blink: float, speak_lvl: float) -> None:
        """2D-откат встроенного аватара «Сфера Ария (Astral)» в стиле J.A.R.V.I.S."""
        self._draw_sphere_2d(now, blink, speak_lvl, astral=True)

    def _draw_sphere_2d(self, now: float, blink: float, speak_lvl: float,
                        astral: bool = False) -> None:
        """Голографическая сфера в стиле J.A.R.V.I.S. под Ноя (Core / Astral) на QPainter."""
        p = QPainter(self)
        try:
            self._draw_sphere_2d_impl(p, now, blink, speak_lvl, astral=astral)
        finally:
            if not hasattr(p, "isActive") or p.isActive():
                p.end()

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
            "idle": "#a78bfa" if astral else "#22d3ee",
            "listening": "#38bdf8",
            "thinking": "#a78bfa",
            "acting": "#f59e0b",
            "waiting_confirm": "#f472b6",
            "error": "#ef4444",
        }.get(self._state, "#22d3ee")
        state_secondary = {
            "idle": "#f472b6" if astral else "#6366f1",
            "listening": "#06b6d4",
            "thinking": "#6d28d9",
            "acting": "#ea580c",
            "waiting_confirm": "#9333ea",
            "error": "#991b1b",
        }.get(self._state, "#6366f1")
        state_accent = "#67e8f9" if astral else "#a5f3fc"
        if self._emotion == "happy":
            state_accent = "#fbcfe8" if astral else "#6ee7b7"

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

        bob = math.sin(t * 1.45) * (dim * 0.012)
        cy_orb = cy + bob
        gx = self._gaze_x * (dim * 0.028)
        gy = self._gaze_y * (dim * 0.028)

        breath = 1.0 + 0.018 * math.sin(t * 2.1) + speak_lvl * 0.055
        core_r = dim * 0.255 * breath

        # 1) Внешнее голографическое гало
        halo_r = dim * 0.48
        halo = QRadialGradient(cx, cy_orb, halo_r)
        h_mid = QColor(c_prim); h_mid.setAlphaF(min(0.65, 0.28 + speak_lvl * 0.25))
        h_edge = QColor(c_sec); h_edge.setAlphaF(0.0)
        halo.setColorAt(0.22, h_mid)
        halo.setColorAt(0.68, QColor(c_sec.red() if hasattr(c_sec, "red") else 99,
                                     c_sec.green() if hasattr(c_sec, "green") else 102,
                                     c_sec.blue() if hasattr(c_sec, "blue") else 241, 35)
                        if hasattr(QColor, "red") else h_edge)
        halo.setColorAt(1.0, h_edge)
        p.setPen(Qt.NoPen)
        p.setBrush(QBrush(halo))
        p.drawEllipse(QPointF(cx, cy_orb), halo_r, halo_r)

        # 2) Внутреннее энергетическое тело сферы
        sphere_grad = QRadialGradient(cx + gx * 0.8 - core_r * 0.22,
                                      cy_orb + gy * 0.8 - core_r * 0.22,
                                      core_r * 1.18)
        g_core = QColor("#ffffff"); g_core.setAlphaF(0.90)
        g_inner = QColor(c_acc); g_inner.setAlphaF(0.84)
        g_body = QColor(c_prim); g_body.setAlphaF(0.62)
        g_rim = QColor(c_sec); g_rim.setAlphaF(0.88)
        sphere_grad.setColorAt(0.0, g_core)
        sphere_grad.setColorAt(0.24, g_inner)
        sphere_grad.setColorAt(0.66, g_body)
        sphere_grad.setColorAt(1.0, g_rim)
        p.setBrush(QBrush(sphere_grad))
        p.drawEllipse(QPointF(cx, cy_orb), core_r, core_r)

        # 3) Переплетающиеся энергетические орбиты внутри плазмы
        for ri, tilt_deg, amp_k in ((0, 26.0, 0.56), (1, -38.0, 0.44), (2, 74.0, 0.34)):
            p.save()
            p.translate(cx + gx * 0.35, cy_orb + gy * 0.35)
            p.rotate(tilt_deg + math.sin(t * 0.8 + ri * 1.7) * 14.0 + self._tilt_deg)
            rx = core_r * 0.90
            ry = core_r * amp_k
            col_fil = QColor(c_acc if ri % 2 == 0 else c_sec)
            col_fil.setAlphaF(min(0.92, 0.48 + speak_lvl * 0.35))
            p.setPen(QPen(col_fil, max(1.1, dim * 0.009), Qt.SolidLine, Qt.RoundCap))
            p.setBrush(Qt.NoBrush)
            p.drawEllipse(QPointF(0.0, 0.0), rx, ry)
            p.restore()

        # 4) Сердечник кристалла (следит за курсором + пульсирует при речи и моргании)
        k_r = core_r * (0.28 + speak_lvl * 0.14) * (1.0 - blink * 0.25)
        kx, ky = cx + gx * 0.75, cy_orb + gy * 0.75
        diamond = QPainterPath()
        diamond.moveTo(kx, ky - k_r)
        diamond.cubicTo(kx + k_r * 0.35, ky - k_r * 0.35, kx + k_r * 0.35, ky - k_r * 0.35, kx + k_r, ky)
        diamond.cubicTo(kx + k_r * 0.35, ky + k_r * 0.35, kx + k_r * 0.35, ky + k_r * 0.35, kx, ky + k_r)
        diamond.cubicTo(kx - k_r * 0.35, ky + k_r * 0.35, kx - k_r * 0.35, ky + k_r * 0.35, kx - k_r, ky)
        diamond.cubicTo(kx - k_r * 0.35, ky - k_r * 0.35, kx - k_r * 0.35, ky - k_r * 0.35, kx, ky - k_r)
        diamond.closeSubpath()
        k_col = QColor("#ffffff")
        k_col.setAlphaF(min(0.98, 0.72 + speak_lvl * 0.26))
        p.setPen(Qt.NoPen)
        p.setBrush(k_col)
        p.drawPath(diamond)

        # 5) 24-полосный голосовой эквалайзер по окружности сферы
        eq_count = 24
        eq_base_r = dim * 0.305
        for i in range(eq_count):
            ang = (i / eq_count) * math.pi * 2.0 + t * 0.35 * speed_mult
            wave = 0.55 + 0.45 * math.sin(t * 13.0 + i * 1.35)
            bar_len = dim * (0.016 + speak_lvl * 0.072 * max(0.2, wave))
            if self._state == "listening" and speak_lvl <= 0.05:
                bar_len = dim * (0.024 + 0.016 * max(0.0, math.sin(t * 4.2 - i * 0.5)))
            x1 = cx + math.cos(ang) * eq_base_r
            y1 = cy_orb + math.sin(ang) * eq_base_r
            x2 = cx + math.cos(ang) * (eq_base_r + bar_len)
            y2 = cy_orb + math.sin(ang) * (eq_base_r + bar_len)
            bc = QColor(c_acc if i % 2 == 0 else c_prim)
            bc.setAlphaF(min(0.95, 0.38 + speak_lvl * 0.55))
            p.setPen(QPen(bc, max(1.4, dim * 0.012), Qt.SolidLine, Qt.RoundCap))
            p.drawLine(QPointF(x1, y1), QPointF(x2, y2))

        # 6) 3 концентрических HUD-кольца Джарвиса + шкала телеметрии
        p.setBrush(Qt.NoBrush)
        rot_base = (t * 44.0 * speed_mult) % 360.0
        for ring_r, lw, span1, span2, off, rcol in (
            (dim * 0.365, max(1.6, dim * 0.013), 125, 115, rot_base, c_prim),
            (dim * 0.405, max(1.3, dim * 0.010), 82, 82, -rot_base * 1.35, c_sec),
            (dim * 0.438, max(1.1, dim * 0.008), 54, 54, rot_base * 0.72 + self._gaze_x * 22.0, c_acc),
        ):
            rc = QColor(rcol)
            rc.setAlphaF(0.84 if ring_r < dim * 0.42 else 0.68)
            p.setPen(QPen(rc, lw, Qt.SolidLine, Qt.RoundCap))
            rect = QRectF(cx - ring_r, cy_orb - ring_r, ring_r * 2.0, ring_r * 2.0)
            p.drawArc(rect, int(off * 16), int(span1 * 16))
            p.drawArc(rect, int((off + 180.0) * 16), int(span2 * 16))

        tick_r1 = dim * 0.392
        tick_r2 = dim * 0.415
        tc = QColor(c_acc)
        tc.setAlphaF(0.45)
        p.setPen(QPen(tc, max(1.0, dim * 0.007), Qt.SolidLine, Qt.RoundCap))
        for ti in range(12):
            ang = (ti / 12.0) * math.pi * 2.0 + t * 0.2
            p.drawLine(
                QPointF(cx + math.cos(ang) * tick_r1, cy_orb + math.sin(ang) * tick_r1),
                QPointF(cx + math.cos(ang) * tick_r2, cy_orb + math.sin(ang) * tick_r2),
            )

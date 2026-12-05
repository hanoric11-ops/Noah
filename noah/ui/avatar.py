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
import random
import time
from pathlib import Path
from urllib.parse import quote

from PySide6.QtCore import Qt, QTimer, QPoint, QRectF, Signal
from PySide6.QtGui import QPainter, QColor, QRadialGradient, QPen, QBrush, QLinearGradient, QPainterPath, QRegion, QPixmap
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


class _AvatarMouseOverlay(QWidget):
    """Прозрачная прослойка над QWebEngineView: перехватывает клики и drag окна."""

    def __init__(self, owner: "Avatar") -> None:
        super().__init__(owner)
        self._owner = owner
        self.setAttribute(Qt.WA_TranslucentBackground, True)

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

_STATE_DEFAULT_EMOTION = {
    "idle": "neutral",
    "listening": "alert",
    "thinking": "curious",
    "acting": "focused",
    "waiting_confirm": "alert",
    "error": "alert",
}


class Avatar(QWidget):
    openPanelRequested = Signal()
    hideRequested = Signal()
    quitRequested = Signal()

    def __init__(self, size: int = 150, fps: int = 20, parent=None,
                 renderer: str | None = None):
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

        # v0.37 Шаг 2 (№29 Airi): живость — моргание, взгляд, речь и микроэмоции
        self._speaking = False
        self._speech_level = 0.0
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
        self._tilt_deg = 0.0

        # Этап 5.1: QtWebEngine + Three.js + @pixiv/three-vrm с честным откатом на QPainter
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

        # v0.32.0: стиль аватара (android / aria-3d / Grab3D / свой .vrm/.glb)
        self._style = "android"
        self._sprites: dict[str, QPixmap] = {}
        self._portrait: QPixmap | None = None
        self._load_style()
        self._sync_web3d_backend()

        self._apply_click_through()

        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self._timer.start(max(16, int(1000 / max(5, int(fps or 20)))))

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
                view.setAttribute(Qt.WA_TranslucentBackground, True)
                view.setStyleSheet("background: transparent;")
                page = view.page()
                page.setBackgroundColor(Qt.transparent)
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
                qurl = f"http://127.0.0.1:{port}/?style={quote(self._style)}"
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
            f"window.NoahAvatarAPI && window.NoahAvatarAPI.setStyle("
            f"{json.dumps(self._style)}, {json.dumps(murl)});"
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
        """Мимо силуэта мышь проходит насквозь.

        Для встроенного андроида используется форма «шлем + плечи».
        Для сторонних моделей (Grab3D спрайты/портрет) маска андроида
        НЕ применяется: прозрачные спрайты рисуются без обрезки, а портрет
        вписывается в ровный круг без голубой рамки и лишних краёв.
        """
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
        head = QRegion(int(w * 0.06), 0, int(w * 0.88), int(h * 0.74), QRegion.Ellipse)
        body = QRegion(int(w * 0.08), int(h * 0.55), int(w * 0.84), int(h * 0.46), QRegion.Ellipse)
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
        # 1) Затухание временной эмоции в базовую эмоцию текущего состояния
        if self._emotion_until > 0.0 and t >= self._emotion_until:
            self._emotion_until = 0.0
            self._emotion = _STATE_DEFAULT_EMOTION.get(self._state, "neutral")
            self._push_web3d_emotion()

        # 2) Цикл естественного моргания (иногда двойной)
        if t >= self._blink_next_t:
            self._blink_t0 = t
            self._blink_dur = 0.15 if self._state != "thinking" else 0.19
            if self._blink_double:
                self._blink_double = False
                self._blink_next_t = t + 0.28
            else:
                self._blink_double = (random.random() < 0.18)
                self._blink_next_t = t + random.uniform(3.0, 5.8)

        # 3) Взгляд (микросаккады и плавное слежение)
        if t >= self._gaze_next_t:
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
        self._gaze_x += (self._gaze_tx - self._gaze_x) * 0.18
        self._gaze_y += (self._gaze_ty - self._gaze_y) * 0.18

        # 4) Речевая огибающая и живой наклон головы
        rel_t = t - self._t0
        if self._speaking:
            # Естественная пульсация слогов, если внешняя громкость не подана
            wave = 0.55 + 0.25 * math.sin(rel_t * 15.0) + 0.20 * math.sin(rel_t * 23.0 + 1.1)
            target_lvl = max(0.25, min(1.0, wave if self._speech_level <= 0.05 else self._speech_level))
            self._speech_level += (target_lvl - self._speech_level) * 0.45
            target_tilt = math.sin(rel_t * 2.4) * 2.8
        else:
            self._speech_level *= 0.72
            if self._speech_level < 0.02:
                self._speech_level = 0.0
            if self._emotion == "curious":
                target_tilt = 3.8 + math.sin(rel_t * 1.1) * 0.7
            elif self._state == "thinking":
                target_tilt = -2.2 + math.sin(rel_t * 1.3) * 0.8
            else:
                target_tilt = math.sin(rel_t * 0.9) * 0.9
        self._tilt_deg += (target_tilt - self._tilt_deg) * 0.16

    def _tick(self) -> None:
        speed = {
            "idle": 0.7, "listening": 1.6, "thinking": 2.6, "acting": 3.4,
            "waiting_confirm": 1.8, "error": 1.0,
        }.get(self._state, 0.9)
        if self._speaking:
            speed = max(speed, 2.2)
        self._rot = (self._rot + speed) % 360
        self._step_liveness()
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
            self._speech_level = max(0.0, min(1.0, float(level)))
        elif not self._speaking:
            self._speech_level = 0.0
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
            "speaking": bool(self._speaking),
            "mouth": lvl,
            "speech_level": lvl,
            "emotion": self._emotion,
            "blink": round(self._blink_factor(), 3),
            "gaze": (round(self._gaze_x, 3), round(self._gaze_y, 3)),
            "tilt_deg": round(self._tilt_deg, 2),
        }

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
        if self._web_view is None and self._renderer_pref != "qpainter" and not self._web_failed:
            self._sync_web3d_backend()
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
        if self.renderer_mode() == "web3d":
            return
        now = time.time()
        blink = self._blink_factor(now)
        speak_lvl = self._speech_level if self._speaking else self._speech_level * 0.5

        # v0.32.0: 3D-модель (спрайты состояний) — соразмерна андроиду и с живой реакцией
        if not alib.is_builtin(self._style) and self._sprites:
            pm = self._sprites.get(self._state) or self._sprites.get("idle")
            if pm is not None:
                p = QPainter(self)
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
                p.end()
                return
        # v0.36.4: библиотека Grab3D без спрайтов — соразмерный живой портрет без
        # голубого ореола и рамки (голубое свечение оставлено только для android).
        if not alib.is_builtin(self._style) and self._style != "android" and self._portrait is not None:
            p = QPainter(self)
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
            p.end()
            return

        p = QPainter(self)
        p.setCompositionMode(QPainter.CompositionMode_Source)
        p.fillRect(self.rect(), Qt.transparent)
        p.setCompositionMode(QPainter.CompositionMode_SourceOver)
        p.setRenderHint(QPainter.Antialiasing, True)
        w, h = self.width(), self.height()
        cx = w / 2
        color = QColor(STATE_COLORS.get(self._state, STATE_COLORS["idle"]))
        if self._emotion == "happy":
            color = QColor("#34d399")
        t = now - self._t0

        # лёгкое «дыхание» персонажа по вертикали
        bob = math.sin(t * (2.6 if self._state == "thinking" else 1.4)) * (h * 0.012)

        # 1) мягкое свечение позади (пульс + всплеск при речи)
        pulse = 0.28 + 0.16 * math.sin(t * 2.2) + speak_lvl * 0.22
        glow = QRadialGradient(cx, h * 0.52, w * 0.62)
        gc = QColor(color); gc.setAlphaF(min(0.9, pulse))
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

        # ядро на груди (пульсирует + реагирует на речь)
        core_r = w * (0.050 + 0.008 * math.sin(t * 3.1) + speak_lvl * 0.018)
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

        # 5) голова-шлем (с живым микро-наклоном головы Airi)
        head_cy = h * 0.40 + bob
        hx, hy = w * 0.30, h * 0.30
        p.save()
        p.translate(cx, head_cy)
        p.rotate(self._tilt_deg)
        p.translate(-cx, -head_cy)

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

        # 6) визор + живые глаза (моргание + взгляд + эмоции)
        vw, vh = hx * 1.18, hy * 0.34
        vis_g = QLinearGradient(cx - vw / 2, head_cy, cx + vw / 2, head_cy)
        vc = QColor(color)
        vis_g.setColorAt(0.0, QColor(vc.red(), vc.green(), vc.blue(), 60))
        vis_g.setColorAt(0.5, QColor(vc.red(), vc.green(), vc.blue(), 220))
        vis_g.setColorAt(1.0, QColor(vc.red(), vc.green(), vc.blue(), 60))
        p.setBrush(QBrush(vis_g))
        p.setPen(Qt.NoPen)
        eye_open = max(0.08, 1.0 - blink * 0.92)
        cur_vh = max(2.0, vh * eye_open)
        p.drawRoundedRect(int(cx - vw / 2), int(head_cy - cur_vh / 2), int(vw), int(cur_vh),
                          int(cur_vh / 2), int(cur_vh / 2))

        # Два живых глаза/зрачка внутри визора (следят и моргают)
        eye_dx = vw * 0.24
        gx = self._gaze_x * (vw * 0.10)
        gy = self._gaze_y * (vh * 0.22)
        ew = vw * 0.15
        eh = max(1.5, vh * 0.56 * eye_open)
        wc = QColor("white"); wc.setAlphaF(0.75 + 0.18 * math.sin(t * 2.0))
        p.setBrush(wc)
        for side in (-1, 1):
            ex = cx + side * eye_dx + gx
            ey = head_cy + gy
            p.drawRoundedRect(int(ex - ew / 2), int(ey - eh / 2), int(ew), int(eh),
                              int(min(ew, eh) / 2), int(min(ew, eh) / 2))

        # 6b) голосовой эквалайзер / рот на нижней части шлема во время речи
        if speak_lvl > 0.03:
            mouth_y = head_cy + hy * 0.56
            bar_w = max(2.0, w * 0.018)
            gap = w * 0.032
            for bi in (-2, -1, 0, 1, 2):
                weight = 1.0 - abs(bi) * 0.24
                bh = max(2.0, hy * 0.26 * speak_lvl * weight * (0.65 + 0.35 * abs(math.sin(t * 14.0 + bi * 1.1))))
                bx = cx + bi * gap - bar_w / 2
                mc = QColor("white" if abs(bi) <= 1 else color)
                mc.setAlphaF(min(0.95, 0.45 + speak_lvl * 0.5))
                p.setBrush(mc)
                p.drawRoundedRect(int(bx), int(mouth_y - bh / 2), int(bar_w), int(bh),
                                  int(bar_w / 2), int(bar_w / 2))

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
        p.restore()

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

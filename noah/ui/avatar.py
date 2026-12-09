"""Оверлей-аватар Ной: живой 3D (Three.js + VRM / GLB) с надёжным композитингом.

Особенности:
  • всегда поверх окон (в режиме оверлея), без рамки, прозрачный фон;
  • 5 встроенных open-source 3D-персонажей (CC0 / VRM 1.0): «android» (Ной / RobotExpressive CC0),
    «aria-3d» (Ария VRM), «seed-san» (Сид / Seed-san VRM), «cat-cc0» (Кот CC0), «dragon-cc0» (Дракон CC0);
  • опциональный онлайн-каталог (VRoid Samples «anime-girl»/«anime-boy», Quaternius, Grab3D CC0 — скачиваются по выбору пользователя) и импорт своих .vrm / .glb файлов;
  • живое поведение: дыхание, моргание, полноэкранное слежение взглядом за курсором,
    липсинк при речи, микроэмоции, жесты/действия и свободная прогулка вдоль края экрана;
  • бесшовный ввод через WA_TransparentForMouseEvents (без перекрывающих виджетов) +
    авто-композитинг WebGL-кадра на Windows при прозрачном фоне DWM;
  • перетаскивание мышью с запоминанием позиции (data/avatar_pos.json),
    регулируемый размер и ракурс («Портрет / По пояс / Полный рост»).
"""
import base64
import json
import math
import random
import sys
import time
from pathlib import Path
from urllib.parse import quote

from PySide6.QtCore import Qt, QTimer, QPoint, QPointF, QRectF, Signal
try:
    from PySide6.QtCore import QEvent as _RawQEvent
except Exception:
    _RawQEvent = None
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
    from PySide6.QtGui import QImage as _RawQImage
except Exception:
    _RawQImage = None
try:
    from PySide6.QtGui import QCursor as _RawQCursor
except Exception:
    _RawQCursor = None
from PySide6.QtWidgets import QWidget, QMenu, QApplication

from noah import DATA_DIR
from noah.avatar_effects import (
    PettingTracker,
    classify_reply_reaction,
    compute_action_motion,
    compute_audio_beat,
    compute_proactive_beacon,
    compute_tap_reaction,
    idle_micro_habit,
    is_edge_docked,
    mood_liveness_profile,
)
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


def _enable_mouse_passthrough(widget) -> None:
    """Передавать события мыши из QWebEngineView и его внутренних виджетов напрямую родителю Avatar."""
    flag = getattr(Qt, "WA_TransparentForMouseEvents", None)
    no_focus = getattr(Qt, "NoFocus", None)
    targets = [widget]
    try:
        if hasattr(widget, "findChildren"):
            targets.extend(widget.findChildren(QWidget))
    except Exception:
        pass
    for w in targets:
        if flag is not None:
            try:
                w.setAttribute(flag, True)
            except Exception:
                pass
        if no_focus is not None:
            try:
                w.setFocusPolicy(no_focus)
            except Exception:
                pass


STATE_COLORS = {
    "idle":            QColor("#22d3ee"),   # голубой
    "listening":       QColor("#38bdf8"),   # небесно-голубой (слушает)
    "thinking":        QColor("#818cf8"),   # мягкий индиго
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
    archetypeDetected = _sig(dict)
    proactiveClicked = _sig()

    def __init__(self, size: int = 160, fps: int = 20, parent=None,
                 renderer: str | None = None, embedded: bool = False,
                 camera_mode: str = "portrait", roaming: bool | None = None,
                 perching: bool | None = None, style: str | None = None):
        super().__init__(parent)
        self._embedded = bool(embedded)
        size = max(80, min(360, int(size or 160)))
        self.setFixedSize(size, size)
        if not self._embedded:
            flags = Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool
            no_shadow = getattr(Qt, "NoDropShadowWindowHint", None)
            if no_shadow is not None:
                flags = flags | no_shadow
            self.setWindowFlags(flags)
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
        self._action_duration = 2.0
        self._action_until = 0.0
        self._action_motion: dict = compute_action_motion("", 0.0, 0.0)
        self._beat_level = 0.0
        self._sleeping = False
        self._sitting = False
        self._perched = False
        self._archetype_info: dict = {}
        self._hovered = False
        self._pet_tracker = PettingTracker()
        self._idle_since_ts = self._t0
        self._tap_count = 0
        self._tap_impulse = 0.0
        self._idle_habit = "calm"
        self._mood = "calm"
        self._proactive_hint: dict | None = None
        self._proactive_beacon = False
        self._proactive_pulse = 0.0
        self._proactive_initiative = True
        self._last_interaction_ts = self._t0
        self._last_proactive_cue_ts = 0.0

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

        # QtWebEngine + Three.js + @pixiv/three-vrm с авто-композитингом и откатом на QPainter
        self._web_view = None
        self._web_overlay = None
        self._web_server: Web3DAssetServer | None = None
        self._web_ready = False
        self._web_failed = False
        self._web_loaded_style = ""
        self._web_loaded_model = ""
        self._web_probe_retries = 0
        self._web_blit_active = False
        self._web_blit_inflight = False
        self._web_frame = None
        self._web_blit_timer = None
        try:
            from noah import config as cfgmod
            self._web_blit_pref = cfgmod.load().get("ui", {}).get("avatar_web_blit", None)
        except Exception:
            self._web_blit_pref = None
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
        self._load_style(style)
        self._sync_web3d_backend()

        self._apply_click_through()

        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self._timer_ms = self._desired_timer_interval()
        self._timer.start(self._timer_ms)

        # Отдельный лёгкий таймер полноэкранного слежения за курсором и плавной прогулки
        self._cursor_timer = QTimer(self)
        self._cursor_timer.timeout.connect(self._tick_cursor_and_roam)
        self._cursor_timer.start(90)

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
                self._cursor_timer.start(90)
        self._run_js(
            f"window.NoahAvatarAPI && window.NoahAvatarAPI.setPaused({'true' if p else 'false'});"
        )

    def _style_uses_web3d(self, style: str | None = None) -> bool:
        st = style if style is not None else self._style
        if alib.is_builtin(st):
            return True
        mp = alib.resolve_3d_model_path(st)
        return bool(mp is not None and mp.suffix.lower() in (".vrm", ".glb", ".gltf", ".obj"))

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

    def _apply_web_view_surface(self, w: int | None = None, h: int | None = None) -> None:
        """Разместить/скрыть нативный слой QWebEngineView, исключая двойную отрисовку в blit-режиме."""
        if self._web_view is None:
            return
        vw = max(1, int(w if w is not None else self.width()))
        vh = max(1, int(h if h is not None else self.height()))
        dont_show = getattr(Qt, "WA_DontShowOnScreen", None)
        if getattr(self, "_web_blit_active", False):
            try:
                if dont_show is not None:
                    self._web_view.setAttribute(dont_show, True)
            except Exception:
                pass
            try:
                self._web_view.setMask(QRegion(-10, -10, 1, 1))
            except Exception:
                pass
            try:
                # За границами клиентского окна Avatar (vw x vh) HWND полностью обрезан,
                # но сохраняет реальный размер vw x vh для WebGL captureFrame().
                self._web_view.setGeometry(vw + 64, vh + 64, vw, vh)
                self._web_view.lower()
            except Exception:
                pass
            return

        try:
            if dont_show is not None:
                self._web_view.setAttribute(dont_show, False)
        except Exception:
            pass
        try:
            self._web_view.clearMask()
        except Exception:
            pass
        try:
            self._web_view.setGeometry(0, 0, vw, vh)
            self._web_view.show()
            _enable_mouse_passthrough(self._web_view)
        except Exception:
            pass

    def _sync_web3d_geometry(self, w: int | None = None, h: int | None = None) -> None:
        self._apply_web_view_surface(w, h)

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
        self._idle_since_ts = time.time()
        self._run_js("window.NoahAvatarAPI && window.NoahAvatarAPI.triggerNod();")

    def trigger_tap(self) -> tuple[str, str, float]:
        """Живая реакция на клик/тап: улыбка, кивок/приветствие и вспышка ауры."""
        now_ts = time.time()
        self._idle_since_ts = now_ts
        self._last_interaction_ts = now_ts
        if self._sleeping:
            self.set_sleep(False)
        self._tap_count += 1
        self._tap_impulse = 1.0
        emo, act, dur = compute_tap_reaction(self._state, self._emotion, self._tap_count)
        self.set_emotion(emo, duration_s=dur)
        self._run_js("window.NoahAvatarAPI && window.NoahAvatarAPI.triggerTap && window.NoahAvatarAPI.triggerTap();")
        if act == "wave":
            self.trigger_action("wave", duration=min(2.2, dur))
        elif act == "celebrate":
            self.trigger_action("celebrate", duration=min(2.1, dur))
        elif act == "nod":
            self.trigger_nod()
        if self.renderer_mode() != "web3d":
            self.update()
        return emo, act, dur

    def set_mood(self, mood: str) -> None:
        """Обновить текущее настроение компаньона на аватаре (calm|cheerful|focused|empathetic|tired)."""
        m = str(mood or "calm").strip().lower() or "calm"
        self._mood = m
        safe = json.dumps(m)
        self._run_js(f"window.NoahAvatarAPI && window.NoahAvatarAPI.setMood && window.NoahAvatarAPI.setMood({safe});")

    def set_proactive_initiative(self, enabled: bool) -> None:
        """Включить или выключить ненавязчивую инициативу аватара в простое."""
        self._proactive_initiative = bool(enabled)

    def set_proactive_hint(
        self,
        title: str,
        text: str = "",
        action: dict | None = None,
        *,
        emotion: str = "",
        duration_s: float = 18.0,
    ) -> None:
        """Показать проактивный маячок инициативы и живой жест привлечения внимания."""
        ttl = str(title or "").strip()
        txt = str(text or "").strip()
        now = time.time()
        self._proactive_hint = {
            "title": ttl,
            "text": txt,
            "action": dict(action) if isinstance(action, dict) else None,
            "ts": now,
            "expires_ts": now + max(5.0, float(duration_s or 18.0)),
        }
        self._proactive_beacon = True
        self._proactive_pulse = 1.0
        if self._sleeping:
            self.set_sleep(False)
        if emotion:
            self.set_emotion(emotion, duration_s=min(8.0, max(2.0, float(duration_s or 6.0))))
        tip = f"✦ {ttl}: {txt}" if (ttl and txt) else (ttl or txt or "У Ноя есть подсказка — нажмите!")
        try:
            self.setToolTip(tip[:260])
        except Exception:
            pass
        cue_kind = "nod" if self._mood in ("tired", "empathetic") else "wave"
        self._run_js(
            f"window.NoahAvatarAPI && window.NoahAvatarAPI.triggerProactiveCue "
            f"&& window.NoahAvatarAPI.triggerProactiveCue({json.dumps(cue_kind)}, true);"
        )
        if self.renderer_mode() != "web3d":
            self.update()

    def clear_proactive_hint(self) -> None:
        """Снять проактивный маячок после просмотра или выполнения подсказки."""
        self._proactive_hint = None
        self._proactive_beacon = False
        self._proactive_pulse = 0.0
        try:
            self.setToolTip("")
        except Exception:
            pass
        self._run_js(
            "window.NoahAvatarAPI && window.NoahAvatarAPI.clearProactiveHint "
            "&& window.NoahAvatarAPI.clearProactiveHint();"
        )
        if self.renderer_mode() != "web3d":
            self.update()

    def trigger_shake(self) -> None:
        """Выразительное покачивание головой (отказ/сомнение/ошибка)."""
        self._idle_since_ts = time.time()
        if self._sleeping:
            self.set_sleep(False)
        self._run_js("window.NoahAvatarAPI && window.NoahAvatarAPI.triggerShake();")
        if self.renderer_mode() != "web3d":
            self._tilt_deg = -7.5
            self.update()

    def react_to_reply(self, text: str, ok: bool = True) -> tuple[str, str | None, float]:
        """Подстроиться эмоцией и мимикой/жестом под тон ответа ассистента."""
        emotion, action, dur = classify_reply_reaction(text, ok=ok)
        self._idle_since_ts = time.time()
        if self._sleeping:
            self.set_sleep(False)
        self.set_emotion(emotion, duration_s=dur)
        if action == "nod":
            self.trigger_nod()
        elif action == "shake":
            self.trigger_shake()
        elif action:
            self.trigger_action(action, duration=min(2.2, dur))
        return emotion, action, dur

    def set_sitting(self, sitting: bool) -> None:
        """Посадить или поднять аватара."""
        flag = bool(sitting)
        self._sitting = flag
        if not flag:
            self._perched = False
        self._push_web3d_sitting()

    def is_sitting(self) -> bool:
        """Сидит ли сейчас аватар."""
        return bool(getattr(self, "_sitting", False))

    def archetype_info(self) -> dict:
        """Текущая авто-классификация загруженной модели и её мимических возможностей."""
        if self._archetype_info:
            return dict(self._archetype_info)
        mp = alib.resolve_3d_model_path(self._style)
        return alib.inspect_model_metadata(mp, style_hint=self._style)

    def trigger_action(self, action: str, duration: float = 2.0) -> None:
        """Выполнить разовую живую анимацию или позу ('wave', 'sit', 'sit_toggle', 'bow', 'think', ...)."""
        act = str(action or "wave").strip().lower()
        if act == "sit_toggle":
            self.set_sitting(not bool(getattr(self, "_sitting", False)))
            return
        if act in ("shake", "no"):
            self.trigger_shake()
            return
        if act in ("stand", "stand_up"):
            self.set_sitting(False)
            return
        if act == "sit" and duration <= 0:
            self.set_sitting(True)
            return
        dur = max(0.6, min(8.0, float(duration or 2.0)))
        self._action_name = act
        self._action_duration = dur
        self._action_until = time.time() + dur
        self._action_motion = compute_action_motion(act, 0.0, max(0.0, time.time() - self._t0))
        self._run_js(
            f"window.NoahAvatarAPI && window.NoahAvatarAPI.triggerAction({json.dumps(act)}, {dur:.2f});"
        )
        if self.renderer_mode() != "web3d":
            self.update()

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
            if getattr(self, "_perched", False):
                self._perched = False
                self._sitting = False
                self._push_web3d_perched(False)

    def _tick_cursor_and_roam(self) -> None:
        if getattr(self, "_paused", False):
            return
        now = time.time()
        self._poll_global_cursor(now)
        self._step_roaming(now)

    def _poll_global_cursor(self, now: float | None = None) -> None:
        """Полноэкранное слежение взглядом и головой за курсором во всех мониторах."""
        if _RawQCursor is None or not hasattr(self, "mapToGlobal") or getattr(self, "_sleeping", False):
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
        if last is not None and abs(gx - last[0]) < 6 and abs(gy - last[1]) < 6:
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
                if getattr(self, "_sitting", False) or getattr(self, "_perched", False):
                    self._sitting = False
                    self._perched = False
                    self._push_web3d_perched(False)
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
            if bool(getattr(self, "_perch_window_title", "")):
                self._perched = True
                self._sitting = True
                self._push_web3d_perched(True)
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

    def eventFilter(self, obj, event):  # noqa: N802
        if obj is self._web_view and _RawQEvent is not None:
            try:
                if event.type() == _RawQEvent.ChildAdded:
                    _enable_mouse_passthrough(self._web_view)
            except Exception:
                pass
        return super().eventFilter(obj, event)

    def _start_web_blit(self) -> None:
        if self._web_blit_active:
            return
        self._web_blit_active = True
        self._web_blit_inflight = False
        self._apply_web_view_surface()
        self._run_js("window.NoahAvatarAPI && window.NoahAvatarAPI.setBlitMode && window.NoahAvatarAPI.setBlitMode(true);")
        if self._web_blit_timer is None:
            try:
                t = QTimer(self)
                t.timeout.connect(self._tick_web_blit)
                t.start(33)
                self._web_blit_timer = t
            except Exception:
                pass
        elif hasattr(self._web_blit_timer, "start"):
            try:
                self._web_blit_timer.start(33)
            except Exception:
                pass
        self._tick_web_blit()

    def _stop_web_blit(self) -> None:
        was_active = bool(getattr(self, "_web_blit_active", False))
        self._web_blit_active = False
        self._web_blit_inflight = False
        self._web_frame = None
        if self._web_blit_timer is not None:
            try:
                self._web_blit_timer.stop()
            except Exception:
                pass
        if was_active and not self._web_failed and self.renderer_mode() == "web3d":
            self._run_js("window.NoahAvatarAPI && window.NoahAvatarAPI.setBlitMode && window.NoahAvatarAPI.setBlitMode(false);")
            self._apply_web_view_surface()

    def _tick_web_blit(self) -> None:
        if not self._web_blit_active or self._paused or self._web_failed or not self._web_ready:
            return
        if self._web_blit_inflight or _RawQImage is None:
            return
        self._web_blit_inflight = True

        def _on_frame(data_url) -> None:
            self._web_blit_inflight = False
            if not self._web_blit_active or not isinstance(data_url, str) or "," not in data_url:
                return
            try:
                b64 = data_url.split(",", 1)[1]
                raw = base64.b64decode(b64)
                img = _RawQImage.fromData(raw)
                if img is not None and not img.isNull():
                    fmt_premul = getattr(_RawQImage, "Format_ARGB32_Premultiplied", None)
                    if fmt_premul is not None and hasattr(img, "format") and hasattr(img, "convertToFormat"):
                        if img.format() != fmt_premul:
                            img = img.convertToFormat(fmt_premul)
                    self._web_frame = img
                    self.update()
            except Exception:
                pass

        self._run_js("window.NoahAvatarAPI ? window.NoahAvatarAPI.captureFrame() : ''", _on_frame)

    def _probe_webgl_visibility(self, attempt: int = 0) -> None:
        """Проверить на desktop-оверлее, композитит ли драйвер QWebEngineView на прозрачное окно."""
        if self._embedded or self._web_failed or not self._web_ready or self._web_view is None:
            return
        if self._web_blit_pref is True:
            self._start_web_blit()
            return
        if self._web_blit_pref is False:
            return

        def _on_stats(stats) -> None:
            if not isinstance(stats, dict) or not stats.get("ready") or int(stats.get("triangles", 0)) <= 0:
                if attempt < 10 and not self._web_failed and self._web_ready:
                    QTimer.singleShot(350, lambda: self._probe_webgl_visibility(attempt + 1))
                return
            try:
                if hasattr(self._web_view, "grab") and _RawQImage is not None:
                    pm = self._web_view.grab()
                    img = pm.toImage() if hasattr(pm, "toImage") else None
                    if img is not None and not img.isNull() and img.width() > 4 and img.height() > 4:
                        w, h = img.width(), img.height()
                        max_a = 0
                        for fx in (0.35, 0.5, 0.65):
                            for fy in (0.28, 0.5, 0.72):
                                a = QColor(img.pixelColor(int(w * fx), int(h * fy))).alpha()
                                if a > max_a:
                                    max_a = a
                        if max_a < 10 and sys.platform == "win32":
                            self._start_web_blit()
            except Exception:
                pass

        self._run_js("window.NoahAvatarAPI ? window.NoahAvatarAPI.getStats() : null", _on_stats)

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
            self._stop_web_blit()
            if self._web_view is not None:
                try:
                    self._web_view.hide()
                except Exception:
                    pass
            return

        if self._web_view is None:
            try:
                srv = Web3DAssetServer()
                port = srv.start()
                view = _RawWebEngineView(self)
                view.setGeometry(0, 0, self.width(), self.height())
                _enable_mouse_passthrough(view)
                try:
                    view.installEventFilter(self)
                except Exception:
                    pass
                page = view.page()
                if self._embedded:
                    view.setStyleSheet("background: #09101d; border-radius: 14px;")
                    page.setBackgroundColor(QColor("#09101d"))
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
                    _enable_mouse_passthrough(view)
                    if getattr(self, "_web_blit_active", False):
                        self._run_js("window.NoahAvatarAPI && window.NoahAvatarAPI.setBlitMode && window.NoahAvatarAPI.setBlitMode(true);")
                    self._probe_webgl_and_sync()

                def _on_crashed(*_a) -> None:
                    self._fallback_to_qpainter("процесс WebEngine завершился — откат на QPainter")

                view.loadFinished.connect(_on_loaded)
                try:
                    view.renderProcessTerminated.connect(_on_crashed)
                except Exception:
                    pass

                self._web_server = srv
                self._web_view = view
                self._web_overlay = None
                self._web_probe_retries = 0
                bg_mode = "stage" if self._embedded else "transparent"
                qurl = (
                    f"http://127.0.0.1:{port}/?style={quote(self._style)}"
                    f"&cam={quote(self._camera_mode)}&bg={bg_mode}"
                )
                mp = alib.resolve_3d_model_path(self._style)
                mtag = ""
                if mp is not None and mp.suffix.lower() in (".vrm", ".glb", ".gltf", ".obj"):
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
            self._apply_web_view_surface()
            if self._web_ready:
                mp_str, mtag = self._cur_model_signature()
                cur_sig = f"{mp_str}:{mtag}"
                if (
                    self._style != getattr(self, "_web_loaded_style", "")
                    or cur_sig != getattr(self, "_web_loaded_model", "")
                ):
                    self._push_web3d_style()

    def _fallback_to_qpainter(self, reason: str) -> None:
        self._stop_web_blit()
        self._web_failed = True
        self._web_ready = False
        if self._web_view is not None:
            try:
                self._web_view.hide()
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
        if mp is not None and mp.suffix.lower() in (".vrm", ".glb", ".gltf", ".obj"):
            try:
                return str(mp), str(mp.stat().st_mtime_ns)
            except Exception:
                return str(mp), ""
        return "", ""

    def _query_web3d_archetype(self, retries_left: int = 3) -> None:
        def _on_stats(stats) -> None:
            if isinstance(stats, dict) and stats.get("archetype"):
                self._archetype_info = {
                    "archetype": str(stats.get("archetype") or ""),
                    "subtype": str(stats.get("subtype") or ""),
                    "archetypeLabelRu": str(stats.get("archetypeLabelRu") or ""),
                    "archetypeConfidence": float(stats.get("archetypeConfidence") or 0.0),
                    "mouthSource": str(stats.get("mouthSource") or ""),
                    "faceCapabilities": stats.get("faceCapabilities") or {},
                    "fingerCount": int(stats.get("fingerCount") or 0),
                    "bonesCount": int(stats.get("bonesCount") or 0),
                    "springCount": int(stats.get("springCount") or 0),
                    "hasRoboArm": bool(stats.get("hasRoboArm")),
                    "sitting": bool(stats.get("sitting")),
                }
                try:
                    self.archetypeDetected.emit(dict(self._archetype_info))
                except Exception:
                    pass
            elif retries_left > 0 and self._web_ready and not self._web_failed:
                QTimer.singleShot(350, lambda: self._query_web3d_archetype(retries_left - 1))

        self._run_js("window.NoahAvatarAPI ? window.NoahAvatarAPI.getStats() : null", _on_stats)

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
            if getattr(self, "_mood", "calm") != "calm":
                self._run_js(
                    f"window.NoahAvatarAPI && window.NoahAvatarAPI.setMood "
                    f"&& window.NoahAvatarAPI.setMood({json.dumps(self._mood)});"
                )
            phint = getattr(self, "_proactive_hint", None)
            if isinstance(phint, dict) and float(phint.get("expires_ts", 0.0) or 0.0) > time.time():
                cue_kind = "nod" if getattr(self, "_mood", "calm") in ("tired", "empathetic") else "wave"
                self._run_js(
                    f"window.NoahAvatarAPI && window.NoahAvatarAPI.triggerProactiveCue "
                    f"&& window.NoahAvatarAPI.triggerProactiveCue({json.dumps(cue_kind)}, true);"
                )
            if getattr(self, "_sitting", False):
                self._push_web3d_sitting()
            self._sync_timer_rate()
            self._query_web3d_archetype()
            if getattr(self, "_paused", False):
                self._run_js("window.NoahAvatarAPI && window.NoahAvatarAPI.setPaused(true);")
            elif not self._embedded:
                QTimer.singleShot(750, self._probe_webgl_visibility)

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
        if mp is not None and mp.suffix.lower() in (".vrm", ".glb", ".gltf", ".obj"):
            murl = self._web_server.model_url_for_path(mp)
            if murl:
                try:
                    mtag = str(mp.stat().st_mtime_ns)
                    murl = f"{murl}?t={mtag}"
                except Exception:
                    pass
        self._web_loaded_style = self._style
        self._web_loaded_model = f"{mp or ''}:{mtag}"
        self._archetype_info = {}
        self._run_js(
            f"window.NoahAvatarAPI && (window.NoahAvatarAPI.setCameraMode({json.dumps(self._camera_mode)}), "
            f"Promise.resolve(window.NoahAvatarAPI.setStyle({json.dumps(self._style)}, {json.dumps(murl)}))"
            f".then(() => window.NoahAvatarAPI.getStats()));",
            lambda st: self._handle_web3d_stats_cb(st),
        )

    def _handle_web3d_stats_cb(self, stats) -> None:
        if isinstance(stats, dict) and stats.get("archetype"):
            self._archetype_info = {
                "archetype": str(stats.get("archetype") or ""),
                "subtype": str(stats.get("subtype") or ""),
                "archetypeLabelRu": str(stats.get("archetypeLabelRu") or ""),
                "archetypeConfidence": float(stats.get("archetypeConfidence") or 0.0),
                "mouthSource": str(stats.get("mouthSource") or ""),
                "faceCapabilities": stats.get("faceCapabilities") or {},
                "fingerCount": int(stats.get("fingerCount") or 0),
                "bonesCount": int(stats.get("bonesCount") or 0),
                "springCount": int(stats.get("springCount") or 0),
                "hasRoboArm": bool(stats.get("hasRoboArm")),
                "sitting": bool(stats.get("sitting")),
            }
            try:
                self.archetypeDetected.emit(dict(self._archetype_info))
            except Exception:
                pass
        else:
            QTimer.singleShot(300, lambda: self._query_web3d_archetype(2))

    def _push_web3d_sitting(self) -> None:
        self._run_js(
            f"window.NoahAvatarAPI && window.NoahAvatarAPI.setSitting({'true' if self._sitting else 'false'});"
        )

    def _push_web3d_perched(self, perched: bool) -> None:
        self._run_js(
            f"window.NoahAvatarAPI && window.NoahAvatarAPI.setPerched({'true' if perched else 'false'});"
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
        if (now - last_t) < 0.048 and abs(nx - lnx) < 0.025 and abs(ny - lny) < 0.025:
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
        self._stop_web_blit()
        self._web_ready = False
        self._web_loaded_style = ""
        self._web_loaded_model = ""
        self._web_overlay = None
        if self._web_view is not None:
            try:
                self._web_view.removeEventFilter(self)
            except Exception:
                pass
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
        if self._sprites:
            self.clearMask()
            return
        if self._portrait is not None:
            pad = max(14, int(w * 0.14))
            self.setMask(QRegion(pad, pad, max(1, w - 2 * pad), max(1, h - 2 * pad), QRegion.Ellipse))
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

        mprof = mood_liveness_profile(getattr(self, "_mood", "calm"))

        if t >= self._blink_next_t:
            self._blink_t0 = t
            base_bd = float(mprof.get("blink_dur", 0.15) or 0.15)
            self._blink_dur = max(0.11, base_bd + (0.04 if self._state == "thinking" else 0.0))
            if self._blink_double:
                self._blink_double = False
                self._blink_next_t = t + 0.28
            else:
                self._blink_double = (random.random() < 0.18)
                min_gap = 2.4 if self._mood == "tired" else 3.0
                max_gap = 4.6 if self._mood == "tired" else 5.8
                self._blink_next_t = t + random.uniform(min_gap, max_gap)

        if t >= self._pointer_until and t >= self._gaze_next_t:
            if self._state == "thinking":
                self._gaze_tx = random.choice((-0.55, 0.55))
                self._gaze_ty = -0.35
                self._gaze_next_t = t + random.uniform(1.4, 2.6)
            elif self._state in ("waiting_confirm", "listening") or getattr(self, "_proactive_hint", None) is not None:
                self._gaze_tx = random.uniform(-0.12, 0.12)
                self._gaze_ty = random.uniform(-0.08, 0.08)
                self._gaze_next_t = t + random.uniform(1.8, 3.2)
            else:
                sway_k = float(mprof.get("sway_mul", 1.0) or 1.0)
                self._gaze_tx = random.uniform(-0.42, 0.42) * min(1.15, sway_k)
                self._gaze_ty = random.uniform(-0.18, 0.18)
                self._gaze_next_t = t + random.uniform(1.6, 3.8)
        self._gaze_x += (self._gaze_tx - self._gaze_x) * 0.20
        self._gaze_y += (self._gaze_ty - self._gaze_y) * 0.20

        rel_t = t - self._t0
        if getattr(self, "_tap_impulse", 0.0) > 0.01:
            self._tap_impulse = max(0.0, float(self._tap_impulse) * 0.84)
        else:
            self._tap_impulse = 0.0

        act_name = str(getattr(self, "_action_name", "") or "")
        act_until = float(getattr(self, "_action_until", 0.0) or 0.0)
        act_dur = max(0.2, float(getattr(self, "_action_duration", 2.0) or 2.0))
        if act_name and t < act_until:
            prog = max(0.0, min(1.0, 1.0 - (act_until - t) / act_dur))
            self._action_motion = compute_action_motion(act_name, prog, rel_t)
        else:
            if act_name and t >= act_until:
                self._action_name = ""
            self._action_motion = compute_action_motion("", 0.0, rel_t)

        self._idle_habit = idle_micro_habit(rel_t, self._state, mood=getattr(self, "_mood", "calm"))
        phint = getattr(self, "_proactive_hint", None)
        if isinstance(phint, dict) and float(phint.get("expires_ts", 0.0) or 0.0) > 0.0 and t >= float(phint["expires_ts"]):
            self.clear_proactive_hint()
            phint = None
        beacon = compute_proactive_beacon(
            rel_t,
            max(0.0, t - float(getattr(self, "_last_interaction_ts", self._t0) or self._t0)),
            mood=getattr(self, "_mood", "calm"),
            has_proactive_hint=bool(phint),
            initiative_enabled=bool(getattr(self, "_proactive_initiative", True)),
        )
        self._proactive_beacon = bool(beacon.get("beacon_active", False))
        self._proactive_pulse = float(beacon.get("pulse", 0.0) or 0.0)
        cue = str(beacon.get("cue_action") or "")
        if (
            cue
            and not self._sleeping
            and self._state == "idle"
            and (t - float(getattr(self, "_last_proactive_cue_ts", 0.0) or 0.0)) >= 28.0
        ):
            self._last_proactive_cue_ts = t
            if cue == "wave":
                self.trigger_action("wave", duration=1.8)
            elif cue == "nod":
                self.trigger_nod()
            elif cue == "look":
                self._gaze_tx = random.choice((-0.45, 0.45))
                self._gaze_ty = -0.10
                self._gaze_next_t = t + 2.2
        habit_tilt = {
            "curious_tilt": 2.4,
            "shift_left": -1.3,
            "shift_right": 1.3,
            "attentive": 0.9,
            "soft_lean": 1.6,
            "gentle_nod": 1.1,
            "drowsy_droop": -2.0,
            "bounce": 0.8 * math.sin(rel_t * 3.0),
        }.get(self._idle_habit, 0.0)

        if self._speaking:
            phrase_mod = rel_t % 3.8
            phrase_gate = 0.14 if phrase_mod > 3.58 else 1.0
            wave = (
                0.76
                + 0.16 * math.sin(rel_t * 14.5)
                + 0.10 * math.sin(rel_t * 23.1 + 1.1)
                + 0.06 * math.cos(rel_t * 8.9)
            ) * phrase_gate
            base_lvl = self._speech_target if self._speech_target > 0.05 else 0.72
            target_lvl = max(0.10, min(1.0, base_lvl * wave))
            self._speech_level += (target_lvl - self._speech_level) * 0.48
            target_tilt = math.sin(rel_t * 2.3) * 2.4 + math.cos(rel_t * 1.4) * 1.1
        else:
            self._speech_target = 0.0
            self._speech_level *= 0.72
            if self._speech_level < 0.02:
                self._speech_level = 0.0
            sway_m = float(mprof.get("sway_mul", 1.0) or 1.0)
            tilt_off = float(mprof.get("tilt_offset", 0.0) or 0.0)
            if self._emotion == "curious":
                target_tilt = 3.8 + math.sin(rel_t * 1.1) * 0.7
            elif self._state == "thinking":
                target_tilt = -2.2 + math.sin(rel_t * 1.17) * 0.85 + math.cos(rel_t * 0.53) * 0.45
            elif self._state == "listening":
                target_tilt = 1.6 + math.sin(rel_t * 0.95) * 0.8
            else:
                target_tilt = (math.sin(rel_t * 0.73) * 0.95 + math.cos(rel_t * 0.41) * 0.55) * sway_m + habit_tilt + tilt_off
            if self._hovered:
                target_tilt += 1.2 * math.sin(rel_t * 1.5)
        target_tilt += float(self._action_motion.get("tilt_deg", 0.0) or 0.0)
        self._tilt_deg += (target_tilt - self._tilt_deg) * 0.18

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
        if self.renderer_mode() != "web3d" or not self._web_ready:
            self.update()

    # ------------------------------------------------------------ стиль
    def _load_style(self, preferred_style: str | None = None) -> None:
        """Загрузить выбранный стиль аватара (встроенные 3D / VRoid / CC0 / свой .vrm/.glb)."""
        pref = str(preferred_style or "").strip()
        if pref and (alib.is_builtin(pref) or alib.style_ready(pref)):
            style = pref
        else:
            style = alib.active_style()
        self._style = style
        self._sprites = {}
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
        has_3d = bool(mp is not None and mp.suffix.lower() in (".vrm", ".glb", ".gltf", ".obj"))
        if not alib.is_builtin(style) and not self._sprites and self._portrait is None and not has_3d:
            try:
                from noah import journal
                journal.log("аватар", f"модель «{style}» не готова — "
                                     "нет ни спрайтов, ни портрета, ни 3D-модели, "
                                     "показываю встроенного андроида")
            except Exception:
                pass
            self._style = "android"
            pp_def = alib.portrait_path("android")
            if pp_def is not None:
                try:
                    pm = QPixmap(str(pp_def))
                    if not pm.isNull():
                        self._portrait = pm
                except Exception:
                    pass
        self._apply_click_through()

    def set_style(self, style: str) -> bool:
        """Сменить стиль аватару (через UI/настройки)."""
        style = str(style or "").strip() or "android"
        if style == self._style and self.renderer_mode() == "web3d":
            mp_str, mtag = self._cur_model_signature()
            cur_sig = f"{mp_str}:{mtag}"
            if (
                self._web_loaded_style == style
                and self._web_loaded_model == cur_sig
                and self._web_view is not None
            ):
                return True

        self._web_frame = None
        if alib.is_builtin(style):
            self._style = style
            self._sprites = {}
            self._portrait = None
            pp = alib.portrait_path(style)
            if pp is not None:
                try:
                    pm = QPixmap(str(pp))
                    if not pm.isNull():
                        self._portrait = pm
                except Exception:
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
        has_3d = bool(mp is not None and mp.suffix.lower() in (".vrm", ".glb", ".gltf", ".obj"))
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
            "hovered": bool(self._hovered),
            "idle_habit": str(getattr(self, "_idle_habit", "calm")),
            "tap_active": bool(getattr(self, "_tap_impulse", 0.0) > 0.05),
            "mood": str(getattr(self, "_mood", "calm")),
            "active_action": str(self._action_name if time.time() < float(getattr(self, "_action_until", 0.0) or 0.0) else ""),
            "has_proactive_hint": getattr(self, "_proactive_hint", None) is not None,
            "proactive_beacon": bool(getattr(self, "_proactive_beacon", False)),
            "proactive_pulse": round(float(getattr(self, "_proactive_pulse", 0.0) or 0.0), 3),
            "pet_count": int(self._pet_tracker.pet_count),
            "emotion": self._emotion,
            "blink": round(self._blink_factor(), 3),
            "gaze": (round(self._gaze_x, 3), round(self._gaze_y, 3)),
            "tilt_deg": round(self._tilt_deg, 2),
        }

    @staticmethod
    def _all_screen_geometries() -> list:
        geoms = []
        try:
            if hasattr(QApplication, "screens"):
                for scr in QApplication.screens():
                    if scr is not None:
                        geoms.append(scr.availableGeometry())
        except Exception:
            pass
        if not geoms:
            try:
                prim = QApplication.primaryScreen()
                if prim is not None:
                    geoms.append(prim.availableGeometry())
            except Exception:
                pass
        return geoms

    def place_default(self) -> None:
        if self._embedded:
            return
        geoms = self._all_screen_geometries()
        if not geoms:
            return
        w, h = self.width(), self.height()
        try:
            if POS_FILE.exists():
                pos = json.loads(POS_FILE.read_text(encoding="utf-8"))
                x, y = int(pos.get("x", 0)), int(pos.get("y", 0))
                for avail in geoms:
                    if (avail.left() - 40 <= x <= avail.right() - 20
                            and avail.top() - 40 <= y <= avail.bottom() - 20):
                        cx = max(avail.left() + 8, min(x, avail.right() - w - 8))
                        cy = max(avail.top() + 8, min(y, avail.bottom() - h - 8))
                        self.move(cx, cy)
                        return
        except Exception:
            pass

        avail = geoms[0]
        margin = 28
        candidates = [
            (avail.right() - w - margin, avail.bottom() - h - margin),
            (avail.left() + margin, avail.bottom() - h - margin),
            (avail.right() - w - margin, avail.top() + margin),
            (avail.left() + margin, avail.top() + margin),
        ]
        panel_rects = self._visible_panel_rects(self)
        if panel_rects:
            for cx, cy in candidates:
                overlaps = any(
                    max(cx, pr.left()) < min(cx + w, pr.right())
                    and max(cy, pr.top()) < min(cy + h, pr.bottom())
                    for pr in panel_rects
                )
                if not overlaps:
                    self.move(cx, cy)
                    return
        self.move(candidates[0][0], candidates[0][1])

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
                    self._cursor_timer.start(90)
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
            if getattr(self, "_perched", False):
                self._perched = False
                self._sitting = False
                self._push_web3d_perched(False)
            if self._embedded:
                self._orbit_dragging = True
                self._orbit_moved = False
                try:
                    self._orbit_last = event.position()
                except Exception:
                    self._orbit_last = None
            else:
                self._dragging = True
                self._moved = False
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
        self._last_interaction_ts = time.time()
        if self._embedded:
            if self._orbit_dragging and not self._orbit_moved:
                if self._proactive_hint is not None:
                    self.proactiveClicked.emit()
                self.trigger_tap()
            self._orbit_dragging = False
            self._orbit_last = None
            self._orbit_moved = False
            return
        if self._dragging:
            if self._moved:
                self._save_pos()
                self._roam_next_t = time.time() + 22.0
            else:
                if self._proactive_hint is not None:
                    self.proactiveClicked.emit()
                self.trigger_tap()
        self._dragging = False
        self._moved = False

    def enterEvent(self, event) -> None:  # noqa: N802
        self._hovered = True
        self._run_js("window.NoahAvatarAPI && window.NoahAvatarAPI.setHovered && window.NoahAvatarAPI.setHovered(true);")
        if self.renderer_mode() != "web3d":
            self.update()
        try:
            super().enterEvent(event)
        except Exception:
            pass

    def leaveEvent(self, event) -> None:  # noqa: N802
        self._hovered = False
        self._run_js("window.NoahAvatarAPI && window.NoahAvatarAPI.setHovered && window.NoahAvatarAPI.setHovered(false);")
        if self.renderer_mode() != "web3d":
            self.update()
        try:
            super().leaveEvent(event)
        except Exception:
            pass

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
            "QMenu { background:#0b111d; color:#f1f5f9; border:1px solid rgba(56,189,248,0.34); "
            "border-radius:10px; padding:5px; } "
            "QMenu::item { padding:6px 14px; border-radius:6px; } "
            "QMenu::item:selected { background:#0284c7; color:#ffffff; } "
            "QMenu::separator { height:1px; background:#1e293b; margin:4px 8px; }"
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
            ("Сесть / Встать", "sit_toggle"),
            ("Поклон", "bow"),
            ("Задуматься", "think"),
            ("Потянуться", "stretch"),
            ("Танец", "dance"),
            ("Осмотреться", "look_around"),
            ("Презентация", "present"),
            ("Радостный жест", "celebrate"),
            ("Кивнуть", "nod"),
            ("Покачать головой", "shake"),
        ):
            act_menu.addAction(lbl, lambda _=False, a=act_id: self.trigger_action(a))
        sleep_lbl = "Разбудить" if self._sleeping else "Режим сна"
        menu.addAction(sleep_lbl, lambda: self.set_sleep(not self._sleeping))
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

    # ------------------------------------------------------------ отрисовка 2D / WebGL Blit
    def paintEvent(self, _event) -> None:  # noqa: N802
        # Режим композитинга WebGL-кадра на Windows при прозрачном DWM-окне (один атомарный проход без мерцания)
        if getattr(self, "_web_blit_active", False):
            p = QPainter(self)
            try:
                p.setCompositionMode(QPainter.CompositionMode_Source)
                frame = getattr(self, "_web_frame", None)
                if frame is not None:
                    p.setRenderHint(QPainter.SmoothPixmapTransform, True)
                    p.drawImage(self.rect(), frame)
                else:
                    p.fillRect(self.rect(), Qt.transparent)
            finally:
                if not hasattr(p, "isActive") or p.isActive():
                    p.end()
            return

        if self.renderer_mode() == "web3d":
            if self._web_ready:
                return
            # Пока WebEngine загружается и виден поверх родителя, не рисуем под ним
            # 2D-портрет, чтобы не возникало наложения двух слоёв на старте.
            if self._web_view is not None and not self._web_failed:
                if not getattr(self, "_embedded", False):
                    p = QPainter(self)
                    try:
                        p.setCompositionMode(QPainter.CompositionMode_Source)
                        p.fillRect(self.rect(), Qt.transparent)
                    finally:
                        if not hasattr(p, "isActive") or p.isActive():
                            p.end()
                return

        now = time.time()
        blink = self._blink_factor(now)
        speak_lvl = self._speech_level if self._speaking else self._speech_level * 0.5

        # 1. PNG-спрайты состояний (если сгенерированы)
        if not alib.is_builtin(self._style) and self._sprites:
            pm = self._sprites.get(self._state) or self._sprites.get("idle")
            if pm is not None:
                self._draw_sprite_2d(pm, now, blink, speak_lvl)
                return

        # 2. Качественный PNG-портрет реальной 3D-модели (все 5 встроенных + VRoid/CC0)
        if self._portrait is not None:
            self._draw_portrait_2d(self._portrait, now, blink, speak_lvl)
            return

        # 3. Запасной минималистичный неоновый бейдж состояния (если нет ни WebGL, ни PNG)
        self._draw_minimal_badge(now, speak_lvl)

    def _draw_sprite_2d(self, pm: QPixmap, now: float, blink: float, speak_lvl: float) -> None:
        p = QPainter(self)
        try:
            if not getattr(self, "_embedded", False):
                p.setCompositionMode(QPainter.CompositionMode_Source)
                p.fillRect(self.rect(), Qt.transparent)
            p.setCompositionMode(QPainter.CompositionMode_SourceOver)
            p.setRenderHint(QPainter.SmoothPixmapTransform, True)
            p.setRenderHint(QPainter.Antialiasing, True)
            w, h = self.width(), self.height()
            t = now - self._t0
            mprof = mood_liveness_profile(getattr(self, "_mood", "calm"))
            act_m = getattr(self, "_action_motion", None) or {}
            tap_k = float(getattr(self, "_tap_impulse", 0.0))
            b_spd = (2.6 if self._state == "thinking" else 1.5) * float(mprof.get("breath_speed", 1.0) or 1.0)
            b_amp = float(mprof.get("breath_amp", 1.0) or 1.0)
            breath = math.sin(t * b_spd) * b_amp
            bob = (
                breath * (h * 0.012)
                - (h * 0.018 if (self._emotion == "happy" or self._mood == "cheerful") else 0.0)
                - tap_k * (h * 0.022)
                + float(act_m.get("bob_k", 0.0) or 0.0) * h
            )
            pad = max(12.0, w * (0.14 - speak_lvl * 0.012))
            sx = (1.0 + breath * 0.012 + speak_lvl * 0.032 + tap_k * 0.025) * float(act_m.get("scale_x", 1.0) or 1.0)
            sy = (1.0 - breath * 0.008 + speak_lvl * 0.042 + tap_k * 0.025) * (1.0 - 0.045 * blink) * float(act_m.get("scale_y", 1.0) or 1.0)
            dx = (self._gaze_x + float(act_m.get("gaze_x", 0.0) or 0.0)) * (w * 0.018)
            dy = (self._gaze_y + float(act_m.get("gaze_y", 0.0) or 0.0)) * (h * 0.012)
            target = QRectF(pad, pad, w - 2 * pad, h - 2 * pad)
            p.save()
            p.translate(w / 2 + dx, h / 2 + bob + dy)
            p.rotate(self._tilt_deg * 0.85)
            p.scale(sx, sy)
            p.translate(-w / 2, -h / 2)
            p.drawPixmap(target, pm, QRectF(pm.rect()))
            self._draw_ambient_sparkles(p, w, h, pad, t, speak_lvl)
            self._draw_speech_bars(p, w, h, pad, t, speak_lvl)
            self._draw_sleep_zzz(p, w, h, pad, t)
            p.restore()
        finally:
            if not hasattr(p, "isActive") or p.isActive():
                p.end()

    def _draw_portrait_2d(self, pm: QPixmap, now: float, blink: float, speak_lvl: float) -> None:
        """Плавный живой портрет реальной 3D-модели без искусственных обручей."""
        p = QPainter(self)
        try:
            if not getattr(self, "_embedded", False):
                p.setCompositionMode(QPainter.CompositionMode_Source)
                p.fillRect(self.rect(), Qt.transparent)
            p.setCompositionMode(QPainter.CompositionMode_SourceOver)
            p.setRenderHint(QPainter.SmoothPixmapTransform, True)
            p.setRenderHint(QPainter.Antialiasing, True)
            w, h = self.width(), self.height()
            t = now - self._t0
            mprof = mood_liveness_profile(getattr(self, "_mood", "calm"))
            act_m = getattr(self, "_action_motion", None) or {}
            tap_k = float(getattr(self, "_tap_impulse", 0.0))
            b_spd = (2.6 if self._state == "thinking" else 1.5) * float(mprof.get("breath_speed", 1.0) or 1.0)
            b_amp = float(mprof.get("breath_amp", 1.0) or 1.0)
            breath = math.sin(t * b_spd) * b_amp
            bob = (
                breath * (h * 0.010)
                - (h * 0.015 if (self._emotion == "happy" or self._mood == "cheerful") else 0.0)
                - tap_k * (h * 0.020)
                + float(act_m.get("bob_k", 0.0) or 0.0) * h
            )
            pad = max(6.0, w * (0.05 - speak_lvl * 0.008))
            sx = (1.0 + breath * 0.011 + speak_lvl * 0.028 + tap_k * 0.022) * float(act_m.get("scale_x", 1.0) or 1.0)
            sy = (1.0 - breath * 0.007 + speak_lvl * 0.036 + tap_k * 0.022) * (1.0 - 0.035 * blink) * float(act_m.get("scale_y", 1.0) or 1.0)
            dx = (self._gaze_x + float(act_m.get("gaze_x", 0.0) or 0.0)) * (w * 0.014)
            dy = (self._gaze_y + float(act_m.get("gaze_y", 0.0) or 0.0)) * (h * 0.010)
            target = QRectF(pad, pad, w - 2 * pad, h - 2 * pad)
            rad = min(w, h) * 0.14
            eff_blink = max(blink, 0.92) if self._sleeping else max(blink, float(mprof.get("lid_bias", 0.0) or 0.0))

            path = QPainterPath()
            path.addRoundedRect(target, rad, rad)
            p.save()
            p.translate(w / 2 + dx, h / 2 + bob + dy)
            p.rotate(self._tilt_deg * 0.75)
            p.scale(sx, sy)
            p.translate(-w / 2, -h / 2)
            p.setClipPath(path)
            p.drawPixmap(target, pm, QRectF(pm.rect()))
            if eff_blink > 0.16:
                lid = QColor(14, 18, 36)
                lid.setAlphaF(min(0.24, eff_blink * 0.22))
                p.setPen(Qt.NoPen)
                p.setBrush(lid)
                p.drawRoundedRect(
                    QRectF(pad, pad, w - 2 * pad, (h - 2 * pad) * 0.18 * eff_blink),
                    rad * 0.5, rad * 0.5,
                )
            if self._state != "idle" or self._hovered or self._speaking or tap_k > 0.05:
                glow_hex = "#fbbf24" if tap_k > 0.25 else ("#6366f1" if self._sleeping else None)
                glow = QColor(glow_hex) if glow_hex else QColor(STATE_COLORS.get(self._state, STATE_COLORS["idle"]))
                glow.setAlphaF(0.32 if (self._speaking or self._hovered or tap_k > 0.1) else 0.18)
                p.setPen(Qt.NoPen)
                p.setBrush(QBrush(glow))
                bar_h = max(3.0, h * 0.045)
                p.drawRoundedRect(
                    QRectF(pad + rad * 0.4, h - pad - bar_h - 2.0, max(6.0, w - 2 * pad - rad * 0.8), bar_h),
                    bar_h * 0.5, bar_h * 0.5,
                )
            p.setClipping(False)
            self._draw_ambient_sparkles(p, w, h, pad, t, speak_lvl)
            self._draw_speech_bars(p, w, h, pad, t, speak_lvl)
            self._draw_sleep_zzz(p, w, h, pad, t)
            p.restore()
        finally:
            if not hasattr(p, "isActive") or p.isActive():
                p.end()

    def _draw_ambient_sparkles(self, p: QPainter, w: int, h: int, pad: float,
                               t: float, speak_lvl: float) -> None:
        """Невесомые светлячки жизни вокруг аватара при радости, наведении, тапе, настроении или маячке."""
        tap_k = float(getattr(self, "_tap_impulse", 0.0))
        beacon = bool(getattr(self, "_proactive_beacon", False))
        mood = str(getattr(self, "_mood", "calm") or "calm")
        mprof = mood_liveness_profile(mood)
        active = (
            self._hovered
            or self._speaking
            or tap_k > 0.05
            or beacon
            or self._emotion == "happy"
            or mood in ("cheerful", "empathetic")
            or self._state in ("thinking", "listening", "acting")
        )
        if self._sleeping or not active:
            return
        p.save()
        p.setPen(Qt.NoPen)
        warm_val = float(mprof.get("sparkle_warmth", 0.2) or 0.2)
        warm = tap_k > 0.12 or self._emotion == "happy" or warm_val >= 0.65
        if warm:
            base_col = QColor("#fbbf24")
        elif warm_val >= 0.45:
            base_col = QColor("#fcd34d")
        elif mood == "tired":
            base_col = QColor("#94a3b8")
        else:
            base_col = QColor("#38bdf8")
        if beacon and not warm:
            base_col = QColor("#22d3ee")
        if self._state == "thinking":
            base_col = QColor("#818cf8")
        elif self._state == "acting":
            base_col = QColor("#f59e0b")
        count = 6
        for idx in range(count):
            ph = (t * (0.65 + idx * 0.11) + idx * 1.15) % 6.283
            rx = (w * 0.38) * math.cos(ph + idx * 0.4)
            ry = (h * 0.34) * math.sin(ph * 0.8 + idx) - tap_k * h * 0.08
            cx = w * 0.5 + rx
            cy = h * 0.46 + ry
            sz = max(2.2, min(w, h) * (0.022 + speak_lvl * 0.012 + tap_k * 0.015))
            alpha = 0.25 + 0.45 * (0.5 + 0.5 * math.sin(t * 2.8 + idx * 1.7))
            if tap_k > 0.1 or beacon:
                alpha = min(0.92, alpha + max(tap_k * 0.35, 0.22 if beacon else 0.0))
            c = QColor(base_col)
            c.setAlphaF(max(0.08, min(0.90, alpha)))
            p.setBrush(c)
            p.drawRoundedRect(QRectF(cx - sz * 0.5, cy - sz * 0.5, sz, sz), sz * 0.5, sz * 0.5)
        if beacon:
            pulse = 0.5 + 0.5 * math.sin(t * 3.8)
            bx = w - pad - max(10.0, w * 0.08)
            by = pad + max(8.0, h * 0.06)
            ring_sz = max(12.0, min(w, h) * (0.095 + pulse * 0.030))
            rc = QColor("#38bdf8")
            rc.setAlphaF(0.28 + 0.32 * pulse)
            p.setBrush(rc)
            p.drawRoundedRect(QRectF(bx - ring_sz * 0.5, by - ring_sz * 0.5, ring_sz, ring_sz), ring_sz * 0.5, ring_sz * 0.5)
            dot_sz = max(7.0, min(w, h) * 0.06)
            dc = QColor("#a5f3fc")
            dc.setAlphaF(0.95)
            p.setBrush(dc)
            p.drawRoundedRect(QRectF(bx - dot_sz * 0.5, by - dot_sz * 0.5, dot_sz, dot_sz), dot_sz * 0.5, dot_sz * 0.5)
        p.restore()

    def _draw_sleep_zzz(self, p: QPainter, w: int, h: int, pad: float, t: float) -> None:
        if not self._sleeping:
            return
        p.save()
        for idx, (glyph, sz_k, spd) in enumerate((("z", 0.08, 0.9), ("z", 0.10, 1.15), ("Z", 0.125, 1.4))):
            phase = (t * spd + idx * 0.34) % 1.0
            cx = w - pad * 1.4 - idx * (w * 0.065)
            cy = pad + h * 0.18 - phase * (h * 0.11)
            c = QColor("#a5b4fc")
            c.setAlphaF(max(0.0, min(0.88, math.sin(phase * math.pi) * 0.88)))
            p.setPen(c)
            f = p.font()
            f.setPixelSize(max(9, int(w * sz_k)))
            f.setBold(True)
            p.setFont(f)
            p.drawText(QPointF(cx, cy), glyph)
        p.restore()

    def _draw_speech_bars(self, p: QPainter, w: int, h: int, pad: float,
                          t: float, speak_lvl: float) -> None:
        if speak_lvl <= 0.03:
            return
        color = QColor(STATE_COLORS.get(self._state, STATE_COLORS["idle"]))
        mouth_y = h - pad * 0.65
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

    def _draw_minimal_badge(self, now: float, speak_lvl: float) -> None:
        """Живой светящийся медальон состояния с глазами и дыханием (если нет ни WebGL, ни PNG)."""
        p = QPainter(self)
        try:
            if not getattr(self, "_embedded", False):
                p.setCompositionMode(QPainter.CompositionMode_Source)
                p.fillRect(self.rect(), Qt.transparent)
            p.setCompositionMode(QPainter.CompositionMode_SourceOver)
            p.setRenderHint(QPainter.Antialiasing, True)
            w, h = self.width(), self.height()
            dim = min(w, h)
            t = now - self._t0
            mprof = mood_liveness_profile(getattr(self, "_mood", "calm"))
            act_m = getattr(self, "_action_motion", None) or {}
            tap_k = float(getattr(self, "_tap_impulse", 0.0))
            b_spd = 1.9 * float(mprof.get("breath_speed", 1.0) or 1.0)
            b_amp = float(mprof.get("breath_amp", 1.0) or 1.0)
            bob = (
                math.sin(t * b_spd) * dim * 0.015 * b_amp
                - tap_k * dim * 0.025
                + float(act_m.get("bob_k", 0.0) or 0.0) * dim
            )
            gx = self._gaze_x + float(act_m.get("gaze_x", 0.0) or 0.0)
            gy = self._gaze_y + float(act_m.get("gaze_y", 0.0) or 0.0)
            cx = w / 2.0 + gx * dim * 0.025
            cy = h / 2.0 + bob + gy * dim * 0.018
            c_state = QColor("#6366f1" if self._sleeping else STATE_COLORS.get(self._state, STATE_COLORS["idle"]))
            r = dim * (0.28 + 0.018 * math.sin(t * 2.0 * float(mprof.get("breath_speed", 1.0) or 1.0)) + speak_lvl * 0.04 + tap_k * 0.025)

            halo = QColor(c_state)
            halo.setAlphaF(0.20 + (0.18 if self._hovered else 0.0) + speak_lvl * 0.16 + (0.14 if self._proactive_beacon else 0.0))
            p.setPen(Qt.NoPen)
            p.setBrush(halo)
            p.drawEllipse(QPointF(cx, cy), r * 1.24, r * 1.24)

            grad = QRadialGradient(cx, cy - r * 0.18, r * 1.1)
            grad.setColorAt(0.0, QColor("#e0f7ff"))
            grad.setColorAt(0.42, c_state)
            grad.setColorAt(1.0, QColor("#090d16"))
            p.setPen(QPen(c_state, max(1.6, dim * 0.016)))
            p.setBrush(QBrush(grad))
            p.drawEllipse(QPointF(cx, cy), r, r)

            # Живые глазки, следящие за курсором и моргающие
            eff_blink = max(self._blink_factor(now), 0.92) if self._sleeping else max(self._blink_factor(now), float(mprof.get("lid_bias", 0.0) or 0.0))
            eye_sep = r * 0.34
            eye_w = max(3.5, r * 0.17)
            eye_h = max(1.6, r * 0.25 * (1.0 - 0.88 * eff_blink))
            ex_off = gx * r * 0.14
            ey_off = gy * r * 0.10 - r * 0.06
            eye_col = QColor("#fef3c7" if (self._emotion == "happy" or tap_k > 0.2) else "#f8fafc")
            p.setPen(Qt.NoPen)
            p.setBrush(eye_col)
            for sign in (-1.0, 1.0):
                ex = cx + sign * eye_sep + ex_off - eye_w * 0.5
                ey = cy + ey_off - eye_h * 0.5
                p.drawRoundedRect(QRectF(ex, ey, eye_w, eye_h), eye_w * 0.5, eye_h * 0.5)

            self._draw_ambient_sparkles(p, w, h, dim * 0.12, t, speak_lvl)
            self._draw_speech_bars(p, w, h, dim * 0.15, t, speak_lvl)
            self._draw_sleep_zzz(p, w, h, dim * 0.14, t)
        finally:
            if not hasattr(p, "isActive") or p.isActive():
                p.end()


"""Чистые алгоритмы живости аватара (clean-room, Блок 10, без зависимости от Qt).

• compute_audio_beat(samples_i16) -> 0.0..1.0 через C++20 native_core.rms_pcm16le/rms_i16 (или Python fallback)
• PettingTracker — детектор поглаживания курсором по верхней части аватара
• is_edge_docked — проверка прилипания оверлей-аватара к боковому краю экрана (для Edge-Sleep)
"""
from __future__ import annotations

import math
import re
import time
from dataclasses import dataclass

from noah import native_core


_RE_GREETING = re.compile(
    r"^(?:привет(?:ик)?|здравствуй(?:те)?|доброе\s+утро|добрый\s+(?:день|вечер)|"
    r"доброй\s+ночи|салют|хай|hello|hi|hey)\b",
    re.IGNORECASE,
)
_RE_ERROR_TONE = re.compile(
    r"\b(?:ошибк[аиу]|не\s+удалось|не\s+получилось|сбой|невозможно|отказано|провал)\b",
    re.IGNORECASE,
)
_RE_SUCCESS_TONE = re.compile(
    r"\b(?:готово|выполнено|успешно|сделано|сделал[а]?|создал[а]?|наш[ёе]л|нашла|"
    r"рад\s+помочь|пожалуйста|отлично|супер|ура|завершено)\b",
    re.IGNORECASE,
)
_RE_CURIOUS_TONE = re.compile(
    r"(?:\?\s*$|\b(?:уточни(?:те)?|подскажи(?:те)?|какой\s+именно|давай\s+подумаем|хм+)\b)",
    re.IGNORECASE,
)


def classify_reply_reaction(text: str, *, ok: bool = True) -> tuple[str, str, float]:
    """Определить естественную эмоцию и жест аватара по тону ответа: (emotion, action, duration_s)."""
    if not ok:
        return ("alert", "shake", 2.6)
    clean = str(text or "").strip()
    if not clean:
        return ("neutral", "", 0.0)
    head = clean[:140]
    if _RE_GREETING.search(head):
        return ("happy", "wave", 2.2)
    if _RE_ERROR_TONE.search(head) and not _RE_SUCCESS_TONE.search(head):
        return ("alert", "shake", 2.4)
    if len(clean) <= 280 and _RE_CURIOUS_TONE.search(clean) and not clean.startswith(("Готово", "Выполнено", "Отлично")):
        return ("curious", "", 3.0)
    if _RE_SUCCESS_TONE.search(head):
        return ("happy", "nod", 2.0)
    return ("neutral", "", 0.0)


def compute_audio_beat(
    samples_i16: list[int] | tuple[int, ...] | bytes | bytearray | memoryview,
    *,
    noise_floor: float = 0.018,
    gain: float = 3.2,
) -> float:
    """Рассчитать нормализованный бит/энергию (0.0..1.0) для танца аватара."""
    if not samples_i16:
        return 0.0
    if isinstance(samples_i16, (bytes, bytearray, memoryview)):
        # C++ fast path читает PCM16LE прямо из буфера; Python fallback сохраняет
        # ту же семантику, не материализуя промежуточный список сэмплов.
        rms = float(native_core.rms_pcm16le(samples_i16))
    else:
        seq = list(samples_i16)
        if not seq:
            return 0.0
        rms = float(native_core.rms_i16(seq))
    if rms <= noise_floor:
        return 0.0
    norm = (rms - noise_floor) * gain
    return round(max(0.0, min(1.0, norm)), 4)


def is_edge_docked(
    x: int,
    y: int,
    width: int,
    height: int,
    avail_left: int,
    avail_top: int,
    avail_right: int,
    avail_bottom: int,
    *,
    margin_px: int = 18,
) -> bool:
    """Проверить, прижат ли аватар к боковому или нижнему краю экрана (Edge-Sleep)."""
    near_left = (x - avail_left) <= margin_px
    near_right = (avail_right - (x + width)) <= margin_px
    near_bottom = (avail_bottom - (y + height)) <= margin_px
    return bool(near_left or near_right or near_bottom)


@dataclass
class PettingTracker:
    """Распознаёт быстрые мягкие движения курсора по голове/верхней зоне аватара."""

    threshold_px: float = 95.0
    window_sec: float = 1.6
    cooldown_sec: float = 3.0
    head_ratio_y: float = 0.58

    _accum_px: float = 0.0
    _prev_x: float | None = None
    _prev_y: float | None = None
    _window_start: float = 0.0
    _last_trigger: float = 0.0
    _dir_switches: int = 0
    _last_dx: float = 0.0
    pet_count: int = 0

    def reset(self) -> None:
        self._accum_px = 0.0
        self._prev_x = None
        self._prev_y = None
        self._dir_switches = 0
        self._last_dx = 0.0

    def record(
        self,
        local_x: float,
        local_y: float,
        *,
        width: float = 160.0,
        height: float = 160.0,
        now_ts: float | None = None,
    ) -> bool:
        """Зафиксировать движение курсора. Возвращает True при срабатывании поглаживания."""
        ts = float(now_ts if now_ts is not None else time.monotonic())
        if (ts - self._last_trigger) < self.cooldown_sec and self._last_trigger > 0.0:
            self._prev_x, self._prev_y = local_x, local_y
            return False

        # Учитываем только верхнюю часть виджета (зона головы/макушки)
        if local_y > (max(1.0, height) * self.head_ratio_y) or local_x < 0 or local_x > width or local_y < 0:
            self.reset()
            return False

        if self._prev_x is None or self._prev_y is None or (ts - self._window_start) > self.window_sec:
            self._window_start = ts
            self._accum_px = 0.0
            self._dir_switches = 0
            self._last_dx = 0.0
            self._prev_x = local_x
            self._prev_y = local_y
            return False

        dx = local_x - self._prev_x
        dy = local_y - self._prev_y
        step = math.hypot(dx, dy)
        self._prev_x = local_x
        self._prev_y = local_y

        # Игнорируем резкие скачки при влете курсора
        if step < 1.0 or step > max(width, height) * 0.65:
            return False

        if abs(dx) > 2.0:
            if self._last_dx != 0.0 and (dx > 0) != (self._last_dx > 0):
                self._dir_switches += 1
            self._last_dx = dx

        self._accum_px += step
        if self._accum_px >= self.threshold_px and self._dir_switches >= 1:
            self._last_trigger = ts
            self.pet_count += 1
            self.reset()
            return True
        return False


_IDLE_HABITS = ("calm", "shift_left", "attentive", "shift_right", "curious_tilt")


def mood_liveness_profile(mood: str = "calm") -> dict[str, float]:
    """Профиль дыхания, покачивания и тепла свечения под текущее настроение компаньона."""
    m = str(mood or "calm").strip().lower()
    profiles = {
        "cheerful": {"breath_speed": 1.24, "breath_amp": 1.18, "sway_amp": 1.25, "sparkle_warmth": 0.72, "lid_bias": 0.0},
        "focused": {"breath_speed": 0.88, "breath_amp": 0.80, "sway_amp": 0.55, "sparkle_warmth": 0.08, "lid_bias": 0.06},
        "empathetic": {"breath_speed": 0.82, "breath_amp": 0.95, "sway_amp": 0.90, "sparkle_warmth": 0.52, "lid_bias": 0.02},
        "tired": {"breath_speed": 0.68, "breath_amp": 1.12, "sway_amp": 0.65, "sparkle_warmth": 0.15, "lid_bias": 0.14},
    }
    return dict(profiles.get(m, {
        "breath_speed": 1.0,
        "breath_amp": 1.0,
        "sway_amp": 1.0,
        "sparkle_warmth": 0.18,
        "lid_bias": 0.0,
    }))


def compute_action_motion(
    action_name: str,
    progress: float,
    elapsed_s: float = 0.0,
) -> dict[str, float]:
    """Рассчитать живое 2D-движение для жеста (wave, bow, dance, celebrate, think, stretch, look_around)."""
    act = str(action_name or "").strip().lower()
    p = max(0.0, min(1.0, float(progress)))
    if not act or p <= 0.0 or p >= 1.0:
        return {"bob_k": 0.0, "tilt_deg": 0.0, "scale_x": 1.0, "scale_y": 1.0, "gaze_x": 0.0, "gaze_y": 0.0}
    env = math.sin(p * math.pi)
    t = max(0.0, float(elapsed_s))
    if act == "wave":
        osc = math.sin(p * math.pi * 5.0)
        return {"bob_k": -0.016 * env, "tilt_deg": (4.5 + 3.8 * osc) * env, "scale_x": 1.0 + 0.02 * env, "scale_y": 1.0 + 0.02 * env, "gaze_x": 0.18 * osc * env, "gaze_y": -0.08 * env}
    if act == "celebrate":
        bounce = abs(math.sin(p * math.pi * 3.0))
        return {"bob_k": -0.036 * bounce * env, "tilt_deg": math.sin(p * math.pi * 4.0) * 6.5 * env, "scale_x": 1.0 + 0.045 * bounce * env, "scale_y": 1.0 + 0.045 * bounce * env, "gaze_x": 0.0, "gaze_y": -0.15 * env}
    if act == "dance":
        beat = math.sin(p * math.pi * 4.0)
        return {"bob_k": -0.028 * abs(beat) * env, "tilt_deg": 7.5 * beat * env, "scale_x": 1.0 + 0.03 * abs(beat), "scale_y": 1.0 - 0.015 * abs(beat), "gaze_x": 0.25 * beat * env, "gaze_y": 0.0}
    if act == "bow":
        return {"bob_k": 0.028 * env, "tilt_deg": 5.5 * env, "scale_x": 1.0 + 0.015 * env, "scale_y": 1.0 - 0.045 * env, "gaze_x": 0.0, "gaze_y": 0.28 * env}
    if act == "think":
        return {"bob_k": -0.008 * env, "tilt_deg": -6.8 * env + math.sin(t * 1.4) * 1.1 * env, "scale_x": 1.0, "scale_y": 1.0, "gaze_x": -0.45 * env, "gaze_y": -0.32 * env}
    if act == "stretch":
        return {"bob_k": -0.024 * env, "tilt_deg": math.sin(p * math.pi * 2.0) * 3.0 * env, "scale_x": 0.97 + 0.03 * (1.0 - env), "scale_y": 1.0 + 0.065 * env, "gaze_x": 0.0, "gaze_y": -0.18 * env}
    if act == "look_around":
        sweep = math.sin(p * math.pi * 2.0)
        return {"bob_k": 0.0, "tilt_deg": 3.2 * sweep * env, "scale_x": 1.0, "scale_y": 1.0, "gaze_x": 0.58 * sweep * env, "gaze_y": -0.06 * env}
    return {"bob_k": -0.01 * env, "tilt_deg": 2.5 * env, "scale_x": 1.0, "scale_y": 1.0, "gaze_x": 0.0, "gaze_y": 0.0}


def idle_micro_habit(elapsed_s: float, state: str = "idle", mood: str = "calm") -> str:
    """Выбрать естественную микро-привычку аватара для текущего момента времени и настроения."""
    st = str(state or "idle").strip().lower()
    m = str(mood or "calm").strip().lower()
    if st == "thinking":
        return "focus"
    if st in ("listening", "waiting_confirm"):
        return "attentive"
    if st != "idle":
        return "calm"
    if m == "focused":
        return "attentive" if int(max(0.0, float(elapsed_s)) // 12.0) % 2 == 0 else "focus"
    if m == "empathetic":
        seq = ("attentive", "curious_tilt", "calm", "attentive")
        return seq[int(max(0.0, float(elapsed_s)) // 11.0) % len(seq)]
    if m == "tired":
        seq = ("calm", "shift_left", "calm", "shift_right")
        return seq[int(max(0.0, float(elapsed_s)) // 13.0) % len(seq)]
    if m == "cheerful":
        seq = ("attentive", "shift_right", "curious_tilt", "shift_left")
        return seq[int(max(0.0, float(elapsed_s)) // 7.5) % len(seq)]
    slot = int(max(0.0, float(elapsed_s)) // 9.5) % len(_IDLE_HABITS)
    return _IDLE_HABITS[slot]


def compute_proactive_beacon(
    elapsed_s: float,
    idle_for_s: float,
    *,
    mood: str = "calm",
    has_proactive_hint: bool = False,
    initiative_enabled: bool = True,
) -> dict[str, object]:
    """Рассчитать проактивную инициативу и световой маячок аватара в простое."""
    t = max(0.0, float(elapsed_s))
    idle = max(0.0, float(idle_for_s))
    m = str(mood or "calm").strip().lower()
    if has_proactive_hint:
        pulse = 0.55 + 0.45 * (0.5 + 0.5 * math.sin(t * 3.4))
        if m in ("empathetic", "tired"):
            cue_act = "nod" if int(t // 14) % 2 == 0 else "wave"
        else:
            cue_act = "wave" if int(t // 18) % 2 == 0 else "nod"
        return {
            "beacon_active": True,
            "cue_action": cue_act,
            "pulse": round(pulse, 3),
            "mood": m,
        }
    if initiative_enabled and idle >= 45.0:
        cycle = int(t) % 36
        if cycle == 0:
            cue = "nod" if m == "empathetic" else "look"
        elif cycle == 18 and m == "cheerful":
            cue = "wave"
        else:
            cue = ""
        pulse = 0.25 + 0.15 * (0.5 + 0.5 * math.sin(t * 2.0))
        return {
            "beacon_active": False,
            "cue_action": cue,
            "pulse": round(pulse, 3),
            "mood": m,
        }
    return {
        "beacon_active": False,
        "cue_action": "",
        "pulse": 0.0,
        "mood": m,
    }


def compute_tap_reaction(
    state: str = "idle",
    emotion: str = "neutral",
    tap_count: int = 1,
) -> tuple[str, str, float]:
    """Определить живую реакцию на короткий клик по аватару: (emotion, action, duration_s)."""
    st = str(state or "idle").strip().lower()
    if st == "thinking":
        return ("curious", "nod", 2.0)
    if st == "error":
        return ("alert", "nod", 2.0)
    n = max(1, int(tap_count))
    if n % 4 == 0:
        return ("happy", "celebrate", 2.1)
    if n % 3 == 0:
        return ("happy", "wave", 2.2)
    return ("happy", "nod", 2.0)


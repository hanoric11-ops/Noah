"""Native Core overlay/game-layer coordinate helpers."""
from __future__ import annotations

import ctypes

from .registry import _NAT

def smooth_pos(
    cur_x: float,
    cur_y: float,
    target_x: float,
    target_y: float,
    alpha: float = 0.25,
) -> tuple[float, float]:
    a = max(0.0, min(1.0, float(alpha)))
    if _NAT.game is not None:
        ox = ctypes.c_double()
        oy = ctypes.c_double()
        _NAT.game.noah_game_smooth_pos(
            float(cur_x), float(cur_y),
            float(target_x), float(target_y),
            a, ctypes.byref(ox), ctypes.byref(oy),
        )
        return float(ox.value), float(oy.value)
    return cur_x + (target_x - cur_x) * a, cur_y + (target_y - cur_y) * a

def clamp_frame(
    x: int,
    y: int,
    w: int,
    h: int,
    scr_w: int,
    scr_h: int,
) -> tuple[int, int]:
    if _NAT.game is not None:
        ox = ctypes.c_int32()
        oy = ctypes.c_int32()
        _NAT.game.noah_game_clamp_frame(
            int(x), int(y), int(w), int(h), int(scr_w), int(scr_h),
            ctypes.byref(ox), ctypes.byref(oy),
        )
        return int(ox.value), int(oy.value)
    mx = max(0, int(scr_w) - int(w))
    my = max(0, int(scr_h) - int(h))
    return max(0, min(mx, int(x))), max(0, min(my, int(y)))

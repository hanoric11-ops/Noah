"""Bounded input for an explicitly authorized, direct screen session."""
from __future__ import annotations

import json
import math
import time

VIDEO_WIDTH, VIDEO_HEIGHT = 960, 540
_SHORTCUTS = {"copy": "c", "paste": "v", "cut": "x", "undo": "z", "select_all": "a"}
_SPECIAL_KEYS = frozenset({"enter", "backspace", "tab", "esc", "delete", "up", "down", "left", "right", "home", "end"})


class ScreenInput:
    def __init__(self, mouse, keyboard, buttons, keys):
        self.mouse, self.keyboard, self.buttons, self.keys = mouse, keyboard, buttons, keys
        self.held = None
        self.hold_deadline = 0.0
        self.last_move = -math.inf
        self.rate_start = time.monotonic()
        self.rate_count = 0

    @classmethod
    def create(cls):
        from pynput import keyboard, mouse
        return cls(mouse.Controller(), keyboard.Controller(), mouse.Button, keyboard.Key)

    def release(self):
        if self.held is not None:
            button, self.held = self.held, None
            self.mouse.release(button)

    def expire_hold(self):
        if self.held is not None and time.monotonic() >= self.hold_deadline:
            self.release()

    def handle(self, raw, monitor, *, allowed):
        if not allowed() or not isinstance(raw, str) or len(raw) > 2048:
            return
        now = time.monotonic()
        if now - self.rate_start >= 1:
            self.rate_start, self.rate_count = now, 0
        self.rate_count += 1
        try:
            event = json.loads(raw)
        except (ValueError, RecursionError):
            return
        if not isinstance(event, dict):
            return
        kind = event.get("kind")
        if kind == "up":
            self.release()
            return
        if self.rate_count > 100:
            return
        if kind == "keep_drag" and self.held is not None:
            self.hold_deadline = now + 2
        elif kind == "scroll":
            steps = event.get("steps")
            if monitor and type(steps) is int and 0 < abs(steps) <= 4:
                self.mouse.scroll(0, steps)
        elif kind in ("move", "down", "right_click"):
            if not monitor or (kind == "move" and now - self.last_move < 1 / 40):
                return
            x, y = event.get("x"), event.get("y")
            if any(type(v) not in (int, float) or not 0 <= v < 1 for v in (x, y)):
                return
            width, height = monitor["width"], monitor["height"]
            scale = min(VIDEO_WIDTH / width, VIDEO_HEIGHT / height)
            picture_width, picture_height = round(width * scale), round(height * scale)
            offset_x, offset_y = (VIDEO_WIDTH - picture_width) // 2, (VIDEO_HEIGHT - picture_height) // 2
            px, py = float(x) * VIDEO_WIDTH - offset_x, float(y) * VIDEO_HEIGHT - offset_y
            if not (0 <= px < picture_width and 0 <= py < picture_height):
                return
            self.mouse.position = (monitor["left"] + min(width - 1, int(px * width / picture_width)),
                                   monitor["top"] + min(height - 1, int(py * height / picture_height)))
            self.last_move = now
            if kind == "down" and self.held is None:
                self.held = self.buttons.left
                self.hold_deadline = now + 2
                self.mouse.press(self.held)
            elif kind == "right_click" and self.held is None:
                self.mouse.click(self.buttons.right)
        elif kind == "key":
            key = event.get("key")
            if isinstance(key, str) and key in _SPECIAL_KEYS:
                value = getattr(self.keys, key)
                self.keyboard.press(value)
                self.keyboard.release(value)
        elif kind == "shortcut":
            import sys
            name = event.get("name")
            if not isinstance(name, str) or name not in _SHORTCUTS:
                return
            modifier = self.keys.cmd if sys.platform == "darwin" else self.keys.ctrl
            key = _SHORTCUTS[name]
            self.keyboard.press(modifier)
            try:
                self.keyboard.press(key)
                self.keyboard.release(key)
            finally:
                self.keyboard.release(modifier)
        elif kind == "text":
            value = event.get("text")
            if isinstance(value, str) and 0 < len(value) <= 32 and value.isprintable():
                self.keyboard.type(value)

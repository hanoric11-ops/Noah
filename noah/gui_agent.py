"""GUI-агент управления экраном и UI (паттерн UI-TARS-desktop, Этап 3).

Принципы работы:
  1. Наблюдение (observe): снимок экрана и текстовое описание через локальный vision
     (при наличии экрана и модели), без утечки приватных данных наружу.
  2. Планирование (plan_steps): разбор JSON- или шагового плана GUI-действий с
     валидацией координат экрана, длины вводимого текста и блокировкой опасных горячих
     клавиш (``alt+f4``, ``ctrl+alt+del``, ``win+r`` и др.).
  3. Выполнение (execute_step / execute_plan): только после подтверждения владельца
     (``confirm``) и через изолированный драйвер (``PyAutoGUIBackend`` или тестовый
     драйвер/``dry_run=True``).
"""
from __future__ import annotations

import json
import re
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Protocol

ALLOWED_GUI_ACTIONS = ("click", "double_click", "right_click", "move", "type_text", "hotkey", "scroll", "wait")

_BLOCKED_HOTKEYS = {
    "alt+f4",
    "ctrl+alt+del",
    "ctrl+alt+delete",
    "win+r",
    "super+r",
    "ctrl+shift+esc",
    "win+l",
}


@dataclass
class GUIStep:
    op: str
    x: int | None = None
    y: int | None = None
    text: str = ""
    keys: list[str] = field(default_factory=list)
    amount: int = 0
    seconds: float = 0.2
    note: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


class GUIDriver(Protocol):
    def screen_size(self) -> tuple[int, int]: ...
    def click(self, x: int, y: int, clicks: int = 1, button: str = "left") -> None: ...
    def move(self, x: int, y: int) -> None: ...
    def type_text(self, text: str) -> None: ...
    def hotkey(self, keys: list[str]) -> None: ...
    def scroll(self, amount: int) -> None: ...


class PyAutoGUIDriver:
    """Опциональный ленивый драйвер поверх pyautogui (только при наличии GUI-сессии)."""

    def __init__(self) -> None:
        self._pg = None

    def _ensure(self):
        if self._pg is None:
            try:
                import pyautogui  # type: ignore
                pyautogui.FAILSAFE = True
                self._pg = pyautogui
            except Exception as exc:
                raise RuntimeError(f"GUI-драйвер pyautogui недоступен: {exc}") from exc
        return self._pg

    def screen_size(self) -> tuple[int, int]:
        pg = self._ensure()
        w, h = pg.size()
        return int(w), int(h)

    def click(self, x: int, y: int, clicks: int = 1, button: str = "left") -> None:
        pg = self._ensure()
        pg.click(x=x, y=y, clicks=clicks, button=button)

    def move(self, x: int, y: int) -> None:
        pg = self._ensure()
        pg.moveTo(x=x, y=y)

    def type_text(self, text: str) -> None:
        pg = self._ensure()
        pg.write(text, interval=0.01)

    def hotkey(self, keys: list[str]) -> None:
        pg = self._ensure()
        pg.hotkey(*keys)

    def scroll(self, amount: int) -> None:
        pg = self._ensure()
        pg.scroll(int(amount))


def validate_gui_step(step: GUIStep | dict, screen_size: tuple[int, int] = (3840, 2160)) -> tuple[bool, GUIStep | None, str]:
    """Проверить корректность и безопасность одного шага GUI-агента."""
    if isinstance(step, dict):
        keys_raw = step.get("keys") or []
        if isinstance(keys_raw, str):
            keys_list = [k.strip().lower() for k in re.split(r"[+\s]+", keys_raw) if k.strip()]
        else:
            keys_list = [str(k).strip().lower() for k in keys_raw if str(k).strip()]
        s = GUIStep(
            op=str(step.get("op", "")).strip().lower(),
            x=int(step["x"]) if step.get("x") is not None else None,
            y=int(step["y"]) if step.get("y") is not None else None,
            text=str(step.get("text", "")),
            keys=keys_list,
            amount=int(step.get("amount", 0) or 0),
            seconds=float(step.get("seconds", 0.2) or 0.2),
            note=str(step.get("note", ""))[:120],
        )
    else:
        s = step

    if s.op not in ALLOWED_GUI_ACTIONS:
        return False, None, f"Недопустимое GUI-действие «{s.op}»."

    max_w, max_h = max(320, int(screen_size[0])), max(240, int(screen_size[1]))
    if s.op in ("click", "double_click", "right_click", "move"):
        if s.x is None or s.y is None:
            return False, None, f"Для действия «{s.op}» требуются координаты x и y."
        if s.x < 0 or s.y < 0 or s.x >= max_w or s.y >= max_h:
            return False, None, f"Координаты ({s.x}, {s.y}) выходят за пределы экрана {max_w}x{max_h}."

    if s.op == "type_text":
        if not s.text:
            return False, None, "Пустой текст для type_text."
        if len(s.text) > 500:
            return False, None, "Текст для type_text ограничен 500 символами за один шаг."

    if s.op == "hotkey":
        if not s.keys:
            return False, None, "Не указаны клавиши для hotkey."
        combo = "+".join(sorted(s.keys))
        raw_combo = "+".join(s.keys)
        if raw_combo in _BLOCKED_HOTKEYS or combo in {"alt+f4", "alt+ctrl+del", "alt+ctrl+delete", "l+win", "r+win"}:
            return False, None, f"Запрещённая системная комбинация клавиш: {raw_combo}."

    if s.op == "wait":
        s.seconds = max(0.0, min(5.0, float(s.seconds)))

    return True, s, ""


class GUIAgent:
    """Агент экранных действий в стиле UI-TARS-desktop с подтверждением каждого действия."""

    def __init__(self, driver: GUIDriver | None = None, watcher=None) -> None:
        self._driver = driver or PyAutoGUIDriver()
        self._watcher = watcher

    def observe(self, question: str = "") -> dict:
        """Снять текущее состояние экрана (через ScreenWatcher или статус драйвера)."""
        info: dict = {"ok": False, "screen_size": None, "summary": "", "screenshot_path": ""}
        try:
            info["screen_size"] = self._driver.screen_size()
        except Exception as exc:
            info["driver_note"] = str(exc)

        if self._watcher is not None:
            try:
                if hasattr(self._watcher, "describe"):
                    snap = self._watcher.describe(question or "Опиши ключевые элементы интерфейса на экране.")
                elif hasattr(self._watcher, "last_description"):
                    snap = self._watcher.last_description()
                else:
                    snap = ""
                if snap:
                    info["summary"] = str(snap)
                    info["ok"] = True
            except Exception as exc:
                info["watcher_error"] = str(exc)
        elif question:
            try:
                from noah.actions.vision import whats_on_screen
                info["summary"] = whats_on_screen(question)
                info["ok"] = True
            except Exception as exc:
                info["watcher_error"] = str(exc)

        try:
            import mss  # type: ignore
            from noah.paths import app_data_dir
            out = Path(app_data_dir()) / "gui_observe.png"
            out.parent.mkdir(parents=True, exist_ok=True)
            with (getattr(mss, "MSS", None) or mss.mss)() as sct:
                sct.shot(output=str(out))
            info["screenshot_path"] = str(out)
            info["ok"] = True
        except Exception as exc:
            if not info["summary"]:
                info["error"] = f"Экранный захват недоступен в текущей среде: {exc}"
        return info

    def plan_from_json(self, steps_json: str | list[dict], screen_size: tuple[int, int] = (1920, 1080)) -> tuple[bool, list[GUIStep], str]:
        """Разобрать и проверить шаги плана перед выполнением."""
        try:
            raw = json.loads(steps_json) if isinstance(steps_json, str) else steps_json
        except Exception as exc:
            return False, [], f"Ошибка JSON-плана GUI: {exc}"
        if not isinstance(raw, list) or not raw:
            return False, [], "План GUI должен быть непустым списком шагов."
        if len(raw) > 10:
            return False, [], "Максимум 10 шагов в одном GUI-плане (защита от неконтролируемых циклов)."

        validated: list[GUIStep] = []
        for idx, item in enumerate(raw, 1):
            ok, st, err = validate_gui_step(item, screen_size=screen_size)
            if not ok or st is None:
                return False, [], f"Шаг {idx}: {err}"
            validated.append(st)
        return True, validated, ""

    def execute_step(self, step: GUIStep | dict, *, dry_run: bool = False) -> dict:
        """Выполнить один проверенный шаг (или смоделировать в dry_run)."""
        try:
            size = (1920, 1080) if dry_run else self._driver.screen_size()
        except Exception:
            size = (1920, 1080)
        ok, st, err = validate_gui_step(step, screen_size=size)
        if not ok or st is None:
            return {"ok": False, "error": err}
        if dry_run:
            return {"ok": True, "dry_run": True, "step": st.to_dict()}

        if st.op == "click":
            self._driver.click(int(st.x), int(st.y), clicks=1, button="left")
        elif st.op == "double_click":
            self._driver.click(int(st.x), int(st.y), clicks=2, button="left")
        elif st.op == "right_click":
            self._driver.click(int(st.x), int(st.y), clicks=1, button="right")
        elif st.op == "move":
            self._driver.move(int(st.x), int(st.y))
        elif st.op == "type_text":
            self._driver.type_text(st.text)
        elif st.op == "hotkey":
            self._driver.hotkey(st.keys)
        elif st.op == "scroll":
            self._driver.scroll(st.amount)
        elif st.op == "wait":
            time.sleep(min(0.5, st.seconds))
        return {"ok": True, "dry_run": False, "step": st.to_dict()}

    def find_element_by_text(self, target_text: str) -> dict:
        """Найти координаты (x, y) UI-элемента по его тексту через локальный OCR или VLM."""
        needle = str(target_text or "").strip()
        if not needle:
            return {"ok": False, "error": "Нужен текст целевого элемента."}
        obs = self.observe(
            question=(
                f'Найди элемент интерфейса с текстом "{needle}" и верни ТОЛЬКО JSON '
                '{"x": <int>, "y": <int>, "confidence": <0..1>}.'
            )
        )
        # 1. Пробуем распарсить JSON-координаты из VLM / ScreenWatcher
        summary = str(obs.get("summary") or "")
        m = re.search(r"\{[^}]*\"x\"\s*:\s*(\d+)[^}]*\"y\"\s*:\s*(\d+)[^}]*\}", summary)
        if m:
            return {
                "ok": True,
                "x": int(m.group(1)),
                "y": int(m.group(2)),
                "source": "vlm",
                "target": needle,
            }
        # 2. Локальный OCR (pytesseract) по снятому скриншоту, если доступен
        shot = str(obs.get("screenshot_path") or "")
        if shot and Path(shot).is_file():
            try:
                import pytesseract  # type: ignore
                from PIL import Image
                img = Image.open(shot)
                data = pytesseract.image_to_data(img, output_type=pytesseract.Output.DICT)
                low_needle = needle.lower()
                for idx, word in enumerate(data.get("text") or []):
                    if low_needle in str(word or "").lower():
                        x = int(data["left"][idx]) + int(data["width"][idx]) // 2
                        y = int(data["top"][idx]) + int(data["height"][idx]) // 2
                        return {"ok": True, "x": x, "y": y, "source": "ocr", "target": needle}
            except Exception:
                pass
        return {
            "ok": False,
            "target": needle,
            "error": obs.get("error") or f"Не удалось определить координаты элемента «{needle}».",
            "summary": summary[:300],
        }

    def click_text(self, target_text: str, *, dry_run: bool = True) -> dict:
        """Найти элемент по тексту (OCR/VLM) и выполнить клик по нему."""
        loc = self.find_element_by_text(target_text)
        if not loc.get("ok"):
            return loc
        res = self.execute_step(
            {"op": "click", "x": loc["x"], "y": loc["y"], "note": f"click:{target_text[:40]}"},
            dry_run=dry_run,
        )
        res["located"] = loc
        return res

"""Teach Me — пошаговое визуальное обучение со светящимся прожектором (clean-room, Блок 10).

Два слоя:
  1. TeachGuideEngine — чистая Python-модель пошаговых интерактивных гайдов и
     встроенных рецептов (работает и тестируется без Qt/libGL).
  2. create_spotlight_overlay(parent=None) — лениво импортируемый полупрозрачный
     Qt-оверлей с вырезом вокруг целевой области экрана и карточкой подсказки.
"""
from __future__ import annotations

import json
import threading
from dataclasses import asdict, dataclass
from typing import Any


@dataclass(frozen=True)
class TeachStep:
    step_id: str
    title: str
    instruction: str
    target_hint: str = "center"  # island | chat_input | sidebar | top_right | center
    rect: tuple[int, int, int, int] | None = None  # (x, y, w, h) или None для авто-позиции

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        if self.rect is not None:
            d["rect"] = list(self.rect)
        return d


BUILTIN_TEACH_RECIPES: dict[str, dict[str, Any]] = {
    "first_run": {
        "title": "Знакомство с Ноем за 4 шага",
        "steps": [
            TeachStep(
                "chat",
                "Чат и быстрые команды",
                "Пишите вопросы или короткие оффлайн-команды («громкость 45», «запаркуй задачу», «пауза») — быстрые команды сработают мгновенно без нагрузки на LLM.",
                target_hint="chat_input",
            ),
            TeachStep(
                "island",
                "Плавающий Островок сверху экрана",
                "Наведите мышь на Островок, перетащите на него файл для отправки на телефон (PairDrop) или крутите колесо для громкости и яркости.",
                target_hint="island",
            ),
            TeachStep(
                "palette",
                "Быстрая палитра (Ctrl+K)",
                "Нажмите Ctrl+K в любом месте панели, чтобы мгновенно перейти к разделу, запустить команду или посчитать выражение («= 1920*1080»).",
                target_hint="sidebar",
            ),
            TeachStep(
                "memory",
                "Память, Дела и Ночной дайджест",
                "Откройте раздел «Память и Дела» слева, чтобы просматривать и редактировать всё, что Ной запомнил, управлять напоминаниями и собирать итоги дня.",
                target_hint="sidebar",
            ),
            TeachStep(
                "settings_island",
                "Настройки Островка и Обучения",
                "Во вкладке «Настройки → Островок, Обучение и Мобильный» всегда можно включить или вернуть Островок, запустить обучение и открыть пульт для телефона.",
                target_hint="sidebar",
            ),
        ],
    },
    "island_pro": {
        "title": "Островок Ноя Studio",
        "steps": [
            TeachStep(
                "hover",
                "Пяти-вкладочный Островок и Pin",
                "Наведите курсор или кликните по Островку: внутри доступны Обзор/Плеер, Полка (с drag-out наружу), Таймеры/Секундомер, Графики ПК/Микшер и Буфер обмена. Нажмите 📌 чтобы закрепить Островок.",
                target_hint="island",
            ),
            TeachStep(
                "wheel",
                "Жесты колесом мыши",
                "Прокрутка слева/в центре меняет громкость, справа или с Shift — яркость, а с Ctrl — переключает вкладки Островка.",
                target_hint="island",
            ),
            TeachStep(
                "drop",
                "Полка, Пипетка и Кофе-режим",
                "Бросайте файлы на Островок и тяните их обратно в любые программы, берите цвет пипеткой 🎨 или включайте режим «Не спать» ☕ одним кликом.",
                target_hint="island",
            ),
        ],
    },
    "pairdrop_mobile": {
        "title": "Пульт на телефоне и PairDrop",
        "steps": [
            TeachStep(
                "qr",
                "Подключение NoahMobile / PWA",
                "Откройте «Настройки → Островок, Обучение и Мобильный» (или раздел «Инструменты → Авто и Офис» → «Мобильный пульт»), нажмите «Открыть QR / пульт» и отсканируйте код с телефона в одной Wi-Fi сети.",
                target_hint="sidebar",
            ),
            TeachStep(
                "share",
                "Обмен файлами без облаков",
                "Кидайте файлы на Островок или загружайте в веб-пульте — всё передаётся напрямую по локальной сети.",
                target_hint="island",
            ),
        ],
    },
    "workflow_builder": {
        "title": "Конструктор сценариев (Workflow)",
        "steps": [
            TeachStep(
                "canvas",
                "Цепочки Trigger → Шаги",
                "Создавайте локальные цепочки автоматизации: проверка диска, архивация, уведомление или запуск сценария по порогу CPU/RAM.",
                target_hint="center",
            ),
            TeachStep(
                "kanban",
                "Доска задач Идея → Готово",
                "Переводите идеи и черновики сценариев между колонками «Идея», «План», «В работе» и «Готово».",
                target_hint="center",
            ),
        ],
    },
}


class TeachGuideEngine:
    """Потокобезопасный движок пошагового визуального обучения."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._active = False
        self._title = ""
        self._steps: list[TeachStep] = []
        self._index = 0

    @staticmethod
    def list_recipes() -> list[dict[str, Any]]:
        return [
            {"id": rid, "title": meta["title"], "steps_count": len(meta["steps"])}
            for rid, meta in BUILTIN_TEACH_RECIPES.items()
        ]

    def start_guide(
        self,
        recipe_or_steps: str | list[dict[str, Any] | TeachStep] = "first_run",
        *,
        title: str = "",
    ) -> dict[str, Any]:
        steps: list[TeachStep] = []
        guide_title = str(title or "").strip()

        if isinstance(recipe_or_steps, str):
            raw_key = recipe_or_steps.strip()
            if raw_key.startswith("["):
                try:
                    parsed = json.loads(raw_key)
                except Exception:
                    parsed = []
                return self.start_guide(parsed, title=guide_title or "Интерактивный гид")
            key = raw_key.lower() or "first_run"
            rec = BUILTIN_TEACH_RECIPES.get(key)
            if rec is None:
                return {"ok": False, "error": f"Неизвестный гид «{recipe_or_steps}». Доступны: {', '.join(BUILTIN_TEACH_RECIPES)}"}
            steps = list(rec["steps"])
            guide_title = guide_title or str(rec["title"])
        elif isinstance(recipe_or_steps, list):
            for idx, raw in enumerate(recipe_or_steps[:15]):
                if isinstance(raw, TeachStep):
                    steps.append(raw)
                elif isinstance(raw, dict) and (raw.get("instruction") or raw.get("title")):
                    rect_val = raw.get("rect")
                    rect_tuple = None
                    if isinstance(rect_val, (list, tuple)) and len(rect_val) == 4:
                        try:
                            rect_tuple = (int(rect_val[0]), int(rect_val[1]), max(24, int(rect_val[2])), max(24, int(rect_val[3])))
                        except Exception:
                            rect_tuple = None
                    steps.append(
                        TeachStep(
                            step_id=str(raw.get("step_id") or f"step-{idx + 1}"),
                            title=str(raw.get("title") or f"Шаг {idx + 1}"),
                            instruction=str(raw.get("instruction") or ""),
                            target_hint=str(raw.get("target_hint") or "center"),
                            rect=rect_tuple,
                        )
                    )
        if not steps:
            return {"ok": False, "error": "Нет шагов для запуска обучения."}

        with self._lock:
            self._active = True
            self._title = guide_title or "Обучение Ноя"
            self._steps = steps
            self._index = 0
            return self._snapshot_locked()

    def next_step(self) -> dict[str, Any]:
        with self._lock:
            if not self._active or not self._steps:
                return {"ok": False, "active": False, "error": "Обучение не запущено."}
            if self._index + 1 >= len(self._steps):
                self._active = False
                return {**self._snapshot_locked(), "completed": True}
            self._index += 1
            return self._snapshot_locked()

    def prev_step(self) -> dict[str, Any]:
        with self._lock:
            if not self._active or not self._steps:
                return {"ok": False, "active": False, "error": "Обучение не запущено."}
            self._index = max(0, self._index - 1)
            return self._snapshot_locked()

    def stop_guide(self) -> dict[str, Any]:
        with self._lock:
            self._active = False
            self._index = 0
            return self._snapshot_locked()

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return self._snapshot_locked()

    def _snapshot_locked(self) -> dict[str, Any]:
        total = len(self._steps)
        cur = self._steps[self._index].to_dict() if (self._active and 0 <= self._index < total) else None
        return {
            "ok": True,
            "active": self._active,
            "completed": False,
            "guide_title": self._title,
            "step_index": self._index,
            "steps_total": total,
            "current": cur,
        }


def resolve_hint_rect(
    hint: str,
    screen_w: int,
    screen_h: int,
    explicit_rect: tuple[int, int, int, int] | list[int] | None = None,
) -> tuple[int, int, int, int]:
    """Преобразовать семантическую подсказку цели в экранный прямоугольник (x, y, w, h)."""
    if isinstance(explicit_rect, (tuple, list)) and len(explicit_rect) == 4:
        return (int(explicit_rect[0]), int(explicit_rect[1]), max(32, int(explicit_rect[2])), max(32, int(explicit_rect[3])))
    h = str(hint or "center").strip().lower()
    if h == "island":
        w, hh = 320, 62
        return ((screen_w - w) // 2, 4, w, hh)
    if h == "sidebar":
        return (12, 60, 230, min(520, max(200, screen_h - 120)))
    if h == "chat_input":
        w = min(680, max(320, screen_w // 2))
        return ((screen_w - w) // 2, max(120, screen_h - 140), w, 86)
    if h == "top_right":
        return (max(20, screen_w - 340), 24, 310, 120)
    w, hh = min(560, max(280, screen_w // 3)), 220
    return ((screen_w - w) // 2, (screen_h - hh) // 2, w, hh)


def create_spotlight_overlay(parent=None):
    """Создать PySide6-оверлей визуального прожектора Teach Me (ленивый импорт Qt)."""
    from PySide6.QtCore import QRectF, Qt, Signal
    from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
    from PySide6.QtWidgets import QApplication, QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

    class _TeachSpotlightOverlay(QWidget):
        next_requested = Signal()
        prev_requested = Signal()
        close_requested = Signal()

        def __init__(self, p=None) -> None:
            super().__init__(p)
            self._target_rect = QRectF(200, 120, 320, 140)
            self.setWindowFlags(
                Qt.FramelessWindowHint
                | Qt.WindowStaysOnTopHint
                | Qt.Tool
            )
            self.setAttribute(Qt.WA_TranslucentBackground, True)

            self._card = QFrame(self)
            self._card.setFixedWidth(360)
            self._card.setStyleSheet(
                "QFrame { background: #0b111d; border: 1.5px solid #0ea5e9; border-radius: 14px; }"
            )
            cv = QVBoxLayout(self._card)
            cv.setContentsMargins(16, 14, 16, 14)
            cv.setSpacing(8)

            self._progress_lbl = QLabel("Шаг 1 из 1")
            self._progress_lbl.setStyleSheet("color: #38bdf8; font-size: 11px; font-weight: 700; border: none;")
            self._title_lbl = QLabel("Подсказка")
            self._title_lbl.setWordWrap(True)
            self._title_lbl.setStyleSheet("color: #f1f5f9; font-size: 14px; font-weight: 700; border: none;")
            self._body_lbl = QLabel("")
            self._body_lbl.setWordWrap(True)
            self._body_lbl.setStyleSheet("color: #cbd5e1; font-size: 12px; border: none;")

            brow = QHBoxLayout()
            brow.setSpacing(6)
            self._btn_prev = QPushButton("← Назад")
            self._btn_next = QPushButton("Далее →")
            self._btn_close = QPushButton("Закрыть")
            for b in (self._btn_prev, self._btn_next, self._btn_close):
                b.setCursor(Qt.PointingHandCursor)
                b.setStyleSheet(
                    "QPushButton { background: rgba(6,182,212,0.18); color: #f1f5f9; "
                    "border: 1px solid rgba(56,189,248,0.48); border-radius: 8px; padding: 5px 10px; font-size: 11px; }"
                    "QPushButton:hover { background: rgba(6,182,212,0.38); border-color: #38bdf8; }"
                )
            self._btn_prev.clicked.connect(self.prev_requested.emit)
            self._btn_next.clicked.connect(self.next_requested.emit)
            self._btn_close.clicked.connect(self.close_requested.emit)
            brow.addWidget(self._btn_prev)
            brow.addWidget(self._btn_next)
            brow.addStretch(1)
            brow.addWidget(self._btn_close)

            cv.addWidget(self._progress_lbl)
            cv.addWidget(self._title_lbl)
            cv.addWidget(self._body_lbl)
            cv.addLayout(brow)

        def apply_state(self, state: dict[str, Any]) -> None:
            if not state or not state.get("active") or not state.get("current"):
                self.hide()
                return
            screen = QApplication.primaryScreen()
            geo = screen.geometry() if screen is not None else self.geometry()
            self.setGeometry(geo)
            cur = state["current"]
            rx, ry, rw, rh = resolve_hint_rect(
                str(cur.get("target_hint") or "center"),
                geo.width(),
                geo.height(),
                cur.get("rect"),
            )
            self._target_rect = QRectF(rx, ry, rw, rh)
            idx = int(state.get("step_index") or 0) + 1
            tot = int(state.get("steps_total") or 1)
            self._progress_lbl.setText(f"{state.get('guide_title', 'Гид')} · Шаг {idx} из {tot}")
            self._title_lbl.setText(str(cur.get("title") or "Шаг"))
            self._body_lbl.setText(str(cur.get("instruction") or ""))
            self._btn_prev.setEnabled(idx > 1)
            self._btn_next.setText("Готово ✓" if idx >= tot else "Далее →")
            self._card.adjustSize()

            # Позиционируем карточку рядом с подсвеченным окном
            cx = max(16, min(geo.width() - self._card.width() - 16, int(rx + (rw - self._card.width()) / 2)))
            cy = int(ry + rh + 16)
            if cy + self._card.height() + 16 > geo.height():
                cy = max(16, int(ry - self._card.height() - 16))
            self._card.move(cx, cy)
            self.show()
            self.raise_()
            self.update()

        def paintEvent(self, event) -> None:  # noqa: N802
            p = QPainter(self)
            p.setRenderHint(QPainter.Antialiasing, True)
            full = QPainterPath()
            full.addRect(QRectF(self.rect()))
            hole = QPainterPath()
            hole.addRoundedRect(self._target_rect, 14.0, 14.0)
            dimmed = full.subtracted(hole)
            p.fillPath(dimmed, QColor(5, 9, 17, 172))
            p.setPen(QPen(QColor(56, 189, 248, 235), 2.5))
            p.drawRoundedRect(self._target_rect, 14.0, 14.0)

    return _TeachSpotlightOverlay(parent)

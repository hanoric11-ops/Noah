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
    island_tab: str = ""  # home | shelf | timers | stats | clipboard | ""
    expand_island: bool = False  # раскрыть ли Островок на этом шаге

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        if self.rect is not None:
            d["rect"] = list(self.rect)
        return d


BUILTIN_TEACH_RECIPES: dict[str, dict[str, Any]] = {
    "first_run": {
        "title": "Знакомство с Ноем за 5 шагов",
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
                "Наведите мышь на Островок или откройте вкладку «Полка»: перетащите туда файл для быстрого доступа и отправки на телефон (PairDrop), а колесо мыши меняет громкость и яркость.",
                target_hint="island",
                island_tab="shelf",
                expand_island=True,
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
                "Пяти-вкладочный Островок и закрепление (Pin)",
                "Наведите курсор или кликните по Островку: внутри доступны Обзор/Плеер, Полка (с drag-out наружу), Таймеры/Секундомер, Графики ПК/Микшер и Буфер обмена. Иконка скрепки-булавки (Pin) в правом углу закрепляет Островок раскрытым.",
                target_hint="island",
                island_tab="home",
                expand_island=True,
            ),
            TeachStep(
                "wheel",
                "Жесты колесом мыши",
                "Прокрутка слева/в центре меняет громкость, справа или с Shift — яркость, а с Ctrl — переключает вкладки Островка. Нажмите «?» в панели Островка, чтобы увидеть расшифровку всех иконок.",
                target_hint="island",
                island_tab="stats",
                expand_island=True,
            ),
            TeachStep(
                "drop",
                "Полка, Пипетка и Кофе-режим",
                "Бросайте файлы на вкладку «Полка» и тяните их обратно в любые программы, берите цвет пикселя пипеткой или включайте режим «Не спать» (иконка чашки) одним кликом.",
                target_hint="island",
                island_tab="shelf",
                expand_island=True,
            ),
        ],
    },
    "pairdrop_mobile": {
        "title": "Пульт на телефоне и PairDrop",
        "steps": [
            TeachStep(
                "qr",
                "Подключение NoahMobile / PWA",
                "Откройте «Настройки → Островок, Обучение и Мобильный» (или раздел «Инструменты → Авто и Офис» → «Мобильный пульт»), нажмите «Открыть мобильный пульт (LAN / QR)» и отсканируйте код с телефона в одной Wi-Fi сети.",
                target_hint="sidebar",
            ),
            TeachStep(
                "share",
                "Обмен файлами без облаков",
                "Кидайте файлы на вкладку «Полка» Островка или загружайте в веб-пульте — всё передаётся напрямую по локальной сети.",
                target_hint="island",
                island_tab="shelf",
                expand_island=True,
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

_BUILTIN_TEACH_EN: dict[str, dict[str, Any]] = {
    "first_run": {
        "title": "Meet Noah in 5 steps",
        "steps": {
            "chat": ("Chat & Instant Commands", "Ask anything or type quick offline commands ('volume 45', 'park task', 'pause') — instant actions run locally without hitting the LLM."),
            "island": ("Floating Island at Screen Top", "Hover the Island or open the Shelf tab: drop files there for quick access and local mobile transfer (PairDrop), or scroll the mouse wheel for volume and brightness."),
            "palette": ("Quick Command Palette (Ctrl+K)", "Press Ctrl+K anywhere to jump to any page, run a quick command, or calculate expressions ('= 1920*1080')."),
            "memory": ("Memory, Reminders & Nightly Digest", "Open Memory in the left sidebar to inspect and edit what Noah remembers, manage reminders, and generate a daily digest."),
            "settings_island": ("Island, Teach Me & Mobile Settings", "In Settings → Island, Teach Me & Mobile you can always toggle or raise the Island, relaunch guides, and open the mobile remote."),
        },
    },
    "island_pro": {
        "title": "Noah Island Studio",
        "steps": {
            "hover": ("5-Tab Island & Pin", "Hover or click the Island to access Home/Media, File Shelf (drag-in & drag-out), Timers/Stopwatch, PC Stats/Mixer, and Clipboard. Click the Pin icon to keep it expanded."),
            "wheel": ("Mouse Wheel Gestures & Help Legend", "Scroll left/center for volume, right side or Shift for brightness, and Ctrl+wheel to switch tabs. Click '?' in the toolbar to toggle the icon legend."),
            "drop": ("Shelf, Color Picker & Keep Awake", "Drop files onto Shelf and drag them back out to any app, pick a pixel color with the eyedropper, or keep your PC awake with the coffee icon."),
        },
    },
    "pairdrop_mobile": {
        "title": "Mobile Remote & PairDrop",
        "steps": {
            "qr": ("Connect NoahMobile / PWA", "Open Settings → Island, Teach Me & Mobile, click Open Mobile Remote (LAN / QR), and scan the QR code from a phone on the same Wi-Fi network."),
            "share": ("Cloudless Local File Sharing", "Drop files onto the Island Shelf tab or upload in the mobile web remote — files transfer directly over your local LAN."),
        },
    },
    "workflow_builder": {
        "title": "Workflow Builder & Kanban",
        "steps": {
            "canvas": ("Trigger → Action Pipelines", "Build local automation rules: disk checks, backups, notifications, or CPU/RAM threshold triggers."),
            "kanban": ("Idea → Done Task Board", "Move ideas and workflow drafts across Idea, Planned, In Progress, and Done columns."),
        },
    },
}

_TEACH_CHROME_I18N: dict[str, dict[str, str]] = {
    "ru": {"step": "{guide} · Шаг {idx} из {tot}", "prev": "← Назад", "next": "Далее →", "done": "Готово ✓", "close": "Закрыть"},
    "en": {"step": "{guide} · Step {idx} of {tot}", "prev": "← Back", "next": "Next →", "done": "Done ✓", "close": "Close"},
    "de": {"step": "{guide} · Schritt {idx} von {tot}", "prev": "← Zurück", "next": "Weiter →", "done": "Fertig ✓", "close": "Schließen"},
    "fr": {"step": "{guide} · Étape {idx} sur {tot}", "prev": "← Précédent", "next": "Suivant →", "done": "Terminé ✓", "close": "Fermer"},
    "es": {"step": "{guide} · Paso {idx} de {tot}", "prev": "← Atrás", "next": "Siguiente →", "done": "Listo ✓", "close": "Cerrar"},
    "uk": {"step": "{guide} · Крок {idx} з {tot}", "prev": "← Назад", "next": "Далі →", "done": "Готово ✓", "close": "Закрити"},
    "kk": {"step": "{guide} · Қадам {idx} / {tot}", "prev": "← Артқа", "next": "Келесі →", "done": "Дайын ✓", "close": "Жабу"},
}

_TEACH_RECIPE_TITLES: dict[str, dict[str, str]] = {
    "ru": {
        "first_run": "Знакомство с Ноем за 5 шагов",
        "island_pro": "Островок Ноя Studio",
        "pairdrop_mobile": "Пульт на телефоне и PairDrop",
        "workflow_builder": "Конструктор сценариев (Workflow)",
    },
    "en": {
        "first_run": "Meet Noah in 5 steps",
        "island_pro": "Noah Island Studio",
        "pairdrop_mobile": "Mobile Remote & PairDrop",
        "workflow_builder": "Workflow Builder & Kanban",
    },
    "de": {
        "first_run": "Noah in 5 Schritten kennenlernen",
        "island_pro": "Noah Island Studio",
        "pairdrop_mobile": "Mobil-Fernbedienung & PairDrop",
        "workflow_builder": "Workflow-Editor & Kanban",
    },
    "fr": {
        "first_run": "Découvrir Noah en 5 étapes",
        "island_pro": "Noah Island Studio",
        "pairdrop_mobile": "Télécommande mobile & PairDrop",
        "workflow_builder": "Éditeur de scénarios & Kanban",
    },
    "es": {
        "first_run": "Conoce a Noah en 5 pasos",
        "island_pro": "Noah Island Studio",
        "pairdrop_mobile": "Control móvil y PairDrop",
        "workflow_builder": "Editor de flujos y Kanban",
    },
    "uk": {
        "first_run": "Знайомство з Ноєм за 5 кроків",
        "island_pro": "Острівець Ноя Studio",
        "pairdrop_mobile": "Пульт на телефоні та PairDrop",
        "workflow_builder": "Конструктор сценаріїв і Канбан",
    },
    "kk": {
        "first_run": "Ноймен 5 қадамда танысу",
        "island_pro": "Ной Аралшасы Studio",
        "pairdrop_mobile": "Телефон пульті және PairDrop",
        "workflow_builder": "Сценарий құрастырушы және Канбан",
    },
}


def localized_recipe_title(recipe_id: str, lang: str = "ru") -> str:
    """Вернуть локализованное название встроенного гида для выпадающих списков UI."""
    rid = str(recipe_id or "").strip().lower()
    code = str(lang or "ru").strip().lower()[:2] or "ru"
    if code not in _TEACH_RECIPE_TITLES:
        code = "en"
    t = _TEACH_RECIPE_TITLES[code].get(rid)
    if t:
        return t
    meta = BUILTIN_TEACH_RECIPES.get(rid)
    return str(meta.get("title") or rid) if isinstance(meta, dict) else rid


class TeachGuideEngine:
    """Потокобезопасный движок пошагового визуального обучения."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._active = False
        self._title = ""
        self._steps: list[TeachStep] = []
        self._index = 0
        self._lang = "ru"

    @staticmethod
    def list_recipes(lang: str = "ru") -> list[dict[str, Any]]:
        out = []
        for rid, meta in BUILTIN_TEACH_RECIPES.items():
            out.append({
                "id": rid,
                "title": localized_recipe_title(rid, lang),
                "steps_count": len(meta["steps"]),
            })
        return out

    def start_guide(
        self,
        recipe_or_steps: str | list[dict[str, Any] | TeachStep] = "first_run",
        *,
        title: str = "",
        lang: str = "ru",
    ) -> dict[str, Any]:
        steps: list[TeachStep] = []
        guide_title = str(title or "").strip()
        norm_lang = str(lang or "ru").strip().lower()[:2] or "ru"

        if isinstance(recipe_or_steps, str):
            raw_key = recipe_or_steps.strip()
            if raw_key.startswith("["):
                try:
                    parsed = json.loads(raw_key)
                except Exception:
                    parsed = []
                def_title = "Интерактивный гид" if norm_lang in ("ru", "uk", "kk") else "Interactive Guide"
                return self.start_guide(parsed, title=guide_title or def_title, lang=norm_lang)
            key = raw_key.lower() or "first_run"
            rec = BUILTIN_TEACH_RECIPES.get(key)
            if rec is None:
                return {"ok": False, "error": f"Неизвестный гид «{recipe_or_steps}». Доступны: {', '.join(BUILTIN_TEACH_RECIPES)}"}
            raw_steps = list(rec["steps"])
            if norm_lang not in ("ru", "uk", "kk") and key in _BUILTIN_TEACH_EN:
                en_meta = _BUILTIN_TEACH_EN[key]
                en_steps = en_meta.get("steps") or {}
                for st in raw_steps:
                    pair = en_steps.get(st.step_id)
                    if pair:
                        steps.append(TeachStep(
                            st.step_id, pair[0], pair[1],
                            target_hint=st.target_hint,
                            rect=st.rect,
                            island_tab=st.island_tab,
                            expand_island=st.expand_island,
                        ))
                    else:
                        steps.append(st)
                guide_title = guide_title or localized_recipe_title(key, norm_lang)
            else:
                steps = raw_steps
                guide_title = guide_title or localized_recipe_title(key, norm_lang)
        elif isinstance(recipe_or_steps, list):
            for idx, raw in enumerate(recipe_or_steps[:15]):
                if isinstance(raw, TeachStep):
                    steps.append(raw)
                elif isinstance(raw, dict) and (raw.get("instruction") or raw.get("title")):
                    rect_val = raw.get("rect")
                    rect_tuple = None
                    if isinstance(rect_val, (list, tuple)) and len(rect_val) == 4 and not any(isinstance(v, bool) for v in rect_val):
                        try:
                            import math as _math
                            rnums = [float(v) for v in rect_val]
                            if all(_math.isfinite(n) for n in rnums):
                                rect_tuple = (int(round(rnums[0])), int(round(rnums[1])), max(24, int(round(rnums[2]))), max(24, int(round(rnums[3]))))
                        except Exception:
                            rect_tuple = None
                    steps.append(
                        TeachStep(
                            step_id=str(raw.get("step_id") or f"step-{idx + 1}"),
                            title=str(raw.get("title") or f"Шаг {idx + 1}"),
                            instruction=str(raw.get("instruction") or ""),
                            target_hint=str(raw.get("target_hint") or "center"),
                            rect=rect_tuple,
                            island_tab=str(raw.get("island_tab") or ""),
                            expand_island=bool(raw.get("expand_island", False)),
                        )
                    )
        if not steps:
            return {"ok": False, "error": "Нет шагов для запуска обучения."}

        with self._lock:
            self._active = True
            self._title = guide_title or "Обучение Ноя"
            self._steps = steps
            self._index = 0
            self._lang = norm_lang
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
            "lang": self._lang,
            "guide_title": self._title,
            "step_index": self._index,
            "steps_total": total,
            "current": cur,
        }


_TEACH_ENGINE_SINGLETON: TeachGuideEngine | None = None
_TEACH_ENGINE_LOCK = threading.Lock()


def get_teach_engine() -> TeachGuideEngine:
    """Единый потокобезопасный экземпляр TeachGuideEngine для ядра и инструментов."""
    global _TEACH_ENGINE_SINGLETON
    with _TEACH_ENGINE_LOCK:
        if _TEACH_ENGINE_SINGLETON is None:
            _TEACH_ENGINE_SINGLETON = TeachGuideEngine()
        return _TEACH_ENGINE_SINGLETON


def resolve_hint_rect(
    hint: str,
    screen_w: int,
    screen_h: int,
    explicit_rect: tuple[int, int, int, int] | list[int] | None = None,
) -> tuple[int, int, int, int]:
    """Преобразовать семантическую подсказку цели в экранный прямоугольник (x, y, w, h)."""
    if isinstance(explicit_rect, (tuple, list)) and len(explicit_rect) == 4 and not any(isinstance(v, bool) for v in explicit_rect):
        try:
            import math as _math
            nums = [float(v) for v in explicit_rect]
            if all(_math.isfinite(n) for n in nums):
                return (int(round(nums[0])), int(round(nums[1])), max(32, int(round(nums[2]))), max(32, int(round(nums[3]))))
        except (TypeError, ValueError, OverflowError):
            pass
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
    from PySide6.QtCore import QPoint, QRectF, Qt, Signal
    from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
    from PySide6.QtWidgets import QApplication, QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

    class _TeachSpotlightOverlay(QWidget):
        next_requested = Signal()
        prev_requested = Signal()
        close_requested = Signal()

        def __init__(self, p=None) -> None:
            super().__init__(p)
            self._target_rect = QRectF(200, 120, 320, 140)
            self._lang = "ru"
            self.setWindowFlags(
                Qt.FramelessWindowHint
                | Qt.WindowStaysOnTopHint
                | Qt.Tool
            )
            self.setAttribute(Qt.WA_TranslucentBackground, True)
            if hasattr(self, "setFocusPolicy") and hasattr(Qt, "StrongFocus"):
                self.setFocusPolicy(Qt.StrongFocus)

            self._card = QFrame(self)
            self._card.setFixedWidth(372)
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

        def set_language(self, lang: str) -> None:
            code = str(lang or "ru").strip().lower()[:2] or "ru"
            if code not in _TEACH_CHROME_I18N:
                code = "en"
            self._lang = code
            ch = _TEACH_CHROME_I18N[code]
            self._btn_prev.setText(ch["prev"])
            self._btn_close.setText(ch["close"])

        def keyPressEvent(self, event) -> None:  # noqa: N802
            if event is not None and event.key() == Qt.Key_Escape:
                self.close_requested.emit()
                event.accept()
                return
            super().keyPressEvent(event)

        def apply_state(self, state: dict[str, Any]) -> None:
            if not state or not state.get("active") or not state.get("current"):
                self.hide()
                return
            if state.get("lang"):
                self.set_language(str(state["lang"]))
            ch = _TEACH_CHROME_I18N.get(self._lang, _TEACH_CHROME_I18N["ru"])
            self._btn_prev.setText(ch["prev"])
            self._btn_close.setText(ch["close"])
            cur = state["current"]
            explicit_r = cur.get("rect")
            screen = None
            if isinstance(explicit_r, (tuple, list)) and len(explicit_r) == 4:
                try:
                    cx_g = int(explicit_r[0]) + max(32, int(explicit_r[2])) // 2
                    cy_g = int(explicit_r[1]) + max(32, int(explicit_r[3])) // 2
                    screen = QApplication.screenAt(QPoint(cx_g, cy_g))
                except Exception:
                    screen = None
            if screen is None:
                screen = QApplication.primaryScreen()
            geo = screen.geometry() if screen is not None else self.geometry()
            self.setGeometry(geo)
            rx, ry, rw, rh = resolve_hint_rect(
                str(cur.get("target_hint") or "center"),
                geo.width(),
                geo.height(),
                explicit_r,
            )
            if isinstance(explicit_r, (tuple, list)) and len(explicit_r) == 4:
                loc_x = rx - geo.x()
                loc_y = ry - geo.y()
            else:
                loc_x, loc_y = rx, ry
            self._target_rect = QRectF(loc_x, loc_y, rw, rh)
            idx = int(state.get("step_index") or 0) + 1
            tot = int(state.get("steps_total") or 1)
            self._progress_lbl.setText(ch["step"].format(guide=state.get("guide_title", "Гид"), idx=idx, tot=tot))
            self._title_lbl.setText(str(cur.get("title") or "Шаг"))
            self._body_lbl.setText(str(cur.get("instruction") or ""))
            self._btn_prev.setEnabled(idx > 1)
            self._btn_next.setText(ch["done"] if idx >= tot else ch["next"])
            self._card.adjustSize()

            # Позиционируем карточку рядом с подсвеченным окном
            cx = max(16, min(geo.width() - self._card.width() - 16, int(loc_x + (rw - self._card.width()) / 2)))
            cy = int(loc_y + rh + 16)
            if cy + self._card.height() + 16 > geo.height():
                cy = max(16, int(loc_y - self._card.height() - 16))
            self._card.move(cx, cy)
            self.show()
            self.raise_()
            try:
                self.activateWindow()
                self.setFocus()
            except Exception:
                pass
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

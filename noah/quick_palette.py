"""Быстрая командная палитра Ноя (Spotlight / Alt+Space / Ctrl+Shift+Space) — clean-room.

Предоставляет:
  • чистую логику ранжирования команд ``search_palette_commands(query)``:
    - быстрые системные команды и действия Ноя;
    - переход по разделам панели;
    - безопасный AST-калькулятор для выражений вида ``= 24 * 60``;
    - прямой переход к вопросу в чат (``Ask Noah: ...``);
  • учёт недавних команд (``data/palette_recent.json``);
  • ленивый Qt-виджет парящей палитры ``create_quick_palette_widget(on_execute)``.
"""
from __future__ import annotations

import ast
import json
import math
import operator
import threading
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Callable


@dataclass(frozen=True)
class PaletteCommand:
    id: str
    title: str
    subtitle: str
    category: str       # command | nav | action | calc | chat
    icon: str
    keywords: tuple[str, ...] = ()
    payload: dict[str, Any] | None = None


BUILTIN_PALETTE_COMMANDS: tuple[PaletteCommand, ...] = (
    PaletteCommand(
        id="dictate.toggle",
        title="Голосовая диктовка в активное окно",
        subtitle="Включить/остановить надиктовку текста с пунктуацией (Ctrl+Shift+D)",
        category="command",
        icon="🎙",
        keywords=("диктовка", "голос", "dictation", "ввод", "микрофон"),
        payload={"kind": "ui", "cmd": "dictate"},
    ),
    PaletteCommand(
        id="screen.translate",
        title="Перевести экран (OCR + перевод)",
        subtitle="Сделать снимок, распознать текст и перевести на русский (Ctrl+Shift+T)",
        category="command",
        icon="🌐",
        keywords=("перевод", "экран", "ocr", "translate", "скрин"),
        payload={"kind": "ui", "cmd": "translate_screen"},
    ),
    PaletteCommand(
        id="music.toggle",
        title="Музыка: Пауза / Продолжить",
        subtitle="Системное управление плеером (Play/Pause)",
        category="command",
        icon="🎵",
        keywords=("музыка", "пауза", "плеер", "трек", "play", "pause"),
        payload={"kind": "action", "name": "music_control", "args": {"command": "play_pause"}},
    ),
    PaletteCommand(
        id="music.next",
        title="Музыка: Следующий трек",
        subtitle="Переключить на следующую композицию",
        category="command",
        icon="⏭",
        keywords=("следующий", "трек", "музыка", "next"),
        payload={"kind": "action", "name": "music_control", "args": {"command": "next"}},
    ),
    PaletteCommand(
        id="game.coach",
        title="Игровой коуч: анализ экрана",
        subtitle="Определить игру и подсказать тактику по экрану",
        category="command",
        icon="🎮",
        keywords=("игра", "коуч", "подсказка", "game", "coach"),
        payload={"kind": "bus", "msg": {"type": "game_coach.action", "action": "coach"}},
    ),
    PaletteCommand(
        id="graph.sync",
        title="Синхронизировать Граф знаний",
        subtitle="Обновить связи из памяти, проектов и предпочтений",
        category="command",
        icon="🕸",
        keywords=("граф", "память", "синхронизация", "knowledge", "graph"),
        payload={"kind": "bus", "msg": {"type": "mind.action", "action": "graph_sync"}},
    ),
    PaletteCommand(
        id="life.pulse_now",
        title="Проактивный Ной: Совет сейчас",
        subtitle="Оценить ПК, задачи и экран и предложить полезный следующий шаг",
        category="command",
        icon="✦",
        keywords=("проактивный", "совет", "импульс", "помощь", "proactive", "pulse"),
        payload={"kind": "bus", "msg": {"type": "companion_life.action", "action": "pulse_now", "force": True}},
    ),
    PaletteCommand(
        id="life.dnd60",
        title="Companion Life: Не беспокоить (60 мин)",
        subtitle="Приостановить фоновые уведомления на час",
        category="command",
        icon="🌙",
        keywords=("не беспокоить", "пауза", "тишина", "dnd", "companion"),
        payload={"kind": "bus", "msg": {"type": "companion_life.action", "action": "set_dnd", "minutes": 60}},
    ),
    PaletteCommand(
        id="teach.start",
        title="Teach Me: Пошаговая подсказка на экране",
        subtitle="Включить оверлей-подсветку шагов настройки в окне Ноя",
        category="command",
        icon="🎓",
        keywords=("teach", "обучение", "гид", "подсказка", "подсветка"),
        payload={"kind": "bus", "msg": {"type": "teach.action", "action": "start", "recipe": "first_run"}},
    ),
    PaletteCommand(
        id="digest.today",
        title="Дневной дайджест и припаркованные задачи",
        subtitle="Показать сводку фактов памяти, отложенных задач и напоминаний",
        category="command",
        icon="📋",
        keywords=("дайджест", "итоги", "park", "отложено", "сводка"),
        payload={"kind": "action", "name": "daily_digest", "args": {}},
    ),
    PaletteCommand(
        id="viewer.open",
        title="Просмотрщик отчётов, Diff и разметка скриншота",
        subtitle="Выделение текста в ревью и маркеры Точка/Область/Стрелка (Ctrl+Shift+V)",
        category="command",
        icon="👁",
        keywords=("просмотр", "отчёт", "артефакт", "diff", "скрин", "маркер", "ревью"),
        payload={"kind": "ui", "cmd": "open_viewer"},
    ),
    PaletteCommand(
        id="review.bug_hunters",
        title="Охотники за багами (Bug Hunters)",
        subtitle="Запустить 3 параллельных read-only охотников и собрать HTML-отчёт",
        category="command",
        icon="🐞",
        keywords=("баги", "охотники", "bug", "hunters", "ревью", "аудит", "отчёт"),
        payload={"kind": "bus", "msg": {"type": "security.action", "action": "bug_hunters", "count": 3}},
    ),
    PaletteCommand(
        id="help.shortcuts",
        title="Шпаргалка горячих клавиш Ноя",
        subtitle="Показать все клавиши навигации, просмотра и разметки (Ctrl+/)",
        category="command",
        icon="⌨",
        keywords=("клавиши", "шпаргалка", "shortcuts", "горячие", "справка"),
        payload={"kind": "ui", "cmd": "shortcut_cheatsheet"},
    ),
    PaletteCommand(
        id="help.screen_explain",
        title="Режим подсказок по экрану (?)",
        subtitle="Кликните по любому элементу окна, чтобы узнать зачем он (Ctrl+Shift+/)",
        category="command",
        icon="❓",
        keywords=("подсказки", "помощь", "экран", "help", "что делает"),
        payload={"kind": "ui", "cmd": "help_mode"},
    ),
    PaletteCommand(
        id="island.pin",
        title="Островок: Закрепить / открепить",
        subtitle="Фиксировать панель Островка раскрытой поверх всех окон",
        category="command",
        icon="📌",
        keywords=("островок", "закрепить", "pin", "island", "панель"),
        payload={"kind": "ui", "cmd": "island_pin"},
    ),
    PaletteCommand(
        id="island.minimal",
        title="Островок: Компактный режим",
        subtitle="Переключить минималистичный узкий вид Островка",
        category="command",
        icon="▫",
        keywords=("островок", "минимал", "компакт", "minimal", "island"),
        payload={"kind": "ui", "cmd": "island_minimal"},
    ),
    PaletteCommand(
        id="island.pet",
        title="Островок: Питомец «Микро-Ной»",
        subtitle="Включить или скрыть живого пиксельного компаньона в Островке",
        category="command",
        icon="🤖",
        keywords=("питомец", "микро-ной", "pet", "компаньон", "островок", "island"),
        payload={"kind": "ui", "cmd": "island_pet"},
    ),
    PaletteCommand(
        id="security.vault_envs",
        title="Сейф секретов: Список сред и ключей",
        subtitle="Проверить зашифрованные секреты (.env / dev / prod) без раскрытия значений",
        category="command",
        icon="🔐",
        keywords=("сейф", "секреты", "ключи", "env", "vault", "пароли", "токены"),
        payload={"kind": "action", "name": "vault_secrets", "args": {"action": "list"}},
    ),
    PaletteCommand(
        id="security.scan_leaks",
        title="Сейф секретов: Сканировать проект на утечки",
        subtitle="Найти открытые API-ключи и токены в файлах рабочей папки",
        category="command",
        icon="🛡",
        keywords=("утечки", "секреты", "скан", "leaks", "tokens", "ключи"),
        payload={"kind": "action", "name": "vault_secrets", "args": {"action": "scan_leaks", "path": "."}},
    ),
    PaletteCommand(
        id="cad.presets",
        title="3D CAD: Каталог встроенных моделей (STL/GLB/SVG)",
        subtitle="Показать готовые 3D-детали и параметрические пресеты без Blender",
        category="command",
        icon="🧊",
        keywords=("3d", "cad", "stl", "glb", "модель", "шестерня", "корпус", "фланец"),
        payload={"kind": "action", "name": "cad_model_3d", "args": {"action": "presets"}},
    ),
    PaletteCommand(
        id="design.profiles",
        title="Дизайн-доктор: Профили чистого UI (без AI-штампов)",
        subtitle="Показать правила anti-slop и 6 стильных профилей интерфейса",
        category="command",
        icon="🎨",
        keywords=("дизайн", "unslop", "штампы", "slop", "ui", "интерфейс"),
        payload={"kind": "action", "name": "design_unslop", "args": {"op": "profiles"}},
    ),
    PaletteCommand(
        id="system.keep_awake",
        title="Кофе-режим: Не усыплять ПК (60 мин)",
        subtitle="Предотвратить авто-сон экрана и системы на 1 час",
        category="command",
        icon="☕",
        keywords=("не спать", "кофе", "экран", "сон", "keep awake", "awake"),
        payload={"kind": "bus", "msg": {"type": "home.action", "action": "keep_awake", "toggle": True, "duration_min": 60}},
    ),
    PaletteCommand(
        id="tools.color_picker",
        title="Пипетка: Взять HEX/RGB цвета с экрана",
        subtitle="Захватить цвет пикселя под курсором в буфер обмена",
        category="command",
        icon="🎨",
        keywords=("пипетка", "цвет", "hex", "rgb", "color", "picker"),
        payload={"kind": "ui", "cmd": "color_picker"},
    ),
    PaletteCommand(
        id="nav.home",
        title="Открыть: Главная (Командный центр)",
        subtitle="Системные виджеты, музыка, заметки и быстрые действия",
        category="nav",
        icon="🏠",
        keywords=("главная", "дом", "home", "виджеты"),
        payload={"kind": "nav", "page": "PAGE_HOME"},
    ),
    PaletteCommand(
        id="nav.chat",
        title="Открыть: Чат с Ноем",
        subtitle="Диалог, голосовой ввод и инструменты",
        category="nav",
        icon="💬",
        keywords=("чат", "диалог", "chat"),
        payload={"kind": "nav", "page": "PAGE_CHAT"},
    ),
    PaletteCommand(
        id="nav.mind",
        title="Открыть: Разум и Граф знаний",
        subtitle="Память, идеи, самоанализ и карта связей",
        category="nav",
        icon="🧠",
        keywords=("разум", "память", "граф", "mind"),
        payload={"kind": "nav", "page": "PAGE_MIND"},
    ),
    PaletteCommand(
        id="nav.automation",
        title="Открыть: Автоматизация, Workflow Builder и Канбан",
        subtitle="Конструктор многошаговых сценариев, Канбан-доска и n8n",
        category="nav",
        icon="⚡",
        keywords=("автоматизация", "воркфлоу", "сценарии", "n8n", "канбан", "kanban"),
        payload={"kind": "nav", "page": "PAGE_AUTOMATION"},
    ),
    PaletteCommand(
        id="nav.search_agents",
        title="Открыть: Поиск, Folder RAG и Code-агент",
        subtitle="FTS5, RAG по папкам и CLI-инструменты",
        category="nav",
        icon="🔎",
        keywords=("поиск", "rag", "папки", "код", "агент"),
        payload={"kind": "nav", "page": "PAGE_SEARCH_AGENTS"},
    ),
    PaletteCommand(
        id="nav.avatar",
        title="Открыть: Персонажи и 3D-аватар",
        subtitle="Галерея VRM/GLB, Window Perching и ракурсы",
        category="nav",
        icon="🤖",
        keywords=("аватар", "3d", "vrm", "окна", "персонаж"),
        payload={"kind": "nav", "page": "PAGE_AVATAR"},
    ),
    PaletteCommand(
        id="nav.appgen",
        title="Открыть: Генератор программ и приложений (AppGen)",
        subtitle="Создать веб- или Python-программу и запустить её из Ноя",
        category="nav",
        icon="🧩",
        keywords=("программа", "приложение", "appgen", "создать", "код", "сайт", "app", "program"),
        payload={"kind": "nav", "page": "PAGE_APPGEN"},
    ),
    PaletteCommand(
        id="nav.studio",
        title="Открыть: Студия (текст, фото, видео, музыка)",
        subtitle="Генерация текстов, книг, изображений и озвучки",
        category="nav",
        icon="🎨",
        keywords=("студия", "текст", "книга", "картинка", "видео", "studio", "write"),
        payload={"kind": "nav", "page": "PAGE_STUDIO"},
    ),
    PaletteCommand(
        id="nav.settings",
        title="Открыть: Настройки Ноя",
        subtitle="Модели, голос, Островок, Companion Life и безопасность",
        category="nav",
        icon="⚙",
        keywords=("настройки", "конфиг", "settings"),
        payload={"kind": "nav", "page": "PAGE_SETTINGS"},
    ),
)

_SAFE_OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
    ast.USub: operator.neg,
    ast.UAdd: operator.pos,
}


def safe_calc_expression(expr: str) -> str | None:
    """Безопасный AST-калькулятор (только арифметика, без вызовов и переменных)."""
    raw = str(expr or "").strip()
    if raw.startswith("="):
        raw = raw[1:].strip()
    if not raw or len(raw) > 80:
        return None
    try:
        tree = ast.parse(raw, mode="eval")
    except SyntaxError:
        return None

    def _eval(node: ast.AST) -> float:
        if isinstance(node, ast.Expression):
            return _eval(node.body)
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
            return float(node.value)
        if isinstance(node, ast.UnaryOp) and type(node.op) in _SAFE_OPS:
            return _SAFE_OPS[type(node.op)](_eval(node.operand))
        if isinstance(node, ast.BinOp) and type(node.op) in _SAFE_OPS:
            left = _eval(node.left)
            right = _eval(node.right)
            if isinstance(node.op, ast.Pow) and abs(right) > 100:
                raise ValueError("exponent too large")
            return _SAFE_OPS[type(node.op)](left, right)
        raise ValueError("unsupported syntax")

    try:
        val = _eval(tree)
    except Exception:
        return None
    if not isinstance(val, (int, float)) or not math.isfinite(val):
        return None
    if abs(val) < 1e15 and float(val).is_integer():
        return str(int(val))
    return f"{val:.6f}".rstrip("0").rstrip(".")


class RecentPaletteStore:
    def __init__(self, data_dir: str | Path) -> None:
        self._path = Path(data_dir) / "palette_recent.json"
        self._lock = threading.Lock()

    def load(self) -> list[str]:
        try:
            if self._path.is_file():
                d = json.loads(self._path.read_text(encoding="utf-8"))
                if isinstance(d, list):
                    return [str(x) for x in d[:25]]
        except Exception:
            pass
        return []

    def record(self, cmd_id: str) -> None:
        cid = str(cmd_id or "").strip()
        if not cid:
            return
        with self._lock:
            cur = [x for x in self.load() if x != cid]
            cur.insert(0, cid)
            try:
                from noah.atomic_io import atomic_write_json
                self._path.parent.mkdir(parents=True, exist_ok=True)
                atomic_write_json(self._path, cur[:25], indent=None)
            except Exception:
                try:
                    self._path.parent.mkdir(parents=True, exist_ok=True)
                    self._path.write_text(json.dumps(cur[:25], ensure_ascii=False), encoding="utf-8")
                except Exception:
                    pass


def search_palette_commands(
    query: str = "",
    *,
    recent_ids: list[str] | None = None,
    limit: int = 10,
) -> list[dict[str, Any]]:
    """Поиск и ранжирование команд палитры + калькулятор + 'Спросить Ноя'."""
    q = str(query or "").strip()
    q_low = q.lower().replace("ё", "е")
    recent_rank = {cid: idx for idx, cid in enumerate(recent_ids or [])}
    results: list[tuple[float, dict[str, Any]]] = []

    # 1. Быстрый AST-калькулятор, если введено выражение (= 2+2 или 1920*1080)
    # Одиночные числа без '=' и операторов ('25', '60') не должны перекрывать команды с цифрами
    calc_res = (
        safe_calc_expression(q)
        if (q.startswith("=") or any(op in q for op in ("+", "-", "*", "/", "%", "(")))
        else None
    )
    if calc_res is not None:
        results.append((
            200.0,
            {
                "id": "calc.result",
                "title": f"= {calc_res}",
                "subtitle": f"Вычислено локально: {q.lstrip('= ')} — Enter, чтобы скопировать",
                "category": "calc",
                "icon": "🧮",
                "payload": {"kind": "copy", "text": calc_res},
            },
        ))

    # 2. Встроенные команды и навигация
    q_words = [w for w in q_low.lstrip(">@# ").split() if w]
    for cmd in BUILTIN_PALETTE_COMMANDS:
        hay = " ".join([cmd.title, cmd.subtitle, *cmd.keywords]).lower().replace("ё", "е")
        if not q_words:
            score = 50.0 - recent_rank.get(cmd.id, 30)
        else:
            hits = 0
            for w in q_words:
                if w in hay:
                    hits += 1
                elif len(w) >= 6 and w[:6] in hay:
                    hits += 0.85
            if hits == 0:
                continue
            score = hits * 30.0
            if cmd.title.lower().startswith(q_low):
                score += 25.0
            if cmd.id in recent_rank:
                score += max(0.0, 12.0 - recent_rank[cmd.id])
        d = asdict(cmd)
        d.pop("keywords", None)
        results.append((score, d))

    results.sort(key=lambda it: it[0], reverse=True)
    lim = max(1, min(50, int(10 if limit is None else limit)))

    # 3. Всегда предлагаем отправить произвольный текст прямо в чат Ноя (резервируем слот)
    clean_q = q.lstrip(">@#").strip() if (q and not q.startswith("=")) else ""
    if clean_q and lim >= 2:
        out = [item[1] for item in results[:lim - 1]]
        out.append({
            "id": "chat.ask",
            "title": f"Спросить Ноя: «{clean_q[:48]}»",
            "subtitle": "Отправить вопрос в чат Ноя прямо сейчас",
            "category": "chat",
            "icon": "✨",
            "payload": {"kind": "chat", "text": clean_q, "ts": time.time()},
        })
        return out[:lim]

    return [item[1] for item in results[:lim]]


def create_quick_palette_widget(on_execute: Callable[[dict[str, Any]], None], parent=None):
    """Ленивый плавающий виджет быстрой палитры команд (Alt+Space / Ctrl+Shift+Space)."""
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import (
        QFrame,
        QLabel,
        QLineEdit,
        QListWidget,
        QListWidgetItem,
        QVBoxLayout,
        QWidget,
    )

    class QuickPaletteWidget(QWidget):
        def __init__(self, cb: Callable[[dict[str, Any]], None], p=None) -> None:
            super().__init__(p)
            self._cb = cb
            self.setWindowFlags(Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool)
            self.setAttribute(Qt.WA_TranslucentBackground, True)
            self.setFixedWidth(560)

            outer = QVBoxLayout(self)
            outer.setContentsMargins(8, 8, 8, 8)
            frame = QFrame(self)
            frame.setStyleSheet(
                "QFrame { background:#090f1d; border:1px solid rgba(56,189,248,0.44); border-radius:14px; }"
            )
            fv = QVBoxLayout(frame)
            fv.setContentsMargins(14, 12, 14, 12)
            fv.setSpacing(8)

            hdr = QLabel("⌘ Палитра команд Ноя · Esc — закрыть")
            hdr.setStyleSheet("color:#7dd3fc; font-size:11px; font-weight:600; border:none;")
            fv.addWidget(hdr)

            self.input = QLineEdit()
            self.input.setPlaceholderText("Команда, страница, вычисление (= 24*60) или вопрос Ною…")
            self.input.setStyleSheet(
                "QLineEdit { background:#0f172a; color:#f1f5f9; border:1px solid rgba(56,189,248,0.30); "
                "border-radius:10px; padding:9px 12px; font-size:14px; }"
            )
            self.input.textChanged.connect(self._refresh)
            self.input.returnPressed.connect(self._run_selected)
            fv.addWidget(self.input)

            self.list_w = QListWidget()
            self.list_w.setMinimumHeight(248)
            self.list_w.setMaximumHeight(350)
            self.list_w.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
            self.list_w.setTextElideMode(Qt.ElideRight)
            self.list_w.setStyleSheet(
                "QListWidget { background:#070c17; color:#e2e8f0; border:1px solid rgba(56,189,248,0.18); "
                "border-radius:10px; padding:4px; } "
                "QListWidget::item { padding:7px 10px; border-radius:7px; } "
                "QListWidget::item:hover { background:rgba(56,189,248,0.12); } "
                "QListWidget::item:selected { background:#0284c7; color:#ffffff; } "
                "QScrollBar:vertical { background:transparent; width:8px; margin:4px 2px; } "
                "QScrollBar::handle:vertical { background:rgba(56,189,248,0.28); border-radius:4px; min-height:24px; } "
                "QScrollBar::handle:vertical:hover { background:rgba(56,189,248,0.52); } "
                "QScrollBar::add-line, QScrollBar::sub-line { width:0; height:0; } "
                "QScrollBar::add-page, QScrollBar::sub-page { background:none; }"
            )
            self.list_w.itemActivated.connect(lambda _it: self._run_selected())
            fv.addWidget(self.list_w)
            outer.addWidget(frame)
            self._items: list[dict[str, Any]] = []
            self._refresh("")

        def open_centered(self) -> None:
            from PySide6.QtWidgets import QApplication
            scr = QApplication.primaryScreen()
            if scr is not None:
                geo = scr.availableGeometry()
                self.adjustSize()
                self.move(
                    geo.left() + max(20, (geo.width() - self.width()) // 2),
                    geo.top() + max(40, geo.height() // 5),
                )
            self.input.clear()
            self._refresh("")
            self.show()
            self.raise_()
            self.activateWindow()
            self.input.setFocus()

        def keyPressEvent(self, event) -> None:  # noqa: N802
            if event.key() == Qt.Key_Escape:
                self.hide()
                return
            if event.key() == Qt.Key_Down and self.list_w.count() > 0:
                r = min(self.list_w.count() - 1, self.list_w.currentRow() + 1)
                self.list_w.setCurrentRow(r)
                return
            if event.key() == Qt.Key_Up and self.list_w.count() > 0:
                r = max(0, self.list_w.currentRow() - 1)
                self.list_w.setCurrentRow(r)
                return
            super().keyPressEvent(event)

        def _refresh(self, text: str) -> None:
            recent_ids: list[str] = []
            try:
                from noah.paths import app_data_dir
                recent_ids = RecentPaletteStore(app_data_dir()).load()
            except Exception:
                recent_ids = []
            self._items = search_palette_commands(text, recent_ids=recent_ids)
            self.list_w.clear()
            try:
                from noah.ui import icons as _icons_mod
            except Exception:
                _icons_mod = None
            _cat_icons = {
                "voice": "mic",
                "vision": "eye",
                "media": "play",
                "timer": "timer",
                "nav": "home",
                "chat": "chat",
                "mind": "brain",
                "system": "settings",
                "file": "folder",
                "calc": "zap",
                "proactive": "sparkle",
            }
            _icon_glyph_map = {
                "🎙": "mic",
                "🎤": "mic",
                "🌐": "translate",
                "🎵": "play",
                "⏭": "skip-next",
                "🎮": "eye",
                "🧠": "brain",
                "🍅": "pomodoro",
                "⏱": "timer",
                "☕": "coffee",
                "📸": "camera",
                "📁": "folder",
                "🧹": "broom",
                "🔒": "lock",
            }
            for cmd in self._items:
                title = str(cmd.get("title", "") or "")
                sub = str(cmd.get("subtitle", "") or "")
                lbl = f"{title}  —  {sub}" if sub else title
                it = QListWidgetItem(lbl)
                ic = None
                if _icons_mod is not None:
                    raw_ic = str(cmd.get("icon") or "")
                    cid = str(cmd.get("id") or "").lower()
                    cat = str(cmd.get("category") or "").lower()
                    iname = _icon_glyph_map.get(raw_ic) or _cat_icons.get(cat)
                    if not iname:
                        if "dictat" in cid or "voice" in cid or "mic" in cid:
                            iname = "mic"
                        elif "translat" in cid:
                            iname = "translate"
                        elif "media" in cid:
                            iname = "play"
                        elif "coach" in cid or "screen" in cid:
                            iname = "eye"
                        elif "graph" in cid or "mind" in cid or "mem" in cid:
                            iname = "brain"
                        else:
                            iname = "sparkle"
                    try:
                        ic = _icons_mod.qicon(iname, size=15, color="#7dd3fc")
                    except Exception:
                        ic = None
                if ic is not None:
                    it.setIcon(ic)
                else:
                    it.setText(f"• {lbl}")
                it.setData(Qt.UserRole, cmd)
                self.list_w.addItem(it)
            if self.list_w.count() > 0:
                self.list_w.setCurrentRow(0)
                row_h = max(30, self.list_w.sizeHintForRow(0))
                vis_rows = min(8, max(3, self.list_w.count()))
                self.list_w.setFixedHeight(vis_rows * row_h + 12)
            self.adjustSize()

        def _run_selected(self) -> None:
            it = self.list_w.currentItem()
            if it is None:
                return
            cmd = it.data(Qt.UserRole)
            self.hide()
            if isinstance(cmd, dict) and self._cb:
                self._cb(cmd)

    return QuickPaletteWidget(on_execute, parent)

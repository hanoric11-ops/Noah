"""Анти-слоп Дизайн-Доктор Ноя: детектор и лечение шаблонного ИИ-дизайна (clean-room).

Находит типичные признаки «AI-слопа» в веб-, мобильных и десктопных
интерфейсах (HTML/CSS/JS/JSX/TSX/Vue/Svelte/QSS), оценивает качество
интерфейса по 100-балльной шкале и выполняет безопасное точечное лечение
без поломки бизнес-логики и структуры обработчиков.

Реализован полностью с нуля на Python stdlib без внешних зависимостей.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import re
from typing import Any

UI_FILE_EXTS = {
    ".html", ".htm", ".css", ".scss", ".js", ".jsx", ".ts", ".tsx",
    ".vue", ".svelte", ".qss", ".py",
}

STYLE_PROFILES: dict[str, dict[str, str]] = {
    "native-desktop": {
        "title": "Нативный десктоп",
        "bg": "#0f141c",
        "surface": "#161d29",
        "fg": "#e6ecf5",
        "muted": "#8e9bb0",
        "accent": "#2563eb",
        "border": "#263142",
        "guidance": "Чёткие списки и строки, 1 спокойный акцент, явные состояния фокуса и ошибок, без декоративного шума.",
    },
    "editorial": {
        "title": "Редакционная типографика",
        "bg": "#faf8f4",
        "surface": "#ffffff",
        "fg": "#1c1917",
        "muted": "#686259",
        "accent": "#9a3412",
        "border": "#e5dfd5",
        "guidance": "Контрастная пара шрифтов (serif для заголовков + читаемый sans), тёплая бумага, табличные меню вместо карточек.",
    },
    "monochrome": {
        "title": "Инженерный монохром",
        "bg": "#ffffff",
        "surface": "#f7f7f8",
        "fg": "#111111",
        "muted": "#666666",
        "accent": "#111111",
        "border": "#e2e2e5",
        "guidance": "Чёрно-белая дисциплина, минимум теней, 1px границы, вся выразительность через отступы и вес текста.",
    },
    "warm-craft": {
        "title": "Тёплое ремесло",
        "bg": "#f6f3ee",
        "surface": "#fffdf9",
        "fg": "#1e2a22",
        "muted": "#5d6b61",
        "accent": "#166534",
        "border": "#ded8ce",
        "guidance": "Спокойный органичный тон, 1 действие на блок, реальные единицы и живой статус вместо абстрактных KPI.",
    },
}


@dataclass(frozen=True)
class SlopRule:
    rule_id: str
    category: str
    severity: str  # "critical" | "warning" | "info"
    penalty: int
    pattern: re.Pattern[str]
    message: str
    fix_hint: str


_RULES: tuple[SlopRule, ...] = (
    SlopRule(
        "slop-purple-gradient",
        "visual",
        "warning",
        10,
        re.compile(
            r"linear-gradient\([^)]*(?:#6366f1|#667eea|#7c3aed|#764ba2|#8b5cf6|#a855f7|#9333ea|purple|violet|from-indigo|from-purple|from-violet)[^)]*(?:#ec4899|#f43f5e|#3b82f6|#764ba2|#a855f7|pink|fuchsia|magenta)",
            re.IGNORECASE,
        ),
        "Шаблонный фиолетово-розовый/индиго градиент из стандартных промптов.",
        "Замените градиентный фон на ровный фон поверхности (surface) и один сдержанный акцентный цвет.",
    ),
    SlopRule(
        "slop-welcome-fluff",
        "copy",
        "warning",
        7,
        re.compile(r"\b(?:Welcome back,\s*(?:Alex|User|there)!?|Unlock your potential|Supercharge your|Effortlessly\b|Revolutionize your|Next[- ]gen AI|Seamless(?:ly)?\s+manage)", re.IGNORECASE),
        "Пустой маркетинговый слоган-штамп вместо сути интерфейса.",
        "Начните сразу с конкретной задачи пользователя (например, «3 задачи требуют внимания» вместо «Welcome back!»).",
    ),
    SlopRule(
        "slop-ai-promo-banner",
        "ux",
        "warning",
        9,
        re.compile(r"(?:AI[- ]Powered|AI Insights|Ask AI|Upgrade to Pro\s*[✨🚀]?|✨\s*NEW)", re.IGNORECASE),
        "Декоративный «AI»-баннер перекрывает основное действие экрана.",
        "Уберите рекламную/искристую плашку и покажите полезный статус или действие напрямую.",
    ),
    SlopRule(
        "slop-fake-metrics",
        "copy",
        "warning",
        8,
        re.compile(r"(?:99\.9%\s*(?:uptime|seamless|accuracy)|10x\s*Faster|Trusted by\s*10,?000\+|123,?456\b)", re.IGNORECASE),
        "Выдуманная статистика/KPI-заглушка без реального источника данных.",
        "Отображайте только реальные вычисленные данные или уберите фиктивный KPI-тайл.",
    ),
    SlopRule(
        "slop-oops-error",
        "ux",
        "info",
        5,
        re.compile(r"(?:Oops!\s*Something went wrong|Something went wrong\.?\s*Try again later)", re.IGNORECASE),
        "Безликое сообщение об ошибке без причины и действия.",
        "Опишите точную причину (например, «Сервер недоступен») и дайте кнопку «Повторить».",
    ),
    SlopRule(
        "placeholder-junk",
        "content",
        "critical",
        12,
        re.compile(r"(?:\bLorem ipsum\b|\bJohn Doe\b|\bJane Doe\b|\bAcme Inc\b|example@email\.com|placeholder\.(?:com|jpg|png))", re.IGNORECASE),
        "Оставлен шаблонный placeholder-текст или фиктивные контакты.",
        "Замените на осмысленный доменный текст или явное пустое состояние.",
    ),
    SlopRule(
        "emoji-icon-spam",
        "visual",
        "warning",
        7,
        re.compile(r"(?:🚀|✨|🔥|💡|⚡|🎯|👋|💎)\s*[А-ЯA-Zа-яa-z]|(?:[А-ЯA-Zа-яa-z]\s*(?:🚀|✨|👋|💎)){1,}"),
        "Декоративные эмодзи используются вместо аккуратных иконок или чистого текста.",
        "Уберите декоративные эмодзи из заголовков/кнопок — оставьте векторные SVG-иконки и понятные подписи.",
    ),
    SlopRule(
        "missing-focus-ring",
        "a11y",
        "critical",
        12,
        re.compile(r"outline\s*:\s*(?:none|0)\s*;?", re.IGNORECASE),
        "Отключён системный focus-индикатор (`outline: none`) без замены на `:focus-visible`.",
        "Добавьте явный `:focus-visible { outline: 2px solid var(--acc); outline-offset: 2px; }`.",
    ),
    SlopRule(
        "clickable-div-no-role",
        "a11y",
        "warning",
        8,
        re.compile(r"<(?:div|span)\b[^>]*\bonclick\s*=", re.IGNORECASE),
        "Кликабельный `<div>`/`<span>` вместо семантической `<button>`.",
        "Используйте `<button type=\"button\">` или добавьте `role=\"button\"` и `tabindex=\"0\"`.",
    ),
    SlopRule(
        "viewport-trap-h-screen",
        "layout",
        "info",
        4,
        re.compile(r"\bheight\s*:\s*100vh\s*;|\bh-screen\b", re.IGNORECASE),
        "Жёсткая высота `100vh` / `h-screen` может обрезать контент на мобильных и при 200% масштабе.",
        "Используйте `min-height: 100dvh` (`min-h-dvh`), чтобы экран не обрезался.",
    ),
    SlopRule(
        "glassmorphism-overuse",
        "visual",
        "info",
        5,
        re.compile(r"backdrop-filter\s*:\s*blur\(", re.IGNORECASE),
        "Декоративный blur-эффект может снижать контраст текста и производительность.",
        "Проверьте контраст >= 4.5:1 и оставьте полупрозрачность только у верхних оверлеев.",
    ),
    SlopRule(
        "silent-empty-catch",
        "ux",
        "warning",
        8,
        re.compile(r"catch\s*\([^)]*\)\s*\{\s*(?://[^\n]*)?\s*\}"),
        "Пустой `catch {}` молча проглатывает сбой загрузки или сохранения.",
        "Покажите пользователю понятный статус ошибки в UI и кнопку повтора.",
    ),
    SlopRule(
        "inline-style-bloat",
        "structure",
        "info",
        4,
        re.compile(r'style=["\'][^"\']{110,}["\']'),
        "Длинный inline `style=\"...\"` вместо общих CSS-токенов.",
        "Вынесите повторяющиеся стили в CSS-переменные и классы.",
    ),
    SlopRule(
        "tailwind-indigo-pill-cliche",
        "visual",
        "info",
        5,
        re.compile(r"\b(?:bg-gradient-to-[trbl]{1,2}\s+from-(?:indigo|purple|violet)-|shadow-purple-|ring-purple-)", re.IGNORECASE),
        "Типовые классы «шаблонного ИИ-лендинга» (purple gradient + glow).",
        "Перейдите на нейтральную сетку поверхности и ясную цветовую иерархию.",
    ),
)


def audit_code(source: str, filename: str = "index.html") -> list[dict[str, Any]]:
    """Проверить один исходный UI-файл на признаки шаблонного ИИ-дизайна."""
    text = str(source or "")
    if not text.strip():
        return []
    findings: list[dict[str, Any]] = []
    lines = text.splitlines()
    has_focus_visible = ":focus-visible" in text

    for idx, line in enumerate(lines, 1):
        for rule in _RULES:
            if rule.rule_id == "missing-focus-ring" and has_focus_visible:
                continue
            m = rule.pattern.search(line)
            if m:
                if rule.rule_id == "clickable-div-no-role" and ("role=" in line or "tabindex=" in line):
                    continue
                findings.append({
                    "rule_id": rule.rule_id,
                    "category": rule.category,
                    "severity": rule.severity,
                    "penalty": rule.penalty,
                    "file": filename,
                    "line": idx,
                    "match": m.group(0)[:80],
                    "message": rule.message,
                    "fix_hint": rule.fix_hint,
                })

    # Проверка многострочного silent-empty-catch
    if not any(f["rule_id"] == "silent-empty-catch" for f in findings):
        m_catch = re.search(r"catch\s*\([^)]*\)\s*\{\s*\}", text)
        if m_catch:
            ln = text[: m_catch.start()].count("\n") + 1
            findings.append({
                "rule_id": "silent-empty-catch",
                "category": "ux",
                "severity": "warning",
                "penalty": 8,
                "file": filename,
                "line": ln,
                "match": m_catch.group(0)[:60],
                "message": "Пустой catch молча скрывает ошибку от пользователя.",
                "fix_hint": "Выведите понятное сообщение об ошибке и кнопку «Повторить».",
            })

    # Проверка: HTML с fetch(), но без обработчика ошибок
    if filename.lower().endswith((".js", ".ts", ".jsx", ".tsx", ".html")) and "fetch(" in text:
        if ".catch(" not in text and "try {" not in text and "try{" not in text:
            findings.append({
                "rule_id": "fetch-without-error-handling",
                "category": "ux",
                "severity": "warning",
                "penalty": 8,
                "file": filename,
                "line": 1,
                "match": "fetch(...)",
                "message": "Запрос `fetch()` не защищён обработкой ошибок — при сбое экран останется пустым.",
                "fix_hint": "Добавьте `try/catch` и понятное сообщение при ошибке сети.",
            })

    return findings


def audit_bundle(files_or_dir: dict[str, str] | str | Path) -> dict[str, Any]:
    """Провести комплексную диагностику папки проекта или словаря файлов."""
    bundle: dict[str, str] = {}
    if isinstance(files_or_dir, (str, Path)):
        root = Path(files_or_dir).resolve()
        if root.is_file():
            bundle[root.name] = root.read_text(encoding="utf-8", errors="ignore")
        elif root.is_dir():
            for p in sorted(root.rglob("*")):
                if any(part in {".git", ".venv", "node_modules", "__pycache__", ".history"} for part in p.parts):
                    continue
                if p.is_file() and p.suffix.lower() in UI_FILE_EXTS and p.stat().st_size <= 512_000:
                    rel = str(p.relative_to(root)).replace("\\", "/")
                    bundle[rel] = p.read_text(encoding="utf-8", errors="ignore")
    elif isinstance(files_or_dir, dict):
        bundle = {str(k): str(v or "") for k, v in files_or_dir.items()}

    all_findings: list[dict[str, Any]] = []
    for fname, src in bundle.items():
        all_findings.extend(audit_code(src, filename=fname))

    # Не штрафуем многократно сверх меры за один и тот же rule_id в одном бандле
    seen_penalty: dict[str, int] = {}
    total_penalty = 0
    for f in all_findings:
        rid = f["rule_id"]
        cnt = seen_penalty.get(rid, 0)
        seen_penalty[rid] = cnt + 1
        if cnt < 2:
            total_penalty += int(f.get("penalty") or 5)

    score = max(0, min(100, 100 - total_penalty))
    if score >= 85 and not any(f["severity"] == "critical" for f in all_findings):
        diagnosis = "healthy"
    elif score >= 60:
        diagnosis = "light"
    else:
        diagnosis = "heavy"

    summary_hints = []
    seen_r = set()
    for f in all_findings:
        if f["rule_id"] not in seen_r:
            seen_r.add(f["rule_id"])
            summary_hints.append(f"• [{f['severity']}] {f['file']}:{f['line']} — {f['message']} → {f['fix_hint']}")

    return {
        "ok": True,
        "files_checked": sorted(bundle.keys()),
        "score": score,
        "diagnosis": diagnosis,
        "findings_count": len(all_findings),
        "findings": all_findings[:80],
        "summary_hints": summary_hints[:12],
    }


def autofix_bundle(
    files: dict[str, str],
    *,
    style_profile: str = "native-desktop",
) -> tuple[dict[str, str], list[str]]:
    """Безопасное точечное лечение очевидного AI-слопа без поломки кода/ID/обработчиков."""
    prof = STYLE_PROFILES.get(style_profile, STYLE_PROFILES["native-desktop"])
    fixed: dict[str, str] = {}
    changes: list[str] = []

    for fname, src in files.items():
        out = str(src or "")
        low_fn = fname.lower()

        if low_fn.endswith((".css", ".scss", ".html", ".htm")):
            # 1. Замена фиолетово-розового AI-градиента на спокойный surface/accent
            grad_re = re.compile(
                r"linear-gradient\([^)]*(?:#6366f1|#667eea|#7c3aed|#764ba2|#8b5cf6|#a855f7|#9333ea|purple|violet)[^)]*(?:#ec4899|#f43f5e|#3b82f6|#764ba2|#a855f7|pink|fuchsia|magenta)[^)]*\)",
                re.IGNORECASE,
            )
            if grad_re.search(out):
                out = grad_re.sub(prof["accent"], out)
                changes.append(f"{fname}: заменён шаблонный фиолетово-розовый градиент на акцент {prof['accent']}")

            # 2. Добавляем :focus-visible, если отключён outline или есть интерактив без фокус-стиля
            needs_focus = bool(
                re.search(r"outline\s*:\s*(?:none|0)\s*;?", out, re.IGNORECASE)
                or (low_fn.endswith((".html", ".htm")) and re.search(r"<(?:button|input|a)\b", out, re.IGNORECASE) and "</style>" in out)
            )
            if needs_focus and ":focus-visible" not in out:
                focus_rule = f"\n:focus-visible {{ outline: 2px solid {prof['accent']}; outline-offset: 2px; }}\n"
                if low_fn.endswith(".css"):
                    out = out + focus_rule
                elif "</style>" in out:
                    out = out.replace("</style>", focus_rule + "</style>", 1)
                changes.append(f"{fname}: добавлен доступный индикатор фокуса :focus-visible")

            # 3. 100vh -> 100dvh
            if re.search(r"height\s*:\s*100vh", out, re.IGNORECASE):
                out = re.sub(r"\bheight\s*:\s*100vh", "min-height: 100dvh", out, flags=re.IGNORECASE)
                changes.append(f"{fname}: 100vh заменён на безопасный min-height: 100dvh")

        if low_fn.endswith((".html", ".htm", ".jsx", ".tsx", ".vue", ".svelte")):
            # 4. Убираем декоративные спам-эмодзи из заголовков/кнопок
            new_out = re.sub(r"\s*(?:🚀|✨|👋|💎)\s*", " ", out)
            if new_out != out:
                out = new_out
                changes.append(f"{fname}: удалены декоративные эмодзи-штампы (🚀/✨/👋)")

            # 5. Заменяем пустые фразы "Oops! Something went wrong" на информативные
            if re.search(r"Oops!\s*Something went wrong", out, re.IGNORECASE):
                out = re.sub(
                    r"Oops!\s*Something went wrong\.?",
                    "Не удалось выполнить запрос. Проверьте подключение и попробуйте снова.",
                    out,
                    flags=re.IGNORECASE,
                )
                changes.append(f"{fname}: заменено безликое 'Oops! Something went wrong'")

            # 6. Заменяем AI-promo заголовки вроде "Welcome back, Alex!"
            if re.search(r"Welcome back,\s*(?:Alex|User)!?", out, re.IGNORECASE):
                out = re.sub(
                    r"Welcome back,\s*(?:Alex|User)!?",
                    "Рабочая панель",
                    out,
                    flags=re.IGNORECASE,
                )
                changes.append(f"{fname}: убран шаблон 'Welcome back, Alex!'")

        fixed[fname] = out

    return fixed, changes


def build_clean_ui_directive(style_profile: str = "native-desktop") -> str:
    """Короткая дизайн-директива для встраивания в системный промпт генератора UI."""
    prof = STYLE_PROFILES.get(style_profile, STYLE_PROFILES["native-desktop"])
    return (
        f"Чистый продуктовый UI ({prof['title']}: bg={prof['bg']}, surface={prof['surface']}, "
        f"fg={prof['fg']}, accent={prof['accent']}). "
        "ЗАПРЕЩЕНО: фиолетово-розовые AI-градиенты, эмодзи-иконки в кнопках (🚀/✨), "
        "выдуманная статистика (99.9%/10x Faster/Trusted by 10,000+), 'Welcome back!', "
        "'Lorem ipsum', `outline: none` без `:focus-visible`, пустые catch{} без сообщения пользователю. "
        f"Принцип: {prof['guidance']}"
    )

"""Иконки UI Ной — встроенные векторные SVG-иконки линейного стиля.

Внешние ресурсы в интерфейсе НЕ используются: все иконки — встроенные
SVG-строки, которые рендерятся через PySide6.QtSvg.QSvgRenderer в
QPixmap. Без PySide6 модуль импортируется безбоязненно (иконки
доступны как SVG-текст).

Преимущества встроенных линейных SVG-иконок:
  • чёткие на любом масштабе (SVG — вектор);
  • интуитивно узнаваемые (акцент на форму, не на деталь);
  • одинаковые вес и визуальный ритм по всему интерфейсу;
  • адаптивны к цвету фона (stroke = currentColor).
"""

# ---------------------------------------------- набор иконок (24×24, stroke)
# stroke="currentColor" — иконка адаптируется под цвет текста UI.
_ICONS = {
    # ── навигация
    "home": ('<path d="M3 9.5 12 3l9 6.5"/><path d="M5 10v10h14V10"/>'
             '<path d="M9.5 20v-6h5v6"/>'),
    "chat": ('<path d="M21 12a8 8 0 0 1-11.6 7.1L4 21l1.9-5.4A8 8 0 1 1 21 12Z"/>'),
    "bell": ('<path d="M18 8a6 6 0 0 0-12 0c0 7-3 9-3 9h18s-3-2-3-9"/>'
             '<path d="M13.7 21a2 2 0 0 1-3.4 0"/>'),
    "zap": ('<path d="M13 2 4 14h7l-1 8 9-12h-7l1-8Z"/>'),
    "clock": ('<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>'),
    "users": ('<circle cx="9" cy="8" r="3.5"/><path d="M3.5 20a5.5 5.5 0 0 1 11 0"/>'
              '<path d="M16 5.5a3 3 0 0 1 0 5.8"/><path d="M17 14.5a5.5 5.5 0 0 1 3.5 5.1"/>'),
    "memory": ('<rect x="4" y="5" width="16" height="15" rx="2"/>'
               '<path d="M8 3v4M16 3v4M4 10h16"/><path d="M8 14.5h.01M12 14.5h.01"/>'),
    "contact": ('<rect x="4" y="3" width="16" height="18" rx="2"/>'
                '<circle cx="12" cy="10" r="3"/><path d="M8.5 17a3.5 3.5 0 0 1 7 0"/>'),
    "puzzle": ('<path d="M9 4a2 2 0 1 1 4 0v2h3a1 1 0 0 1 1 1v3h-2a2 2 0 1 0 0 4h2v3a1 1 0 0 1-1 1h-3v-2a2 2 0 1 0-4 0v2H6a1 1 0 0 1-1-1v-3H3a2 2 0 1 1 0-4h2V7a1 1 0 0 1 1-1h3V4Z"/>'),
    "folder": ('<path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V7Z"/>'),
    "monitor": ('<rect x="3" y="4" width="18" height="13" rx="2"/>'
                '<path d="M8 21h8M12 17v4"/>'),
    "journal": ('<path d="M6 3h9a2 2 0 0 1 2 2v16a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2Z"/>'
                '<path d="M17 3v18M8 8h7M8 12h7"/>'),
    "settings": ('<circle cx="12" cy="12" r="3"/>'
                 '<path d="M19.4 15a1.6 1.6 0 0 0 .3 1.8l.1.1a2 2 0 1 1-2.8 2.8l-.1-.1a1.6 1.6 0 0 0-2.7 1.1V21a2 2 0 1 1-4 0v-.1a1.6 1.6 0 0 0-2.7-1.1l-.1.1a2 2 0 1 1-2.8-2.8l.1-.1a1.6 1.6 0 0 0-1.1-2.7H3a2 2 0 1 1 0-4h.1a1.6 1.6 0 0 0 1.1-2.7l-.1-.1a2 2 0 1 1 2.8-2.8l.1.1a1.6 1.6 0 0 0 1.8.3H9a1.6 1.6 0 0 0 1-1.5V3a2 2 0 1 1 4 0v.1a1.6 1.6 0 0 0 2.7 1.1l.1-.1a2 2 0 1 1 2.8 2.8l-.1.1a1.6 1.6 0 0 0-.3 1.8V9a1.6 1.6 0 0 0 1.5 1H21a2 2 0 1 1 0 4h-.1a1.6 1.6 0 0 0-1.5 1Z"/>'),
    "brain": ('<path d="M9.5 4a2.5 2.5 0 0 0-2.5 2.5A2.5 2.5 0 0 0 5 9a2.5 2.5 0 0 0 .5 4.5A2.5 2.5 0 0 0 9 18a2 2 0 0 0 3-1.7V5.7A2 2 0 0 0 9.5 4Z"/>'
              '<path d="M14.5 4A2.5 2.5 0 0 1 17 6.5 2.5 2.5 0 0 1 19 9a2.5 2.5 0 0 1-.5 4.5A2.5 2.5 0 0 1 15 18a2 2 0 0 1-3-1.7V5.7A2 2 0 0 1 14.5 4Z"/>'),
    # ── быстрые действия
    "message": ('<path d="M21 11.5a8.5 8.5 0 0 1-12.5 7.5L3 21l2-5.5A8.5 8.5 0 1 1 21 11.5Z"/>'),
    "camera": ('<path d="M3 8a2 2 0 0 1 2-2h2.5l1.5-2.5h6L15.5 6H19a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2Z"/>'
               '<circle cx="12" cy="12.5" r="3.5"/>'),
    "eye": ('<path d="M2.5 12S6 5.5 12 5.5 21.5 12 21.5 12 18 18.5 12 18.5 2.5 12 2.5 12Z"/>'
            '<circle cx="12" cy="12" r="3"/>'),
    "lock": ('<rect x="4.5" y="10" width="15" height="10" rx="2"/>'
             '<path d="M8 10V7a4 4 0 0 1 8 0v3"/>'),
    "moon": ('<path d="M20 14.5A8.5 8.5 0 0 1 9.5 4a8.5 8.5 0 1 0 10.5 10.5Z"/>'),
    "globe": ('<circle cx="12" cy="12" r="9"/>'
              '<path d="M3.5 9.5h17M3.5 14.5h17M12 3c2.5 2.5 3.8 5.6 3.8 9S14.5 18.5 12 21c-2.5-2.5-3.8-5.6-3.8-9S9.5 5.5 12 3Z"/>'),
    "refresh": ('<path d="M20 11a8 8 0 0 0-13.7-4.7L4 8"/><path d="M4 4v4h4"/>'
                '<path d="M4 13a8 8 0 0 0 13.7 4.7L20 16"/><path d="M20 20v-4h-4"/>'),
    "list": ('<path d="M8 6h13M8 12h13M8 18h13"/><path d="M3.5 6h.01M3.5 12h.01M3.5 18h.01"/>'),
    "send": ('<path d="M21 3 10.5 13.5M21 3l-7 18-3.5-7.5L3 9.5Z"/>'),
    "paperclip": ('<path d="M20.5 11.5 12 20a4.5 4.5 0 0 1-6.4-6.4l8-8a3 3 0 0 1 4.3 4.3l-8 8a1.5 1.5 0 0 1-2.2-2.2l7.3-7.3"/>'),
    "sparkle": ('<path d="M12 3.5 13.7 9 19 10.7 13.7 12.4 12 18l-1.7-5.6L5 10.7 10.3 9 12 3.5Z"/>'
                '<path d="M18.5 16.5 19 18l1.5.5L19 19l-.5 1.5L18 19l-1.5-.5L18 18l.5-1.5Z"/>'),
    "database": ('<ellipse cx="12" cy="5.5" rx="7.5" ry="3"/>'
                 '<path d="M4.5 5.5v13c0 1.7 3.4 3 7.5 3s7.5-1.3 7.5-3v-13"/>'
                 '<path d="M4.5 12c0 1.7 3.4 3 7.5 3s7.5-1.3 7.5-3"/>'),
    "image": ('<rect x="3" y="4" width="18" height="16" rx="2"/>'
              '<circle cx="8.5" cy="9.5" r="1.8"/><path d="M4 17.5 9.5 13l3.5 3 3-3 4 4"/>'),
    "film": ('<rect x="3" y="4" width="18" height="16" rx="2"/>'
             '<path d="M7 4v16M17 4v16M3 9.5h4M3 14.5h4M17 9.5h4M17 14.5h4"/>'),
    "search": ('<circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/>'),
    "check": ('<path d="m5 12.5 4.5 4.5L19 7"/>'),
    "warning": ('<path d="M12 3.5 22 20H2L12 3.5Z"/><path d="M12 10v4.5M12 17.5h.01"/>'),
    "info": ('<circle cx="12" cy="12" r="9"/><path d="M12 11v5M12 8h.01"/>'),
    "shield": ('<path d="M12 3 4.5 6v6c0 4.5 3.2 7.7 7.5 9 4.3-1.3 7.5-4.5 7.5-9V6L12 3Z"/>'
               '<path d="m9 12 2 2 4-4"/>'),
    "lifebuoy": ('<circle cx="12" cy="12" r="9"/><circle cx="12" cy="12" r="4"/>'
                 '<path d="m4.9 4.9 4.2 4.2M14.9 14.9l4.2 4.2M14.9 9.1l4.2-4.2M4.9 19.1l4.2-4.2"/>'),
    "terminal": ('<rect x="3" y="4" width="18" height="16" rx="2"/>'
                 '<path d="m7 9 3 3-3 3M13 15h4"/>'),
    "cloud": ('<path d="M17.5 18a4 4 0 0 0 0-8 6 6 0 0 0-11.6 1.6A3.8 3.8 0 0 0 6.5 18h11Z"/>'),
    "wand": ('<path d="M15 4V2M15 10V8M9.5 4h-1.5M19.5 4h-1.5"/>'
             '<path d="M5 19 15 9M14.5 4.5 19.5 9.5"/>'),
    "code": ('<path d="m8 8-4 4 4 4M16 8l4 4-4 4M14 5l-4 14"/>'),
    "inbox": ('<path d="M3 12.5h5l1 2.5h6l1-2.5h5"/>'
              '<path d="M5.5 5.5 3 12.5v6h18v-6l-2.5-7a2 2 0 0 0-1.9-1.4H7.4a2 2 0 0 0-1.9 1.4Z"/>'),
    "star": ('<path d="m12 3.5 2.6 5.3 5.9.9-4.3 4.1 1 5.8L12 17l-5.2 2.6 1-5.8L3.5 9.7l5.9-.9L12 3.5Z"/>'),
    "play": ('<path d="M8 5.5v13l11-6.5-11-6.5Z"/>'),
    "stop": ('<rect x="6" y="6" width="12" height="12" rx="2"/>'),
    "mic": ('<rect x="9" y="3" width="6" height="11" rx="3"/>'
            '<path d="M5 11a7 7 0 0 0 14 0"/><path d="M12 18v3M9 21h6"/>'),
    "volume": ('<path d="M11 5 6 9H3v6h3l5 4V5Z"/>'
               '<path d="M15.5 8.5a5 5 0 0 1 0 7"/><path d="M18.5 5.5a9 9 0 0 1 0 13"/>'),
    "arrow-left": ('<path d="M19 12H5m6-6-6 6 6 6"/>'),
    "arrow-right": ('<path d="M5 12h14M13 6l6 6-6 6"/>'),
    "chevron-up": ('<path d="m6 15 6-6 6 6"/>'),
    "window-minimize": ('<path d="M5 12h14"/>'),
    "window-maximize": ('<rect x="5" y="5" width="14" height="14" rx="1"/>'),
    "chevron-down": ('<path d="m6 9 6 6 6-6"/>'),
    # ── Островок и системные контролы
    "pin": ('<path d="M12 17v5"/><path d="M9 4h6l-1 6 3 3v2H7v-2l3-3-1-6Z"/>'),
    "command": ('<path d="M9 9h6v6H9z"/>'
                '<path d="M9 9V6.5a2.5 2.5 0 1 0-2.5 2.5H9Z"/>'
                '<path d="M15 9V6.5a2.5 2.5 0 1 1 2.5 2.5H15Z"/>'
                '<path d="M9 15v2.5a2.5 2.5 0 1 1-2.5-2.5H9Z"/>'
                '<path d="M15 15v2.5a2.5 2.5 0 1 0 2.5-2.5H15Z"/>'),
    "shelf": ('<path d="M4 13h4l1.5 2.5h5L16 13h4"/>'
              '<path d="M5.5 6h13L20 13v5a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2v-5Z"/>'
              '<path d="M8 9.5h8"/>'),
    "timer": ('<circle cx="12" cy="13.5" r="7.5"/>'
              '<path d="M12 10v3.5l2.5 1.5"/>'
              '<path d="M9.5 3h5M12 3v3M17.5 7.5l1.5-1.5"/>'),
    "pomodoro": ('<circle cx="12" cy="13.5" r="7.2"/>'
                 '<path d="M12 6.3V4M9.5 5.2c1.2-.8 3.8-.8 5 0"/>'
                 '<path d="M12 10v3.5l2.2 1.4"/>'),
    "coffee": ('<path d="M4 9.5h12v5.5a5 5 0 0 1-5 5H9a5 5 0 0 1-5-5V9.5Z"/>'
               '<path d="M16 11h2a2.5 2.5 0 0 1 0 5h-2"/>'
               '<path d="M7.5 4.5v2M10.5 4v2.5M13.5 4.5v2"/>'),
    "pipette": ('<path d="m14.5 4.5 5 5-1.8 1.8-5-5Z"/>'
                '<path d="m13.5 7.5-7.8 7.8-.7 3.7 3.7-.7 7.8-7.8"/>'
                '<path d="M11 6.5 17.5 13"/>'),
    "dictate": ('<path d="M4 12v0M7.5 8.5v7M11 5.5v13M14.5 8v8M18 10v4M21 12v0"/>'),
    "translate": ('<path d="M4 6h9M8.5 4v2M11 6c-.6 3.5-2.7 6.3-6 8"/>'
                  '<path d="M6.5 9.5c1.2 1.8 2.8 3.1 4.8 4.2"/>'
                  '<path d="m13.5 19 3.5-8.5 3.5 8.5M14.7 16.5h4.6"/>'),
    "chart": ('<rect x="3" y="4" width="18" height="16" rx="2.5"/>'
              '<path d="m6.5 14.5 3.2-3.5 3 2.5 4.8-5.5"/>'),
    "clipboard": ('<rect x="5" y="5" width="14" height="16" rx="2"/>'
                  '<path d="M9 3.5h6v3H9z"/><path d="M8.5 11h7M8.5 15h5"/>'),
    "copy": ('<rect x="9" y="9" width="11" height="11" rx="2"/>'
             '<path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"/>'),
    "skip-back": ('<path d="M6 6v12"/><path d="M18 6.5 9.5 12 18 17.5V6.5Z"/>'),
    "play-pause": ('<path d="M5 6.5 12 12 5 17.5V6.5Z"/>'
                   '<path d="M15 6.5v11M19 6.5v11"/>'),
    "skip-next": ('<path d="M18 6v12"/><path d="M6 6.5 14.5 12 6 17.5V6.5Z"/>'),
    "close": ('<path d="m6 6 12 12M18 6 6 18"/>'),
    "broom": ('<path d="M15 4 9.5 12.5"/>'
              '<path d="M5 13.5h9l2 6.5H3l2-6.5Z"/>'
              '<path d="M7.5 17v3M11.5 17v3"/>'),
    "sun-down": ('<circle cx="10" cy="12" r="3.5"/>'
                 '<path d="M10 4.5v1.5M10 18v1.5M2.5 12H4M4.7 6.7l1.1 1.1M4.7 17.3l1.1-1.1"/>'
                 '<path d="M16 12h5.5"/>'),
    "sun-up": ('<circle cx="9.5" cy="12" r="3.5"/>'
               '<path d="M9.5 4.5v1.5M9.5 18v1.5M2 12h1.5M4.2 6.7l1.1 1.1M4.2 17.3l1.1-1.1"/>'
               '<path d="M15.5 12H21M18.25 9.25v5.5"/>'),
    "volume-down": ('<path d="M10 5.5 5.5 9.5H3v5h2.5l4.5 4V5.5Z"/>'
                    '<path d="M14 12h6"/>'),
    "volume-up": ('<path d="M10 5.5 5.5 9.5H3v5h2.5l4.5 4V5.5Z"/>'
                  '<path d="M14 9.5a3.5 3.5 0 0 1 0 5M17 7a7 7 0 0 1 0 10"/>'),
    "phone": ('<rect x="7" y="2.5" width="10" height="19" rx="2.2"/>'
              '<path d="M11 18.5h2"/>'),
    "plus": ('<path d="M12 5v14M5 12h14"/>'),
    "reset": ('<path d="M4.5 11.5A7.5 7.5 0 1 1 7 17.5"/><path d="M4.5 6.5v5h5"/>'),
    "help": ('<circle cx="12" cy="12" r="9"/>'
             '<path d="M9.5 9.2a2.6 2.6 0 0 1 5 .8c0 1.6-2.5 2-2.5 3.5"/>'
             '<path d="M12 16.8h.01"/>'),
    "park": ('<path d="M6 4h12a1 1 0 0 1 1 1v15l-7-4-7 4V5a1 1 0 0 1 1-1Z"/>'),
    "video": ('<rect x="3" y="6.5" width="13" height="11" rx="2"/>'
              '<path d="m16 10 5-2.5v9L16 14Z"/>'),
}


_FOLLOWUP_PREFIXES = {
    "💡": "sparkle", "⚡": "zap", "📋": "clipboard", "🧪": "code",
    "🔍": "search", "🔎": "search", "✨": "sparkle", "📊": "chart",
    "🧹": "broom", "🛡": "shield", "📝": "list", "⏰": "clock",
    "🎯": "check", "🌐": "translate", "📌": "park",
}


def followup_label(label: str) -> tuple[str, str | None]:
    """Adapt a legacy follow-up prefix to a font-independent SVG icon."""
    label = label.strip()
    prefix, _, text = label.partition(" ")
    icon = _FOLLOWUP_PREFIXES.get(prefix.rstrip("\ufe0f"))
    return (text.strip(), icon) if icon and text.strip() else (label, None)


def svg(name: str, size: int = 24, color: str = "currentColor") -> str:
    """Вернуть SVG-строку иконки `name` размером size×size."""
    paths = _ICONS.get(name)
    if paths is None:
        # unknown icon — прозрачный placeholder, чтобы UI не сломался
        return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{size}" '
                f'height="{size}" viewBox="0 0 24 24" fill="none">'
                f'<circle cx="12" cy="12" r="9" stroke="{color}" '
                f'stroke-width="1.6" stroke-dasharray="3 3"/></svg>')
    # добавляем stroke-атрибуты к каждому тегу (stroke=currentColor,
    # thin 1.7 — линейный стиль 2026)
    import re as _re
    body = _re.sub(
        r"<(path|circle|rect|ellipse|line)\b",
        lambda m: (f'<{m.group(1)} stroke="{color}" stroke-width="1.7" '
                   'stroke-linecap="round" stroke-linejoin="round" fill="none"'),
        paths)
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{size}" '
            f'height="{size}" viewBox="0 0 24 24" fill="none">{body}</svg>')


def icon_names() -> list[str]:
    """Список доступных иконок."""
    return sorted(_ICONS)


def has_icon(name: str) -> bool:
    return name in _ICONS


# ---------------------------------------------- рендер в Qt (PySide6)
# v0.36.1 «Панель снова открывается»: раньше пустой холст под иконку
# заливался четырьмя нулевыми байтами через QByteArray. Свежий PySide6
# (Qt 6.7+) убрал у QPixmap.fill перегрузку с QByteArray — остались только
# QColor/QRgba64/Qt.GlobalColor/int/str. Вызов падал ValueError прямо в
# _build_sidebar, и панель умирала на старте («ФАТАЛЬНО: запуск Ной.exe —
# ValueError: 'PySide6.QtGui.QPixmap.fill' called with wrong argument
# values»). Qt.transparent понимают и старый, и новый PySide6: это цвет с
# alpha = 0, то есть тот же прозрачный холст.
def _blank_pixmap(size: int):
    """Прозрачный QPixmap size×size — совместимо со всеми PySide6 6.x."""
    from PySide6.QtCore import Qt as _Qt
    from PySide6.QtGui import QColor as _QColor, QPixmap as _QPixmap

    pixmap = _QPixmap(size, size)
    try:
        pixmap.fill(_Qt.transparent)
    except Exception:                     # экзотические сборки Qt
        pixmap.fill(_QColor(0, 0, 0, 0))
    return pixmap


def _render(name: str, size: int, color: str):
    """Общая часть qicon/qpixmap: SVG → QPixmap. None без Qt/QtSvg."""
    try:
        from PySide6.QtCore import QByteArray
        from PySide6.QtGui import QPainter
        from PySide6.QtSvg import QSvgRenderer
    except Exception:
        return None
    try:
        renderer = QSvgRenderer(QByteArray(svg(name, size, color).encode("utf-8")))
        if not renderer.isValid():
            return None
        pixmap = _blank_pixmap(size)
        painter = QPainter(pixmap)
        try:
            renderer.render(painter)
        finally:
            painter.end()
        return pixmap
    except Exception:
        # иконка — украшение: она НЕ имеет права валить запуск панели
        return None


def qicon(name: str, size: int = 22, color: str = "#e9d3f9"):
    """Сконструировать QIcon из встроенной SVG.

    Возвращает None, если PySide6/QtSvg недоступны (тест-окружение) или
    рендер иконки не удался: панель тогда просто живёт без картинки.
    """
    pixmap = _render(name, size, color)
    if pixmap is None:
        return None
    try:
        from PySide6.QtGui import QIcon
        icon = QIcon(pixmap)
        # Render again from SVG for high-DPI screens instead of enlarging
        # the 1× raster (which makes thin strokes soft and uneven).
        hidpi = _render(name, size * 2, color)
        if hidpi is not None:
            hidpi.setDevicePixelRatio(2)
            icon.addPixmap(hidpi)
        return icon
    except Exception:
        return None


def qpixmap(name: str, size: int = 22, color: str = "#e9d3f9"):
    """QPixmap из встроенной SVG (None без PySide6)."""
    return _render(name, size, color)


def qss_icon_paths() -> tuple[str, str]:
    """Сохранить SVG для QSS-контролов (галочка QCheckBox и стрелка QComboBox).

    Возвращает POSIX-пути ``(check_svg, chevron_down_svg)`` для ``url(...)``
    в Qt Style Sheet. При любой ошибке ФС возвращает пустые строки.
    """
    try:
        import tempfile
        from pathlib import Path
        d = Path(tempfile.gettempdir()) / "noah_qss_icons_v2"
        d.mkdir(parents=True, exist_ok=True)
        chk = d / "check.svg"
        chv = d / "chevron-down.svg"
        chk_svg = (
            '<svg xmlns="http://www.w3.org/2000/svg" width="16" height="16" '
            'viewBox="0 0 24 24" fill="none">'
            '<path d="m5 12.5 4.5 4.5L19 7" stroke="#ffffff" stroke-width="2.8" '
            'stroke-linecap="round" stroke-linejoin="round"/></svg>'
        )
        chv_svg = (
            '<svg xmlns="http://www.w3.org/2000/svg" width="14" height="14" '
            'viewBox="0 0 24 24" fill="none">'
            '<path d="m6 9 6 6 6-6" stroke="#e4c5fb" stroke-width="2.2" '
            'stroke-linecap="round" stroke-linejoin="round"/></svg>'
        )
        if not chk.exists() or chk.read_text(encoding="utf-8", errors="ignore") != chk_svg:
            chk.write_text(chk_svg, encoding="utf-8")
        if not chv.exists() or chv.read_text(encoding="utf-8", errors="ignore") != chv_svg:
            chv.write_text(chv_svg, encoding="utf-8")
        return chk.as_posix(), chv.as_posix()
    except Exception:
        return "", ""


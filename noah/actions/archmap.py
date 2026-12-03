"""Карта архитектуры Ноя (требование №3).

По репозиторию/описанию строит интерактивную карту архитектуры:
граф зависимостей модулей пакета `noah/` (кто что импортирует),
рендерится в SVG (интерактивно в браузере) с возможностью экспорта
PNG (если установлен cairosvg — опционально).

Действия:
  archmap_status  — safe   : доступность картографии.
  archmap_generate — confirm: построить карту архитектуры → SVG/PNG.

Анализ: парсим `import`/`from ... import` внутри noah/, строим ориентированный
граф «модуль → зависимые модули». Рендер — слоистая схема (layered),
спойлером узел-модуль, ребра — импорты. Путь для карты — data/archmap/.

Bезопасность: анализ читает только файлы внутри проекта; путь вывода
строго внутри `<DATA_DIR>/archmap/` (path-traversal защищён).
"""
import os
import re

from noah.actions import Action, register
from noah.paths import app_data_dir

_IMPORT_RE = re.compile(r"^\s*(?:from\s+([a-zA-Z0-9_\.]*)\s+import|import\s+([a-zA-Z0-9_\.]+))")
_LAYER_MAP = {
    "core": "ядро",
    "actions": "действия",
    "mind": "разум",
    "ui": "интерфейс",
    "skills": "навыки",
}


def _pkg_root() -> str:
    # actions/archmap.py -> parent actions -> parent = пакет noah
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _out_dir() -> str:
    d = os.path.join(str(app_data_dir()), "archmap")
    try:
        os.makedirs(d, exist_ok=True)
    except Exception:
        pass
    return d


def _modules() -> "dict[str, str]":
    """Все модули пакета noah: имя (a.b) -> полный путь."""
    root = _pkg_root()
    out = {}
    for dirpath, _dirs, files in os.walk(root):
        for fn in files:
            if not fn.endswith(".py") or fn.startswith("__"):
                continue
            rel = os.path.relpath(os.path.join(dirpath, fn), root)
            parts = rel[:-3].split(os.sep)
            if parts[-1] == "__init__":
                parts = parts[:-1]
            mod = ".".join(parts)
            out[mod] = os.path.join(dirpath, fn)
    return out


def _layer(mod: str) -> str:
    top = mod.split(".")[0]
    return _LAYER_MAP.get(top, "другое")


def _norm_target(target: str) -> str:
    """Нормализовать имя импортированного модуля к ключу known (без `noah.`)."""
    t = str(target or "").strip()
    if t.startswith("noah."):
        t = t[len("noah."):]
    return t


def _deps(mod: str, path: str, known: "dict[str, str]") -> "set[str]":
    deps = set()
    try:
        with open(path, encoding="utf-8", errors="ignore") as f:
            for line in f:
                m = _IMPORT_RE.match(line)
                if not m:
                    continue
                target = m.group(1) or m.group(2) or ""
                t = _norm_target(target)
                if not t:
                    continue
                for cand in (t, t.split(".")[0]):
                    if cand in known and cand != mod:
                        deps.add(cand)
                        break
    except Exception:
        pass
    return deps


def _build_graph() -> "tuple[dict[str,set[str]], dict[str,str]]":
    known = _modules()
    graph = {}
    for mod, path in known.items():
        graph[mod] = _deps(mod, path, known)
    return graph, {m: _layer(m) for m in known}


def _render_svg(graph: "dict[str,set[str]]", layers: "dict[str,str]") -> str:
    """Слоистая схема зависимостей в SVG."""
    layer_order = ["ядро", "действия", "разум", "интерфейс", "навыки", "другое"]
    by_layer: "dict[str,list[str]]" = {}
    for mod, lay in layers.items():
        by_layer.setdefault(lay, []).append(mod)

    node_x: "dict[str,tuple[int,int]]" = {}
    node_w, node_h = 210, 30
    gap_x, gap_y, pad_x, pad_y = 30, 14, 40, 60
    max_y = pad_y
    for lay in layer_order:
        mods = sorted(by_layer.get(lay, []))
        if not mods:
            continue
        # каждый слой — выровненный вверху столбец без лесенки
        col = layer_order.index(lay)
        col_y = pad_y
        for mod in mods:
            node_x[mod] = (pad_x + col * (node_w + gap_x), col_y)
            col_y += node_h + gap_y
        max_y = max(max_y, col_y)

    total_w = pad_x * 2 + len(layer_order) * node_w + (len(layer_order) - 1) * gap_x
    total_h = max_y + pad_y

    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{total_w}" height="{total_h}" '
             f'viewBox="0 0 {total_w} {total_h}" font-family="system-ui,Segoe UI,Arial,sans-serif">']
    parts.append(f'<rect x="0" y="0" width="{total_w}" height="{total_h}" fill="#0f1420"/>')
    # заголовки слоёв
    for lay in layer_order:
        col = layer_order.index(lay)
        parts.append(f'<text x="{pad_x + col * (node_w + gap_x)}" y="30" fill="#8a94a6" '
                     f'font-size="13">{lay}</text>')
    # ребра
    for mod, deps in graph.items():
        if mod not in node_x:
            continue
        x1, y1 = node_x[mod]
        for dep in deps:
            if dep not in node_x:
                continue
            x2, y2 = node_x[dep]
            parts.append(f'<line x1="{x1 + node_w}" y1="{y1 + node_h // 2}" '
                         f'x2="{x2}" y2="{y2 + node_h // 2}" stroke="#3a4658" stroke-width="1"/>')
    # узлы
    for mod, (x, y) in node_x.items():
        parts.append(f'<rect x="{x}" y="{y}" width="{node_w}" height="{node_h}" rx="6" '
                     f'fill="#1a2233" stroke="#4dabf7"/>')
        parts.append(f'<text x="{x + 10}" y="{y + node_h // 2 + 5}" fill="#e8ecf4" '
                     f'font-size="12">{mod}</text>')
    parts.append("</svg>")
    return "\n".join(parts)


def archmap_status() -> str:
    """Доступность картографии."""
    try:
        root = _pkg_root()
        mods = len(_modules())
        return (f"Карта архитектуры: доступна, пакет {root}, модулей {mods}. "
                f"Файл карты: {_out_dir()}.")
    except Exception as exc:
        return f"Карта архитектуры: ошибка — {type(exc).__name__}: {exc}"


def archmap_generate(fmt: str = "svg") -> str:
    """Построить карту архитектуры и экспортировать SVG/PNG (confirm)."""
    fmt = str(fmt or "svg").strip().lower()
    if fmt not in ("svg", "png"):
        fmt = "svg"
    try:
        graph, layers = _build_graph()
        svg = _render_svg(graph, layers)
        out = _out_dir()
        svg_path = os.path.join(out, "archmap.svg")
        with open(svg_path, "w", encoding="utf-8") as f:
            f.write(svg)
        modules = len(graph)
        edges = sum(len(v) for v in graph.values())
        if fmt == "png":
            png_path = _export_png(svg, graph=graph, layers=layers)
            if png_path:
                return (f"Карта архитектуры: готово. Модулей {modules}, "
                        f"зависимостей {edges}. SVG: {svg_path}, PNG: {png_path}.")
            return (f"Карта архитектуры: готово. Модулей {modules}, зависимостей "
                    f"{edges}. SVG: {svg_path}. PNG невозможен (нет cairosvg/Pillow).")
        return (f"Карта архитектуры: готово. Модулей {modules}, зависимостей "
                f"{edges}. SVG: {svg_path} (интерактивно в браузере).")
    except Exception as exc:
        return f"Карта архитектуры: ошибка построения — {type(exc).__name__}: {exc}"


def _load_pil_font(size: int = 12):
    from PIL import ImageFont
    for cand in (
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
        "C:/Windows/Fonts/segoeui.ttf",
        "C:/Windows/Fonts/arial.ttf",
    ):
        if os.path.isfile(cand):
            try:
                return ImageFont.truetype(cand, size=size)
            except Exception:
                pass
    return ImageFont.load_default()


def _export_png(svg: str, graph: "dict[str,set[str]] | None" = None,
                layers: "dict[str,str] | None" = None) -> str | None:
    out = os.path.join(_out_dir(), "archmap.png")
    try:
        import cairosvg  # опциональная зависимость
        cairosvg.svg2png(bytestring=svg.encode("utf-8"), write_to=out)
        return out
    except Exception:
        pass
    # Резервный чистый рендер через Pillow (без внешних C-зависимостей cairo)
    if graph is None or layers is None:
        return None
    try:
        from PIL import Image, ImageDraw
        layer_order = ["ядро", "действия", "разум", "интерфейс", "навыки", "другое"]
        by_layer: "dict[str,list[str]]" = {}
        for mod, lay in layers.items():
            by_layer.setdefault(lay, []).append(mod)
        node_x: "dict[str,tuple[int,int]]" = {}
        node_w, node_h = 210, 30
        gap_x, gap_y, pad_x, pad_y = 30, 14, 40, 56
        max_y = pad_y
        for lay in layer_order:
            mods = sorted(by_layer.get(lay, []))
            if not mods:
                continue
            col = layer_order.index(lay)
            col_y = pad_y
            for mod in mods:
                node_x[mod] = (pad_x + col * (node_w + gap_x), col_y)
                col_y += node_h + gap_y
            max_y = max(max_y, col_y)
        total_w = pad_x * 2 + len(layer_order) * node_w + (len(layer_order) - 1) * gap_x
        total_h = max(320, max_y + pad_y)
        img = Image.new("RGB", (total_w, total_h), "#0f1420")
        draw = ImageDraw.Draw(img)
        font_hdr = _load_pil_font(14)
        font_node = _load_pil_font(12)
        for lay in layer_order:
            col = layer_order.index(lay)
            draw.text((pad_x + col * (node_w + gap_x), 20), lay, fill="#94a3b8", font=font_hdr)
        for mod, deps in graph.items():
            if mod not in node_x:
                continue
            x1, y1 = node_x[mod]
            for dep in deps:
                if dep not in node_x:
                    continue
                x2, y2 = node_x[dep]
                draw.line((x1 + node_w, y1 + node_h // 2, x2, y2 + node_h // 2),
                          fill="#3a4658", width=1)
        for mod, (x, y) in node_x.items():
            draw.rounded_rectangle((x, y, x + node_w, y + node_h), radius=6,
                                   fill="#1a2233", outline="#4dabf7")
            draw.text((x + 10, y + 8), mod[:28], fill="#e8ecf4", font=font_node)
        img.save(out, "PNG")
        return out
    except Exception:
        return None


register(Action(
    name="archmap_status",
    description="Проверить доступность картографии архитектуры.",
    parameters={"type": "object", "properties": {}, "required": []},
    risk="safe",
    func=archmap_status,
))

register(Action(
    name="archmap_generate",
    description="Построить архитектурную карту Ноя и экспортировать SVG/PNG (требует подтверждения).",
    parameters={
        "type": "object",
        "properties": {"fmt": {"type": "string", "description": "Формат: svg или png.", "default": "svg"}},
        "required": [],
    },
    risk="confirm",
    func=archmap_generate,
))

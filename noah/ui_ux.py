"""Адаптер дизайн-интеллекта UI/UX Pro Max для Ноя (nextlevelbuilder/ui-ux-pro-max-skill, MIT).

Загружает локальную базу знаний из ``docs/skills/ui-ux-pro-max/`` без
обращения в интернет и без сторонних зависимостей (только Python stdlib):
80 стилей, 194 палитры и профиля UI-решений, 74 пары шрифтов,
141 UX-правило, 25 типов графиков и 23 стека (включая PySide6-QSS, HTML-Tailwind, React, Three.js).
"""
from __future__ import annotations

import importlib.util
import sys
import threading
from pathlib import Path
from typing import Any

from noah import BASE_DIR, RESOURCE_DIR

_LOAD_LOCK = threading.Lock()
_CACHED_MODS: dict[str, Any] | None = None


def ui_ux_root() -> Path:
    """Найти каталог ``docs/skills/ui-ux-pro-max`` в исходниках или frozen-сборке."""
    for base in (RESOURCE_DIR, BASE_DIR):
        cand = Path(base) / "docs" / "skills" / "ui-ux-pro-max"
        if (cand / "scripts" / "design_system.py").is_file() and (cand / "data" / "styles.csv").is_file():
            return cand
    return Path(BASE_DIR) / "docs" / "skills" / "ui-ux-pro-max"


def ui_ux_ready() -> bool:
    root = ui_ux_root()
    return (
        (root / "scripts" / "core.py").is_file()
        and (root / "scripts" / "design_system.py").is_file()
        and (root / "data" / "styles.csv").is_file()
    )


def _load_modules() -> dict[str, Any]:
    """Безопасно загрузить модули ui-ux-pro-max без загрязнения глобального sys.modules."""
    global _CACHED_MODS
    if _CACHED_MODS is not None:
        return _CACHED_MODS

    with _LOAD_LOCK:
        if _CACHED_MODS is not None:
            return _CACHED_MODS

        root = ui_ux_root()
        sdir = root / "scripts"
        if not (sdir / "design_system.py").is_file():
            raise FileNotFoundError(f"Навык ui-ux-pro-max не найден в {root}")

        names = ("core", "reasoning_contract", "preview", "design_system")
        saved_modules = {n: sys.modules.get(n) for n in names}
        saved_path = list(sys.path)
        loaded: dict[str, Any] = {}
        try:
            if str(sdir) not in sys.path:
                sys.path.insert(0, str(sdir))
            for mod_name in names:
                fpath = sdir / f"{mod_name}.py"
                if not fpath.is_file():
                    continue
                spec = importlib.util.spec_from_file_location(mod_name, str(fpath))
                if spec is None or spec.loader is None:
                    continue
                mod = importlib.util.module_from_spec(spec)
                sys.modules[mod_name] = mod
                spec.loader.exec_module(mod)
                loaded[mod_name] = mod
        finally:
            sys.path[:] = saved_path
            for n, prev in saved_modules.items():
                if prev is None:
                    sys.modules.pop(n, None)
                else:
                    sys.modules[n] = prev

        _CACHED_MODS = loaded
        return loaded


def status() -> dict[str, Any]:
    root = ui_ux_root()
    ready = ui_ux_ready()
    domains: list[str] = []
    stacks: list[str] = []
    if ready:
        try:
            mods = _load_modules()
            core = mods["core"]
            domains = sorted(getattr(core, "CSV_CONFIG", {}).keys())
            stacks = list(getattr(core, "AVAILABLE_STACKS", []))
        except Exception:
            pass
    return {
        "ready": ready,
        "skill_dir": str(root),
        "domains": domains,
        "stacks": stacks,
    }


def search_guidelines(
    query: str,
    *,
    domain: str = "",
    stack: str = "",
    max_results: int = 3,
) -> dict[str, Any]:
    """Поиск по домену (style/color/ux/typography/chart/landing/icons/...) или стеку."""
    if not ui_ux_ready():
        return {"ok": False, "error": "Каталог ui-ux-pro-max недоступен."}
    mods = _load_modules()
    core = mods["core"]
    limit = max(1, min(20, int(max_results or 3)))
    if stack:
        return {"ok": True, **core.search_stack(str(query or ""), str(stack), limit)}
    dom = str(domain or "").strip() or None
    return {"ok": True, **core.search(str(query or ""), dom, limit)}


def build_design_system(
    query: str,
    *,
    project_name: str = "NoahApp",
    stack: str = "",
    tokens: str = "css",
    output_format: str = "markdown",
    variance: int | None = None,
    motion: int | None = None,
    density: int | None = None,
) -> dict[str, Any]:
    """Сгенерировать полную дизайн-систему, палитру, типографику, UX-правила и CSS/DTCG токены."""
    if not ui_ux_ready():
        return {"ok": False, "error": "Каталог ui-ux-pro-max недоступен."}

    mods = _load_modules()
    ds_mod = mods["design_system"]
    core = mods["core"]
    tok = str(tokens or "").strip().lower()
    token_fmt = tok if tok in ("css", "dtcg") else None
    fmt = "markdown" if str(output_format or "markdown").lower() == "markdown" else "ascii"

    res = ds_mod.generate_design_system(
        str(query or "modern SaaS web dashboard"),
        str(project_name or "NoahApp"),
        output_format=fmt,
        variance=variance,
        motion=motion,
        density=density,
        token_format=token_fmt,
    )
    ds = res.get("design_system") or {}

    # Дополнительно подбираем CSS-переменные и правила стека, если передан stack
    stack_tips: list[dict[str, Any]] = []
    if stack:
        try:
            sr = core.search_stack(str(query or ""), str(stack), 3)
            stack_tips = list(sr.get("results") or [])
        except Exception:
            stack_tips = []

    tokens_css = ""
    if token_fmt == "css":
        tokens_css = str(res.get("text") or "")
    else:
        try:
            res_css = ds_mod.generate_design_system(
                str(query or "modern SaaS web dashboard"),
                str(project_name or "NoahApp"),
                output_format=fmt,
                token_format="css",
            )
            tokens_css = str(res_css.get("text") or "")
        except Exception:
            tokens_css = ""

    return {
        "ok": True,
        "project_name": project_name or "NoahApp",
        "query": query,
        "design_system": ds,
        "text": str(res.get("text") or ""),
        "tokens": res.get("tokens"),
        "tokens_css": tokens_css,
        "stack_tips": stack_tips,
    }


def extract_appgen_theme_vars(query: str | dict[str, Any], *, project_name: str = "NoahApp") -> dict[str, str]:
    """Подобрать готовые CSS-цвета для appgen (`bg`, `fg`, `acc`, `btn-fg`, `card`) по запросу или design_system dict."""
    res = query if isinstance(query, dict) else build_design_system(query, project_name=project_name, tokens="css")
    if not res.get("ok"):
        return {}
    ds = res.get("design_system") or {}
    colors = ds.get("colors") or {}
    bg = str(colors.get("background") or "").strip()
    fg = str(colors.get("text") or colors.get("foreground") or "").strip()
    acc = str(colors.get("cta") or colors.get("accent") or colors.get("primary") or "").strip()
    btn_fg = str(colors.get("on_cta") or colors.get("on_accent") or colors.get("on_primary") or "").strip()
    card = str(colors.get("card") or colors.get("secondary") or bg).strip()
    typo = ds.get("typography") or {}
    heading_font = str(typo.get("heading") or "").strip()
    body_font = str(typo.get("body") or "").strip()
    out: dict[str, str] = {}
    if bg.startswith("#"):
        out["bg"] = bg
    if fg.startswith("#"):
        out["fg"] = fg
    if acc.startswith("#"):
        out["acc"] = acc
    if btn_fg.startswith("#"):
        out["btn-fg"] = btn_fg
    if card.startswith("#"):
        out["card"] = card
    if heading_font:
        out["heading_font"] = heading_font
    if body_font:
        out["body_font"] = body_font
    out["style_name"] = str((ds.get("style") or {}).get("name") or "")
    return out

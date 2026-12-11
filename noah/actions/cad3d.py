"""Действие cad_model_3d — декларативное 3D-моделирование через pipe-DSL Ноя."""
from __future__ import annotations

import json
from pathlib import Path
import re

from noah.actions.registry import Action, register
from noah.cad3d import CAD_PRESETS, eval_pipe, export_glb, export_obj, export_stl, export_svg
from noah.paths import app_data_dir

_SAFE_SUBS = {"presets", "validate", "describe"}


def _cad_dir() -> Path:
    d = Path(app_data_dir()) / "cad3d"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _safe_name(name: str) -> str:
    s = re.sub(r"[^A-Za-z0-9_-]+", "_", str(name or "").strip()).strip("_")
    return (s or "model")[:48]


def cad_model_3d(
    action: str = "presets",
    expr: str = "",
    preset: str = "",
    name: str = "part",
    formats: list[str] | str = ("stl", "glb", "svg"),
    resolution: int = 34,
) -> str:
    """Создавать, проверять и экспортировать 3D-модели на декларативном pipe-DSL Ноя."""
    act = str(action or "presets").strip().lower()

    if act == "presets":
        return json.dumps({"ok": True, "presets": CAD_PRESETS}, ensure_ascii=False, indent=2)

    pipe_expr = str(expr or "").strip()
    if not pipe_expr and preset:
        pipe_expr = CAD_PRESETS.get(str(preset).strip().lower(), "")
    if not pipe_expr:
        return "Укажите pipe-выражение expr (например 'box(4, 2, 0.5) | cut(cylinder(0.5, 1.0))') или preset."

    if act in ("validate", "describe"):
        try:
            mesh = eval_pipe(pipe_expr, resolution=max(16, min(48, int(resolution or 34))))
            return json.dumps({
                "ok": True,
                "expr": pipe_expr,
                "stats": mesh.stats(),
            }, ensure_ascii=False, indent=2)
        except Exception as exc:
            return json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False, indent=2)

    if act in ("build", "export"):
        try:
            mesh = eval_pipe(pipe_expr, resolution=max(16, min(52, int(resolution or 34))))
            out_dir = _cad_dir()
            slug = _safe_name(name or mesh.label or "model")
            if isinstance(formats, str):
                fmt_list = [f.strip().lower().lstrip(".") for f in formats.split(",") if f.strip()]
            else:
                fmt_list = [str(f).strip().lower().lstrip(".") for f in (formats or ("stl", "glb", "svg")) if str(f).strip()]
            if not fmt_list:
                fmt_list = ["stl", "glb", "svg"]

            exported: dict[str, str] = {}
            for fmt in fmt_list:
                if fmt == "stl":
                    exported["stl"] = str(export_stl(mesh, out_dir / f"{slug}.stl"))
                elif fmt == "obj":
                    exported["obj"] = str(export_obj(mesh, out_dir / f"{slug}.obj"))
                elif fmt == "glb":
                    exported["glb"] = str(export_glb(mesh, out_dir / f"{slug}.glb"))
                elif fmt == "svg":
                    exported["svg"] = str(export_svg(mesh, out_dir / f"{slug}.svg"))

            return json.dumps({
                "ok": True,
                "expr": pipe_expr,
                "stats": mesh.stats(),
                "files": exported,
            }, ensure_ascii=False, indent=2)
        except Exception as exc:
            return json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False, indent=2)

    return f"Неизвестное под-действие cad_model_3d: «{act}». Доступно: presets, validate, describe, build, export."


def _cad_risk(args: dict) -> str:
    act = str((args or {}).get("action") or "presets").strip().lower()
    return "safe" if act in _SAFE_SUBS else "confirm"


register(Action(
    name="cad_model_3d",
    description=(
        "Декларативный 3D/CAD-движок Ноя с pipe-DSL (clean-room, без Blender и GPU): "
        "построение примитивов/деталей (box, cylinder, flange, bolt, gear, enclosure, mug), "
        "булевы cut/union/intersect и экспорт в STL, OBJ, GLB и SVG-рендер."
    ),
    parameters={
        "type": "object",
        "properties": {
            "action": {"type": "string", "enum": ["presets", "validate", "describe", "build", "export"], "default": "presets"},
            "expr": {"type": "string", "default": "", "description": "Pipe-выражение, например 'flange(3, 1, 0.5, 6)'."},
            "preset": {"type": "string", "default": "", "description": "Имя пресета: flange, bolt, enclosure, gear, mug, bracket."},
            "name": {"type": "string", "default": "part", "description": "Базовое имя выходных файлов."},
            "formats": {
                "type": "array",
                "items": {"type": "string"},
                "default": ["stl", "glb", "svg"],
                "description": "Форматы экспорта: stl, obj, glb, svg.",
            },
            "resolution": {"type": "integer", "default": 34, "description": "Разрешение SDF-сетки для булевых операций (16..52)."},
        },
        "required": [],
    },
    risk=_cad_risk,
    func=cad_model_3d,
    details_fn=lambda a: [f"3D-модель ({a.get('action', 'build')}): {a.get('preset') or a.get('expr') or a.get('name', 'part')}"],
))

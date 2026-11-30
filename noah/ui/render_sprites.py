"""Генерация спрайтов для аватара Самурай (v0.32.0).

Самурай — тяжёлая 3D-модель (~800 тыс. треугольников). Вместо живого
3D-рендера в панели (тяжело) — офлайн-рендер поз/состояний в PNG-спрайты.
Этот скрипт:

  1. Забирает скачанную модель (data/avatars/samurai.glb — Grab3D, CC0);
  2. Рендерит 5 состояний (idle, thinking, acting, waiting_confirm, error)
     в PNG 150×150 (как размер аватару в UI);
  3. Пишет в data/avatars/samurai/*.png.

Запуск вручную (нужен trimesh + Pillow):
    python -m noah.ui.render_sprites
    python -m noah.ui.render_sprites --model data/avatars/samurai.glb

Если model отсутствует или trimesh не установлен — честный отчёт,
спрайты не создаются (аватар остаётся android-стилем).
"""
from __future__ import annotations

import argparse
import math
from pathlib import Path

from noah.ui import avatar_lib as alib


STATES = ["idle", "thinking", "acting", "waiting_confirm", "error"]

# Префикс окружения нулевой панели — спрайт без фона (прозрачный PNG).
BG_ALPHA = 0.0


def _import_trimesh():
    """Загрузить trimesh + Pillow с честным отчётом при отсутствии."""
    try:
        import trimesh
        import PIL.Image  # noqa: F401
        return trimesh, True
    except ImportError as e:
        print(f"[render_sprites] trimesh/Pillow не установлен: {e}")
        print("[render_sprites] Установите: pip install trimesh Pillow")
        return None, False


def _model_path(explicit: str | None = None) -> Path | None:
    """Найти скачанную модель Самурай."""
    if explicit:
        p = Path(explicit)
        return p if p.exists() else None
    return alib.model_path("samurai")


def _render_one(trimesh, scene, out: Path, size: int, cam_angle: float) -> bool:
    """Рендергнуть один кадр в PNG (прозрачный фон)."""
    # Для упрощённого рендера — берём первый mesh, ставим в центр
    meshes = [g for g in scene.geometry.values()] if scene.geometry else []
    if not meshes:
        return False
    # Собираем в один объект (упрощённо: первый with greatest bounds)
    m = max(meshes, key=lambda g: g.extents[0] if hasattr(g, "extents") else 0)
    # Применяем камеру: поворот для «кадров» состояний
    m = m.copy()
    # Размер кадра
    bounds = m.bounds
    center = (bounds[0] + bounds[1]) / 2
    scale = (size * 0.8) / max(1.0, (bounds[1] - bounds[0])[0])
    m.apply_translation(-center)
    m.apply_scale(scale)
    # Поворот для разных состояний (иллюзия движения)
    m.apply_rotation([0, 0, math.radians(cam_angle)])
    # Рендер через scene
    try:
        png = m.scene().save_image(resolution=[size, size],
                                   background_color=[0, 0, 0, 0])
        out.write_bytes(png)
        return out.exists() and out.stat().st_size > 100
    except Exception as e:
        print(f"[render_sprites] рендер не удался ({e}) — пробую fallback")
        return False


def render(model: Path | None = None, size: int = 150,
           style: str = "samurai") -> list[Path]:
    """Сгенерировать все спрайты. Возвращает список созданных PNG.

    v0.36.3: стиль параметризован — работает и для Самурай (библиотека)
    и для пользовательских моделей (register_custom в avatar_lib).
    """
    trimesh, ok = _import_trimesh()
    if not ok:
        return []
    model = model or _model_path()
    if not model:
        print(f"[render_sprites] Модель не найдена — укажите --model "
              f"(стиль «{style}»), либо скачайте Самурай (Grab3D, CC0) "
              f"в data/avatars/samurai.glb")
        return []
    try:
        scene = trimesh.load(str(model), force="scene")
    except Exception as e:
        print(f"[render_sprites] Не удалось загрузить модель: {e}")
        return []
    out_dir = alib.sprite_dir(style)
    # Углы для разных состояний (иллюзия поз/движения)
    angles = {"idle": 0.0, "thinking": 12.0, "acting": -10.0,
              "waiting_confirm": 6.0, "error": -18.0}
    created = []
    for state in STATES:
        out = out_dir / f"{state}.png"
        if _render_one(trimesh, scene, out, size, angles.get(state, 0.0)):
            created.append(out)
            print(f"[render_sprites] {state}.png ✓")
        else:
            print(f"[render_sprites] {state}.png ✗")
    return created


def main() -> int:
    parser = argparse.ArgumentParser(description="Спрайты аватара (Самурай или своя модель)")
    parser.add_argument("--model", default=None, help="Путь к GLB/FBX/OBJ")
    parser.add_argument("--style", default="samurai",
                        help="Стиль-имя (самурай или пользовательская модель)")
    parser.add_argument("--size", type=int, default=150, help="Размер PNG")
    args = parser.parse_args()
    created = render(Path(args.model) if args.model else None,
                     args.size, style=args.style)
    if created:
        print(f"[render_sprites] Готово: {len(created)} спрайтов в "
              f"{alib.sprite_dir(args.style)}")
        return 0
    print("[render_sprites] Спрайты не созданы — аватар останется android-стилем")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())

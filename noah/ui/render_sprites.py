"""Генерация спрайтов аватара из библиотеки Grab3D (v0.36.4).

Модели Grab3D тяжёлые (~800 тыс. треугольников, 12–29 МБ). Вместо живого
3D-рендера в панели (тяжело для слабого ПК) — офлайн-рендер поз/состояний
в PNG-спрайты. Этот скрипт:

  1. Забирает скачанную модель выбранного аватара
     (data/avatars/<стиль>.glb — Grab3D, CC0 1.0);
  2. Рендерит 5 состояний (idle, thinking, acting, waiting_confirm, error)
     в PNG 150×150 (как размер аватара в UI);
  3. Пишет в data/avatars/<стиль>/*.png.

Запуск вручную (нужен trimesh + Pillow):
    python -m noah.ui.render_sprites
    python -m noah.ui.render_sprites --style samurai
    python -m noah.ui.render_sprites --model data/avatars/samurai.glb

Если модели нет или trimesh не установлен — честный отчёт и код 2,
спрайты не создаются (аватар остаётся с портретом или android-стилем).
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
        import importlib.util
        import trimesh
        if importlib.util.find_spec("PIL.Image") is None:
            raise ImportError("Pillow (PIL.Image) не установлен")
        return trimesh, True
    except ImportError as e:
        print(f"[render_sprites] trimesh/Pillow не установлен: {e}")
        print("[render_sprites] Установите: pip install trimesh Pillow")
        return None, False


def _model_path(explicit: str | None = None,
                style: str = "samurai") -> Path | None:
    """Найти скачанную модель выбранного аватара."""
    if explicit:
        p = Path(explicit)
        return p if p.exists() else None
    return alib.model_path(style)


def _render_one(trimesh, scene, out: Path, size: int, cam_angle: float) -> bool:
    """Рендергнуть один кадр всей сцены (все меши) в PNG с прозрачным фоном."""
    m = None
    try:
        dumped = scene.dump(concatenate=True)
        if dumped is not None and len(getattr(dumped, "vertices", [])) > 0:
            m = dumped
    except Exception:
        m = None
    if m is None:
        meshes = [g.copy() for g in scene.geometry.values()] if scene.geometry else []
        if not meshes:
            return False
        try:
            m = trimesh.util.concatenate(meshes)
        except Exception:
            m = max(meshes, key=lambda g: float(max(g.extents)) if hasattr(g, "extents") else 0.0)
            m = m.copy()

    bounds = m.bounds
    if bounds is None:
        return False
    extents = bounds[1] - bounds[0]
    w_ext, h_ext, d_ext = float(extents[0]), float(extents[1]), float(extents[2])
    center = (bounds[0] + bounds[1]) / 2.0
    # Для ростовых фигур смещаем центр чуть выше (к верхней части туловища/голове)
    if h_ext > max(w_ext, d_ext) * 1.45:
        center[1] = float(bounds[0][1]) + h_ext * 0.62
        max_ext = max(1e-4, max(w_ext, h_ext * 0.72))
    else:
        max_ext = max(1e-4, float(max(extents)))
    scale = (size * 0.66) / max_ext
    m.apply_translation(-center)
    m.apply_scale(scale)
    # Поворот вокруг вертикальной оси Y (а не Z)
    try:
        rot = trimesh.transformations.rotation_matrix(math.radians(cam_angle), [0, 1, 0])
        m.apply_transform(rot)
    except Exception:
        pass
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
    """Сгенерировать все спрайты. Возвращает список созданных PNG."""
    trimesh, ok = _import_trimesh()
    if not ok:
        return []
    model = model or _model_path(style=style)
    if not model:
        print(f"[render_sprites] Модель «{style}» не найдена — скачайте её "
              "в настройках (библиотека Grab3D, CC0) или укажите --model")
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
    parser = argparse.ArgumentParser(description="Спрайты аватара (Grab3D, CC0)")
    parser.add_argument("--model", default=None, help="Путь к GLB/FBX")
    parser.add_argument("--style", default="samurai",
                        help="Стиль из библиотеки (samurai, android, robot…)")
    parser.add_argument("--size", type=int, default=150, help="Размер PNG")
    args = parser.parse_args()
    created = render(Path(args.model) if args.model else None, args.size,
                     style=str(args.style or "samurai"))
    if created:
        print(f"[render_sprites] Готово: {len(created)} спрайтов в "
              f"{alib.sprite_dir(args.style)}")
        return 0
    print("[render_sprites] Спрайты не созданы — аватар покажет портрет "
          "модели или встроенного андроида")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())

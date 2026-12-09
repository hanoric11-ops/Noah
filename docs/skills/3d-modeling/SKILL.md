---
name: 3d-modeling
title: 3D-моделирование (CAD Pipe-DSL)
description: Помощь и генерация параметрических 3D-моделей через декларативный pipe-DSL Ноя (cad_model_3d) с экспортом в STL, OBJ, GLB и SVG без Blender.
---

Для быстрого создания точных, водонепроницаемых 3D-деталей используй встроенный движок `cad_model_3d`:

1. Доступные примитивы: `box(w, d, h)`, `cylinder(r, h)`, `sphere(r)`, `cone(r1, r2, h)`, `torus(major_r, minor_r)`, `prism(sides, r, h)`.
2. Инженерные пресеты: `flange(outer_r, inner_r, height, holes, hole_r)`, `bolt(head_r, head_h, shaft_r, shaft_h)`, `enclosure(w, d, h, wall)`, `gear(teeth, outer_r, inner_r, height)`, `mug(r, h, wall)`.
3. Операции конвейера (`|`): `translate(x, y, z)`, `rotate(rx, ry, rz)`, `scale(...)`, `bevel(amount)`, `shell(thickness)`, `cut(...)`, `union(...)`, `intersect(...)`, `array(nx, ny, dx, dy)`, `color("#hex")`.
4. Проверка и экспорт:
   • Проверить геометрию без записи: `cad_model_3d(action="validate", expr="...")`
   • Собрать и экспортировать в `.stl`, `.obj`, `.glb` или изометрический `.svg`: `cad_model_3d(action="build", expr="...", formats=["stl", "glb", "svg"])`

Gotchas:
• Начинай с простого примитива и проверяй габариты + `watertight` в `validate`.
• Для булевых вырезов (`cut(...)`) делай вычитаемый инструмент чуть выше вырезаемой детали (`h + 0.4`), чтобы сквозное отверстие было чистым.

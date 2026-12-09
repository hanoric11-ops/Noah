"""Декларативный 3D-движок Ноя с pipe-DSL (clean-room на чистом Python).

Вдохновлён идеей компактного командного 3D-моделирования для ИИ-агентов,
но спроектирован и написан полностью с нуля на Python stdlib без внешних
движков, без Blender и без заимствования стороннего кода.

Поддерживает:
  • Примитивы: ``box``, ``cylinder``/``cyl``, ``sphere``, ``cone``, ``torus``, ``prism``;
  • Инженерные детали: ``flange``, ``bolt``, ``enclosure``, ``gear``, ``mug``;
  • Конвейер (pipe-DSL): ``translate``/``move``, ``rotate``, ``scale``, ``bevel``,
    ``shell``, ``union``, ``cut``, ``intersect``, ``array``, ``mirror``, ``color``;
  • Водонепроницаемое булево извлечение поверхности (SDF + Marching Tetrahedra)
    и точные полиэдральные сетки для примитивов;
  • Экспорт без GPU: ``.stl`` (бинарный), ``.obj`` (Wavefront), ``.glb`` (glTF 2.0),
    ``.svg`` (студийный изометрический рендер с освещением по Ламберту).
"""
from __future__ import annotations

from dataclasses import dataclass, field
import json
import math
from pathlib import Path
import re
import struct
from typing import Any, Callable


Vec3 = tuple[float, float, float]
Tri = tuple[int, int, int]
SDF = Callable[[float, float, float], float]


def _v_sub(a: Vec3, b: Vec3) -> Vec3:
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _v_cross(a: Vec3, b: Vec3) -> Vec3:
    return (
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    )


def _v_dot(a: Vec3, b: Vec3) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _v_norm(v: Vec3) -> Vec3:
    ln = math.sqrt(v[0] * v[0] + v[1] * v[1] + v[2] * v[2])
    if ln <= 1e-12:
        return (0.0, 0.0, 1.0)
    return (v[0] / ln, v[1] / ln, v[2] / ln)


def _clamp(val: float, lo: float, hi: float) -> float:
    return lo if val < lo else (hi if val > hi else val)


def _hex_to_rgb(hex_color: str) -> tuple[int, int, int]:
    s = str(hex_color or "#38BDF8").strip().lstrip("#")
    if len(s) == 3:
        s = "".join(c * 2 for c in s)
    if len(s) != 6:
        return (56, 189, 248)
    try:
        return (int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16))
    except ValueError:
        return (56, 189, 248)


@dataclass
class Mesh:
    """Треугольная замкнутая 3D-сетка."""

    vertices: list[Vec3] = field(default_factory=list)
    faces: list[Tri] = field(default_factory=list)
    color: str = "#38BDF8"
    label: str = "model"

    def triangle_count(self) -> int:
        return len(self.faces)

    def vertex_count(self) -> int:
        return len(self.vertices)

    def bounds(self) -> tuple[Vec3, Vec3]:
        if not self.vertices:
            return ((0.0, 0.0, 0.0), (0.0, 0.0, 0.0))
        xs = [v[0] for v in self.vertices]
        ys = [v[1] for v in self.vertices]
        zs = [v[2] for v in self.vertices]
        return ((min(xs), min(ys), min(zs)), (max(xs), max(ys), max(zs)))

    def dimensions(self) -> Vec3:
        lo, hi = self.bounds()
        return (round(hi[0] - lo[0], 5), round(hi[1] - lo[1], 5), round(hi[2] - lo[2], 5))

    def surface_area(self) -> float:
        area = 0.0
        vs = self.vertices
        for i0, i1, i2 in self.faces:
            c = _v_cross(_v_sub(vs[i1], vs[i0]), _v_sub(vs[i2], vs[i0]))
            area += 0.5 * math.sqrt(_v_dot(c, c))
        return area

    def signed_volume(self) -> float:
        vol = 0.0
        vs = self.vertices
        for i0, i1, i2 in self.faces:
            a, b, c = vs[i0], vs[i1], vs[i2]
            vol += _v_dot(a, _v_cross(b, c)) / 6.0
        return vol

    def ensure_outward_winding(self) -> "Mesh":
        if self.faces and self.signed_volume() < 0.0:
            self.faces = [(a, c, b) for (a, b, c) in self.faces]
        return self

    def is_watertight(self) -> bool:
        """Проверить замкнутость ориентированной поверхности (каждое ребро парное)."""
        if not self.faces:
            return False
        directed: dict[tuple[int, int], int] = {}
        for i0, i1, i2 in self.faces:
            if i0 == i1 or i1 == i2 or i2 == i0:
                return False
            for u, v in ((i0, i1), (i1, i2), (i2, i0)):
                directed[(u, v)] = directed.get((u, v), 0) + 1
        for (u, v), cnt in directed.items():
            if directed.get((v, u), 0) != cnt:
                return False
        return True

    def stats(self) -> dict[str, Any]:
        lo, hi = self.bounds()
        return {
            "label": self.label,
            "vertices": len(self.vertices),
            "triangles": len(self.faces),
            "dimensions": self.dimensions(),
            "bounds_min": [round(x, 4) for x in lo],
            "bounds_max": [round(x, 4) for x in hi],
            "surface_area": round(self.surface_area(), 4),
            "volume": round(abs(self.signed_volume()), 4),
            "watertight": self.is_watertight(),
            "color": self.color,
        }


# ------------------------------------------------------- Аналитические SDF + CSG

@dataclass
class SolidNode:
    """Композируемое твёрдое тело: SDF + ограничивающий бокс + опциональный прямой полиэдр."""

    sdf: SDF
    bbox_min: Vec3
    bbox_max: Vec3
    color: str = "#38BDF8"
    label: str = "solid"
    direct_builder: Callable[[], Mesh] | None = None
    resolution: int = 34

    def to_mesh(self, resolution: int | None = None) -> Mesh:
        if self.direct_builder is not None:
            m = self.direct_builder()
            m.color = self.color
            m.label = self.label
            return m.ensure_outward_winding()
        res = int(resolution or self.resolution)
        m = extract_sdf_mesh(self.sdf, self.bbox_min, self.bbox_max, resolution=res)
        m.color = self.color
        m.label = self.label
        return m


def _sdf_box(x: float, y: float, z: float, hx: float, hy: float, hz: float, bevel_r: float = 0.0) -> float:
    dx = abs(x) - max(1e-4, hx - bevel_r)
    dy = abs(y) - max(1e-4, hy - bevel_r)
    dz = abs(z) - max(1e-4, hz - bevel_r)
    qx = max(dx, 0.0)
    qy = max(dy, 0.0)
    qz = max(dz, 0.0)
    outside = math.sqrt(qx * qx + qy * qy + qz * qz)
    inside = min(max(dx, dy, dz), 0.0)
    return outside + inside - bevel_r


def _sdf_cylinder(x: float, y: float, z: float, r: float, hh: float) -> float:
    dr = math.sqrt(x * x + y * y) - r
    dz = abs(z) - hh
    return min(max(dr, dz), 0.0) + math.sqrt(max(dr, 0.0) ** 2 + max(dz, 0.0) ** 2)


def _sdf_sphere(x: float, y: float, z: float, r: float) -> float:
    return math.sqrt(x * x + y * y + z * z) - r


def _sdf_cone(x: float, y: float, z: float, r1: float, r2: float, h: float) -> float:
    hh = h * 0.5
    q_r = math.sqrt(x * x + y * y)
    # Расстояние до трапеции в плоскости (r, z)
    k1 = (r2, hh)
    k2 = (r2 - r1, 2.0 * hh)
    ca = (q_r - min(q_r, r1 if z < 0.0 else r2), abs(z) - hh)
    den = k2[0] * k2[0] + k2[1] * k2[1]
    t = _clamp(((k1[0] - q_r) * k2[0] + (k1[1] - z) * k2[1]) / max(1e-9, den), 0.0, 1.0)
    cb = (q_r - k1[0] + k2[0] * t, z - k1[1] + k2[1] * t)
    s = -1.0 if (cb[0] < 0.0 and ca[1] < 0.0) else 1.0
    return s * math.sqrt(min(ca[0] * ca[0] + ca[1] * ca[1], cb[0] * cb[0] + cb[1] * cb[1]))


def _sdf_torus(x: float, y: float, z: float, major_r: float, minor_r: float) -> float:
    q = math.sqrt(x * x + y * y) - major_r
    return math.sqrt(q * q + z * z) - minor_r


def _sdf_hex_prism(x: float, y: float, z: float, r: float, hh: float) -> float:
    # Правильный шестиугольник радиуса r (описанная окружность)
    inradius = r * math.sqrt(3.0) * 0.5
    ax, ay, az = abs(x), abs(y), abs(z)
    # 6 граней в полярной симметрии
    d_hex = max(ax * 0.866025403784 + ay * 0.5, ay) - inradius
    d_z = az - hh
    return min(max(d_hex, d_z), 0.0) + math.sqrt(max(d_hex, 0.0) ** 2 + max(d_z, 0.0) ** 2)


# ------------------------------------------------------- Прямые полиэдральные сетки

def _build_box_mesh(w: float, d: float, h: float) -> Mesh:
    hx, hy, hz = w * 0.5, d * 0.5, h * 0.5
    vs: list[Vec3] = [
        (-hx, -hy, -hz), (hx, -hy, -hz), (hx, hy, -hz), (-hx, hy, -hz),
        (-hx, -hy, hz),  (hx, -hy, hz),  (hx, hy, hz),  (-hx, hy, hz),
    ]
    fs: list[Tri] = [
        (0, 2, 1), (0, 3, 2),  # bottom
        (4, 5, 6), (4, 6, 7),  # top
        (0, 1, 5), (0, 5, 4),  # front
        (1, 2, 6), (1, 6, 5),  # right
        (2, 3, 7), (2, 7, 6),  # back
        (3, 0, 4), (3, 4, 7),  # left
    ]
    return Mesh(vs, fs)


def _build_prism_mesh(sides: int, r1: float, r2: float, h: float) -> Mesh:
    n = max(3, int(sides))
    hh = h * 0.5
    vs: list[Vec3] = [(0.0, 0.0, -hh), (0.0, 0.0, hh)]
    for i in range(n):
        a = 2.0 * math.pi * i / n
        c, s = math.cos(a), math.sin(a)
        vs.append((r1 * c, r1 * s, -hh))
        vs.append((r2 * c, r2 * s, hh))
    fs: list[Tri] = []
    for i in range(n):
        nxt = (i + 1) % n
        b0 = 2 + i * 2
        t0 = b0 + 1
        b1 = 2 + nxt * 2
        t1 = b1 + 1
        fs.append((0, b1, b0))
        fs.append((1, t0, t1))
        fs.append((b0, b1, t1))
        fs.append((b0, t1, t0))
    return Mesh(vs, fs)


def _build_sphere_mesh(r: float, segs: int = 24, rings: int = 16) -> Mesh:
    segs = max(8, int(segs))
    rings = max(6, int(rings))
    vs: list[Vec3] = [(0.0, 0.0, -r)]
    for j in range(1, rings):
        phi = -0.5 * math.pi + math.pi * j / rings
        cz = math.cos(phi)
        sz = math.sin(phi)
        for i in range(segs):
            th = 2.0 * math.pi * i / segs
            vs.append((r * cz * math.cos(th), r * cz * math.sin(th), r * sz))
    top_idx = len(vs)
    vs.append((0.0, 0.0, r))

    fs: list[Tri] = []
    for i in range(segs):
        nxt = (i + 1) % segs
        fs.append((0, 1 + nxt, 1 + i))
    for j in range(rings - 2):
        r0 = 1 + j * segs
        r1 = 1 + (j + 1) * segs
        for i in range(segs):
            nxt = (i + 1) % segs
            a, b = r0 + i, r0 + nxt
            c, d = r1 + i, r1 + nxt
            fs.append((a, b, d))
            fs.append((a, d, c))
    last = 1 + (rings - 2) * segs
    for i in range(segs):
        nxt = (i + 1) % segs
        fs.append((top_idx, last + i, last + nxt))
    return Mesh(vs, fs)


def _build_torus_mesh(major_r: float, minor_r: float, segs: int = 28, rings: int = 14) -> Mesh:
    segs = max(8, int(segs))
    rings = max(6, int(rings))
    vs: list[Vec3] = []
    for i in range(segs):
        u = 2.0 * math.pi * i / segs
        cu, su = math.cos(u), math.sin(u)
        for j in range(rings):
            v = 2.0 * math.pi * j / rings
            cv, sv = math.cos(v), math.sin(v)
            rad = major_r + minor_r * cv
            vs.append((rad * cu, rad * su, minor_r * sv))
    fs: list[Tri] = []
    for i in range(segs):
        inxt = (i + 1) % segs
        for j in range(rings):
            jnxt = (j + 1) % rings
            a = i * rings + j
            b = inxt * rings + j
            c = inxt * rings + jnxt
            d = i * rings + jnxt
            fs.append((a, b, c))
            fs.append((a, c, d))
    return Mesh(vs, fs)


def _build_annular_tube_mesh(r_outer: float, r_inner: float, h: float, segs: int = 32) -> Mesh:
    """Замкнутое кольцо / полый цилиндр (водонепроницаемый полиэдр)."""
    n = max(6, int(segs))
    hh = h * 0.5
    vs: list[Vec3] = []
    for i in range(n):
        a = 2.0 * math.pi * i / n
        c, s = math.cos(a), math.sin(a)
        vs.extend([
            (r_outer * c, r_outer * s, -hh),
            (r_outer * c, r_outer * s, hh),
            (r_inner * c, r_inner * s, -hh),
            (r_inner * c, r_inner * s, hh),
        ])
    fs: list[Tri] = []
    for i in range(n):
        nxt = (i + 1) % n
        o_b0, o_t0, i_b0, i_t0 = i * 4, i * 4 + 1, i * 4 + 2, i * 4 + 3
        o_b1, o_t1, i_b1, i_t1 = nxt * 4, nxt * 4 + 1, nxt * 4 + 2, nxt * 4 + 3
        # outer wall
        fs.extend([(o_b0, o_b1, o_t1), (o_b0, o_t1, o_t0)])
        # inner wall (inward winding)
        fs.extend([(i_b0, i_t1, i_b1), (i_b0, i_t0, i_t1)])
        # top cap
        fs.extend([(o_t0, o_t1, i_t1), (o_t0, i_t1, i_t0)])
        # bottom cap
        fs.extend([(o_b0, i_b1, o_b1), (o_b0, i_b0, i_b1)])
    return Mesh(vs, fs)


def _build_gear_mesh(teeth: int = 12, outer_r: float = 2.0, inner_r: float = 0.45, h: float = 0.4) -> Mesh:
    """Шестерня с трапецеидальными зубьями и центральным отверстием."""
    teeth = max(6, int(teeth))
    r_root = outer_r * 0.78
    r_tip = outer_r
    hh = h * 0.5
    profile: list[tuple[float, float]] = []
    steps_per_tooth = 4
    total = teeth * steps_per_tooth
    for k in range(teeth):
        a0 = 2.0 * math.pi * k / teeth
        da = 2.0 * math.pi / teeth
        pts_a = [
            (a0 + 0.08 * da, r_root),
            (a0 + 0.22 * da, r_tip),
            (a0 + 0.48 * da, r_tip),
            (a0 + 0.62 * da, r_root),
        ]
        for ang, rad in pts_a:
            profile.append((rad * math.cos(ang), rad * math.sin(ang)))
    vs: list[Vec3] = []
    for i, (ox, oy) in enumerate(profile):
        ang = 2.0 * math.pi * i / total
        ix, iy = inner_r * math.cos(ang), inner_r * math.sin(ang)
        vs.extend([
            (ox, oy, -hh),
            (ox, oy, hh),
            (ix, iy, -hh),
            (ix, iy, hh),
        ])
    fs: list[Tri] = []
    for i in range(total):
        nxt = (i + 1) % total
        o_b0, o_t0, i_b0, i_t0 = i * 4, i * 4 + 1, i * 4 + 2, i * 4 + 3
        o_b1, o_t1, i_b1, i_t1 = nxt * 4, nxt * 4 + 1, nxt * 4 + 2, nxt * 4 + 3
        fs.extend([(o_b0, o_b1, o_t1), (o_b0, o_t1, o_t0)])
        fs.extend([(i_b0, i_t1, i_b1), (i_b0, i_t0, i_t1)])
        fs.extend([(o_t0, o_t1, i_t1), (o_t0, i_t1, i_t0)])
        fs.extend([(o_b0, i_b1, o_b1), (o_b0, i_b0, i_b1)])
    return Mesh(vs, fs)


# ------------------------------------------------------- Marching Tetrahedra SDF

_CUBE_CORNERS = (
    (0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0),
    (0, 0, 1), (1, 0, 1), (1, 1, 1), (0, 1, 1),
)

# Разбиение единичного куба вдоль диагонали (0 -> 6) на 6 непересекающихся тетраэдров.
_CUBE_TETS = (
    (0, 5, 1, 6),
    (0, 1, 2, 6),
    (0, 2, 3, 6),
    (0, 3, 7, 6),
    (0, 7, 4, 6),
    (0, 4, 5, 6),
)


def extract_sdf_mesh(
    sdf: SDF,
    bbox_min: Vec3,
    bbox_max: Vec3,
    resolution: int = 34,
) -> Mesh:
    """Водонепроницаемое извлечение изоповерхности SDF=0 методом Marching Tetrahedra."""
    n = max(12, min(60, int(resolution)))
    pad_x = max(0.08, (bbox_max[0] - bbox_min[0]) * 0.12)
    pad_y = max(0.08, (bbox_max[1] - bbox_min[1]) * 0.12)
    pad_z = max(0.08, (bbox_max[2] - bbox_min[2]) * 0.12)
    x0, x1 = bbox_min[0] - pad_x, bbox_max[0] + pad_x
    y0, y1 = bbox_min[1] - pad_y, bbox_max[1] + pad_y
    z0, z1 = bbox_min[2] - pad_z, bbox_max[2] + pad_z
    dx = (x1 - x0) / n
    dy = (y1 - y0) / n
    dz = (z1 - z0) / n

    # Предвычисляем сетку значений SDF (n+1)^3
    stride_y = n + 1
    stride_x = (n + 1) * (n + 1)
    vals = [0.0] * ((n + 1) ** 3)
    pts: list[Vec3] = [(0.0, 0.0, 0.0)] * ((n + 1) ** 3)
    for ix in range(n + 1):
        px = x0 + ix * dx
        off_x = ix * stride_x
        for iy in range(n + 1):
            py = y0 + iy * dy
            off_y = off_x + iy * stride_y
            for iz in range(n + 1):
                pz = z0 + iz * dz
                idx = off_y + iz
                pts[idx] = (px, py, pz)
                vals[idx] = float(sdf(px, py, pz))

    edge_vert: dict[tuple[int, int], int] = {}
    verts: list[Vec3] = []
    faces: list[Tri] = []

    def _interp(g0: int, g1: int) -> int:
        key = (g0, g1) if g0 < g1 else (g1, g0)
        cached = edge_vert.get(key)
        if cached is not None:
            return cached
        v0, v1 = vals[g0], vals[g1]
        p0, p1 = pts[g0], pts[g1]
        denom = v0 - v1
        t = 0.5 if abs(denom) < 1e-12 else _clamp(v0 / denom, 0.0, 1.0)
        pos = (
            p0[0] + t * (p1[0] - p0[0]),
            p0[1] + t * (p1[1] - p0[1]),
            p0[2] + t * (p1[2] - p0[2]),
        )
        vid = len(verts)
        verts.append(pos)
        edge_vert[key] = vid
        return vid

    def _orient_tri(a: int, b: int, c: int, inside_ref: Vec3) -> Tri:
        # Ориентируем грань так, чтобы нормаль смотрела от внутренней точки наружу (dot >= 0).
        pa, pb, pc = verts[a], verts[b], verts[c]
        nrm = _v_cross(_v_sub(pb, pa), _v_sub(pc, pa))
        center = (
            (pa[0] + pb[0] + pc[0]) / 3.0,
            (pa[1] + pb[1] + pc[1]) / 3.0,
            (pa[2] + pb[2] + pc[2]) / 3.0,
        )
        if _v_dot(nrm, _v_sub(center, inside_ref)) < 0.0:
            return (a, c, b)
        return (a, b, c)

    for ix in range(n):
        for iy in range(n):
            for iz in range(n):
                c_idx = [
                    (ix + ox) * stride_x + (iy + oy) * stride_y + (iz + oz)
                    for ox, oy, oz in _CUBE_CORNERS
                ]
                for tet in _CUBE_TETS:
                    g = [c_idx[k] for k in tet]
                    inside = [k for k in g if vals[k] < 0.0]
                    outside = [k for k in g if vals[k] >= 0.0]
                    ni = len(inside)
                    if ni == 0 or ni == 4:
                        continue
                    if ni == 1:
                        i0 = inside[0]
                        o0, o1, o2 = outside
                        va, vb, vc = _interp(i0, o0), _interp(i0, o1), _interp(i0, o2)
                        faces.append(_orient_tri(va, vb, vc, pts[i0]))
                    elif ni == 3:
                        o0 = outside[0]
                        i0, i1, i2 = inside
                        ref = (
                            (pts[i0][0] + pts[i1][0] + pts[i2][0]) / 3.0,
                            (pts[i0][1] + pts[i1][1] + pts[i2][1]) / 3.0,
                            (pts[i0][2] + pts[i1][2] + pts[i2][2]) / 3.0,
                        )
                        va, vb, vc = _interp(o0, i0), _interp(o0, i1), _interp(o0, i2)
                        faces.append(_orient_tri(va, vb, vc, ref))
                    else:  # ni == 2
                        i0, i1 = inside
                        o0, o1 = outside
                        ref = (
                            0.5 * (pts[i0][0] + pts[i1][0]),
                            0.5 * (pts[i0][1] + pts[i1][1]),
                            0.5 * (pts[i0][2] + pts[i1][2]),
                        )
                        v00 = _interp(i0, o0)
                        v01 = _interp(i0, o1)
                        v10 = _interp(i1, o0)
                        v11 = _interp(i1, o1)
                        faces.append(_orient_tri(v00, v01, v11, ref))
                        faces.append(_orient_tri(v00, v11, v10, ref))

    mesh = Mesh(verts, faces).ensure_outward_winding()
    return mesh


# ------------------------------------------------------- Трансформации и сборка

def _transform_mesh(
    mesh: Mesh,
    *,
    offset: Vec3 = (0.0, 0.0, 0.0),
    rot_deg: Vec3 = (0.0, 0.0, 0.0),
    scale_v: Vec3 = (1.0, 1.0, 1.0),
) -> Mesh:
    rx, ry, rz = [math.radians(a) for a in rot_deg]
    cx, sx = math.cos(rx), math.sin(rx)
    cy, sy = math.cos(ry), math.sin(ry)
    cz, sz = math.cos(rz), math.sin(rz)
    ox, oy, oz = offset
    kx, ky, kz = scale_v

    out_v: list[Vec3] = []
    for x, y, z in mesh.vertices:
        x, y, z = x * kx, y * ky, z * kz
        # Rx
        y1 = y * cx - z * sx
        z1 = y * sx + z * cx
        # Ry
        x2 = x * cy + z1 * sy
        z2 = -x * sy + z1 * cy
        # Rz
        x3 = x2 * cz - y1 * sz
        y3 = x2 * sz + y1 * cz
        out_v.append((x3 + ox, y3 + oy, z2 + oz))
    return Mesh(out_v, list(mesh.faces), color=mesh.color, label=mesh.label).ensure_outward_winding()


def _transform_solid(
    node: SolidNode,
    *,
    offset: Vec3 = (0.0, 0.0, 0.0),
    rot_deg: Vec3 = (0.0, 0.0, 0.0),
    scale_v: Vec3 = (1.0, 1.0, 1.0),
) -> SolidNode:
    ox, oy, oz = offset
    kx, ky, kz = [max(1e-4, abs(float(k))) for k in scale_v]
    rx, ry, rz = [math.radians(a) for a in rot_deg]
    cx, sx = math.cos(-rx), math.sin(-rx)
    cy, sy = math.cos(-ry), math.sin(-ry)
    cz, sz = math.cos(-rz), math.sin(-rz)
    base_sdf = node.sdf

    def _inv_sdf(px: float, py: float, pz: float) -> float:
        tx, ty, tz = px - ox, py - oy, pz - oz
        # Inverse Rz -> Ry -> Rx
        x1 = tx * cz - ty * sz
        y1 = tx * sz + ty * cz
        x2 = x1 * cy + tz * sy
        z2 = -x1 * sy + tz * cy
        y3 = y1 * cx - z2 * sx
        z3 = y1 * sx + z2 * cx
        return base_sdf(x2 / kx, y3 / ky, z3 / kz) * min(kx, ky, kz)

    corners = [
        (node.bbox_min[0] if i & 1 else node.bbox_max[0],
         node.bbox_min[1] if i & 2 else node.bbox_max[1],
         node.bbox_min[2] if i & 4 else node.bbox_max[2])
        for i in range(8)
    ]
    tmp_m = _transform_mesh(Mesh(corners, []), offset=offset, rot_deg=rot_deg, scale_v=(kx, ky, kz))
    bmin, bmax = tmp_m.bounds()

    prev_builder = node.direct_builder
    new_builder: Callable[[], Mesh] | None = None
    if prev_builder is not None:
        def _b() -> Mesh:
            return _transform_mesh(prev_builder(), offset=offset, rot_deg=rot_deg, scale_v=(kx, ky, kz))
        new_builder = _b

    return SolidNode(
        sdf=_inv_sdf,
        bbox_min=bmin,
        bbox_max=bmax,
        color=node.color,
        label=node.label,
        direct_builder=new_builder,
        resolution=node.resolution,
    )


def _merge_meshes(meshes: list[Mesh], *, label: str = "assembly", color: str = "#38BDF8") -> Mesh:
    all_v: list[Vec3] = []
    all_f: list[Tri] = []
    for m in meshes:
        base = len(all_v)
        all_v.extend(m.vertices)
        all_f.extend([(a + base, b + base, c + base) for (a, b, c) in m.faces])
    return Mesh(all_v, all_f, color=color, label=label)


# ------------------------------------------------------- Конструктор примитивов

def prim_box(w: float = 2.0, d: float = 2.0, h: float = 1.0) -> SolidNode:
    w, d, h = max(0.05, float(w)), max(0.05, float(d)), max(0.05, float(h))
    hx, hy, hz = w * 0.5, d * 0.5, h * 0.5
    return SolidNode(
        sdf=lambda x, y, z: _sdf_box(x, y, z, hx, hy, hz),
        bbox_min=(-hx, -hy, -hz),
        bbox_max=(hx, hy, hz),
        label="box",
        direct_builder=lambda: _build_box_mesh(w, d, h),
    )


def prim_cylinder(r: float = 1.0, h: float = 2.0, segs: int = 32) -> SolidNode:
    r, h = max(0.05, float(r)), max(0.05, float(h))
    hh = h * 0.5
    return SolidNode(
        sdf=lambda x, y, z: _sdf_cylinder(x, y, z, r, hh),
        bbox_min=(-r, -r, -hh),
        bbox_max=(r, r, hh),
        label="cylinder",
        direct_builder=lambda: _build_prism_mesh(int(segs), r, r, h),
    )


def prim_cone(r1: float = 1.0, r2: float = 0.0, h: float = 2.0, segs: int = 32) -> SolidNode:
    r1, r2, h = max(0.01, float(r1)), max(0.0, float(r2)), max(0.05, float(h))
    rm = max(r1, r2)
    hh = h * 0.5

    def _b() -> Mesh:
        if r2 <= 1e-4:
            # Истинный конус с одной вершиной наверху
            n = max(6, int(segs))
            vs: list[Vec3] = [(0.0, 0.0, -hh), (0.0, 0.0, hh)]
            for i in range(n):
                a = 2.0 * math.pi * i / n
                vs.append((r1 * math.cos(a), r1 * math.sin(a), -hh))
            fs: list[Tri] = []
            for i in range(n):
                nxt = (i + 1) % n
                b0, b1 = 2 + i, 2 + nxt
                fs.append((0, b1, b0))
                fs.append((1, b0, b1))
            return Mesh(vs, fs)
        return _build_prism_mesh(int(segs), r1, r2, h)

    return SolidNode(
        sdf=lambda x, y, z: _sdf_cone(x, y, z, r1, max(0.01, r2), h),
        bbox_min=(-rm, -rm, -hh),
        bbox_max=(rm, rm, hh),
        label="cone",
        direct_builder=_b,
    )


def prim_sphere(r: float = 1.0, segs: int = 24, rings: int = 16) -> SolidNode:
    r = max(0.05, float(r))
    return SolidNode(
        sdf=lambda x, y, z: _sdf_sphere(x, y, z, r),
        bbox_min=(-r, -r, -r),
        bbox_max=(r, r, r),
        label="sphere",
        direct_builder=lambda: _build_sphere_mesh(r, segs=int(segs), rings=int(rings)),
    )


def prim_torus(major_r: float = 1.5, minor_r: float = 0.4, segs: int = 28, rings: int = 14) -> SolidNode:
    major_r = max(0.1, float(major_r))
    minor_r = max(0.04, float(minor_r))
    ext = major_r + minor_r
    return SolidNode(
        sdf=lambda x, y, z: _sdf_torus(x, y, z, major_r, minor_r),
        bbox_min=(-ext, -ext, -minor_r),
        bbox_max=(ext, ext, minor_r),
        label="torus",
        direct_builder=lambda: _build_torus_mesh(major_r, minor_r, segs=int(segs), rings=int(rings)),
    )


def prim_prism(sides: int = 6, r: float = 1.0, h: float = 1.0) -> SolidNode:
    sides = max(3, int(sides))
    r, h = max(0.05, float(r)), max(0.05, float(h))
    hh = h * 0.5
    return SolidNode(
        sdf=lambda x, y, z: _sdf_hex_prism(x, y, z, r, hh) if sides == 6 else _sdf_cylinder(x, y, z, r * 0.92, hh),
        bbox_min=(-r, -r, -hh),
        bbox_max=(r, r, hh),
        label="prism",
        direct_builder=lambda: _build_prism_mesh(sides, r, r, h),
    )


def prim_flange(
    outer_r: float = 3.0,
    inner_r: float = 1.0,
    height: float = 0.5,
    holes: int = 6,
    hole_r: float = 0.25,
) -> SolidNode:
    outer_r = max(0.4, float(outer_r))
    inner_r = _clamp(float(inner_r), 0.1, outer_r * 0.75)
    height = max(0.1, float(height))
    holes = max(0, int(holes))
    hole_r = _clamp(float(hole_r), 0.05, (outer_r - inner_r) * 0.35)
    hh = height * 0.5
    bolt_ring_r = 0.5 * (outer_r + inner_r)

    def _sdf(x: float, y: float, z: float) -> float:
        base = max(_sdf_cylinder(x, y, z, outer_r, hh), -_sdf_cylinder(x, y, z, inner_r, hh + 0.2))
        if holes > 0:
            for k in range(holes):
                ang = 2.0 * math.pi * k / holes
                hx, hy = bolt_ring_r * math.cos(ang), bolt_ring_r * math.sin(ang)
                base = max(base, -_sdf_cylinder(x - hx, y - hy, z, hole_r, hh + 0.2))
        return base

    return SolidNode(
        sdf=_sdf,
        bbox_min=(-outer_r, -outer_r, -hh),
        bbox_max=(outer_r, outer_r, hh),
        label="flange",
        direct_builder=(lambda: _build_annular_tube_mesh(outer_r, inner_r, height, segs=36)) if holes == 0 else None,
        resolution=36,
    )


def prim_bolt(
    head_r: float = 0.85,
    head_h: float = 0.5,
    shaft_r: float = 0.45,
    shaft_h: float = 2.2,
) -> SolidNode:
    head_r = max(0.2, float(head_r))
    head_h = max(0.1, float(head_h))
    shaft_r = _clamp(float(shaft_r), 0.1, head_r * 0.8)
    shaft_h = max(0.3, float(shaft_h))

    def _b() -> Mesh:
        head = _transform_mesh(_build_prism_mesh(6, head_r, head_r, head_h), offset=(0.0, 0.0, shaft_h * 0.5 + head_h * 0.5))
        shaft = _build_prism_mesh(24, shaft_r, shaft_r, shaft_h)
        return _merge_meshes([shaft, head], label="bolt")

    def _sdf(x: float, y: float, z: float) -> float:
        d_shaft = _sdf_cylinder(x, y, z, shaft_r, shaft_h * 0.5)
        d_head = _sdf_hex_prism(x, y, z - (shaft_h * 0.5 + head_h * 0.5), head_r, head_h * 0.5)
        return min(d_shaft, d_head)

    return SolidNode(
        sdf=_sdf,
        bbox_min=(-head_r, -head_r, -shaft_h * 0.5),
        bbox_max=(head_r, head_r, shaft_h * 0.5 + head_h),
        label="bolt",
        direct_builder=_b,
    )


def prim_enclosure(w: float = 5.0, d: float = 3.5, h: float = 1.8, wall: float = 0.28) -> SolidNode:
    w, d, h = max(0.5, float(w)), max(0.5, float(d)), max(0.4, float(h))
    wall = _clamp(float(wall), 0.08, min(w, d, h) * 0.3)
    hx, hy, hz = w * 0.5, d * 0.5, h * 0.5

    def _sdf(x: float, y: float, z: float) -> float:
        outer = _sdf_box(x, y, z, hx, hy, hz, bevel_r=min(0.12, wall * 0.4))
        inner = _sdf_box(x, y, z - wall * 0.65, hx - wall, hy - wall, hz)
        return max(outer, -inner)

    return SolidNode(
        sdf=_sdf,
        bbox_min=(-hx, -hy, -hz),
        bbox_max=(hx, hy, hz),
        label="enclosure",
        resolution=34,
    )


def prim_gear(teeth: int = 12, outer_r: float = 2.0, inner_r: float = 0.45, height: float = 0.4) -> SolidNode:
    teeth = max(6, int(teeth))
    outer_r = max(0.5, float(outer_r))
    inner_r = _clamp(float(inner_r), 0.1, outer_r * 0.5)
    height = max(0.1, float(height))
    hh = height * 0.5
    return SolidNode(
        sdf=lambda x, y, z: max(_sdf_cylinder(x, y, z, outer_r, hh), -_sdf_cylinder(x, y, z, inner_r, hh + 0.1)),
        bbox_min=(-outer_r, -outer_r, -hh),
        bbox_max=(outer_r, outer_r, hh),
        label="gear",
        direct_builder=lambda: _build_gear_mesh(teeth=teeth, outer_r=outer_r, inner_r=inner_r, h=height),
    )


def prim_mug(r: float = 1.2, h: float = 2.4, wall: float = 0.16) -> SolidNode:
    r = max(0.4, float(r))
    h = max(0.8, float(h))
    wall = _clamp(float(wall), 0.08, r * 0.4)
    hh = h * 0.5

    def _sdf(x: float, y: float, z: float) -> float:
        body = _sdf_cylinder(x, y, z, r, hh)
        cavity = _sdf_cylinder(x, y, z - wall, r - wall, hh)
        cup = max(body, -cavity)
        # Ручка (тор в плоскости XZ с правой стороны)
        hx = x - (r + r * 0.25)
        q = math.sqrt(hx * hx + z * z) - (h * 0.28)
        handle = math.sqrt(q * q + y * y) - (wall * 0.72)
        return min(cup, handle)

    return SolidNode(
        sdf=_sdf,
        bbox_min=(-r - 0.1, -r - 0.1, -hh),
        bbox_max=(r + r * 0.65, r + 0.1, hh),
        label="mug",
        resolution=34,
    )


# ------------------------------------------------------- Pipe-DSL парсер и интерпретатор

def _split_top_level(text: str, sep: str) -> list[str]:
    parts: list[str] = []
    cur: list[str] = []
    depth = 0
    quote: str | None = None
    for ch in text:
        if quote is not None:
            cur.append(ch)
            if ch == quote:
                quote = None
            continue
        if ch in ('"', "'"):
            quote = ch
            cur.append(ch)
        elif ch in ("(", "["):
            depth += 1
            cur.append(ch)
        elif ch in (")", "]"):
            depth = max(0, depth - 1)
            cur.append(ch)
        elif ch == sep and depth == 0:
            s = "".join(cur).strip()
            if s:
                parts.append(s)
            cur = []
        else:
            cur.append(ch)
    tail = "".join(cur).strip()
    if tail:
        parts.append(tail)
    return parts


def _parse_scalar(raw: str) -> Any:
    s = raw.strip()
    if (len(s) >= 2) and ((s[0] == '"' and s[-1] == '"') or (s[0] == "'" and s[-1] == "'")):
        return s[1:-1]
    low = s.lower()
    if low == "true":
        return True
    if low == "false":
        return False
    try:
        if "." in s or "e" in low:
            return float(s)
        return int(s)
    except ValueError:
        return s


_CALL_RE = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)\s*(?:\((.*)\))?$", re.DOTALL)


def _eval_call_expr(expr: str) -> SolidNode:
    stages = _split_top_level(expr.strip(), "|")
    if not stages:
        raise ValueError("Пустое выражение 3D-сцены.")

    cur: SolidNode | None = None
    for idx, stage in enumerate(stages):
        m = _CALL_RE.match(stage.strip())
        if not m:
            raise ValueError(f"Некорректный шаг pipe-DSL: «{stage}»")
        fn = m.group(1).lower()
        arg_str = (m.group(2) or "").strip()
        raw_args = _split_top_level(arg_str, ",") if arg_str else []

        pos_args: list[Any] = []
        kw_args: dict[str, Any] = {}
        raw_pos_exprs: list[str] = []
        for a in raw_args:
            if "=" in a:
                # Осторожно: "=" может быть только верхнего уровня без скобок в ключе
                eq_idx = a.find("=")
                k_part = a[:eq_idx].strip()
                v_part = a[eq_idx + 1 :].strip()
                if re.match(r"^[A-Za-z_][A-Za-z0-9_]*$", k_part):
                    kw_args[k_part] = _parse_scalar(v_part)
                    continue
            raw_pos_exprs.append(a)
            pos_args.append(_parse_scalar(a))

        if idx == 0:
            builders: dict[str, Callable[..., SolidNode]] = {
                "box": prim_box,
                "cube": prim_box,
                "cylinder": prim_cylinder,
                "cyl": prim_cylinder,
                "cone": prim_cone,
                "sphere": prim_sphere,
                "torus": prim_torus,
                "prism": prim_prism,
                "flange": prim_flange,
                "bolt": prim_bolt,
                "enclosure": prim_enclosure,
                "gear": prim_gear,
                "mug": prim_mug,
            }
            if fn not in builders:
                raise ValueError(f"Неизвестный 3D-примитив: «{fn}».")
            cur = builders[fn](*pos_args, **kw_args)
            continue

        assert cur is not None
        if fn in ("translate", "move"):
            ox = float(kw_args.get("x", pos_args[0] if len(pos_args) > 0 else 0.0))
            oy = float(kw_args.get("y", pos_args[1] if len(pos_args) > 1 else 0.0))
            oz = float(kw_args.get("z", pos_args[2] if len(pos_args) > 2 else 0.0))
            cur = _transform_solid(cur, offset=(ox, oy, oz))
        elif fn == "rotate":
            rx = float(kw_args.get("rx", kw_args.get("x", pos_args[0] if len(pos_args) > 0 else 0.0)))
            ry = float(kw_args.get("ry", kw_args.get("y", pos_args[1] if len(pos_args) > 1 else 0.0)))
            rz = float(kw_args.get("rz", kw_args.get("z", pos_args[2] if len(pos_args) > 2 else 0.0)))
            cur = _transform_solid(cur, rot_deg=(rx, ry, rz))
        elif fn == "scale":
            if len(pos_args) == 1 and not kw_args:
                s = float(pos_args[0])
                sv = (s, s, s)
            else:
                sv = (
                    float(kw_args.get("x", pos_args[0] if len(pos_args) > 0 else 1.0)),
                    float(kw_args.get("y", pos_args[1] if len(pos_args) > 1 else 1.0)),
                    float(kw_args.get("z", pos_args[2] if len(pos_args) > 2 else 1.0)),
                )
            cur = _transform_solid(cur, scale_v=sv)
        elif fn == "color":
            c_val = str(kw_args.get("hex", pos_args[0] if pos_args else "#38BDF8"))
            cur = SolidNode(cur.sdf, cur.bbox_min, cur.bbox_max, color=c_val, label=cur.label, direct_builder=cur.direct_builder, resolution=cur.resolution)
        elif fn == "bevel":
            amt = _clamp(float(kw_args.get("amount", pos_args[0] if pos_args else 0.08)), 0.01, 0.4)
            base_sdf = cur.sdf
            cur = SolidNode(
                sdf=lambda x, y, z, s=base_sdf, a=amt: s(x, y, z) - a * 0.25,
                bbox_min=(cur.bbox_min[0] - amt, cur.bbox_min[1] - amt, cur.bbox_min[2] - amt),
                bbox_max=(cur.bbox_max[0] + amt, cur.bbox_max[1] + amt, cur.bbox_max[2] + amt),
                color=cur.color,
                label=cur.label,
                direct_builder=None,
                resolution=cur.resolution,
            )
        elif fn == "shell":
            th = _clamp(float(kw_args.get("thickness", pos_args[0] if pos_args else 0.18)), 0.05, 0.8)
            base_sdf = cur.sdf
            cur = SolidNode(
                sdf=lambda x, y, z, s=base_sdf, t=th * 0.5: abs(s(x, y, z)) - t,
                bbox_min=(cur.bbox_min[0] - th, cur.bbox_min[1] - th, cur.bbox_min[2] - th),
                bbox_max=(cur.bbox_max[0] + th, cur.bbox_max[1] + th, cur.bbox_max[2] + th),
                color=cur.color,
                label=cur.label,
                direct_builder=None,
                resolution=cur.resolution,
            )
        elif fn in ("cut", "union", "intersect"):
            if not raw_pos_exprs:
                raise ValueError(f"Операции «{fn}» требуется вложенный 3D-объект.")
            other = _eval_call_expr(raw_pos_exprs[0])
            s1, s2 = cur.sdf, other.sdf
            if fn == "cut":
                comb = lambda x, y, z, a=s1, b=s2: max(a(x, y, z), -b(x, y, z))
                bmin, bmax = cur.bbox_min, cur.bbox_max
            elif fn == "union":
                comb = lambda x, y, z, a=s1, b=s2: min(a(x, y, z), b(x, y, z))
                bmin = tuple(min(cur.bbox_min[k], other.bbox_min[k]) for k in range(3))  # type: ignore
                bmax = tuple(max(cur.bbox_max[k], other.bbox_max[k]) for k in range(3))  # type: ignore
            else:
                comb = lambda x, y, z, a=s1, b=s2: max(a(x, y, z), b(x, y, z))
                bmin = tuple(max(cur.bbox_min[k], other.bbox_min[k]) for k in range(3))  # type: ignore
                bmax = tuple(min(cur.bbox_max[k], other.bbox_max[k]) for k in range(3))  # type: ignore
            cur = SolidNode(comb, bmin, bmax, color=cur.color, label=cur.label, direct_builder=None, resolution=cur.resolution)
        elif fn == "array":
            nx = max(1, min(6, int(kw_args.get("nx", pos_args[0] if len(pos_args) > 0 else 2))))
            ny = max(1, min(6, int(kw_args.get("ny", pos_args[1] if len(pos_args) > 1 else 1))))
            dx = float(kw_args.get("dx", pos_args[2] if len(pos_args) > 2 else 2.5))
            dy = float(kw_args.get("dy", pos_args[3] if len(pos_args) > 3 else 2.5))
            base_node = cur
            bmin = base_node.bbox_min
            bmax = (
                base_node.bbox_max[0] + (nx - 1) * max(0.0, dx),
                base_node.bbox_max[1] + (ny - 1) * max(0.0, dy),
                base_node.bbox_max[2],
            )
            min_x = min(base_node.bbox_min[0], base_node.bbox_min[0] + (nx - 1) * dx)
            min_y = min(base_node.bbox_min[1], base_node.bbox_min[1] + (ny - 1) * dy)
            max_x = max(base_node.bbox_max[0], base_node.bbox_max[0] + (nx - 1) * dx)
            max_y = max(base_node.bbox_max[1], base_node.bbox_max[1] + (ny - 1) * dy)
            bmin = (min_x, min_y, base_node.bbox_min[2])
            bmax = (max_x, max_y, base_node.bbox_max[2])

            def _arr_sdf(x: float, y: float, z: float, bn=base_node) -> float:
                best = 1e9
                for ix in range(nx):
                    for iy in range(ny):
                        d_cur = bn.sdf(x - ix * dx, y - iy * dy, z)
                        if d_cur < best:
                            best = d_cur
                return best

            new_b = None
            if base_node.direct_builder is not None:
                def _arr_mesh(bn=base_node) -> Mesh:
                    src_m = bn.direct_builder()  # type: ignore[misc]
                    parts = [_transform_mesh(src_m, offset=(ix * dx, iy * dy, 0.0)) for ix in range(nx) for iy in range(ny)]
                    return _merge_meshes(parts, label=bn.label, color=bn.color)
                new_b = _arr_mesh

            cur = SolidNode(_arr_sdf, bmin, bmax, color=cur.color, label=cur.label, direct_builder=new_b, resolution=cur.resolution)
        else:
            raise ValueError(f"Неизвестная операция pipe-DSL: «{fn}».")

    assert cur is not None
    return cur


def eval_pipe(expr: str, *, resolution: int = 34) -> Mesh:
    """Скомпилировать выражение pipe-DSL в готовую водонепроницаемую 3D-сетку."""
    node = _eval_call_expr(expr)
    return node.to_mesh(resolution=resolution)


# ------------------------------------------------------- Экспортеры (.stl/.obj/.glb/.svg)

def export_stl(mesh: Mesh, path: str | Path) -> Path:
    """Экспорт бинарного STL для 3D-печати и слайсеров."""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    header = b"Noah CAD3D binary STL".ljust(80, b"\x00")[:80]
    buf = bytearray(header)
    buf.extend(struct.pack("<I", len(mesh.faces)))
    vs = mesh.vertices
    for i0, i1, i2 in mesh.faces:
        v0, v1, v2 = vs[i0], vs[i1], vs[i2]
        nrm = _v_norm(_v_cross(_v_sub(v1, v0), _v_sub(v2, v0)))
        buf.extend(struct.pack("<3f3f3f3fH", *nrm, *v0, *v1, *v2, 0))
    p.write_bytes(bytes(buf))
    return p


def export_obj(mesh: Mesh, path: str | Path) -> Path:
    """Экспорт Wavefront OBJ с нормалями."""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    lines = [f"# Noah CAD3D OBJ ({mesh.label})", f"o {mesh.label}"]
    for vx, vy, vz in mesh.vertices:
        lines.append(f"v {vx:.6f} {vy:.6f} {vz:.6f}")
    vs = mesh.vertices
    for idx, (i0, i1, i2) in enumerate(mesh.faces, 1):
        nrm = _v_norm(_v_cross(_v_sub(vs[i1], vs[i0]), _v_sub(vs[i2], vs[i0])))
        lines.append(f"vn {nrm[0]:.6f} {nrm[1]:.6f} {nrm[2]:.6f}")
        lines.append(f"f {i0+1}//{idx} {i1+1}//{idx} {i2+1}//{idx}")
    p.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return p


def export_glb(mesh: Mesh, path: str | Path) -> Path:
    """Экспорт валидного glTF 2.0 binary (.glb) на чистом Python."""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    vs = mesh.vertices
    # Плоские треугольники с пер-гранными нормалями для чёткой геометрии
    pos_buf = bytearray()
    nrm_buf = bytearray()
    idx_buf = bytearray()
    min_v = [1e9, 1e9, 1e9]
    max_v = [-1e9, -1e9, -1e9]
    vcount = 0
    for i0, i1, i2 in mesh.faces:
        pts = (vs[i0], vs[i1], vs[i2])
        nrm = _v_norm(_v_cross(_v_sub(pts[1], pts[0]), _v_sub(pts[2], pts[0])))
        for pt in pts:
            for k in range(3):
                if pt[k] < min_v[k]:
                    min_v[k] = pt[k]
                if pt[k] > max_v[k]:
                    max_v[k] = pt[k]
            pos_buf.extend(struct.pack("<3f", *pt))
            nrm_buf.extend(struct.pack("<3f", *nrm))
            idx_buf.extend(struct.pack("<I", vcount))
            vcount += 1
    if vcount == 0:
        min_v = [0.0, 0.0, 0.0]
        max_v = [0.0, 0.0, 0.0]

    bin_blob = bytes(pos_buf + nrm_buf + idx_buf)
    bin_pad = (-len(bin_blob)) % 4
    bin_blob += b"\x00" * bin_pad

    r, g, b = _hex_to_rgb(mesh.color)
    pos_len = len(pos_buf)
    nrm_len = len(nrm_buf)
    idx_len = len(idx_buf)
    gltf = {
        "asset": {"version": "2.0", "generator": "Noah CAD3D"},
        "scene": 0,
        "scenes": [{"nodes": [0]}],
        "nodes": [{"mesh": 0, "name": mesh.label}],
        "materials": [{
            "name": "NoahMat",
            "pbrMetallicRoughness": {
                "baseColorFactor": [round(r / 255.0, 4), round(g / 255.0, 4), round(b / 255.0, 4), 1.0],
                "metallicFactor": 0.25,
                "roughnessFactor": 0.45,
            },
        }],
        "meshes": [{
            "name": mesh.label,
            "primitives": [{"attributes": {"POSITION": 0, "NORMAL": 1}, "indices": 2, "material": 0}],
        }],
        "buffers": [{"byteLength": len(bin_blob)}],
        "bufferViews": [
            {"buffer": 0, "byteOffset": 0, "byteLength": pos_len, "target": 34962},
            {"buffer": 0, "byteOffset": pos_len, "byteLength": nrm_len, "target": 34962},
            {"buffer": 0, "byteOffset": pos_len + nrm_len, "byteLength": idx_len, "target": 34963},
        ],
        "accessors": [
            {"bufferView": 0, "componentType": 5126, "count": vcount, "type": "VEC3", "min": [round(x, 5) for x in min_v], "max": [round(x, 5) for x in max_v]},
            {"bufferView": 1, "componentType": 5126, "count": vcount, "type": "VEC3"},
            {"bufferView": 2, "componentType": 5125, "count": vcount, "type": "SCALAR"},
        ],
    }
    json_bytes = json.dumps(gltf, separators=(",", ":")).encode("utf-8")
    json_pad = (-len(json_bytes)) % 4
    json_bytes += b" " * json_pad

    total_len = 12 + 8 + len(json_bytes) + 8 + len(bin_blob)
    header = struct.pack("<III", 0x46546C67, 2, total_len)
    j_chunk = struct.pack("<II", len(json_bytes), 0x4E4F534A) + json_bytes
    b_chunk = struct.pack("<II", len(bin_blob), 0x004E4942) + bin_blob
    p.write_bytes(header + j_chunk + b_chunk)
    return p


def export_svg(mesh: Mesh, path: str | Path, width: int = 640, height: int = 440) -> Path:
    """Нулевой GPU студийный изометрический рендер модели в SVG."""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    lo, hi = mesh.bounds()
    cx = 0.5 * (lo[0] + hi[0])
    cy = 0.5 * (lo[1] + hi[1])
    cz = 0.5 * (lo[2] + hi[2])
    span = max(0.5, max(hi[0] - lo[0], hi[1] - lo[1], hi[2] - lo[2]))
    scale = min(width, height) * 0.52 / span

    # Изометрическая проекция (yaw=38°, pitch=26°)
    yaw = math.radians(38.0)
    pitch = math.radians(26.0)
    cyaw, syaw = math.cos(yaw), math.sin(yaw)
    cpit, spit = math.cos(pitch), math.sin(pitch)

    def _proj(pt: Vec3) -> tuple[float, float, float]:
        x, y, z = pt[0] - cx, pt[1] - cy, pt[2] - cz
        xr = x * cyaw - y * syaw
        yr = x * syaw + y * cyaw
        yp = yr * cpit - z * spit
        zp = yr * spit + z * cpit
        sx = width * 0.5 + xr * scale
        sy = height * 0.52 - zp * scale
        return (sx, sy, yp)

    light = _v_norm((0.55, -0.45, 0.72))
    r0, g0, b0 = _hex_to_rgb(mesh.color)
    vs = mesh.vertices
    projected = [_proj(v) for v in vs]

    polys: list[tuple[float, str, str]] = []
    for i0, i1, i2 in mesh.faces:
        p0, p1, p2 = vs[i0], vs[i1], vs[i2]
        nrm = _v_norm(_v_cross(_v_sub(p1, p0), _v_sub(p2, p0)))
        q0, q1, q2 = projected[i0], projected[i1], projected[i2]
        # Отсечение задних граней в экранном пространстве (2D cross)
        area2 = (q1[0] - q0[0]) * (q2[1] - q0[1]) - (q1[1] - q0[1]) * (q2[0] - q0[0])
        if area2 > 0:
            continue
        depth = (q0[2] + q1[2] + q2[2]) / 3.0
        lambert = max(0.18, min(1.0, 0.34 + 0.66 * max(0.0, _v_dot(nrm, light))))
        cr = int(_clamp(r0 * lambert, 0, 255))
        cg = int(_clamp(g0 * lambert, 0, 255))
        cb = int(_clamp(b0 * lambert, 0, 255))
        pts_attr = f"{q0[0]:.1f},{q0[1]:.1f} {q1[0]:.1f},{q1[1]:.1f} {q2[0]:.1f},{q2[1]:.1f}"
        polys.append((depth, pts_attr, f"rgb({cr},{cg},{cb})"))

    polys.sort(key=lambda t: t[0], reverse=True)
    dims = mesh.dimensions()
    poly_lines = [
        f'<polygon points="{pts}" fill="{col}" stroke="rgba(10,16,28,0.22)" stroke-width="0.6" stroke-linejoin="round"/>'
        for _, pts, col in polys
    ]
    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" width="{width}" height="{height}">'
        '<rect width="100%" height="100%" fill="#0b1220"/>'
        f'<text x="18" y="26" fill="#93c5fd" font-family="monospace" font-size="13" font-weight="700">'
        f'NOAH CAD3D · {mesh.label} · {dims[0]}×{dims[1]}×{dims[2]} · {len(mesh.faces)} tris</text>'
        + "".join(poly_lines)
        + "</svg>\n"
    )
    p.write_text(svg, encoding="utf-8")
    return p


CAD_PRESETS: dict[str, str] = {
    "flange": "flange(outer_r=3.0, inner_r=1.0, height=0.5, holes=6, hole_r=0.24) | color(\"#64748b\")",
    "bolt": "bolt(head_r=0.85, head_h=0.5, shaft_r=0.45, shaft_h=2.2) | color(\"#94a3b8\")",
    "enclosure": "enclosure(w=5.0, d=3.4, h=1.8, wall=0.25) | color(\"#0ea5e9\")",
    "gear": "gear(teeth=14, outer_r=2.2, inner_r=0.5, height=0.45) | color(\"#f59e0b\")",
    "mug": "mug(r=1.1, h=2.3, wall=0.15) | color(\"#fb7185\")",
    "bracket": "box(4.0, 2.0, 0.5) | cut(cylinder(r=0.55, h=1.2)) | color(\"#38bdf8\")",
}

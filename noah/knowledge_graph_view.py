"""Визуализация и синхронизация Графа знаний Ноя (clean-room).

Включает:
  • ``sync_personal_to_graph(knowledge, personal)`` — объединяет факты Разума,
    заметки (cognify) и личные данные (предпочтения, проекты, контакты) в граф;
  • ``compute_force_layout(nodes, edges)`` — детерминированный spring/force-directed
    алгоритм раскладки узлов в нормированных координатах [0.08..0.92] на чистом Python;
  • ``collect_graph_snapshot(knowledge, personal, query)`` — сбор подграфа и раскладки;
  • ``create_knowledge_graph_canvas()`` — интерактивный виджет QPainter с
    перетаскиванием узлов, подсветкой соседей и выбором узла кликом.
"""
from __future__ import annotations

import math
import random
from typing import Any


_CATEGORY_COLORS = {
    "user": "#22d3ee",
    "person": "#f472b6",
    "project": "#a78bfa",
    "preference": "#34d399",
    "skill": "#fbbf24",
    "entity": "#60a5fa",
}


def _classify_node(name: str, kind: str, rels: list[str]) -> str:
    n_low = (name or "").strip().lower()
    k_low = (kind or "").strip().lower()
    rel_join = " ".join(r.lower() for r in rels)
    if n_low in ("пользователь", "хозяин", "user", "я", "ной"):
        return "user"
    if "контакт" in rel_join or "зовут" in rel_join or "персон" in k_low or "person" in k_low:
        return "person"
    if "проект" in rel_join or "путь" in rel_join or "project" in k_low:
        return "project"
    if "предпочита" in rel_join or "привыч" in rel_join or "любит" in rel_join or "вкус" in k_low:
        return "preference"
    if "использу" in rel_join or "навык" in rel_join or "skill" in k_low or "работает" in rel_join:
        return "skill"
    return "entity"


def sync_personal_to_graph(
    knowledge: Any,
    personal: Any = None,
    semantic: Any = None,
    *,
    max_notes: int = 80,
) -> dict[str, int]:
    """Синхронизировать заметки Разума и PersonalStore в SQLite граф знаний без дублей."""
    if knowledge is None:
        return {"added_edges": 0, "notes_scanned": 0}

    added = 0
    notes_scanned = 0

    existing_raw = knowledge.graph_export() or {}
    existing_edges: set[tuple[str, str, str]] = {
        (str(e.get("src") or ""), str(e.get("dst") or ""), str(e.get("relation") or ""))
        for e in (existing_raw.get("edges") or [])
    }

    def _link_once(src: str, dst: str, rel: str) -> None:
        nonlocal added
        s = str(src or "").strip()[:80]
        d = str(dst or "").strip()[:80]
        r = str(rel or "связь").strip()[:60]
        if not s or not d or s == d:
            return
        key = (s, d, r)
        if key in existing_edges:
            return
        if knowledge.graph_link(s, d, r):
            existing_edges.add(key)
            added += 1

    # 1. Извлечение триплетов из текстовых заметок Разума
    try:
        from noah.mind.knowledge import extract_knowledge_triplets
        for n in (knowledge.notes(limit=max_notes) or []):
            notes_scanned += 1
            txt = str(n.get("content") or "").strip()
            if not txt:
                continue
            for s, rel, d in extract_knowledge_triplets(txt):
                _link_once(s, d, rel)
            if semantic is not None:
                try:
                    semantic.cognify(
                        txt,
                        source=str(n.get("source") or "память"),
                        store_note=False,
                        note_id=int(n.get("id") or 0),
                    )
                except Exception:
                    pass
    except Exception:
        pass

    # 2. Личные данные из PersonalStore (вкусы, проекты, контакты)
    if personal is not None:
        try:
            for p in (personal.prefs_list() or []):
                cat = str(p.get("category") or "интерес").strip()
                val = str(p.get("value") or "").strip()
                if val:
                    _link_once("Пользователь", val, f"предпочитает ({cat})")
        except Exception:
            pass

        try:
            for pr in (personal.projects_list() or []):
                pname = str(pr.get("name") or "").strip()
                ppath = str(pr.get("path") or "").strip()
                if pname:
                    _link_once("Пользователь", pname, "проект")
                    if ppath:
                        short_p = ppath if len(ppath) <= 44 else "…" + ppath[-43:]
                        _link_once(pname, short_p, "путь")
        except Exception:
            pass

        try:
            for ct in (personal.contacts_list() or []):
                cname = str(ct.get("name") or "").strip()
                if cname:
                    _link_once("Пользователь", cname, "контакт")
        except Exception:
            pass

    return {"added_edges": added, "notes_scanned": notes_scanned}


def compute_force_layout(
    nodes: list[dict[str, Any]],
    edges: list[dict[str, Any]],
    *,
    iterations: int = 80,
    seed: int = 42,
) -> list[dict[str, Any]]:
    """Детерминированная force-directed раскладка в нормированных координатах [0.09..0.91]."""
    n = len(nodes)
    if n == 0:
        return []
    if n == 1:
        out = dict(nodes[0])
        out["x"] = 0.5
        out["y"] = 0.5
        return [out]

    rng = random.Random(seed)
    idx_by_name = {str(nd["name"]): i for i, nd in enumerate(nodes)}
    pos_x = [0.0] * n
    pos_y = [0.0] * n

    # Начальная инициализация по окружности (главный узел «Пользователь» — в центр)
    for i, nd in enumerate(nodes):
        if nd.get("category") == "user":
            pos_x[i] = 0.5
            pos_y[i] = 0.5
        else:
            angle = (2.0 * math.pi * i) / max(1, n)
            rad = 0.26 + rng.uniform(-0.04, 0.06)
            pos_x[i] = 0.5 + rad * math.cos(angle)
            pos_y[i] = 0.5 + rad * math.sin(angle)

    edge_pairs: list[tuple[int, int]] = []
    for e in edges:
        si = idx_by_name.get(str(e.get("src") or ""))
        di = idx_by_name.get(str(e.get("dst") or ""))
        if si is not None and di is not None and si != di:
            edge_pairs.append((si, di))

    area = 0.72
    k = math.sqrt(area / max(1, n)) * 0.85

    for it in range(iterations):
        disp_x = [0.0] * n
        disp_y = [0.0] * n

        # Отталкивание всех пар
        for i in range(n):
            for j in range(i + 1, n):
                dx = pos_x[i] - pos_x[j]
                dy = pos_y[i] - pos_y[j]
                dist = math.hypot(dx, dy)
                if dist < 1e-4:
                    dx, dy = rng.uniform(-0.01, 0.01), rng.uniform(-0.01, 0.01)
                    dist = math.hypot(dx, dy) or 1e-3
                rep = (k * k) / dist
                ux, uy = dx / dist, dy / dist
                disp_x[i] += ux * rep
                disp_y[i] += uy * rep
                disp_x[j] -= ux * rep
                disp_y[j] -= uy * rep

        # Притяжение по рёбрам
        for si, di in edge_pairs:
            dx = pos_x[si] - pos_x[di]
            dy = pos_y[si] - pos_y[di]
            dist = math.hypot(dx, dy)
            if dist < 1e-4:
                continue
            att = (dist * dist) / max(1e-4, k)
            ux, uy = dx / dist, dy / dist
            disp_x[si] -= ux * att
            disp_y[si] -= uy * att
            disp_x[di] += ux * att
            disp_y[di] += uy * att

        # Мягкое притяжение к центру, чтобы компоненты не улетали к краям
        for i, nd in enumerate(nodes):
            grav = 0.14 if nd.get("category") == "user" else 0.04
            disp_x[i] += (0.5 - pos_x[i]) * grav
            disp_y[i] += (0.5 - pos_y[i]) * grav

        temp = 0.11 * (1.0 - it / max(1, iterations + 4))
        for i in range(n):
            dx, dy = disp_x[i], disp_y[i]
            d = math.hypot(dx, dy)
            if d > 1e-6:
                step = min(d, temp)
                pos_x[i] += (dx / d) * step
                pos_y[i] += (dy / d) * step
            pos_x[i] = max(0.08, min(0.92, pos_x[i]))
            pos_y[i] = max(0.10, min(0.90, pos_y[i]))

    # Финальная нормализация разброса в [0.09..0.91]
    min_x, max_x = min(pos_x), max(pos_x)
    min_y, max_y = min(pos_y), max(pos_y)
    span_x = max(0.08, max_x - min_x)
    span_y = max(0.08, max_y - min_y)

    result: list[dict[str, Any]] = []
    for i, nd in enumerate(nodes):
        copy_nd = dict(nd)
        copy_nd["x"] = round(0.10 + ((pos_x[i] - min_x) / span_x) * 0.80, 4)
        copy_nd["y"] = round(0.12 + ((pos_y[i] - min_y) / span_y) * 0.76, 4)
        result.append(copy_nd)
    return result


def collect_graph_snapshot(
    knowledge: Any,
    personal: Any = None,
    semantic: Any = None,
    *,
    query: str = "",
    max_nodes: int = 40,
    max_edges: int = 85,
    auto_sync: bool = False,
) -> dict[str, Any]:
    """Собрать снимок графа знаний + вычислить раскладку узлов для UI и инструментов."""
    synced = {"added_edges": 0, "notes_scanned": 0}
    if knowledge is None:
        return {
            "nodes": [],
            "edges": [],
            "stats": {"total_nodes": 0, "total_edges": 0, "shown_nodes": 0, "shown_edges": 0},
            "synced": synced,
        }

    st_before = knowledge.graph_stats() or {"nodes": 0, "edges": 0}
    if auto_sync or int(st_before.get("nodes", 0) or 0) == 0:
        synced = sync_personal_to_graph(knowledge, personal=personal, semantic=semantic)

    raw = knowledge.graph_export() or {}
    all_nodes_raw = list(raw.get("nodes") or [])
    all_edges_raw = list(raw.get("edges") or [])

    # Дедупликация рёбер для чистоты визуализации
    uniq_edges: list[dict[str, str]] = []
    seen_e: set[tuple[str, str, str]] = set()
    degree: dict[str, int] = {}
    node_rels: dict[str, list[str]] = {}
    for e in all_edges_raw:
        s = str(e.get("src") or "").strip()
        d = str(e.get("dst") or "").strip()
        r = str(e.get("relation") or "связь").strip()
        if not s or not d:
            continue
        k = (s, d, r)
        if k in seen_e:
            continue
        seen_e.add(k)
        uniq_edges.append({"src": s, "dst": d, "relation": r})
        degree[s] = degree.get(s, 0) + 1
        degree[d] = degree.get(d, 0) + 1
        node_rels.setdefault(s, []).append(r)
        node_rels.setdefault(d, []).append(r)

    kind_by_name = {str(n.get("name") or ""): str(n.get("kind") or "сущность") for n in all_nodes_raw}
    q_low = str(query or "").strip().lower()

    if q_low:
        matched = {
            nm for nm in kind_by_name
            if q_low in nm.lower()
        }
        # Расширяем на 1-hop соседей найденных узлов
        neighborhood = set(matched)
        for e in uniq_edges:
            if e["src"] in matched:
                neighborhood.add(e["dst"])
            elif e["dst"] in matched:
                neighborhood.add(e["src"])
        candidate_names = sorted(
            neighborhood,
            key=lambda nm: (nm in matched, degree.get(nm, 0), nm),
            reverse=True,
        )[:max_nodes]
    else:
        candidate_names = sorted(
            kind_by_name.keys(),
            key=lambda nm: (nm.lower() == "пользователь", degree.get(nm, 0), nm),
            reverse=True,
        )[:max_nodes]

    keep = set(candidate_names)
    shown_edges = [
        e for e in uniq_edges
        if e["src"] in keep and e["dst"] in keep
    ][:max_edges]

    nodes_list: list[dict[str, Any]] = []
    for nm in candidate_names:
        knd = kind_by_name.get(nm, "сущность")
        cat = _classify_node(nm, knd, node_rels.get(nm, []))
        nodes_list.append({
            "name": nm,
            "kind": knd,
            "category": cat,
            "color": _CATEGORY_COLORS.get(cat, _CATEGORY_COLORS["entity"]),
            "degree": int(degree.get(nm, 0)),
            "matched": bool(q_low and q_low in nm.lower()),
        })

    laid_out = compute_force_layout(nodes_list, shown_edges)
    return {
        "nodes": laid_out,
        "edges": shown_edges,
        "stats": {
            "total_nodes": len(all_nodes_raw),
            "total_edges": len(uniq_edges),
            "shown_nodes": len(laid_out),
            "shown_edges": len(shown_edges),
        },
        "synced": synced,
    }


def create_knowledge_graph_canvas(parent=None):
    """Ленивый интерактивный QPainter-холст для визуализации графа знаний в UI."""
    from PySide6.QtCore import Qt, QPointF, Signal
    from PySide6.QtGui import QBrush, QColor, QFont, QPainter, QPen
    from PySide6.QtWidgets import QWidget

    class KnowledgeGraphCanvas(QWidget):
        nodeSelected = Signal(str)

        def __init__(self, p=None) -> None:
            super().__init__(p)
            self._nodes: list[dict[str, Any]] = []
            self._edges: list[dict[str, Any]] = []
            self._selected: str = ""
            self._drag_idx: int | None = None
            self.setMinimumHeight(290)
            self.setMouseTracking(True)

        def set_graph(self, snapshot: dict[str, Any] | None) -> None:
            snap = snapshot if isinstance(snapshot, dict) else {}
            self._nodes = [dict(n) for n in (snap.get("nodes") or [])]
            self._edges = [dict(e) for e in (snap.get("edges") or [])]
            names = {n.get("name") for n in self._nodes}
            if self._selected and self._selected not in names:
                self._selected = ""
            self.update()

        def set_selected(self, name: str) -> None:
            self._selected = str(name or "").strip()
            self.update()

        def _node_px(self, nd: dict[str, Any]) -> tuple[float, float, float]:
            w = max(120, self.width())
            h = max(120, self.height())
            x = float(nd.get("x", 0.5)) * w
            y = float(nd.get("y", 0.5)) * h
            deg = int(nd.get("degree", 0) or 0)
            r = 10.0 + min(10.0, deg * 1.4)
            if nd.get("category") == "user":
                r = max(r, 17.0)
            return x, y, r

        def _hit_test(self, px: float, py: float) -> int | None:
            for i in range(len(self._nodes) - 1, -1, -1):
                nx, ny, r = self._node_px(self._nodes[i])
                if math.hypot(px - nx, py - ny) <= r + 6.0:
                    return i
            return None

        def mousePressEvent(self, event) -> None:  # noqa: N802
            if event.button() == Qt.LeftButton:
                p = event.position()
                hit = self._hit_test(p.x(), p.y())
                if hit is not None:
                    self._drag_idx = hit
                    name = str(self._nodes[hit].get("name") or "")
                    self._selected = name
                    self.nodeSelected.emit(name)
                    self.update()
                    return
                self._selected = ""
                self.update()
            super().mousePressEvent(event)

        def mouseMoveEvent(self, event) -> None:  # noqa: N802
            p = event.position()
            if self._drag_idx is not None and 0 <= self._drag_idx < len(self._nodes):
                w = max(120, self.width())
                h = max(120, self.height())
                self._nodes[self._drag_idx]["x"] = max(0.06, min(0.94, p.x() / w))
                self._nodes[self._drag_idx]["y"] = max(0.08, min(0.92, p.y() / h))
                self.update()
                return
            hit = self._hit_test(p.x(), p.y())
            self.setCursor(Qt.PointingHandCursor if hit is not None else Qt.ArrowCursor)
            super().mouseMoveEvent(event)

        def mouseReleaseEvent(self, event) -> None:  # noqa: N802
            self._drag_idx = None
            super().mouseReleaseEvent(event)

        def paintEvent(self, _event) -> None:  # noqa: N802
            painter = QPainter(self)
            painter.setRenderHint(QPainter.Antialiasing, True)
            rect = self.rect().adjusted(1, 1, -1, -1)

            # Фон карточки графа
            painter.setPen(QPen(QColor("#2c2552"), 1.2))
            painter.setBrush(QBrush(QColor("#0e0c1d")))
            painter.drawRoundedRect(rect, 12, 12)

            # Мягкая сетка
            painter.setPen(QPen(QColor(139, 92, 246, 18), 1.0))
            step = 34
            for gx in range(rect.left() + step, rect.right(), step):
                painter.drawLine(gx, rect.top() + 8, gx, rect.bottom() - 8)
            for gy in range(rect.top() + step, rect.bottom(), step):
                painter.drawLine(rect.left() + 8, gy, rect.right() - 8, gy)

            if not self._nodes:
                painter.setPen(QColor("#8e88b8"))
                painter.setFont(QFont("Segoe UI", 10))
                painter.drawText(
                    rect.adjusted(18, 18, -18, -18),
                    Qt.AlignCenter | Qt.TextWordWrap,
                    "Граф знаний пока пуст. Нажмите «↻ Синхронизировать из памяти», чтобы построить связи из фактов, предпочтений и проектов.",
                )
                painter.end()
                return

            pos_map: dict[str, tuple[float, float, float]] = {}
            for nd in self._nodes:
                pos_map[str(nd.get("name") or "")] = self._node_px(nd)

            # Рёбра
            label_font = QFont("Segoe UI", 8)
            painter.setFont(label_font)
            for e in self._edges:
                src_nm = str(e.get("src") or "")
                dst_nm = str(e.get("dst") or "")
                if src_nm not in pos_map or dst_nm not in pos_map:
                    continue
                x1, y1, _ = pos_map[src_nm]
                x2, y2, r2 = pos_map[dst_nm]
                is_focus = bool(
                    self._selected and (src_nm == self._selected or dst_nm == self._selected)
                )
                edge_color = QColor("#a78bfa" if is_focus else "#3f386b")
                if self._selected and not is_focus:
                    edge_color.setAlpha(85)
                painter.setPen(QPen(edge_color, 1.8 if is_focus else 1.1))
                painter.drawLine(QPointF(x1, y1), QPointF(x2, y2))

                # Наконечник стрелки
                dx, dy = x2 - x1, y2 - y1
                dist = math.hypot(dx, dy)
                if dist > r2 + 8:
                    ux, uy = dx / dist, dy / dist
                    ax = x2 - ux * (r2 + 2)
                    ay = y2 - uy * (r2 + 2)
                    px_perp, py_perp = -uy * 4.0, ux * 4.0
                    painter.drawLine(
                        QPointF(ax, ay),
                        QPointF(ax - ux * 7 + px_perp, ay - uy * 7 + py_perp),
                    )
                    painter.drawLine(
                        QPointF(ax, ay),
                        QPointF(ax - ux * 7 - px_perp, ay - uy * 7 - py_perp),
                    )
                if is_focus:
                    rel_lbl = str(e.get("relation") or "")[:18]
                    painter.setPen(QColor("#d8ccf8"))
                    painter.drawText(
                        int((x1 + x2) / 2 - 42),
                        int((y1 + y2) / 2 - 6),
                        84,
                        16,
                        Qt.AlignCenter,
                        rel_lbl,
                    )

            # Узлы
            node_font = QFont("Segoe UI", 8)
            painter.setFont(node_font)
            for nd in self._nodes:
                nm = str(nd.get("name") or "")
                x, y, r = pos_map[nm]
                col = QColor(str(nd.get("color") or "#60a5fa"))
                is_sel = nm == self._selected or bool(nd.get("matched"))

                # Свечение вокруг узла
                glow = QColor(col)
                glow.setAlpha(72 if is_sel else 36)
                painter.setPen(Qt.NoPen)
                painter.setBrush(QBrush(glow))
                painter.drawEllipse(QPointF(x, y), r + (6 if is_sel else 3), r + (6 if is_sel else 3))

                painter.setPen(QPen(QColor("#ffffff") if is_sel else col.lighter(135), 2.0 if is_sel else 1.2))
                painter.setBrush(QBrush(col.darker(115)))
                painter.drawEllipse(QPointF(x, y), r, r)

                lbl = nm if len(nm) <= 20 else nm[:19] + "…"
                painter.setPen(QColor("#f8f7ff") if is_sel else QColor("#d0cbe8"))
                painter.drawText(
                    int(x - 64),
                    int(y + r + 3),
                    128,
                    18,
                    Qt.AlignHCenter | Qt.AlignTop,
                    lbl,
                )

            painter.end()

    return KnowledgeGraphCanvas(parent)

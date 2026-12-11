"""Карта архитектуры Ноя.

По репозиторию (Python/JS/TS/Go/Rust) или текстовому описанию строит
интерактивную карту архитектуры:
- ориентированный граф зависимостей модулей/сервисов;
- статический SVG (`archmap.svg`) + PNG (`archmap.png`);
- полностью оффлайновый интерактивный HTML-просмотрщик (`archmap.html`) с
  zoom/pan, перетаскиванием узлов, поиском, фильтром по слоям, инспектором
  входящих/исходящих связей и кнопками экспорта SVG/PNG.

Действия:
  archmap_status   — safe   : доступность картографии.
  archmap_generate — confirm: построить карту архитектуры → SVG/HTML/PNG.
"""
import html as _html
import json
import os
import re

from noah.actions.registry import Action, register
from noah.paths import app_data_dir

_IMPORT_RE = re.compile(r"^\s*(?:from\s+([a-zA-Z0-9_\.]*)\s+import|import\s+([a-zA-Z0-9_\.]+))")
_JS_IMPORT_RE = re.compile(r"""(?:from\s+|require\s*\(\s*|import\s*\(\s*)['"](\.[^'"]+)['"]""")
_LAYER_MAP = {
    "core": "ядро",
    "actions": "действия",
    "mind": "разум",
    "ui": "интерфейс",
    "skills": "навыки",
    "brains": "мозги",
    "remote": "сеть",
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


def _modules(root_dir: str | None = None) -> "dict[str, str]":
    """Все исходные модули проекта (Python + JS/TS): имя -> полный путь."""
    root = os.path.abspath(root_dir) if root_dir else _pkg_root()
    out = {}
    skip_dirs = {".git", "__pycache__", "node_modules", ".venv", "venv", "dist", "build", ".pytest_cache", "vendor"}
    for dirpath, dirs, files in os.walk(root):
        dirs[:] = [d for d in sorted(dirs) if d not in skip_dirs and not d.startswith(".")]
        for fn in sorted(files):
            low = fn.lower()
            if not (low.endswith(".py") or low.endswith(".js") or low.endswith(".ts")
                    or low.endswith(".jsx") or low.endswith(".tsx")):
                continue
            if fn.startswith("__") and fn != "__init__.py":
                continue
            rel = os.path.relpath(os.path.join(dirpath, fn), root)
            stem = rel.rsplit(".", 1)[0]
            parts = stem.split(os.sep)
            if parts[-1] in ("__init__", "index"):
                parts = parts[:-1]
            if not parts:
                continue
            mod = ".".join(parts)
            out[mod] = os.path.join(dirpath, fn)
    return out


def _layer(mod: str) -> str:
    top = mod.split(".")[0].lower()
    if top in _LAYER_MAP:
        return _LAYER_MAP[top]
    if any(k in top for k in ("api", "server", "gateway", "remote", "http")):
        return "сеть"
    if any(k in top for k in ("db", "store", "data", "model", "mind", "rag")):
        return "разум"
    if any(k in top for k in ("ui", "view", "web", "client", "frontend")):
        return "интерфейс"
    return "другое"


def _norm_target(target: str) -> str:
    """Нормализовать имя импортированного модуля к ключу known (без `noah.`)."""
    t = str(target or "").strip()
    if t.startswith("noah."):
        t = t[len("noah."):]
    return t


def _deps(mod: str, path: str, known: "dict[str, str]") -> "set[str]":
    deps = set()
    low = path.lower()
    try:
        with open(path, encoding="utf-8", errors="ignore") as f:
            for line in f:
                if low.endswith(".py"):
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
                else:
                    for jm in _JS_IMPORT_RE.finditer(line):
                        rel_imp = jm.group(1).lstrip("./").replace("/", ".")
                        for cand in (rel_imp, rel_imp.split(".")[0]):
                            if cand in known and cand != mod:
                                deps.add(cand)
                                break
    except Exception:
        pass
    return deps


def _is_git_url(val: str) -> bool:
    s = str(val or "").strip().lower()
    return s.startswith(("https://", "http://", "git@", "ssh://"))


def _safe_extract_zip(zf, dest: str, *, max_files: int = 15000, max_total_bytes: int = 512 * 1024 * 1024) -> None:
    """Безопасно распаковать ZIP (защита от Zip Slip, symlink-побегов и zip-бомб)."""
    import shutil as _shutil
    import stat as _stat
    from pathlib import Path as _Path

    dest_root = _Path(dest).resolve()
    dest_root.mkdir(parents=True, exist_ok=True)
    infos = zf.infolist()
    if len(infos) > max_files:
        raise ValueError(f"ZIP содержит слишком много файлов ({len(infos)} > {max_files})")
    total_bytes = 0
    for info in infos:
        name = str(info.filename or "").replace("\\", "/")
        if not name or name.startswith("/") or (len(name) >= 2 and name[1] == ":"):
            raise ValueError(f"Опасный путь в ZIP: {info.filename!r}")
        parts = [p for p in name.split("/") if p and p != "."]
        if any(p == ".." for p in parts):
            raise ValueError(f"Path traversal в ZIP: {info.filename!r}")
        if not parts:
            continue
        mode = (info.external_attr >> 16) & 0o170000
        if _stat.S_ISLNK(mode):
            raise ValueError(f"Символьная ссылка в ZIP отклонена: {info.filename!r}")
        target = (dest_root / _Path(*parts)).resolve()
        if not target.is_relative_to(dest_root):
            raise ValueError(f"Выход за пределы каталога в ZIP: {info.filename!r}")
        if info.is_dir():
            target.mkdir(parents=True, exist_ok=True)
            continue
        if info.file_size > 64 * 1024 * 1024:
            raise ValueError(f"Слишком большой файл в ZIP ({info.file_size} Б): {info.filename!r}")
        total_bytes += max(0, int(info.file_size or 0))
        if total_bytes > max_total_bytes:
            raise ValueError("Превышен суммарный лимит распаковки ZIP")
        target.parent.mkdir(parents=True, exist_ok=True)
        with zf.open(info, "r") as src, open(target, "wb") as dst:
            _shutil.copyfileobj(src, dst, length=65536)


def _fetch_remote_repo(url: str) -> tuple[str | None, str]:
    """Склонировать или скачать zip GitHub/Git репозитория в локальный кэш для archmap."""
    import io
    import shutil
    import subprocess
    import zipfile
    from urllib.parse import urlparse

    raw_url = str(url or "").strip()
    parsed = urlparse(raw_url)
    host = (parsed.hostname or "").lower()
    if host:
        try:
            from noah.supervisor import guard_outbound_url
            wl_ok, wl_msg = guard_outbound_url(raw_url, service=f"archmap ({host})")
            if not wl_ok:
                return None, wl_msg
        except Exception:
            pass

    slug = re.sub(r"[^a-zA-Z0-9_.-]+", "_", parsed.path.strip("/") or host or "repo").strip("_")[:80]
    cache_root = os.path.join(_out_dir(), "repos")
    os.makedirs(cache_root, exist_ok=True)
    dest = os.path.join(cache_root, slug)

    # Если уже кэширован и не пуст — обновляем/используем
    if os.path.isdir(dest) and os.listdir(dest):
        git_exe = shutil.which("git")
        if git_exe and os.path.isdir(os.path.join(dest, ".git")):
            try:
                subprocess.run([git_exe, "-C", dest, "pull", "--ff-only"],
                               capture_output=True, text=True, timeout=25)
            except Exception:
                pass
        return dest, ""

    git_exe = shutil.which("git")
    if git_exe:
        try:
            res = subprocess.run(
                [git_exe, "clone", "--depth", "1", raw_url, dest],
                capture_output=True, text=True, timeout=45,
            )
            if res.returncode == 0 and os.path.isdir(dest):
                return dest, ""
        except Exception:
            pass

    # Fallback: загрузка ZIP-архива GitHub через codeload.github.com (без git CLI)
    m = re.match(r"^https?://(?:www\.)?github\.com/([^/]+)/([^/#?]+)", raw_url, re.IGNORECASE)
    if m:
        owner, repo = m.group(1), m.group(2).removesuffix(".git")
        try:
            import requests as _req
            for branch in ("main", "master"):
                zip_url = f"https://codeload.github.com/{owner}/{repo}/zip/refs/heads/{branch}"
                r = _req.get(zip_url, timeout=25)
                if r.status_code == 200 and r.content:
                    os.makedirs(dest, exist_ok=True)
                    with zipfile.ZipFile(io.BytesIO(r.content)) as zf:
                        _safe_extract_zip(zf, dest)
                    subs = [os.path.join(dest, x) for x in os.listdir(dest)
                            if os.path.isdir(os.path.join(dest, x))]
                    return (subs[0] if len(subs) == 1 else dest), ""
        except Exception as exc:
            return None, f"Не удалось загрузить репозиторий {raw_url}: {exc}"
    return None, f"Не удалось получить удалённый репозиторий «{raw_url}» (укажите локальную папку или публичный GitHub URL)."


def _build_graph(repo_path: str = "") -> "tuple[dict[str,set[str]], dict[str,str]]":
    target_root = ""
    raw = str(repo_path or "").strip()
    if raw:
        if _is_git_url(raw):
            fetched, err = _fetch_remote_repo(raw)
            if not fetched:
                raise RuntimeError(err or f"Репозиторий недоступен: {raw}")
            target_root = fetched
        elif os.path.isdir(os.path.abspath(raw)):
            target_root = os.path.abspath(raw)
        else:
            raise FileNotFoundError(f"Путь репозитория не найден: {raw}")
    known = _modules(target_root or None)
    graph = {}
    for mod, path in known.items():
        graph[mod] = _deps(mod, path, known)
    return graph, {m: _layer(m) for m in known}


def _graph_from_description(description: str) -> "tuple[dict[str,set[str]], dict[str,str]]":
    """Построить архитектурный граф по текстовому описанию (LLM или 'A -> B' парсер)."""
    desc = str(description or "").strip()
    graph: dict[str, set[str]] = {}
    layers: dict[str, str] = {}

    # 1. Попытка через Router (если мозг реально настроен)
    try:
        from noah.brains import Router
        from noah.config import load as _load_cfg
        cfg = _load_cfg() or {}
        brains = cfg.get("brains") or {}
        local_on = bool((brains.get("local") or {}).get("enabled", True))
        cloud_on = bool((brains.get("cloud") or {}).get("enabled", False)
                        and str((brains.get("cloud") or {}).get("api_key") or "").strip())
        if brains and (local_on or cloud_on):
            router = Router(brains_cfg=brains, privacy_cfg=cfg.get("privacy") or {})
            prompt = (
                "Преобразуй текстовое описание архитектуры в JSON-граф:\n"
                '{"nodes": [{"id": "Gateway", "layer": "сеть"}], "edges": [["Gateway", "Auth"]]}\n'
                f"Описание: {desc}\nВерни только валидный JSON."
            )
            ans, _, _ = router.chat([{"role": "user", "content": prompt}], tools=None, role="main", task_profile="planner")
            m = re.search(r"\{[\s\S]*\}", str(ans or ""))
            if m:
                parsed = json.loads(m.group(0))
                for n in parsed.get("nodes") or []:
                    nid = str(n.get("id") or "").strip()
                    if nid:
                        graph.setdefault(nid, set())
                        layers[nid] = str(n.get("layer") or _layer(nid))
                for edge in parsed.get("edges") or []:
                    if isinstance(edge, (list, tuple)) and len(edge) >= 2:
                        u, v = str(edge[0]).strip(), str(edge[1]).strip()
                        if u and v and u != v:
                            graph.setdefault(u, set()).add(v)
                            graph.setdefault(v, set())
                            layers.setdefault(u, _layer(u))
                            layers.setdefault(v, _layer(v))
                if graph:
                    return graph, layers
    except Exception:
        pass

    # 2. Надёжный детерминированный парсер ('A -> B -> C', 'A: B, C', и т.п.)
    for raw_line in re.split(r"[\n;]+", desc):
        line = raw_line.strip()
        if not line:
            continue
        if "->" in line or "→" in line:
            chain = [p.strip() for p in re.split(r"\s*(?:->|→)\s*", line) if p.strip()]
            for i, node in enumerate(chain):
                graph.setdefault(node, set())
                layers.setdefault(node, _layer(node))
                if i + 1 < len(chain) and chain[i + 1] != node:
                    graph[node].add(chain[i + 1])
        elif ":" in line:
            left, right = line.split(":", 1)
            u = left.strip()
            if u:
                graph.setdefault(u, set())
                layers.setdefault(u, _layer(u))
                for v in [x.strip() for x in right.split(",") if x.strip()]:
                    graph.setdefault(v, set())
                    layers.setdefault(v, _layer(v))
                    if v != u:
                        graph[u].add(v)
        else:
            node = line[:48]
            graph.setdefault(node, set())
            layers.setdefault(node, _layer(node))
    return graph, layers


def _render_svg(graph: "dict[str,set[str]]", layers: "dict[str,str]") -> str:
    """Слоистая схема зависимостей в SVG."""
    layer_order = ["ядро", "мозги", "действия", "разум", "интерфейс", "навыки", "сеть", "другое"]
    for lay in sorted(set(layers.values())):
        if lay not in layer_order:
            layer_order.append(lay)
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
    total_h = max(240, max_y + pad_y)

    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{total_w}" height="{total_h}" '
             f'viewBox="0 0 {total_w} {total_h}" font-family="system-ui,Segoe UI,Arial,sans-serif">']
    parts.append(f'<rect x="0" y="0" width="{total_w}" height="{total_h}" fill="#0f1420"/>')
    # заголовки слоёв
    for lay in layer_order:
        col = layer_order.index(lay)
        parts.append(f'<text x="{pad_x + col * (node_w + gap_x)}" y="30" fill="#8a94a6" '
                     f'font-size="13">{_html.escape(lay)}</text>')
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
                     f'font-size="12">{_html.escape(mod)}</text>')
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


def _render_interactive_html(graph: "dict[str,set[str]]", layers: "dict[str,str]",
                             title: str = "Карта архитектуры Ноя") -> str:
    """Самостоятельный оффлайн HTML+SVG просмотрщик с zoom/pan, поиском и инспектором."""
    layer_order = ["ядро", "мозги", "действия", "разум", "интерфейс", "навыки", "сеть", "другое"]
    for lay in sorted(set(layers.values())):
        if lay not in layer_order:
            layer_order.append(lay)
    by_layer: dict[str, list[str]] = {}
    for mod, lay in layers.items():
        by_layer.setdefault(lay, []).append(mod)

    node_w, node_h = 200, 34
    gap_x, gap_y, pad_x, pad_y = 44, 14, 48, 64
    nodes_json = []
    pos_map: dict[str, tuple[int, int]] = {}
    active_layers = [l for l in layer_order if by_layer.get(l)]
    for col, lay in enumerate(active_layers):
        col_y = pad_y
        for mod in sorted(by_layer.get(lay, [])):
            x = pad_x + col * (node_w + gap_x)
            y = col_y
            pos_map[mod] = (x, y)
            col_y += node_h + gap_y

    inbound: dict[str, list[str]] = {m: [] for m in graph}
    edges_json = []
    for u, deps in graph.items():
        for v in sorted(deps):
            if v in graph:
                edges_json.append({"from": u, "to": v})
                inbound.setdefault(v, []).append(u)

    for mod, (x, y) in pos_map.items():
        nodes_json.append({
            "id": mod,
            "layer": layers.get(mod, "другое"),
            "x": x,
            "y": y,
            "out": sorted(graph.get(mod, set())),
            "in": sorted(inbound.get(mod, [])),
        })

    payload = json.dumps({
        "nodes": nodes_json,
        "edges": edges_json,
        "layers": active_layers,
        "nodeW": node_w,
        "nodeH": node_h,
    }, ensure_ascii=False).replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
    safe_title = _html.escape(title)
    return f"""<!doctype html>
<html lang="ru">
<head>
<meta charset="utf-8"/>
<title>{safe_title}</title>
<style>
  :root {{ --bg:#0d1117; --card:#161b22; --bd:#30363d; --fg:#e6edf3; --mut:#8b949e; --acc:#58a6ff; }}
  * {{ box-sizing:border-box; }}
  body {{ margin:0; font-family:system-ui,-apple-system,Segoe UI,Arial,sans-serif; background:var(--bg); color:var(--fg); height:100vh; display:flex; flex-direction:column; overflow:hidden; }}
  header {{ display:flex; gap:10px; align-items:center; padding:10px 14px; background:var(--card); border-bottom:1px solid var(--bd); flex-wrap:wrap; }}
  header h1 {{ font-size:15px; margin:0 8px 0 0; }}
  input, select, button {{ background:#0d1117; color:var(--fg); border:1px solid var(--bd); border-radius:6px; padding:6px 10px; font-size:13px; }}
  button {{ cursor:pointer; }}
  button:hover {{ border-color:var(--acc); }}
  main {{ flex:1; display:flex; min-height:0; }}
  #canvas-wrap {{ flex:1; position:relative; overflow:hidden; cursor:grab; background:radial-gradient(#1f2937 1px, transparent 1px) 0 0/22px 22px; }}
  #canvas-wrap.drag {{ cursor:grabbing; }}
  svg {{ width:100%; height:100%; display:block; }}
  aside {{ width:290px; background:var(--card); border-left:1px solid var(--bd); padding:12px; overflow:auto; font-size:13px; }}
  .pill {{ display:inline-block; padding:2px 8px; border-radius:999px; background:#1f2937; color:var(--acc); font-size:12px; margin:2px 4px 2px 0; cursor:pointer; }}
  .mut {{ color:var(--mut); font-size:12px; }}
  .node-rect {{ fill:#1a2233; stroke:#4dabf7; stroke-width:1.4; cursor:move; }}
  .node-rect.sel {{ fill:#1d3557; stroke:#facc15; stroke-width:2.4; }}
  .node-rect.dim {{ opacity:0.22; }}
  .node-txt.dim {{ opacity:0.25; }}
  .edge {{ stroke:#3a4658; stroke-width:1.2; fill:none; }}
  .edge.hi {{ stroke:#58a6ff; stroke-width:2.2; }}
  .edge.dim {{ opacity:0.12; }}
</style>
</head>
<body>
<header>
  <h1>{safe_title}</h1>
  <input id="q" type="search" placeholder="Поиск модуля…" />
  <select id="layerSel"><option value="">Все слои</option></select>
  <button id="zoomIn" title="Увеличить">+</button>
  <button id="zoomOut" title="Уменьшить">−</button>
  <button id="resetBtn">Сброс</button>
  <button id="expSvg">Экспорт SVG</button>
  <button id="expPng">Экспорт PNG</button>
  <span class="mut" id="stats"></span>
</header>
<main>
  <div id="canvas-wrap"><svg id="svg" xmlns="http://www.w3.org/2000/svg"><g id="vp"></g></svg></div>
  <aside id="info">
    <div style="font-weight:600;margin-bottom:6px">Инспектор узла</div>
    <div class="mut">Кликните по модулю для просмотра входящих и исходящих зависимостей. Перетаскивайте узлы и холст.</div>
  </aside>
</main>
<script>
const DATA = {payload};
const svg = document.getElementById('svg');
const vp = document.getElementById('vp');
const wrap = document.getElementById('canvas-wrap');
const info = document.getElementById('info');
const qEl = document.getElementById('q');
const layerEl = document.getElementById('layerSel');
const statsEl = document.getElementById('stats');
DATA.layers.forEach(l => {{
  const opt = document.createElement('option');
  opt.value = l; opt.textContent = l;
  layerEl.appendChild(opt);
}});
statsEl.textContent = `Узлов: ${{DATA.nodes.length}} · Связей: ${{DATA.edges.length}}`;

const nodeMap = new Map(DATA.nodes.map(n => [n.id, n]));
let selected = null;
let scale = 1, tx = 20, ty = 20;
function applyTx() {{ vp.setAttribute('transform', `translate(${{tx}},${{ty}}) scale(${{scale}})`); }}

function render() {{
  vp.innerHTML = '';
  const query = qEl.value.trim().toLowerCase();
  const layFilter = layerEl.value;
  const matchSet = new Set();
  DATA.nodes.forEach(n => {{
    const okQ = !query || n.id.toLowerCase().includes(query);
    const okL = !layFilter || n.layer === layFilter;
    if (okQ && okL) matchSet.add(n.id);
  }});
  const activeSet = new Set();
  if (selected && nodeMap.has(selected)) {{
    activeSet.add(selected);
    nodeMap.get(selected).out.forEach(x => activeSet.add(x));
    nodeMap.get(selected).in.forEach(x => activeSet.add(x));
  }}

  const edgesG = document.createElementNS('http://www.w3.org/2000/svg', 'g');
  DATA.edges.forEach(e => {{
    const a = nodeMap.get(e.from), b = nodeMap.get(e.to);
    if (!a || !b) return;
    const line = document.createElementNS('http://www.w3.org/2000/svg', 'line');
    line.setAttribute('x1', a.x + DATA.nodeW);
    line.setAttribute('y1', a.y + DATA.nodeH / 2);
    line.setAttribute('x2', b.x);
    line.setAttribute('y2', b.y + DATA.nodeH / 2);
    let cls = 'edge';
    if (selected) {{
      if (e.from === selected || e.to === selected) cls += ' hi';
      else cls += ' dim';
    }} else if (!matchSet.has(e.from) && !matchSet.has(e.to)) {{
      cls += ' dim';
    }}
    line.setAttribute('class', cls);
    edgesG.appendChild(line);
  }});
  vp.appendChild(edgesG);

  const nodesG = document.createElementNS('http://www.w3.org/2000/svg', 'g');
  DATA.nodes.forEach(n => {{
    const g = document.createElementNS('http://www.w3.org/2000/svg', 'g');
    const r = document.createElementNS('http://www.w3.org/2000/svg', 'rect');
    r.setAttribute('x', n.x); r.setAttribute('y', n.y);
    r.setAttribute('width', DATA.nodeW); r.setAttribute('height', DATA.nodeH); r.setAttribute('rx', 6);
    const dimmed = (selected && !activeSet.has(n.id)) || (!selected && !matchSet.has(n.id));
    r.setAttribute('class', 'node-rect' + (selected === n.id ? ' sel' : '') + (dimmed ? ' dim' : ''));
    const t = document.createElementNS('http://www.w3.org/2000/svg', 'text');
    t.setAttribute('x', n.x + 10); t.setAttribute('y', n.y + 21);
    t.setAttribute('fill', '#e8ecf4'); t.setAttribute('font-size', '12');
    t.setAttribute('class', 'node-txt' + (dimmed ? ' dim' : ''));
    t.textContent = n.id.length > 26 ? n.id.slice(0, 25) + '…' : n.id;

    let dragNode = false, sx = 0, sy = 0, ox = 0, oy = 0;
    g.addEventListener('mousedown', ev => {{
      ev.stopPropagation();
      dragNode = true; sx = ev.clientX; sy = ev.clientY; ox = n.x; oy = n.y;
    }});
    window.addEventListener('mousemove', ev => {{
      if (!dragNode) return;
      n.x = ox + (ev.clientX - sx) / scale;
      n.y = oy + (ev.clientY - sy) / scale;
      render();
    }});
    window.addEventListener('mouseup', () => {{ dragNode = false; }});
    g.addEventListener('click', ev => {{
      ev.stopPropagation();
      selectNode(n.id);
    }});
    g.appendChild(r); g.appendChild(t);
    nodesG.appendChild(g);
  }});
  vp.appendChild(nodesG);
  applyTx();
}}

function selectNode(id) {{
  selected = (selected === id ? null : id);
  render();
  info.textContent = '';
  if (!selected) {{
    const h = document.createElement('div');
    h.style.cssText = 'font-weight:600;margin-bottom:6px';
    h.textContent = 'Инспектор узла';
    const d = document.createElement('div');
    d.className = 'mut';
    d.textContent = 'Сброшено. Кликните по модулю.';
    info.append(h, d);
    return;
  }}
  const n = nodeMap.get(selected);
  const titleEl = document.createElement('div');
  titleEl.style.cssText = 'font-weight:600;font-size:14px;margin-bottom:4px';
  titleEl.textContent = n.id;
  const layEl = document.createElement('div');
  layEl.className = 'mut';
  layEl.style.marginBottom = '10px';
  layEl.textContent = 'Слой: ' + n.layer;
  const mkSection = (label, arr) => {{
    const wrapDiv = document.createElement('div');
    wrapDiv.style.marginBottom = '8px';
    const cap = document.createElement('div');
    cap.className = 'mut';
    cap.textContent = `${{label}} (${{arr.length}}):`;
    wrapDiv.appendChild(cap);
    if (!arr.length) {{
      const emp = document.createElement('span');
      emp.className = 'mut';
      emp.textContent = 'нет';
      wrapDiv.appendChild(emp);
    }} else {{
      arr.forEach(x => {{
        const sp = document.createElement('span');
        sp.className = 'pill';
        sp.textContent = x;
        sp.onclick = () => selectNode(x);
        wrapDiv.appendChild(sp);
      }});
    }}
    return wrapDiv;
  }};
  info.append(titleEl, layEl, mkSection('Импортирует', n.out), mkSection('Используется в', n.in));
}}

let pan = false, px = 0, py = 0, ptx = 0, pty = 0;
wrap.addEventListener('mousedown', e => {{ pan = true; px = e.clientX; py = e.clientY; ptx = tx; pty = ty; wrap.classList.add('drag'); }});
window.addEventListener('mousemove', e => {{ if (!pan) return; tx = ptx + (e.clientX - px); ty = pty + (e.clientY - py); applyTx(); }});
window.addEventListener('mouseup', () => {{ pan = false; wrap.classList.remove('drag'); }});
wrap.addEventListener('wheel', e => {{
  e.preventDefault();
  const k = e.deltaY < 0 ? 1.12 : 0.89;
  scale = Math.min(3.0, Math.max(0.25, scale * k));
  applyTx();
}}, {{ passive: false }});
document.getElementById('zoomIn').onclick = () => {{ scale = Math.min(3, scale * 1.18); applyTx(); }};
document.getElementById('zoomOut').onclick = () => {{ scale = Math.max(0.25, scale * 0.84); applyTx(); }};
document.getElementById('resetBtn').onclick = () => {{ scale = 1; tx = 20; ty = 20; selected = null; qEl.value = ''; layerEl.value = ''; render(); }};
qEl.oninput = render;
layerEl.onchange = render;

document.getElementById('expSvg').onclick = () => {{
  const blob = new Blob([svg.outerHTML], {{ type: 'image/svg+xml;charset=utf-8' }});
  const a = document.createElement('a'); a.href = URL.createObjectURL(blob); a.download = 'archmap.svg'; a.click();
}};
document.getElementById('expPng').onclick = () => {{
  const img = new Image();
  const svgBlob = new Blob([svg.outerHTML], {{ type: 'image/svg+xml;charset=utf-8' }});
  const url = URL.createObjectURL(svgBlob);
  img.onload = () => {{
    const c = document.createElement('canvas');
    c.width = svg.clientWidth * 2; c.height = svg.clientHeight * 2;
    const ctx = c.getContext('2d');
    ctx.fillStyle = '#0d1117'; ctx.fillRect(0, 0, c.width, c.height);
    ctx.drawImage(img, 0, 0, c.width, c.height);
    const a = document.createElement('a'); a.href = c.toDataURL('image/png'); a.download = 'archmap.png'; a.click();
    URL.revokeObjectURL(url);
  }};
  img.src = url;
}};
render();
</script>
</body>
</html>"""


def archmap_generate(fmt: str = "svg", repo_path: str = "", description: str = "") -> str:
    """Построить карту архитектуры и экспортировать SVG/HTML/PNG (confirm)."""
    fmt = str(fmt or "svg").strip().lower()
    if fmt not in ("svg", "png", "html"):
        fmt = "svg"
    try:
        if str(description or "").strip():
            graph, layers = _graph_from_description(description)
            title = "Архитектурная схема по описанию"
        else:
            graph, layers = _build_graph(repo_path=repo_path)
            if _is_git_url(repo_path):
                title = f"Карта архитектуры ({str(repo_path).rstrip('/').split('/')[-1].removesuffix('.git')})"
            else:
                title = f"Карта архитектуры ({os.path.basename(os.path.abspath(repo_path)) if repo_path else 'noah'})"
        svg = _render_svg(graph, layers)
        html_doc = _render_interactive_html(graph, layers, title=title)
        out = _out_dir()
        os.makedirs(out, exist_ok=True)
        svg_path = os.path.join(out, "archmap.svg")
        html_path = os.path.join(out, "archmap.html")
        with open(svg_path, "w", encoding="utf-8") as f:
            f.write(svg)
        with open(html_path, "w", encoding="utf-8") as f:
            f.write(html_doc)
        modules = len(graph)
        edges = sum(len(v) for v in graph.values())
        if fmt == "png":
            png_path = _export_png(svg, graph=graph, layers=layers)
            if png_path:
                return (f"Карта архитектуры: готово. Модулей {modules}, "
                        f"зависимостей {edges}. SVG: {svg_path}, HTML: {html_path}, PNG: {png_path}.")
            return (f"Карта архитектуры: готово. Модулей {modules}, зависимостей "
                    f"{edges}. SVG: {svg_path}, HTML: {html_path}. PNG невозможен (нет cairosvg/Pillow).")
        return (f"Карта архитектуры: готово. Модулей {modules}, зависимостей "
                f"{edges}. SVG: {svg_path}, интерактивная HTML: {html_path}.")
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
        layer_order = ["ядро", "мозги", "действия", "разум", "интерфейс", "навыки", "сеть", "другое"]
        for lay in sorted(set(layers.values())):
            if lay not in layer_order:
                layer_order.append(lay)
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
    description="Построить интерактивную архитектурную карту проекта/описания и экспортировать SVG/HTML/PNG (требует подтверждения).",
    parameters={
        "type": "object",
        "properties": {
            "fmt": {"type": "string", "description": "Формат: svg, html или png.", "default": "svg"},
            "repo_path": {"type": "string", "description": "Путь к репозиторию/папке (по умолчанию — пакет Ноя).", "default": ""},
            "description": {"type": "string", "description": "Текстовое описание архитектуры ('A -> B -> C') вместо сканирования кода.", "default": ""},
        },
        "required": [],
    },
    risk="confirm",
    func=archmap_generate,
))

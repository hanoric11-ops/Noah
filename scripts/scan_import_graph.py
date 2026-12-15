#!/usr/bin/env python3
"""Static import-graph scanner for the ``noah`` package.

Recounts the numbers quoted in docs/ARCHITECTURE.md (modules, internal
import edges, cyclic components). Method:

- modules: every ``noah/**/*.py`` (``__pycache__`` skipped); ``__init__.py``
  maps to its package name;
- edges: unique directed pairs (src -> dst) from ``import``/``from import``
  statements found anywhere in the AST (including function-local imports),
  with both endpoints inside the package; relative imports are resolved
  against the importing module's package, and ``from pkg import name`` is
  additionally expanded to ``pkg.name`` whenever that names a module;
- cycles: strongly connected components (Tarjan) of size >= 2.

The scanner does not execute code, so importlib/dynamic string imports are
not resolved — counts are static approximations, as noted in the docs.
"""
from __future__ import annotations

import ast
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PKG = ROOT / "noah"


def module_name(path: Path) -> str:
    rel = path.relative_to(ROOT).with_suffix("")
    parts = list(rel.parts)
    if parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(parts)


def package_of(mod: str) -> str:
    return mod.rpartition(".")[0]


def resolve_from(src_pkg: str, level: int, module: str | None) -> str | None:
    if level == 0:
        return module
    parts = src_pkg.split(".") if src_pkg else []
    up = level - 1
    if up > len(parts):
        return None
    base = parts[: len(parts) - up]
    if module:
        base += module.split(".")
    return ".".join(base) if base else None


def scan() -> tuple[set[str], set[tuple[str, str]], int]:
    paths = [p for p in sorted(PKG.rglob("*.py")) if "__pycache__" not in p.parts]
    modules = {module_name(p) for p in paths}
    raw_targets: dict[str, set[str]] = {}
    stmt_total = 0
    for path in paths:
        src = module_name(path)
        pkg = package_of(src)
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"))
        except SyntaxError as exc:  # pragma: no cover - repo must stay parseable
            print(f"warning: cannot parse {path}: {exc}", file=sys.stderr)
            continue
        targets: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                resolved = resolve_from(pkg, node.level, node.module)
                names = [resolved] if resolved else []
                if resolved:
                    # from pkg import submodule -> pkg.submodule (the alias is
                    # kept only when it names an actual module; the filter in
                    # the edge loop drops functions/classes)
                    names += [
                        f"{resolved}.{alias.name}"
                        for alias in node.names
                        if alias.name != "*"
                    ]
            else:
                continue
            for name in names:
                if name and (name == "noah" or name.startswith("noah.")):
                    targets.add(name)
                    stmt_total += 1
        raw_targets[src] = targets
    edges: set[tuple[str, str]] = set()
    for src, targets in raw_targets.items():
        for dst in targets:
            if dst in modules:
                edges.add((src, dst))
    return modules, edges, stmt_total


def strongly_connected(edges: set[tuple[str, str]], nodes: set[str]) -> list[list[str]]:
    """Tarjan SCC (iterative to survive deep graphs)."""
    index: dict[str, int] = {}
    low: dict[str, int] = {}
    on_stack: set[str] = set()
    stack: list[str] = []
    result: list[list[str]] = []
    adj: dict[str, list[str]] = {n: [] for n in nodes}
    for src, dst in edges:
        adj.setdefault(src, []).append(dst)
    counter = 0
    for root in sorted(nodes):
        if root in index:
            continue
        work: list[tuple[str, int]] = [(root, 0)]
        while work:
            node, pi = work[-1]
            if pi == 0:
                index[node] = low[node] = counter
                counter += 1
                stack.append(node)
                on_stack.add(node)
            recurse = False
            for i in range(pi, len(adj.get(node, ()))):
                nxt = adj[node][i]
                if nxt not in index:
                    work[-1] = (node, i + 1)
                    work.append((nxt, 0))
                    recurse = True
                    break
                if nxt in on_stack:
                    low[node] = min(low[node], index[nxt])
            if recurse:
                continue
            work.pop()
            if work:
                low[work[-1][0]] = min(low[work[-1][0]], low[node])
            if low[node] == index[node]:
                comp: list[str] = []
                while True:
                    w = stack.pop()
                    on_stack.discard(w)
                    comp.append(w)
                    if w == node:
                        break
                result.append(comp)
    return result


def main() -> int:
    modules, edges, stmt_total = scan()
    sccs = [c for c in strongly_connected(edges, modules) if len(c) >= 2]
    out_deg: Counter = Counter()
    in_deg: Counter = Counter()
    for src, dst in edges:
        out_deg[src] += 1
        in_deg[dst] += 1

    print(f"modules:   {len(modules)}")
    print(f"edges:     {len(edges)} unique (src -> dst) internal pairs")
    print(f"import statements mentioning noah.*: {stmt_total}")
    print(f"cycles:    {len(sccs)} strongly connected components of size >= 2")
    if sccs:
        sccs.sort(key=len, reverse=True)
        print(f"largest cycle: {len(sccs[0])} modules")
        for comp in sccs[:5]:
            print("  - " + ", ".join(sorted(comp)))
    print("\ntop out-degree:")
    for mod, n in out_deg.most_common(10):
        print(f"  {n:4d}  {mod}")
    print("top in-degree:")
    for mod, n in in_deg.most_common(10):
        print(f"  {n:4d}  {mod}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

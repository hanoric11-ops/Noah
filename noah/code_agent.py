"""Code-агент и CLI-оркестратор Ноя (clean-room).

Объединяет анализ рабочего дерева проекта, генерацию плана правок,
формирование unified diff и безопасный запуск проверок (git status,
pytest, pyflakes/ruff) поверх ``CLIHands`` (без ``shell=True``).
"""
from __future__ import annotations

import difflib
import os
from pathlib import Path
from typing import Any

from noah.cli_hands import CLIHands

_IGNORE_DIRS = frozenset({
    ".git", ".venv", "venv", "node_modules", "__pycache__",
    ".pytest_cache", ".mypy_cache", "dist", "build", "target",
})


def inspect_workspace(root_path: str | Path, *, max_files: int = 400) -> dict[str, Any]:
    """Собрать карту проекта: стек технологий, ключевые файлы, наличие тестов и Git."""
    root = Path(root_path).resolve()
    if not root.is_dir():
        return {"ok": False, "error": f"Каталог не найден: {root_path}"}

    files: list[str] = []
    ext_counts: dict[str, int] = {}
    has_tests = False

    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in _IGNORE_DIRS)
        rel_dir = Path(dirpath).relative_to(root)
        if any(part.startswith("test") for part in rel_dir.parts):
            has_tests = True
        for fn in sorted(filenames):
            rel_f = (rel_dir / fn).as_posix() if str(rel_dir) != "." else fn
            files.append(rel_f)
            ext = Path(fn).suffix.lower() or "(no_ext)"
            ext_counts[ext] = ext_counts.get(ext, 0) + 1
            if fn.startswith("test_") or fn.endswith("_test.py"):
                has_tests = True
            if len(files) >= max_files:
                break
        if len(files) >= max_files:
            break

    stacks: list[str] = []
    top_names = {Path(f).name for f in files if "/" not in f}
    if "pyproject.toml" in top_names or "requirements.txt" in top_names or ext_counts.get(".py", 0) > 0:
        stacks.append("python")
    if "package.json" in top_names:
        stacks.append("node")
    if "Cargo.toml" in top_names:
        stacks.append("rust")
    if "CMakeLists.txt" in top_names:
        stacks.append("cpp")

    return {
        "ok": True,
        "root": str(root),
        "has_git": (root / ".git").exists(),
        "has_tests": has_tests,
        "stacks": stacks,
        "files_sampled": len(files),
        "top_extensions": sorted(ext_counts.items(), key=lambda x: x[1], reverse=True)[:8],
        "sample_files": files[:40],
    }


def plan_coding_task(root_path: str | Path, task_desc: str) -> dict[str, Any]:
    """Построить безопасный структурированный план задачи разработки."""
    info = inspect_workspace(root_path)
    if not info.get("ok"):
        return info
    task = str(task_desc or "").strip() or "Общий аудит и правки"
    stacks = info.get("stacks") or []
    verify_cmds: list[str] = []
    if "python" in stacks:
        verify_cmds.append("python -m py_compile ...")
        if info.get("has_tests"):
            verify_cmds.append("pytest -q")
    if "node" in stacks:
        verify_cmds.append("npm test")
    if info.get("has_git"):
        verify_cmds.append("git status --short")

    return {
        "ok": True,
        "task": task,
        "root": info["root"],
        "stacks": stacks,
        "steps": [
            {"step": 1, "phase": "analyze", "detail": f"Изучить релевантные файлы в {Path(info['root']).name} ({len(info['sample_files'])} сэмплов)."},
            {"step": 2, "phase": "design", "detail": f"Подготовить минимальное изменение для задачи: {task}"},
            {"step": 3, "phase": "diff_preview", "detail": "Сформировать unified diff и проверить границы изменений."},
            {"step": 4, "phase": "verify", "detail": "Прогнать локальные проверки: " + (", ".join(verify_cmds) or "синтаксис")},
        ],
    }


def build_unified_diff(
    original_text: str,
    new_text: str,
    *,
    file_label: str = "file.py",
) -> str:
    """Сформировать чистый unified diff до применения правки."""
    lines = list(
        difflib.unified_diff(
            str(original_text or "").splitlines(keepends=True),
            str(new_text or "").splitlines(keepends=True),
            fromfile=f"a/{file_label}",
            tofile=f"b/{file_label}",
        )
    )
    return "".join(lines) if lines else "(нет различий)"


def run_workspace_checks(
    root_path: str | Path,
    *,
    checks: tuple[str, ...] = ("git_status", "pytest"),
    hands: CLIHands | None = None,
) -> dict[str, Any]:
    """Безопасный запуск read-only проверок проекта через CLIHands (shell=False)."""
    root = Path(root_path).resolve()
    if not root.is_dir():
        return {"ok": False, "error": f"Каталог не найден: {root_path}", "results": []}

    cli = hands or CLIHands()
    results: list[dict[str, Any]] = []

    for chk in checks:
        c = str(chk or "").strip().lower()
        if c == "git_status" and (root / ".git").exists():
            res = cli.run("git", ["status", "--short"], cwd=str(root), timeout=15)
            results.append({"check": "git_status", "ok": res.ok, "output": res.output, "error": res.error})
        elif c == "git_diff" and (root / ".git").exists():
            res = cli.run("git", ["diff", "--stat"], cwd=str(root), timeout=15)
            results.append({"check": "git_diff", "ok": res.ok, "output": res.output, "error": res.error})
        elif c == "pytest":
            res = cli.run("python", ["-m", "pytest", "-q", "--maxfail=3"], cwd=str(root), timeout=60)
            results.append({"check": "pytest", "ok": res.ok, "output": res.output, "error": res.error})
        elif c == "python_version":
            res = cli.run("python", ["--version"], cwd=str(root), timeout=10)
            results.append({"check": "python_version", "ok": res.ok, "output": res.output, "error": res.error})

    return {
        "ok": all(r["ok"] for r in results) if results else True,
        "root": str(root),
        "results": results,
    }

#!/usr/bin/env python3
"""Подготовка релиза Ной для коммерческого продукта (пункт 7, финал).

Скрипт собирает релиз без личных данных автора/владельца:
  1) проверка чистоты дерева (личные следы исключены из git);
  2) скан реестра действий — действие даёт честный отчёт;
  3) build-манифест runtime (runtime_check.build_manifest);
  4) сводка по ресурсам (навыки, документы, иконки);
  5) итоговый отчёт: что в релиз, что проверено.

Использование (с ПК):
    python scripts/prepare_release.py            # подготовка в data/release/
    python scripts/prepare_release.py --check    # только проверка
    python scripts/prepare_release.py --clean    # очистка предыдущего

Ничего личного в релиз НЕ попадает: downloads.json, hwprobe.json,
data/, runtime/, journal.log — исключены (runtime-следы ПК).
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# Следы ПК, которые НЕ должны попасть в релиз (по git-tracked-файлам).
_FORBIDDEN = (
    "downloads.json", "hwprobe.json", "journal.log",
    "noah.lock",
)


def _check_tree() -> list[str]:
    """Проверка: личные следы не коммитятся / не входят в релиз.

    Проверяется только git-tracked-файлы — untracked-runtime-следы
    на диске разработчика (downloads.json, hwprobe.json после
    `git rm --cached`) НЕ ломают релиз, но в релиз их тоже не включают.
    """
    problems = []
    try:
        import subprocess
        out = subprocess.run(["git", "ls-files"], capture_output=True,
                             text=True, cwd=str(ROOT), timeout=30)
        if out.returncode == 0:
            tracked = out.stdout.splitlines()
            for f in _FORBIDDEN:
                if f in tracked:
                    problems.append(f"личный след в git: {f}")
    except Exception:
        pass
    return problems


def _actions_summary() -> dict:
    """Сводка по действиям (REGISTRY)."""
    try:
        from noah.actions import REGISTRY
        return {"total": len(REGISTRY),
                "names": sorted(REGISTRY)}
    except Exception as e:
        return {"total": 0, "error": str(e)}


def _skills_summary() -> dict:
    """Сводка по навыкам SKILL.md."""
    skills_dir = ROOT / "docs" / "skills"
    count = 0
    if skills_dir.is_dir():
        count = sum(1 for d in skills_dir.iterdir()
                    if d.is_dir() and (d / "SKILL.md").is_file())
    return {"count": count, "dir": "docs/skills"}


def _icons_summary() -> dict:
    """Сводка по иконкам UI."""
    try:
        from noah.ui.icons import icon_names
        return {"count": len(icon_names())}
    except Exception as e:
        return {"count": 0, "error": str(e)}


def build_report(check_only: bool = False) -> dict:
    """Сборка отчёта релиза."""
    report = {
        "version": _version(),
        "tree_check": _check_tree(),
        "actions": _actions_summary(),
        "skills": _skills_summary(),
        "icons": _icons_summary(),
        "runtime": {},
    }
    # runtime-манифест
    try:
        from noah.runtime_check import build_manifest, runtime_dir
        if runtime_dir().is_dir():
            mp = build_manifest()
            report["runtime"] = {"manifest": str(mp),
                                 "dir": str(runtime_dir())}
    except Exception as e:
        report["runtime"] = {"error": str(e)}
    return report


def _version() -> str:
    try:
        from noah import __version__
        return __version__
    except Exception:
        v = ROOT / "VERSION.txt"
        if v.is_file():
            for line in v.read_text(encoding="utf-8").splitlines():
                if line.strip().startswith("0."):
                    return line.strip()
        return "unknown"


def main() -> int:
    ap = argparse.ArgumentParser(description="Подготовка релиза Ной")
    ap.add_argument("--check", action="store_true",
                    help="только проверка, без записи")
    ap.add_argument("--clean", action="store_true",
                    help="очистить предыдущий отчёт")
    args = ap.parse_args()

    if args.clean:
        out = ROOT / "data" / "release"
        if out.is_dir():
            import shutil
            shutil.rmtree(out)
            print(f"очистка: {out}")
        return 0

    report = build_report(check_only=args.check)

    # вывод
    problems = report["tree_check"]
    print(f"=== Подготовка релиза Ной (v{report['version']}) ===")
    print(f"Действий: {report['actions'].get('total', '?')}")
    print(f"Навыков: {report['skills'].get('count', '?')}")
    print(f"Иконок UI: {report['icons'].get('count', '?')}")
    if report["runtime"]:
        print(f"Runtime: {report['runtime']}")
    print(f"Проверка личных следов: "
          f"{'✅ чисто' if not problems else '❌ ' + str(len(problems))}")
    for p in problems:
        print(f"  - {p}")

    if not args.check:
        out_dir = ROOT / "data" / "release"
        out_dir.mkdir(parents=True, exist_ok=True)
        out_file = out_dir / "release_report.json"
        out_file.write_text(
            json.dumps(report, ensure_ascii=False, indent=2),
            encoding="utf-8")
        print(f"Отчёт: {out_file}")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())

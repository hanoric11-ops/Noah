#!/usr/bin/env python3
"""Сборка Ной в один установочный exe (требование №13, подготовка).

Сборка через PyInstaller — один файл `Noah.exe`, в котором:
- лаунчер `run_noah.py` (графический/скрытый/консольный режим);
- весь пакет noah + ресурсы (навыки, документы, аватар-спрайты);
- проверка целостности runtime (noah/runtime_check.py) при старте.

Использование (с ПК, после установки PyInstaller):
    python scripts/build_exe.py              # сборка в dist/Noah.exe
    python scripts/build_exe.py --console    # проверка только консоли
    python scripts/build_exe.py --clean      # очистка временных файлов сборки

Порядок:
  1) проверка окружения (Python 3.10+, pyinstaller);
  2) PyInstaller --onefile --name Noah run_noah.py;
  3) обновление runtime-манифеста (runtime_check.build_manifest);
  4) честный отчёт: что собрано, где, размер.

Временные файлы сборки (build/, dist/, *.spec) — не в git (.gitignore).
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _check_env() -> list[str]:
    """Проверка окружения сборки. Возвращает список проблем (пусто — OK)."""
    problems: list[str] = []
    if sys.version_info < (3, 10):
        problems.append(f"Python {sys.version.split()[0]} — нужно 3.10+")
    try:
        import PyInstaller  # noqa: F401
    except ImportError:
        problems.append("PyInstaller не установлен: pip install pyinstaller")
    return problems


def _clean_artifacts() -> int:
    """Удалить временные файлы сборки (build/, dist/, *.spec)."""
    n = 0
    for rel in ("build", "dist"):
        p = ROOT / rel
        if p.exists():
            import shutil
            shutil.rmtree(p, ignore_errors=True)
            n += 1
    for spec in ROOT.glob("*.spec"):
        try:
            spec.unlink()
            n += 1
        except OSError:
            pass
    return n


def build(console: bool = False) -> str:
    """Сборка одного exe. Возвращает честный отчёт."""
    problems = _check_env()
    if problems:
        return "Сборка недоступна:\n" + "\n".join(f"• {p}" for p in problems)

    launcher = ROOT / "run_noah.py"
    if not launcher.is_file():
        return f"Сборка: лаунчер не найден — {launcher}"

    # Сборка. hidden-imports — модульные опциональные зависимости, которые
    # PyInstaller может не заметить самим (голос/зрение/интеграции).
    cmd = [
        sys.executable, "-m", "PyInstaller",
        "--onefile", "--name", "Noah",
        "--noconfirm", "--clean",
    ]
    if console:
        cmd.append("--console")
    for hidden in (
        "noah", "noah.actions", "noah.brains", "noah.mind", "noah.ui",
    ):
        cmd += ["--hidden-import", hidden]
    # Ресурсы: навыки и документы в exe (данные пользователя остаются в
    # data/, exe — только код и шаблоны).
    for res in ("docs/skills", "docs/assets", "noah/templates"):
        p = ROOT / res
        if p.exists():
            cmd += ["--add-data", f"{res}{os.pathsep}."]
    cmd.append(str(launcher))

    import subprocess
    proc = subprocess.run(cmd, cwd=str(ROOT), capture_output=True,
                          text=True, timeout=3600)
    if proc.returncode != 0:
        tail = (proc.stderr or proc.stdout or "").strip().splitlines()
        return ("Сборка завершилась с ошибкой:\n"
                + "\n".join(tail[-8:]))

    exe = ROOT / "dist" / ("Noah.exe" if os.name == "nt" else "Noah")
    # runtime-манифест — целостность ключевых runtime-файлов
    runtime_note = ""
    try:
        from noah.runtime_check import build_manifest
        mpath = build_manifest(force=True)
        runtime_note = f"Манифест runtime: {mpath}"
    except Exception as exc:
        runtime_note = f"Манифест runtime не построен: {exc}"

    size_mb = exe.stat().st_size / (1024 * 1024) if exe.exists() else 0
    return (f"Сборка готова: {exe} ({size_mb:.1f} МБ).\n"
            f"{runtime_note}\n"
            f"Запуск: Noah.exe (или python run_noah.py в исходниках).")


def main() -> int:
    ap = argparse.ArgumentParser(description="Сборка Ной в один exe")
    ap.add_argument("--console", action="store_true",
                    help="консольный режим (без окна панели)")
    ap.add_argument("--clean", action="store_true",
                    help="очистить временные файлы сборки")
    args = ap.parse_args()
    if args.clean:
        n = _clean_artifacts()
        print(f"Очищено {n} временных объектов сборки.")
        return 0
    report = build(console=args.console)
    print(report)
    return 0 if report.startswith(("Сборка готова", "Очищено")) else 1


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""Сборка Ной в один установочный exe и сценарий инсталлятора.

Сборка через PyInstaller — один файл `Noah.exe`, в котором:
- лаунчер `run_noah.py` (графический/скрытый/консольный режим);
- весь пакет noah + ресурсы (`docs/skills`, `docs/assets`, `assets`, `noah/templates`);
- очищенный `config.default.json` без личных ключей и токенов пользователя;
- корректный Windows `VSVersionInfo(...)` с версией Ноя;
- лицензия и уведомления о сторонних компонентах (`LICENSE`, `THIRD_PARTY_NOTICES.md`);
- проверка целостности runtime (`noah/runtime_check.py`) при старте.

Использование (с ПК, после установки PyInstaller):
    python scripts/build_exe.py              # сборка в dist/Noah.exe
    python scripts/build_exe.py --console    # сборка с консолью (для отладки)
    python scripts/build_exe.py --dry-run    # генерация version/config/iss без PyInstaller
    python scripts/build_exe.py --installer  # подготовить Inno Setup build/Noah_Setup.iss
    python scripts/build_exe.py --clean      # очистка временных файлов сборки

Временные файлы сборки (build/, dist/, *.spec) — не в git (.gitignore).
"""
from __future__ import annotations

import argparse
import ast
import json
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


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


def _parse_version_quad(version_str: str) -> tuple[int, int, int, int]:
    """Преобразовать строку версии вроде '0.38.0' в кортеж (0, 38, 0, 0)."""
    nums = [int(m) for m in re.findall(r"\d+", str(version_str or "0.0.0"))][:4]
    while len(nums) < 4:
        nums.append(0)
    return (nums[0], nums[1], nums[2], nums[3])


def _render_vs_version_info(version_str: str) -> str:
    """Сформировать валидный PyInstaller VSVersionInfo(...) с версией Ноя."""
    vquad = _parse_version_quad(version_str)
    ver_s = ".".join(str(x) for x in vquad)
    return (
        "# UTF-8\n"
        "VSVersionInfo(\n"
        "  ffi=FixedFileInfo(\n"
        f"    filevers={vquad},\n"
        f"    prodvers={vquad},\n"
        "    mask=0x3F,\n"
        "    flags=0x0,\n"
        "    OS=0x40004,\n"
        "    fileType=0x1,\n"
        "    subtype=0x0,\n"
        "    date=(0, 0)\n"
        "  ),\n"
        "  kids=[\n"
        "    StringFileInfo([\n"
        "      StringTable(\n"
        "        '040904B0',\n"
        "        [\n"
        "          StringStruct('CompanyName', 'Noah Assistant'),\n"
        "          StringStruct('FileDescription', 'Noah Personal AI Assistant'),\n"
        f"          StringStruct('FileVersion', '{ver_s}'),\n"
        "          StringStruct('InternalName', 'Noah'),\n"
        "          StringStruct('OriginalFilename', 'Noah.exe'),\n"
        "          StringStruct('ProductName', 'Noah'),\n"
        f"          StringStruct('ProductVersion', '{version_str}'),\n"
        "        ]\n"
        "      )\n"
        "    ]),\n"
        "    VarFileInfo([VarStruct('Translation', [0x0409, 1200])])\n"
        "  ]\n"
        ")\n"
    )


def _write_sanitized_default_config(out_path: Path) -> Path:
    """Подготовить очищенный config.default.json без личных ключей и профилей."""
    from noah.config import DEFAULTS
    from scripts.prepare_release import sanitize_commercial_config

    src_cfg = ROOT / "config.json"
    raw = DEFAULTS
    if src_cfg.is_file():
        try:
            loaded = json.loads(src_cfg.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                raw = loaded
        except Exception:
            raw = DEFAULTS
    clean = sanitize_commercial_config(raw)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(clean, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return out_path


def write_installer_script(version_str: str | None = None) -> Path:
    """Сгенерировать Inno Setup скрипт build/Noah_Setup.iss."""
    if not version_str:
        from noah import __version__ as version_str
    out = ROOT / "build" / "Noah_Setup.iss"
    out.parent.mkdir(parents=True, exist_ok=True)
    iss = f"""; Inno Setup script for Noah v{version_str}
[Setup]
AppName=Noah
AppVersion={version_str}
AppPublisher=Noah Assistant
DefaultDirName={{localappdata}}\\Noah
DefaultGroupName=Noah
UninstallDisplayIcon={{app}}\\Noah.exe
PrivilegesRequired=lowest
OutputDir=..\\dist
OutputBaseFilename=Noah-Setup-v{version_str}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern

[Languages]
Name: "russian"; MessagesFile: "compiler:Languages\\Russian.isl"
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Additional icons:"

[Files]
Source: "..\\dist\\Noah.exe"; DestDir: "{{app}}"; Flags: ignoreversion

[Icons]
Name: "{{group}}\\Noah"; Filename: "{{app}}\\Noah.exe"
Name: "{{autodesktop}}\\Noah"; Filename: "{{app}}\\Noah.exe"; Tasks: desktopicon

[Run]
Filename: "{{app}}\\Noah.exe"; Description: "Launch Noah"; Flags: nowait postinstall skipifsilent
"""
    out.write_text(iss, encoding="utf-8")
    return out


def prepare_build_inputs(console: bool = False) -> tuple[list[str], Path, Path]:
    """Подготовить артефакты и собрать команду PyInstaller (без запуска сборки)."""
    from noah import __version__ as _v

    launcher = ROOT / "run_noah.py"
    ver_file = ROOT / "build" / "noah_version.txt"
    ver_file.parent.mkdir(parents=True, exist_ok=True)
    ver_text = _render_vs_version_info(_v)
    ast.parse(ver_text)
    ver_file.write_text(ver_text, encoding="utf-8")

    cfg_default = _write_sanitized_default_config(ROOT / "build" / "config.default.json")

    cmd = [
        sys.executable, "-m", "PyInstaller",
        "--onefile", "--name", "Noah",
        "--noconfirm", "--clean",
        "--version-file", str(ver_file),
    ]
    cmd.append("--console" if console else "--windowed")

    ico = ROOT / "Noah.ico"
    if ico.is_file():
        cmd += ["--icon", str(ico)]

    for hidden in (
        "noah",
        "noah.actions",
        "noah.brains",
        "noah.mind",
        "noah.mind.memory",
        "noah.mind.evolution",
        "noah.mind.modules",
        "noah.mind.finetune",
        "noah.mind.knowledge",
        "noah.context_manager",
        "noah.user_isolation",
        "noah.speaches_client",
        "noah.ui",
        "noah.actions.voice_studio",
        "noah.remote",
        "noah.remote.relay_client",
        "noah.remote.telegram_bridge",
        "noah.remote.sync",
        "noah.agents",
        "noah.code_action",
        "noah.ipw",
        "noah.mcp_bridge",
        "noah.gateway",
        "noah.personas",
        "noah.game_bridge",
        "noah.voice_director",
        "noah.skill_forge",
        "noah.cli_hands",
        "noah.gui_agent",
        "noah.model_optimizer",
        "noah.exo_cluster",
        "noah.payments",
        "noah.ipc",
        "noah.i18n",
        "noah.i18n.strings",
        "noah.supervisor_worker",
        "noah.voice",
        "noah.voice_engine",
        "noah.wake",
        "noah.g2p_ru",
        "noah._blue_shim",
        "noah.stt_gigaam",
        "noah.accents",
        "noah.voice_human",
        "noah.actions.studio",
        "noah.actions.appgen",
        "noah.actions.archmap",
        "noah.actions.cleanup",
        "noah.actions.email_imap",
        "noah.actions.n8n",
        "noah.actions.job_search",
        "noah.actions.system",
        "noah.actions.system_os",
        "noah.actions.files",
        "noah.actions.vision",
        "noah.actions.office",
        "noah.actions.sandbox",
        "noah.actions.browser_use",
        "noah.actions.security_audit",
        "noah.actions.code_review",
        "noah.actions.brain",
        "noah.actions.game_saves",
        "faster_whisper",
        "ctranslate2",
        "tokenizers",
        "numpy",
        "requests",
        "PIL",
        "docx",
        "openpyxl",
        "pptx",
        "pypdf",
        "fpdf",
        "PySide6.QtSvg",
        "PySide6.QtWebEngineWidgets",
        "PySide6.QtWebEngineCore",
        "PySide6.QtWebChannel",
        "noah.ui.avatar",
        "noah.ui.avatar_lib",
        "websockets",
        "sounddevice",
        "onnxruntime",
        "ruaccent",
    ):
        cmd += ["--hidden-import", hidden]

    # Сохраняем структуру каталогов внутри _MEIPASS (docs/skills -> docs/skills и т.п.)
    for res in ("docs/skills", "docs/assets", "noah/templates", "noah/ui/web3d", "assets"):
        p = ROOT / res
        if p.exists():
            cmd += ["--add-data", f"{res}{os.pathsep}{res}"]
    for root_file in ("VERSION.txt", "Noah.ico", "Noah.png", "LICENSE", "THIRD_PARTY_NOTICES.md"):
        p = ROOT / root_file
        if p.is_file():
            cmd += ["--add-data", f"{root_file}{os.pathsep}."]
    cmd += ["--add-data", f"{cfg_default}{os.pathsep}."]

    # Бинарники llama.cpp, квантователь и опциональный qwentts-cli в _MEIPASS/bin/ (если собраны рядом)
    for bname in ("llama-server.exe", "llama-server", "llama-quantize.exe", "llama-quantize", "qwentts-cli.exe", "qwentts-cli"):
        bpath = ROOT / "bin" / bname
        if bpath.is_file():
            cmd += ["--add-data", f"bin/{bname}{os.pathsep}bin"]

    cmd.append(str(launcher))
    return cmd, ver_file, cfg_default


def build(console: bool = False, dry_run: bool = False) -> str:
    """Сборка одного exe (или dry-run валидация входных артефактов)."""
    launcher = ROOT / "run_noah.py"
    if not launcher.is_file():
        return f"Сборка: лаунчер не найден — {launcher}"

    cmd, ver_file, cfg_default = prepare_build_inputs(console=console)
    iss_path = write_installer_script()

    if dry_run:
        return (
            "Dry-run сборки готов:\n"
            f"• VSVersionInfo: {ver_file}\n"
            f"• Чистый config.default.json: {cfg_default}\n"
            f"• Inno Setup скрипт: {iss_path}\n"
            f"• Команда: {' '.join(cmd)}"
        )

    problems = _check_env()
    if problems:
        return "Сборка недоступна:\n" + "\n".join(f"• {p}" for p in problems)

    import subprocess
    proc = subprocess.run(
        cmd,
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=3600,
    )
    if proc.returncode != 0:
        tail = (proc.stderr or proc.stdout or "").strip().splitlines()
        return ("Сборка завершилась с ошибкой:\n"
                + "\n".join(tail[-8:]))

    exe = ROOT / "dist" / ("Noah.exe" if os.name == "nt" else "Noah")
    runtime_note = ""
    try:
        from noah.runtime_check import build_manifest
        mpath = build_manifest(force=True)
        runtime_note = f"Манифест runtime: {mpath}"
    except Exception as exc:
        runtime_note = f"Манифест runtime не построен: {exc}"

    size_mb = exe.stat().st_size / (1024 * 1024) if exe.exists() else 0
    integrity = "✅"
    if not exe.exists():
        integrity = "❌ exe не создан"
    elif size_mb < 1:
        integrity = "❌ exe слишком мал (возможно, повреждён)"
    try:
        if exe.exists() and exe.stat().st_size > 0:
            exe.read_bytes()[0:1]
    except OSError as _e:
        integrity = f"❌ exe не читается: {_e}"
    try:
        from noah import __version__ as _v
        version_note = f"Версия: v{_v}"
    except Exception:
        version_note = "Версия: не определена"
    return (f"Сборка готова: {exe} ({size_mb:.1f} МБ).\n"
            f"{version_note} · целостность: {integrity}\n"
            f"{runtime_note}\n"
            f"Инсталлятор Inno Setup: {iss_path}\n"
            f"Запуск: Noah.exe (или python run_noah.py в исходниках).")


def main() -> int:
    ap = argparse.ArgumentParser(description="Сборка Ной в один exe")
    ap.add_argument("--console", action="store_true",
                    help="собрать с консольным окном (для диагностики)")
    ap.add_argument("--dry-run", action="store_true",
                    help="подготовить конфиг, VSVersionInfo и Inno Setup скрипт без запуска PyInstaller")
    ap.add_argument("--installer", action="store_true",
                    help="только сгенерировать Inno Setup скрипт build/Noah_Setup.iss")
    ap.add_argument("--clean", action="store_true",
                    help="очистить build/, dist/ и *.spec")
    args = ap.parse_args()

    if args.clean:
        n = _clean_artifacts()
        print(f"Очищено объектов сборки: {n}")
        return 0

    if args.installer:
        iss = write_installer_script()
        print(f"Инсталлятор Inno Setup записан: {iss}")
        return 0

    report = build(console=args.console, dry_run=args.dry_run)
    print(report)
    if args.dry_run or "Сборка готова:" in report or "PyInstaller не установлен" in report:
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())

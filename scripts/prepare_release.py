#!/usr/bin/env python3
"""Подготовка релиза и упаковка переносимого архива Ной.

Скрипт собирает чистый релиз без личных данных и локальных секретов:
  1) проверка чистоты дерева (личные следы исключены из git, версии синхронизированы);
  2) скан реестра действий (`REGISTRY`) и валидация навыков (`docs/skills/`);
  3) сборка чистого переносимого ZIP-архива `--pack` с очищенным `config.json`
     и `SHA256SUMS.txt` (без `data/`, `logs/`, `runtime/`, токенов и ключей);
  4) build-манифест runtime (`runtime_check.build_manifest`);
  5) итоговый отчёт `data/release/release_report.json`.

Использование (с ПК):
    python scripts/prepare_release.py            # отчёт в data/release/
    python scripts/prepare_release.py --check    # строгая проверка готовности
    python scripts/prepare_release.py --pack     # проверка + portable ZIP + SHA256
    python scripts/prepare_release.py --clean    # очистка data/release/
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import re
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# Следы ПК, которые НЕ должны попасть в релиз (по git-tracked-файлам).
_FORBIDDEN = (
    "downloads.json", "hwprobe.json", "journal.log",
    "noah.lock", "noah.token", ".env", "secrets.json",
)

_PACK_ROOT_FILES = (
    "VERSION.txt",
    "LICENSE",
    "THIRD_PARTY_NOTICES.md",
    "README.md",
    "README.en.md",
    "SECURITY.md",
    "requirements.txt",
    "run_noah.py",
    "check_voice.py",
    "Noah.ico",
    "Noah.png",
    "Noah.bat",
    "Noah_GUI.bat",
    "Noah_FixPython.bat",
    "Noah_Selftest.bat",
    "Noah_VoiceDiag.bat",
    "noah_setup_linux.sh",
    "noah_gui.sh",
    "noah_console.sh",
)

_PACK_DIRS = ("noah", "docs", "assets", "scripts", "relay", "LICENSES")
_SKIP_DIR_NAMES = {"__pycache__", ".git", ".venv", ".pytest_cache", "ci_artifacts", "data", "logs", "build", "dist", "runtime"}
_SKIP_SUFFIXES = {".pyc", ".pyo", ".pyd"}
_SKIP_SOURCE_RELEASE_PATHS = {"docs/REPOSITORY_SECURITY.md"}
_SKIP_DEV_SCRIPTS = {
    "ci_runner.py",
    "verify_hardware.py",
    "swarm_common.py",
    "swarm_pass1_ui.py",
    "swarm_pass2_chat.py",
    "swarm_pass3_fuzz.py",
    "swarm_pass4_integrations.py",
    "swarm_pass5_contracts.py",
    "check_workspace_not_tracked.sh",
}


def _version() -> str:
    try:
        from noah import __version__
        return __version__
    except Exception:
        v = ROOT / "VERSION.txt"
        if v.is_file():
            for line in v.read_text(encoding="utf-8").splitlines():
                s = line.strip()
                if s and not s.startswith("#"):
                    return s
        return "unknown"


def _tracked_paths() -> set[str]:
    """Only files known to Git may enter a source archive."""
    out = subprocess.run(["git", "ls-files", "-z"], cwd=ROOT, capture_output=True,
                         check=True, timeout=30)
    return set(out.stdout.decode("utf-8").split("\0")) - {""}


_CONFIG_PRIVATE_KEYS = frozenset({
    "access_token", "refresh_token", "bot_token", "token", "api_key", "client_secret",
    "client_key", "device_key", "private_key", "password", "app_password", "secret",
    "user_name", "user_city", "user_email", "sender_contact", "developer_email",
    "chat_id", "channel_id",
})
_MACHINE_PATH = re.compile(r"^(?:[A-Za-z]:[/\\]|/home/|/Users/|\\\\)")


def _config_privacy_fields(value: object) -> set[str]:
    """Return finding categories only; do not echo data from a user configuration."""
    findings: set[str] = set()
    if isinstance(value, dict):
        for key, child in value.items():
            label = key.lower()
            if label in _CONFIG_PRIVATE_KEYS and child and not (label == "user_email" and child == "me"):
                findings.add(label)
            findings.update(_config_privacy_fields(child))
    elif isinstance(value, list):
        for child in value:
            findings.update(_config_privacy_fields(child))
    elif isinstance(value, str) and _MACHINE_PATH.match(value):
        findings.add("machine_path")
    return findings


def _indexed_config_check() -> list[str]:
    result = subprocess.run(["git", "show", ":config.json"], cwd=ROOT, capture_output=True,
                            check=True, timeout=30)
    config = json.loads(result.stdout)
    if not isinstance(config, dict):
        return ["отслеживаемый config.json не является JSON-объектом"]
    fields = sorted(_config_privacy_fields(config))
    return ["личные данные в проиндексированном config.json (категории): " + ", ".join(fields)] if fields else []


def _check_tree() -> list[str]:
    """Проверка: личные следы не коммитятся, версия согласована."""
    problems: list[str] = []
    try:
        tracked = _tracked_paths()
        for path in sorted(tracked):
            f = Path(path)
            if (f.name in _FORBIDDEN or f.suffix.lower() in {".pfx", ".p12", ".key"}
                    or (f.name.startswith(".env.") and f.name not in {".env.example", ".env.sample"})):
                problems.append(f"личный или секретный файл в git: {path}")
            if path.startswith(("data/", "logs/")) and f.suffix.lower() in {".db", ".sqlite", ".sqlite3", ".log"}:
                problems.append(f"runtime-файл в git: {path}")
        if "config.json" in tracked:
            problems.extend(_indexed_config_check())
    except (OSError, ValueError, subprocess.SubprocessError):
        problems.append("невозможно проверить индекс Git или нейтральность config.json")

    for required in ("LICENSE", "THIRD_PARTY_NOTICES.md", "LICENSES/MIT.txt",
                     "LICENSES/LGPL-3.0.txt", "LICENSES/CC0-1.0.txt", "noah/ui/web3d/vendor/LICENSES.txt"):
        resource = ROOT / required
        if not resource.is_file() or resource.is_symlink():
            problems.append(f"отсутствует лицензионный документ: {required}")

    vfile = ROOT / "VERSION.txt"
    if vfile.is_file():
        vtxt = vfile.read_text(encoding="utf-8").strip()
        try:
            from noah import __version__ as mod_ver
            if vtxt != mod_ver:
                problems.append(f"разнобой версий: VERSION.txt={vtxt!r} != noah.__version__={mod_ver!r}")
        except Exception as exc:
            problems.append(f"ошибка импорта noah: {exc}")
    else:
        problems.append("VERSION.txt отсутствует")
    return problems


def _actions_summary() -> dict:
    """Сводка по действиям (REGISTRY)."""
    try:
        from noah.actions import REGISTRY
        required = {"os_control", "reminders", "list_skills"}
        errors = [f"не зарегистрировано действие {name}" for name in sorted(required - REGISTRY.keys())]
        for name, action in sorted(REGISTRY.items()):
            if action.name != name or not callable(action.func) or not isinstance(action.parameters, dict):
                errors.append(f"некорректная регистрация действия {name}")
        return {"total": len(REGISTRY), "names": sorted(REGISTRY), "errors": errors}
    except Exception as exc:
        return {"total": 0, "error": str(exc)}


def _skills_summary() -> dict:
    """Validate the shipped catalog with the runtime frontmatter parser."""
    skills_dir = ROOT / "docs" / "skills"
    errors = []
    files = sorted(skills_dir.glob("*/SKILL.md"))
    try:
        from noah.skills import _parse_frontmatter, _valid_name

        manifest = (skills_dir / "MANIFEST.md").read_text(encoding="utf-8")
        entries = re.findall(r"^- \*\*([a-z0-9-]+)\*\*", manifest, re.M)
        actual = {file.parent.name for file in files}
        if len(entries) != len(set(entries)):
            errors.append("повторяющиеся имена в MANIFEST.md")
        for name in sorted(set(entries) - actual):
            errors.append(f"{name}: нет SKILL.md")
        for name in sorted(actual - set(entries)):
            errors.append(f"{name}: нет записи в MANIFEST.md")
        if not files:
            errors.append("каталог навыков пуст")
        for file in files:
            folder = file.parent.name
            try:
                fields, body = _parse_frontmatter(file.read_text(encoding="utf-8"))
                name = fields.get("name", "")
                if name != folder or not _valid_name(name):
                    errors.append(f"{folder}: некорректное имя навыка")
                if not 0 < len(fields.get("description", "").strip()) <= 1024:
                    errors.append(f"{folder}: некорректное описание навыка")
                if not body.strip():
                    errors.append(f"{folder}: пустое тело навыка")
            except (OSError, UnicodeError):
                errors.append(f"{folder}: не удалось прочитать SKILL.md")
    except Exception as exc:
        errors.append(f"проверка каталога недоступна: {exc}")
    return {"count": len(files), "dir": "docs/skills", "errors": errors}


def _icons_summary() -> dict:
    """Сводка по иконкам UI."""
    try:
        from noah.ui.icons import icon_names
        return {"count": len(icon_names())}
    except Exception as e:
        return {"count": 0, "error": str(e)}


def _pyflakes_check() -> list[str]:
    """Проверить неопределённые имена в noah/ через pyflakes (если установлен)."""
    try:
        import pyflakes  # noqa: F401
    except ImportError:
        return []
    try:
        proc = subprocess.run(
            [sys.executable, "-m", "pyflakes", str(ROOT / "noah")],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=120,
        )
        return [
            ln for ln in (proc.stdout or "").splitlines()
            if "undefined name" in ln or "is not defined" in ln
        ]
    except Exception as exc:
        return [f"pyflakes error: {exc}"]


def build_report(check_only: bool = False) -> dict:
    """Сборка отчёта релиза."""
    report = {
        "version": _version(),
        "tree_check": _check_tree(),
        "pyflakes_undefined": _pyflakes_check(),
        "actions": _actions_summary(),
        "skills": _skills_summary(),
        "icons": _icons_summary(),
        "runtime": {},
    }
    try:
        from noah.runtime_check import build_manifest, runtime_dir
        if runtime_dir().is_dir() and not check_only:
            mp = build_manifest()
            report["runtime"] = {"manifest": str(mp),
                                 "dir": str(runtime_dir())}
    except Exception as e:
        report["runtime"] = {"error": str(e)}
    return report


def sanitize_commercial_config(raw_cfg: dict | None = None) -> dict:
    """Глубокая очистка config.json для коммерческой дистрибуции (без ключей и профилей)."""
    import copy
    from noah.backup import _sanitize_config
    from noah.config import DEFAULTS

    base = _sanitize_config(copy.deepcopy(raw_cfg if isinstance(raw_cfg, dict) else DEFAULTS))
    base["user_name"] = ""
    base["user_city"] = ""
    prof = dict(base.get("profiles") or {})
    prof["active"] = "default"
    prof["known"] = ["default"]
    prof["data"] = {"default": {"user_name": "", "user_city": ""}}
    base["profiles"] = prof
    base["firstrun"] = {"done": False, "chosen_model": "", "hardware": {}}
    # A fresh distribution must select its engine/model on the destination PC.
    base["brains"] = copy.deepcopy(DEFAULTS["brains"])
    if isinstance(base.get("files"), dict):
        base["files"]["index_roots"] = []
    if isinstance(base.get("telegram"), dict):
        base["telegram"]["chat_id"] = ""
    if isinstance(base.get("discord"), dict):
        base["discord"]["channel_id"] = ""
    if isinstance(base.get("gmail"), dict):
        base["gmail"]["user_email"] = "me"
    if isinstance(base.get("email"), dict):
        base["email"]["address"] = ""
    if isinstance(base.get("remote"), dict):
        rel = base["remote"].get("relay")
        if isinstance(rel, dict):
            rel["enabled"] = False
            rel["url"] = ""
            rel["secret"] = ""
            rel["client_key"] = ""
            rel["trusted_devices"] = []
    if isinstance(base.get("ui"), dict):
        base["ui"]["audio_output_device"] = None
        base["ui"]["audio_input_device"] = None
        base["ui"]["audio_output_device_name"] = ""
        base["ui"]["audio_input_device_name"] = ""
    return base


def pack_portable_release(out_dir: Path | None = None) -> tuple[Path, Path, int]:
    """Собрать чистый коммерческий portable-ZIP без личных данных и токенов."""
    from noah.config import DEFAULTS

    ver = _version()
    dest_dir = Path(out_dir) if out_dir is not None else (ROOT / "data" / "release")
    dest_dir.mkdir(parents=True, exist_ok=True)
    zip_path = dest_dir / f"Noah-v{ver}-portable.zip"
    root_prefix = f"Noah-v{ver}"

    # Do not package the builder's local settings, even after partial sanitization.
    clean_cfg = sanitize_commercial_config(DEFAULTS)
    tracked = _tracked_paths()

    files_count = 0
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(
            f"{root_prefix}/config.json",
            json.dumps(clean_cfg, ensure_ascii=False, indent=2) + "\n",
        )
        files_count += 1

        for fname in _PACK_ROOT_FILES:
            fp = ROOT / fname
            if fname in tracked and fp.is_file() and not fp.is_symlink():
                zf.write(fp, f"{root_prefix}/{fname}")
                files_count += 1

        for dname in _PACK_DIRS:
            dp = ROOT / dname
            if not dp.is_dir() or dp.is_symlink():
                continue
            for r, dirs, files in os.walk(dp):
                dirs[:] = sorted(d for d in dirs if d not in _SKIP_DIR_NAMES)
                for fn in sorted(files):
                    fp = Path(r) / fn
                    if fn in _FORBIDDEN or fp.suffix.lower() in _SKIP_SUFFIXES:
                        continue
                    rel = fp.relative_to(ROOT).as_posix()
                    if rel in _SKIP_SOURCE_RELEASE_PATHS or rel not in tracked or fp.is_symlink() or not fp.is_file():
                        continue
                    if dname == "scripts" and fn in _SKIP_DEV_SCRIPTS:
                        continue
                    zf.write(fp, f"{root_prefix}/{rel}")
                    files_count += 1

    sha = hashlib.sha256(zip_path.read_bytes()).hexdigest()
    sums_path = dest_dir / "SHA256SUMS.txt"
    sums_path.write_text(f"{sha}  {zip_path.name}\n", encoding="utf-8")
    return zip_path, sums_path, files_count


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Подготовка релиза Ной")
    ap.add_argument("--check", action="store_true",
                    help="только проверка, без записи")
    ap.add_argument("--pack", action="store_true",
                    help="собрать чистый portable-ZIP и SHA256SUMS.txt")
    ap.add_argument("--clean", action="store_true",
                    help="очистить предыдущий релизный вывод")
    args = ap.parse_args(argv)

    if args.clean:
        out = ROOT / "data" / "release"
        if out.is_dir():
            import shutil
            shutil.rmtree(out)
            print(f"очистка: {out}")
        return 0

    report = build_report(check_only=args.check)
    problems = list(report["tree_check"]) + list(report.get("pyflakes_undefined") or [])
    for section in ("actions", "skills"):
        summary = report[section]
        if "error" in summary:
            problems.append(f"{section}: {summary['error']}")
        problems.extend(f"{section}: {error}" for error in summary.get("errors", []))

    print(f"=== Подготовка релиза Ной (v{report['version']}) ===")
    print(f"Действий: {report['actions'].get('total', '?')}")
    print(f"Навыков: {report['skills'].get('count', '?')}")
    print(f"Иконок UI: {report['icons'].get('count', '?')}")
    if report["runtime"]:
        print(f"Runtime: {report['runtime']}")
    print(f"Проверка готовности релиза: "
          f"{'✅ чисто' if not problems else '❌ ' + str(len(problems))}")
    for p in problems:
        print(f"  - {p}")

    if problems:
        return 1

    if not args.check:
        out_dir = ROOT / "data" / "release"
        out_dir.mkdir(parents=True, exist_ok=True)
        out_file = out_dir / "release_report.json"
        out_file.write_text(
            json.dumps(report, ensure_ascii=False, indent=2),
            encoding="utf-8")
        print(f"Отчёт: {out_file}")

    if args.pack:
        zpath, sums_path, cnt = pack_portable_release()
        sz_mb = zpath.stat().st_size / (1024 * 1024)
        print(f"Пакет: {zpath} ({sz_mb:.2f} МБ, файлов: {cnt})")
        print(f"SHA256: {sums_path}")

    return 0


if __name__ == "__main__":
    sys.exit(main())

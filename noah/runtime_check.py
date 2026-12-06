"""Проверка целостности runtime/.

runtime/ — встроенный Python. Для защиты от подмены файлов используется
манифест runtime/manifest.json с SHA-256 контрольными суммами ключевых
бинарников и библиотек, который проверяется при старте Ноя.

Манифест: runtime/manifest.json — {"files": {"путь": "sha256"}}.
Если манифест отсутствует — создаём его (первый запуск), проверка пропускается
с честным сообщением. Если хэши не совпадают — предупреждение в журнал
(проверка не блокирует запуск, но честно сообщает о возможной атаке).
"""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

# Ключевые runtime-файлы для проверки (бинарные + основные).
_RUNTIME_TARGETS = [
    "python.exe", "pythonw.exe", "python312.dll", "python3.dll",
    "python312._pth", "python312.zip", "python.cat",
    "vcruntime140.dll", "vcruntime140_1.dll",
    "libcrypto-3.dll", "libffi-8.dll", "libssl-3.dll",
]

MANIFEST = "manifest.json"


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def runtime_dir() -> Path:
    from noah import BASE_DIR
    return BASE_DIR / "runtime"


def is_frozen() -> bool:
    """Запущена ли программа собранным exe (PyInstaller)."""
    return bool(getattr(sys, "frozen", False))


def _manifest_path() -> Path:
    return runtime_dir() / MANIFEST


def build_manifest(force: bool = False) -> Path:
    """Создать/пересоздать манифест хэшей runtime-файлов.

    force оставлен для совместимости (scripts/build_exe.py вызывает
    build_manifest(force=True)); пересоздание и так происходит всегда.
    """
    mpath = _manifest_path()
    rd = runtime_dir()
    if not rd.is_dir():
        raise FileNotFoundError(f"Папка runtime/ не найдена: {rd}")
    files: dict[str, str] = {}
    for rel in _RUNTIME_TARGETS:
        p = rd / rel
        if p.is_file():
            files[rel] = _sha256(p)
    payload = {"created": __import__("datetime").datetime.now().isoformat(),
               "files": files}
    mpath.write_text(json.dumps(payload, ensure_ascii=False, indent=2),
                     encoding="utf-8")
    return mpath


def check_runtime() -> dict:
    """Проверить целостность runtime/. Возвращает отчёт dict.

    key: "ok" (bool), "created" (bool), "changed" (list), "missing" (list),
         "error" (str|None).
    """
    rd = runtime_dir()
    mpath = _manifest_path()
    if not rd.is_dir():
        return {"ok": True, "created": False, "changed": [],
                "missing": [], "error": "runtime/ не найдена — проверка N/A"}

    if not mpath.is_file():
        # Первый запуск: создаём манифест и пропускаем проверку.
        try:
            build_manifest()
            return {"ok": True, "created": True, "changed": [],
                    "missing": [], "error": None}
        except Exception as e:
            return {"ok": False, "created": False, "changed": [],
                    "missing": [], "error": f"не удалось создать манифест: {e}"}

    try:
        data = json.loads(mpath.read_text(encoding="utf-8"))
    except Exception as e:
        return {"ok": False, "created": False, "changed": [],
                "missing": [], "error": f"не удалось прочитать манифест: {e}"}

    files = data.get("files", {})
    changed, missing = [], []
    for rel, want in files.items():
        p = rd / rel
        if not p.is_file():
            missing.append(rel)
            continue
        got = _sha256(p)
        if got != want:
            changed.append(rel)
    return {"ok": not changed and not missing, "created": False,
            "changed": changed, "missing": missing, "error": None}

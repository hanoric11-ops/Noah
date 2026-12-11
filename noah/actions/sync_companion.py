"""Синхронизация и LAN-обмен файлами Ноя (Этапы 4 и 6: PairDrop + Syncthing).

Обеспечивает:
  • проверку локальной папки LAN-обмена ``data/share/`` (PairDrop через веб-пульт);
  • проверку доступности локального Syncthing API (``127.0.0.1:8384``, опционально);
  • сбор безопасного переносимого ZIP-пакета синхронизации
    (``data/sync_bundles/noah_sync_<ts>.zip``) без секретных токенов и ключей.
"""
from __future__ import annotations

import datetime as _dt
import json
import os
import shutil
import zipfile
from pathlib import Path

from noah.actions.registry import Action, register
from noah.backup import _sanitize_config
from noah.paths import app_data_dir, safe_zip_write

_EXCLUDE_SYNC_NAMES = {"noah.token", "noah.lock", ".env", "secrets.json"}
_EXCLUDE_SYNC_EXTS = {".pem", ".key", ".p12", ".pfx"}


def _probe_local_syncthing(url: str = "http://127.0.0.1:8384/rest/system/ping", timeout_s: float = 0.6) -> tuple[bool, str]:
    try:
        import requests
        r = requests.get(url, timeout=timeout_s)
        if r.status_code in (200, 401, 403):
            return True, f"отвечает (HTTP {r.status_code})"
        return False, f"HTTP {r.status_code}"
    except Exception:
        return False, "не запущен"


def sync_status() -> str:
    """Статус LAN-обмена (PairDrop), Syncthing и переносимых бандлов (safe)."""
    data = Path(app_data_dir())
    share_dir = data / "share"
    bundles_dir = data / "sync_bundles"

    share_files = [p for p in share_dir.iterdir() if p.is_file()] if share_dir.is_dir() else []
    share_kb = sum(p.stat().st_size for p in share_files) / 1024.0 if share_files else 0.0

    bundles = [p for p in bundles_dir.glob("noah_sync_*.zip") if p.is_file()] if bundles_dir.is_dir() else []
    st_ok, st_msg = _probe_local_syncthing()

    return (
        "Синхронизация и LAN-обмен:\n"
        f"• LAN-обмен (PairDrop в веб-пульте /api/share): файлов {len(share_files)}, {share_kb:.1f} КБ\n"
        f"• Syncthing (127.0.0.1:8384): {'готов' if st_ok else 'офлайн'} ({st_msg})\n"
        f"• Переносимые бандлы (data/sync_bundles/): {len(bundles)} шт."
    )


def sync_prepare_bundle(share: bool = False) -> str:
    """Собрать безопасный ZIP-архив для переноса настроек/памяти/личностей на другое устройство (confirm)."""
    data = Path(app_data_dir())
    bundles_dir = data / "sync_bundles"
    bundles_dir.mkdir(parents=True, exist_ok=True)
    ts = _dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    out_zip = bundles_dir / f"noah_sync_{ts}.zip"

    added = 0
    with zipfile.ZipFile(out_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        # 1. Очищенный config.json (секреты занулены через backup._sanitize_config)
        try:
            from noah.config import load as load_cfg
            safe_cfg = _sanitize_config(load_cfg() or {})
            zf.writestr("config.sanitized.json", json.dumps(safe_cfg, ensure_ascii=False, indent=2))
            added += 1
        except Exception:
            pass

        # 2. Не-секретные подкаталоги данных (personas, mind/knowledge, appgen без тяжёлых venv)
        for sub in ("personas", "mind"):
            src_sub = data / sub
            if not src_sub.is_dir():
                continue
            for root, dirs, files in os.walk(src_sub):
                dirs[:] = [d for d in dirs if d not in ("finetune", "__pycache__")]
                for fn in files:
                    fp = Path(root) / fn
                    if fn.lower() in _EXCLUDE_SYNC_NAMES or fp.suffix.lower() in _EXCLUDE_SYNC_EXTS:
                        continue
                    rel = fp.relative_to(data).as_posix()
                    try:
                        safe_zip_write(zf, fp, rel)
                        added += 1
                    except (OSError, ValueError):
                        continue

    extra = ""
    if share:
        sdir = data / "share"
        sdir.mkdir(parents=True, exist_ok=True)
        sh_path = sdir / out_zip.name
        shutil.copy2(out_zip, sh_path)
        extra = f"\n• Скопировано в LAN-папку PairDrop: {sh_path}"

    size_kb = out_zip.stat().st_size / 1024.0
    return (
        f"Пакет синхронизации создан: {out_zip}\n"
        f"• Файлов внутри: {added}, размер: {size_kb:.1f} КБ (секреты и токены исключены){extra}"
    )


register(Action(
    name="sync_status",
    description="Показать статус LAN-обмена (PairDrop), локального Syncthing и бандлов синхронизации.",
    parameters={"type": "object", "properties": {}},
    risk="safe",
    func=sync_status,
))

register(Action(
    name="sync_prepare_bundle",
    description="Собрать безопасный ZIP-пакет настроек, памяти и личностей (без секретов) для переноса на другое устройство.",
    parameters={
        "type": "object",
        "properties": {
            "share": {"type": "boolean", "description": "Скопировать пакет сразу в LAN-папку PairDrop (/api/share).", "default": False},
        },
        "required": [],
    },
    risk="confirm",
    func=sync_prepare_bundle,
))

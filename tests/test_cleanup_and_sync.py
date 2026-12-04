"""Тесты анализа диска/дубликатов (cleanup) и синхронизации PairDrop/Syncthing."""
from __future__ import annotations

import json
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from noah.actions import REGISTRY, execute  # noqa: E402
from noah.paths import set_data_dir_override  # noqa: E402


def test_cleanup_duplicates_and_disk_top(tmp_path):
    assert REGISTRY["cleanup_duplicates"].risk_for({}) == "safe"
    assert REGISTRY["cleanup_disk_top"].risk_for({}) == "safe"

    # Блокировка системных путей
    assert "запрещён" in execute("cleanup_duplicates", {"root": "/"})
    assert "исключён" in execute("cleanup_duplicates", {"root": "/proc/self"}) or "запрещён" in execute("cleanup_duplicates", {"root": "/proc"})

    sub_a = tmp_path / "docs"
    sub_b = tmp_path / "archive"
    sub_a.mkdir()
    sub_b.mkdir()

    # Два точных дубликата (20 КБ) + один файл того же размера, но другого содержимого
    dup_payload = b"A1234567" * 2560
    other_payload = b"B1234567" * 2560
    (sub_a / "report.bin").write_bytes(dup_payload)
    (sub_b / "report_copy.bin").write_bytes(dup_payload)
    (sub_b / "unique_same_size.bin").write_bytes(other_payload)

    out_dup = execute("cleanup_duplicates", {"root": str(tmp_path), "min_size_kb": 16})
    assert "Найдено групп: 1" in out_dup
    assert "лишних копий: 1" in out_dup
    assert "report.bin" in out_dup and "report_copy.bin" in out_dup
    assert "unique_same_size.bin" not in out_dup

    out_top = execute("cleanup_disk_top", {"root": str(tmp_path), "top_n": 10})
    assert "Крупные подпапки:" in out_top
    assert "archive" in out_top and "docs" in out_top


def test_sync_status_and_prepare_bundle_excludes_secrets(tmp_path, monkeypatch):
    set_data_dir_override(str(tmp_path))
    assert REGISTRY["sync_status"].risk_for({}) == "safe"
    assert REGISTRY["sync_prepare_bundle"].risk_for({}) == "confirm"

    # Подготовим фиктивные данные + секретный токен, который НЕ должен попасть в архив
    (tmp_path / "noah.token").write_text("TOP_SECRET_BUS_TOKEN", encoding="utf-8")
    (tmp_path / "personas").mkdir()
    (tmp_path / "personas" / "hero.json").write_text('{"name":"Hero"}', encoding="utf-8")
    (tmp_path / "mind").mkdir()
    (tmp_path / "mind" / "notes.txt").write_text("моя заметка", encoding="utf-8")
    (tmp_path / "mind" / "secret.key").write_text("PRIVATE_KEY_NEVER_EXPORT", encoding="utf-8")

    monkeypatch.setattr(
        "noah.config.load",
        lambda: {"brains": {"cloud": {"api_key": "sk-very-secret-key-12345"}}, "ui": {"theme": "dark"}},
    )

    st = execute("sync_status", {})
    assert "LAN-обмен" in st and "Syncthing" in st

    res = execute("sync_prepare_bundle", {"share": True})
    assert "Пакет синхронизации создан" in res
    assert "PairDrop" in res

    bundles = list((tmp_path / "sync_bundles").glob("noah_sync_*.zip"))
    assert len(bundles) == 1
    assert (tmp_path / "share" / bundles[0].name).is_file()

    with zipfile.ZipFile(bundles[0], "r") as zf:
        names = set(zf.namelist())
        assert "personas/hero.json" in names
        assert "mind/notes.txt" in names
        assert "noah.token" not in names
        assert "mind/secret.key" not in names
        assert "config.sanitized.json" in names
        cfg_data = json.loads(zf.read("config.sanitized.json").decode("utf-8"))
        assert cfg_data["brains"]["cloud"]["api_key"] == ""
        assert cfg_data["ui"]["theme"] == "dark"

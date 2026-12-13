"""Tests for full-by-default installed-application inventory collection."""
from __future__ import annotations


def test_linux_desktop_inventory_has_no_default_row_or_name_cap(tmp_path, monkeypatch):
    from noah.actions import system_os

    apps_dir = tmp_path / "applications"
    apps_dir.mkdir()
    long_name = "Application" + "x" * 175
    for index in range(225):
        (apps_dir / f"desktop-{index:03}.desktop").write_text("", encoding="utf-8")
    (apps_dir / f"{long_name}.desktop").write_text("", encoding="utf-8")

    monkeypatch.setattr(system_os.os, "name", "posix")
    monkeypatch.setattr(system_os, "_application_entry_directories", lambda: (apps_dir,))

    all_apps = system_os.collect_installed_apps()
    selected = system_os.collect_installed_apps(limit=110)

    assert len(all_apps) == 226
    assert any(app["name"] == long_name for app in all_apps)
    assert len(selected) == 110


def test_apps_snapshot_includes_all_collected_records(tmp_path, monkeypatch):
    import json

    from noah.actions import system_os

    expected = [{"name": f"Application {index}", "version": str(index)} for index in range(350)]
    monkeypatch.setattr(system_os, "collect_installed_apps", lambda: expected)
    monkeypatch.setattr(system_os, "os_backups_dir", lambda: tmp_path)

    result = system_os.os_backup(action="snapshot_apps")

    snapshot = next(tmp_path.glob("apps_snapshot_*.json"))
    saved = json.loads(snapshot.read_text(encoding="utf-8"))
    assert len(saved) == 350
    assert saved == expected
    assert "программ: 350" in result

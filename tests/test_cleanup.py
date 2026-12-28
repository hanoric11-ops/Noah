"""Тесты аналитики и чистки (фаза 7).

Проверяем:
- действия зарегистрированы с правильными уровнями риска;
- status/report — безопасные, работают без удаления;
- cleanup_crash — ротационная очистка (лимит);
- cleanup_temp блокирует не-временные пути;
- cleanup_temp удаляет только старые файлы в известном temp-каталоге.
"""
import os
import sys
import time
import types

if "requests" not in sys.modules:
    req = types.ModuleType("requests")

    class _Exc(Exception):
        pass

    req.exceptions = types.ModuleType("requests.exceptions")
    req.exceptions.RequestException = _Exc
    sys.modules["requests"] = req

import noah.actions as A  # noqa: E402
from noah.actions import execute  # noqa: E402


def test_cleanup_actions_registered():
    for n in ("cleanup_status", "cleanup_report", "cleanup_temp", "cleanup_crash"):
        assert n in A.REGISTRY, f"не зарегистрировано {n}"
    assert A.REGISTRY["cleanup_status"].risk_for({}) == "safe"
    assert A.REGISTRY["cleanup_report"].risk_for({}) == "safe"
    assert A.REGISTRY["cleanup_temp"].risk_for({}) == "confirm"
    assert A.REGISTRY["cleanup_crash"].risk_for({}) == "confirm"


def test_status_and_report_safe(tmp_path):
    from noah.paths import set_data_dir_override
    set_data_dir_override(str(tmp_path))
    status = execute("cleanup_status", {})
    assert "Диск" in status
    report = execute("cleanup_report", {})
    assert "можно очистить" in report


def test_crash_rotation(tmp_path):
    from noah.paths import set_data_dir_override
    set_data_dir_override(str(tmp_path))
    cd = os.path.join(str(tmp_path), "crash")
    os.makedirs(cd, exist_ok=True)
    for i in range(15):
        p = os.path.join(cd, f"crash_2026010{i}_120000.log")
        open(p, "w").write("x")
        os.utime(p, (time.time() - 100000, time.time() - 100000))
    out = execute("cleanup_crash", {"keep": 5})
    assert "удалено" in out
    assert len(os.listdir(cd)) == 5


def test_cleanup_temp_blocks_unsafe_path(tmp_path):
    from noah.paths import set_data_dir_override
    set_data_dir_override(str(tmp_path))
    out = execute("cleanup_temp", {"target": "/etc"})
    assert "отмена" in out or "не является" in out


def test_cleanup_temp_removes_only_old(tmp_path, monkeypatch):
    from noah.paths import set_data_dir_override
    set_data_dir_override(str(tmp_path))
    # временная папка
    tmpd = os.path.join(str(tmp_path), "tmp")
    os.makedirs(tmpd, exist_ok=True)
    # старый файл
    old = os.path.join(tmpd, "old.tmp")
    open(old, "w").write("x")
    os.utime(old, (time.time() - 100 * 86400, time.time() - 100 * 86400))
    # свежий файл (не должен удалиться)
    fresh = os.path.join(tmpd, "fresh.tmp")
    open(fresh, "w").write("y")
    # добавляем tmpd в known temp dirs
    monkeypatch.setattr("noah.actions.cleanup._temp_dirs", lambda: [tmpd])
    out = execute("cleanup_temp", {"max_age_days": 7, "limit": 100})
    assert "удалено" in out
    assert not os.path.exists(old)
    assert os.path.exists(fresh), "свежий файл не должен удаляться"


def test_cleanup_preview_and_delete_use_same_eligible_files(tmp_path, monkeypatch):
    from noah.actions import cleanup
    from noah.home_widgets import scan_cleanup_summary

    root = tmp_path / 'temporary'
    root.mkdir()
    crash = tmp_path / 'crash'
    crash.mkdir()
    old = root / 'old.tmp'
    old.write_bytes(b'old data')
    os.utime(old, (time.time() - 10 * 86400,) * 2)
    fresh = root / 'fresh.tmp'
    fresh.write_bytes(b'fresher')
    (crash / 'crash_report.log').write_bytes(b'diagnostic')
    monkeypatch.setattr(cleanup, '_temp_dirs', lambda: [str(root), str(root / '.')])
    monkeypatch.setattr(cleanup, '_crash_dir', lambda: str(crash))
    preview = scan_cleanup_summary(force=True)
    assert (preview['temp_files'], preview['reclaimable_bytes'], preview['crash_bytes']) == (1, 8, 10)
    assert 'Итого: можно очистить ~1' in cleanup.cleanup_report()
    assert 'удалено 1' in cleanup.cleanup_temp(target=str(root))
    assert not old.exists() and fresh.exists()
    assert scan_cleanup_summary()['temp_files'] == 0
    assert (crash / 'crash_report.log').exists()
    assert 'удалено 1' in cleanup.cleanup_crash(keep=0)
    assert scan_cleanup_summary()['crash_bytes'] == 0


def test_cleanup_refuses_target_outside_canonical_root(tmp_path, monkeypatch):
    from noah.actions import cleanup

    root = tmp_path / 'temporary'
    root.mkdir()
    outside = tmp_path / 'documents'
    outside.mkdir()
    marker = outside / 'preserve.txt'
    marker.write_bytes(b'keep')
    os.utime(marker, (time.time() - 10 * 86400,) * 2)
    monkeypatch.setattr(cleanup, '_temp_dirs', lambda: [str(root)])
    assert 'отмена' in cleanup.cleanup_temp(target=str(root / '..' / 'documents'))
    assert marker.read_bytes() == b'keep'

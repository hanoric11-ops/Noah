"""Пункт дипсику №9: single instance (защищён от двойного запуска)."""
import os
import sys

import run_noah


def test_single_instance_lock(tmp_path, monkeypatch):
    """Lock-файл: второй экземпляр не запускается (§10)."""
    # Перенаправим lock-файл в tmp
    lock_path = tmp_path / "data" / "noah.lock"
    monkeypatch.setattr(run_noah, "_lock_path", lambda: lock_path)

    lp = run_noah._acquire_single_instance()
    assert lp is not None
    assert lp.is_file()

    # Второй вызов — другой экземпляр → None (уже запущен)
    lp2 = run_noah._acquire_single_instance()
    assert lp2 is None

    # Освободим — следующий экземпляр может запуститься
    run_noah._release_single_instance(lp)
    lp3 = run_noah._acquire_single_instance()
    assert lp3 is not None
    run_noah._release_single_instance(lp3)

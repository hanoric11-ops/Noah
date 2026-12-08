"""Регрессионные тесты по разбору реального Windows 11 лога запуска Ной v1.0.

Покрывает исправления:
1. Карантинный и резервный ZIP для файлов со старой датой mtime < 1980-01-01.
2. Защита dev-менеджеров пакетов (npm/node_modules/qwen-code и др.) в cleanup_leftovers
   и мягкая обработка WinError 32 / PermissionError без краша ядра.
3. Разрешение безопасного UDP SOCK_DGRAM route-probe 10.255.255.255:1 в socket_guard
   при сохранении жёсткой блокировки TCP/сторонних соединений.
4. Отсечка одиночных комнатных щелчков (< 4 активных кадров) в WakeListener без запуска STT.
5. Снижение фоновой нагрузки: throttling Web3D в idle, loadguard warmup/cooldown,
   fileindex пауза, ORT log_severity_level=3.
"""
from __future__ import annotations

import os
from pathlib import Path
import queue
import socket
import sys
import time
import zipfile

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def test_leftovers_clean_pre_1980_timestamp_zip_safety(tmp_path, monkeypatch):
    from noah.actions import cleanup as cln
    from noah.paths import safe_zip_write

    monkeypatch.setattr(cln, "app_data_dir", lambda: str(tmp_path / "_data"))
    app_root = tmp_path / "appdata"
    app_root.mkdir()

    old_vendor = app_root / "AncientTool_1970"
    old_vendor.mkdir()
    f_old = old_vendor / "legacy.bin"
    f_old.write_bytes(b"ancient-payload")
    # mtime = 1970-01-02 (до 1980-01-01) — стандартный zipfile.write() падает с ValueError
    os.utime(f_old, (86400, 86400))
    os.utime(old_vendor, (86400, 86400))

    res = cln.cleanup_leftovers_clean(
        paths=[str(old_vendor)],
        quarantine=True,
        allowed_roots=[str(app_root)],
    )
    assert "Очищено хвостов: 1" in res
    assert not old_vendor.exists()
    q_zips = list((tmp_path / "_data" / "quarantine").glob("leftover_*_AncientTool_1970.zip"))
    assert len(q_zips) == 1
    with zipfile.ZipFile(q_zips[0], "r") as zf:
        assert zf.testzip() is None
        info = zf.getinfo("AncientTool_1970/legacy.bin")
        assert info.date_time[0] >= 1980
        assert zf.read("AncientTool_1970/legacy.bin") == b"ancient-payload"

    # Прямая проверка общего хелпера safe_zip_write для backup/game_saves/sync (включая отрицательный timestamp)
    direct_zip = tmp_path / "direct.zip"
    f_direct = tmp_path / "epoch.dat"
    f_direct.write_bytes(b"1970")
    os.utime(f_direct, (-500000, -500000))
    with zipfile.ZipFile(direct_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        safe_zip_write(zf, f_direct, "epoch.dat")
    with zipfile.ZipFile(direct_zip, "r") as zf:
        assert zf.read("epoch.dat") == b"1970"
        assert zf.getinfo("epoch.dat").date_time[0] == 1980


def test_leftovers_protects_npm_and_survives_locked_file_permission_error(tmp_path, monkeypatch):
    from noah.actions import cleanup as cln
    from noah.core import _process_bus_message

    monkeypatch.setattr(cln, "app_data_dir", lambda: str(tmp_path / "_data"))
    app_root = tmp_path / "roaming"
    app_root.mkdir()
    monkeypatch.setattr(cln, "_leftover_app_roots", lambda roots=None: [app_root.resolve()])
    monkeypatch.setattr(cln, "_collect_installed_tokens", lambda extra_names=None: set())
    monkeypatch.setattr(cln, "_find_registry_leftovers", lambda installed, max_items=None: [])

    old_ts = time.time() - 40 * 86400
    # 1. Глобальный пакетный менеджер npm не должен предлагаться на снос как «хвост»
    npm_dir = app_root / "npm"
    (npm_dir / "node_modules" / "@qwen-code").mkdir(parents=True)
    locked_js = npm_dir / "node_modules" / "@qwen-code" / "main.js"
    locked_js.write_text("console.log('ok');", encoding="utf-8")
    os.utime(locked_js, (old_ts, old_ts))
    os.utime(npm_dir, (old_ts, old_ts))

    # 2. Кастомный хвост с одним занятым процессом файлом и ещё один нормальный хвост
    busy_dir = app_root / "StaleBusyVendor"
    busy_dir.mkdir()
    busy_file = busy_dir / "in_use.lock"
    busy_file.write_bytes(b"busy")
    os.utime(busy_file, (old_ts, old_ts))
    os.utime(busy_dir, (old_ts, old_ts))

    free_dir = app_root / "StaleFreeVendor"
    free_dir.mkdir()
    free_file = free_dir / "cache.tmp"
    free_file.write_bytes(b"free")
    os.utime(free_file, (old_ts, old_ts))
    os.utime(free_dir, (old_ts, old_ts))

    tails = cln.find_leftover_tails(roots=[str(app_root)], installed_names=[], min_age_days=14, include_registry=False)
    tail_names = {it["name"] for it in tails}
    assert "npm" not in tail_names
    assert "StaleBusyVendor" in tail_names
    assert "StaleFreeVendor" in tail_names

    orig_unlink = Path.unlink

    def _fake_unlink(self_p, *args, **kwargs):
        if self_p.name == "in_use.lock":
            raise PermissionError(32, "Процесс не может получить доступ к файлу", str(self_p))
        return orig_unlink(self_p, *args, **kwargs)

    monkeypatch.setattr(Path, "unlink", _fake_unlink)

    class _Bus:
        def __init__(self):
            self.sent = []

        def send(self, msg):
            self.sent.append(msg)

    class _Core:
        _config = {}
        _mind = None

    bus = _Bus()
    core = _Core()
    _process_bus_message(core, bus, {
        "type": "security.action",
        "action": "leftovers_clean",
        "paths": [str(busy_dir), str(free_dir)],
    })
    res_msg = bus.sent[-1]
    assert res_msg["ok"] is True
    assert res_msg["action"] == "leftovers_clean"
    assert str(free_dir) in res_msg["cleaned_paths"]
    assert str(busy_dir) not in res_msg["cleaned_paths"]
    assert "Очищено хвостов: 1" in res_msg["message"]
    assert "занята другим процессом" in res_msg["message"]
    assert not free_dir.exists()
    assert busy_dir.exists()


def test_supervisor_allows_udp_lan_ip_probe_without_block_net_while_blocking_tcp(monkeypatch):
    import pytest
    from noah import supervisor as sup
    from noah.remote import lan_ip_candidates

    sup.uninstall_socket_guard()
    monkeypatch.setattr(sup, "_log_host_change", lambda *a, **kw: None)
    monkeypatch.setattr(sup, "_get_cached_allowed_ips", lambda ttl_s=60.0: {"127.0.0.1", "::1"})

    blocks_before = len(sup.get_recent_whitelist_blocks(50))
    sup.install_socket_guard()
    try:
        # 1. UDP SOCK_DGRAM probe на ("10.255.255.255", 1) — НЕ должен вызывать WhitelistBlockedError
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                s.connect(("10.255.255.255", 1))
        except sup.WhitelistBlockedError as exc:
            pytest.fail(f"UDP route-probe 10.255.255.255:1 не должен блокироваться стражем: {exc}")
        except OSError:
            # В изолированном окружении ОС сама может вернуть ENETUNREACH — это допустимо,
            # главное что страж НЕ выдал WhitelistBlockedError и не записал block_net.
            pass

        # Вызов lan_ip_candidates() не порождает новых whitelist-блокировок
        _ = lan_ip_candidates()
        blocks_after_probe = sup.get_recent_whitelist_blocks(50)
        assert len(blocks_after_probe) == blocks_before

        # 2. А вот TCP SOCK_STREAM на ("10.255.255.255", 1) или UDP на порт 80 — строго блокируются!
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s_tcp:
            with pytest.raises(sup.WhitelistBlockedError):
                s_tcp.connect(("10.255.255.255", 1))
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s_udp80:
            with pytest.raises(sup.WhitelistBlockedError):
                s_udp80.connect(("10.255.255.255", 80))
    finally:
        sup.uninstall_socket_guard()


def test_wake_ignores_single_frame_click_without_calling_stt(monkeypatch):
    from noah.wake import WakeListener

    stt_calls = []

    class _DummyMouth:
        def is_set(self):
            return False

    class _DummyEngine:
        mouth_busy = _DummyMouth()

    from noah import voice_engine
    monkeypatch.setattr(voice_engine, "ENGINE", _DummyEngine())

    wl = WakeListener(on_command=lambda t: None, cfg={"voice": {"min_voice_rms": 120.0}})
    monkeypatch.setattr(wl, "_transcribe_meta", lambda audio, **kw: stt_calls.append(len(audio)) or {"text": "", "no_speech_prob": 1.0, "avg_logprob": -2.0})

    # Генерируем буфер: тишина -> 1 громкий щелчок (30 мс) -> 1.1 с тишины (закрытие сегмента)
    quiet = (np.zeros(480, dtype=np.int16)).tobytes()
    click = (np.full(480, 400, dtype=np.int16)).tobytes()  # rms=400 > 120, но всего 1 кадр!

    wl._alive = True
    wl._q = queue.Queue()
    for _ in range(5):
        wl._q.put(quiet)
    wl._q.put(click)
    for _ in range(45):
        wl._q.put(quiet)

    import threading
    t = threading.Thread(target=wl._run, daemon=True)
    t.start()
    deadline = time.time() + 2.0
    while not wl._q.empty() and time.time() < deadline:
        time.sleep(0.02)
    time.sleep(0.1)
    wl._alive = False
    t.join(timeout=1.5)

    assert stt_calls == []
    assert wl._empty_frags == 0


def test_idle_cpu_and_log_noise_guards():
    from noah import fileindex, loadguard

    assert fileindex.SCAN_PAUSE_S >= 0.04
    assert loadguard._WARMUP_SEC >= 15.0
    assert loadguard._WARN_COOLDOWN_SEC >= 120.0

    scene_src = (ROOT / "noah" / "ui" / "web3d" / "scene.js").read_text(encoding="utf-8")
    assert "_targetIdleFrameMs" in scene_src
    assert "_markActive" in scene_src

    giga_src = (ROOT / "noah" / "stt_gigaam.py").read_text(encoding="utf-8")
    assert "log_severity_level = 3" in giga_src
    ve_src = (ROOT / "noah" / "voice_engine.py").read_text(encoding="utf-8")
    assert "log_severity_level = 3" in ve_src
    shim_src = (ROOT / "noah" / "_blue_shim.py").read_text(encoding="utf-8")
    assert "log_severity_level = 3" in shim_src

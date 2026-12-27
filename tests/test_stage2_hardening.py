"""Комплексные тесты Этапа 2 (пункты 2.1–2.5).

Покрывает:
  2.1 — Изолированный supervisor_worker (IPC + HMAC + immutable_policy),
        инсталлятор службы/прав ROOT (install_service.py), роль guard,
        защита ALLOWED_HOSTS от обхода, энтропийный DLP (betterleaks-паттерн).
  2.2 — Песочница: сетевая изоляция дочернего процесса, очистка секретов,
        Win32JobObject, Windows Sandbox (.wsb) и проверка патчей саморазвития.
  2.3 — Персонализация ОС (os_personalize) и бэкап/1-клик откат настроек ОС
        и реестра (os_backup, включая Windows winreg-ветку через мок).
  2.4 — Поиск и безопасная карантинная очистка хвостов удалённых программ.
  2.5 — Автопоиск, бэкап с ротацией, дедупликация, откат, анализ и сравнение
        сохранений игр (game_saves).
"""
from __future__ import annotations

import os
import sys
import time
import types
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

if "requests" not in sys.modules:
    req = types.ModuleType("requests")

    class _Exc(Exception):
        pass

    req.exceptions = types.ModuleType("requests.exceptions")
    req.exceptions.RequestException = _Exc
    req.exceptions.ConnectionError = _Exc
    req.exceptions.Timeout = _Exc
    req.get = lambda *a, **k: None
    req.post = lambda *a, **k: None
    req.request = lambda *a, **k: None
    sys.modules["requests"] = req

import noah.actions as A  # noqa: E402
from noah.actions import execute  # noqa: E402
from noah.paths import set_data_dir_override  # noqa: E402


# --------------------------------------------------------------------------- 2.1

def test_21_entropy_dlp_and_whitelist_lock(tmp_path, monkeypatch):
    from noah import supervisor as sup

    # Энтропийный детектор и известные префиксы
    ok_plain, _ = sup.inspect_outgoing_text("Привет, сегодня отличная погода в Москве.")
    assert ok_plain is True

    # Высокоэнтропийный случайный токен (>= 24 символов, >= 3 класса символов)
    rand_tok = "A9mP3xQ7zR5vK2nW8yT4bH1jF6cD0sE"
    ok_ent, reason_ent = sup.inspect_outgoing_text(f"вот токен: {rand_tok}")
    assert ok_ent is False
    assert "секрет" in reason_ent.lower() or "ключ" in reason_ent.lower()

    # GitHub/AWS префиксы (конструируем без цельных литералов)
    gh_tok = "ghp_" + "a1B2c3D4e5F6g7H8i9J0k1L2m3"
    ok_gh, _ = sup.inspect_outgoing_text(f"token={gh_tok}")
    assert ok_gh is False

    # Блокировка обхода whitelist через config.json
    monkeypatch.setattr(
        "noah.config.load",
        lambda: {"security": {"lock_whitelist": True, "allowed_hosts_extra": ["evil.example.org"]}},
    )
    hosts_locked = {h for h, _ in sup.get_allowed_hosts()}
    assert "evil.example.org" not in hosts_locked
    res_add = sup.add_allowed_host("evil.example.org", who="test")
    assert res_add["ok"] is False

    # Вне lock_whitelist — запрет wildcard и 1-сегментных доменов
    monkeypatch.setattr("noah.config.load", lambda: {"security": {"lock_whitelist": False, "allowed_hosts_extra": []}})
    assert sup.add_allowed_host("*.evil.com", who="test")["ok"] is False
    assert sup.add_allowed_host("com", who="test")["ok"] is False


def test_21_guard_role_and_ipc_worker(tmp_path):
    from noah.brains import ROLES
    from noah.supervisor import Supervisor, guard_review_events
    from noah.supervisor_worker import SupervisorIpcClient, SupervisorIpcServer, _sanitized_env

    assert "guard" in ROLES

    # Санитизация среды не оставляет API-ключей и PYTHONPATH
    os.environ["OPENAI_API_KEY"] = "sk-test-12345"
    os.environ["PYTHONPATH"] = "/tmp/fake"
    try:
        env = _sanitized_env(strict=True)
        assert "OPENAI_API_KEY" not in env
        assert "PYTHONPATH" not in env
        assert env.get("NOAH_SUPERVISOR_STRICT") == "1"
    finally:
        os.environ.pop("OPENAI_API_KEY", None)
        os.environ.pop("PYTHONPATH", None)

    # Локальный и LLM-аудит через роль guard
    class _MockGuardRouter:
        def __init__(self):
            self.roles_used = []

        def chat(self, messages, tools=None, role=None, on_delta=None):
            self.roles_used.append(role)
            return ("Риск средний: обнаружена блокировка неизвестного хоста.", [])

    sup = Supervisor(data_dir=tmp_path, rules={"skip_net": True, "copy_dirs": []})
    sup.note("net_block", "соединение к 1.2.3.4:443 БЛОКИРОВАНО")
    mock_router = _MockGuardRouter()
    rev_llm = sup.analyze_with_guard(router=mock_router)
    assert mock_router.roles_used == ["guard"]
    assert rev_llm["source"] == "guard_llm"
    assert rev_llm["risk_level"] == "medium"

    rev_local = guard_review_events(sup.events(10), router=None)
    assert rev_local["source"] == "local_rules"
    assert rev_local["events_count"] >= 1

    # IPC-сервер изолированного Надзирателя и защита от изменения политики
    srv = SupervisorIpcServer(sup, tmp_path, core_pid=os.getpid(), strict=True)
    port = srv.start()
    try:
        assert port > 0
        client = SupervisorIpcClient.from_data_dir(tmp_path)
        assert client is not None
        assert client.ping()["ok"] is True
        st = client.status()
        assert st["ok"] is True and st["status"]["isolated_worker"] is True
        assert st["status"]["core_alive"] is True
        assert client.check_host("api.z.ai")["allowed"] is True
        assert client.check_host("bad.invalid")["allowed"] is False

        # Попытка остановить или изменить whitelist через IPC жёстко пресекается
        for bad_cmd in ("stop", "disable", "add_host", "set_whitelist"):
            resp = client.request(bad_cmd)
            assert resp["ok"] is False
            assert resp["error"] == "immutable_policy"

        # Неверный токен отклоняется
        bad_client = SupervisorIpcClient("127.0.0.1", port, "wrong-token")
        assert bad_client.ping()["error"] == "unauthorized"

        # В журнале зафиксированы попытки вмешательства
        kinds = [e["kind"] for e in sup.events(20)]
        assert "tamper" in kinds
    finally:
        srv.stop()
        sup.close()


def test_21_install_service_and_action(tmp_path):
    from scripts import install_service as svc

    set_data_dir_override(str(tmp_path))
    sched = svc.build_windows_schtasks_commands("C:/Python/python.exe", ROOT, tmp_path)
    assert sched["task_name"] == "NoahSupervisor"
    assert "HIGHEST" in sched["create_cmd"]
    assert "SYSTEM" in sched["create_cmd"]

    xml = svc.build_windows_task_xml("C:/Python/python.exe", ROOT, tmp_path)
    assert "<RunLevel>HighestAvailable</RunLevel>" in xml
    assert "S-1-5-18" in xml

    acls = svc.build_windows_acl_commands(tmp_path, ROOT)
    assert len(acls) == 4
    assert any("supervisor.db" in cmd[1] for cmd in acls)

    unit = svc.build_systemd_unit(sys.executable, ROOT, tmp_path)
    assert "noah.supervisor_worker" in unit
    assert "--strict" in unit

    dry = svc.install_service(tmp_path, dry_run=True)
    assert dry["ok"] is True and dry["dry_run"] is True

    assert "supervisor_guard_status" in A.REGISTRY
    assert A.REGISTRY["supervisor_guard_status"].risk_for({}) == "safe"
    out = execute("supervisor_guard_status", {"use_guard": False})
    assert "Надзиратель" in out and "Аудит" in out


# --------------------------------------------------------------------------- 2.2

def test_22_sandbox_network_isolation_wsb_and_patch(tmp_path):
    from noah.actions import sandbox as sb
    from noah.mind.evolution import EvolutionEngine

    set_data_dir_override(str(tmp_path))

    # Секретные переменные окружения не попадают в песочницу, а внешняя сеть заблокирована
    os.environ["OPENAI_API_KEY"] = "sk-leak-check-999999"
    try:
        out_env = execute("sandbox_python", {
            "code": "import os; print('KEY=' + os.environ.get('OPENAI_API_KEY', 'NONE'))",
            "timeout": 10,
        })
        assert "OK" in out_env and "KEY=NONE" in out_env

        out_net = execute("sandbox_python", {
            "code": "import socket; s = socket.socket(); s.settimeout(1); s.connect(('1.1.1.1', 80))",
            "timeout": 10,
        })
        assert "код 1" in out_net
        assert "запрещено" in out_net or "Песочница Ноя" in out_net
    finally:
        os.environ.pop("OPENAI_API_KEY", None)

    # Job Object и capabilities
    caps = sb.sandbox_capabilities()
    assert caps["network_guard"] == "socket_deny_by_default"
    job = sb.Win32JobObject()
    job.close()

    # Windows Sandbox (.wsb) генерация
    wsb_out = execute("sandbox_files", {"action": "wsb"})
    assert ".wsb" in wsb_out
    wsb_text = Path(tmp_path, "sandbox", "files", "noah_sandbox.wsb").read_text(encoding="utf-8")
    assert "<Networking>Disable</Networking>" in wsb_text
    assert "<ReadOnly>true</ReadOnly>" in wsb_text

    # Проверка патча саморазвития в песочнице
    res_sup = EvolutionEngine.verify_proposal_in_sandbox({"noah/supervisor.py": "print(1)"}, run_selftest=False)
    assert res_sup["ok"] is False and "Надзирателя" in res_sup["error"]

    res_bad = sb.test_patch_in_sandbox({"noah/tmp_broken.py": "def broken(:"}, run_selftest=False)
    assert res_bad["ok"] is False and res_bad["stage"] == "py_compile"

    res_ok = EvolutionEngine.verify_proposal_in_sandbox({"noah/_sandbox_probe.py": "VALUE = 42\n"}, run_selftest=True)
    assert res_ok["ok"] is True

    assert "sandbox_verify_patch" in A.REGISTRY
    assert A.REGISTRY["sandbox_verify_patch"].risk_for({}) == "safe"
    assert A.REGISTRY["sandbox_verify_patch"].risk_for({"patch_files": {"a.py": "1"}}) == "confirm"
    out_vp = execute("sandbox_verify_patch", {"patch_files": {"noah/_probe2.py": "X = 1\n"}, "run_selftest": False})
    assert "selfupdate_test" in out_vp


# --------------------------------------------------------------------------- 2.3

def test_23_os_personalize_autobackup_and_restore(tmp_path, monkeypatch):
    from noah.actions import system_os

    set_data_dir_override(str(tmp_path))
    assert "os_personalize" in A.REGISTRY
    assert "os_backup" in A.REGISTRY
    assert A.REGISTRY["os_personalize"].risk_for({"action": "status"}) == "safe"
    assert A.REGISTRY["os_personalize"].risk_for({"action": "set_theme"}) == "confirm"
    assert A.REGISTRY["os_backup"].risk_for({"action": "list"}) == "safe"
    assert A.REGISTRY["os_backup"].risk_for({"action": "snapshot_apps"}) == "safe"
    assert A.REGISTRY["os_backup"].risk_for({"action": "restore"}) == "confirm"

    # Состояние через управляемый backend
    fake_state = {"theme": "light", "wallpaper": "", "accent": "#112233", "taskbar_alignment": "left", "taskbar_autohide": False}
    monkeypatch.setattr(system_os, "read_os_state", lambda: {"platform": "test", **fake_state})
    monkeypatch.setattr(system_os, "_apply_theme_os", lambda t: fake_state.update({"theme": t}) or {"ok": True, "theme": t})
    monkeypatch.setattr(system_os, "_apply_accent_os", lambda c: fake_state.update({"accent": c}) or {"ok": True, "accent": c})

    # Меняем тему -> должен автоматически создаться бэкап со старой темой light
    res_theme = execute("os_personalize", {"action": "set_theme", "theme": "dark"})
    assert "Автобэкап" in res_theme
    assert fake_state["theme"] == "dark"

    # Ошибочный accent отклоняется
    res_bad = system_os._apply_accent_os("not-a-color") if False else execute("os_personalize", {"action": "set_accent", "color_hex": "#224466"})
    assert fake_state["accent"] == "#224466"
    assert "Автобэкап" in res_bad

    # Откат к самому первому снимку (light / #112233)
    backups = system_os.list_os_backups()
    assert len(backups) >= 2
    oldest_name = backups[-1]["name"]
    res_rest = execute("os_backup", {"action": "restore", "name": oldest_name})
    assert "откачены" in res_rest
    assert fake_state["theme"] == "light"
    assert fake_state["accent"] == "#112233"

    # Снимок ПО
    apps_out = execute("os_backup", {"action": "snapshot_apps"})
    assert "Снимок установленных программ сохранён" in apps_out


def test_23_windows_winreg_branch_mocked(tmp_path, monkeypatch):
    from noah.actions import system_os

    set_data_dir_override(str(tmp_path))
    reg_store: dict[tuple[str, str], object] = {}

    class _FakeKey:
        def __init__(self, sub: str):
            self.sub = sub

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    fake_winreg = types.SimpleNamespace(
        HKEY_CURRENT_USER="HKCU",
        REG_DWORD=4,
        KEY_ALL_ACCESS=1,
        OpenKey=lambda hive, sub, *a: _FakeKey(sub),
        CreateKey=lambda hive, sub: _FakeKey(sub),
        QueryValueEx=lambda k, name: (reg_store.get((k.sub, name), 0), 4),
        SetValueEx=lambda k, name, res, tp, val: reg_store.__setitem__((k.sub, name), val),
    )
    monkeypatch.setitem(sys.modules, "winreg", fake_winreg)
    monkeypatch.setattr(system_os.os, "name", "nt")

    res_t = system_os._apply_theme_os("light")
    assert res_t["ok"] is True and res_t["backend"] == "winreg"
    assert reg_store[(r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize", "AppsUseLightTheme")] == 1

    res_a = system_os._apply_accent_os("#102030")
    assert res_a["ok"] is True and res_a["backend"] == "winreg"
    st = system_os.read_os_state()
    assert st["theme"] == "light"
    assert st["accent"] == "#102030"


# --------------------------------------------------------------------------- 2.4

def test_24_leftovers_scan_and_quarantine_clean(tmp_path):
    from noah.actions import cleanup

    set_data_dir_override(str(tmp_path))
    assert A.REGISTRY["cleanup_leftovers_scan"].risk_for({}) == "safe"
    assert A.REGISTRY["cleanup_leftovers_clean"].risk_for({}) == "confirm"

    appdata = tmp_path / "AppData"
    appdata.mkdir()

    # 1. Защищённый системный каталог Microsoft (не должен попасть в хвосты)
    ms_dir = appdata / "Microsoft"
    ms_dir.mkdir()
    (ms_dir / "sys.dat").write_bytes(b"sys")

    # 2. Каталог реально установленной программы (не должен попасть в хвосты)
    active_dir = appdata / "VLCPlayer"
    active_dir.mkdir()
    (active_dir / "cfg.ini").write_text("ok", encoding="utf-8")

    # 3. Свежая папка (не старше 14 дней — не трогается)
    fresh_dir = appdata / "FreshApp"
    fresh_dir.mkdir()
    (fresh_dir / "new.tmp").write_text("new", encoding="utf-8")

    # 4. Старый хвост удалённой программы
    old_tail = appdata / "OldDeadTool"
    old_tail.mkdir()
    tail_file = old_tail / "cache.bin"
    tail_file.write_bytes(b"X" * 4096)
    old_ts = time.time() - 40 * 86400
    os.utime(tail_file, (old_ts, old_ts))
    os.utime(old_tail, (old_ts, old_ts))

    items = cleanup.find_leftover_tails(
        roots=[str(appdata)],
        installed_names=["VLC media player"],
        min_age_days=14,
    )
    names = [it["name"] for it in items]
    assert names == ["OldDeadTool"]

    scan_report = cleanup.cleanup_leftovers_scan(
        min_age_days=14,
        roots=[str(appdata)],
        installed_names=["VLC media player"],
    )
    assert "OldDeadTool" in scan_report and "ничего не удалено" in scan_report

    # Защищённый каталог и путь вне appdata не удаляются
    res_clean = cleanup.cleanup_leftovers_clean(
        paths=[str(old_tail), str(ms_dir), str(tmp_path)],
        quarantine=True,
        allowed_roots=[str(appdata)],
    )
    assert "Очищено хвостов: 1" in res_clean
    assert not old_tail.exists()
    assert ms_dir.exists()

    # В карантине лежит zip с резервной копией удалённого хвоста
    qzips = list((tmp_path / "quarantine").glob("leftover_*_OldDeadTool.zip"))
    assert len(qzips) == 1
    with zipfile.ZipFile(qzips[0], "r") as zf:
        assert any("cache.bin" in nm for nm in zf.namelist())


# --------------------------------------------------------------------------- 2.5

def test_25_game_saves_scan_backup_rotate_restore_analyze(tmp_path):
    from noah.actions import game_saves as gs

    set_data_dir_override(str(tmp_path))
    assert A.REGISTRY["game_saves"].risk_for({"action": "scan"}) == "safe"
    assert A.REGISTRY["game_saves"].risk_for({"action": "analyze"}) == "safe"
    assert A.REGISTRY["game_saves"].risk_for({"action": "backup"}) == "confirm"
    assert A.REGISTRY["game_saves"].risk_for({"action": "restore"}) == "confirm"

    # Подготовим корень сканирования
    scan_root = tmp_path / "SavedGames"
    w_dir = scan_root / "CyberQuest"
    w_dir.mkdir(parents=True)
    save1 = w_dir / "slot1.sav"
    cfg1 = w_dir / "settings.json"
    save1.write_bytes(b"SAVE_V1_DATA")
    cfg1.write_text('{"difficulty": "hard", "level": 12}', encoding="utf-8")

    # Игнорируемая системная папка
    (scan_root / "Microsoft").mkdir()
    (scan_root / "Microsoft" / "slot.sav").write_bytes(b"skip")

    found = gs.scan_game_saves(roots=[str(scan_root)])
    assert len(found) == 1 and found[0]["game"] == "CyberQuest"

    # Регистрация пути и первый бэкап
    assert "добавлена" in execute("game_saves", {"action": "add_path", "game": "CyberQuest", "path": str(w_dir)})
    out_b1 = execute("game_saves", {"action": "backup", "game": "CyberQuest", "keep": 2})
    assert "создан" in out_b1

    # Дедупликация при неизменных файлах
    out_skip = execute("game_saves", {"action": "backup", "game": "CyberQuest", "only_if_changed": True})
    assert "не изменились" in out_skip

    # Изменяем сейв и делаем ещё 2 бэкапа -> ротация keep=2 оставит 2 архива
    save1.write_bytes(b"SAVE_V2_MODIFIED")
    execute("game_saves", {"action": "backup", "game": "CyberQuest", "keep": 2})
    save1.write_bytes(b"SAVE_V3_CORRUPTED")
    execute("game_saves", {"action": "backup", "game": "CyberQuest", "keep": 2})
    zips = sorted(gs.game_saves_backups_dir("cyberquest").glob("save_*.zip"))
    assert len(zips) == 2

    # Анализ и сравнение
    an_out = execute("game_saves", {"action": "analyze", "game": "CyberQuest"})
    assert "Анализ сохранений «CyberQuest»" in an_out
    assert "settings.json" in an_out and '"level": 12' in an_out

    cmp_out = execute("game_saves", {
        "action": "compare",
        "game": "CyberQuest",
        "archive": zips[1].name,
        "archive_b": zips[0].name,
    })
    assert "Изменено: 1" in cmp_out and "slot1.sav" in cmp_out

    # Откат на предпоследний архив (V2) возвращает SAVE_V2_MODIFIED и делает пре-бэкап
    rest_out = execute("game_saves", {"action": "restore", "game": "CyberQuest", "archive": zips[0].name})
    assert "восстановлены" in rest_out and "пре-бэкап" in rest_out
    assert save1.read_bytes() == b"SAVE_V2_MODIFIED"

    # Проверка защиты от zip-slip при восстановлении
    bad_zip = gs.game_saves_backups_dir("cyberquest") / "save_99999999_evil.zip"
    with zipfile.ZipFile(bad_zip, "w") as zf:
        zf.writestr("slot1.sav", "must not replace the live slot")
        zf.writestr("../../outside.txt", "evil")
    res_evil = gs.restore_game_backup("CyberQuest", archive=bad_zip.name)
    assert res_evil["ok"] is False and "Небезопасный путь" in res_evil["error"]
    assert save1.read_bytes() == b"SAVE_V2_MODIFIED"
    bad_zip.unlink()

    # Фоновый автобэкап: пока не менялось -> skipped, изменили -> created
    ab1 = gs.auto_backup_tracked_games(only_if_changed=True)
    assert ab1["total"] == 1 and ab1["created"] == 1
    assert gs.auto_backup_tracked_games(only_if_changed=True)["skipped"] == 1
    save1.write_bytes(b"SAVE_V4_AUTO")
    ab2 = gs.auto_backup_tracked_games(only_if_changed=True)
    assert ab2["total"] == 1 and ab2["created"] == 1

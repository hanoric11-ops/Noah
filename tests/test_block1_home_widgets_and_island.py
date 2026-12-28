"""Тесты Блока 1: Командный центр (живые виджеты), системное медиа и Островок."""
from __future__ import annotations

import json
import os
import sys
import time
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from noah import config as cfgmod
from noah import home_widgets as hw
from noah import media_control as mc
from noah.core import _KNOWN_TYPES, _process_bus_message
from noah.reminders import ReminderStore
from noah.ui.island import IslandModel


class _FakeBus:
    def __init__(self) -> None:
        self.sent: list[dict] = []

    def send(self, msg: dict) -> None:
        self.sent.append(dict(msg))


def test_home_widgets_store_tasks_notes_and_profile_isolation(tmp_path):
    s1 = hw.HomeWidgetsStore(data_dir=tmp_path, profile="default")
    s2 = hw.HomeWidgetsStore(data_dir=tmp_path, profile="Guest User")

    assert s1.path.name == "home_widgets.json"
    assert s2.path.name == "home_widgets_Guest_User.json"

    empty = s1.snapshot()
    assert empty["tasks_summary"] == "0 из 0"
    assert empty["tasks"] == [] and empty["notes"] == []

    bad = s1.add_task("   ")
    assert not bad["ok"]

    r1 = s1.add_task("Проверить бэкапы")
    r2 = s1.add_task("Купить кофе")
    assert r1["ok"] and r2["ok"]
    assert r2["tasks_total"] == 2 and r2["tasks_done"] == 0
    assert r2["tasks_summary"] == "0 из 2"

    tid = r1["item"]["id"]
    toggled = s1.toggle_task(tid)
    assert toggled["ok"]
    assert toggled["tasks_done"] == 1
    assert toggled["tasks_summary"] == "1 из 2"

    cleared = s1.clear_done_tasks()
    assert cleared["ok"] and cleared["removed"] == 1
    assert cleared["tasks_total"] == 1 and cleared["tasks_summary"] == "0 из 1"

    rem_id = cleared["tasks"][0]["id"]
    deleted = s1.delete_task(rem_id)
    assert deleted["ok"] and deleted["tasks_total"] == 0

    n1 = s1.add_note("Молоко 2 л", category="shopping")
    assert n1["ok"] and n1["item"]["category"] == "shopping"
    nt = s1.toggle_note(n1["item"]["id"])
    assert nt["ok"] and nt["item"]["done"] is True
    nd = s1.delete_note(n1["item"]["id"])
    assert nd["ok"] and nd["notes_total"] == 0

    # Другой профиль остался изолирован
    assert s2.snapshot()["tasks_total"] == 0


def test_system_metrics_and_mood_lines(monkeypatch):
    assert "места на диске" in hw.format_system_mood({"disk_free_gb": 5.0, "disk_used_pct": 95.0})
    assert "Видеопамять" in hw.format_system_mood({"disk_free_gb": 50.0, "gpu_vram_pct": 91.0})
    assert "Высокая нагрузка" in hw.format_system_mood({"disk_free_gb": 50.0, "cpu_pct": 92.0, "ram_pct": 60.0})
    assert "ресурсов с запасом" in hw.format_system_mood({"disk_free_gb": 120.0, "cpu_pct": 12.0, "ram_pct": 35.0})

    monkeypatch.setattr(
        hw,
        "_read_gpu_cached",
        lambda gpu_ttl_sec=12.0: ("NVIDIA GeForce RTX 4070", {"util_pct": 22.0, "vram_used_mb": 2048.0, "vram_total_mb": 12288.0}),
    )
    snap = hw.collect_system_metrics(include_gpu=True, include_disk=True)
    assert snap["gpu_name"] == "NVIDIA GeForce RTX 4070"
    assert snap["gpu_util_pct"] == 22.0
    assert snap["gpu_vram_used_gb"] == 2.0
    assert snap["gpu_vram_total_gb"] == 12.0
    assert snap["disk_free_gb"] is not None
    assert snap["mood_line"]


def test_cleanup_scan_and_weather_cache(tmp_path, monkeypatch):
    sample_dir = tmp_path / "temp_sample"
    sample_dir.mkdir()
    f1 = sample_dir / "old.tmp"
    f1.write_bytes(b"a" * 2048)
    os.utime(f1, (time.time() - 10 * 86400,) * 2)

    from noah.actions import cleanup as clmod
    monkeypatch.setattr(clmod, "_temp_dirs", lambda: [str(sample_dir)])
    monkeypatch.setattr(clmod, "_crash_dir", lambda: str(tmp_path / "no_crash"))

    cl = hw.scan_cleanup_summary(force=True)
    assert cl["ok"] is True
    assert cl["temp_files"] == 1
    assert cl["reclaimable_bytes"] == 2048
    assert f1.exists()  # ничего не удаляется при сканировании!

    hw.clear_weather_cache()
    no_city = hw.get_home_weather(city="", config={"profiles": {"active": "default", "data": {}}})
    assert no_city["ok"] is False and no_city["configured"] is False

    pending = hw.get_home_weather(city="Лондон", force=False, auto_fetch=False)
    assert pending["ok"] is False and pending.get("pending") is True

    calls: list[str] = []
    from noah.actions import web as webmod
    monkeypatch.setattr(webmod, "get_weather", lambda c: (calls.append(c), f"{c}: +14°C, ясно")[1])

    live = hw.get_home_weather(city="Лондон", force=True)
    assert live["ok"] is True
    assert "+14°C" in live["summary"]
    assert len(calls) == 1

    cached = hw.get_home_weather(city="Лондон", force=False, auto_fetch=False)
    assert cached["ok"] is True
    assert len(calls) == 1  # взят из кэша


def test_media_control_linux_and_windows_mocks(monkeypatch):
    mc.invalidate_media_cache()
    assert mc.normalize_media_command("Пауза") == "pause"
    assert mc.normalize_media_command("previous") == "prev"
    assert mc.normalize_media_command("неизвестно") is None

    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(mc.shutil, "which", lambda name: "/usr/bin/playerctl" if name == "playerctl" else None)

    def _fake_run(cmd, **_kw):
        if "metadata" in cmd:
            return types.SimpleNamespace(returncode=0, stdout="Playing\tMidnight City\tM83\tHurry Up\tspotify\n", stderr="")
        return types.SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(mc.subprocess, "run", _fake_run)
    st = mc.get_media_status(force=True)
    assert st["ok"] and st["playing"] is True
    assert st["title"] == "Midnight City"
    assert st["artist"] == "M83"
    assert st["source_app"] == "spotify"

    cmd_res = mc.send_media_command("next")
    assert cmd_res["ok"] and cmd_res["command"] == "next"
    assert mc.send_media_command("bad_cmd")["ok"] is False

    # Windows GSMTC парсинг
    mc.invalidate_media_cache()
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(mc.shutil, "which", lambda name: "powershell.exe" if "powershell" in name else None)
    monkeypatch.setattr(
        mc.subprocess,
        "run",
        lambda cmd, **_kw: types.SimpleNamespace(
            returncode=0,
            stdout=json.dumps({
                "ok": True,
                "available": True,
                "playing": False,
                "status": "paused",
                "title": "Время",
                "artist": "Кино",
                "album": "",
                "source_app": "Yandex.Music",
            }),
            stderr="",
        ),
    )
    wst = mc.get_media_status(force=True)
    assert wst["ok"] and wst["playing"] is False
    assert wst["title"] == "Время" and wst["artist"] == "Кино"


def test_island_model_priority_order():
    m = IslandModel(wake_enabled=True)
    assert m.compute_display(now=100.0)["mode"] == "idle"

    m.set_reminders([
        {"id": 12, "text": "Созвон с командой", "due_ts": time.time() + 1800},
        {"id": 9, "text": "Попить воды", "due_ts": time.time() + 300},
    ])
    d_rem = m.compute_display(now=100.0)
    assert d_rem["mode"] == "reminder" and d_rem["reminder_id"] == 9

    m.set_media({"playing": True, "title": "Track", "artist": "Artist", "source_app": "Spotify"})
    d_med = m.compute_display(now=100.0)
    assert d_med["mode"] == "media" and d_med["show_media_controls"] is True

    m.set_core_state("thinking", "Анализирую файл")
    assert m.compute_display(now=100.0)["mode"] == "working"

    m.set_voice_partial("открой браузер")
    m.set_core_state("listening")
    assert m.compute_display(now=100.0)["mode"] == "voice"

    m.push_alert("Напоминание", "Выпить витамины", ttl_sec=10.0, now=100.0)
    assert m.compute_display(now=102.0)["mode"] == "alert"
    # После истечения TTL алерт исчезает сам
    assert m.compute_display(now=115.0)["mode"] == "voice"

    m.set_core_state("idle")
    d_wait = m.compute_display(now=115.0)
    assert d_wait["mode"] == "media"
    m.set_core_state("waiting_confirm", "Удалить файл?")
    assert m.compute_display(now=115.0)["mode"] == "alert"


def test_core_bus_home_action_end_to_end(tmp_path, monkeypatch):
    assert "home.action" in _KNOWN_TYPES
    assert cfgmod.DEFAULTS["ui"]["island_enabled"] is True
    assert cfgmod.DEFAULTS["ui"]["home_weather_auto"] is False

    from noah.core import NoahCore
    core = NoahCore.__new__(NoahCore)
    core._config = json.loads(json.dumps(cfgmod.DEFAULTS))
    core._profile = "default"
    core._home_widgets_dir = tmp_path / "widgets"
    core._reminders = ReminderStore(str(tmp_path / "reminders.db"))
    core._memory = None
    core._tools_schema = []
    core._personal = None
    core._fileindex = None
    core._screenwatcher = None
    core._profile_user_name = lambda: ""
    core._profiles_known = lambda: ["default"]

    rid = core._reminders.add("Закрыть тест", time.time() + 600)
    bus = _FakeBus()

    monkeypatch.setattr(hw, "scan_cleanup_summary", lambda **_kw: {"ok": True, "summary": "Чисто", "reclaimable_bytes": 0})
    monkeypatch.setattr(mc, "get_media_status", lambda **_kw: {"ok": True, "playing": False, "status_text": "Тишина"})

    _process_bus_message(core, bus, {"type": "home.action", "action": "task_add", "title": "Проверить Блок 1"})
    assert bus.sent[-1]["type"] == "home.widgets"
    assert bus.sent[-1]["tasks_summary"] == "0 из 1"
    task_id = bus.sent[-1]["tasks"][0]["id"]

    _process_bus_message(core, bus, {"type": "home.action", "action": "task_toggle", "id": task_id})
    assert bus.sent[-1]["tasks_summary"] == "1 из 1"

    _process_bus_message(core, bus, {"type": "home.action", "action": "snapshot"})
    snap = bus.sent[-1]
    assert snap["type"] == "home.widgets" and snap["ok"] is True
    assert "system" in snap and "media" in snap and "weather" in snap

    bus.sent.clear()
    _process_bus_message(core, bus, {"type": "home.action", "action": "reminder_done", "id": rid})
    types_sent = [m["type"] for m in bus.sent]
    assert "home.widgets" in types_sent
    assert "reminders.list" in types_sent
    assert "stats" in types_sent
    assert core._reminders.pending(limit=10) == []


def test_panel_preserves_home_tiles_and_crlf():
    raw = Path("noah/ui/panel.py").read_bytes()
    assert raw.replace(b"\r\n", b"").count(b"\n") == 0
    from tests.panel_source import panel_implementation_source
    txt = panel_implementation_source()
    for expected_key in (
        '"dialogs"', '"messages"', '"reminders"', '"actions"',
        '"memory"', '"system"', '"vision"', '"knowledge"',
        '"recent_dialogs"', '"recent_reminders"', '"recent_actions"', '"roadmap"',
    ):
        assert expected_key in txt
    assert "self.cb_island" in txt
    assert "self._home_widgets_grid" in txt

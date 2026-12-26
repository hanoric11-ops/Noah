"""Тесты Блока 8: Островок Ноя Pro (Shelf, Pomodoro, HUD, Fullscreen), микшер приложений и яркость."""
from __future__ import annotations

from pathlib import Path
import pytest


def test_island_model_shelf_pomodoro_hud_and_fullscreen():
    from noah.ui.island import IslandModel

    m = IslandModel()
    # Idle
    d = m.compute_display(now=100.0)
    assert d["mode"] == "idle"
    assert d["visible"] is True

    # Shelf
    m.add_shelf_files([{"name": "report.pdf", "size": 1024, "path": "/tmp/report.pdf"}])
    d = m.compute_display(now=100.0)
    assert d["mode"] == "shelf"
    assert d["shelf_count"] == 1
    assert "report.pdf" in d["subtitle"]

    # Pomodoro beats Shelf & Media
    m.set_media({"playing": True, "title": "Track", "artist": "Artist"})
    p = m.start_pomodoro(minutes=25, label="Код", now=100.0)
    assert p["active"] is True
    d = m.compute_display(now=250.0)
    assert d["mode"] == "pomodoro"
    assert "Код" in d["title"]
    assert 0.05 <= d["pomodoro_progress"] <= 0.15
    assert d["show_media_controls"] is True

    # Pause & Resume
    m.pause_pomodoro(now=250.0)
    d_paused = m.compute_display(now=400.0)
    assert "(пауза)" in d_paused["title"]
    m.resume_pomodoro(now=400.0)
    snap_resumed = m.pomodoro_snapshot(now=400.0)
    assert snap_resumed["paused"] is False

    # Pomodoro completes and fires alert
    d_done = m.compute_display(now=2000.0)
    assert d_done["mode"] == "alert"
    assert "Фокус" in d_done["title"]
    m.clear_alert()

    # Short HUD pulse beats media/pomodoro
    m.push_hud("🔊", "Громкость 65%", "Колесо мыши", ttl_sec=2.0, now=2005.0)
    d_hud = m.compute_display(now=2006.0)
    assert d_hud["mode"] == "hud"
    assert "65%" in d_hud["title"]
    d_after_hud = m.compute_display(now=2008.0)
    assert d_after_hud["mode"] == "media"

    # Fullscreen auto-hide suppresses normal modes, keeps urgent alerts visible
    m.set_fullscreen_active(True)
    d_fs = m.compute_display(now=2008.0)
    assert d_fs["visible"] is False

    m.push_alert("Внимание", "Срочно", ttl_sec=5.0, now=2008.0)
    d_fs_alert = m.compute_display(now=2009.0)
    assert d_fs_alert["mode"] == "alert"
    assert d_fs_alert["visible"] is True

    m.clear_alert()
    m.set_core_state("waiting_confirm", "Запуск команды")
    d_fs_confirm = m.compute_display(now=2009.0)
    assert d_fs_confirm["visible"] is True

    # Clear shelf
    assert m.remove_shelf_item("report.pdf") is True
    assert m.remove_shelf_item("missing.txt") is False


def test_parse_pactl_and_app_mixer(monkeypatch):
    from noah import media_control as mc

    sample_pactl = """
Sink Input #42
    Mute: no
    Volume: front-left: 42598 /  65% / -11.23 dB
    Properties:
        application.name = "Mozilla Firefox"
        application.process.id = "1234"
Sink Input #99
    Mute: yes
    Volume: front-left: 19660 /  30% / -31.38 dB
    Properties:
        application.name = "Telegram Desktop"
        application.process.id = "5678"
"""
    parsed = mc._parse_pactl_sink_inputs(sample_pactl)
    assert len(parsed) == 2
    assert parsed[0] == {"id": 42, "name": "Mozilla Firefox", "pid": 1234, "volume_pct": 65, "muted": False}
    assert parsed[1] == {"id": 99, "name": "Telegram Desktop", "pid": 5678, "volume_pct": 30, "muted": True}

    monkeypatch.setattr(mc.sys, "platform", "linux")
    monkeypatch.setattr(mc.shutil, "which", lambda cmd: f"/usr/bin/{cmd}" if cmd == "pactl" else None)

    calls = []

    class _Res:
        def __init__(self, stdout="", returncode=0):
            self.stdout = stdout
            self.returncode = returncode

    def _fake_run(cmd, **kw):
        calls.append(cmd)
        if cmd[:3] == ["/usr/bin/pactl", "list", "sink-inputs"]:
            return _Res(sample_pactl, 0)
        return _Res("", 0)

    monkeypatch.setattr(mc.subprocess, "run", _fake_run)
    sessions = mc.list_app_audio_sessions()
    assert len(sessions) == 2
    res = mc.set_app_volume("firefox", level_pct=45, muted=False)
    assert res["ok"] is True
    assert res["matched"] == ["Mozilla Firefox"]
    assert ["/usr/bin/pactl", "set-sink-input-volume", "42", "45%"] in calls
    assert ["/usr/bin/pactl", "set-sink-input-mute", "42", "0"] in calls

    miss = mc.set_app_volume("nonexistent", level_pct=50)
    assert miss["ok"] is False


def test_registry_actions_app_mixer_and_brightness(monkeypatch):
    from noah.actions import REGISTRY
    from noah import media_control as mc

    assert "app_volume_mixer" in REGISTRY
    assert "set_brightness" in REGISTRY

    monkeypatch.setattr(
        mc,
        "list_app_audio_sessions",
        lambda: [{"id": 1, "name": "Spotify", "volume_pct": 70, "muted": False}],
    )
    monkeypatch.setattr(
        mc,
        "set_app_volume",
        lambda app, level_pct=None, muted=None: {"ok": True, "matched": [app], "level": level_pct, "muted": muted},
    )
    monkeypatch.setattr(mc, "set_brightness", lambda level: {"ok": True, "level": level, "message": f"Яркость {level}%."})
    monkeypatch.setattr(mc, "adjust_brightness", lambda delta: {"ok": True, "level": 60, "delta": delta, "message": "Яркость 60%."})

    out_list = REGISTRY["app_volume_mixer"].func(action="list")
    assert "Spotify" in out_list and "70%" in out_list

    out_mute = REGISTRY["app_volume_mixer"].func(action="mute", app_name="Spotify")
    assert "Spotify" in out_mute and "выключен" in out_mute

    assert "80%" in REGISTRY["set_brightness"].func(level=80)
    assert "60%" in REGISTRY["set_brightness"].func(delta=-10)


def test_stage_file_to_share_safety_and_roundtrip(tmp_path, monkeypatch):
    from noah import remote

    share_dir = tmp_path / "share"
    share_dir.mkdir(parents=True)
    monkeypatch.setattr(remote, "_share_dir", lambda: share_dir)

    good = tmp_path / "notes.txt"
    good.write_text("hello pairdrop", encoding="utf-8")
    res = remote.stage_file_to_share(good)
    assert res["ok"] is True
    assert (share_dir / "notes.txt").is_file()
    assert len(remote.list_shared_files()) == 1

    bad_exe = tmp_path / "evil.exe"
    bad_exe.write_bytes(b"MZ")
    assert remote.stage_file_to_share(bad_exe)["ok"] is False

    bad_tok = tmp_path / "noah.token"
    bad_tok.write_text("secret", encoding="utf-8")
    assert remote.stage_file_to_share(bad_tok)["ok"] is False

    bad_db = tmp_path / "memory.db"
    bad_db.write_bytes(b"sqlite")
    assert remote.stage_file_to_share(bad_db)["ok"] is False

    rm = remote.remove_shared_file("notes.txt")
    assert rm["ok"] is True
    assert remote.list_shared_files() == []


def test_core_home_action_shelf_and_mixer(tmp_path, monkeypatch):
    from noah.core import NoahCore
    from noah import media_control as mc
    from noah import remote

    share_dir = tmp_path / "share"
    share_dir.mkdir(parents=True)
    monkeypatch.setattr(remote, "_share_dir", lambda: share_dir)

    src = tmp_path / "demo.md"
    src.write_text("# Demo", encoding="utf-8")

    fake_core = object.__new__(NoahCore)
    fake_core._profile = "default"
    fake_core._config = {}
    fake_core._reminders = None
    fake_core._home_widgets_dir = tmp_path / "hw"

    r_add = NoahCore._home_action(fake_core, {"action": "shelf_add", "paths": [str(src)]})
    assert r_add["ok"] is True
    assert len(r_add["shelf"]) == 1

    r_list = NoahCore._home_action(fake_core, {"action": "shelf_list"})
    assert len(r_list["shelf"]) == 1

    r_clr = NoahCore._home_action(fake_core, {"action": "shelf_clear"})
    assert r_clr["ok"] is True
    assert r_clr["shelf"] == []

    monkeypatch.setattr(mc, "adjust_volume", lambda d: {"ok": True, "level": 55, "delta": d})
    monkeypatch.setattr(mc, "adjust_brightness", lambda d: {"ok": True, "level": 70, "delta": d})
    assert NoahCore._home_action(fake_core, {"action": "volume_step", "delta": 5})["level"] == 55
    assert NoahCore._home_action(fake_core, {"action": "brightness_step", "delta": -5})["level"] == 70


def test_adjust_volume_is_a_relative_five_point_step(monkeypatch):
    from noah import media_control as mc
    from noah.actions import system as system_actions

    state = {"level": 63}
    writes = []

    def _read_volume():
        return {"ok": True, "level": state["level"], "backend": "test"}

    def _write_volume(level):
        writes.append(level)
        state["level"] = level
        return f"Громкость установлена на {level}%."

    monkeypatch.setattr(mc, "get_volume_level", _read_volume)
    monkeypatch.setattr(system_actions, "set_volume", _write_volume)

    up = mc.adjust_volume(5)
    down = mc.adjust_volume(-5)

    assert up["ok"] is True and up["level"] == 68 and up["delta"] == 5
    assert down["ok"] is True and down["level"] == 63 and down["delta"] == -5
    assert writes == [68, 63]


@pytest.mark.parametrize(("current", "delta", "expected"), [(98, 5, 100), (3, -5, 0)])
def test_adjust_volume_clamps_at_system_limits(monkeypatch, current, delta, expected):
    from noah import media_control as mc
    from noah.actions import system as system_actions

    writes = []
    monkeypatch.setattr(mc, "get_volume_level", lambda: {"ok": True, "level": current})
    monkeypatch.setattr(system_actions, "set_volume", lambda level: writes.append(level) or "OK")

    result = mc.adjust_volume(delta)

    assert result["ok"] is True
    assert result["level"] == expected
    assert writes == [expected]


def test_windows_volume_endpoint_supports_current_pycaw_audio_device(monkeypatch):
    import sys
    import types

    from noah import media_control as mc
    from noah.actions import system as system_actions

    class _EndpointVolume:
        def __init__(self):
            self.scalar = 0.63
            self.muted = False
            self.writes = []

        def GetMasterVolumeLevelScalar(self):
            return self.scalar

        def GetMute(self):
            return self.muted

        def SetMasterVolumeLevelScalar(self, value, _context):
            self.scalar = value
            self.writes.append(value)

        def SetMute(self, muted, _context):
            self.muted = bool(muted)

    endpoint = _EndpointVolume()
    audio_utils = types.ModuleType("pycaw.pycaw")
    audio_utils.AudioUtilities = types.SimpleNamespace(
        GetSpeakers=lambda: types.SimpleNamespace(EndpointVolume=endpoint),
    )
    audio_utils.IAudioEndpointVolume = type("IAudioEndpointVolume", (), {"_iid_": object()})
    pycaw_pkg = types.ModuleType("pycaw")
    pycaw_pkg.__path__ = []
    comtypes = types.ModuleType("comtypes")
    comtypes.CLSCTX_ALL = 0

    monkeypatch.setitem(sys.modules, "pycaw", pycaw_pkg)
    monkeypatch.setitem(sys.modules, "pycaw.pycaw", audio_utils)
    monkeypatch.setitem(sys.modules, "comtypes", comtypes)
    monkeypatch.setattr(mc, "sys", types.SimpleNamespace(platform="win32"))
    monkeypatch.setattr(system_actions, "_is_windows", lambda: True)

    before = mc.get_volume_level()
    result = system_actions.set_volume(68)

    assert before == {"ok": True, "level": 63, "muted": False, "backend": "windows:pycaw"}
    assert "установлена на 68%" in result
    assert endpoint.writes == [0.68]


def test_hardware_volume_step_probe_restores_the_starting_level():
    from scripts.verify_hardware import verify_volume_step_roundtrip

    state = {"level": 63, "muted": False}
    writes = []

    def get_level():
        return {"ok": True, **state}

    def adjust_step(delta):
        state["level"] = max(0, min(100, state["level"] + delta))
        return {"ok": True, "level": state["level"], "delta": delta}

    def set_level(level):
        writes.append(level)
        state["level"] = level
        return f"Громкость установлена на {level}%."

    result = verify_volume_step_roundtrip(get_level, adjust_step, set_level)

    assert result["ok"] is True
    assert result["start"] == 63 and result["delta"] == 5
    assert result["observed"] == 68 and result["restored_level"] == 63
    assert writes == [63]
    assert state["level"] == 63


def test_hardware_volume_step_probe_never_unmutes_or_leaves_a_partial_change():
    from scripts.verify_hardware import verify_volume_step_roundtrip

    state = {"level": 42, "muted": True}
    writes = []
    skipped = verify_volume_step_roundtrip(
        lambda: {"ok": True, **state},
        lambda _delta: pytest.fail("must not adjust while muted"),
        lambda level: writes.append(level) or f"Громкость установлена на {level}%.",
    )
    assert skipped["ok"] is True and skipped["skipped"] is True
    assert writes == [] and state == {"level": 42, "muted": True}

    state["muted"] = False

    def partial_failure(delta):
        state["level"] += delta  # model a write that changed the device then errored
        return {"ok": False, "error": "simulated endpoint failure"}

    failed = verify_volume_step_roundtrip(
        lambda: {"ok": True, **state},
        partial_failure,
        lambda level: writes.append(level) or state.update(level=level) or f"Громкость установлена на {level}%.",
    )
    assert failed["ok"] is False
    assert failed["restored"] is True and failed["restored_level"] == 42
    assert state["level"] == 42


def test_adjust_volume_does_not_jump_from_unknown_fallback_level(monkeypatch):
    from noah import media_control as mc
    from noah.actions import system as system_actions

    writes = []
    monkeypatch.setattr(
        mc,
        "get_volume_level",
        lambda: {"ok": False, "level": 50, "backend": "test", "error": "device unavailable"},
    )
    monkeypatch.setattr(system_actions, "set_volume", lambda level: writes.append(level) or "OK")

    result = mc.adjust_volume(5)

    assert result["ok"] is False
    assert result["level"] is None
    assert "device unavailable" in result["error"]
    assert writes == []


def test_island_widget_notification_wrappers_ast_and_qt(monkeypatch):
    import ast

    src = Path("noah/ui/island.py").read_text(encoding="utf-8")
    tree = ast.parse(src)
    methods = {n.name for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)}
    for req in (
        "push_notification",
        "show_notification",
        "dragEnterEvent",
        "dropEvent",
        "wheelEvent",
        "_poll_system_hud",
    ):
        assert req in methods, f"В noah/ui/island.py отсутствует метод {req}"

    try:
        from PySide6 import QtWidgets as qt_widgets
    except ImportError as exc:
        pytest.skip(f"PySide6 QtWidgets недоступен без системного libGL: {exc}")

    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    app = qt_widgets.QApplication.instance() or qt_widgets.QApplication([])
    assert app is not None

    from noah.ui.island import create_island_widget

    isl = create_island_widget()
    try:
        assert isl.acceptDrops() is True
        assert hasattr(isl, "push_notification")
        assert hasattr(isl, "show_notification")

        isl.push_notification("Коуч", "Проверка уведомления", ttl_sec=5.0)
        d = isl.model.compute_display()
        assert d["mode"] == "alert"
        assert "Коуч" in d["title"]

        # Send real Qt wheel events through QApplication.notify; this exercises
        # Qt's event dispatch without QTest's extra input/timer side effects.
        from PySide6.QtCore import QPoint, QPointF, Qt
        from PySide6.QtGui import QWheelEvent

        steps = []
        isl.volume_step_requested.connect(steps.append)
        for angle in (120, -120):
            pos = QPointF(20.0, 10.0)  # left side of the Island = volume
            event = QWheelEvent(
                pos,
                pos,
                QPoint(0, 0),
                QPoint(0, angle),
                Qt.MouseButton.NoButton,
                Qt.KeyboardModifier.NoModifier,
                Qt.ScrollPhase.NoScrollPhase,
                False,
            )
            qt_widgets.QApplication.sendEvent(isl, event)
            assert event.isAccepted()
        assert steps == [5, -5]
    finally:
        isl.close()


def test_mixer_real_subprocess_boundary_reports_partial_and_refreshes_state(tmp_path, monkeypatch):
    import json
    import sys

    import pytest
    from noah import media_control as mc
    from noah.core_home_media import handle_home_media

    if not sys.platform.startswith('linux'):
        pytest.skip('requires the Linux pactl subprocess backend')
    state = tmp_path / 'state.json'
    state.write_text(json.dumps({'volume': 30, 'writes': []}))
    pactl = tmp_path / 'pactl'
    pactl.write_text(f'#!{sys.executable}\n' + f'''import json, os, sys
from pathlib import Path
path = Path({str(state)!r})
data = json.loads(path.read_text())
args = sys.argv[1:]
if args == ['list', 'sink-inputs']:
    assert os.environ['LC_ALL'] == 'C'
    for i, name, volume in [(12, 'Player', data['volume']), (13, 'Player Helper', 40)]:
        print(f'Sink Input #{{i}}\\nMute: no\\nVolume: {{volume}}%\\napplication.name = "{{name}}"')
    sys.exit(0)
data['writes'].append(args)
if args == ['set-sink-input-volume', '12', '65%']:
    data['volume'] = 65
    path.write_text(json.dumps(data))
    sys.exit(0)
path.write_text(json.dumps(data))
sys.exit(1)
''')
    pactl.chmod(0o755)
    monkeypatch.setattr(mc.shutil, 'which', lambda name: str(pactl) if name == 'pactl' else None)
    assert not mc.set_app_volume('play', level_pct=65)['ok']
    assert not mc.set_app_volume('Player', muted='false')['ok']
    assert not mc.set_app_volume('Player')['ok']
    assert json.loads(state.read_text())['writes'] == []
    result = handle_home_media({'app_name': 'Player', 'level': 65, 'muted': True}, 'app_mixer_set',
                               get_media_status=None, send_media_command=None)
    assert not result['ok'] and result['applied'] == 1 and result['requested'] == 2
    assert result['sessions'][0]['volume_pct'] == 65 and not result['sessions'][0]['muted']
    assert result['sessions'][1]['volume_pct'] == 40
    assert json.loads(state.read_text())['writes'] == [
        ['set-sink-input-volume', '12', '65%'], ['set-sink-input-mute', '12', '1'],
    ]


def test_windows_mixer_only_changes_exact_application_and_reports_partial(monkeypatch):
    import sys
    from types import ModuleType, SimpleNamespace
    from noah import media_control as mc

    touched = []

    def session(name):
        def mute(*_):
            raise OSError('fixture device failure')

        volume = SimpleNamespace(SetMasterVolume=lambda level, _: touched.append((name, level)), SetMute=mute)
        return SimpleNamespace(Process=SimpleNamespace(name=lambda: name),
                               _ctl=SimpleNamespace(QueryInterface=lambda _: volume))

    package = ModuleType('pycaw')
    api = ModuleType('pycaw.pycaw')
    api.AudioUtilities = SimpleNamespace(GetAllSessions=lambda: [session('Player'), session('Player Helper')])
    api.ISimpleAudioVolume = object()
    monkeypatch.setitem(sys.modules, 'pycaw', package)
    monkeypatch.setitem(sys.modules, 'pycaw.pycaw', api)
    monkeypatch.setattr(mc.sys, 'platform', 'win32')
    result = mc.set_app_volume('Player', level_pct=65, muted=True)
    assert not result['ok'] and result['applied'] == 1 and result['requested'] == 2
    assert touched == [('Player', .65)]

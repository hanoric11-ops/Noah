"""Тесты шагов 5 и 7 v0.37: Qwen3-TTS (qwentts.cpp + синтезаторы) и игровой мост Airi."""
from __future__ import annotations

import json
import sys
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from noah.actions import REGISTRY, execute  # noqa: E402
from noah.paths import set_data_dir_override  # noqa: E402
from noah.voice_director import Qwen3TTSStudio  # noqa: E402


def _make_wav(path: Path, seconds: float = 2.0, sr: int = 16000) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(b"\x00\x00" * int(sr * seconds))


def test_qwen3_synthesizers_grid_and_qwentts_cpp_bridge(tmp_path, monkeypatch):
    set_data_dir_override(str(tmp_path))
    assert REGISTRY["voice_studio"].risk_for({"action": "synthesizers"}) == "safe"

    grid = json.loads(execute("voice_studio", {"action": "synthesizers"}))
    ids = {x["id"] for x in grid}
    assert ids == {"blue_v3", "qwen3_tts"}
    assert next(x for x in grid if x["id"] == "blue_v3")["ready"] is True

    # Подкладываем фейковый qwentts-cli + gguf + WAV клона и проверяем вызов subprocess
    bin_p = tmp_path / "bin" / "qwentts-cli"
    bin_p.parent.mkdir(parents=True, exist_ok=True)
    bin_p.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    mod_p = tmp_path / "models" / "qwen3-tts-0.6b.gguf"
    mod_p.parent.mkdir(parents=True, exist_ok=True)
    mod_p.write_bytes(b"GGUF")
    ref_p = tmp_path / "ref.wav"
    _make_wav(ref_p, seconds=2.0)

    studio = Qwen3TTSStudio(data_dir=tmp_path)
    ok, _msg = studio.register_profile("myvoice", str(ref_p), "Привет это образец голоса")
    assert ok is True

    st = studio.status()
    assert st["cpp_ready"] is True
    assert next(x for x in studio.list_synthesizers() if x["id"] == "qwen3_tts")["ready"] is True

    calls = []
    out_wav = tmp_path / "out_qwen3.wav"

    import subprocess

    class _FakeProc:
        returncode = 0

    def _fake_run(argv, **_kw):
        calls.append(argv)
        _make_wav(out_wav, seconds=1.0)
        return _FakeProc()

    monkeypatch.setattr(subprocess, "run", _fake_run)
    res = studio.synthesize_or_fallback("[joy] Тест клона!", profile_name="myvoice", out_path=out_wav)
    assert res["ok"] is True and res["engine"] == "qwentts.cpp"
    assert calls and str(mod_p) in calls[0] and "--ref-audio" in calls[0]


def test_game_bridge_actions_security_and_core_bus(tmp_path, monkeypatch):
    set_data_dir_override(str(tmp_path))
    for n in ("game_status", "game_connect", "game_command", "game_disconnect"):
        assert n in REGISTRY
    assert REGISTRY["game_status"].risk_for({}) == "safe"
    assert REGISTRY["game_disconnect"].risk_for({}) == "safe"
    assert REGISTRY["game_connect"].risk_for({}) == "confirm"
    assert REGISTRY["game_command"].risk_for({}) == "confirm"

    # Внешний неразрешённый хост отклонён надзирателем
    bad_host = execute("game_connect", {"game": "minecraft", "host": "evil.example.org", "port": 25575})
    assert "запретил" in bad_host

    # Локальный хост разрешён
    ok_conn = execute("game_connect", {"game": "minecraft", "host": "127.0.0.1", "port": 25575})
    assert "подключён" in ok_conn

    # Произвольная небезопасная команда отклонена
    bad_cmd = execute("game_command", {"command": "rm -rf /"})
    assert "не разрешена" in bad_cmd

    # DLP блокирует утечку секрета/карты в игровой чат
    dlp_cmd = execute("game_command", {"command": "say", "args": {"text": "моя карта 4276 3800 1234 5678"}})
    assert "DLP" in dlp_cmd or "отклонена" in dlp_cmd

    # Разрешённая команда ставится в очередь
    ok_cmd = execute("game_command", {"command": "gather", "args": {"block": "oak_log", "count": 4}})
    assert "в очередь" in ok_cmd

    # Проверка шины в NoahCore (owner-gate + state telemetry)
    tests_dir = str(Path(__file__).resolve().parent)
    if tests_dir not in sys.path:
        sys.path.insert(0, tests_dir)
    from test_ui_and_core_fixes import _make_core
    from noah.core import _process_bus_message

    core, bus, _cfg = _make_core(tmp_path, monkeypatch)
    _process_bus_message(core, bus, {
        "type": "game.command", "command": "look",
        "origin": "panel", "channel": "telegram", "sender_id": "stranger-2",
    })
    res_denied = [m for m in bus.sent if m.get("type") == "game.result"][-1]
    assert res_denied["ok"] is False

    bus.sent.clear()
    _process_bus_message(core, bus, {
        "type": "game.state", "world": "overworld", "health": 18, "pos": [10, 64, -5], "origin": "panel",
    })
    st_msg = [m for m in bus.sent if m.get("type") == "game.status"][-1]
    assert st_msg["state"]["player"]["world"] == "overworld"
    assert st_msg["state"]["player"]["health"] == 18

    assert "отключён" in execute("game_disconnect", {})

"""Регрессионные тесты для 12 ключевых фиксов v0.37.2."""
from __future__ import annotations

import json
from pathlib import Path


def test_file_index_unlimited_default_and_all_roots(tmp_path, monkeypatch):
    from noah import config as cfgmod
    from noah import fileindex as fi
    from noah import paths as paths_mod

    monkeypatch.setenv("NOAH_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(paths_mod, "_app_data_cache", None)
    monkeypatch.setattr(paths_mod, "_app_data_done", False)
    monkeypatch.setattr(cfgmod, "CONFIG_PATH", tmp_path / "config.json")

    assert cfgmod.DEFAULTS["files"]["index_max_files"] == 0
    assert cfgmod.DEFAULTS["files"]["index_depth"] >= 16
    assert fi.DEFAULT_MAX_FILES == 0
    assert fi.DEFAULT_DEPTH >= 16

    # Старый конфиг с потолком 40000 мигрирует в безлимит (0)
    (tmp_path / "config.json").write_text(
        json.dumps({"files": {"index_max_files": 40000, "index_depth": 5}}),
        encoding="utf-8",
    )
    migrated = cfgmod.load()
    assert migrated["files"]["index_max_files"] == 0
    assert migrated["files"]["index_depth"] >= 16

    # В безлимитном режиме 25 файлов индексируются без обрыва
    scan_dir = tmp_path / "scan_root"
    scan_dir.mkdir()
    for i in range(25):
        (scan_dir / f"doc_{i:02d}.txt").write_text(f"data {i}", encoding="utf-8")
    idx = fi.FileIndex(
        tmp_path / "files.db",
        cfg={"index_roots": [str(scan_dir)], "index_max_files": 0, "index_depth": 8},
    )
    idx.rescan(rebuild=True)
    assert idx.status()["files"] >= 25


def test_g2p_ru_stress_and_bluetts_native_defaults():
    from noah import _blue_shim as bs
    from noah.g2p_ru import RuG2P
    from noah.voice_engine import BlueMouth

    g2p = RuG2P()
    # Ударения в критичных глаголах/словах
    ipa_napomnyu, _ = g2p("напомню")
    assert "ˈo" in ipa_napomnyu
    ipa_skazhu, _ = g2p("скажу")
    assert "ˈu" in ipa_skazhu
    ipa_sdelayu, _ = g2p("сделаю")
    assert "ˈe" in ipa_sdelayu
    ipa_polz, _ = g2p("пользователь")
    assert "ˈo" in ipa_polz

    # Крупный лимит чанка не режет короткий абзац и сохраняет плавность
    long_line = "Привет, сегодня отличный день, и все напоминания сработают вовремя."
    chunks = bs._chunk_text(long_line, max_len=360)
    assert len(chunks) == 1

    # Запятые внутри длинного предложения не вызывают искусственных пауз 200 мс
    segs = BlueMouth._split_prosody_segments("Сегодня ясно, ветер тихий, температура плюс десять.", base_silence=0.12)
    assert len(segs) == 1


def test_stop_command_barge_in_and_voice_service():
    from noah.core import VoiceService, _is_stop_command
    from noah.wake import is_barge_in_stop

    assert _is_stop_command("стоп")
    assert _is_stop_command("Ной, замолчи!")
    assert _is_stop_command("Хватит говорить.")
    assert not _is_stop_command("стоп-кадр сделай")
    assert not _is_stop_command("останови музыку и открой файл")

    assert is_barge_in_stop("стоп")
    assert is_barge_in_stop("ной хватит")
    assert not is_barge_in_stop("какая погода")

    bus_msgs: list[dict] = []
    dispatched: list[dict] = []
    vs = VoiceService(
        {"voice": {"engine": "auto", "wake_word": "ной"}},
        bus_msgs.append,
        local_dispatch=dispatched.append,
    )
    vs._on_barge_in("стоп")
    assert any(m.get("type") == "voice.stop" for m in bus_msgs)
    assert any(m.get("type") == "chat.cancel" for m in dispatched)

    bus_msgs.clear()
    dispatched.clear()
    vs._on_command("хватит")
    assert any(m.get("type") == "voice.stop" for m in bus_msgs)
    assert not any(m.get("type") == "chat.user" for m in dispatched)


def test_tool_selection_and_confirm_memory_and_no_game_hijack(tmp_path, monkeypatch):
    from noah import config as cfgmod
    from noah import core as core_mod
    from noah import paths as paths_mod

    monkeypatch.setenv("NOAH_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(paths_mod, "_app_data_cache", None)
    monkeypatch.setattr(paths_mod, "_app_data_done", False)
    monkeypatch.setattr(cfgmod, "CONFIG_PATH", tmp_path / "config.json")

    all_tools = [
        {"type": "function", "function": {"name": "get_weather"}},
        {"type": "function", "function": {"name": "run_cmd"}},
        {"type": "function", "function": {"name": "game_connect"}},
        {"type": "function", "function": {"name": "game_command"}},
        {"type": "function", "function": {"name": "find_files"}},
        {"type": "function", "function": {"name": "set_reminder"}},
    ]
    normal = core_mod.NoahCore._select_tools_for_query(all_tools, "Какая завтра погода?")
    normal_names = {t["function"]["name"] for t in normal}
    assert "get_weather" in normal_names
    assert "game_connect" not in normal_names
    assert "game_command" not in normal_names

    gaming = core_mod.NoahCore._select_tools_for_query(all_tools, "подключись к игре майнкрафт")
    gaming_names = {t["function"]["name"] for t in gaming}
    assert "game_connect" in gaming_names

    # remember=True сохраняет override в config.json
    (tmp_path / "config.json").write_text("{}", encoding="utf-8")
    core_mod._save_action_override_to_config("run_cmd", approved=True)
    saved = cfgmod.load()
    assert saved["actions"]["overrides"]["run_cmd"] == "safe"
    core_mod._save_action_override_to_config("run_cmd", approved=False)
    saved2 = cfgmod.load()
    assert saved2["actions"]["overrides"]["run_cmd"] == "deny"


def test_language_guard_cjk_cleanup_and_weather_city(tmp_path, monkeypatch):
    from noah import config as cfgmod
    from noah import core as core_mod
    from noah import paths as paths_mod
    from noah.actions import web as web_mod
    from noah.mind import evolution as evo_mod

    assert core_mod._needs_russian_retry("你好世界! 这是中文回答。", "расскажи о погоде")
    assert not core_mod._needs_russian_retry("Привет! Сегодня в Москве +10°C.", "какая погода?")

    assert evo_mod._has_bad_lang("分析: система стабильна")
    assert not evo_mod._has_bad_lang("Система стабильна, ошибок не найдено.")

    # Погода без указания города берёт город из активного профиля
    monkeypatch.setenv("NOAH_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(paths_mod, "_app_data_cache", None)
    monkeypatch.setattr(paths_mod, "_app_data_done", False)
    monkeypatch.setattr(cfgmod, "CONFIG_PATH", tmp_path / "config.json")
    (tmp_path / "config.json").write_text(
        json.dumps({"profiles": {"active": "default", "data": {"default": {"user_city": "Казань"}}}}),
        encoding="utf-8",
    )
    geocoded: list[str] = []
    monkeypatch.setattr(web_mod, "_geocode", lambda c: (geocoded.append(c), {"name": c, "latitude": 55.8, "longitude": 49.1})[1])
    monkeypatch.setattr(web_mod, "_open_meteo_now", lambda *a: {"desc": "ясно", "temp": 5, "feels": 2, "hum": 60, "wind": "3 км/ч", "time": "12:00", "src": "Open-Meteo"})
    res = web_mod.get_weather("")
    assert geocoded == ["Казань"]
    assert "Казань" in res


def test_swarm_unlimited_and_attachments_and_panel_markers(tmp_path):
    from noah import agents as ag_mod
    from noah import core as core_mod

    b = ag_mod.AgentBudget()
    assert b.max_steps == 0
    assert b.max_wall_s == 0.0
    # Planner.decompose не режет 12 шагов от LLM до 6 или 8 при безлимите
    payload = json.dumps([{"step_id": f"s{i}", "role": "researcher", "goal": f"Задача {i}"} for i in range(1, 13)])

    class _FakeRouter:
        def chat(self, *a, **kw):
            return payload, [], "test"

    decomposed = ag_mod.Planner(router=_FakeRouter()).decompose("Большая цель из 12 шагов")
    assert len(decomposed) == 12
    pool = ag_mod.AgentPool(max_history=0)
    assert pool._max_history == 0

    # Текстовые вложения извлекаются в контекст
    sample = tmp_path / "notes.txt"
    sample.write_text("Секретный список дел на неделю.", encoding="utf-8")
    dummy_core = core_mod.NoahCore.__new__(core_mod.NoahCore)
    ctx, labels = dummy_core._extract_attachments_context([{"path": str(sample), "name": "notes.txt"}])
    assert "notes.txt" in labels
    assert "Секретный список дел" in ctx

    # Проверка панельных маркеров и отсутствия Voicebox
    panel_src = Path("noah/ui/panel.py").read_bytes()
    assert panel_src.count(b"\n") == panel_src.count(b"\r\n")
    from tests.panel_source import panel_implementation_source
    ptxt = panel_implementation_source()
    assert "Whisper в Voicebox" not in ptxt
    assert "голосом Voicebox" not in ptxt
    assert "Chatterbox —" not in ptxt
    assert "Запомнить мой выбор" in ptxt
    assert "_attach_files_clicked" in ptxt
    assert '"voice.stop"' in ptxt
    assert "_sync_local_base_url" in ptxt

    # Проверка отсутствия живого «хозяин» в текстах core/voice/panel
    for rel in ("noah/core.py", "noah/voice.py", "noah/prompts.py", "noah/tasks.py"):
        src = Path(rel).read_text(encoding="utf-8")
        # В репликах пользователю нет обращения «хозяин»
        assert "На связи, хозяин" not in src
        assert "слушаю, хозяин" not in src.lower()

    # Проверка APK naming в workflow
    apk_wf = Path(".github/workflows/build_apk.yml").read_text(encoding="utf-8")
    assert "NoahMobile.apk" in apk_wf


def test_game_saves_same_timestamp_collision_and_llamacpp_tools_fallback(tmp_path, monkeypatch):
    import datetime as _dt
    from noah.actions import game_saves as gs
    from noah.brains import llamacpp as lc_mod
    from noah import backup as bak_mod, paths as paths_mod

    # 1. Имитируем замороженные часы (как в тике системного таймера Windows)
    monkeypatch.setenv("NOAH_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(paths_mod, "_app_data_cache", None)
    monkeypatch.setattr(paths_mod, "_app_data_done", False)
    monkeypatch.setattr(bak_mod, "resolve_backup_root", lambda: tmp_path / "backups")

    class _FrozenDT(_dt.datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 12, 5, 20, 0, 0, 123456)

    monkeypatch.setattr(gs._dt, "datetime", _FrozenDT)

    save_dir = tmp_path / "saves"
    save_dir.mkdir(parents=True)
    sf = save_dir / "slot1.sav"
    sf.write_bytes(b"V1")
    r1 = gs.create_game_backup("TestGame", path=str(save_dir), keep=2)
    sf.write_bytes(b"V2")
    r2 = gs.create_game_backup("TestGame", path=str(save_dir), keep=2)
    sf.write_bytes(b"V3")
    r3 = gs.create_game_backup("TestGame", path=str(save_dir), keep=2)
    assert r1["ok"] and r2["ok"] and r3["ok"]
    assert len({r1["archive"], r2["archive"], r3["archive"]}) == 3

    zips = sorted(gs.game_saves_backups_dir("testgame").glob("save_*.zip"))
    assert len(zips) == 2
    rest = gs.restore_game_backup("TestGame", archive=zips[0].name, path=str(save_dir))
    assert rest["ok"] and sf.read_bytes() == b"V2"

    # 2. LlamaCppProvider.chat при HTTP 400 с tools повторяет без tools
    calls = []

    class _FakeResp:
        def __init__(self, code, data=None, text=""):
            self.status_code = code
            self._data = data or {}
            self.text = text

        def json(self):
            return self._data

    def _fake_post(url, headers=None, json=None, timeout=None, **kw):
        calls.append(dict(json or {}))
        if (json or {}).get("tools"):
            return _FakeResp(400, text="exceed_context_size_error")
        return _FakeResp(200, data={"choices": [{"message": {"content": "Принято"}}]})

    monkeypatch.setattr(lc_mod.requests, "post", _fake_post)
    prov = lc_mod.LlamaCppProvider(base_url="http://127.0.0.1:8080/v1", model="test.gguf")
    out_txt, out_tcs = prov.chat(
        [{"role": "user", "content": "привет"}],
        tools=[{"type": "function", "function": {"name": "a", "parameters": {}}}],
    )
    assert len(calls) == 2
    assert "tools" in calls[0] and "tools" not in calls[1]
    assert out_txt == "Принято" and out_tcs == []

    # 3. NoahCore.__init__ сразу инициализирует Router из config.json (без пустого Ollama)
    from noah import core as core_mod
    from noah import config as cfg_mod
    monkeypatch.setattr(cfg_mod, "CONFIG_PATH", tmp_path / "config.json")
    (tmp_path / "config.json").write_text(
        json.dumps({
            "brains": {
                "route_mode": "local_only",
                "local": {
                    "enabled": True,
                    "provider": "llamacpp",
                    "base_url": "http://127.0.0.1:9999/v1",
                    "model": "test-custom.gguf",
                },
            }
        }),
        encoding="utf-8",
    )
    c = core_mod.NoahCore(port=0)
    try:
        assert isinstance(c._router.local, lc_mod.LlamaCppProvider)
        assert c._router.local.model == "test-custom.gguf"
        assert c._router.route_mode == "local_only"
    finally:
        c.stop()

    # 4. SSE-стриминг llama.cpp в UTF-8 байтах не искажает кириллицу как Latin-1
    class _StreamResp:
        status_code = 200
        encoding = None

        def iter_lines(self, decode_unicode=False):
            chunk = b'data: {"choices":[{"delta":{"content":"\xd0\x9f\xd1\x80\xd0\xb8\xd0\xb2\xd0\xb5\xd1\x82, \xd0\xbc\xd0\xb8\xd1\x80!"}}]}\n'
            yield chunk.decode("latin-1") if decode_unicode else chunk
            yield "[DONE]" if decode_unicode else b"data: [DONE]"

        def close(self):
            pass

    monkeypatch.setattr(lc_mod.requests, "post", lambda *a, **kw: _StreamResp())
    deltas = []
    st_txt, st_tcs = prov.chat([{"role": "user", "content": "тест"}], tools=None, on_delta=deltas.append)
    assert st_txt == "Привет, мир!" and st_tcs == [] and deltas == ["Привет, мир!"]

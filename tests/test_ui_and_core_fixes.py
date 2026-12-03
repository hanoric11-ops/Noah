"""Регрессионные тесты исправлений панели, ядра, голоса, напоминаний, бэкапов и разума."""
from __future__ import annotations

import ast
import inspect
import json
import sys
import threading
import time
import zipfile
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


class _DummyBus:
    def __init__(self):
        self.sent: list[dict] = []

    def send(self, msg: dict) -> None:
        self.sent.append(msg)


def _make_core(tmp_path: Path, monkeypatch):
    from noah import config as cfgmod
    from noah import paths as pathsmod

    pathsmod.set_data_dir_override(tmp_path)
    monkeypatch.setenv("NOAH_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(cfgmod, "CONFIG_PATH", tmp_path / "config.json")
    cfg = cfgmod.load()
    cfgmod.save(cfg)

    from noah.core import NoahCore
    core = NoahCore(port=0)
    bus = _DummyBus()
    core._bus = bus
    return core, bus, cfgmod


def test_blue_shim_and_check_voice_fallback():
    from noah import _blue_shim as bs
    for attr in ("Style", "load_onnx", "load_cfgs", "UnicodeProcessor",
                 "load_voice_style", "TextToSpeech"):
        assert hasattr(bs, attr)

    import check_voice
    rep = check_voice.Reporter()
    check_voice.check_libraries(rep)
    assert any("onnxruntime" in m or "blue_onnx" in m or "Blue TTS" in m for m in rep.lines)


def test_voicediag_bat_prefers_pyside6():
    src = (ROOT / "Noah_VoiceDiag.bat").read_text(encoding="utf-8")
    pick_section = src[src.rindex(":pick_tk"):]
    assert "PySide6" in pick_section
    assert pick_section.index("PySide6") < pick_section.index("tkinter")


def test_reminders_russian_durations_and_core_polling(tmp_path, monkeypatch):
    from noah.reminders import parse_due, parse_reminder_input

    assert parse_due("5 секунд") is not None
    assert parse_due("через 5 мин") is not None
    assert parse_due("10 минут") is not None
    assert parse_due("2 часа") is not None
    assert parse_reminder_input("5 с лишним лет назад") == ("5 с лишним лет назад", None)
    txt, when = parse_reminder_input("напомни через 5 секунд проверить чайник")
    assert "чайник" in txt and when is not None

    core, bus, _ = _make_core(tmp_path, monkeypatch)
    t_plus = core._parse_when("+5s")
    assert t_plus is not None and 3.0 <= (t_plus - time.time()) <= 7.0

    # Добавляем просроченное напоминание и проверяем _poll_due_reminders
    rid = core._reminders.add("выпить воды", time.time() - 5)
    assert rid > 0
    core._poll_due_reminders(bus)
    types = [m.get("type") for m in bus.sent]
    assert "notify.show" in types
    assert "reminders.list" in types
    assert "notifications.list" in types
    assert "stats" in types
    # Повторный тик не должен дублировать сработавшее напоминание
    bus.sent.clear()
    core._poll_due_reminders(bus)
    assert bus.sent == []
    notifs = core._reminders.notifications(limit=10)
    assert any("выпить воды" in n.get("text", "") for n in notifs)


def test_backup_includes_user_data_and_skips_heavy_secrets(tmp_path):
    from noah.backup import create_backup

    (tmp_path / "config.json").write_text(json.dumps({
        "brains": {"cloud": {"api_key": "secret-123"}}
    }), encoding="utf-8")
    data = tmp_path / "data"
    (data / "mind").mkdir(parents=True)
    (data / "secrets").mkdir(parents=True)
    (data / "models").mkdir(parents=True)
    (data / "memory.db").write_bytes(b"sqlite-test-bytes")
    (data / "mind" / "memory.db").write_bytes(b"mind-db-bytes")
    (data / "memory.db-wal").write_bytes(b"wal-bytes")
    (data / "secrets" / "keys.json").write_text("do-not-backup", encoding="utf-8")
    (data / "models" / "big.onnx").write_bytes(b"weights")

    arc = create_backup(tmp_path, tag="test", version="0.37.1")
    with zipfile.ZipFile(arc) as zf:
        names = set(zf.namelist())
        assert "config.json" in names
        assert "data/memory.db" in names
        assert "data/mind/memory.db" in names
        assert "data/memory.db-wal" not in names
        assert "data/secrets/keys.json" not in names
        assert "data/models/big.onnx" not in names
        saved_cfg = json.loads(zf.read("config.json").decode("utf-8"))
        assert saved_cfg["brains"]["cloud"]["api_key"] == ""


def test_fileindex_rescan_synchronous_and_rebuild_alias(tmp_path):
    from noah.fileindex import FileIndex

    docs = tmp_path / "scan_root"
    docs.mkdir()
    (docs / "отчёт_проект.txt").write_text("тест", encoding="utf-8")

    idx = FileIndex(tmp_path / "fileindex.db",
                    cfg={"index_enabled": True, "index_roots": [str(docs)]})
    idx._roots = lambda: [docs]  # type: ignore[method-assign]
    idx.rebuild()
    res = idx.search("отчёт", limit=10)
    assert any("отчёт_проект.txt" in r.get("name", "") for r in res)
    assert idx.status()["files"] >= 1


def test_personal_habits_extract_and_skills_execution(tmp_path, monkeypatch):
    from noah.personal import PREF_CATEGORIES, extract_prefs_from_text
    from noah.core import _process_bus_message

    assert any(c[0] == "привычки" for c in PREF_CATEGORIES)
    extracted = extract_prefs_from_text("Я люблю кофе и обычно встаю в 7 утра")
    assert extracted and any(cat in ("еда", "привычки", "интересы") for cat, _ in extracted)

    core, bus, _ = _make_core(tmp_path, monkeypatch)
    executed: list[tuple[str, dict]] = []
    core._action_execute = lambda name, args: executed.append((name, dict(args))) or f"ok:{name}"

    sid1 = core._personal.skills_add("Утро", "сказать: Привет!\nоткрыть: https://example.com")
    sid2 = core._personal.skills_add("1", "сказать: второй")
    assert core._personal.skills_find(str(sid1))["id"] == sid1
    assert core._personal.skills_find(str(sid2))["id"] == sid2

    bus.sent.clear()
    _process_bus_message(core, bus, {"type": "skills.run", "id": sid1, "origin": "panel"})
    assert any(m.get("type") == "voice.speak" and m.get("text") == "Привет!" for m in bus.sent)
    assert ("open_url", {"url": "https://example.com"}) in executed
    res_msgs = [m for m in bus.sent if m.get("type") == "personal.result"]
    assert res_msgs and res_msgs[-1]["ok"] is True
    assert any(m.get("type") == "stats" for m in bus.sent)


def test_voice_anti_hallucination_and_wake_strictness():
    from noah.voice import Listener, _normalize_gain
    from noah.wake import WakeListener

    # Тихий шум (RMS < 0.002) не усиливается
    quiet = np.full(1600, 0.0005, dtype=np.float32)
    out = _normalize_gain(quiet)
    assert float(np.sqrt(np.mean(out * out))) < 0.002

    # Пустой тихий кадр отсекается до вызова Speech-to-Text
    errs: list[str] = []
    texts: list[str] = []
    lst = Listener(on_text=texts.append, on_error=errs.append)
    silence_pcm = (np.zeros(3200, dtype=np.int16)).tobytes()
    lst._transcribe([silence_pcm])
    assert texts == []
    assert any("Тишина" in e for e in errs)

    # В wake-листенере нет обхода _confident_cmd
    wake_src = inspect.getsource(WakeListener._run)
    assert "_confident_cmd" not in wake_src


def test_stt_gigaam_requires_speech_probability():
    from noah import stt_gigaam

    src = inspect.getsource(stt_gigaam.GigaAMEars.transcribe)
    assert "alp > -0.40" in src and "float(speech.mean()) >= 0.18" in src


def test_effective_risk_overrides_and_quick_run(tmp_path, monkeypatch):
    from noah.actions import effective_risk
    from noah.core import _process_bus_message

    core, bus, cfgmod = _make_core(tmp_path, monkeypatch)
    cfg = cfgmod.load()
    cfg.setdefault("actions", {})["overrides"] = {"start_program": "deny", "lock_screen": "safe"}
    cfgmod.save(cfg)
    core.reload_runtime_config()

    assert effective_risk("start_program", {"program": "calc"}, core._config) == "deny"
    assert effective_risk("lock_screen", {}, core._config) == "safe"

    _process_bus_message(core, bus, {
        "type": "quick.run",
        "name": "start_program",
        "args": {"program": "браузер"},
        "origin": "panel",
    })
    ev = [m for m in bus.sent if m.get("type") == "action.executed"][-1]
    assert ev["ok"] is False
    assert ev["quick"] is True
    assert "запрещено" in ev["result"]


def test_chat_cancel_interrupts_stream_and_bus(tmp_path, monkeypatch):
    from noah.brains.ollama_local import GenerationCancelled, OllamaProvider
    from noah.core import _process_bus_message

    ev = threading.Event()
    ev.set()
    prov = OllamaProvider("http://127.0.0.1:11434", "qwen3:4b")
    with pytest.raises(GenerationCancelled):
        prov._post_stream({"model": "qwen3:4b", "messages": []}, None, cancel_event=ev)

    core, bus, _ = _make_core(tmp_path, monkeypatch)

    def _slow_handle(_msg):
        core.cancel_chat()
        return {"role": "assistant", "content": "Генерация остановлена пользователем.", "cancelled": True}

    core.handle_message = _slow_handle  # type: ignore[method-assign]
    _process_bus_message(core, bus, {"type": "chat.user", "text": "привет", "origin": "panel"})
    assert any(m.get("type") == "chat.assistant" and m.get("cancelled") is True for m in bus.sent)

    bus.sent.clear()
    _process_bus_message(core, bus, {"type": "chat.cancel", "origin": "panel"})
    assert any(m.get("type") == "chat.status" and m.get("state") == "idle" for m in bus.sent)


def test_supervisor_report_fast_path_and_profile_fixes(tmp_path, monkeypatch):
    from noah.core import _process_bus_message

    core, bus, _ = _make_core(tmp_path, monkeypatch)
    # Быстрый отчёт Надзирателя не должен вызывать _do_chat / LLM
    core._do_chat = lambda *a, **k: (_ for _ in ()).throw(AssertionError("LLM should not run"))  # type: ignore[method-assign]
    out = core.handle_message({"type": "chat", "content": "отчёт надзирателя"})
    assert "Отчёт Надзирателя Ной" in out["content"]

    # _switch_profile: is_new должен быть True только при первом создании
    r1 = core._switch_profile("Аня")
    assert r1["is_new"] is True
    r2 = core._switch_profile("Аня")
    assert r2["is_new"] is False

    # _edit_profile сохраняет user_name и user_city и шлёт stats
    bus.sent.clear()
    _process_bus_message(core, bus, {
        "type": "profiles.edit",
        "old": "Аня",
        "new": "Аня",
        "user_name": "Анна",
        "user_city": "Новосибирск",
        "origin": "panel",
    })
    edited = [m for m in bus.sent if m.get("type") == "profiles.edited"][-1]
    assert edited["ok"] is True and edited["user_name"] == "Анна" and edited["user_city"] == "Новосибирск"
    assert any(m.get("type") == "stats" for m in bus.sent)

    # stats.get включает contacts_count / skills_count / projects_count / files_indexed
    bus.sent.clear()
    _process_bus_message(core, bus, {"type": "stats.get", "origin": "panel"})
    st = [m for m in bus.sent if m.get("type") == "stats"][-1]
    for key in ("contacts_count", "skills_count", "projects_count", "files_indexed"):
        assert key in st

    # supervisor.host_add включает hosts в core.result
    bus.sent.clear()
    _process_bus_message(core, bus, {"type": "supervisor.host_add", "host": "example.org", "who": "Анна"})
    cr = [m for m in bus.sent if m.get("type") == "core.result"][-1]
    assert "hosts" in cr["result"]
    assert any(h == "example.org" for h, _w in cr["result"]["hosts"])
    _process_bus_message(core, bus, {"type": "supervisor.host_remove", "host": "example.org", "who": "Анна"})


def test_panel_ui_invariants_and_fixes():
    raw = (ROOT / "noah" / "ui" / "panel.py").read_bytes()
    assert b"\r\n" in raw and (raw.count(b"\n") == raw.count(b"\r\n")), "panel.py должен оставаться в CRLF"
    src = raw.decode("utf-8")

    # 1. Иконки и чипы без текстовых «brain»/«eye» и дублей #chipBtn
    assert 'QLabel("brain")' not in src
    assert 'QLabel("eye")' not in src
    assert src.count("QPushButton#chipBtn {") == 1
    assert "self.PAGE_MEMORY" in src and "edit_btn.clicked.connect(lambda: self._switch_page(self.PAGE_MEMORY))" in src

    # 2. Быстрые действия используют реальные action names
    assert '"n8n_list_workflows"' not in src
    assert '"name": "n8n", "args": {"action": "workflows"}' in src
    assert '"name": "start_program", "args": {"program": "браузер"}' in src

    # 3. Убраны cb_frameless и ручная кнопка сохранения; включено автосохранение и простой режим
    assert "cb_frameless" not in src
    assert "Сохранить настройки и применить" not in src
    assert "_bind_settings_autosave" in src
    assert "self._toggle_settings_simple(self.cb_settings_simple.isChecked())" in src
    assert 'flu.addRow("", self.lbl_avatar_lib)' not in src
    assert "flu.addRow(self.lbl_avatar_lib)" in src

    # 4. Дубль SKILL.md убран из Контактов и Проектов (оставлен только в Навыках)
    assert src.count("Системные навыки (SKILL.md)") == 1

    # 5. Есть кнопка Стоп в чате и управление политиками действий
    assert '"chat.cancel"' in src
    assert "cmb_action_policy" in src
    assert "_was_maximized" in src

    # 6. В _refresh_mind нет дублирующего запроса modules
    tree = ast.parse(src)
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == "_refresh_mind":
            fn_src = ast.get_source_segment(src, node) or ""
            assert fn_src.count('"kind": "modules"') == 1
            break
    else:
        pytest.fail("_refresh_mind не найден")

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

    def send(self, msg: dict, *, queue_on_failure: bool = True) -> bool:
        self.sent.append(msg)
        return True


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


def test_blue_shim_and_check_voice_fallback(tmp_path):
    from noah import _blue_shim as bs
    from noah.g2p_ru import RuG2P
    for attr in ("Style", "load_onnx", "load_cfgs", "UnicodeProcessor",
                 "load_voice_style", "TextToSpeech"):
        assert hasattr(bs, attr)

    # Формат BlueV3 vocab.json с "char_to_id", "pad_id", "lang_tag" и доп. dict
    od = tmp_path / "bluev3"
    od.mkdir()
    (od / "vocab.json").write_text(json.dumps({
        "pad_id": 0,
        "bos_id": 1,
        "eos_id": 2,
        "vocab_size": 256,
        "lang_tag": {"open": "<", "close": ">", "slash": "/"},
        "char_to_id": {
            "_": 0, " ": 3, ".": 10, "<": 60, ">": 61, "/": 62,
            "r": 30, "u": 33, "e": 18, "n": 26,
            "p": 2, "ɾ": 4, "ʲ": 5, "ˈ": 156, "i": 7,
        },
    }, ensure_ascii=False), encoding="utf-8")
    (od / "tts.json").write_text(json.dumps({
        "ae": {"sample_rate": 44100, "base_chunk_size": 512, "extra": {"a": 1}},
        "ttl": {"chunk_compress_factor": 6, "latent_dim": 24, "extra": {"b": 2}},
        "blue_release": {"model": "bluev3-702000", "inference": {"lang_tags": True, "trim_edges": True}},
    }), encoding="utf-8")
    np.savez(od / "uncond.npz",
             u_ref=np.zeros((1, 2, 4), dtype=np.float32),
             u_text=np.zeros((1, 4, 1), dtype=np.float32))
    np.savez(od / "stats.npz",
             mean=np.zeros((144,), dtype=np.float32),
             std=np.ones((144,), dtype=np.float32),
             normalizer_scale=np.array([1.0], dtype=np.float32))
    vp = od / "maya.json"
    vp.write_text(json.dumps({
        "model": "bluev3-702000",
        "speed_scale": {"ru": 1.0, "en": 1.03},
        "style_ttl": {"dims": [1, 2, 4], "data": [0.1] * 8},
        "style_dp": {"dims": [1, 2, 4], "data": [0.2] * 8},
    }), encoding="utf-8")

    # RuG2P читает char_to_id из vocab.json
    g2p = RuG2P(od / "vocab.json")
    assert g2p.vocab is not None and "ˈ" in g2p.vocab

    cfgs = bs.load_cfgs(od)
    up = bs.UnicodeProcessor(od / "vocab.json")
    assert up._char_map is not None and up._char_map["p"] == 2 and up._char_map["ˈ"] == 156
    st = bs.load_voice_style([str(vp)])
    assert st.ttl.shape == (1, 2, 4) and st.dp.shape == (1, 2, 4) and st.model == "bluev3-702000"

    class _Inp:
        def __init__(self, name, typ, shape):
            self.name = name
            self.type = typ
            self.shape = shape

    vec_masks = []

    class _MockSess:
        def __init__(self, inputs, fn):
            self._inputs = [_Inp(*x) for x in inputs]
            self._fn = fn

        def get_inputs(self):
            return self._inputs

        def run(self, _out, feed):
            for inp in self._inputs:
                assert inp.name in feed
            if "current_step" in feed:
                vec_masks.append(float(np.sum(feed["text_mask"])))
                assert np.sum(feed["text_mask"]) >= 1.0, "text_mask не должна быть нулевой (вызовет NaN в softmax!)"
            return [self._fn(feed)]

    tts = bs.TextToSpeech(
        cfgs, up,
        _MockSess([("text_ids", "tensor(int64)", [1, -1]),
                   ("style_dp", "tensor(float)", [1, 2, 4]),
                   ("text_mask", "tensor(float)", [1, 1, -1])],
                  lambda _f: np.array([0.4], dtype=np.float32)),
        _MockSess([("text_ids", "tensor(int64)", [1, -1]),
                   ("style_ttl", "tensor(float)", [1, 2, 4]),
                   ("text_mask", "tensor(float)", [1, 1, -1])],
                  lambda f: np.zeros((1, 4, f["text_ids"].shape[1]), dtype=np.float32)),
        _MockSess([("noisy_latent", "tensor(float)", [1, 144, -1]),
                   ("text_emb", "tensor(float)", [1, 4, -1]),
                   ("style_ttl", "tensor(float)", [1, 2, 4]),
                   ("latent_mask", "tensor(float)", [1, 1, -1]),
                   ("text_mask", "tensor(float)", [1, 1, -1]),
                   ("current_step", "tensor(float)", [1]),
                   ("total_step", "tensor(float)", [1])],
                  lambda f: f["noisy_latent"] * 0.5),
        # Проверка распаковки 144 -> 24 каналов через stats.npz
        _MockSess([("latent", "tensor(float)", [1, 24, -1])],
                  lambda f: np.full((1, f["latent"].shape[2] * 512), 0.25, dtype=np.float32)),
    )
    assert up.release is True
    # Проверка release-оборачивания <ru>...</ru> + финальная точка
    tids, tmask = up(["pɾʲˈi"], ["ru"])
    # '<'(60),'r'(30),'u'(33),'>'(61), p(2),ɾ(4),ʲ(5),ˈ(156),i(7),'.'(10), '<'(60),'/'(62),'r'(30),'u'(33),'>'(61)
    assert tids[0, :4].tolist() == [60, 30, 33, 61]
    assert tids[0, -5:].tolist() == [60, 62, 30, 33, 61]
    assert tmask.shape == (1, 1, tids.shape[1])

    wav, sr = tts("pɾʲˈi", lang="ru", style=st, total_step=2, silence_duration=0.05)
    assert sr == 44100 and wav.ndim == 1 and wav.size > 1000 and np.isfinite(wav).all()
    assert len(vec_masks) == 4 and all(m >= 1.0 for m in vec_masks)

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
    idx.rebuild()
    res = idx.search("отчёт", limit=10)
    assert any("отчёт_проект.txt" in r.get("name", "") for r in res)
    assert idx.status()["files"] >= 1

    # Неразрушающий rebuild удаляет пропавшие с диска файлы, сохраняя актуальные
    stale = docs / "удалённый.txt"
    stale.write_text("x", encoding="utf-8")
    assert idx.scan_folder(docs) >= 1
    assert any("удалённый.txt" in r.get("name", "") for r in idx.search("удалённый"))
    stale.unlink()
    idx.rebuild()
    assert not any("удалённый.txt" in r.get("name", "") for r in idx.search("удалённый"))
    assert any("отчёт_проект.txt" in r.get("name", "") for r in idx.search("отчёт"))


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
    from tests.panel_source import panel_implementation_source
    src = panel_implementation_source()

    # 1. Иконки и чипы без текстовых «brain»/«eye» и дублей #chipBtn
    # (QSS-шаблон вынесен в noah/ui/theme.py — контракт читает его оттуда)
    assert 'QLabel("brain")' not in src
    assert 'QLabel("eye")' not in src
    theme_src = (ROOT / "noah" / "ui" / "theme.py").read_text(encoding="utf-8")
    assert theme_src.count("QPushButton#chipBtn {") == 1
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

    # 7. Ревизия 14 скриншотов: miniGhost, скролл правого блока, WordWrap в Разуме,
    # высокий placeholder sk_steps, current_dir в Проводнике, _sync_avatar_overlap,
    # стиль QTreeView и компактный padding для QLineEdit
    assert "QPushButton#miniGhost" in theme_src
    assert "QTreeView {" in theme_src
    assert "self.system_skills_status" in src
    assert "self.sk_steps.setFixedHeight(132)" in src
    assert "self.mind_notes_list.setWordWrap(True)" in src
    assert "self.mind_ideas_list.setWordWrap(True)" in src
    assert '"current_dir": self._fs_root_dir' in src
    assert "self._sync_avatar_overlap()" in src
    assert 'if self.status_label.text().startswith("Подключение"):' in src


def test_screenshot_audit_regressions(tmp_path, monkeypatch):
    from noah import voice_engine as ve
    from noah.actions import files as files_act
    from noah.core import _core_info_payload, _process_bus_message
    from noah.reminders import parse_reminder_input

    # Напоминания: "+5мин", "5 мин", "через 5 секунд"
    for phrase, expected_due in (
        ("напомни мне перезвонить клиенту через 5 секунд", "+5s"),
        ("позвонить маме 5 мин", "+300s"),
        ("+5мин позвонить маме", "+300s"),
    ):
        title, due = parse_reminder_input(phrase)
        assert due == expected_due, f"Не распознано: {phrase!r} -> {due!r}"
        assert title == "позвонить маме" or "клиенту" in title
        assert not title.startswith("+")

    # Голос: слабая уверенность Whisper (nsp=0.88, alp=-0.85) отсеивается валидатором
    ok, _reason, _ = ve.validate_text(
        "иза ботев на земл та",
        meta={"no_speech_prob": 0.88, "avg_logprob": -0.85, "seconds": 2.0},
    )
    assert ok is False

    core, bus, _ = _make_core(tmp_path, monkeypatch)

    # core.info всегда передаёт route_mode (нет «режим ?»)
    info = _core_info_payload(core, include_profile=True)
    assert info["type"] == "core.info"
    assert info.get("route_mode") and info["route_mode"] != "?"

    # Проводник + set_file_index + current_dir для файла в открытой папке (dlc-toggler.exe)
    assert files_act._INDEX is core._fileindex
    sims = tmp_path / "Games" / "The Sims 4"
    sims.mkdir(parents=True)
    exe = sims / "dlc-toggler.exe"
    exe.write_bytes(b"MZ")
    res_f = core._files_action("files.search", {
        "query": "dlc-toggler.exe",
        "current_dir": str(sims),
    })
    assert any(it.get("name") == "dlc-toggler.exe" and it.get("dir") for it in res_f["items"])

    # Быстрые команды чата: Проекты (вкл. опечатку «proect»), Навыки, Файлы
    assert "Проектов пока нет" in core._personal_chat_fast("открой проект")
    proj_dir = tmp_path / "demo_proj"
    proj_dir.mkdir()
    core._personal.projects_add("AlphaApp", str(proj_dir), profile=core._profile)
    opened = []
    monkeypatch.setattr(core, "_open_path", lambda p: opened.append(p))
    assert "AlphaApp" in core._personal_chat_fast("открой proect")
    assert opened == [str(proj_dir)]
    assert "Ваши проекты" in core._personal_chat_fast("мои проекты")
    assert "dlc-toggler.exe" in core._personal_chat_fast("найди файл dlc-toggler")

    core._personal.skills_add("Утро", "сказать: Доброе утро", profile=core._profile)
    assert "Ваши навыки" in core._personal_chat_fast("мои навыки")
    assert "выполнен" in core._personal_chat_fast("запусти навык Утро")

    # Разум: status включает evolve; sync review_now и run_module отдают результат; graph_stats наполняется
    st = core._mind.mind_action("status")
    assert "evolve" in st and isinstance(st["evolve"], bool)
    core._mind.mind_action("remember", content="Меня зовут Алексей", source="тест")
    gs = core._mind.mind_action("graph_stats")
    assert gs["nodes"] >= 1 and gs["edges"] >= 1
    _process_bus_message(core, bus, {
        "type": "mind.action", "action": "run_module",
        "name": "system_health", "confirmed": True, "origin": "panel",
    })
    mod_res = [m for m in bus.sent if m.get("type") == "mind.result"][-1]
    assert mod_res["ok"] is True and mod_res["result"].get("status") != "started"
    assert len(str(mod_res["result"].get("text") or "")) > 10

    # Голосовая команда от будилки (origin="core", channel="voice") не отбрасывается как эхо
    bus.sent.clear()
    _process_bus_message(core, bus, {
        "type": "chat.user", "text": "открой проект",
        "channel": "voice", "origin": "core",
    })
    assert any(m.get("type") == "chat.assistant" for m in bus.sent)
    # А обычное собственное эхо без channel="voice" по-прежнему игнорируется
    bus.sent.clear()
    _process_bus_message(core, bus, {
        "type": "chat.assistant", "text": "эхо", "origin": "core",
    })
    assert not bus.sent


def test_e2e_audit_panel_and_core_voice_guards(tmp_path, monkeypatch):
    from noah.core import _process_bus_message

    core, bus, _cfgmod = _make_core(tmp_path, monkeypatch)
    # До инициализации voice-сервиса wake_toggle / mouth_* не должны падать с AttributeError
    if hasattr(core, "voice"):
        delattr(core, "voice")
    for tp in ("voice.wake_toggle", "voice.mouth_start", "voice.mouth_end"):
        _process_bus_message(core, bus, {"type": tp, "enabled": True, "origin": "panel"})

    from tests.panel_source import panel_implementation_source
    panel_src = panel_implementation_source()
    theme_src = (ROOT / "noah" / "ui" / "theme.py").read_text(encoding="utf-8")
    assert "QComboBox QLineEdit" in theme_src  # QSS-шаблон переехал в theme.py
    assert "self.clear_btn.setFixedWidth(320)" not in panel_src
    assert "self.clear_btn.setMinimumWidth(320)" in panel_src
    assert 'out.append((f"{icons.get(' not in panel_src
    assert "ordered_cats = list(PREF_CATEGORIES)" in panel_src
    assert "self.actions_list.setWordWrap(True)" in panel_src
    assert "self.files_list.setWordWrap(True)" in panel_src
    assert "[self.status_label, self.vision_label, self.brain_label]" in panel_src
    assert 'if title != "Ной запускается":' in panel_src
    assert 'self._banner_title.text() == "Ной — загрузка"' in panel_src


def test_bluev3_russian_g2p_accents_and_chunking(tmp_path, monkeypatch):
    import re
    from noah import _blue_shim as bs
    from noah.accents import ACCENT_FIX
    from noah.g2p_ru import RuG2P
    from noah.voice_engine import BlueMouth

    # 1. ACCENT_FIX не содержит латиницы и каждый '+' стоит строго перед русской гласной
    ru_vowels = set("аеёиоуыэюя")
    for k, v in ACCENT_FIX.items():
        assert not re.search(r"[A-Za-z]", v), f"Латиница в ACCENT_FIX[{k!r}] = {v!r}"
        assert "+" in v, f"Нет '+' в ACCENT_FIX[{k!r}] = {v!r}"
        idx = v.index("+")
        assert idx + 1 < len(v) and v[idx + 1].lower() in ru_vowels, (
            f"'+' не перед гласной в ACCENT_FIX[{k!r}] = {v!r}"
        )

    # 2. RuG2P: алфавит строго совместим с BlueV3, без чужих IPA
    g = RuG2P()
    forbidden_ipa = set("ɾʃʒɔɑcɟɲʎχʈ")
    phrases = [
        "Проверка голоса. Уши и рот готовы.",
        "Сегодня хорошая погода в Москве.",
        "Молоко, пожалуйста, спасибо, привет, договор, найти, открыть, включить, вчера.",
        "Щука, чашка, цирк, жизнь, шило, подъезд, вьюга, солнце, сердце, счастье, ёжик.",
        "Что случилось? Конечно, мне всё нравится! Отчёт и вай-фай готовы.",
    ]
    for s in phrases:
        ipa, oov = g.phonemize(s)
        assert not oov
        assert not (set(ipa) & forbidden_ipa), f"Чужие IPA символы в {ipa!r}"

    p1, _ = g.phonemize("Проверка голоса. Уши и рот готовы.")
    assert p1 == "prɐvʲˈerkə ɡˈoɫəsə. ˈuʂɨ i rˈot ɡɐtˈovɨ."

    p_mos, _ = g.phonemize("Сегодня в Москве")
    assert p_mos.startswith("sʲɪvˈodnʲə v "), p_mos

    p_milk, _ = g.phonemize("молоко")
    assert p_milk == "məɫɐkˈo"
    p_good, _ = g.phonemize("хорошо")
    assert p_good == "xərɐʂˈo"
    p_pls, _ = g.phonemize("пожалуйста")
    assert p_pls == "pɐʐˈaɫʊstə"
    p_yo, _ = g.phonemize("всё ещё")
    assert "ˈo" in p_yo and p_yo.count("ˈ") == 2, p_yo
    p_tsa, _ = g.phonemize("нравится")
    assert "ʦːə" in p_tsa, p_tsa
    p_wf, _ = g.phonemize("вай-фай")
    assert p_wf == "vˈaj-fˈaj", p_wf

    # Слова из живой проверки пользователя: пользователь, говорю, точно, в срок
    p_usr, _ = g.phonemize("пользователь")
    assert p_usr == "pˈolʲzəvətʲɪlʲ", p_usr
    p_say, _ = g.phonemize("говорю точно в срок")
    assert p_say == "ɡəvɐrʲˈu tˈoʧnə f srˈok", p_say

    # 3. BlueMouth._prepare_text: транслитерация латиницы, пунктуация, время 15:30
    bm = BlueMouth()
    prep = bm._prepare_text("Открой GitHub и проверь Wi-Fi в Windows — созвон в 15:30!")
    assert "GitHub" not in prep and "Wi-Fi" not in prep and "Windows" not in prep
    assert "—" not in prep
    assert "пятнадцать тридцать" in prep

    # 4. _chunk_text, упаковка коротких предложений, int8 path, list-формат lang_tag
    packed = bs._chunk_text("Пˈервое предложˈение. Вторˈое.", max_len=200)
    assert len(packed) == 1
    chunks = bs._chunk_text("Пˈервое предложˈение. Вторˈое предложˈение, очень длинное, с паузой и продолжением!", max_len=35)
    assert len(chunks) >= 3 and all(len(c) <= 35 for c in chunks)

    onnx_d = tmp_path / "int8_test"
    onnx_d.mkdir()
    fp32_f = onnx_d / "vector_estimator.onnx"
    fp32_f.write_bytes(b"0" * 16)
    int8_f = onnx_d / "vector_estimator.int8.onnx"
    int8_f.write_bytes(b"1" * 1_100_000)
    assert bs.resolve_vector_estimator_path(onnx_d) == int8_f
    monkeypatch.setenv("BLUE_ONNX_PRECISION", "fp32")
    assert bs.resolve_vector_estimator_path(onnx_d) == fp32_f
    monkeypatch.delenv("BLUE_ONNX_PRECISION", raising=False)

    vp = tmp_path / "vocab.json"
    vp.write_text(json.dumps({
        "pad_id": 0,
        "lang_tag": ["<", ">", "/"],
        "char_to_id": {"_": 0, " ": 1, ".": 2, "<": 3, ">": 4, "/": 5, "r": 6, "u": 7, "a": 8},
    }), encoding="utf-8")
    up = bs.UnicodeProcessor(vp)
    assert up.lang_tag == {"open": "<", "close": ">", "slash": "/"}
    up.release = True
    tids, _ = up(["a"], ["ru"])
    assert tids[0].tolist() == [3, 6, 7, 4, 8, 2, 3, 5, 6, 7, 4]

    # 5. BlueMouth._load_g2p() + speak_wav(): реальный путь без _speech_dir AttributeError
    from noah import paths as _paths
    monkeypatch.setattr(_paths, "speech_root", lambda: tmp_path)
    (tmp_path / "bluev3" / "onnx").mkdir(parents=True, exist_ok=True)
    (tmp_path / "bluev3" / "onnx" / "vocab.json").write_text(json.dumps({
        "pad_id": 0, "char_to_id": {"_": 0, " ": 1, ".": 2, "p": 3, "r": 4, "a": 5, "ˈ": 6, "ʲ": 7, "ɪ": 8, "v": 9, "e": 10, "t": 11},
    }), encoding="utf-8")
    (tmp_path / "bluev3" / "voices").mkdir(parents=True, exist_ok=True)
    (tmp_path / "bluev3" / "voices" / "maya.json").write_text("{}", encoding="utf-8")
    # гарантированно не падает при отсутствии polyg2p_data и грузит RuG2P(vocab.json)
    bm._load_g2p()
    assert bm._g2p is not None and bm._g2p_is_poly is False

    called = {}
    bm.ensure = lambda v=None: None
    bm._load_style = lambda v=None: setattr(bm, "_style", object())

    class _FakeTts:
        cfgs = {"blue_release": {"inference": {"steps": 8, "cfg_scale": 4.0}}}
        sample_rate = 44100

        def __call__(self, ipa, *, lang, style, total_step, speed, cfg_scale, silence_duration, text_is_phonemes):
            called.update(lang=lang, total_step=total_step, speed=speed, cfg_scale=cfg_scale, ipa=ipa)
            return np.full((2048,), 0.2, dtype=np.float32), 44100

    bm._tts = _FakeTts()
    out_wav = bm.speak_wav("Привет")
    assert out_wav.is_file()
    assert called["lang"] == "ru" and called["total_step"] == 6
    assert called["ipa"] == "prʲɪvʲˈet"
    assert abs(called["speed"] - 1.0) < 1e-4

    # И проверка не-пустого set oov без TypeError на срезе
    bm._g2p = lambda t: ("prʲɪvʲˈet.", {"x", "y"})
    assert bm.speak_wav("Привет").is_file()


def test_ru_g2p_morphological_stress_standard_and_slang():
    """Морфолого-суффиксальные ударения и авто-ё для стандартной и обсценной/разговорной лексики."""
    from noah.g2p_ru import RuG2P, _restore_yo, _STRESS_WORDS, _guess_stress_smart

    g = RuG2P()

    def _stress_pos(word: str) -> int | None:
        w = _restore_yo(word.lower())
        if w in _STRESS_WORDS:
            return _STRESS_WORDS[w]
        for i, c in enumerate(w):
            if c == "ё":
                return i
        return _guess_stress_smart(w, list(w))

    expected_vowels = [
        # Приставка вы- (сов. vs несов. вид)
        ("выбросить", 1),
        ("выкидывать", 3),
        ("выебать", 1),
        ("выебываться", 2),
        # Глагольные суффиксы (-ива-/-ыва-, -ировать, -ануть, -ашить/-ячить, -еть/-ел, 2-сл.)
        ("показываешь", 3),
        ("заёбывает", 2),
        ("оптимизировать", 7),
        ("ебануть", 4),
        ("пизданулся", 6),
        ("хуярить", 2),
        ("херачу", 3),
        ("ебашит", 2),
        ("офигел", 4),
        ("напиздел", 6),
        ("служу", 4),
        ("заебись", 4),
        ("наебались", 4),
        ("улыбнулась", 5),
        # Именные и оценочные суффиксы + падежи + сленг/мат
        ("мудака", 5),
        ("писюн", 3),
        ("писюна", 5),
        ("движуха", 4),
        ("бродяга", 4),
        ("компьютерик", 5),
        ("пидорас", 5),
        ("уёбище", 1),
        ("чудовище", 3),
        ("охуенно", 3),
        ("пиздато", 4),
        ("пиздатее", 4),
        ("быстрее", 5),
        ("херово", 3),
        ("топовый", 1),
        ("похуистический", 9),
        # Автовосстановление ё
        ("отчет", 3),
        ("пошел", 3),
        ("пиздеж", 4),
        ("долбоеб", 5),
        ("хуевый", 2),
        ("ебнутый", 0),
    ]
    for word, exp_idx in expected_vowels:
        got = _stress_pos(word)
        assert got == exp_idx, f"{word}: got stress idx {got}, expected {exp_idx}"

    # Полная фраза _voice_test: Служу -> sɫʊʐˈu (ударное у), пользователь, точно в срок
    phrase = "Привет! Голос Шира на связи, пользователь. Служу верно — напоминания скажу точно в срок."
    ipa, oov = g.phonemize(phrase)
    assert not oov
    assert "sɫʊʐˈu" in ipa, ipa
    assert "pˈolʲzəvətʲɪlʲ" in ipa, ipa
    assert "f srˈok" in ipa, ipa


def test_gpu_acceleration_and_streaming_tts(tmp_path, monkeypatch):
    """GPU ORT-провайдеры + fallback на CPU, CUDA для LocalEars, num_gpu, wake hint и поток речи."""
    import sys as _sys
    import types as _types
    from noah import _blue_shim as bs
    from noah.brains.ollama_local import OllamaProvider
    from noah.stt_gigaam import GigaAMEars
    from noah.voice_engine import LocalEars
    from noah.wake import WakeListener

    # 1. _blue_shim.select_ort_providers + resolve_vector_estimator_path(GPU fp32 vs CPU int8)
    onnx_d = tmp_path / "gpu_test"
    onnx_d.mkdir()
    fp32_f = onnx_d / "vector_estimator.onnx"
    fp32_f.write_bytes(b"0" * 16)
    int8_f = onnx_d / "vector_estimator.int8.onnx"
    int8_f.write_bytes(b"1" * 1_100_000)

    class _FakeSessOpts:
        def __init__(self):
            self.enable_mem_pattern = True

    sess_calls = []

    class _FakeOrt:
        SessionOptions = _FakeSessOpts

        @staticmethod
        def get_available_providers():
            return ["CUDAExecutionProvider", "DmlExecutionProvider", "CPUExecutionProvider"]

        @staticmethod
        def InferenceSession(path, sess_options=None, providers=None):
            sess_calls.append((path, getattr(sess_options, "enable_mem_pattern", True), list(providers or [])))
            if providers and providers[0] != "CPUExecutionProvider":
                raise RuntimeError("simulated GPU init error")
            return object()

    monkeypatch.setitem(_sys.modules, "onnxruntime", _FakeOrt())
    assert bs.select_ort_providers("auto") == ["CUDAExecutionProvider", "CPUExecutionProvider"]
    assert bs.select_ort_providers("dml") == ["DmlExecutionProvider", "CPUExecutionProvider"]
    assert bs.select_ort_providers("cpu") == ["CPUExecutionProvider"]

    # На GPU оставляем fp32; на CPU берём int8
    assert bs.resolve_vector_estimator_path(onnx_d, providers=["CUDAExecutionProvider", "CPUExecutionProvider"]) == fp32_f
    assert bs.resolve_vector_estimator_path(onnx_d, providers=["CPUExecutionProvider"]) == int8_f

    # load_onnx: при падении DML автоматически отключает mem_pattern и откатывается на CPU
    sess = bs.load_onnx(str(fp32_f), providers=["DmlExecutionProvider", "CPUExecutionProvider"])
    assert sess is not None
    assert sess_calls[0][1] is False and sess_calls[0][2] == ["DmlExecutionProvider", "CPUExecutionProvider"]
    assert sess_calls[1][2] == ["CPUExecutionProvider"]

    # 2. GigaAMEars с GPU fallback
    g_dir = tmp_path / "gigaam"
    g_dir.mkdir()
    (g_dir / GigaAMEars.MODEL_NAME).write_bytes(b"0" * 32)
    (g_dir / GigaAMEars.VOCAB_NAME).write_text("▁ 0\nа 1\n<blk> 2\n", encoding="utf-8")
    g = GigaAMEars(g_dir, threads=2, device="auto")
    g._ensure()
    assert g.ready is True

    # 3. LocalEars.resolve() при auto выбирает CUDA если доступно
    monkeypatch.setitem(_sys.modules, "ctranslate2", _types.SimpleNamespace(get_cuda_device_count=lambda: 1))
    assert LocalEars(device="auto").resolve()[1] == "cuda"
    monkeypatch.setitem(_sys.modules, "ctranslate2", _types.SimpleNamespace(get_cuda_device_count=lambda: 0))
    assert LocalEars(device="auto").resolve()[1] == "cpu"

    # 4. OllamaProvider: num_gpu передаётся в options
    prov = OllamaProvider("http://127.0.0.1:11434", "qwen3:4b", num_gpu=99)
    pl = prov._build_payload([{"role": "user", "content": "привет"}], tools=None, stream=True)
    assert pl["options"]["num_gpu"] == 99

    # 5. WakeListener.has_wake_hint
    assert WakeListener.has_wake_hint("мой поставь таймер на пять минут", "ной") is True
    assert WakeListener.has_wake_hint("проверка системы работает вполне отлично", "ной") is False
    assert WakeListener.has_wake_hint("время", "ной") is True

    # 6. Потоковая озвучка предложений в panel.py (проверка контракта кода)
    from tests.panel_source import panel_implementation_source
    panel_src = panel_implementation_source()
    assert "_pump_voice_stream" in panel_src
    assert "_voice_stream_active" in panel_src
    assert "self._pump_voice_stream()" in panel_src
    assert "self.speaker.stop()" in panel_src


def test_g2p_participles_numerals_human_audio_fast_and_llamacpp_warmup(tmp_path, monkeypatch):
    """Расширенные правила G2P (-тельн-, -ена/-ено, числит., сш/зж), voice_human, быстрый _play и llamacpp.warmup."""
    import sys as _sys
    import types as _types
    import wave as _wave
    from noah.g2p_ru import RuG2P, _restore_yo, _STRESS_WORDS, _guess_stress_smart
    from noah.voice_human import ensure_one_language, humanize_punctuation
    from noah.voice import Speaker
    from noah.brains import Router
    from noah.brains.llamacpp import LlamaCppProvider
    import noah.llama_server as ls

    g = RuG2P()

    def _stress_pos(word: str) -> int | None:
        w = _restore_yo(word.lower())
        if w in _STRESS_WORDS:
            return _STRESS_WORDS[w]
        for i, c in enumerate(w):
            if c == "ё":
                return i
        return _guess_stress_smart(w, list(w))

    cases = [
        ("действительно", 6),
        ("охуительный", 3),
        ("обязательно", 4),
        ("включена", 7),
        ("отключено", 8),
        ("подключено", 9),
        ("удален", 4),
        ("позвонит", 6),
        ("обновит", 5),
        ("пятнадцатого", 4),
        ("двадцатого", 5),
        ("тридцатый", 5),
        ("сорокового", 7),
        ("пиздобол", 6),
        ("хуесос", 4),
        ("рукожопый", 5),
        ("распиздяй", 7),
        ("ебанат", 4),
        ("хуеплет", 5),
    ]
    for word, exp in cases:
        got = _stress_pos(word)
        assert got == exp, f"{word}: got {got}, expected {exp}"

    assert g.phonemize("бесшумно")[0] == "bʲɪʂˈumnə"
    assert g.phonemize("позже")[0] == "pˈoʐə"

    # 2. voice_human: современные термины и единицы/валюты/диапазоны
    spoken = humanize_punctuation(ensure_one_language("CUDA на RTX: рост 25%, цена $10, версия v0.37.1, 10-15 мс", "ru"))
    assert "куда" in spoken.lower() and "ар-ти-экс" in spoken.lower()
    assert "25 процентов" in spoken and "10 долларов" in spoken
    assert "0 37 1" in spoken and "10, 15" in spoken

    # 3. Speaker._play: потоковый ресемпл в RAM (без создания tmp noah_play_*.wav)
    wav_44k = tmp_path / "src44k.wav"
    samples = (np.sin(np.linspace(0, 20, 4410)) * 8000).astype("<i2")
    with _wave.open(str(wav_44k), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(44100)
        wf.writeframes(samples.tobytes())

    written = []
    opened = []

    class _FakeStream:
        def __init__(self, samplerate, blocksize, dtype, channels, device):
            opened.append((samplerate, dtype, channels))

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def write(self, data):
            written.append(len(bytes(data)))

    monkeypatch.setitem(_sys.modules, "sounddevice", _types.SimpleNamespace(
        RawOutputStream=_FakeStream,
        query_devices=lambda *a, **kw: ({"index": 0, "name": "Fake"} if kw else []),
    ))
    sp = Speaker.__new__(Speaker)
    sp.volume = 0.8
    sp.app_volume = 1.0
    sp.output_device = None
    sp._out_cache = (None, 0, 10**12)
    import threading as _thr
    sp._stop_evt = _thr.Event()
    sp._fail = lambda msg: (_ for _ in ()).throw(AssertionError(msg))
    sp._play(wav_44k)
    assert opened == [(48000, "int16", 2)]
    assert sum(written) > 10_000
    assert not list(tmp_path.glob("noah_play_*.wav"))

    # 4. LlamaCppProvider.warmup() + BrainRouter.warmup() + llama_server flags
    posted = []
    monkeypatch.setattr("noah.brains.llamacpp.requests", _types.SimpleNamespace(
        post=lambda url, json=None, timeout=None: (posted.append((url, json)), _types.SimpleNamespace(status_code=200))[1]
    ))
    router = Router({"local": {"enabled": True, "provider": "llamacpp", "base_url": "http://127.0.0.1:8080/v1", "model": "qwen3"}})
    assert isinstance(router.local, LlamaCppProvider)
    router.warmup()
    assert len(posted) == 1 and posted[0][1]["max_tokens"] == 1

    captured_cmd = []
    monkeypatch.setattr(ls, "find_server_binary", lambda: Path("/tmp/fake-llama-server.py"))
    monkeypatch.setattr(ls.subprocess, "Popen", lambda cmd, **kw: captured_cmd.append(cmd) or object())
    ls._spawn(Path("/tmp/m.gguf"), 8080, "127.0.0.1", 4096)
    assert "--parallel" in captured_cmd[0] and "--threads" in captured_cmd[0]


def test_g2p_suffix_morphology_stress_and_dictionaries():
    """Обобщённые суффиксные правила ударений, контекстные омографы и орфоэпические словари."""
    from noah.g2p_ru import RuG2P, _restore_yo, _STRESS_WORDS, _guess_stress_smart
    from noah.accents import apply_accents

    g = RuG2P()

    def _marked(word: str) -> str:
        wy = _restore_yo(word.lower())
        ch = list(wy)
        if wy in _STRESS_WORDS:
            idx = _STRESS_WORDS[wy]
        elif any(c == "ё" for c in ch):
            idx = next(i for i, c in enumerate(ch) if c == "ё")
        else:
            idx = _guess_stress_smart(wy, ch)
        return "".join(("+" + c if i == idx else c) for i, c in enumerate(ch))

    expected = [
        # Причастия (-ущ-/-ющ-, -ем-, -анн-/-янн-, -вш-)
        ("работающий", "раб+отающий"),
        ("думающий", "д+умающий"),
        ("следующий", "сл+едующий"),
        ("рекомендуемый", "рекоменд+уемый"),
        ("используемый", "исп+ользуемый"),
        ("прочитанный", "проч+итанный"),
        ("написанная", "нап+исанная"),
        ("сделанный", "сд+еланный"),
        ("придуманный", "прид+уманный"),
        ("названный", "н+азванный"),
        # Деепричастия
        ("работая", "раб+отая"),
        ("думая", "д+умая"),
        ("говоря", "говор+я"),
        ("глядя", "гл+ядя"),
        ("проснувшись", "просн+увшись"),
        ("заебавшись", "заеб+авшись"),
        # Прошедшее время ж.р. и приставка вы-
        ("поняла", "понял+а"),
        ("приняла", "принял+а"),
        ("взяла", "взял+а"),
        ("начала", "начал+а"),
        ("отдала", "отдал+а"),
        ("передала", "передал+а"),
        ("создала", "создал+а"),
        ("выключила", "в+ыключила"),
        ("выполнить", "в+ыполнить"),
        # Косвенные падежи существительных, уменьшительные и заимствования
        ("кнопками", "кн+опками"),
        ("файлами", "ф+айлами"),
        ("папками", "п+апками"),
        ("проблемами", "пробл+емами"),
        ("настройками", "настр+ойками"),
        ("ошибками", "ош+ибками"),
        ("улыбками", "ул+ыбками"),
        ("суффиксами", "с+уффиксами"),
        ("минутой", "мин+утой"),
        ("секундой", "сек+ундой"),
        ("собакой", "соб+акой"),
        ("собаки", "соб+аки"),
        ("программисткой", "программ+исткой"),
        ("девочка", "д+евочка"),
        ("лестница", "л+естница"),
        ("пердунья", "перд+унья"),
        ("новостей", "новост+ей"),
        ("скоростей", "скорост+ей"),
        ("словаря", "словар+я"),
        ("словари", "словар+и"),
        ("интерфейс", "интерф+ейс"),
        ("дедлайн", "дедл+айн"),
        ("апдейт", "апд+ейт"),
        ("городом", "г+ородом"),
        ("городам", "город+ам"),
        # -еж vs ё
        ("свеж", "св+еж"),
        ("мятеж", "мят+еж"),
        ("чертеж", "черт+ёж"),
        ("подъеб", "подъ+ёб"),
        ("вранье", "врань+ё"),
        # 2-сложные сущ. Д.п. vs 2-сложные глаголы 1 л.
        ("брату", "бр+ату"),
        ("другу", "др+угу"),
        ("файлу", "ф+айлу"),
        ("коду", "к+оду"),
        ("иду", "ид+у"),
        ("пишу", "пиш+у"),
        ("люблю", "любл+ю"),
        # Орфоэпический словарь
        ("обеспечение", "обесп+ечение"),
        ("договоры", "догов+оры"),
        ("тортов", "т+ортов"),
        ("жалюзи", "жалюз+и"),
        ("облегчить", "облегч+ить"),
        ("кухонный", "к+ухонный"),
    ]
    for word, exp in expected:
        assert _marked(word) == exp, f"{word}: got {_marked(word)}, expected {exp}"

    # Контекстные омографы и дефисные наречия
    ipa_po, oov_po = g.phonemize("по-моему к моему дому и к другу")
    assert not oov_po
    assert "pə-mˈojɪmʊ" in ipa_po and "mɐjˈemʊ" in ipa_po and "dˈomʊ" in ipa_po

    ipa_yo, oov_yo = g.phonemize("по-твоему о твоем и о моем деле")
    assert not oov_yo
    assert "pə-tvˈojɪmʊ" in ipa_yo and "tvɐjˈom" in ipa_yo and "mɐjˈom" in ipa_yo

    ipa_gen, oov_gen = g.phonemize("у дома из города без берега два часа три шага")
    assert not oov_gen
    assert "dˈomə" in ipa_gen and "ɡˈorədə" in ipa_gen and "bʲˈerʲɪɡə" in ipa_gen
    assert "ʧɐsˈa" in ipa_gen and "ʂɐɡˈa" in ipa_gen

    # Словарь акцентов для Silero/настроек
    acc = apply_accents("По-моему, звонит в обеспечение договора, тортов и жалюзи.")
    assert "По-м+оему" in acc and "звон+ит" in acc and "обесп+ечение" in acc and "т+ортов" in acc and "жалюз+и" in acc


def test_g2p_full_vocabulary_verbs_units_and_text_normalization():
    """Полнота словаря: подвижные глаголы, -ия/-ика/-ирование, единицы СИ, Д.п. -ану/-ону, омограф стоит, 11–19 тысяч."""
    from noah.g2p_ru import RuG2P, _restore_yo, _STRESS_WORDS, _guess_stress_smart
    from noah.voice_engine import BlueMouth, _num_word

    bm = BlueMouth()
    g = RuG2P()

    def _marked(word: str) -> str:
        wy = _restore_yo(word.lower())
        ch = list(wy)
        if wy in _STRESS_WORDS:
            idx = _STRESS_WORDS[wy]
        elif any(c == "ё" for c in ch):
            idx = next(i for i, c in enumerate(ch) if c == "ё")
        else:
            idx = _guess_stress_smart(wy, ch)
        return "".join(("+" + c if i == idx else c) for i, c in enumerate(ch))

    cases = [
        # Подвижные глаголы во всех лицах и формах
        ("любит", "л+юбит"), ("любят", "л+юбят"), ("ходит", "х+одит"), ("носит", "н+осит"),
        ("смотрит", "см+отрит"), ("держит", "д+ержит"), ("пишет", "п+ишет"), ("скажет", "ск+ажет"),
        ("купит", "к+упит"), ("просит", "пр+осит"), ("бросит", "бр+осит"), ("платит", "пл+атит"),
        ("получит", "пол+учит"), ("положит", "пол+ожит"), ("перепишет", "переп+ишет"), ("вручит", "вруч+ит"),
        ("работаю", "раб+отаю"), ("работают", "раб+отают"), ("слушают", "сл+ушают"),
        # -ия, -ика, -ирование, -итет/-ультет, краткие -ан/-ана, заимствования
        ("химия", "х+имия"), ("линия", "л+иния"), ("история", "ист+ория"), ("станция", "ст+анция"),
        ("инструкция", "инстр+укция"), ("фотография", "фотогр+афия"), ("логика", "л+огика"),
        ("физика", "ф+изика"), ("экономика", "экон+омика"), ("математика", "матем+атика"),
        ("кэширование", "кэш+ирование"), ("тестирование", "тест+ирование"), ("планирование", "план+ирование"),
        ("университет", "университ+ет"), ("факультет", "факульт+ет"), ("кабинет", "кабин+ет"),
        ("приоритет", "приорит+ет"), ("материал", "матери+ал"), ("терминал", "термин+ал"),
        ("аудио", "+аудио"), ("видео", "в+идео"), ("метро", "метр+о"), ("такси", "такс+и"),
        ("браузер", "бр+аузер"), ("менеджер", "м+енеджер"), ("маркетинг", "м+аркетинг"),
        ("написан", "нап+исан"), ("написана", "нап+исана"), ("сделана", "сд+елана"), ("прочитана", "проч+итана"),
        # Сущ. Д.п. на -ану/-ону (не перехватываются -нуть/-ану) и единицы СИ
        ("экрану", "экр+ану"), ("дивану", "див+ану"), ("карману", "карм+ану"),
        ("району", "рай+ону"), ("телефону", "телеф+ону"), ("микрофону", "микроф+ону"),
        ("гигабайт", "гигаб+айт"), ("мегабайт", "мегаб+айт"), ("килобайт", "килоб+айт"),
        ("килограмм", "килогр+амм"), ("километр", "килом+етр"), ("мегагерц", "мегаг+ерц"),
        ("киловатт", "килов+атт"), ("градусов", "гр+адусов"),
        # Прилагательные с ударным окончанием, местоимения, числительные
        ("крутая", "крут+ая"), ("простая", "прост+ая"), ("прямая", "прям+ая"),
        ("смешная", "смешн+ая"), ("остальные", "остальн+ые"), ("дорогая", "дорог+ая"),
        ("она", "он+а"), ("оно", "он+о"), ("они", "он+и"), ("ему", "ем+у"),
        ("одного", "одног+о"), ("шести", "шест+и"), ("двадцати", "двадцат+и"), ("сорока", "сорок+а"), ("четырем", "четыр+ём"),
    ]
    for word, exp in cases:
        assert _marked(word) == exp, f"{word}: got {_marked(word)}, expected {exp}"

    # 11-19 тысяч/миллионов без «тысяча/тысячи»
    assert _num_word(11000) == "одиннадцать тысяч"
    assert _num_word(12000) == "двенадцать тысяч"
    assert _num_word(14000000) == "четырнадцать миллионов"

    # Единый пайплайн: единицы, -5°C, 3.12, сокращения, транслитерация и контекстный омограф «стоит»
    from noah.accents import strip_plus
    prep1 = bm._prepare_text("VRAM 24ГБ, -5°C, Python 3.12, pytest, 12,5% и т.д.")
    assert "гигаб+айт" in prep1 and "гр+адусов" in prep1
    prep1_plain = strip_plus(prep1)
    assert "двадцать четыре гигабайт" in prep1_plain
    assert "минус пять градусов" in prep1_plain
    assert "три и двенадцать" in prep1_plain and "пайтест" in prep1_plain
    assert "двенадцать и пять процентов" in prep1_plain and "и так далее" in prep1_plain
    _, oov1 = g.phonemize(prep1)
    assert not oov1

    prep2 = bm._prepare_text("Это стоит 1500 руб., но он стоит у дома.")
    ipa2, oov2 = g.phonemize(prep2)
    assert not oov2
    assert "stˈoɪt" in ipa2 and "stɐˈit" in ipa2


def test_hardware_device_selectors_and_live_reconfigure(monkeypatch, tmp_path):
    """Пункт 1: выбор GPU/CPU в UI (stt_device, tts_device, num_gpu), живая перестройка и статус железа."""
    import noah.hardware as hwmod
    import noah.llama_server as ls
    import noah.voice_engine as ve
    from noah.core import VoiceService

    # 1. noah/hardware.py: без Voicebox, с device_capabilities и hardware_status_line
    hw_src = (ROOT / "noah" / "hardware.py").read_text(encoding="utf-8")
    assert "Voicebox" not in hw_src
    monkeypatch.setattr(hwmod, "profile", lambda force=False: {
        "gpu_name": "NVIDIA GeForce RTX 4070",
        "gpu_vram_gb": 12.0,
        "ram_gb": 32.0,
        "cpu": "16 ядер / x86_64",
        "disk_free_gb": 120.0,
    })
    monkeypatch.setattr(hwmod.hwprobe, "nvidia_load", lambda: {
        "util_pct": 18.0, "vram_used_mb": 2048.0, "vram_total_mb": 12288.0,
    })
    caps = hwmod.device_capabilities()
    assert caps["gpu_name"] == "NVIDIA GeForce RTX 4070"
    assert caps["gpu_vram_gb"] == 12.0
    status = hwmod.hardware_status_line()
    assert "RTX 4070" in status and "12.0 ГБ VRAM" in status and "ОЗУ: 32 ГБ" in status

    # 2. noah/llama_server.py: проброс brains.local.num_gpu в --n-gpu-layers
    assert ls._gpu_layers_arg(None) == "auto"
    assert ls._gpu_layers_arg(-1) == "auto"
    assert ls._gpu_layers_arg("auto") == "auto"
    assert ls._gpu_layers_arg(0) == "0"
    assert ls._gpu_layers_arg(24) == "24"

    spawned_cmds = []

    class _DummyProc:
        pid = 12345

        def poll(self):
            return None

    monkeypatch.setattr(ls, "find_server_binary", lambda: Path("/tmp/llama-server"))
    monkeypatch.setattr(ls, "_server_help", lambda _b: "")
    monkeypatch.setattr(ls.subprocess, "Popen", lambda cmd, **kw: spawned_cmds.append(cmd) or _DummyProc())
    ls._spawn(Path("model.gguf"), 8080, "127.0.0.1", 4096, n_gpu_layers=24)
    assert "--n-gpu-layers" in spawned_cmds[0]
    idx_ngl = spawned_cmds[0].index("--n-gpu-layers")
    assert spawned_cmds[0][idx_ngl + 1] == "24"

    # ensure_for_config пробрасывает num_gpu из config.json
    model_file = tmp_path / "m.gguf"
    model_file.write_bytes(b"gguf")
    seen_start = {}
    monkeypatch.setattr("noah.config.load", lambda: {
        "brains": {"local": {"enabled": True, "provider": "llamacpp", "port": 8089, "num_ctx": 4096, "num_gpu": 16}}
    })
    monkeypatch.setattr("noah.modelstore.model_path_for_selected", lambda: model_file)
    monkeypatch.setattr("noah.brains.local_catalog.find_running_llama_endpoint", lambda *_: None)
    monkeypatch.setattr(ls, "is_up", lambda port=8080, host="127.0.0.1", timeout=1.5: False)
    monkeypatch.setattr(ls, "start", lambda p, port=8080, host="127.0.0.1", ctx=4096, n_gpu_layers=None: seen_start.update({"ngl": n_gpu_layers}))
    res = ls.ensure_for_config()
    assert res["started"] is True
    assert ls._managed_thread is not None
    ls._managed_thread.join(timeout=2)
    assert seen_start["ngl"] == 16

    # 3. noah/voice_engine.py: BlueMouth/LocalEars.set_device и Engine.reconfigure
    mouth = ve.BlueMouth(voice="maya", device="auto")
    mouth._tts = object()
    mouth._style = object()
    mouth._loaded_voice = "maya"
    assert mouth.set_device("auto") is False
    assert mouth.set_device("cuda") is True
    assert mouth.device == "cuda"
    assert mouth._tts is None and mouth._style is None and mouth._loaded_voice is None
    assert mouth.set_device("invalid") is True and mouth.device == "auto"

    ears = ve.LocalEars(model="small", device="auto", use_gigaam=True)
    ears._m = object()
    ears._gigaam = object()
    assert ears.set_device("auto") is False
    assert ears.set_device("dml") is True
    assert ears.device == "dml"
    assert ears._m is None and ears._gigaam is None

    eng = ve.Engine()
    eng.ears = ears
    eng.mouth = mouth
    reconf = eng.reconfigure({
        "voice": {
            "language": "ru",
            "stt_device": "cpu",
            "tts_device": "cpu",
            "stt_model": "base",
            "stt_gigaam": False,
            "tts_voice": "adam",
            "voice_speed": 1.1,
        }
    })
    assert reconf["ears_changed"] is True
    assert reconf["mouth_changed"] is True
    assert eng.ears.device == "cpu" and eng.mouth.device == "cpu"
    assert eng.mouth.voice == "adam" and eng.mouth.speed == 1.1
    assert "[cpu" in eng.status_line()

    # 4. noah/core.py: VoiceService.on_config_updated переконфигурирует ve.ENGINE
    reconf_calls = []
    monkeypatch.setattr(ve.ENGINE, "reconfigure", lambda cfg: reconf_calls.append(cfg) or {})
    monkeypatch.setattr("noah.config.load", lambda: {
        "voice": {"wake_enabled": False, "stt_device": "cuda"},
        "ui": {},
    })
    vs = VoiceService({"voice": {"wake_enabled": False, "stt_device": "cpu"}, "ui": {}}, lambda _m: None)
    vs._built = True
    vs.on_config_updated()
    assert len(reconf_calls) == 1 and reconf_calls[0]["voice"]["stt_device"] == "cuda"

    # 5. noah/ui/panel.py: CRLF, виджеты stt_device / tts_device / num_gpu / lbl_hw_status и автосохранение
    raw = (ROOT / "noah" / "ui" / "panel.py").read_bytes()
    assert b"\r\n" in raw and (raw.count(b"\n") == raw.count(b"\r\n"))
    from tests.panel_source import panel_implementation_source
    src = panel_implementation_source()
    for token in (
        "self.cmb_num_gpu",
        "self.cmb_stt_device",
        "self.cmb_tts_device",
        "self.lbl_hw_status",
        "self.btn_hw_refresh",
        "hw_status_ready = Signal(str)",
        "def _selected_num_gpu",
        "def _refresh_hw_status",
        "def _apply_hw_status",
        'cfg["brains"]["local"]["num_gpu"] = self._selected_num_gpu()',
        '_v["stt_device"] = str(self.cmb_stt_device.currentData() or "auto")',
        '_v["tts_device"] = str(self.cmb_tts_device.currentData() or "auto")',
        "ve.ENGINE.reconfigure(cfg)",
    ):
        assert token in src, f"В panel.py отсутствует {token!r}"


def test_brain_warmup_voice_channel_clean_speech_and_stream_step(monkeypatch, tmp_path):
    """Пункт 2: автоподбор LLM по VRAM, прогрев мозга, голосовой промпт и чистый поток речи."""
    import noah.hardware as hwmod
    from noah.brains import Router
    from noah.brains.ollama_local import OllamaProvider
    from noah.voice import clean_for_speech

    # 1. Автоподбор параметров локального LLM под реальную VRAM
    rec_cpu = hwmod.recommend_local_llm_settings("qwen3:4b", prof={"gpu_name": None, "gpu_vram_gb": 0.0, "ram_gb": 16.0})
    assert rec_cpu["mode"] == "cpu" and rec_cpu["num_gpu"] == 0

    rec_gpu = hwmod.recommend_local_llm_settings("qwen3:4b", prof={"gpu_name": "RTX 4070", "gpu_vram_gb": 12.0, "ram_gb": 32.0})
    assert rec_gpu["mode"] == "gpu" and rec_gpu["num_gpu"] == -1 and rec_gpu["num_ctx"] == 8192

    rec_hyb = hwmod.recommend_local_llm_settings("qwen3:8b", prof={"gpu_name": "GTX 1650", "gpu_vram_gb": 4.0, "ram_gb": 16.0})
    assert rec_hyb["mode"] == "hybrid" and 6 <= rec_hyb["num_gpu"] <= 28

    # 2. OllamaProvider.warmup() учитывает num_gpu и отключает think для qwen3; Router.warmup_async()
    seen_payloads = []
    prov = OllamaProvider("http://127.0.0.1:11434", "qwen3:4b", num_ctx=4096, fast=True, num_gpu=0)
    monkeypatch.setattr(prov, "_post", lambda pl, timeout=None: seen_payloads.append(pl) or {})
    prov.warmup()
    assert len(seen_payloads) == 1
    assert seen_payloads[0]["options"]["num_gpu"] == 0
    assert seen_payloads[0]["think"] is False

    router = Router({"local": {"enabled": True, "provider": "ollama", "model": "qwen3:4b", "num_gpu": 16},
                     "roles": {"selfdev": "llama3:8b"}})
    role_prov = router._local_for_role("selfdev")
    assert role_prov is not None and role_prov.num_gpu == 16

    warmed = []
    monkeypatch.setattr(router, "warmup", lambda: warmed.append(True))
    th = router.warmup_async()
    assert th is not None
    th.join(timeout=2)
    assert warmed == [True]

    # 3. NoahCore при channel="voice" вставляет инструкцию живой речи
    core_dir = tmp_path / "core_voice"
    core_dir.mkdir(parents=True, exist_ok=True)
    core, _bus, _cfgmod = _make_core(core_dir, monkeypatch)
    try:
        captured_msgs = []
        monkeypatch.setattr(core, "_do_chat", lambda msgs, **kw: captured_msgs.append(list(msgs)) or {"role": "assistant", "content": "Готово."})
        core.handle_message({"type": "chat", "content": "Как обновить пакет?", "channel": "voice"})
        assert captured_msgs
        sys_txt = "\n".join(str(m.get("content", "")) for m in captured_msgs[0] if m.get("role") == "system")
        assert "Запрос задан голосом" in sys_txt

        captured_msgs.clear()
        core.handle_message({"type": "chat", "content": "Привет, расскажи анекдот"})
        sys_txt_text = "\n".join(str(m.get("content", "")) for m in captured_msgs[0] if m.get("role") == "system")
        assert "Запрос задан голосом" not in sys_txt_text
    finally:
        core.stop()

    # 4. clean_for_speech: код, Markdown-ссылки, длинные URL и таблицы не уходят в рот
    dirty = (
        "Вот [репозиторий Ноя](https://github.com/hanoric11-ops/Noah/issues/12) "
        "и ссылка https://docs.python.org/3/library/re.html.\n"
        "| Имя | Значение |\n| --- | --- |\n| Статус | ОК |\n"
        "```python\nprint('secret syntax')\n```\n"
        "Запусти `pytest` — всё готово!"
    )
    cleaned = clean_for_speech(dirty)
    assert "print(" not in cleaned and "secret syntax" not in cleaned
    assert "https://" not in cleaned and "issues/12" not in cleaned and "library/re.html" not in cleaned
    assert "репозиторий Ноя" in cleaned and "docs.python.org." in cleaned
    assert "---" not in cleaned and "pytest" in cleaned and "всё готово!" in cleaned
    assert clean_for_speech("```json\n{\"a\": 1}\n```") == ""
    assert clean_for_speech("Смотри <https://github.com/user/repo>.") == "Смотри github.com."

    # 4b. Speaker.stop() вычищает очередь и сбрасывает _last_text
    from noah.voice import Speaker
    sp = Speaker.__new__(Speaker)
    import queue as _qmod
    import threading as _thmod
    sp.enabled = True
    sp._q = _qmod.Queue()
    sp._stop_evt = _thmod.Event()
    sp._abort = _thmod.Event()
    sp._wakeup = _thmod.Event()
    sp._last_text = "Предыдущая фраза"
    sp.say("Первая фраза для очереди", force=True)
    sp.say("Вторая фраза для очереди", force=True)
    assert sp._q.qsize() == 2
    sp.stop()
    assert sp._q.empty() and sp._last_text == ""
    assert sp._stop_evt.is_set() and sp._abort.is_set()

    # 4c. llama_server._proc_lock является RLock (нет self-deadlock при _stop из start)
    import noah.llama_server as lsmod
    assert type(lsmod._proc_lock) is type(_thmod.RLock())
    from tests.panel_source import panel_implementation_source
    panel_src = panel_implementation_source()
    assert "_voice_stream_spoken" in panel_src
    assert 'elif not (prefix_ok and was_spoken) and final_text.strip():' in panel_src

    # 5. next_voice_stream_step из noah.voice: сокращения, списки и пропуск ```...```
    from noah.voice import next_voice_stream_step as step

    # Не режем на 15 сек. и т.д.
    s_abbr = "Загрузка заняла 15 сек. и т.д. Но система уже готова! "
    ch, p1 = step(s_abbr, 0)
    assert ch == "Загрузка заняла 15 сек. и т.д. Но система уже готова!"
    assert p1 == len(s_abbr)

    # Не режем нумерованный список «1. ...»
    s_list = "1. Первый шаг полностью выполнен. "
    ch_l, p_l = step(s_list, 0)
    assert ch_l == "1. Первый шаг полностью выполнен." and p_l == len(s_list)

    # Ждём незакрытый блок кода, затем перепрыгиваем закрытый и читаем дальше
    s_open = "Ок:\n```python\nx = 1"
    ch0, p0 = step(s_open, 0)
    assert ch0 == "" and p0 == 4  # слишком короткий префикс до ``` не зависает
    ch_wait, p_wait = step(s_open, p0)
    assert ch_wait is None and p_wait == p0

    s_intro = "Вот пример:\n```python\nx = 1\n```\nВсё работает отлично! "
    ch_i, pi = step(s_intro, 0)
    assert ch_i == "Вот пример:" and pi == 12
    ch_skip, p_skip = step(s_intro, pi)
    assert ch_skip == "" and p_skip > pi
    ch_after, p_after = step(s_intro, p_skip)
    assert ch_after == "Всё работает отлично!" and p_after == len(s_intro)


def test_airi_avatar_liveness_and_panel_v037_hooks():
    """Блок A+B (v0.37): живая мимика аватара + контролы личности в panel.py + строгий CRLF."""
    import sys
    import types

    # Стаб PySide6 для проверки логики noah.ui.avatar без установленного PySide6
    saved = {k: sys.modules.get(k) for k in list(sys.modules) if k.startswith("PySide6")}
    try:
        ps_mod = types.ModuleType("PySide6")
        qt_core = types.ModuleType("PySide6.QtCore")
        qt_gui = types.ModuleType("PySide6.QtGui")
        qt_widgets = types.ModuleType("PySide6.QtWidgets")

        class _Qt:
            FramelessWindowHint = 1
            WindowStaysOnTopHint = 2
            Tool = 4
            WindowTransparentForInput = 8
            TranslucentBackground = 16
            WA_TranslucentBackground = 32
            NoPen = 64
            Antialiasing = 128
            SmoothPixmapTransform = 256

        class _Sig:
            def __init__(self, *_a):
                pass

            def emit(self, *_a):
                pass

            def connect(self, *_a):
                pass

        class _Timer:
            def __init__(self, *_a, **_k):
                self.timeout = types.SimpleNamespace(connect=lambda _fn: None)

            def start(self, *_a):
                pass

            def stop(self):
                pass

        class _Region:
            Ellipse = 1

            def __init__(self, *_a):
                pass

            def __or__(self, _other):
                return self

        class _Widget:
            def __init__(self, *_a, **_k):
                self._w = 100
                self._h = 100

            def setWindowFlags(self, *_a):
                pass

            def setAttribute(self, *_a):
                pass

            def setFixedSize(self, w, h):
                self._w, self._h = w, h

            def width(self):
                return self._w

            def height(self):
                return self._h

            def clearMask(self):
                pass

            def setMask(self, *_a):
                pass

            def setToolTip(self, *_a):
                pass

            def update(self):
                pass

            def hide(self):
                pass

            def show(self):
                pass

        qt_core.Qt = _Qt
        qt_core.QPoint = lambda x=0, y=0: (x, y)
        qt_core.QPointF = lambda x=0, y=0: (x, y)
        qt_core.QRectF = lambda *a: a
        qt_core.QTimer = _Timer
        qt_core.Signal = _Sig
        qt_gui.QColor = lambda *a: a
        qt_gui.QFont = lambda *a: a
        qt_gui.QPainter = object
        qt_gui.QPen = lambda *a: a
        qt_gui.QBrush = lambda *a: a
        qt_gui.QLinearGradient = object
        qt_gui.QPainterPath = object
        qt_gui.QRegion = _Region
        qt_gui.QPixmap = object
        qt_gui.QRadialGradient = object
        qt_widgets.QWidget = _Widget
        qt_widgets.QMenu = object
        qt_widgets.QApplication = object

        ps_mod.QtCore = qt_core
        ps_mod.QtGui = qt_gui
        ps_mod.QtWidgets = qt_widgets
        sys.modules["PySide6"] = ps_mod
        sys.modules["PySide6.QtCore"] = qt_core
        sys.modules["PySide6.QtGui"] = qt_gui
        sys.modules["PySide6.QtWidgets"] = qt_widgets
        sys.modules.pop("noah.ui.avatar", None)

        import time as _time
        import noah.ui.avatar as av_mod
        assert "listening" in av_mod.STATE_COLORS
        assert {"neutral", "happy", "curious", "focused", "alert"} <= set(av_mod.VALID_EMOTIONS)

        av = av_mod.Avatar(size=100)
        assert av.emotion == "neutral" and av.speaking is False

        av.set_state("thinking")
        assert av.emotion == "curious"
        av.set_state("acting")
        assert av.emotion == "focused"
        av.set_state("listening")
        assert av.state == "listening" and av.emotion == "alert"

        av.set_emotion("happy", duration_s=5.0)
        assert av.emotion == "happy"

        t_now = _time.time()
        av.set_speaking(True, level=0.8)
        for i in range(1, 9):
            av._step_liveness(t_now + i * 0.04)
        snap = av.animation_snapshot()
        assert snap["speaking"] is True
        assert snap["mouth"] > 0.25
        assert 0.0 <= snap["blink"] <= 1.0

        av.set_speaking(False)
        for i in range(1, 25):
            av._step_liveness(t_now + 0.4 + i * 0.05)
        assert av.animation_snapshot()["mouth"] < 0.05
    finally:
        sys.modules.pop("noah.ui.avatar", None)
        for k in list(sys.modules):
            if k.startswith("PySide6"):
                sys.modules.pop(k, None)
        for k, v in saved.items():
            if v is not None:
                sys.modules[k] = v

    # Проверка контракта panel.py (строгий CRLF + UI личности + mouth_busy)
    panel_bytes = (ROOT / "noah" / "ui" / "panel.py").read_bytes()
    assert panel_bytes.count(b"\n") == panel_bytes.count(b"\r\n"), "panel.py должен иметь строгий CRLF"
    from tests.panel_source import panel_implementation_source
    panel_src = panel_implementation_source()
    for marker in (
        "voice_mouth_busy = Signal(bool)",
        "self.voice_mouth_busy.connect(self._on_mouth_busy)",
        "self.cmb_persona = QComboBox()",
        "self.btn_persona_import",
        "self.btn_persona_off",
        'elif mtype == "persona.list":',
        'elif mtype == "persona.result":',
        "def _on_mouth_busy(self, busy: bool)",
        'self.avatar.set_emotion("happy"',
        'self.avatar.set_state("listening")',
    ):
        assert marker in panel_src, f"Отсутствует в panel.py: {marker}"


def test_gui_bat_and_fixpython_prefer_pyside6_with_qtwebengine():
    gui_raw = (ROOT / "Noah_GUI.bat").read_bytes()
    assert gui_raw.count(b"\n") == gui_raw.count(b"\r\n"), "Noah_GUI.bat должен быть CRLF"
    assert all(b < 128 for b in gui_raw), "Noah_GUI.bat должен быть pure ASCII"
    gui_src = gui_raw.decode("ascii")
    pick_section = gui_src[gui_src.rindex(":pick_tk"):]
    assert "PySide6.QtWebEngineWidgets" in pick_section
    assert "PySide6" in pick_section
    assert pick_section.index("PySide6.QtWebEngineWidgets") < pick_section.index("import PySide6\"")
    assert pick_section.index("import PySide6\"") < pick_section.index("import tkinter\"")

    fix_raw = (ROOT / "Noah_FixPython.bat").read_bytes()
    assert fix_raw.count(b"\n") == fix_raw.count(b"\r\n"), "Noah_FixPython.bat должен быть CRLF"
    assert all(b < 128 for b in fix_raw), "Noah_FixPython.bat должен быть pure ASCII"
    fix_src = fix_raw.decode("ascii")
    assert "PySide6-Addons>=6.6" in fix_src
    assert "PySide6.QtWebEngineWidgets" in fix_src
    assert "requirements.txt" in fix_src

    req = (ROOT / "requirements.txt").read_text(encoding="utf-8")
    assert "PySide6>=6.6" in req and "PySide6-Addons>=6.6" in req

    hw_wf = (ROOT / ".github" / "workflows" / "hardware-verify.yml").read_text(encoding="utf-8")
    assert "PySide6-Addons" in hw_wf
    assert "PySide6-Essentials" not in hw_wf

    for script in ("scripts/verify_hardware.py", "scripts/swarm_pass1_ui.py", "scripts/swarm_pass3_fuzz.py"):
        stxt = (ROOT / script).read_text(encoding="utf-8")
        assert "AA_ShareOpenGLContexts" in stxt, f"{script} должен выставлять AA_ShareOpenGLContexts"


def test_core_stop_joins_serve_thread_and_skips_gigaam_dl(monkeypatch, tmp_path):
    import queue as _q
    import threading
    import time as _time
    import noah.voice_engine as ve
    from noah.core import NoahCore
    from noah.personal import PersonalStore

    monkeypatch.setenv("NOAH_SKIP_AUTO_DOWNLOAD", "1")
    ve._GIGAAM_WARM_STARTED.clear()
    assert ve._bg_start_gigaam_warm(ve.LocalEars()) is False

    store = PersonalStore(tmp_path / "personal.db")
    core = object.__new__(NoahCore)
    core._stopped = False
    core._inbox = _q.Queue()
    core._bus = None
    core._bus_workers_lock = threading.Lock()
    core._bus_workers = set()
    core._personal = store
    core._reminders = None
    core._scoped_mem = None
    core._mind = None
    core._fileindex = None
    core._screenwatcher = None
    core._supervisor_proc = None
    core._journal_file = None
    core.cancel_chat = lambda: None

    finished = threading.Event()

    def _fake_serve():
        while not getattr(core, "_stopped", False):
            item = core._inbox.get(timeout=0.5)
            if item is None or getattr(core, "_stopped", False):
                break
        store.projects_list()
        finished.set()

    core._serve_thread = threading.Thread(target=_fake_serve, daemon=True)
    core._serve_thread.start()
    _time.sleep(0.05)
    core.stop()
    assert finished.is_set(), "core.stop() должен дождаться завершения _serve_thread перед close()"













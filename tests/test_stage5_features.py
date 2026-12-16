"""Тесты Этапа 5 (пп. 5.1–5.3):
- 5.1: офлайн-3D аватар (Three.js + three-vrm, Web3DAssetServer, custom .vrm,
  QtWebEngine/QPainter fallback, привязка к профилям, PyInstaller hooks);
- 5.2: живой голос (порог сегментации VAD, авто-эмоции -> аватар, Qwen3 setup check
  + Blue TTS fallback, VoiceLatencyProfiler, контракты panel/core);
- 5.3: индекс поиска по диалогам с профильной изоляцией, MemoryConsolidator,
  EvolutionWorktree + safe_test_supervisor, triad_review, чекпоинты и UpdateRecovery.
"""
from __future__ import annotations

import inspect
import json
import sys
import types
import urllib.error
import urllib.request
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _http_get(url: str) -> tuple[int, str, bytes]:
    try:
        with urllib.request.urlopen(url, timeout=5) as r:
            return r.status, r.headers.get("Content-Type", ""), r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.headers.get("Content-Type", ""), e.read()


# ================================================================== 5.1 Web3D
def test_stage51_web3d_bundle_offline_assets():
    from noah.ui import avatar_lib as alib

    wdir = alib.web3d_dir()
    assert wdir.is_dir()
    assert alib.web3d_ready() is True

    required = [
        wdir / "index.html",
        wdir / "scene.js",
        wdir / "vendor" / "LICENSES.txt",
        wdir / "vendor" / "three.module.js",
        wdir / "vendor" / "three.core.js",
        wdir / "vendor" / "jsm" / "loaders" / "GLTFLoader.js",
        wdir / "vendor" / "jsm" / "utils" / "BufferGeometryUtils.js",
        wdir / "vendor" / "jsm" / "utils" / "SkeletonUtils.js",
        wdir / "vendor" / "three-vrm.module.min.js",
    ]
    for fp in required:
        assert fp.is_file() and fp.stat().st_size > 100, f"missing asset: {fp}"

    html = (wdir / "index.html").read_text(encoding="utf-8")
    scene = (wdir / "scene.js").read_text(encoding="utf-8")
    assert '"three"' in html and '"@pixiv/three-vrm"' in html
    assert "NoahAvatarAPI" in scene
    for bad in ("https://cdn.", "unpkg.com", "jsdelivr.net"):
        assert bad not in html
        assert bad not in scene

    keys = {m["style"] for m in alib.list_models()}
    assert {"android", "aria-3d"}.issubset(keys)
    assert alib.is_builtin("aria-3d") is True


def test_stage51_web3d_asset_server_and_custom_vrm(tmp_path, monkeypatch):
    from noah.ui import avatar_lib as alib

    monkeypatch.setattr(alib, "AVATARS_DIR", tmp_path / "avatars")
    monkeypatch.setattr(alib, "MANIFEST_FILE", tmp_path / "avatars" / "manifest.json")

    vrm_src = tmp_path / "aria_model.vrm"
    vrm_src.write_bytes(b"glTF" + b"\x00" * 16_000)
    entry = alib.register_custom(vrm_src, name="Aria VRM")
    assert entry["style"] == "aria-vrm"
    assert entry["format"] == "vrm"
    assert alib.style_ready("aria-vrm") is True
    mp = alib.resolve_3d_model_path("aria-vrm")
    assert mp is not None and mp.suffix.lower() == ".vrm"

    srv = alib.Web3DAssetServer(alib.web3d_dir(), models_root=alib.AVATARS_DIR)
    try:
        port = srv.start()
        assert port > 0

        # WebEngine may request many local assets concurrently. Ensure this
        # server does not retain one ThreadingHTTPServer worker per keep-alive
        # socket (a native Windows failure observed in user crash logs).
        import http.client
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=3)
        conn.request("GET", "/index.html", headers={"Connection": "keep-alive"})
        response = conn.getresponse()
        assert response.status == 200
        response.read()
        assert response.will_close is True
        conn.close()

        code, ctype, body = _http_get(f"http://127.0.0.1:{port}/index.html")
        assert code == 200 and "text/html" in ctype
        assert b"NoahAvatarAPI" in body or b"scene.js" in body

        code_js, ctype_js, _ = _http_get(f"http://127.0.0.1:{port}/scene.js")
        assert code_js == 200 and "javascript" in ctype_js

        murl = srv.model_url_for_path(mp)
        assert "/models/" in murl
        code_m, ctype_m, body_m = _http_get(murl)
        assert code_m == 200 and body_m.startswith(b"glTF")
        assert "gltf-binary" in ctype_m

        # Блокировка traversal и запрещённых расширений
        code_trav, _, _ = _http_get(f"http://127.0.0.1:{port}/../../etc/passwd")
        assert code_trav in (403, 404)
        secret_txt = alib.AVATARS_DIR / "secret.txt"
        secret_txt.parent.mkdir(parents=True, exist_ok=True)
        secret_txt.write_text("nope", encoding="utf-8")
        code_ext, _, _ = _http_get(f"http://127.0.0.1:{port}/models/secret.txt")
        assert code_ext in (403, 404)
    finally:
        srv.stop()


def test_stage51_profile_avatar_binding_and_config_defaults():
    from noah import config as ncfg
    from noah.ui import avatar_lib as alib

    assert ncfg.DEFAULTS["ui"]["avatar_renderer"] == "auto"
    raw_cfg = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
    assert raw_cfg["ui"]["avatar_renderer"] == "auto"

    cfg = {"ui": {"avatar_style": "android"}, "profiles": {"active": "work", "data": {}}}
    alib.bind_profile_avatar(cfg, "work", "aria-3d")
    assert alib.profile_avatar_style(cfg, "work") == "aria-3d"
    assert alib.profile_avatar_style(cfg, "default") == "android"

    spec = (ROOT / "scripts" / "build_exe.py").read_text(encoding="utf-8")
    assert "noah/ui/web3d" in spec
    assert "PySide6.QtWebEngineWidgets" in spec
    assert "noah.actions.voice_studio" in spec


def test_stage5_portable_pack_includes_web3d_and_relay(tmp_path):
    import zipfile
    from scripts import prepare_release as pr

    zpath, sums_path, cnt = pr.pack_portable_release(out_dir=tmp_path)
    assert zpath.is_file() and sums_path.is_file() and cnt >= 250
    with zipfile.ZipFile(zpath, "r") as zf:
        names = set(zf.namelist())
    assert any(n.endswith("/noah/ui/web3d/index.html") for n in names)
    assert any(n.endswith("/noah/ui/web3d/vendor/three-vrm.module.min.js") for n in names)
    assert any(n.endswith("/relay/noah_relay.py") for n in names)


def test_stage51_avatar_widget_fallback_without_webengine():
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
                self._w, self._h = 150, 150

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

        import noah.ui.avatar as av_mod

        assert av_mod._HAS_WEBENGINE is False
        av = av_mod.Avatar(size=150, fps=20, renderer="web3d")
        assert av.renderer_mode() == "qpainter"
        assert av.set_style("aria-3d") is True
        av.set_emotion("happy")
        assert av._emotion == "happy"
        av.set_speaking(True)
        assert av._speaking is True
        av.shutdown_web3d()
    finally:
        sys.modules.pop("noah.ui.avatar", None)
        for k in list(sys.modules):
            if k.startswith("PySide6"):
                sys.modules.pop(k, None)
        for k, v in saved.items():
            if v is not None:
                sys.modules[k] = v


# ================================================================== 5.2 Voice
def test_stage52_emotions_latency_profiler_and_qwen3_setup(tmp_path, monkeypatch):
    from noah import config as ncfg
    from noah import paths as npaths
    from noah import voice_director as vd
    from noah.actions.voice_studio import voice_studio

    monkeypatch.setenv("NOAH_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setattr(npaths, "_DATA_OVERRIDE", None, raising=False)

    assert ncfg.DEFAULTS["voice"]["seg_silence_s"] == 0.95
    assert ncfg.DEFAULTS["voice"]["qwen3_enabled"] is False
    raw_cfg = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
    assert raw_cfg["voice"]["seg_silence_s"] == 0.95

    assert vd.emotion_to_avatar("joy") == "happy"
    assert vd.emotion_to_avatar("serious") == "focused"
    assert vd.emotion_to_avatar("whisper") == "alert"
    assert vd.detect_emotion_hint("Критическая ошибка диска!") == "serious"
    assert vd.detect_emotion_hint("Поздравляю, задача выполнена успешно!") == "joy"

    segs = vd.parse_speech_script(
        "Отлично, задача завершена! [calm] Теперь проверим детали.",
        auto_emotion=True,
    )
    assert len(segs) == 2
    assert segs[0].emotion == "joy"
    assert segs[1].emotion == "calm"

    prof = vd.VoiceLatencyProfiler(maxlen=5)
    t = 100.0
    prof.begin_turn("t1", ts=t)
    prof.mark("stt_done", ts=t + 0.12)
    prof.mark("llm_start", ts=t + 0.13)
    prof.mark("llm_first_token", ts=t + 0.35)
    prof.mark("tts_start", ts=t + 0.36)
    prof.mark("first_audio", ts=t + 0.48)
    s = prof.summary()
    assert s["samples"] == 1
    last = s["last"]
    assert abs(last["stt_ms"] - 120.0) < 1.0
    assert abs(last["llm_ttft_ms"] - 220.0) < 1.0
    assert abs(last["tts_synth_ms"] - 120.0) < 1.0
    assert abs(last["e2e_first_audio_ms"] - 480.0) < 1.0
    assert "TTFT" in prof.format_report() or "LLM" in prof.format_report()

    studio = vd.Qwen3TTSStudio(data_dir=tmp_path)
    chk = studio.check_qwen3_setup()
    assert isinstance(chk, dict)
    assert "ready" in chk and "missing" in chk and "steps" in chk and "status" in chk

    fb = studio.synthesize_or_fallback("Проверка фолбэка", profile_name="missing")
    assert fb["engine"] == "blue-tts-fallback"

    res_chk = json.loads(voice_studio(action="setup_check"))
    assert "steps" in res_chk and "status" in res_chk
    res_lat = json.loads(voice_studio(action="latency_report"))
    assert "summary" in res_lat and "report" in res_lat


def test_stage52_speaker_emotion_and_bus_contracts():
    from noah import voice as nv
    from noah import wake as nw

    sig = inspect.signature(nv.Speaker.__init__)
    assert "on_emotion" in sig.parameters
    voice_src = (ROOT / "noah" / "voice.py").read_text(encoding="utf-8")
    assert "auto_emotion=True" in voice_src

    listener = nw.WakeListener(on_command=lambda _t: None)
    assert abs(float(getattr(listener, "_seg_silence_s", 0.95)) - 0.95) < 0.5

    bus_src = (ROOT / "noah" / "core_bus.py").read_text(encoding="utf-8")
    from tests.panel_source import panel_implementation_source
    panel_src = panel_implementation_source()
    for mtype in ("voice.latency_report", "voice.qwen3_status"):
        assert mtype in bus_src
        assert mtype in panel_src
    assert "voice_avatar_emotion" in panel_src


# ================================================================== 5.3 Mind
def test_stage53_dialogue_search_and_memory_consolidator(tmp_path):
    from noah.memory import Memory
    from noah.mind.memory import KnowledgeStore, MemoryConsolidator

    mem = Memory(str(tmp_path / "memory.db"), profile="alice")
    try:
        mem.add("user", "Мы обсуждали рецепт неаполитанской пиццы на закваске", session="s1")
        mem.add("assistant", "Запомнил: тесто созревает 24 часа", session="s1")

        mem_bob = Memory(str(tmp_path / "memory.db"), profile="bob")
        try:
            mem_bob.add("user", "Боб чинит тормоза велосипеда", session="s2")
            hits_alice = mem.search_dialogues("рецепт пиццу", limit=5)
            assert len(hits_alice) >= 1
            assert any("пиццы" in h["content"] for h in hits_alice)
            assert not any("велосипед" in h["content"] for h in hits_alice)

            hits_bob = mem_bob.search_dialogues("пицца", limit=5)
            assert hits_bob == []
        finally:
            mem_bob.close()

        ks = KnowledgeStore(tmp_path / "mind_mem.db", profile="alice")
        try:
            ks.remember("Алиса любит крепкий чёрный кофе по утрам", topic="привычки")
            ks.remember("Алиса любит крепкий чёрный кофе по утрам каждый день", topic="привычки")
            cons = MemoryConsolidator(similarity_threshold=0.65)
            rep = cons.consolidate(ks, dialogue_memory=mem)
            assert rep["status"] == "ok"
            assert rep["merged"] >= 1
            assert len(ks.notes()) >= 1
            assert len(ks.reflections()) >= 1
        finally:
            ks.close()
    finally:
        mem.close()


def test_stage53_worktree_supervisor_triad_checkpoints_and_recovery(tmp_path, monkeypatch):
    from noah.actions import sandbox as sb
    from noah.mind import Mind
    from noah.mind.evolution import UpdateRecovery, triad_review

    monkeypatch.setattr(sb, "_sandbox_dir", lambda: tmp_path / "sandbox")

    with sb.EvolutionWorktree(repo_root=ROOT) as wt:
        with pytest.raises(PermissionError):
            wt.create({"noah/supervisor.py": "# hack"})
        with pytest.raises(ValueError):
            wt.create({"../outside.py": "x"})

        wpath = wt.create({"noah/_stage5_probe.py": "STAGE5_PROBE = 42\n"})
        assert (wpath / "noah" / "_stage5_probe.py").is_file()
        ok_res = sb.safe_test_supervisor(
            wpath,
            changed_files=["noah/_stage5_probe.py"],
            run_selftest=True,
            timeout=60,
        )
        assert ok_res["ok"] is True

        (wpath / "noah" / "_stage5_probe.py").write_text("def broken(:\n", encoding="utf-8")
        bad_res = sb.safe_test_supervisor(
            wpath,
            changed_files=["noah/_stage5_probe.py"],
            run_selftest=False,
        )
        assert bad_res["ok"] is False
        assert bad_res["stage"] == "py_compile"
    assert not wt.wt_dir.exists()

    assert triad_review({"noah/x.py": "def ok():\n    return 1\n"})["verdict"] == "approve"
    assert triad_review({"noah/supervisor.py": "pass"})["verdict"] == "block"
    assert triad_review({"noah/bad.py": "def oops(:\n"})["verdict"] == "block"
    assert triad_review({"noah/ui/panel.py": "a = 1\nb = 2\n"})["verdict"] == "block"

    proj = tmp_path / "mini_repo"
    (proj / "noah").mkdir(parents=True)
    target = proj / "noah" / "mod.py"
    target.write_text("VERSION = 1\n", encoding="utf-8")

    mind = Mind(data_dir=tmp_path / "mind_data", profile="default")
    try:
        mind.evolution.base_dir = proj
        cp = mind.evolution.create_checkpoint(label="before-update", files=["noah/mod.py"])
        assert cp["id"]
        target.write_text("VERSION = 999  # broken\n", encoding="utf-8")

        rec = UpdateRecovery(mind.evolution)
        rec.mark_update_begin(cp["id"], label="test-update")
        b1 = rec.startup_begin_boot(max_failures=2)
        assert b1["status"] == "watching" and b1["boot_attempts"] == 1
        b2 = rec.startup_begin_boot(max_failures=2)
        assert b2["status"] == "watching" and b2["boot_attempts"] == 2
        b3 = rec.startup_begin_boot(max_failures=2)
        assert b3["status"] == "recovered" and b3["recovered"] is True
        assert target.read_text(encoding="utf-8") == "VERSION = 1\n"

        cps = mind.mind_action("checkpoints")
        assert cps["status"] == "ok" and len(cps["items"]) >= 1
        r_st = mind.mind_action("recovery_status")
        assert r_st["status"] == "ok"
        t_v = mind.mind_action(
            "triad_verify",
            patch_files={"noah/supervisor.py": "x"},
            run_sandbox=False,
        )
        assert t_v["status"] == "ok" and t_v["triad"]["verdict"] == "block"
    finally:
        mind.close()


def test_stage5_avatar_shutdown_and_emotion_decay_contract(tmp_path):
    src = (ROOT / "noah" / "ui" / "avatar.py").read_text(encoding="utf-8")
    assert "self._web_view = None" in src
    assert "self._web_overlay = None" in src
    assert "self._push_web3d_emotion()" in src

    import sys as _sys
    if str(ROOT / "scripts") not in _sys.path:
        _sys.path.insert(0, str(ROOT / "scripts"))
    import verify_hardware as vh
    lines = []
    art = tmp_path / "art"
    art.mkdir(parents=True, exist_ok=True)
    assert vh.check_stage5_subsystems(lines, tmp_path / "hw", art) is True

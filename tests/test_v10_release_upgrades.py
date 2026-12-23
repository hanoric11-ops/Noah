"""Контрактные и регрессионные тесты апгрейда Ной до версии 1.0."""
from __future__ import annotations

import sys
import time
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def test_i18n_seven_languages_complete():
    from noah.i18n.strings import STRINGS

    expected = {"ru", "en", "de", "fr", "es", "uk", "kk"}
    assert expected <= set(STRINGS.keys())
    base_keys = set(STRINGS["ru"].keys())
    for lang in expected:
        lang_map = STRINGS[lang]
        missing = base_keys - set(lang_map.keys())
        assert not missing, f"В локализации {lang!r} не хватает ключей: {sorted(missing)}"
        empty = [k for k in base_keys if not str(lang_map[k]).strip()]
        assert not empty, f"В локализации {lang!r} пустые ключи: {empty}"


def test_panel_v10_contracts_and_crlf():
    panel_p = ROOT / "noah" / "ui" / "panel.py"
    raw = panel_p.read_bytes()
    assert raw.count(b"\r\n") == raw.count(b"\n"), "noah/ui/panel.py должен иметь строгий CRLF"

    from tests.panel_source import panel_implementation_source
    text = panel_implementation_source()
    # Лимит токенов ответа по умолчанию поднят с 512 до 3072
    assert '.get("num_predict", 3072)' in text
    assert "np_ if np_ > 0 else 3072" in text
    # Горячие клавиши и QFileDialog pickers
    for sc in ('"Ctrl+1"', '"Ctrl+2"', '"Ctrl+3"', '"Ctrl+,"', '"Ctrl+Shift+M"'):
        assert sc in text, f"Отсутствует шорткат {sc}"
    assert "def _browse_into(" in text
    assert "QFileDialog.getOpenFileName" in text
    assert "QFileDialog.getExistingDirectory" in text
    # Новые действия 7 тяжёлых разделов и привязки i18n
    for marker in (
        "def _reg_i18n(",
        "studio.chapters",
        '"movie"',
        '"text"',
        "appgen_theme",
        "appgen_apps_list",
        "appgen_open_url_btn",
        "_open_archmap_svg",
        "ed_sec_url",
        "ed_sec_audit_path",
        "btn_sec_clean_leftovers",
        "auto_rule_trig",
        "sa_doc_path",
        '"browser_search"',
        "mp_review_use_llm",
        '"dry_run": dr',
    ):
        assert marker in text, f"Отсутствует UI-маркер 1.0: {marker}"


def test_core_v10_heavy_section_handlers(tmp_path, monkeypatch):
    from noah.core import _process_bus_message
    import noah.actions.studio as st_mod
    import noah.actions.security_audit as sec_mod
    import noah.actions.cleanup as cln_mod
    import noah.actions.code_review as cr_mod
    import noah.actions.browser_use as bu_mod
    import noah.mind.finetune as ft_mod

    class _Bus:
        def __init__(self):
            self.sent = []

        def send(self, msg):
            self.sent.append(msg)

    class _Core:
        _config = {"remote": {"port": 8800}}
        _mind = None

        def _get_fileindex(self):
            raise RuntimeError("unused")

        def reload_runtime_config(self):
            pass

    monkeypatch.setattr(st_mod, "studio_text", lambda prompt="", max_words=600: f"TEXT:{prompt}:{max_words}")
    monkeypatch.setattr(st_mod, "studio_movie", lambda prompt="", script="": f"MOVIE:{prompt}:{script}")
    monkeypatch.setattr(sec_mod, "check_url", lambda url="": f"URL_OK:{url}")
    monkeypatch.setattr(sec_mod, "reverse_audit", lambda path="": f"FILE_OK:{path}")
    monkeypatch.setattr(cln_mod, "cleanup_leftovers_scan", lambda *a, **k: "LEFTOVERS_REPORT")
    monkeypatch.setattr(
        cln_mod,
        "find_leftover_tails",
        lambda *a, **k: [{"kind": "dir", "path": str(tmp_path / "stale_app")}],
    )
    monkeypatch.setattr(bu_mod, "browser_search", lambda task="": f"BROWSER:{task}")
    monkeypatch.setattr(cr_mod, "code_review_gate", lambda path="", use_llm=False: f"REVIEW:{path}:{use_llm}")
    monkeypatch.setattr(
        ft_mod,
        "export_sft_dataset",
        lambda include_journal=True, unlimited=False: {
            "format": "jsonl",
            "accepted": 4,
            "candidates": 5,
            "dropped_dlp": 0,
            "dropped_short": 1,
            "dataset_path": str(tmp_path / "ds.jsonl"),
            "script_path": str(tmp_path / "train_unsloth.py"),
            "plan": {"export_gguf": str(tmp_path / "m.gguf"), "est_peak_vram_gb": 4.2},
        },
    )

    bus = _Bus()
    core = _Core()

    _process_bus_message(core, bus, {"type": "studio.action", "action": "text", "prompt": "poem"})
    assert bus.sent[-1]["type"] == "studio.result"
    assert bus.sent[-1]["message"] == "TEXT:poem:600"

    _process_bus_message(core, bus, {"type": "studio.action", "action": "movie", "prompt": "noir", "script": "scene1"})
    assert bus.sent[-1]["message"] == "MOVIE:noir:scene1"

    _process_bus_message(core, bus, {"type": "security.action", "action": "audit_url", "url": "https://example.org"})
    assert bus.sent[-1]["message"] == "URL_OK:https://example.org"

    _process_bus_message(core, bus, {"type": "security.action", "action": "audit_file", "path": "x.exe"})
    assert bus.sent[-1]["message"] == "FILE_OK:x.exe"

    _process_bus_message(core, bus, {"type": "security.action", "action": "leftovers_scan"})
    assert bus.sent[-1]["leftover_paths"] == [str(tmp_path / "stale_app")]

    _process_bus_message(core, bus, {"type": "automation.action", "action": "office_url"})
    assert bus.sent[-1]["office_url"] == "http://127.0.0.1:8800/office"

    _process_bus_message(core, bus, {"type": "search_agents.action", "action": "browser_search", "query": "find docs"})
    assert bus.sent[-1]["message"] == "BROWSER:find docs"

    _process_bus_message(core, bus, {"type": "mind_pro.action", "action": "finetune_prepare"})
    assert bus.sent[-1]["script_path"] == str(tmp_path / "train_unsloth.py")

    _process_bus_message(core, bus, {"type": "mind_pro.action", "action": "code_review", "path": "a.py", "use_llm": True})
    assert bus.sent[-1]["message"] == "REVIEW:a.py:True"


def test_voice_language_gating():
    from noah.voice_human import ensure_one_language
    from noah.voice_engine import BlueMouth

    # Английская и прочие латинские фразы не должны транслитерироваться в кириллицу
    en_out = ensure_one_language("Hello world, API v2 works on CPU.", lang="en")
    assert "Hello world" in en_out
    assert "API" in en_out

    mouth_en = BlueMouth(language="en")
    prep_en = mouth_en._prepare_text("Hello world! System status is optimal.")
    assert "Hello" in prep_en
    assert "System" in prep_en

    mouth_ru = BlueMouth(language="ru")
    prep_ru = mouth_ru._prepare_text("Привет API")
    assert "Привет" in prep_ru
    assert "API" not in prep_ru

    # Для русского языка транслитерация и кириллица остаются рабочими
    ru_out = ensure_one_language("Сервер GPU работает отлично.", lang="ru")
    assert "Сервер" in ru_out
    assert "GPU" not in ru_out


def test_brains_and_llama_server_v10(monkeypatch):
    from noah.brains import Router
    from noah.brains.llamacpp import LlamaCppProvider
    from noah import llama_server as ls

    assert "3072" in Path(ROOT / "noah" / "brains" / "__init__.py").read_text(encoding="utf-8")
    assert callable(Router)

    prov = LlamaCppProvider(model="auto", base_url="http://127.0.0.1:8080/v1")
    monkeypatch.setattr(prov, "_get_available_models", lambda: ["qwen2.5-7b-instruct.gguf"])
    eff = prov._effective_model()
    assert eff == "qwen2.5-7b-instruct.gguf"

    assert isinstance(ls._is_port_bound(65432, "127.0.0.1"), bool)


def test_android_no_hardcoded_lan_ip():
    java_txt = (ROOT / "android" / "app" / "src" / "main" / "java" / "ru" / "noah" / "mobile" / "MainActivity.java").read_text(encoding="utf-8")
    xml_txt = (ROOT / "android" / "app" / "src" / "main" / "res" / "values" / "strings.xml").read_text(encoding="utf-8")
    assert "192.168.1.5" not in java_txt
    assert "192.168.1.5" not in xml_txt


def test_avatar_sustained_speech_stays_active():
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
                self._w, self._h = 100, 100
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

        av = av_mod.Avatar(size=120)
        t0 = time.time()
        av.set_speaking(True, level=0.8)
        mouths = []
        for i in range(1, 41):
            av._step_liveness(t0 + i * 0.04)
            mouths.append(av.animation_snapshot()["mouth"])
        assert min(mouths[4:]) > 0.25, f"Огибающая речи не должна затухать: {mouths}"
        assert max(mouths) - min(mouths) > 0.05, "Должна быть слоговая модуляция речи"
    finally:
        for k in list(sys.modules):
            if k.startswith("PySide6"):
                sys.modules.pop(k, None)
        for k, v in saved.items():
            if v is not None:
                sys.modules[k] = v
        sys.modules.pop("noah.ui.avatar", None)


def test_release_version_10_synchronized():
    from noah import __version__

    assert __version__ == "1.0"
    assert (ROOT / "VERSION.txt").read_text(encoding="utf-8").strip() == "1.0"
    gradle = (ROOT / "android" / "app" / "build.gradle").read_text(encoding="utf-8")
    assert 'versionName rootProject.file("VERSION.txt")' in gradle
    assert 'versionCode rootProject.file("VERSION_CODE.txt")' in gradle
    assert (ROOT / "android/VERSION.txt").read_text(encoding="utf-8").strip() == "1.0.1"
    assert (ROOT / "android/VERSION_CODE.txt").read_text(encoding="utf-8").strip() == "7"
    java_txt = (ROOT / "android/app/src/main/java/ru/noah/mobile/MainActivity.java").read_text(encoding="utf-8")
    assert 'APP_VERSION = BuildConfig.VERSION_NAME' in java_txt
    assert "default: 'v1.0'" in (ROOT / ".github/workflows/build_exe.yml").read_text(encoding="utf-8")
    assert "default: 'android-v1.0.1'" in (ROOT / ".github/workflows/build_apk.yml").read_text(encoding="utf-8")


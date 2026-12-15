"""Полное тестирование Ноя — Волны 1, 4, 7, 8 (фундамент, UI-контракт, голос/экран, Android).

Дополняет:
  - tests/test_plan_wave2_skills_and_plugins.py (Волна 2)
  - tests/test_plan_wave3_all_165_actions.py (Волна 3)
  - tests/test_plan_wave5_6_8_9_e2e.py (Волны 5, 6, 8 relay/PWA, 9)

Все тесты строго изолированы в `tmp_path` и работают как на headless Linux (Уровень A),
так и на Windows Desktop / CI (Уровень B).
"""
from __future__ import annotations

import re
import struct
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


# ===========================================================================
# ВОЛНА 1 — Фундамент, пути, железо, native fallback, i18n, 43 SVG, Mind DB
# ===========================================================================
def test_wave1_foundation_native_i18n_icons_and_mind_db(tmp_path, monkeypatch):
    from noah import hardware, paths as pathsmod
    from noah import native_core as nc
    from noah.i18n import get_language, language_display_name, normalize_lang, tr
    from noah.i18n.strings import STRINGS
    from noah.mind.memory import KnowledgeStore, MemoryConsolidator
    from noah.ui import icons

    # 1) Изоляция путей
    data_dir = tmp_path / "noah_w1"
    data_dir.mkdir(parents=True)
    pathsmod.set_data_dir_override(data_dir)
    monkeypatch.setenv("NOAH_DATA_DIR", str(data_dir))
    assert Path(pathsmod.app_data_dir()).resolve() == data_dir.resolve()

    # 2) Железо и лимит VRAM <= 8 ГБ
    prof = hardware.profile(force=True)
    assert isinstance(prof, dict) and "ram_gb" in prof
    assert hardware.recommend_prismml_backend(prof) in ("cuda", "cuda-12.4", "vulkan", "cpu", "metal")
    assert hardware.effective_vram_cap_gb(prof, 8.0) <= 8.0

    # 3) Native Core (C++ или Python fallback)
    nst = nc.native_status()
    assert isinstance(nst, dict) and len(nst) >= 3
    rms = nc.rms_i16([0, 1000, -1000, 2000, -2000])
    assert rms > 500.0
    assert nc.vad_active_i16([0, 5, -5], threshold_rms=300.0) is False
    assert nc.vad_active_i16([5000, -5000, 4000, -4000], threshold_rms=300.0) is True
    aec = nc.aec_subtract_i16([1000, 1000], [1000, 1000])
    assert len(aec) == 2
    assert nc.fast_fnv1a("noah-test") != nc.fast_fnv1a("noah-other")
    (data_dir / "sub").mkdir()
    (data_dir / "sub" / "a.txt").write_text("x", encoding="utf-8")
    assert nc.count_files_fast(data_dir) >= 1
    cx, cy = nc.clamp_frame(2000, 1200, 200, 150, 1920, 1080)
    assert cx == 1720 and cy == 930
    sx, sy = nc.smooth_pos(0.0, 0.0, 10.0, 10.0, 0.5)
    assert 0.0 < sx <= 10.0 and 0.0 < sy <= 10.0

    # 4) i18n (ru / en / zh)
    assert normalize_lang("ru-RU") == "ru"
    assert normalize_lang("en-US") == "en"
    assert normalize_lang("zh-CN") == "zh"
    assert language_display_name("ru")
    assert get_language({"profiles": {"active": "default", "data": {"default": {"language": "en"}}}}) == "en"
    assert len(STRINGS) >= 7 and len(STRINGS["ru"]) > 100
    for lang in ("ru", "en", "zh"):
        sample_key = next(iter(STRINGS["ru"].keys()))
        assert isinstance(tr(sample_key, lang), str)

    # 5) Все 43 SVG-иконки в noah/ui/icons.py -> валидный XML
    names = icons.icon_names()
    assert len(names) >= 43, f"Ожидалось >=43 SVG иконок, найдено {len(names)}"
    for name in names:
        assert icons.has_icon(name)
        svg_str = icons.svg(name, size=24, color="#ffffff")
        root = ET.fromstring(svg_str)
        assert root.tag.endswith("svg")

    # 6) Mind KnowledgeStore + MemoryConsolidator
    ks = KnowledgeStore(data_dir / "mind" / "memory.db")
    try:
        ks.remember("предпочтение: язык Python", kind="fact")
        hits = ks.search("Python", top_k=5)
        assert hits
        cons = MemoryConsolidator(similarity_threshold=0.72)
        assert cons._jaccard("привет ноя", "привет ноя") == 1.0
    finally:
        ks.close()


# ===========================================================================
# ВОЛНА 4 — UI 22 страницы, Bus-паритет, Отложено-вкладка, QuickPalette, Web3D
# ===========================================================================
def test_wave4_ui_22pages_bus_quick_palette_and_web3d(tmp_path):
    from noah.quick_palette import safe_calc_expression, search_palette_commands

    from tests.panel_source import panel_implementation_source

    panel_src = panel_implementation_source()
    core_src = (ROOT / "noah" / "core.py").read_text(encoding="utf-8")
    bus_src = (ROOT / "noah" / "core_bus.py").read_text(encoding="utf-8")
    handler_src = "\n".join(
        path.read_text(encoding="utf-8")
        for path in sorted((ROOT / "noah" / "core_handlers").glob("*.py"))
    )

    # 1) Все 22 страницы PAGE_0..PAGE_21
    page_labels_found = re.findall(r"\((\d+),\s*\"([^\"]+)\"\)", panel_src)
    page_indices = {int(i) for i, _ in page_labels_found if 0 <= int(i) <= 21}
    assert page_indices == set(range(22)), f"Не все PAGE_0..21 найдены: {page_indices}"

    # 2) Вкладка «Отложено» и Kanban 4-колоночный UI в panel.py
    assert "btn_hw_tab_parked" in panel_src
    assert "Отложено" in panel_src
    assert "_home_widgets_switch_mode" in panel_src
    for fn_name in ("_kanban_add_clicked", "_kanban_move_clicked", "_kanban_del_clicked", "_fill_kanban_board"):
        assert f"def {fn_name}(" in panel_src, f"Отсутствует метод {fn_name} в panel.py"

    # 3) Все исходящие сообщения panel -> bus adapter покрыты контрактами и обработчиками.
    bus_contract_src = core_src + "\n" + bus_src + "\n" + handler_src
    panel_bus_types = set(re.findall(r'bus\.send\(\s*\{\s*"type"\s*:\s*"([a-zA-Z0-9_.]+)"', panel_src))
    assert len(panel_bus_types) >= 40
    missing_handlers = []
    for bt in sorted(panel_bus_types):
        # chat.cancel/new_session/user и т.п. должны присутствовать в bus layer.
        if f'"{bt}"' not in bus_contract_src and f"'{bt}'" not in bus_contract_src:
            missing_handlers.append(bt)
    assert not missing_handlers, f"Типы шины из panel.py не найдены в bus layer: {missing_handlers}"

    # 4) QuickPalette: безопасный калькулятор (без eval инъекций!) и поиск команд
    assert safe_calc_expression("2 + 2 * 10") == "22"
    assert safe_calc_expression("(15 - 3) / 4") == "3"
    assert safe_calc_expression("__import__('os').system('id')") is None
    assert safe_calc_expression("open('/etc/passwd').read()") is None
    cmds = search_palette_commands("отлож")
    assert isinstance(cmds, list)

    # 5) Web3D scene.js содержит NoahAvatarAPI хуки для Блока 10
    scene_js = (ROOT / "noah" / "ui" / "web3d" / "scene.js").read_text(encoding="utf-8")
    assert "window.NoahAvatarAPI" in scene_js
    for hook in ("setPaused", "setState", "setEmotion", "setSpeaking", "setBeat", "triggerPet", "setSleeping", "triggerAction"):
        assert f"{hook}(" in scene_js, f"Нет хука {hook} в scene.js"

    # 6) Импорт и базовая сборка stub_qt_panel (вкладки / события без libGL)
    tests_dir = str(ROOT / "tests")
    if tests_dir not in sys.path:
        sys.path.insert(0, tests_dir)
    from test_panel_without_qt import _Anything, stub_qt_panel

    with stub_qt_panel() as pmod:
        Panel = pmod.Panel
        stub = Panel.__new__(Panel)
        stub._home_widgets_mode = "tasks"
        stub.btn_hw_tab_tasks = _Anything()
        stub.btn_hw_tab_notes = _Anything()
        stub.btn_hw_tab_parked = _Anything()
        stub.btn_home_task_clear = _Anything()
        stub.home_task_input = _Anything()
        stub._home_snapshot = {"home": {"tasks": [], "notes": [], "parked": [{"id": "p1", "title": "Отложенная", "ts": 1}]}}
        stub._render_home_widgets_list = lambda: None
        stub._home_widgets_switch_mode("parked")
        assert stub._home_widgets_mode == "parked"


# ===========================================================================
# ВОЛНА 7 — Voice Director, Dictation, Screen Translator & Beat Helpers
# ===========================================================================
def test_wave7_voice_director_dictation_translator_and_beat(tmp_path, monkeypatch):
    from PIL import Image

    from noah.avatar_effects import compute_audio_beat, is_edge_docked
    from noah.dictation import clean_dictation_text, get_dictation_manager
    from noah.screen_translator import (
        clear_translation_history,
        normalize_target_lang,
        translate_screen,
        translation_history,
    )
    from noah.voice_director import detect_emotion_hint, get_latency_profiler, parse_speech_script, strip_voice_markers

    # 1) Voice Director
    segs = parse_speech_script("[радостно] Привет! [спокойно] Начинаем тест.")
    assert len(segs) >= 1
    assert detect_emotion_hint("Ура, всё отлично получилось!") in ("joy", "happy", "excited", "neutral")
    assert "[радостно]" not in strip_voice_markers("[радостно] Привет")
    lp = get_latency_profiler()
    lp.begin_turn("тест")
    lp.mark("stt_done")
    lp.mark("first_audio")
    assert isinstance(lp.summary(), dict) and lp.summary()["samples"] >= 1

    # 2) Audio beat & Edge docking
    silence_pcm = struct.pack("<200h", *([0] * 200))
    loud_pcm = struct.pack("<200h", *([24000, -24000] * 100))
    assert compute_audio_beat(silence_pcm) == 0.0
    assert compute_audio_beat(loud_pcm) > 0.5
    assert is_edge_docked(0, 100, 200, 200, 0, 0, 1920, 1080) is True

    # 3) Dictation cleaner & manager
    cleaned = clean_dictation_text("привет запятая это тест точка", capitalize=True)
    assert cleaned[0].isupper()
    dm = get_dictation_manager()
    assert isinstance(dm.status(), dict)

    # 4) Screen Translator (изолированный PNG + mock OCR + перевод)
    import noah.screen_translator as st_mod
    clear_translation_history()
    fake_png = tmp_path / "shot.png"
    Image.new("RGB", (64, 32), color=(20, 20, 40)).save(fake_png)
    monkeypatch.setattr(st_mod, "capture_screen_region", lambda region=None, out_dir=None: (fake_png, ""))
    monkeypatch.setattr(st_mod, "extract_ocr_text", lambda *a, **kw: "Warning: battery low")
    monkeypatch.setattr(st_mod, "translate_text", lambda txt, target_lang="ru", **kw: {"ok": True, "translated_text": f"[{target_lang}] Предупреждение: низкий заряд", "source_text": txt})

    assert normalize_target_lang("rus") == "ru"
    tr_res = translate_screen(target_lang="ru", data_dir=tmp_path)
    assert tr_res["ok"] is True
    assert "Предупреждение" in tr_res.get("translated_text", "")
    assert len(translation_history()) >= 1


# ===========================================================================
# ВОЛНА 8 — Android Manifest, Deep-link noah://connect и Java-транспорт
# ===========================================================================
def test_wave8_android_app_manifest_transport_and_deeplink_parity():
    from noah.remote import build_mobile_connect_uri

    manifest_path = ROOT / "android" / "app" / "src" / "main" / "AndroidManifest.xml"
    strings_path = ROOT / "android" / "app" / "src" / "main" / "res" / "values" / "strings.xml"
    gradle_path = ROOT / "android" / "app" / "build.gradle"
    transport_path = ROOT / "android" / "app" / "src" / "main" / "java" / "ru" / "noah" / "mobile" / "NoahTransport.java"
    main_act_path = ROOT / "android" / "app" / "src" / "main" / "java" / "ru" / "noah" / "mobile" / "MainActivity.java"

    for p in (manifest_path, strings_path, gradle_path, transport_path, main_act_path):
        assert p.is_file(), f"Не найден файл Android: {p}"

    # 1) XML-валидность манифеста и обязательных разрешений/deep-link
    mroot = ET.fromstring(manifest_path.read_text(encoding="utf-8"))
    perms = {
        el.attrib.get("{http://schemas.android.com/apk/res/android}name", "")
        for el in mroot.findall("uses-permission")
    }
    assert "android.permission.INTERNET" in perms
    assert "android.permission.ACCESS_NETWORK_STATE" in perms
    assert "android.permission.RECORD_AUDIO" in perms

    # Deep-link noah://connect
    schemes = {
        el.attrib.get("{http://schemas.android.com/apk/res/android}scheme", "")
        for el in mroot.findall(".//data")
    }
    hosts = {
        el.attrib.get("{http://schemas.android.com/apk/res/android}host", "")
        for el in mroot.findall(".//data")
    }
    assert "noah" in schemes and "connect" in hosts

    # 2) strings.xml валиден и содержит app_name
    sroot = ET.fromstring(strings_path.read_text(encoding="utf-8"))
    str_names = {el.attrib.get("name") for el in sroot.findall("string")}
    assert "app_name" in str_names

    # 3) Совместимость build_mobile_connect_uri <-> AndroidManifest deep-link + NoahTransport.java
    uri = build_mobile_connect_uri(lan_host="192.168.1.10", port=8800, token="abc123")
    assert uri.startswith("noah://connect?")
    t_src = transport_path.read_text(encoding="utf-8")
    m_src = main_act_path.read_text(encoding="utf-8")
    for marker in ("X-Noah-Token", "X-Relay-Key", "/api/status", "noah://connect"):
        assert marker in t_src or marker in m_src, f"Маркер {marker} не найден в Android-клиенте"

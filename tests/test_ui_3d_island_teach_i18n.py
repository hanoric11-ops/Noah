"""Регрессионные тесты исправлений Issues #1–#4:
1. Web3D / VRM (scene.js & avatar.py): lip-sync без double-driving, lookAt, clamp освещения, alpha-blit.
2. Островок (island.py & icons.py): SVG-иконки, 2-рядная легенда, hover по id(btn), 7-язычный контекст-меню.
3. Обучение Teach Me (teach_overlay.py & core.py & panel.py): синхронизация вкладок/страниц/rect, Esc, 7 языков.
4. Полная 7-язычная локализация (strings.py, panel.py, tooltips.py): паритет ключей, мгновенное переключение, CRLF.
"""
from __future__ import annotations

import re
import shutil
import subprocess
import sys
import types
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


# ----------------------------------------------------------------------
# Issue #1: Web3D scene.js & avatar.py
# ----------------------------------------------------------------------


def test_web3d_scene_js_vrm_and_blit_contracts():
    scene_path = ROOT / "noah" / "ui" / "web3d" / "scene.js"
    src = scene_path.read_text(encoding="utf-8")

    # VRMUtils vertex/skeleton merging breaks morph indices & eye bindings on VRoid models
    assert "removeUnnecessaryVertices" not in src
    assert "combineSkeletons" not in src

    # Blit transparency API & WebEngine cursor tracking hooks
    assert "setBlitMode" in src
    assert "transparent" in src
    assert "setPointer" in src

    # Viseme clamping & emotion ducking during speech (prevents jaw lock / double-driving)
    assert "currentVrm.expressionManager" in src
    assert "0.76" in src or "duck" in src.lower()

    # Lighting clamp so bright MToon anime faces do not clip to flat white
    assert "clamp" in src.lower() or "Math.min" in src

    node = shutil.which("node")
    if node:
        res = subprocess.run([node, "--check", str(scene_path)], capture_output=True, text=True)
        assert res.returncode == 0, f"node --check failed: {res.stderr}"


def test_avatar_py_web_blit_alpha_and_cursor_timer():
    av_src = (ROOT / "noah" / "ui" / "avatar.py").read_text(encoding="utf-8")
    assert "Format_ARGB32_Premultiplied" in av_src
    assert "CompositionMode_Source" in av_src
    assert "setBlitMode(true)" in av_src or "setBlitMode(" in av_src
    assert "_cursor_timer" in av_src
    assert "33" in av_src


# ----------------------------------------------------------------------
# Issue #2: Linear SVG icons & Island localization / layout
# ----------------------------------------------------------------------


def test_all_svg_icons_valid_xml_and_required_island_icons_exist():
    from noah.ui import icons

    required = {
        "sparkle", "shelf", "timer", "chart", "clipboard", "mic", "chat",
        "pomodoro", "coffee", "pipette", "dictate", "translate", "pin",
        "park", "command", "phone", "close", "play", "play-pause", "skip-next",
        "skip-back", "stop", "volume-down", "volume-up", "sun-down", "sun-up",
        "help", "refresh", "plus", "check", "lock", "broom", "reset", "video",
    }
    missing = sorted(required - set(icons._ICONS))
    assert not missing, f"Missing SVG icons: {missing}"

    isl_src = (ROOT / "noah" / "ui" / "island.py").read_text(encoding="utf-8")
    for name in re.findall(r'_set_btn_svg\([^,]+,\s*"([^"]+)"', isl_src):
        assert name in icons._ICONS, f"island.py references unknown icon: {name}"

    for name in icons._ICONS:
        markup = icons.svg(name)
        root = ET.fromstring(markup.strip())
        assert root.tag.endswith("svg"), f"Icon {name} is not an <svg>"


def test_island_i18n_covers_all_7_languages_and_menu():
    from noah.i18n import SUPPORTED_LANGUAGES
    from noah.ui.island import IslandModel, _ISLAND_I18N, _island_pack

    required_menu = {
        "ask", "panel", "palette", "ears_off", "ears_on", "unpin", "pin",
        "minimal", "pet", "screen", "scr_primary", "scr_cursor", "fs_hide",
        "awake_off", "awake_on", "color", "translate", "dictate", "pomo_menu",
        "focus_25", "sprint_45", "break_5", "tmr_5", "tmr_15", "resume",
        "pause", "reset_pomo", "clear_shelf", "hide", "focus_lbl",
        "sprint_lbl", "break_lbl", "short_lbl",
    }
    for lang in SUPPORTED_LANGUAGES:
        pack = _ISLAND_I18N[lang]
        assert set(pack["tabs"]) == {"home", "shelf", "timers", "stats", "clipboard"}
        assert pack["hint_idle"].strip()
        assert len(pack["legend"]) >= 10
        assert required_menu.issubset(set(pack["menu"])), f"Missing menu keys in {lang}"
        for mk in required_menu:
            assert str(pack["menu"][mk]).strip(), f"Empty menu[{mk}] in {lang}"

    m = IslandModel()
    m.set_language("en")
    assert m.lang == "en"
    assert _island_pack("en")["menu"]["ask"] == "Ask Noah"
    m.set_language("xx")
    assert m.lang == "ru"


# ----------------------------------------------------------------------
# Issue #3: Teach Me Spotlight localization, step metadata & Core forwarding
# ----------------------------------------------------------------------


def test_teach_engine_i18n_and_island_metadata():
    from noah.i18n import SUPPORTED_LANGUAGES
    from noah.teach_overlay import (
        BUILTIN_TEACH_RECIPES,
        TeachGuideEngine,
        _TEACH_CHROME_I18N,
        localized_recipe_title,
    )

    for lang in SUPPORTED_LANGUAGES:
        chrome = _TEACH_CHROME_I18N[lang]
        for key in ("step", "prev", "next", "done", "close"):
            assert chrome.get(key), f"Missing teach chrome {key} for {lang}"

    for rid in BUILTIN_TEACH_RECIPES:
        en_title = localized_recipe_title(rid, "en")
        ru_title = localized_recipe_title(rid, "ru")
        assert en_title and ru_title
        assert en_title != ru_title

    eng = TeachGuideEngine()
    st_en = eng.start_guide("first_run", lang="en")
    assert st_en["active"] is True
    assert st_en["lang"] == "en"
    assert "Noah" in st_en["guide_title"]

    st2 = eng.next_step()
    cur2 = st2["current"]
    assert cur2["target_hint"] == "island"
    assert cur2["island_tab"] == "shelf"
    assert cur2["expand_island"] is True
    assert "Island" in cur2["title"]


def test_core_teach_action_forwards_lang():
    from noah.core import NoahCore, _process_bus_message

    emitted = []
    bus = types.SimpleNamespace(send=lambda msg: emitted.append(dict(msg)))
    core = NoahCore.__new__(NoahCore)
    core._config = {"ui": {"language": "ru"}}
    core._teach_engine = None
    core._stopped = False

    _process_bus_message(core, bus, {
        "type": "teach.action",
        "action": "start",
        "recipe": "first_run",
        "lang": "en",
    })
    assert emitted
    resp = emitted[-1]
    assert resp["type"] == "teach.state"
    assert resp["lang"] == "en"
    assert "Noah" in resp["guide_title"]

    _process_bus_message(core, bus, {"type": "teach.action", "action": "next", "lang": "en"})
    nxt = emitted[-1]
    assert nxt["lang"] == "en"
    assert nxt["current"]["expand_island"] is True
    assert nxt["current"]["island_tab"] == "shelf"


# ----------------------------------------------------------------------
# Issue #4: 7-language parity & Panel bindings / CRLF / tooltip guard
# ----------------------------------------------------------------------


def test_panel_i18n_bindings_parity_and_panel_contracts():
    from noah.i18n import STRINGS, SUPPORTED_LANGUAGES

    ru_keys = set(STRINGS["ru"])
    assert len(ru_keys) >= 320
    for lang in SUPPORTED_LANGUAGES:
        tbl = STRINGS[lang]
        missing = sorted(k for k in ru_keys if not str(tbl.get(k) or "").strip())
        assert not missing, f"Empty/missing keys in STRINGS[{lang}]: {missing[:10]}"

    panel_path = ROOT / "noah" / "ui" / "panel.py"
    raw = panel_path.read_bytes()
    assert raw.count(b"\r\n") == raw.count(b"\n"), "panel.py must keep strict CRLF"
    from tests.panel_source import panel_implementation_source
    src = panel_implementation_source()

    # Every key referenced in panel.py must exist across all 7 languages
    refs = set()
    refs.update(re.findall(r'_reg_i18n\([^,]+,\s*"([^"]+)"', src))
    refs.update(re.findall(r'_reg_form_row\([^)]+?,\s*"([^"]+)"\s*\)', src))
    refs.update(re.findall(r'(?:title_key|sub_key|key)\s*=\s*"([^"]+)"', src))
    refs.update(re.findall(r'i18nmod\.tr\(\s*"([^"]+)"', src))
    assert len(refs) >= 180
    for lang in SUPPORTED_LANGUAGES:
        miss = sorted(k for k in refs if k not in STRINGS[lang])
        assert not miss, f"panel.py keys missing in {lang}: {miss}"

    # Instant language switch, groupbox/tab i18n, Island/Teach sync & tooltip guard
    for marker in (
        "_on_ui_lang_combo_changed",
        'elif kind == "title"',
        'kind.startswith("tab:")',
        "self.island.set_language(code)",
        "self._teach_overlay.set_language(code)",
        "ui_tooltips.clear_auto_tooltips(self)",
        'getattr(self, "_ui_lang", "ru") == "ru"',
        "_teach_expanded_island",
    ):
        assert marker in src, f"Missing marker in panel.py: {marker}"

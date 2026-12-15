"""Тесты расширенного белого списка, проверенных сайтов, ссылок HF/GitHub/3D и hover-подсказок UI."""
from __future__ import annotations

from pathlib import Path

import noah.config as cfgmod
import noah.modelstore as ms
import noah.ext_links as extl
import noah.supervisor as sup
from noah.actions import REGISTRY
from noah.actions.avatar import avatar_list
from noah.ui import avatar_lib as alib
from noah.ui import tooltips as ui_tooltips


ROOT = Path(__file__).resolve().parent.parent


def _isolate_cfg(tmp_path, monkeypatch):
    import json
    from noah.paths import set_data_dir_override
    cfg_path = tmp_path / "config.json"
    base_cfg = json.loads(json.dumps(cfgmod.DEFAULTS))
    cfg_path.write_text(json.dumps(base_cfg, ensure_ascii=False, indent=2), encoding="utf-8")
    monkeypatch.setattr(cfgmod, "CONFIG_PATH", cfg_path)
    (tmp_path / "data").mkdir(parents=True, exist_ok=True)
    set_data_dir_override(str(tmp_path / "data"))
    return cfg_path, lambda: set_data_dir_override("")


def test_external_model_and_3d_links_whitelisted():
    ext = extl.get_project_external_links()
    assert ext["total"] >= 25
    assert ext["huggingface"] and ext["github"] and ext["models_3d"]
    assert ext["blocked"] == []
    assert ext["all_whitelisted"] is True

    # Проверяем прямые каталоги моделей и 3D
    m_links = ms.get_external_model_links()
    assert any("huggingface.co" in x["url"] for x in m_links["huggingface"])
    assert any("github.com/PrismML-Eng/llama.cpp" in x["url"] for x in m_links["github"])

    d3_links = alib.get_3d_source_links()
    assert any("grab3d.com" in x["url"] for x in d3_links)
    assert any("vrm-samples" in x["url"] for x in d3_links)
    assert any("poly.pizza" in x["url"] for x in d3_links)

    # У встроенных моделей есть source_url, и avatar_list показывает источники
    for bkey in alib.BUILTIN_MODEL_SPECS:
        assert alib.BUILTIN_MODEL_SPECS[bkey].get("source_url")
        assert alib.MODELS[bkey].get("source_url")
    av_txt = avatar_list()
    assert "https://grab3d.com" in av_txt
    assert "https://github.com/madjin/vrm-samples" in av_txt


def test_modelstore_custom_sources_cover_hf_and_github():
    for src in (
        "hf:Qwen/Qwen3-8B-GGUF/Qwen3-8B-Q4_K_M.gguf",
        "https://huggingface.co/Qwen/Qwen3-8B-GGUF/resolve/main/Qwen3-8B-Q4_K_M.gguf",
        "https://hf.co/Qwen/Qwen3-8B-GGUF/resolve/main/Qwen3-8B-Q4_K_M.gguf",
        "https://hf-mirror.com/Qwen/Qwen3-8B-GGUF/resolve/main/Qwen3-8B-Q4_K_M.gguf",
        "https://github.com/ggml-org/llama.cpp/releases/download/b1/model.gguf",
        "https://raw.githubusercontent.com/org/repo/main/model.gguf",
    ):
        assert ms.is_custom_source(src), f"Источник должен приниматься: {src}"
    assert not ms.is_custom_source("https://bad-phishing.tk/model.gguf")


def test_verified_sites_and_safe_sites_mode(tmp_path, monkeypatch):
    _cfg_p, _cleanup = _isolate_cfg(tmp_path, monkeypatch)
    try:
        # Проверенные сайты и их поддомены разрешены сразу
        for safe_url in (
            "https://www.google.com/search?q=noah",
            "https://yandex.ru",
            "https://habr.com/ru/articles/",
            "https://stackoverflow.com/questions/1",
            "https://docs.python.org/3/",
            "https://developer.mozilla.org/en-US/",
            "https://grab3d.com",
            "https://hub.vroid.com",
            "https://poly.pizza",
            "https://quaternius.com",
            "https://vrm.dev",
            "https://www.khronos.org/gltf/",
            "https://huggingface.co/notmax123/BlueV3-onnx",
            "https://cas-bridge.xethub.hf.co/blob/123",
            "https://github.com/hanoric11-ops/Noah",
            "https://media.githubusercontent.com/media/a/b/c.glb",
            "https://sub.reddit.com/r/LocalLLaMA",
        ):
            ok, msg = sup.guard_outbound_url(safe_url, service="browser")
            assert ok, f"Проверенный сайт должен быть доступен ({safe_url}): {msg}"

        # Опасные / неизвестные по умолчанию
        for bad_url in (
            "https://clck.ru/abc",
            "https://bad-phishing.tk/login",
            "https://githuh.com/steal",
            "https://xn--80ak6aa92e.com",
            "https://8.8.8.8/dns",
            "http://169.254.169.254/latest/meta-data/",
        ):
            ok, _ = sup.guard_outbound_url(bad_url)
            assert not ok, f"Опасный URL должен блокироваться: {bad_url}"

        # Режим «Доступ ко всем безопасным сайтам»
        assert sup.is_allow_all_safe_sites() is False
        r = sup.set_allow_all_safe_sites(True, who="pytest")
        assert r.get("ok") is True and sup.is_allow_all_safe_sites() is True

        # Теперь легитимный редкий сайт допускается автоматически,
        # но фишинг/сокращатели/тайпосквоттинг/IP по-прежнему блокируются!
        v_safe = sup.assess_host_safety("https://verified-rare-docs.org/guide")
        assert v_safe["allowed"] is True and v_safe["category"] == "verified_safe_web"
        for bad in ("clck.ru", "evil-phish.tk", "githuh.com", "8.8.8.8"):
            v_bad = sup.assess_host_safety(bad)
            assert v_bad["allowed"] is False
    finally:
        _cleanup()


def test_ui_tooltips_coverage_and_panel_markers():
    # Все 166 действий из REGISTRY распознаются системой подсказок
    for name in REGISTRY:
        tip = ui_tooltips._match_action_registry_hint(name)
        assert tip and name in tip

    # Ключевые кнопки всех разделов получают осмысленные описания
    class _FakeWidget:
        def __init__(self, text: str, ph: str = ""):
            self._t = text
            self._ph = ph

        def toolTip(self):
            return ""

        def text(self):
            return self._t

        def placeholderText(self):
            return self._ph

    for lbl in (
        "Новый диалог",
        "Применить правило",
        "⚡ Адаптировать сейчас",
        "🔗 Ссылки (HF / GitHub / 3D)",
        "🔗 Источники 3D",
        "Доступ ко всем безопасным сайтам (кроме фишинга и опасных зон)",
        "Скачать 3D и выбрать",
        "Сгенерировать спрайты 2D",
        "Создать навык",
        "Отправить на hanoric11@gmail.com",
    ):
        hint = ui_tooltips.describe_widget_tooltip(_FakeWidget(lbl), page_title="Тест")
        assert len(hint) >= 20, f"Слишком короткая подсказка для «{lbl}»: {hint}"

    # Проверка маркеров в panel.py и строгого CRLF
    panel_bytes = (ROOT / "noah" / "ui" / "panel.py").read_bytes()
    assert panel_bytes.count(b"\r\n") == panel_bytes.count(b"\n"), "panel.py должен иметь строгий CRLF"
    panel_src = panel_bytes.decode("utf-8")
    panel_src += "\n" + (ROOT / "noah" / "ui" / "panel_avatar_mixin.py").read_text(encoding="utf-8")
    for marker in (
        "ui_tooltips.apply_panel_tooltips",
        "ui_tooltips.apply_tooltips_to_tree",
        "cb_sec_allow_safe_sites",
        "cb_allow_safe_sites",
        "_show_external_links_clicked",
        "_show_3d_sources_dialog",
        "lbl_model_sources",
    ):
        assert marker in panel_src


def test_core_allow_all_safe_and_external_links(tmp_path, monkeypatch):
    _cfg_p, _cleanup = _isolate_cfg(tmp_path, monkeypatch)
    try:
        from noah.core import NoahCore

        core = NoahCore.__new__(NoahCore)
        core._config = cfgmod.load()
        core._profile = "default"
        core._supervisor = object()
        core._memory = type("_Mem", (), {"add": lambda *a, **k: None})()
        core._scoped_mgr = None
        core._journal_file = None
        core._set_bg_active = lambda _v: None

        r_on = core.handle_message({"type": "supervisor.set_allow_all_safe", "enabled": True, "who": "pytest"})
        assert r_on["status"] == "ok" and r_on["allow_all_safe_sites"] is True
        assert sup.is_allow_all_safe_sites() is True

        r_off = core.handle_message({"type": "supervisor.set_allow_all_safe", "enabled": False, "who": "pytest"})
        assert r_off["status"] == "ok" and r_off["allow_all_safe_sites"] is False
        assert sup.is_allow_all_safe_sites() is False
    finally:
        _cleanup()


def test_qt_apply_tooltips_to_tree_real_widgets():
    import pytest
    try:
        from PySide6 import QtCore, QtWidgets
    except ImportError as exc:
        pytest.skip(f"PySide6 GUI недоступен в headless среде: {exc}")
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    assert app is not None

    w = QtWidgets.QWidget()
    lay = QtWidgets.QVBoxLayout(w)
    search_box = QtWidgets.QLineEdit()
    search_box.setPlaceholderText("Поиск по действиям…")
    ctrls = [
        QtWidgets.QPushButton("Создать"),
        QtWidgets.QPushButton("🔗 Ссылки (HF / GitHub / 3D)"),
        QtWidgets.QCheckBox("Доступ ко всем безопасным сайтам (кроме фишинга и опасных зон)"),
        QtWidgets.QComboBox(),
        search_box,
        QtWidgets.QSlider(QtCore.Qt.Horizontal),
        QtWidgets.QSpinBox(),
        QtWidgets.QListWidget(),
    ]
    for c in ctrls:
        lay.addWidget(c)

    assigned = ui_tooltips.apply_tooltips_to_tree(w, page_title="Безопасность")
    assert assigned >= len(ctrls)
    for c in ctrls:
        assert len(c.toolTip().strip()) >= 15


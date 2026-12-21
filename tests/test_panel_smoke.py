"""Дым-тест панели: окно должно СОБРАТЬСЯ и все страницы открыться.

Регрессия v0.36.2. Хозяин дважды подряд присылал «панель не открывается»:

  30.11.2026, 00:34 — ValueError: 'PySide6.QtGui.QPixmap.fill' called with
      wrong argument values (noah/ui/icons.py);
  30.11.2026, 01:32 — TypeError: sequence item 0: expected str instance,
      tuple found (noah/ui/panel.py, `"\\n".join(get_allowed_hosts())`).

Оба падения случались ВНУТРИ Panel.__init__ → _build_ui, то есть до
появления окна: пользователь видел только «ФАТАЛЬНО: запуск Ной.exe».
Модульные тесты такое не ловят — нужен реальный QApplication и реальный
Panel. Этот тест его и строит, а затем переключает все страницы.

Qt требует дисплея (или offscreen-плагина) и системных библиотек: там, где
Qt не загружается (headless-песочница без libGL), тест пропускается.
"""
from contextlib import contextmanager
import os
import subprocess
import sys

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


def _qt_works() -> bool:
    code = "from PySide6.QtWidgets import QApplication; QApplication([])"
    try:
        r = subprocess.run([sys.executable, "-c", code], capture_output=True,
                           text=True, timeout=120, env=dict(os.environ))
    except Exception:
        return False
    return r.returncode == 0


pytestmark = pytest.mark.skipif(
    not _qt_works(),
    reason="Qt в этом окружении не загружается — проверяется на машине хозяина")


@pytest.fixture(scope="module")
def panel():
    """Настоящая панель, но БЕЗ записи в настройки хозяина.

    Panel при закрытии сохраняет геометрию окна в config.json — тест не
    имеет права менять боевой конфиг, поэтому cfgmod.save на время теста
    подменяется пустышкой (и восстанавливается в конце).
    """
    with _open_panel() as result:
        yield result


@contextmanager
def _open_panel(*, persist=False):
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    from noah.ui import panel as panelmod

    from noah.ui import panel_lifecycle_mixin

    mp = pytest.MonkeyPatch()
    p = None
    try:
        if not persist:
            mp.setattr(panelmod.cfgmod, "save", lambda *a, **k: None, raising=False)
        mp.setattr(panelmod.ve.ENGINE, "build", lambda *a, **k: None, raising=False)
        mp.setattr(panelmod.Panel, "_audio_enum_start", lambda self: None, raising=False)

        class _DummyBus:
            def __init__(self, *a, **k):
                self.sent = []

            def start(self):
                pass

            def stop(self):
                pass

            def send(self, msg):
                self.sent.append(dict(msg))

        mp.setattr(panel_lifecycle_mixin, "BusClient", _DummyBus)
        p = panelmod.Panel(0)   # порт 0: сборка окна, а не сеть
        yield p, app
    finally:
        if p is not None:
            try:
                p._really_quit = True
                for tname in ("_home_timer", "_sensor_timer", "_rem_sync_timer", "_boot_timer", "_sessions_refresh"):
                    t = getattr(p, tname, None)
                    if t is not None:
                        t.stop()
                p.close()
            except Exception:
                pass
        mp.undo()


def test_panel_builds(panel):
    """Panel.__init__ проходит целиком — окно существует."""
    p, _app = panel
    assert p.stack.count() > 0


def test_every_page_opens(panel):
    """Все страницы собираются и переключаются без исключений."""
    p, app = panel
    for i in range(p.stack.count()):
        p._switch_page(i)
        app.processEvents()
        assert p.stack.currentIndex() == i


def test_settings_whitelist_is_text(panel):
    """Страница настроек: whitelist host показан строками, а не кортежами."""
    p, _app = panel
    text = p.ed_hosts.toPlainText()
    assert text.strip(), "whitelist пуст — значит, склеились не те данные"
    for line in text.splitlines():
        # кортеж выглядел бы как ("api.z.ai", "мозг GLM") — repr питона
        assert not line.startswith("("), f"в тексте кортеж: {line!r}"
        assert "', '" not in line, f"в тексте кортеж: {line!r}"


def test_all_icons_render(panel):
    """Иконки боковой панели: каждая отрисована (не ValueError в fill)."""
    from noah.ui import icons
    for name in icons.icon_names():
        assert icons.qicon(name) is not None, name


def test_tray_icon_and_sphere(panel):
    """Иконка трея и логотип-сфера тоже рисуются."""
    from noah.ui.panel import make_tray_icon, sphere_pixmap
    assert not make_tray_icon().isNull()
    assert sphere_pixmap(64).width() == 64


def test_persona_picker_routes_import_select_and_reset(panel, monkeypatch, tmp_path):
    """Карточки персонажа доходят из шины до списка, а действия UI — обратно в шину."""
    from types import SimpleNamespace

    from noah.ui import panel_avatar_persona_mixin as persona_mixin

    p, _app = panel
    p.bus.sent.clear()
    p._on_bus({
        "type": "persona.list",
        "active": "aurora",
        "items": [
            {"slug": "aurora", "name": "Аврора"},
            {"slug": "sherlock", "name": "Шерлок"},
        ],
    })
    assert p.cmb_persona.count() == 3
    assert p.cmb_persona.currentData() == "aurora"
    assert p.bus.sent == []  # обновление от ядра не должно циклически менять личность

    p.cmb_persona.setCurrentIndex(p.cmb_persona.findData("sherlock"))
    assert p.bus.sent[-1] == {"type": "persona.set", "slug": "sherlock"}
    p.cmb_persona.setCurrentIndex(0)
    assert p.bus.sent[-1] == {"type": "persona.off"}
    p.bus.sent.clear()

    picked = tmp_path / "cards" / "aurora.json"
    monkeypatch.setattr(
        persona_mixin,
        "QFileDialog",
        SimpleNamespace(getOpenFileName=lambda *_a, **_kw: (str(picked), "JSON")),
    )
    p._persona_import()
    assert p.bus.sent == [{"type": "persona.import", "path": str(picked)}]


def test_avatar_gallery_search_categories_ready_and_select(panel, monkeypatch):
    """Видимая галерея фильтрует каталог и ведёт кнопку «Выбрать» в handler выбора."""
    from noah.ui import panel as panelmod

    p, _app = panel
    rows = [
        {
            "style": "android", "name": "Встроенный Ной", "desc": "Робот-компаньон",
            "ui_group": "builtin", "ready": True, "model_ready": True,
            "rigged": True, "builtin": True, "custom": False,
        },
        {
            "style": "aurora-vrm", "name": "Аврора VRM", "desc": "Аниме-компаньон",
            "ui_group": "vrm", "ready": False, "model_ready": False,
            "rigged": False, "builtin": False, "custom": False,
        },
        {
            "style": "my-character", "name": "Своя модель", "desc": "Импортированный робот",
            "ui_group": "custom", "ready": True, "model_ready": True,
            "rigged": True, "builtin": False, "custom": True,
        },
    ]
    monkeypatch.setattr(panelmod.alib, "list_models", lambda **_kw: rows)
    monkeypatch.setattr(panelmod.alib, "profile_avatar_style", lambda *_a, **_kw: "android")
    monkeypatch.setattr(panelmod.alib, "portrait_path", lambda _style: None)

    p.avp_search.clear()
    p.avp_cb_ready_only.setChecked(False)
    p._set_avatar_gallery_cat("all")
    assert len(p._avp_cards) == 3

    p._set_avatar_gallery_cat("custom")
    assert len(p._avp_cards) == 1
    card = p._avp_cards[0]
    labels = [w.text() for w in card.findChildren(panelmod.QLabel)]
    assert any("Своя модель" in label for label in labels)
    select_buttons = [b for b in card.findChildren(panelmod.QPushButton) if b.text() == "Выбрать"]
    assert len(select_buttons) == 1
    selected: list[str] = []
    monkeypatch.setattr(p, "_select_avatar_style", lambda style: selected.append(style))
    select_buttons[0].click()
    assert selected == ["my-character"]

    p._set_avatar_gallery_cat("all")
    p.avp_cb_ready_only.setChecked(True)
    assert len(p._avp_cards) == 2
    p.avp_cb_ready_only.setChecked(False)
    p.avp_search.setText("aurora")
    assert len(p._avp_cards) == 1
    searched = [w.text() for w in p._avp_cards[0].findChildren(panelmod.QLabel)]
    assert any("Аврора VRM" in label for label in searched)


def test_avatar_import_dialog_registers_and_refreshes_character(panel, monkeypatch, tmp_path):
    """Импорт модели из UI закрепляет стиль за профилем и обновляет список/галерею."""
    from types import SimpleNamespace

    from noah.ui import panel_avatar_setup_mixin as avatar_mixin

    p, _app = panel
    model_path = tmp_path / "sky-orb.glb"
    registered: list[str] = []
    activated: list[str] = []
    bound: list[tuple[str | None, str]] = []
    refreshed: list[tuple[str, str]] = []
    notices: list[tuple] = []

    monkeypatch.setattr(
        avatar_mixin, "QFileDialog",
        SimpleNamespace(getOpenFileName=lambda *_a, **_kw: (str(model_path), "GLB")),
    )
    monkeypatch.setattr(
        avatar_mixin.alib, "register_custom",
        lambda path: (registered.append(str(path)) or {"style": "sky-orb", "format": "glb"}),
    )
    monkeypatch.setattr(avatar_mixin.alib, "set_active", lambda style: activated.append(style) or True)
    monkeypatch.setattr(
        avatar_mixin.alib, "bind_profile_avatar",
        lambda _cfg, profile, style: bound.append((profile, style)) or style,
    )
    monkeypatch.setattr(p, "avatar", None)
    monkeypatch.setattr(p, "_refresh_avatar_combo",
                        lambda **kw: refreshed.append(("combo", kw["select_style"])))
    monkeypatch.setattr(p, "_update_avatar_lib_label", lambda: refreshed.append(("label", "")))
    monkeypatch.setattr(p, "_sync_avatar_preview", lambda: refreshed.append(("preview", "")))
    monkeypatch.setattr(p, "_rebuild_avatar_gallery", lambda: refreshed.append(("gallery", "")))
    monkeypatch.setattr(p, "_toast", lambda *args: notices.append(args))

    p._avatar_import_vrm()

    assert registered == [str(model_path)]
    assert activated == ["sky-orb"]
    assert bound == [(p._profile_v, "sky-orb"), (p._profile_v, "sky-orb")]
    assert ("combo", "sky-orb") in refreshed
    assert {name for name, _ in refreshed} >= {"combo", "label", "preview", "gallery"}
    assert notices and "sky-orb" in notices[-1][1]


def test_studio_ui_payload_progress_result_and_failure(panel):
    """UI сериализует настройки генерации и показывает прогресс/галерею/ошибки ядра."""
    from noah.ui import panel as panelmod

    p, _app = panel
    p._switch_page(p.PAGE_STUDIO)
    p.bus.sent.clear()  # исключить status, который запрашивается при переходе на страницу
    p.studio_prompt.setText("Светящийся кибер-орб")
    p.studio_book_title.setText("Тихий город")
    p.studio_chapters.setValue(6)
    p.studio_book_fmt.setCurrentText("pdf")

    p._studio_send("book")
    assert p.bus.sent == [{
        "type": "studio.action", "action": "book", "prompt": "Светящийся кибер-орб",
        "script": "Светящийся кибер-орб", "title": "Тихий город", "chapters": 6, "fmt": "pdf",
    }]
    assert p.studio_prog.value() == 8 and not p.studio_prog.isHidden()
    assert all(not button.isEnabled() for button in p._studio_action_btns)

    p._on_bus({"type": "studio.progress", "pct": 43, "note": "Глава 2 из 6"})
    assert p.studio_prog.value() == 43
    assert "Глава 2 из 6" in p.studio_out.toPlainText()

    artifact = "/tmp/noah-test-book.pdf"
    p._on_bus({
        "type": "studio.result", "action": "book", "ok": True,
        "message": "Книга сохранена: Тихий город", "gallery": [
            {"kind": "book", "name": "Тихий город", "path": artifact},
        ],
    })
    assert p.studio_out.toPlainText() == "Книга сохранена: Тихий город"
    assert p.studio_prog.value() == 100 and not p.studio_prog.isHidden()
    assert all(button.isEnabled() for button in p._studio_action_btns)
    assert p.studio_gallery_list.count() == 1
    assert p.studio_gallery_list.item(0).data(panelmod.Qt.UserRole) == artifact

    p._studio_send("image")
    p._on_bus({
        "type": "studio.result", "action": "image", "ok": False,
        "message": "ComfyUI не доступен.", "gallery": [],
    })
    assert p.studio_out.toPlainText() == "ComfyUI не доступен."
    assert p.studio_prog.value() == 0 and p.studio_prog.isHidden()
    assert all(button.isEnabled() for button in p._studio_action_btns)
    assert p.studio_gallery_list.count() == 0


def _settings_restart_phase(phase):
    from PySide6.QtTest import QTest
    from noah import config

    with _open_panel(persist=True) as (p, app):
        p._switch_page(p.PAGE_SETTINGS)
        tabs = p._settings_tabs
        widgets = (p.ed_user_name, p.cb_island_minimal, p.ed_wake_word,
                   p.cb_index, p._privacy_pause_btn)
        assert tabs.count() == len(widgets)
        expected = ("Проверка настроек", True, "ровер", False)
        for i, widget in enumerate(widgets):
            tabs.setCurrentIndex(i)
            app.processEvents()
            assert tabs.currentIndex() == i
            assert tabs.currentWidget().isAncestorOf(widget), tabs.tabText(i)
            if phase == "write":
                if i in (0, 2):
                    widget.setText(expected[i])
                else:
                    if i != 4:
                        assert widget.isChecked() != expected[i]
                    widget.click()
                # Let the production debounce timer fire; never call save directly.
                QTest.qWait(850)
            elif i in (0, 2):
                assert widget.text() == expected[i]
            elif i == 4:
                assert p._privacy_pause_snapshot is not None
            else:
                assert widget.isChecked() == expected[i], tabs.tabText(i)
        if phase == "write":
            assert p.cb_settings_simple.isChecked()
            for query, expected_tab in (("контекст", 0), ("mobile", 1),
                                        ("microphone", 2), ("backup", 3), ("privacy", 4)):
                p._settings_search.setText(query)
                assert p._settings_matches.currentItem() is not None, query
                p._settings_search.returnPressed.emit()
                assert not p._settings_search.text(), query
                assert tabs.currentIndex() == expected_tab, query
                app.processEvents()
            assert not p.cb_settings_simple.isChecked()
            p._settings_search.setText("noah-no-such-setting")
            assert p._settings_matches.count() == 1
            p._settings_search.returnPressed.emit()
            assert tabs.currentIndex() == 4
            p._settings_search.clear()
            QTest.qWait(850)
        else:
            assert not p.cb_settings_simple.isChecked()
        cfg = config.load()
        assert cfg["ui"]["settings_simple"] is False
        assert cfg["user_name"] == expected[0]
        assert cfg["ui"]["island_minimal"] is expected[1]
        assert cfg["voice"]["wake_word"] == expected[2]
        assert cfg["files"]["index_enabled"] is expected[3]
        assert cfg["privacy"]["pause_restore"]
        assert cfg["screensense"]["enabled"] is False
        assert cfg["voice"]["wake_enabled"] is False


def test_all_settings_tabs_persist_across_process_restart(tmp_path):
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    env = dict(os.environ, NOAH_CONFIG_PATH=str(tmp_path / "config.json"),
               NOAH_DATA_DIR=str(tmp_path / "data"))
    script = ("import runpy, sys; "
              "runpy.run_path(sys.argv[1])['_settings_restart_phase'](sys.argv[2])")
    for phase in ("write", "read"):
        result = subprocess.run([sys.executable, "-c", script, str(Path(__file__).resolve()), phase],
                                env=env, cwd=root, capture_output=True, text=True,
                                encoding="utf-8", errors="replace", timeout=90)
        assert result.returncode == 0, f"{phase}:\n{result.stdout}\n{result.stderr}"


@pytest.mark.parametrize('approve', [False, True])
def test_recommendation_probe_requires_confirmation_and_keeps_selection(panel, monkeypatch, approve):
    from PySide6.QtCore import QSignalBlocker, QTimer
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QFileDialog, QMessageBox
    from noah.brains import llmfit, local_model_probe

    p, _ = panel
    endpoint, model_id = 'http://127.0.0.1:9875/v1', 'exact-model'
    estimate = llmfit.Recommendation(model_id, 'Q4_K_M', 1024, 1.0, 'good', 80)
    report = llmfit.RecommendationReport('ready', (llmfit.RecommendationRow(estimate, 'matched', model_id),),
                                         endpoint)
    calls, messages, modal_titles = [], [], []
    monkeypatch.setattr(QFileDialog, 'getOpenFileName', lambda *_: ('/trusted/llmfit.exe', ''))
    monkeypatch.setattr(QMessageBox, 'question', lambda *_: QMessageBox.StandardButton.Yes)
    monkeypatch.setattr(QMessageBox, 'information', lambda _, title, text: messages.append(text))
    monkeypatch.setattr(llmfit, 'inspect_local_models', lambda *_: report)
    monkeypatch.setattr(local_model_probe, 'probe_llamacpp', lambda *target: calls.append(target) or True)
    original_exec = QMessageBox.exec

    def exec_with_click(dialog):
        modal_titles.append(dialog.windowTitle())
        if dialog.windowTitle() == 'Рекомендации для этого ПК':
            button = next((b for b in dialog.buttons() if b.text() == 'Проверить запуск'), None)
        else:
            assert dialog.defaultButton() is dialog.button(QMessageBox.StandardButton.No)
            button = dialog.button(QMessageBox.StandardButton.Yes if approve else QMessageBox.StandardButton.No)
        assert button is not None
        QTimer.singleShot(0, button, button.click)
        return original_exec(dialog)

    monkeypatch.setattr(QMessageBox, 'exec', exec_with_click)
    engine, original_model = p.cmb_local_provider.currentText(), p.cb_model.currentText()
    try:
        with QSignalBlocker(p.cmb_local_provider), QSignalBlocker(p.cb_model):
            p.cmb_local_provider.setCurrentText('llamacpp')
            p.cb_model.setCurrentText('manual-model')
        p.btn_local_recommendations.click()
        for _ in range(100):
            QTest.qWait(25)
            if len(modal_titles) == 2 and p.btn_local_recommendations.isEnabled():
                break
        assert modal_titles == ['Рекомендации для этого ПК', 'Проверить запуск модели']
        assert calls == ([(endpoint, model_id)] if approve else [])
        assert bool(messages) == approve
        assert p.cb_model.currentText() == 'manual-model'
        assert p.btn_local_recommendations.isEnabled()
    finally:
        with QSignalBlocker(p.cmb_local_provider), QSignalBlocker(p.cb_model):
            p.cmb_local_provider.setCurrentText(engine)
            p.cb_model.setCurrentText(original_model)

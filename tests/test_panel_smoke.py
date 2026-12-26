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


def _qt_problem() -> str:
    code = "from PySide6.QtWidgets import QApplication; app = QApplication([])"
    try:
        result = subprocess.run([sys.executable, "-c", code], capture_output=True,
                                text=True, timeout=30, env=dict(os.environ))
    except (OSError, subprocess.TimeoutExpired) as exc:
        return str(exc)
    if result.returncode == 0:
        return ""
    return (result.stderr or result.stdout).strip()[-1000:] or f"Qt exited with {result.returncode}"


_QT_PROBLEM = _qt_problem()
if _QT_PROBLEM and os.environ.get("NOAH_REQUIRE_QT_SMOKE") == "1":
    pytest.fail(f"Mandatory Qt smoke test cannot start: {_QT_PROBLEM}", pytrace=False)
pytestmark = pytest.mark.skipif(bool(_QT_PROBLEM), reason=f"Qt unavailable: {_QT_PROBLEM}")


@pytest.fixture(scope="module")
def panel():
    """Настоящая панель, но БЕЗ записи в настройки хозяина.

    Panel при закрытии сохраняет геометрию окна в config.json — тест не
    имеет права менять боевой конфиг, поэтому cfgmod.save на время теста
    подменяется пустышкой (и восстанавливается в конце).
    """
    with _open_panel() as result:
        yield result


@pytest.fixture
def fresh_panel():
    # Layout measurements must not inherit another scenario's draft, page,
    # translated controls, window size, or pending layout work.
    with _open_panel() as result:
        yield result


@contextmanager
def _open_panel(*, persist=False):
    pytest.importorskip("PySide6")
    from PySide6.QtCore import QCoreApplication, QEvent
    from shiboken6 import isValid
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
        # The dummy bus never sends startup replies. On a slower runner the
        # real timeout would inject an unrelated system message mid-scenario.
        p._boot_timer.stop()
        yield p, app
    finally:
        try:
            if p is not None:
                # Closing a QWidget only hides it. Dispose the native objects
                # on the GUI thread while QApplication and the doubles still
                # exist, rather than letting Python process exit order do it.
                floating = (p.avatar, p.island, getattr(p, "_translator_popup", None))
                p._really_quit = True
                assert p.close()
                for widget in (*floating, p):
                    if widget is not None and isValid(widget):
                        widget.deleteLater()
                        QCoreApplication.sendPostedEvents(widget, QEvent.Type.DeferredDelete)
        finally:
            mp.undo()


def test_panel_final_close_does_not_reopen_avatar(fresh_panel):
    p, app = fresh_panel
    p.cfg.setdefault("ui", {})["show_avatar"] = True
    assert p.avatar is not None
    p.show()
    p.avatar.show()
    app.processEvents()
    assert p.avatar.isVisible()
    p._really_quit = True
    assert p.close()
    app.processEvents()
    assert not p.isVisible()
    assert not p.avatar.isVisible()


def test_panel_avatar_lifetime_does_not_affect_another_panel(fresh_panel):
    from PySide6.QtCore import QCoreApplication, QEvent
    from shiboken6 import isValid

    first, _app = fresh_panel
    first._show_avatar(True)
    original = first.avatar
    with _open_panel() as (second, _app):
        second._show_avatar(True)
        assert second.avatar is not original
        QCoreApplication.sendPostedEvents(original, QEvent.Type.DeferredDelete)
        assert isValid(original)
        second._show_avatar(False)
        assert second.avatar is None
    assert isValid(original)
    first.avatar.set_state("idle")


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
        assert p.stack.currentIndex() == (p.PAGE_CHAT if i == p.PAGE_AURORA else i)


def test_settings_whitelist_is_text(panel):
    """Страница настроек: whitelist host показан строками, а не кортежами."""
    p, _app = panel
    text = p.ed_hosts.toPlainText()
    assert text.strip(), "whitelist пуст — значит, склеились не те данные"
    for line in text.splitlines():
        # кортеж выглядел бы как ("api.z.ai", "мозг GLM") — repr питона
        assert not line.startswith("("), f"в тексте кортеж: {line!r}"
        assert "', '" not in line, f"в тексте кортеж: {line!r}"


def test_all_icons_render():
    """Use a clean Qt process; other tests may replace Qt modules with doubles."""
    code = """
from PySide6.QtWidgets import QApplication
from noah.ui import icons
app = QApplication([])
for name in icons.icon_names():
    icon = icons.qicon(name)
    assert icon is not None and not icon.isNull(), name
"""
    result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr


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
            tabs.setCurrentIndex(1)
            p.sl_aurora_artwork.setValue(67)
            QTest.qWait(850)
            assert p.cb_settings_simple.isChecked()
            for query, expected_tab in (("контекст", 0), ("mobile", 1),
                                        ("microphone", 2), ("backup", 3), ("privacy", 4)):
                p._settings_search.setText(query)
                assert p._settings_matches.currentItem() is not None, query
                p._settings_search.returnPressed.emit()
                assert not p._settings_search.text(), query
                assert tabs.currentIndex() == expected_tab, query
                app.processEvents()
            assert p.cb_settings_simple.isChecked()
            p._settings_search.setText("noah-no-such-setting")
            assert p._settings_matches.count() == 1
            p._settings_search.returnPressed.emit()
            assert tabs.currentIndex() == 4
            p._settings_search.clear()
            QTest.qWait(850)
        else:
            assert p.cb_settings_simple.isChecked()
            assert p.sl_aurora_artwork.value() == 67
            assert p._aurora_backdrop._scene_strength == .67
        cfg = config.load()
        assert cfg["ui"]["aurora_artwork"] == 67
        assert cfg["ui"]["settings_simple"] is True
        assert cfg["user_name"] == expected[0]
        assert cfg["ui"]["island_minimal"] is expected[1]
        assert cfg["voice"]["wake_word"] == expected[2]
        assert cfg["files"]["index_enabled"] is expected[3]
        assert cfg["privacy"]["pause_restore"]
        assert cfg["screensense"]["enabled"] is False
        assert cfg["voice"]["wake_enabled"] is False


@pytest.mark.checkup_ui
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


@pytest.mark.checkup_ui
def test_aurora_navigation_preserves_all_existing_pages(panel):
    p, _app = panel
    assert set(p._aurora_buttons) == {"chat", "tools", "settings"}
    assert p._sidebar_widget.isHidden()
    assert p._side_ears.parentWidget() is p.titlebar
    p.titlebar.start_btn.click()
    assert p.stack.currentIndex() == p.PAGE_CHAT and p._aurora_welcome
    assert p.titlebar.utility_bar.isHidden()
    assert not p._side_ears.isHidden()
    p._aurora_buttons["chat"].click()
    assert p.stack.currentIndex() == p.PAGE_CHAT
    assert p._aurora_buttons["chat"].isChecked()
    menu = p._aurora_tools_menu()
    try:
        entries = [action for item in menu.actions() if item.menu()
                   for action in item.menu().actions() if isinstance(action.data(), int)]
        assert sorted(a.data() for a in entries) == sorted(
            set(range(p.PAGE_AURORA)) - {p.PAGE_CHAT, p.PAGE_SETTINGS})
        for action in entries:
            action.trigger()
            assert p.stack.currentIndex() == action.data()
            assert p._aurora_buttons["tools"].isChecked()
        classic, commands = menu.actions()[-2:]
        classic.trigger()
        assert not p._sidebar_widget.isHidden()
        classic.trigger()
        assert p._sidebar_widget.isHidden() and p._subtab_bar.isHidden()
        was_hidden = p._command_dock.isHidden()
        commands.trigger()
        assert p._command_dock.isHidden() != was_hidden
        commands.trigger()
    finally:
        menu.deleteLater()
    p._aurora_buttons["settings"].click()
    assert p.stack.currentIndex() == p.PAGE_SETTINGS
    assert p._aurora_buttons["settings"].isChecked()


@pytest.mark.checkup_ui
def test_aurora_uses_existing_chat_draft_and_send_route(panel):
    p, _app = panel
    p.titlebar.start_btn.click()
    active_page = p.stack.currentWidget()
    assert p._aurora_input is p.input
    p.input.setText("Черновик")
    assert p._aurora_input.text() == "Черновик"
    p._aurora_input.setText("Запрос из Aurora")
    p._aurora_input.returnPressed.emit()
    sent = [m for m in p.bus.sent if m.get("type") == "chat.user"]
    assert sent[-1]["text"] == "Запрос из Aurora"
    assert p.stack.currentWidget() is active_page
    assert not p._aurora_welcome
    assert p.stack.currentIndex() == p.PAGE_CHAT
    assert p._aurora_buttons["chat"].isChecked()
    assert not p.input.text() and not p._aurora_input.text()


@pytest.mark.checkup_ui
def test_aurora_does_not_send_hidden_attachments(panel, tmp_path):
    p, _app = panel
    file = tmp_path / "notes.txt"
    file.write_text("notes", encoding="utf-8")
    p._add_attachments([str(file)])
    try:
        p._switch_page(p.PAGE_AURORA)
        p._aurora_input.setText("Черновик с вложением")
        start = len(p.bus.sent)
        p._aurora_input.returnPressed.emit()
        assert p.stack.currentIndex() == p.PAGE_CHAT
        assert p.input.text() == "Черновик с вложением"
        assert p._pending_attachments[0]["path"] == str(file)
        assert not any(msg["type"] == "chat.user" for msg in p.bus.sent[start:])
    finally:
        p._clear_attachments()
        p.input.clear()


@pytest.mark.checkup_ui
def test_aurora_tools_popup_is_localized_and_can_reopen(panel):
    p, app = panel
    previous_language = p._ui_lang
    try:
        p._apply_ui_language("en")
        p._open_aurora_tools()
        menu = p._aurora_open_menu
        assert menu is not None and menu.activeAction() is menu.actions()[0]
        entries = {a.data(): a.text() for group in menu.actions() if group.menu()
                   for a in group.menu().actions() if isinstance(a.data(), int)}
        from noah.i18n import tr
        assert entries[p.PAGE_REMIND] == tr("nav.remind", "en")
        p._open_aurora_tools()
        app.processEvents()
        assert p._aurora_open_menu is None
        p._open_aurora_tools()
        assert p._aurora_open_menu is not None
    finally:
        if getattr(p, "_aurora_open_menu", None) is not None:
            p._aurora_open_menu.close()
        p._apply_ui_language(previous_language)


@pytest.mark.checkup_ui
def test_aurora_header_keeps_controls_at_small_window_width(panel):
    from noah.ui.theme import make_qss

    p, app = panel
    original_qss = p.styleSheet()
    p._switch_page(p.PAGE_CHAT)
    p._focus_search()
    try:
        for scale in (80, 100, 140):
            p.setStyleSheet(make_qss(scale))
            app.processEvents()
            header = p.titlebar
            minimum = header.layout().minimumSize().width()
            expected_width = int(860 * scale / 100)
            assert minimum <= expected_width, (scale, minimum, expected_width)
            assert header.utility_row.indexOf(header.search) >= 0
            assert header.primary_row.indexOf(p._side_ears) >= 0
            assert not header.search.isHidden() and not p._side_ears.isHidden()
            assert header.search.accessibleName() == header.search.placeholderText()
            assert header.sub.isHidden()
    finally:
        p.setStyleSheet(original_qss)


def _aurora_restart_phase(phase, exit_route):
    from noah import config

    with _open_panel(persist=True) as (p, app):
        assert p.stack.currentIndex() == p.PAGE_CHAT and p._aurora_welcome
        if phase == "write":
            assert p._sidebar_widget.isHidden()
            assert p._command_dock.isHidden()
            menu = p._aurora_tools_menu()
            try:
                classic, controls = menu.actions()[-2:]
                assert not classic.isChecked() and not controls.isChecked()
                classic.trigger()
                controls.trigger()
            finally:
                menu.deleteLater()
        else:
            menu = p._aurora_tools_menu()
            try:
                assert all(action.isChecked() for action in menu.actions()[-2:])
            finally:
                menu.deleteLater()
        app.processEvents()
        assert not p._sidebar_widget.isHidden()
        assert not p._command_dock.isHidden()
        if phase == "write" and exit_route == "tray":
            p._quit_app()
            # Check before fixture teardown: its closeEvent could otherwise mask a bug.
            saved = config.load()["ui"]
            assert saved["classic_navigation"] and saved["auxiliary_controls"]
    ui = config.load()["ui"]
    assert ui["classic_navigation"] is True
    assert ui["auxiliary_controls"] is True


@pytest.mark.parametrize("exit_route", ["window", "tray"])
@pytest.mark.checkup_ui
def test_aurora_panel_choices_persist_across_process_restart(tmp_path, exit_route):
    from pathlib import Path

    script_path = Path(__file__).resolve()
    env = dict(os.environ, NOAH_CONFIG_PATH=str(tmp_path / "config.json"),
               NOAH_DATA_DIR=str(tmp_path / "data"))
    script = ("import runpy, sys; "
              "runpy.run_path(sys.argv[1])['_aurora_restart_phase'](sys.argv[2], sys.argv[3])")
    for phase in ("write", "read"):
        result = subprocess.run([sys.executable, "-c", script, str(script_path), phase, exit_route],
                                env=env, cwd=script_path.parents[1], capture_output=True,
                                text=True, encoding="utf-8", errors="replace", timeout=90)
        assert result.returncode == 0, f"{phase}:\n{result.stdout}\n{result.stderr}"


@pytest.mark.checkup_ui
def test_aurora_keyboard_routes_focus_the_composer(panel):
    from PySide6.QtGui import QKeySequence, QShortcut
    from noah.i18n import tr

    p, _app = panel
    shortcuts = {item.key().toString(QKeySequence.PortableText): item
                 for item in p.findChildren(QShortcut)}
    shortcuts["Ctrl+0"].activated.emit()
    assert p.stack.currentIndex() == p.PAGE_CHAT and p._aurora_welcome
    assert p.focusWidget() is p._aurora_input
    assert p._aurora_input.accessibleName() == tr("aurora.placeholder", p._ui_lang)
    shortcuts["Ctrl+2"].activated.emit()
    assert p.stack.currentIndex() == p.PAGE_CHAT
    assert p.focusWidget() is p.input


@pytest.mark.checkup_ui
def test_aurora_chat_uses_real_qt_message_cards(panel):
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QColor, QTextTable
    from PySide6.QtWidgets import QTextBrowser
    from noah.ui.theme import BG2

    p, _ = panel
    doc = QTextBrowser()
    doc.setHtml(p._bubble_html("user", "<local input>") + p._bubble_html("noah", "Answer"))
    cards = [frame for frame in doc.document().rootFrame().childFrames()
             if isinstance(frame, QTextTable)]
    assert len(cards) == 2
    assert cards[0].format().alignment() & Qt.AlignRight
    assert cards[1].format().alignment() & Qt.AlignLeft
    assert cards[0].cellAt(0, 0).format().background().color() == QColor("#392748")
    assert cards[1].cellAt(0, 0).format().background().color() == QColor(BG2)
    assert "<local input>" in doc.toPlainText()
    p._switch_page(p.PAGE_AURORA)
    assert p._aurora_backdrop._scene_dim_target == 0
    p._switch_page(p.PAGE_CHAT)
    assert p._aurora_backdrop._scene_dim_target == 181


@pytest.mark.checkup_ui
def test_aurora_tools_directory_exposes_every_legacy_section(panel):
    p, _ = panel
    p._aurora_buttons["tools"].click()
    assert p.stack.currentIndex() == p.PAGE_AURORA_TOOLS
    assert sorted(p._aurora_tool_buttons) == sorted(
        set(range(p.PAGE_AURORA)) - {p.PAGE_CHAT, p.PAGE_SETTINGS})
    search = p._aurora_tools_search
    files = p._aurora_tool_buttons[p.PAGE_FILES]
    search.setText(files.text())
    assert not files.isHidden()
    assert p._aurora_tool_buttons[p.PAGE_STUDIO].isHidden()
    search.setText("no-such-tool-xyz")
    assert not p._aurora_tools_empty.isHidden()
    search.clear()
    try:
        for index, button in p._aurora_tool_buttons.items():
            assert not button.isHidden()
            button.click()
            assert p.stack.currentIndex() == index
            p._aurora_buttons["tools"].click()
    finally:
        search.clear()


@pytest.mark.checkup_ui
def test_aurora_tools_keyboard_and_chat_history_toggle(panel):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    p, app = panel
    p.show()
    p._focus_aurora_tools()
    app.processEvents()
    search = p._aurora_tools_search
    assert search.hasFocus()
    search.setText("no-such-tool-xyz")
    QTest.keyClick(search, Qt.Key_Return)
    assert p.stack.currentIndex() == p.PAGE_AURORA_TOOLS
    assert p._aurora_tools_count.text().startswith("0 /")
    QTest.keyClick(search, Qt.Key_Escape)
    assert not search.text()
    search.setText(p._aurora_tool_buttons[p.PAGE_FILES].text())
    assert p._aurora_tools_count.text().startswith("1 /")
    QTest.keyClick(search, Qt.Key_Return)
    assert p.stack.currentIndex() == p.PAGE_FILES
    search.clear()

    p._switch_page(p.PAGE_CHAT)
    composer = p.input
    toggle = p._aurora_history_toggle
    toggle.click()
    assert p.chat_side.isHidden()
    assert p.input is composer
    toggle.click()
    assert not p.chat_side.isHidden()


@pytest.mark.checkup_ui
def test_aurora_section_path_and_empty_search_recovery(panel):
    p, app = panel
    p.show()
    p._focus_aurora_tools()
    app.processEvents()
    search = p._aurora_tools_search
    search.setText(p._aurora_tool_buttons[p.PAGE_FILES].text())
    p._aurora_tool_buttons[p.PAGE_FILES].click()
    assert not p._aurora_section_path.isHidden()
    assert p._aurora_section_name.text() == p._aurora_tool_buttons[p.PAGE_FILES].text()
    p._aurora_section_back.click()
    assert p.stack.currentIndex() == p.PAGE_AURORA_TOOLS
    assert p._aurora_section_path.isHidden()
    assert search.text() == p._aurora_tool_buttons[p.PAGE_FILES].text()
    search.setText("no-such-tool-xyz")
    assert not p._aurora_tools_empty_card.isHidden()
    p._aurora_tools_reset.click()
    assert not search.text()
    assert search.hasFocus()
    assert p._aurora_tools_empty_card.isHidden()


@pytest.mark.checkup_ui
def test_aurora_history_search_survives_refresh_and_opens_unique_match(panel, monkeypatch):
    p, _ = panel
    rows = [{"session": "a", "title": "План поездки в Хельсинки"},
            {"session": "b", "title": "План работы"}]
    p._fill_sessions(rows, "b")
    search = p._aurora_history_search
    opened = []
    monkeypatch.setattr(p, "_open_session_by_id", opened.append)
    search.setText("план")
    search.returnPressed.emit()
    assert not opened
    search.setText("ХЕЛЬСИНКИ план")
    p._fill_sessions(rows[::-1], "b")
    assert p.sessions_list.item(0).isHidden()
    assert not p.sessions_list.item(1).isHidden()
    search.returnPressed.emit()
    assert opened == ["a"]
    search.setText("нет такого")
    assert not p._aurora_history_no_match.isHidden()
    search.clear()
    assert all(not p.sessions_list.item(i).isHidden() for i in range(2))
    assert p._aurora_history_no_match.isHidden()
    assert p.recent_list.count() == 2


@pytest.mark.checkup_ui
def test_aurora_history_keyboard_focus_and_preference(panel, monkeypatch):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from noah.ui import panel_window_mixin

    p, app = panel
    p.show()
    p._switch_page(p.PAGE_CHAT)
    p._aurora_history_toggle.setChecked(False)
    p._switch_page(p.PAGE_AURORA)
    app.processEvents()
    search = p._aurora_history_search
    search.setText("draft filter")
    QTest.keyClick(p, Qt.Key_H, Qt.ControlModifier)
    assert not p._aurora_welcome
    assert not p.chat_side.isHidden()
    assert search.hasFocus() and search.selectedText() == "draft filter"
    QTest.keyClick(search, Qt.Key_Escape)
    assert not search.text() and search.hasFocus()
    QTest.keyClick(search, Qt.Key_Escape)
    assert p.input.hasFocus()
    p._aurora_history_toggle.setChecked(False)
    fresh = {"ui": {"welcome_wizard_done": True}}
    with monkeypatch.context() as mp:
        mp.setattr(panel_window_mixin.cfgmod, "load", lambda: fresh)
        saved = []
        mp.setattr(panel_window_mixin.cfgmod, "save", saved.append)
        p._remember_geometry()
        assert saved and saved[0]["ui"]["aurora_chat_history"] is False
        assert saved[0]["ui"]["welcome_wizard_done"] is True


@pytest.mark.checkup_ui
def test_aurora_recent_tools_are_unique_and_do_not_affect_search(panel):
    p, _ = panel
    pages = list(p._aurora_tool_buttons)[:5]
    for page in pages:
        p._switch_page(page)
    p._switch_page(pages[2])
    p._focus_aurora_tools()
    assert p._aurora_recent_pages == [pages[2], pages[4], pages[3], pages[1]]
    assert not p._aurora_recent_group.isHidden()
    assert p._aurora_tools_count.text() == "20 / 20"
    search = p._aurora_tools_search
    search.setText(p._aurora_tool_buttons[pages[2]].text())
    assert p._aurora_recent_group.isHidden()
    search.clear()
    assert not p._aurora_recent_group.isHidden()
    p._aurora_recent_buttons[1].click()
    assert p.stack.currentIndex() == pages[4]
    assert p._aurora_recent_pages[0] == pages[4]


@pytest.mark.checkup_ui
def test_aurora_history_keyboard_and_selection_survive_refresh(panel):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    p, app = panel
    p.show()
    p._focus_aurora_history()
    search = p._aurora_history_search
    items = [{"session": "a", "title": "Résumé du voyage"},
             {"session": "b", "title": "Résumé de Noël"},
             {"session": "c", "title": "Отчёт"}]
    p._fill_sessions(items, "a")
    search.setText("resume")
    app.processEvents()
    QTest.keyClick(search, Qt.Key_Up)
    assert p.sessions_list.hasFocus()
    assert p.sessions_list.currentItem().data(Qt.UserRole) == "b"
    p._fill_sessions(items[::-1], "a")
    assert p.sessions_list.currentItem().data(Qt.UserRole) == "b"
    search.setText("отчет")
    search.setFocus()
    QTest.keyClick(search, Qt.Key_Down)
    assert p.sessions_list.currentItem().data(Qt.UserRole) == "c"
    search.clear()


@pytest.mark.checkup_ui
def test_aurora_saved_history_batches_render_and_rejects_stale_sessions(panel, monkeypatch):
    p, _ = panel
    p._current_session = "active"
    original = p._flush_chat
    flushes = []
    def record_flush(**kwargs):
        flushes.append(kwargs)
        original(**kwargs)
    monkeypatch.setattr(p, "_flush_chat", record_flush)
    rows = [{"role": "user", "content": f"Message {n}"} for n in range(80)]
    p._handle_bus_memory_history({"session": "old", "items": rows}, "memory.history")
    assert not flushes
    p._handle_bus_memory_history({"session": "active", "items": rows}, "memory.history")
    assert flushes == [{"follow_new_message": True}]
    assert len(p._chat_records) == 80 and "Message 79" in p.chat_view.toPlainText()


@pytest.mark.checkup_ui
def test_aurora_transcript_export_uses_only_open_completed_messages(panel, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox

    p, _ = panel
    p._clear_chat()
    menu = p._aurora_history_menu
    menu.aboutToShow.emit()
    copy, save = menu.actions()[:2]
    assert not copy.isEnabled() and not save.isEnabled()
    p._append_bubble("user", "Запрос")
    p._append_bubble("assistant", "Ответ")
    p._chat_records[-1]["trace"] = {"private": "omitted trace"}
    p._stream_text = "unfinished streamed text"
    p.input.setText("unsent draft")
    menu.aboutToShow.emit()
    assert copy.isEnabled() and save.isEnabled()
    copy.trigger()
    exported = QApplication.clipboard().text()
    assert "Запрос" in exported and "Ответ" in exported
    assert all(text not in exported for text in ("omitted trace", "unfinished streamed text", "unsent draft"))
    path = tmp_path / "dialog.txt"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *args: (str(path), "*.txt"))
    save.trigger()
    assert path.read_text(encoding="utf-8") == exported
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *args: ("", ""))
    save.trigger()
    errors = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *args: errors.append(args))
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *args: (str(tmp_path), "*.txt"))
    save.trigger()
    assert len(errors) == 1 and tmp_path.is_dir()
    assert path.read_text(encoding="utf-8") == exported
    p._copy_last_reply()
    assert QApplication.clipboard().text() == "Ответ"
    p.input.clear()
    p._clear_chat()


@pytest.mark.checkup_ui
def test_aurora_conversation_options_export_without_history(panel):
    from PySide6.QtWidgets import QApplication

    p, app = panel
    p.show()
    p._switch_page(p.PAGE_CHAT)
    p._clear_chat()
    history = p._aurora_history_toggle
    options = p._aurora_chat_options
    had_history, had_options = history.isChecked(), options.isChecked()
    history.setChecked(False)
    options.setChecked(True)
    app.processEvents()
    menu = p._aurora_conversation_menu
    assert p.chat_side.isHidden() and menu.parentWidget().isVisible()
    assert menu is not p._aurora_history_menu
    assert len(menu.actions()) == 2  # No destructive history action here.
    menu.aboutToShow.emit()
    assert not any(action.isEnabled() for action in menu.actions())
    p._chat_records.extend([
        {"who": "assistant", "text": "    example()\n", "ts": "invalid"},
        {"who": "user", "text": "   "},
    ])
    menu.aboutToShow.emit()
    assert all(action.isEnabled() for action in menu.actions())
    menu.actions()[0].trigger()
    assert QApplication.clipboard().text().endswith("\n    example()\n\n")
    options.setChecked(had_options)
    history.setChecked(had_history)
    p._clear_chat()


@pytest.mark.checkup_ui
def test_aurora_clear_history_leaves_an_empty_non_exportable_chat(panel, monkeypatch):
    from PySide6.QtWidgets import QMessageBox

    p, _ = panel
    p._clear_chat()
    p._append_bubble("assistant", "Saved reply")
    sent = []
    monkeypatch.setattr(type(p.bus), "send", lambda _bus, msg: sent.append(msg))
    monkeypatch.setattr(QMessageBox, "question", lambda *args: QMessageBox.No)
    p._delete_all_sessions()
    assert not sent and p._aurora_transcript_text()
    monkeypatch.setattr(QMessageBox, "question", lambda *args: QMessageBox.Yes)
    p._delete_all_sessions()
    assert sent == [{"type": "memory.clear"}]
    assert p.chat_view.document().isEmpty() and not p._aurora_transcript_text()
    p._sessions_refresh.stop()


@pytest.mark.checkup_ui
def test_aurora_empty_chat_is_not_a_model_reply(panel):
    p, app = panel
    p.show()
    p._switch_page(p.PAGE_CHAT)
    p._new_session()
    app.processEvents()
    view = p.chat_view
    assert view.document().isEmpty()
    assert view._empty_panel.isVisible()
    assert not p._chat_records
    p._append_bubble("user", "Где файл?")
    assert view._empty_panel.isHidden()
    assert [entry["who"] for entry in p._chat_records] == ["user"]
    p._render_history([])
    assert view.document().isEmpty() and view._empty_panel.isVisible()


@pytest.mark.checkup_ui
def test_aurora_transcript_preserves_reading_position_during_stream(panel):
    from PySide6.QtTest import QTest

    p, app = panel
    p.show()
    p.resize(1000, 660)
    p._switch_page(p.PAGE_CHAT)
    p._clear_chat()
    for i in range(30):
        p._append_bubble("noah", f"Ответ {i}. " + "Текст длинного сообщения. " * 8)
    QTest.qWait(55)
    view = p.chat_view
    scroll = view.verticalScrollBar()
    assert scroll.maximum() > 500
    assert scroll.value() == scroll.maximum()
    cursor = view.document().find("длинного сообщения")
    view.setTextCursor(cursor)
    scroll.setValue(135)
    chosen = view.textCursor().selectedText()
    p._stream_text = "Отвечаю… " * 120
    p._flush_chat()
    assert scroll.value() == 135
    assert view.textCursor().selectedText() == chosen
    button = view._latest_button
    assert not button.isHidden()
    assert view.viewport().rect().contains(button.geometry())
    button.click()
    assert scroll.value() == scroll.maximum() and button.isHidden()
    scroll.setValue(135)
    p._append_bubble("user", "Новое сообщение")
    assert scroll.value() == scroll.maximum()
    p._clear_chat()
    assert view.toPlainText() == "" and button.isHidden()


@pytest.mark.checkup_ui
def test_aurora_chat_find_and_response_controls(panel):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    p, app = panel
    p.show()
    p.resize(960, 630)
    p._switch_page(p.PAGE_CHAT)
    p._aurora_history_toggle.setChecked(True)
    p._clear_chat()
    app.processEvents()
    assert p._aurora_chat_compact
    find_button = p._aurora_transcript_trigger
    label = find_button.accessibleName()
    assert label
    assert find_button.text() == (label if find_button.icon().isNull() else "")
    options = p._aurora_chat_options
    assert p._aurora_chat_options_panel.isHidden()
    options.click()
    assert p.agent_mode_cb.isVisible() and p.chat_unlimited_cb.isVisible()
    p.agent_mode_cb.setChecked(True)
    options.click()
    assert p._aurora_chat_options_panel.isHidden() and p.agent_mode_cb.isChecked()
    p._append_bubble("noah", "First Aurora marker")
    p._append_bubble("user", "Second aurora marker")
    p.input.setText("Черновик")
    p.input.setFocus()
    QTest.keyClick(p.input, Qt.Key_F, Qt.ControlModifier)
    assert p._aurora_transcript_query.hasFocus()
    search = p._aurora_transcript_query
    search.setText("AURORA MARKER")
    first = p._aurora_transcript_position
    assert first and len(p.chat_view.extraSelections()) == 1
    assert p._aurora_transcript_counter.text() == "1 / 2"
    QTest.keyClick(search, Qt.Key_Return)
    second = p._aurora_transcript_position
    assert second and second[0] > first[0]
    assert p._aurora_transcript_counter.text() == "2 / 2"
    QTest.keyClick(search, Qt.Key_F3, Qt.ShiftModifier)
    assert p._aurora_transcript_position == first
    QTest.keyClick(search, Qt.Key_F3)
    assert p._aurora_transcript_position == second
    p._stream_text = "An incoming message"
    p._flush_chat()
    assert p._aurora_transcript_position == second
    QTest.keyClick(search, Qt.Key_Return)
    assert p._aurora_transcript_position == first
    p._aurora_transcript_previous.click()
    assert p._aurora_transcript_position == second
    search.setText("no matching phrase")
    assert p._aurora_transcript_no_match.isVisible()
    assert not p._aurora_transcript_next.isEnabled()
    QTest.keyClick(search, Qt.Key_Escape)
    assert p._aurora_transcript_find.isHidden()
    assert not p.chat_view.extraSelections() and p.input.text() == "Черновик"
    p._focus_aurora_transcript_search()
    search.setText("marker")
    p._clear_chat()
    assert p._aurora_transcript_find.isHidden() and not search.text()


@pytest.mark.checkup_ui
def test_aurora_catalog_shortcut_keeps_unsent_draft(panel):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    p, app = panel
    p.show()
    p._focus_aurora_start()
    p.input.setText("draft")
    app.processEvents()
    QTest.keyClick(p.input, Qt.Key_K, Qt.ControlModifier | Qt.ShiftModifier)
    assert p.stack.currentIndex() == p.PAGE_AURORA_TOOLS
    assert p._aurora_tools_search.hasFocus()
    p._focus_aurora_start()
    assert p.input.text() == "draft"
    p.input.clear()


@pytest.mark.checkup_ui
def test_aurora_profile_switch_clears_unsent_draft_and_old_history(panel, tmp_path, monkeypatch):
    from noah.ui import panel_bus_core_state_handlers_mixin as handler

    p, _ = panel
    account = p._profile_v
    target = "aurora-test-profile"
    path = tmp_path / "private.txt"
    path.write_text("attachment", encoding="utf-8")
    p._fill_sessions([{"session": "previous", "title": "Previous profile"}], "previous")
    p.input.setText("unsent")
    p._add_attachments([str(path)])
    p._aurora_history_search.setText("Previous")
    with monkeypatch.context() as mp:
        mp.setattr(p, "cfg", p.cfg)
        mp.setattr(p, "_maybe_offer_wizard", lambda: None)
        mp.setattr(handler.cfgmod, "load", lambda: {"profiles": {"known": [account, target]}})
        p._handle_bus_profile_changed({"profile": target, "known": [account, target]}, "profile.changed")
        assert not p.input.text() and not p._pending_attachments
        assert not p._aurora_history_search.text() and p.sessions_list.count() == 0
        assert p.recent_list.count() == 0 and p.home_recent.count() == 0
        assert not p._chat_records and not p._aurora_transcript_text()
        p._handle_bus_profile_changed({"profile": account, "known": [account]}, "profile.changed")


@pytest.mark.checkup_ui
def test_aurora_compact_chat_restores_geometry_after_scale_change(panel, monkeypatch):
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QIcon, QPixmap

    p, _app = panel
    button = p._aurora_transcript_trigger
    original = button.icon()
    square = QPixmap(12, 12)
    square.fill(Qt.transparent)
    button.setIcon(QIcon(square))
    try:
        # Reapply the starting layout after injecting a renderer-independent
        # icon, then let the ordinary scale-change detection do the reflow.
        p._reflow_aurora_chat_actions(600, translated=True)
        for scale in (100, 125, 100):
            with monkeypatch.context() as mp:
                mp.setattr(p, "_ui_scale", scale)
                p._reflow_aurora_chat_actions(600)
                assert p._aurora_chat_compact
                assert button.text() == ""
                assert button.minimumWidth() == button.maximumWidth() == round(40 * scale / 100)
                assert p.chat_model_cb.maximumWidth() == round(182 * scale / 100)
    finally:
        button.setIcon(original)
        p._reflow_aurora_chat_actions(p._chat_panel.width(), translated=True)


@pytest.mark.checkup_ui
def test_aurora_attachment_tray_keeps_one_draft_and_removes_files_individually(panel, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QFileDialog

    p, app = panel
    p._clear_attachments()
    p._switch_page(p.PAGE_AURORA)
    p.input.setText("draft")
    monkeypatch.setattr(QFileDialog, "getOpenFileNames", lambda *a: ([], ""))
    p._aurora_attach()
    assert p._aurora_welcome and p.input.text() == "draft"
    files = [tmp_path / f"document-{i}.txt" for i in range(8)]
    for file in files:
        file.write_text("attachment example", encoding="utf8")
    assert p._add_attachments([str(f) for f in files[:6]])
    assert not p._add_attachments([str(files[6])])
    assert len(p._pending_attachments) == p._aurora_attachment_flow.count() == 6
    assert p.attach_bar.parent() is p._chat_composer and not p.attach_bar.isHidden()
    p._aurora_attachment_flow.itemAt(0).widget().click()
    assert len(p._pending_attachments) == 5
    assert p._pending_attachments[0]["path"] == str(files[1])
    assert p.input.text() == "draft"
    start = len(p.bus.sent)
    p._aurora_send()
    app.processEvents()
    assert not p._aurora_welcome and p.input.text() == "draft"
    assert not any(msg["type"] == "chat.user" for msg in p.bus.sent[start:])
    p._send_from_composer()
    outbound = [msg for msg in p.bus.sent[start:] if msg["type"] == "chat.user"]
    assert len(outbound) == 1
    assert [item["path"] for item in outbound[0]["attachments"]] == [str(file) for file in files[1:6]]
    assert p.attach_bar.isHidden()
    p.input.setText("draft")
    assert p._add_attachments([str(files[7])])
    p.attach_clear_btn.click()
    assert p.attach_bar.isHidden() and p._aurora_attachment_flow.count() == 0
    assert p.input.text() == "draft"
    p.input.clear()


@pytest.mark.checkup_ui
def test_aurora_tool_categories_combine_with_search_and_keep_back_context(panel):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    p, app = panel
    p.show()
    p._focus_aurora_tools()
    search = p._aurora_tools_search
    category = next(i for i, (_, tools) in enumerate(p._ALL_GROUPS_SPEC, 1)
                    if any(page == p.PAGE_FILES for page, _, _ in tools))
    p._aurora_tools_categories.button(category).click()
    assert not p._aurora_tool_buttons[p.PAGE_FILES].isHidden()
    assert p._aurora_tool_buttons[p.PAGE_STUDIO].isHidden()
    search.setText(p._aurora_tool_buttons[p.PAGE_STUDIO].text())
    assert not p._aurora_tools_empty_card.isHidden()
    p._aurora_tools_reset.click()
    assert p._aurora_tools_categories.checkedId() == 0 and not search.text()
    p._aurora_tools_categories.button(category).click()
    search.setText(p._aurora_tool_buttons[p.PAGE_FILES].text())
    search.setFocus()
    app.processEvents()
    QTest.keyClick(search, Qt.Key_Down)
    assert p._aurora_tool_buttons[p.PAGE_FILES].hasFocus()
    QTest.keyClick(p._aurora_tool_buttons[p.PAGE_FILES], Qt.Key_Space)
    assert p.stack.currentIndex() == p.PAGE_FILES
    p._aurora_section_back.click()
    assert p._aurora_tools_categories.checkedId() == category
    assert search.text() == p._aurora_tool_buttons[p.PAGE_FILES].text()
    result = p._aurora_tool_buttons[p.PAGE_FILES]
    assert result.hasFocus()
    QTest.keyClick(result, Qt.Key_Escape)
    assert search.hasFocus() and p._aurora_tools_categories.checkedId() == category
    assert search.text() == result.text()
    QTest.keyClick(search, Qt.Key_Escape)
    assert p._aurora_tools_categories.checkedId() == 0 and not search.text()


@pytest.mark.checkup_ui
def test_aurora_settings_search_keyboard_and_live_appearance(panel):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    p, app = panel
    p.show()
    p.resize(900, 640)
    p._switch_page(p.PAGE_SETTINGS)
    p.cb_settings_simple.setFocus()
    app.processEvents()
    QTest.keyClick(p.cb_settings_simple, Qt.Key_F, Qt.ControlModifier)
    search = p._settings_search
    assert search.hasFocus()
    search.setText("no-such-option")
    assert p._settings_result_count.text() == "0"
    QTest.keyClick(search, Qt.Key_Escape)
    assert not search.text() and p._settings_matches.isHidden()
    search.setText("и")
    assert p._settings_matches.count() > 1
    QTest.keyClick(search, Qt.Key_Down)
    assert p._settings_matches.currentRow() == 1
    QTest.keyClick(search, Qt.Key_Up)
    assert p._settings_matches.currentRow() == 0
    search.setText("backdrop")
    QTest.keyClick(search, Qt.Key_Return)
    app.processEvents()
    assert p._settings_tabs.currentIndex() == 1
    assert p._settings_highlight.property("auroraSettingTarget") is True
    assert p._settings_highlight.isAncestorOf(p.sl_aurora_artwork)
    assert not search.text()
    p.sl_aurora_artwork.setValue(35)
    assert p._aurora_backdrop._scene_strength == .35
    p.cb_aurora_motion.setChecked(False)
    assert not p._aurora_backdrop._ambient_timer.isActive()
    p.cb_aurora_motion.setChecked(True)
    assert p._aurora_backdrop._ambient_timer.isActive()
    p._clear_settings_highlight()
    assert p._settings_highlight is None


@pytest.mark.checkup_ui
def test_aurora_background_is_shared_across_sections(panel):
    p, app = panel
    p.show()
    app.processEvents()
    backdrop = p._aurora_backdrop
    p._switch_page(p.PAGE_AURORA)
    backdrop.grab()
    scene = backdrop._scene_cache.cacheKey()
    for index in (p.PAGE_CHAT, p.PAGE_AURORA_TOOLS, p.PAGE_FILES, p.PAGE_SETTINGS):
        p._switch_page(index)
        backdrop.grab()
        assert p._aurora_backdrop is backdrop
        assert backdrop._scene_cache.cacheKey() == scene
        assert backdrop._ambient_timer.isActive()
        assert backdrop._scene_dim_target == (181 if index == p.PAGE_CHAT else 198)
    backdrop.set_ambient_motion(False)
    assert backdrop._scene_dim == 198
    assert not backdrop._ambient_timer.isActive()
    backdrop.set_ambient_motion(True)


@pytest.mark.checkup_ui
def test_aurora_background_keeps_proportions_and_can_pause(panel):
    from PySide6.QtTest import QTest
    from noah.ui.panel_components import Backdrop

    _, _app = panel
    backdrop = Backdrop()
    try:
        backdrop.resize(1010, 680)
        backdrop.set_aurora_section(welcome=True)
        backdrop.show()
        backdrop.grab()
        a, b = backdrop._scene.size(), backdrop._scene_cache.size()
        assert b.width() > 0 and b.height() > 0
        assert abs(a.width() * b.height() - a.height() * b.width()) <= a.width()
        assert backdrop._ambient_timer.isActive()
        before = backdrop._phase
        QTest.qWait(120)
        assert backdrop._phase != before
        backdrop.set_ambient_motion(False)
        assert not backdrop._ambient_timer.isActive()
        backdrop.set_ambient_motion(True)
        backdrop.hide()
        assert not backdrop._ambient_timer.isActive()
    finally:
        backdrop.close()


@pytest.mark.checkup_ui
def test_aurora_typography_and_controls_fit_across_languages_and_scales(fresh_panel):
    from PySide6.QtCore import QPoint, QSize
    from PySide6.QtGui import QFontInfo
    from PySide6.QtTest import QTest
    from noah.i18n import SUPPORTED_LANGUAGES, tr
    from noah.ui.theme import aurora_font_families, make_qss

    p, _app = fresh_panel
    history = p._aurora_history_toggle
    options = p._aurora_chat_options
    p.show()
    p._focus_aurora_chat()
    options.setChecked(True)
    for scale in (100, 140):
        p._ui_scale = scale
        p.setStyleSheet(make_qss(scale))
        p.setMinimumSize(round(860 * scale / 100), round(560 * scale / 100))
        p.resize(p.minimumSize())
        p._resize_aurora_composer()
        assert p.send_btn.height() == p.input.height() == round(42 * scale / 100)
        assert p.attach_btn.iconSize() == QSize(round(18 * scale / 100), round(18 * scale / 100))
        for lang in SUPPORTED_LANGUAGES:
            p._apply_ui_language(lang)
            for sidebar in (True, False):
                history.setChecked(sidebar)
                bar = p._aurora_chat_options_panel
                export = p._aurora_conversation_menu.parentWidget()
                assert export.text() == tr("aurora.conversation_export", lang)

                def layout_problem():
                    # Native font metrics may wrap the options onto two rows.
                    for name, control in (("export", export), ("unlimited", p.chat_unlimited_cb),
                                          ("agent", p.agent_mode_cb)):
                        corner = QPoint(control.width() - 1, control.height() - 1)
                        if not (control.isVisible() and bar.rect().contains(control.mapTo(bar, QPoint()))
                                and bar.rect().contains(control.mapTo(bar, corner))):
                            return f"{name} outside options"
                    if p.send_btn.width() < p.send_btn.sizeHint().width():
                        return "send below size hint"
                    corner = QPoint(p.send_btn.width() - 1, p.send_btn.height() - 1)
                    if not p.rect().contains(p.send_btn.mapTo(p, corner)):
                        return "send outside panel"
                    if abs(history.geometry().center().y() - p.chat_model_cb.geometry().center().y()) > 1:
                        return "history and model not aligned"
                    return None

                # A single processEvents() need not drain layout requests
                # posted by another relayout, particularly on Windows.
                for _ in range(20):
                    QTest.qWait(10)
                    problem = layout_problem()
                    if problem is None:
                        break
                assert problem is None, (scale, lang, sidebar, problem)
    body, _display = aurora_font_families()
    if body != "sans-serif":
        assert QFontInfo(p.input.font()).family() == body
        assert QFontInfo(p.chat_view.font()).family() == body


@pytest.mark.checkup_ui
def test_aurora_flow_rows_center_different_controls_without_double_margins(panel):
    from PySide6.QtCore import QRect
    from PySide6.QtWidgets import QPushButton, QWidget
    from noah.ui.panel_helpers import FlowLayout

    box = QWidget()
    layout = FlowLayout(box, margin=7, spacing=8, center_rows=True)
    short, tall, next_row = (QPushButton(box) for _ in range(3))
    for widget, height in ((short, 24), (tall, 36), (next_row, 30)):
        widget.setFixedSize(60, height)
        layout.addWidget(widget)
    layout.setGeometry(QRect(0, 0, 155, 88))
    assert layout.heightForWidth(155) == 2 * 7 + 36 + 8 + 30
    assert short.geometry().center().y() == tall.geometry().center().y()
    assert next_row.y() == tall.geometry().bottom() + 1 + 8
    tall.hide()
    layout.setGeometry(QRect(0, 0, 155, 44))
    assert layout.heightForWidth(155) == 2 * 7 + 30
    assert short.geometry().center().y() == next_row.geometry().center().y()


@pytest.mark.checkup_ui
def test_aurora_tools_starters_open_real_routes_and_do_not_duplicate_search_results(panel):
    p, app = panel
    p.show()
    p._focus_aurora_tools()
    p._reset_aurora_tools_search()
    app.processEvents()
    count = len(p._aurora_tool_buttons)
    assert p._aurora_tools_count.text() == f"{count} / {count}"
    assert p._aurora_tool_starters.isVisible()
    for page, button in p._aurora_starter_buttons.items():
        assert page in p._aurora_tool_buttons and button.isVisible()
        button.click()
        assert p.stack.currentIndex() == page
        p._aurora_section_back.click()
        assert p.stack.currentIndex() == p.PAGE_AURORA_TOOLS
        p._aurora_tools_search.setText(button.text())
        assert p._aurora_tool_starters.isHidden()
        assert p._matching_aurora_tools() == [p._aurora_tool_buttons[page]]
        assert p._aurora_tools_count.text() == f"1 / {count}"
        p._open_single_aurora_tool()
        assert p.stack.currentIndex() == page
        p._aurora_section_back.click()
        p._reset_aurora_tools_search()


@pytest.mark.checkup_ui
def test_aurora_settings_shortcuts_and_search_keep_simple_mode(panel):
    p, app = panel
    p.show()
    p._switch_page(p.PAGE_SETTINGS)
    p.cb_settings_simple.setChecked(True)
    app.processEvents()
    assert set(p._settings_starter_buttons) == {
        "aurora.settings_name", "aurora.settings_look", "aurora.settings_audio", "aurora.settings_privacy",
        "aurora.settings_mobile",
    }
    for name, index in (("name", 0), ("look", 1), ("audio", 2), ("privacy", 4), ("mobile", 1)):
        button = p._settings_starter_buttons[f"aurora.settings_{name}"]
        assert button.isVisible()
        button.click()
        assert p._settings_tabs.currentIndex() == index
        assert p._settings_highlight.isVisible()
        assert p.cb_settings_simple.isChecked()
    search = p._settings_search
    search.setText("backup")
    assert p._settings_starters.isHidden()
    p._open_settings_match()
    extra = p._settings_revealed
    assert extra in p._settings_extra and extra.isVisible()
    assert p._settings_starters.isVisible() and p.cb_settings_simple.isChecked()
    p._settings_tabs.setCurrentIndex(1)
    assert extra.isHidden() and p._settings_revealed is None
    search.setText("backup")
    p._open_settings_match()
    assert extra.isVisible()
    p._switch_page(p.PAGE_CHAT)
    assert extra.isHidden() and p._settings_revealed is None


@pytest.mark.checkup_ui
def test_aurora_welcome_button_keeps_rounded_geometry_at_126_percent(panel):
    from PySide6.QtCore import QSize
    from noah.ui.theme import make_qss

    p, app = panel
    saved = p._ui_scale, p.styleSheet(), p.size(), p.minimumSize()
    try:
        p.show()
        p._focus_aurora_start()
        for scale in (100, 126, 140, 100):
            p._ui_scale = scale
            p.setStyleSheet(make_qss(scale))
            p.setMinimumSize(round(860 * scale / 100), round(560 * scale / 100))
            p.resize(p.minimumSize())
            p._resize_aurora_composer()
            app.processEvents()
            side = round(42 * scale / 100)
            assert p.send_btn.size() == QSize(side, side)
            parent = p.send_btn.parentWidget()
            shot = parent.grab()
            image = shot.toImage()
            dpr = shot.devicePixelRatio()
            x, y = p.send_btn.x(), p.send_btn.y()
            corner = image.pixelColor(round((x + 2) * dpr), round((y + 2) * dpr))
            face = image.pixelColor(round((x + side / 2) * dpr), round((y + 4) * dpr))
            assert abs(corner.lightness() - face.lightness()) > 60, scale
        p._focus_aurora_chat()
        p._focus_aurora_start()
        assert p.send_btn.minimumSize() == p.send_btn.maximumSize()
    finally:
        p._ui_scale, sheet, size, minimum = saved
        p.setStyleSheet(sheet)
        p.setMinimumSize(minimum)
        p.resize(size)
        p._resize_aurora_composer()


@pytest.mark.checkup_ui
def test_aurora_tools_normalizes_labels_once_per_translation(panel, monkeypatch):
    from noah.ui import panel_shell_controls_mixin as tools

    p, _ = panel
    p._reset_aurora_tools_search()
    p._aurora_tool_search_cache.clear()
    normalize = tools.catalog_search_text
    calls = []
    monkeypatch.setattr(tools, "catalog_search_text", lambda text: calls.append(text) or normalize(text))
    p._filter_aurora_tools("fixture first")
    assert len(calls) == 1 + len(p._aurora_tool_buttons)
    calls.clear()
    p._filter_aurora_tools("fixture second")
    assert calls == ["fixture second"]
    button = p._aurora_tool_buttons[p.PAGE_FILES]
    previous = button.text()
    try:
        button.setText("Translated fixture label")
        calls.clear()
        p._filter_aurora_tools("translated fixture label")
        assert len(calls) == 2
        assert p._matching_aurora_tools() == [button]
    finally:
        button.setText(previous)
        p._reset_aurora_tools_search()


@pytest.mark.checkup_ui
def test_aurora_new_chat_with_history_hidden_and_from_welcome(panel):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    p, app = panel
    p.show()
    p.activateWindow()
    p._focus_aurora_chat()
    app.processEvents()
    history = p._aurora_history_toggle
    original = history.isChecked()
    try:
        history.setChecked(False)
        p.input.setText("Keep this draft")
        p._append_bubble("assistant", "Previous conversation")
        assert p._aurora_new_chat.isVisible()
        start = len(p.bus.sent)
        p._aurora_new_chat.click()
        app.processEvents()
        assert p.input.hasFocus() and p.input.text() == "Keep this draft"
        assert not p._chat_records
        assert sum(msg["type"] == "chat.new_session" for msg in p.bus.sent[start:]) == 1
        history.setChecked(True)
        assert p._aurora_new_chat.isHidden()
        p._focus_aurora_start()
        app.processEvents()
        start = len(p.bus.sent)
        QTest.keyClick(p.input, Qt.Key_N, Qt.ControlModifier)
        assert not p._aurora_welcome and p.input.text() == "Keep this draft"
        assert sum(msg["type"] == "chat.new_session" for msg in p.bus.sent[start:]) == 1
    finally:
        history.setChecked(original)
        p.input.clear()


@pytest.mark.checkup_ui
def test_aurora_followup_is_editable_and_preserves_draft_and_attachments(panel, tmp_path):
    p, app = panel
    p.show()
    p.activateWindow()
    p._focus_aurora_chat()
    app.processEvents()
    file = tmp_path / "draft.txt"
    file.write_text("example", encoding="utf-8")
    try:
        p._add_attachments([str(file)])
        p.input.setText("Existing draft.")
        p.input.selectAll()
        p._set_chat_followups([{"label": "⚡ Summarize", "prompt": "Summarize the answer."}])
        start = len(p.bus.sent)
        p._followup_buttons[0].click()
        app.processEvents()
        assert p.input.text() == "Existing draft. Summarize the answer."
        assert p.input.hasFocus() and [item["path"] for item in p._pending_attachments] == [str(file)]
        assert not any(msg["type"] == "chat.user" for msg in p.bus.sent[start:])
        p.input.undo()
        assert p.input.text() == "Existing draft."
    finally:
        p.input.clear()
        p._clear_attachments()
        p._set_chat_followups([])


@pytest.mark.checkup_ui
def test_aurora_history_distinguishes_empty_filtered_and_open_conversation(panel):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from noah.ui.panel_components import AuroraHistoryDelegate

    p, app = panel
    p.show()
    p.activateWindow()
    p._focus_aurora_history()
    app.processEvents()
    search = p._aurora_history_search
    search.clear()
    p._fill_sessions([], "")
    assert p._aurora_history_empty.isVisible() and p._aurora_history_count.isHidden()
    p._fill_sessions([{"session": "a", "title": "First"}, {"session": "b", "title": "Second"}], "a")
    assert p._aurora_history_count.text() == "2" and p._aurora_history_empty.isHidden()
    first, second = p.sessions_list.item(0), p.sessions_list.item(1)
    active = AuroraHistoryDelegate.active_role()
    assert first.text() == "First" and first.data(active) and not second.data(active)
    search.setText("absent")
    assert p._aurora_history_count.text() == "0/2" and p._aurora_history_no_match.isVisible()
    search.setText("second")
    QTest.keyClick(search, Qt.Key_Down)
    assert p.sessions_list.hasFocus() and p._aurora_history_count.text() == "1/2"
    QTest.keyClick(p.sessions_list, Qt.Key_Escape)
    assert search.hasFocus() and search.selectedText() == "second"
    QTest.keyClick(search, Qt.Key_Return)
    assert not first.data(active) and second.data(active)
    search.clear()
    p._new_session()
    assert not second.data(active)
    p._fill_sessions([], "")


@pytest.mark.checkup_ui
def test_aurora_attachment_review_keeps_draft_when_a_file_disappears(panel, tmp_path):
    p, app = panel
    p.show()
    p._focus_aurora_chat()
    files = [tmp_path / f"upload {index}.txt" for index in range(7)]
    for file in files:
        file.write_text("draft example", encoding="utf-8")
    p.input.setText("Compare these files")
    try:
        assert p._add_attachments([str(file) for file in files])
        assert p._aurora_attachment_flow.count() == 6
        assert "6/6" in p.attach_lbl.text()
        file = files[0]
        file.unlink()
        start = len(p.bus.sent)
        p._send_from_composer()
        app.processEvents()
        assert not any(msg["type"] == "chat.user" for msg in p.bus.sent[start:])
        assert p.input.text() == "Compare these files"
        assert p._aurora_attachment_warning.isVisible()
        first = p._aurora_attachment_flow.itemAt(0).widget()
        assert first.property("missing") and file.name in first.accessibleName()
        first.click()
        assert p._aurora_attachment_warning.isHidden()
        assert "5/6" in p.attach_lbl.text()
        p._send_from_composer()
        outbound = [msg for msg in p.bus.sent[start:] if msg["type"] == "chat.user"]
        assert len(outbound) == 1
        assert [item["path"] for item in outbound[0]["attachments"]] == [str(file) for file in files[1:6]]
    finally:
        p.input.clear()
        p._clear_attachments()
        p._clear_chat()


@pytest.mark.checkup_ui
def test_aurora_artifact_preview_copies_source_and_keeps_transcript_selection(panel):
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QTextCursor
    from PySide6.QtWidgets import QApplication

    p, app = panel
    p.show()
    p._focus_aurora_chat()
    p._clear_chat()
    p._append_bubble("assistant", "Keep this selected text.")
    p._toggle_artifact_panel()
    app.processEvents()
    assert p._aurora_artifact_empty.isVisible()
    assert all(not button.isEnabled() for button in p._aurora_artifact_actions)
    cursor = p.chat_view.document().find("selected text")
    assert not cursor.isNull()
    p.chat_view.setTextCursor(QTextCursor(cursor))
    p._update_artifact_from_text("```python\n    print('hello')\n```")
    assert p.artifact_view.isVisible() and not p._aurora_artifact_empty.isVisible()
    assert p.artifact_view.toPlainText() == "    print('hello')"
    p._aurora_artifact_actions[0].click()
    assert QApplication.clipboard().text() == "    print('hello')"
    p._close_aurora_artifact_panel()
    assert p.artifact_panel.isHidden()
    assert p.chat_view.textCursor().selectedText() == "selected text"
    p._toggle_artifact_panel()
    assert p.chat_view.textCursor().selectedText() == "selected text"
    assert p.chat_split.orientation() in (Qt.Horizontal, Qt.Vertical)
    p._clear_chat()
    assert not p._last_artifact_raw and all(not button.isEnabled() for button in p._aurora_artifact_actions)


@pytest.mark.checkup_ui
def test_aurora_files_search_keeps_results_scoped_and_requires_explicit_smart_request(panel, tmp_path, monkeypatch):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QMessageBox

    p, app = panel
    p.show()
    p.activateWindow()
    p._switch_page(p.PAGE_FILES)
    app.processEvents()
    p._fs_set_root(str(tmp_path))
    p.fs_address.setText(str(tmp_path / "selected-file.txt"))
    search = p.files_search
    p.fs_address.setFocus()
    QTest.keyClick(p.fs_address, Qt.Key_F, Qt.ControlModifier)
    assert search.hasFocus()
    search.setText("draft")
    p._files_find_button.click()
    first = p.bus.sent[-1]
    assert first["type"] == "files.search" and first["current_dir"] == str(tmp_path)
    search.setText("invoice")
    search.setFocus()
    before = len(p.bus.sent)
    QTest.keyClick(search, Qt.Key_Return)
    requests = [msg for msg in p.bus.sent[before:] if msg["type"] == "files.search"]
    assert len(requests) == 1
    latest = requests[0]
    assert latest["request_id"] != first["request_id"]
    item = {"path": str(tmp_path / "invoice.txt"), "name": "invoice.txt", "dir": str(tmp_path)}
    p._handle_bus_files_results({"items": [item], "request_id": first["request_id"]}, "files.results")
    assert not p.files_list.count()
    before = len(p.bus.sent)
    p._handle_bus_files_results({"items": [], "request_id": latest["request_id"]}, "files.results")
    assert len(p.bus.sent) == before and p._files_smart_button.isVisible()
    monkeypatch.setattr(QMessageBox, "question", lambda *args: QMessageBox.No)
    p._files_smart_button.click()
    assert len(p.bus.sent) == before
    monkeypatch.setattr(QMessageBox, "question", lambda *args: QMessageBox.Yes)
    p._files_smart_button.click()
    smart = p.bus.sent[-1]
    assert smart["type"] == "files.smart_search"
    p._handle_bus_files_results({"items": [item], "smart": True, "request_id": smart["request_id"]}, "files.results")
    assert p.files_list.count() == 1 and not p._files_result_actions[0].isEnabled()
    p.files_list.setCurrentRow(0)
    assert all(button.isEnabled() for button in p._files_result_actions)
    p._files_result_actions[0].click()
    assert p.bus.sent[-1] == {"type": "files.open", "path": item["path"]}
    p._handle_bus_files_results({"items": [], "status": {"opened": item["path"]}}, "files.results")
    assert p.files_list.count() == 1
    p._switch_page(p.PAGE_CHAT)
    start = len(p.bus.sent)
    p._switch_page(p.PAGE_FILES)
    assert p.files_list.count() == 1
    assert not any(msg["type"] == "files.search" for msg in p.bus.sent[start:])
    search.clear()
    assert not p.files_list.count() and not p._files_find_button.isEnabled()
    p._fs_goto("")


@pytest.mark.checkup_ui
def test_aurora_explorer_localizes_headers_without_resetting_navigation(panel, tmp_path, monkeypatch):
    from PySide6.QtCore import Qt
    from noah.i18n.strings import STRINGS

    p, app = panel
    p._switch_page(p.PAGE_FILES)
    app.processEvents()
    target = tmp_path / 'report.txt'
    target.write_text('example', encoding='utf-8')
    p._fs_set_root(str(tmp_path))
    root = p.fs_tree.rootIndex()
    p.files_search.setText('report')
    p._files_find_button.click()
    request = p.bus.sent[-1]
    p._handle_bus_files_results({'items': [{'name': target.name, 'path': str(target),
                                           'dir': str(tmp_path)}],
                                'request_id': request['request_id'], 'status': {'files': 1}}, 'files.results')
    p.fs_address.setText(str(target))
    p._fs_go_address()
    assert p.fs_tree.rootIndex() == root
    assert p.files_list.count() == 1
    assert not p.fs_navigation_notice.isHidden()
    for lang, texts in STRINGS.items():
        p._apply_ui_language(lang)
        assert [p.fs_model.headerData(i, Qt.Horizontal) for i in range(4)] == [
            texts['aurora.files_' + key] for key in ('name', 'size', 'type', 'modified')]
        assert p.fs_address.placeholderText() == texts['aurora.files_address']
        assert p.files_result.text() == texts["aurora.files_found"].format(count=1)
        assert p._files_result_actions[1].text() == texts["aurora.files_reveal"]
        assert p.fs_navigation_notice.text() == texts['aurora.files_not_folder'].format(path=target)
        assert p.files_status_label.text() == texts['aurora.files_index_count'].format(
            count=1, state=texts['aurora.files_index_ready'])
        assert p.fs_tree.rootIndex() == root and p.files_list.count() == 1
    monkeypatch.setattr(p, '_fs_quick_dir', lambda _kind: '')
    p._fs_goto('Desktop')
    assert p.fs_tree.rootIndex() == root
    assert p.fs_navigation_notice.text() == p._aurora_text('aurora.files_unavailable')
    p._fs_up()
    assert p.fs_navigation_notice.isHidden()
    assert p._fs_root_dir == str(tmp_path.parent)


@pytest.mark.checkup_ui
def test_aurora_explorer_compact_places_menu_preserves_every_destination(panel, monkeypatch):
    from PySide6.QtWidgets import QPushButton

    p, app = panel
    p.show()
    p._switch_page(p.PAGE_FILES)
    app.processEvents()
    page = p.stack.widget(p.PAGE_FILES)
    menu_button = page.findChild(QPushButton, 'auroraFilePlaces')
    p._apply_ui_language('en')
    previous_size = p.size()
    destinations = []
    monkeypatch.setattr(p, '_fs_goto', destinations.append)
    try:
        p.resize(860, 560)
        app.processEvents()
        p._reflow_explorer_places()
        assert not menu_button.isHidden()
        actions = menu_button.menu().actions()
        assert len(actions) == len(p._fs_chips) == 7
        assert [action.text() for action in actions] == [button.text() for button in p._fs_chips]
        for action in actions:
            action.trigger()
        assert destinations == ['', 'Desktop', 'Downloads', 'Documents', 'Pictures', 'Music', 'Videos']
        p.resize(1800, 760)
        app.processEvents()
        p._reflow_explorer_places()
        assert menu_button.isHidden() and all(button.isVisible() for button in p._fs_chips)
        p.resize(860, 560)
        app.processEvents()
        assert not menu_button.isHidden()
    finally:
        p.resize(previous_size)
        p._apply_ui_language(p.cfg.get('ui', {}).get('lang', 'ru'))


@pytest.mark.checkup_ui
def test_aurora_explorer_address_and_folder_history_are_keyboard_scoped(panel, tmp_path):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    p, app = panel
    child = tmp_path / 'Материалы встречи'
    child.mkdir()
    alternate = tmp_path / 'Архив'
    alternate.mkdir()
    old_page = p.stack.currentIndex()
    p.show()
    p.activateWindow()
    p._switch_page(p.PAGE_FILES)
    app.processEvents()
    p._fs_goto('')
    assert p._fs_set_root(str(tmp_path))
    back, forward, up = p._fs_nav_buttons
    assert back.isEnabled() and up.isEnabled() and not forward.isEnabled()

    p.fs_tree.setFocus()
    QTest.keyClick(p.fs_tree, Qt.Key_L, Qt.ControlModifier)
    assert p.fs_address.hasFocus() and p.fs_address.selectedText() == str(tmp_path)
    p.fs_address.setText(child.name)  # relative to the active folder
    QTest.keyClick(p.fs_address, Qt.Key_Return)
    assert p._fs_root_dir == str(child) and p.fs_tree.hasFocus()
    QTest.keyClick(p.fs_tree, Qt.Key_Left, Qt.AltModifier)
    assert p._fs_root_dir == str(tmp_path) and forward.isEnabled()
    QTest.keyClick(p.fs_tree, Qt.Key_Right, Qt.AltModifier)
    assert p._fs_root_dir == str(child)
    QTest.keyClick(p.fs_tree, Qt.Key_Up, Qt.AltModifier)
    assert p._fs_root_dir == str(tmp_path)

    history_before_error = list(p._fs_history)
    QTest.keyClick(p.fs_tree, Qt.Key_L, Qt.ControlModifier)
    p.fs_address.setText('folder not present')
    QTest.keyClick(p.fs_address, Qt.Key_Return)
    assert not p.fs_navigation_notice.isHidden()
    assert p._fs_history == history_before_error and p._fs_root_dir == str(tmp_path)
    QTest.keyClick(p.fs_address, Qt.Key_Escape)
    assert p.fs_navigation_notice.isHidden() and p.fs_address.text() == str(tmp_path)

    back.click()
    assert p._fs_root_dir == str(child)
    assert p._fs_set_root(str(alternate)) and not forward.isEnabled()
    child.rmdir()
    back.click()
    assert p._fs_root_dir == str(tmp_path) and str(child) not in p._fs_history
    assert p._fs_set_root(str(tmp_path / '.'))
    assert len(p._fs_history) == len(history_before_error) - 1
    p._switch_page(old_page)


@pytest.mark.checkup_ui
def test_aurora_explorer_context_menu_copies_result_path_without_opening(panel, tmp_path):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    p, app = panel
    p.show()
    p.activateWindow()
    p._switch_page(p.PAGE_FILES)
    app.processEvents()
    target = tmp_path / 'План.txt'
    p._fs_set_root(str(tmp_path))
    p.files_search.setText('план')
    p._files_find_button.click()
    req = p.bus.sent[-1]
    p._handle_bus_files_results({'items': [{'name': target.name, 'path': str(target),
                                           'dir': str(tmp_path)}],
                                'request_id': req['request_id']}, 'files.results')
    previous = app.clipboard().text()
    try:
        start = len(p.bus.sent)
        p.files_list.setCurrentRow(0)
        menu = p._make_files_context_menu(p.files_list, p.files_list.currentIndex(), True)
        copy = menu.actions()[-1]
        assert copy.text() == p._aurora_text('aurora.files_copy_path')
        copy.trigger()
        menu.deleteLater()
        assert app.clipboard().text() == str(target) and len(p.bus.sent) == start
        app.clipboard().clear()
        p.files_list.setFocus()
        QTest.keyClick(p.files_list, Qt.Key_C, Qt.ControlModifier | Qt.ShiftModifier)
        assert app.clipboard().text() == str(target) and len(p.bus.sent) == start
        assert p.fs_address.text() == str(tmp_path)
    finally:
        app.clipboard().setText(previous)


@pytest.mark.checkup_ui
def test_aurora_explorer_search_distinguishes_progress_empty_error_and_timeout(panel):
    p, app = panel
    p._switch_page(p.PAGE_FILES)
    app.processEvents()
    p.files_search.clear()
    assert p._files_search_state == 'idle'
    p.files_search.setText('отчёт')
    p._files_find_button.click()
    req = p.bus.sent[-1]
    assert p._files_search_state == 'busy' and p._files_search_deadline.isActive()
    assert not p._files_find_button.isEnabled()
    before = len(p.bus.sent)
    p.files_search.returnPressed.emit()
    assert len(p.bus.sent) == before  # no duplicate while the same query is pending
    p._handle_bus_files_results({'items': [], 'request_id': req['request_id']}, 'files.results')
    assert p._files_search_state == 'empty' and p._files_find_button.isEnabled()
    assert not p._files_smart_button.isHidden() and not p._files_search_deadline.isActive()

    p._files_find_button.click()
    req = p.bus.sent[-1]
    p._handle_bus_files_results({'items': [], 'status': {'error': 'index IO failure'},
                                'request_id': req['request_id']}, 'files.results')
    assert p._files_search_state == 'error' and p._files_smart_button.isHidden()
    assert 'index IO failure' not in p._files_state_hint.text()
    p._files_find_button.click()
    req = p.bus.sent[-1]
    p._files_search_deadline.stop()
    p._files_search_timed_out()
    assert p._files_search_state == 'timeout' and p._files_find_button.isEnabled()
    assert p.files_search.text() == 'отчёт'
    late = {'items': [{'path': '/late', 'name': 'late'}], 'request_id': req['request_id']}
    p._handle_bus_files_results(late, 'files.results')
    assert p._files_search_state == 'timeout' and not p.files_list.count()
    p.files_search.clear()
    assert p._files_search_state == 'idle'


@pytest.mark.checkup_ui
def test_aurora_explorer_refresh_preserves_results_and_stops_polling_after_scan(panel):
    p, app = panel
    p._switch_page(p.PAGE_FILES)
    app.processEvents()
    p._handle_bus_files_status({'status': {'files': 4, 'background_enabled': False}}, 'files.status')
    assert p._aurora_text('aurora.files_index_manual') in p.files_status_label.text()
    p.files_search.setText('document')
    p._files_find_button.click()
    req = p.bus.sent[-1]
    item = {'path': '/example/document.txt', 'name': 'document.txt', 'dir': '/example'}
    p._handle_bus_files_results({'items': [item], 'request_id': req['request_id']}, 'files.results')
    p.files_list.setCurrentRow(0)
    selected = p.files_list.currentItem()
    before = p.files_result.text()
    p._files_rescan_button.click()
    rescan = p.bus.sent[-1]
    assert rescan['type'] == 'files.rescan' and rescan['request_id'] != req['request_id']
    assert p._files_index_deadline.isActive() and not p._files_rescan_button.isEnabled()
    p._handle_bus_files_results({'items': [], 'request_id': rescan['request_id'],
                                'status': {'files': 4, 'scanning': True}}, 'files.results')
    assert p._files_index_poll.isActive() and not p._files_rescan_button.isEnabled()
    p._switch_page(p.PAGE_CHAT)
    outgoing = len(p.bus.sent)
    p._request_files_status()
    assert len(p.bus.sent) == outgoing
    p._switch_page(p.PAGE_FILES)
    assert p.bus.sent[-1] == {'type': 'files.status'}
    p._handle_bus_files_status({'status': {'files': 5, 'scanning': False}}, 'files.status')
    assert not p._files_index_poll.isActive() and not p._files_index_deadline.isActive()
    assert p._files_rescan_button.isEnabled() and '5' in p.files_status_label.text()
    assert p.files_list.currentItem() is selected and p.files_result.text() == before
    p._files_rescan_button.click()
    rescan = p.bus.sent[-1]
    p._handle_bus_files_results({'items': [], 'request_id': rescan['request_id'],
                                'status': {'error': 'IO error'}}, 'files.results')
    assert p._files_rescan_button.isEnabled() and p.files_list.currentItem() is selected
    assert p.files_status_label.text() == p._aurora_text('aurora.files_index_error')
    p._handle_bus_files_status({'status': {'files': 5}}, 'files.status')
    p.files_search.clear()


@pytest.mark.checkup_ui
def test_aurora_explorer_folder_scope_requires_explicit_search_and_discards_stale_results(panel, tmp_path):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    p, app = panel
    p.show()
    p.activateWindow()
    p._switch_page(p.PAGE_FILES)
    app.processEvents()
    p._fs_goto('')
    assert not p._files_scope.isEnabled()
    first = tmp_path / 'work'
    second = tmp_path / 'notes'
    first.mkdir()
    second.mkdir()
    p._fs_set_root(str(first))
    assert p._files_scope.isEnabled() and not p._files_scope.isChecked()
    p.files_search.setText('report')
    before = len(p.bus.sent)
    p._files_scope.setFocus()
    QTest.keyClick(p._files_scope, Qt.Key_Space)
    assert p._files_scope.isChecked() and len(p.bus.sent) == before
    p._files_find_button.click()
    sent = p.bus.sent[-1]
    assert sent['scope'] == 'folder' and sent['current_dir'] == str(first)
    p._fs_set_root(str(second))
    assert p.files_search.text() == 'report' and p._files_find_button.isEnabled()
    assert p._files_scope.isChecked() and p._files_search_state == 'idle'
    before = len(p.bus.sent)
    p._handle_bus_files_results({'items': [{'name': 'stale', 'path': str(first / 'stale')}],
                                'request_id': sent['request_id']}, 'files.results')
    assert not p.files_list.count() and len(p.bus.sent) == before
    p._files_find_button.click()
    sent = p.bus.sent[-1]
    assert sent['current_dir'] == str(second)
    p._handle_bus_files_results({'items': [], 'request_id': sent['request_id']}, 'files.results')
    assert p._files_smart_button.isHidden()
    assert p._files_state_hint.text() == p._aurora_text('aurora.files_scope_empty')
    p._files_find_button.click()
    sent = p.bus.sent[-1]
    p._handle_bus_files_results({'items': [], 'request_id': sent['request_id'],
                                'folder_outside_index': True}, 'files.results')
    assert p._files_search_state == 'outside' and p._files_smart_button.isHidden()
    p._fs_goto('')
    assert not p._files_scope.isChecked() and not p._files_scope.isEnabled()
    assert p.files_search.text() == 'report'
    p._files_find_button.click()
    assert 'scope' not in p.bus.sent[-1] and p.bus.sent[-1]['current_dir'] == ''
    p.files_search.clear()


@pytest.mark.checkup_ui
def test_aurora_reminder_preview_keeps_draft_until_matching_confirmation(panel):
    import time
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    p, app = panel
    p._reset_reminders_for_profile()
    p.show()
    p.activateWindow()
    p._switch_page(p.PAGE_REMIND)
    app.processEvents()
    p.rem_text.setFocus()
    p.rem_text.setText('Проверить письмо · 25:00')
    start = len(p.bus.sent)
    p._reminder_add.click()
    assert len(p.bus.sent) == start and p.rem_text.text().endswith('25:00')
    draft = 'Проверить письмо · +15m'
    p.rem_text.setText(draft)
    assert p._reminder_preview.text().startswith(p._aurora_text('remind.preview_short').split('{')[0])
    if not p._reminder_compact:
        assert 'Проверить письмо' in p._reminder_preview.text()
    assert len(p.bus.sent) == start
    QTest.keyClick(p.rem_text, Qt.Key_Return)
    request = p.bus.sent[-1]
    assert request['type'] == 'reminders.add' and request['text'] == 'Проверить письмо'
    assert request['profile'] == p._profile_v
    assert 895 < float(request['when']) - time.time() < 905
    assert p.rem_text.text() == draft and not p._reminder_add.isEnabled()
    QTest.keyClick(p.rem_text, Qt.Key_Return)
    assert len(p.bus.sent) == start + 1
    p._handle_bus_reminders_result({'ok': True, 'request_id': 'old'}, 'reminders.result')
    assert p.rem_text.text() == draft and not p._reminder_add.isEnabled()
    p._handle_bus_reminders_result({'ok': False, 'request_id': request['request_id']}, 'reminders.result')
    assert p.rem_text.text() == draft and p._reminder_add.isEnabled()
    assert p.remind_result.text() == p._aurora_text('remind.failed')
    p._reminder_add.click()
    request = p.bus.sent[-1]
    p.rem_text.setText('Новый черновик · 18:30')
    p._handle_bus_reminders_result({'ok': True, 'request_id': request['request_id']}, 'reminders.result')
    assert p.rem_text.text() == 'Новый черновик · 18:30'
    p._reminder_add.click()
    request = p.bus.sent[-1]
    p._handle_bus_reminders_result({'ok': True, 'request_id': request['request_id']}, 'reminders.result')
    assert p.rem_text.text() == '' and p.remind_result.text() == p._aurora_text('remind.saved')


@pytest.mark.checkup_ui
def test_aurora_reminder_archive_and_selection_are_profile_scoped(panel, monkeypatch):
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QMessageBox

    p, app = panel
    p._reset_reminders_for_profile()
    p._switch_page(p.PAGE_REMIND)
    app.processEvents()
    profile = p._profile_v
    first = {'id': 11, 'due_ts': 1770000000, 'text': 'First reminder'}
    second = {'id': 12, 'due_ts': 1770050000, 'text': 'Second reminder'}
    p._handle_bus_reminders_list({'profile': profile, 'items': [second, first]}, 'reminders.list')
    assert p.remind_list.item(0).data(Qt.UserRole) == 11
    p.remind_list.setCurrentRow(1)
    earlier = {'id': 10, 'due_ts': 1769000000, 'text': 'New earlier reminder'}
    p._handle_bus_reminders_list({'profile': profile, 'items': [earlier, first, second]}, 'reminders.list')
    assert p.remind_list.currentItem().data(Qt.UserRole) == 12 and p._reminder_delete.isEnabled()
    p._handle_bus_reminders_list({'profile': 'other-profile', 'items': []}, 'reminders.list')
    assert p.remind_list.count() == 3
    note = {'id': 101, 'ts': 1770000100, 'text': 'Delivered'}
    p._handle_bus_notifications_list({'profile': profile, 'items': [note]}, 'notifications.list')
    p._handle_bus_notifications_list({'profile': 'other-profile', 'items': []}, 'notifications.list')
    assert p.notify_list.count() == 1
    assert p._reminder_tabs.count() == 2
    p._reminder_tabs.setCurrentIndex(1)
    assert not p.rem_text.isVisible()
    monkeypatch.setattr(QMessageBox, 'question', lambda *_: QMessageBox.No)
    start = len(p.bus.sent)
    p._reminder_clear.click()
    assert len(p.bus.sent) == start
    monkeypatch.setattr(QMessageBox, 'question', lambda *_: QMessageBox.Yes)
    p._reminder_clear.click()
    assert p.bus.sent[-1] == {'type': 'notifications.clear', 'profile': profile}
    p._reminder_tabs.setCurrentIndex(0)
    p._reminder_delete.click()
    assert p.bus.sent[-1]['id'] == 12
    assert p.bus.sent[-1]['profile'] == profile
    p._reset_reminders_for_profile()
    assert not p.remind_list.count() and not p.notify_list.count()


@pytest.mark.checkup_ui
def test_aurora_reminder_compact_preview_does_not_overlap_the_editor(panel):
    from PySide6.QtCore import QPoint

    p, app = panel
    previous = p.size()
    p._reset_reminders_for_profile()
    p.show()
    p._switch_page(p.PAGE_REMIND)
    p._reminder_tabs.setCurrentIndex(0)
    try:
        p.resize(860, 560)
        p.rem_text.setText('Сверить отчёт · 18:30')
        app.processEvents()
        assert p._reminder_compact
        assert '\n' not in p._reminder_preview.text()
        bottom = p.rem_text.mapToGlobal(QPoint(0, p.rem_text.height())).y()
        top = p._reminder_preview.mapToGlobal(QPoint()).y()
        assert top >= bottom
    finally:
        p._reset_reminders_for_profile()
        p.resize(previous)


@pytest.mark.checkup_ui
def test_aurora_reminder_editor_retains_creation_draft_and_updates_same_id(panel):
    import time
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    p, app = panel
    p._reset_reminders_for_profile()
    p.show()
    p.activateWindow()
    p._switch_page(p.PAGE_REMIND)
    p._reminder_tabs.setCurrentIndex(0)
    stamp = time.time() + 2700.375
    original = {'id': 73, 'due_ts': stamp, 'text': 'Разобрать документы'}
    p._fill_reminders([original])
    p.rem_text.setText('Несохранённый текст · +15m')
    p.remind_list.setCurrentRow(0)
    p.remind_list.setFocus()
    app.processEvents()
    outgoing = len(p.bus.sent)
    QTest.keyClick(p.remind_list, Qt.Key_F2)
    editor = p._reminder_editor
    assert editor is not None and editor.isVisible() and editor.due.calendarPopup()
    assert not editor.save.isEnabled()
    editor.soon.click()
    assert editor.save.isEnabled() and len(p.bus.sent) == outgoing
    editor.cancel.click()
    assert p._reminder_editor is None and len(p.bus.sent) == outgoing
    p._reminder_edit.click()
    editor = p._reminder_editor
    editor.task.setText('Разобрать документы к встрече')
    editor.save.click()
    sent = p.bus.sent[-1]
    assert sent['type'] == 'reminders.update' and sent['id'] == 73
    assert sent['expected_text'] == original['text'] and sent['text'] != original['text']
    assert sent['expected_due_ts'] == stamp and float(sent['when']) == stamp
    assert not editor.cancel.isEnabled() and not editor.save.isEnabled()
    editor.reject()
    assert p._reminder_editor is editor
    p._handle_bus_reminders_result({'ok': True, 'request_id': 'unrelated'}, 'reminders.result')
    assert p._reminder_editor is editor
    p._handle_bus_reminders_result({'ok': True, 'request_id': sent['request_id']}, 'reminders.result')
    assert p._reminder_editor is None
    assert p.rem_text.text() == 'Несохранённый текст · +15m'
    p._fill_reminders([{**original, 'text': sent['text']}])
    assert p.remind_list.currentItem().data(Qt.UserRole) == 73
    assert sent['text'] in p.remind_list.currentItem().text()
    p._reset_reminders_for_profile()


@pytest.mark.checkup_ui
def test_aurora_reminder_editor_disables_stale_snapshot_and_preserves_edits(panel):
    import time

    p, app = panel
    p._reset_reminders_for_profile()
    p._switch_page(p.PAGE_REMIND)
    p._reminder_tabs.setCurrentIndex(0)
    due = time.time() + 2700
    row = {'id': 42, 'due_ts': due, 'text': 'Original'}
    p._fill_reminders([row])
    p.remind_list.setCurrentRow(0)
    p._reminder_edit.click()
    app.processEvents()
    editor = p._reminder_editor
    editor.task.setText('My unsaved revision')
    p._fill_reminders([{**row, 'due_ts': due + 3600}])
    assert editor.task.text() == 'My unsaved revision' and not editor.save.isEnabled()
    assert editor.notice.text() == p._aurora_text('remind.edit_conflict')
    editor.cancel.click()
    p._reminder_edit.click()
    editor = p._reminder_editor
    editor.hour.click()
    editor.save.click()
    request = p.bus.sent[-1]
    assert request['type'] == 'reminders.update' and request['id'] == 42
    p._handle_bus_reminders_result({'ok': False, 'request_id': request['request_id'],
                                    'reason': 'conflict'}, 'reminders.result')
    assert p._reminder_editor is editor and not editor.save.isEnabled()
    assert editor.notice.text() == p._aurora_text('remind.edit_conflict')
    p._reset_reminders_for_profile()
    assert p._reminder_editor is None and not p.remind_list.count()


@pytest.mark.checkup_ui
def test_aurora_global_search_workflows(panel, monkeypatch):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from noah.i18n import tr

    p, app = panel
    header = p.titlebar
    search = header.search
    messages = []
    monkeypatch.setattr(p.bus, "send", messages.append)
    monkeypatch.setattr(p, "_actions_cache", [{"name": "test.inspect_only", "description": "Inspection"}])
    p.show()
    p.activateWindow()
    original_language = p._ui_lang
    p._apply_ui_language("fr")
    original_reminder = p.rem_text.text()

    def activate(key):
        p._focus_search()
        search.setText(tr(key, "fr"))
        assert header.popup.currentItem() is not None
        QTest.keyClick(search, Qt.Key_Return)
        app.processEvents()
        assert not header.popup.isVisible()

    try:
        p._switch_page(p.PAGE_AURORA)
        app.processEvents()
        QTest.keyClick(p, Qt.Key_K, Qt.ControlModifier)
        assert len(header._matches("")) == 20
        assert header.popup.isVisible()
        QTest.keyClick(search, Qt.Key_Down)
        assert header.popup.currentRow() == 1
        QTest.keyClick(search, Qt.Key_Up)
        assert header.popup.currentRow() == 0
        QTest.keyClick(search, Qt.Key_Escape)
        assert not header.popup.isVisible()
        activate("chat.history_group")
        assert p._aurora_history_toggle.isChecked()
        activate("aurora.transcript_search")
        assert p._aurora_transcript_find.isVisible()
        activate("aurora.files_idle")
        assert p.stack.currentIndex() == p.PAGE_FILES
        assert p.files_search.hasFocus()
        activate("aurora.tools_search")
        assert p.stack.currentIndex() == p.PAGE_AURORA_TOOLS
        p.rem_text.setText("Un brouillon")
        activate("aurora.search_reminder")
        assert p._reminder_tabs.currentIndex() == 0 and p.rem_text.hasFocus()
        activate("aurora.search_archive")
        assert p._reminder_tabs.currentIndex() == 1 and p.rem_text.text() == "Un brouillon"
        activate("aurora.search_settings")
        assert p._settings_search.hasFocus()
        for key in ("aurora.settings_look", "aurora.settings_audio", "aurora.settings_privacy"):
            activate(key)
            assert p.stack.currentIndex() == p.PAGE_SETTINGS
            assert p._settings_highlight is not None
        p._focus_search()
        search.setText("test.inspect_only")
        point = header.popup.visualItemRect(header.popup.currentItem()).center()
        QTest.mouseClick(header.popup.viewport(), Qt.LeftButton, pos=point)
        assert p.stack.currentIndex() == p.PAGE_ACTIONS
        assert p.actions_filter.text() == "test.inspect_only"
        assert p.actions_list.currentItem().data(Qt.UserRole) == "test.inspect_only"
        p._focus_search()
        search.setText("no-match-abcdefg")
        QTest.keyClick(search, Qt.Key_Return)
        assert search.text() == "no-match-abcdefg"
        assert header.popup.currentItem() is None
        assert not any(str(m.get("type", "")).startswith(("chat.", "reminders.add", "action.run"))
                       for m in messages)
    finally:
        header.popup.hide()
        search.clear()
        header.popup.hide()
        p.rem_text.setText(original_reminder)
        p.actions_filter.clear()
        p._apply_ui_language(original_language)


@pytest.mark.checkup_ui
def test_aurora_global_search_localization_and_bounds(panel):
    from noah.i18n import tr
    from noah.ui.aurora_search import match_score
    from noah.ui.theme import make_qss

    p, app = panel
    header = p.titlebar
    original = p._ui_lang, p._ui_scale, p.styleSheet(), p.size()
    assert match_score("reglage", "Réglage") > match_score("reglage", "Options", "Réglage") > 0
    assert match_score("файлы архив", "Архив файлов") == 0
    assert match_score("арх фай", "Архив файлов") > 0
    try:
        p._switch_page(p.PAGE_CHAT)
        p.show()
        p.activateWindow()
        app.processEvents()
        for scale in (80, 100, 140):
            p._ui_scale = scale
            p.setStyleSheet(make_qss(scale))
            p.resize(round(920 * scale / 100), round(640 * scale / 100))
            app.processEvents()
            p._focus_search()
            for locale in ("ru", "en", "de", "fr", "es", "uk", "kk"):
                p._apply_ui_language(locale)
                header.search.setText(tr("aurora.search_archive", locale))
                assert header.popup.currentItem().text() == tr("aurora.search_archive", locale)
                assert p.rect().contains(header.popup.geometry())
            header.search.clear()
            assert header.popup.count() == 20
    finally:
        header.search.clear()
        header.popup.hide()
        locale, p._ui_scale, qss, size = original
        p.setStyleSheet(qss)
        p.resize(size)
        p._apply_ui_language(locale)


@pytest.mark.checkup_ui
def test_aurora_global_search_extended_routes_and_scopes(panel, monkeypatch):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from noah.i18n import tr

    p, app = panel
    header = p.titlebar
    original_language = p._ui_lang
    sent = []
    monkeypatch.setattr(p.bus, "send", sent.append)
    monkeypatch.setattr(p, "_sessions", {"sample": {"title": "Atlas"}})
    monkeypatch.setattr(p, "_actions_cache", [{"name": "atlas.inspect", "description": "Atlas"}])
    routes = (
        ("compose", p.PAGE_CHAT, p.input), ("address", p.PAGE_FILES, p.fs_address),
        ("contact", p.PAGE_CONTACTS, p.ct_name), ("project", p.PAGE_PROJECTS, p.pr_name),
        ("fact", p.PAGE_MIND, p.mind_note_text), ("idea", p.PAGE_MIND, p.mind_idea_text),
        ("studio", p.PAGE_STUDIO, p.studio_prompt), ("activity", p.PAGE_LOG, p._activity_search),
        ("policies", p.PAGE_ACTIONS, p.actions_filter),
    )
    drafts = [(field, field.text()) for _, _, field in routes]

    def open_result(query):
        p._focus_search()
        header.search.setText(query)
        assert header.popup.currentItem() is not None, query
        QTest.keyClick(header.search, Qt.Key_Return)
        app.processEvents()
        assert not header.popup.isVisible()

    try:
        p._apply_ui_language("en")
        p.show()
        p.activateWindow()
        app.processEvents()
        assert len(header._matches(">")) == 20
        assert len(header._matches("#")) == len(p.PAGE_LABELS)
        assert [row[0] for row in header._matches("@ Atlas")] == [f"{tr('nav.chat', 'en')} · Atlas"]
        assert [row[0] for row in header._matches("! Atlas")] == ["atlas.inspect · Atlas"]
        assert not header._matches("# Atlas")
        assert not header._matches("> Atlas")
        for key, page, field in routes:
            field.setText(f"draft-{key}")
            open_result("> " + tr(f"aurora.search_{key}", "en"))
            assert p.stack.currentIndex() == page
            assert field.hasFocus(), key
            assert field.text() == f"draft-{key}", key
        open_result("> " + tr("aurora.settings_name", "en"))
        assert p.stack.currentIndex() == p.PAGE_SETTINGS
        assert p._settings_highlight is not None
        assert not any(message.get("type") in {"chat.user", "chat.ask", "action.run"} for message in sent)
    finally:
        for field, draft in drafts:
            field.setText(draft)
        header.search.clear()
        header.popup.hide()
        p._apply_ui_language(original_language)


@pytest.mark.checkup_ui
def test_aurora_contact_book_workflow(panel, monkeypatch):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QMessageBox

    p, app = panel
    sent = []
    monkeypatch.setattr(p.bus, "send", sent.append)
    p._switch_page(p.PAGE_CONTACTS)
    p.show()
    p.activateWindow()
    app.processEvents()
    p._reset_contacts_for_profile()
    items = [{"id": 3, "name": "Zoë", "phone": "+358 (40) 123-45", "note": "Helsinki"},
             {"id": 2, "name": "Aino", "email": "aino@example.com"}]
    try:
        p._fill_contacts(items)
        assert p.contacts_list.item(0).data(Qt.UserRole) == 2
        p._contact_order.setCurrentIndex(1)
        assert p.contacts_list.item(0).data(Qt.UserRole) == 3
        p._contact_query.setText("3584012345")
        assert p.contacts_list.count() == 1
        assert "1 из 2" in p._contact_count.text()
        p.contacts_list.setCurrentRow(0)
        QTest.keyClick(p.contacts_list, Qt.Key_Return)
        assert p._editing_contact_id == 3
        p.ct_name.setText("Zoë edited")
        monkeypatch.setattr(QMessageBox, "question", lambda *args: QMessageBox.No)
        p._contact_cancel_button.click()
        assert p.ct_name.text() == "Zoë edited"
        p._contact_save_button.click()
        request = sent[-1]
        assert request["type"] == "contacts.add" and request["id"] == 3 and request["strict"]
        assert not p._contact_save_button.isEnabled()
        p.ct_note.setText("Changed while saving")
        p._handle_bus_personal_result({"kind": "contacts", "ok": True, "rid": "other"}, "personal.result")
        assert p._contact_pending is not None
        p._handle_bus_personal_result({"kind": "contacts", "ok": True, "rid": request["rid"], "id": 3},
                                      "personal.result")
        assert p.ct_note.text() == "Changed while saving" and p._editing_contact_id == 3
        p._fill_contacts(items)
        assert p.contacts_list.currentItem().data(Qt.UserRole) == 3
        p._contact_delete_button.click()
        assert sent[-1] is request
        monkeypatch.setattr(QMessageBox, "question", lambda *args: QMessageBox.Yes)
        p._contact_cancel_button.click()
        assert p._editing_contact_id is None and not p.ct_name.text()
        p._contact_delete_button.click()
        assert sent[-1]["type"] == "contacts.delete" and sent[-1]["id"] == 3
        p._reset_contacts_for_profile()
        p._handle_bus_personal_list({"kind": "contacts", "profile": "foreign-test", "items": items}, "personal.list")
        assert p.contacts_list.count() == 0
        assert p._contact_pending is None and not p._contact_query.text()
    finally:
        p._contact_order.setCurrentIndex(0)
        p._reset_contacts_for_profile()


@pytest.mark.checkup_ui
def test_aurora_project_repair_workflow(panel, monkeypatch, tmp_path):
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication, QMessageBox

    p, app = panel
    sent = []
    monkeypatch.setattr(p.bus, "send", sent.append)
    p._reset_projects_for_profile()
    p._switch_page(p.PAGE_PROJECTS)
    missing = tmp_path / "moved"
    items = [{"id": 11, "name": "Service", "path": str(tmp_path), "note": "ready"},
             {"id": 12, "name": "Bibliothèque", "path": str(missing), "note": "notes"}]
    p._fill_projects(items)
    try:
        p._project_query.setText("bibliotheque notes")
        assert p.projects_list.count() == 1
        p._project_missing.setChecked(True)
        p.projects_list.setCurrentRow(0)
        assert not p._project_open_button.isEnabled()
        p._project_copy_button.click()
        assert QApplication.clipboard().text() == str(missing)
        p._project_edit_button.click()
        assert p._project_editing == 12
        p.pr_path.setText(str(tmp_path / "still-missing"))
        p._project_save.click()
        assert not any(m["type"] == "projects.add" for m in sent)
        p.pr_path.setText(str(tmp_path))
        p._project_save.click()
        request = sent[-1]
        assert request["type"] == "projects.add" and request["id"] == 12
        assert not p._project_save.isEnabled()
        p.pr_note.setText("updated after send")
        p._handle_bus_personal_result({"kind": "projects", "rid": request["rid"], "id": 12,
                                      "profile": p._profile_v, "ok": True}, "personal.result")
        assert p.pr_note.text() == "updated after send" and p._project_editing == 12
        items[1]["path"] = str(tmp_path)
        p._fill_projects(items)
        assert p.projects_list.count() == 0
        p._project_missing.setChecked(False)
        p.projects_list.setCurrentRow(0)
        assert p.projects_list.currentItem().data(Qt.UserRole) == 12
        assert p._project_open_button.isEnabled()
        p._project_open_button.click()
        assert sent[-1]["type"] == "projects.open"
        monkeypatch.setattr(QMessageBox, "question", lambda *a: QMessageBox.No)
        p._project_delete_button.click()
        assert sent[-1]["type"] == "projects.open"
        monkeypatch.setattr(QMessageBox, "question", lambda *a: QMessageBox.Yes)
        p._project_delete_button.click()
        assert sent[-1]["type"] == "projects.delete" and sent[-1]["id"] == 12
        p._reset_projects_for_profile()
        p._handle_bus_personal_list({"kind": "projects", "profile": "foreign-test", "items": items}, "personal.list")
        assert not p.projects_list.count() and not p.pr_name.text()
    finally:
        QApplication.clipboard().clear()
        p._reset_projects_for_profile()


@pytest.mark.checkup_ui
def test_aurora_memory_workbench(panel, monkeypatch):
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication, QMessageBox, QInputDialog
    from noah.i18n import tr

    p, app = panel
    sent = []
    monkeypatch.setattr(p.bus, "send", sent.append)
    locale = p._ui_lang
    p._switch_page(p.PAGE_MEMORY)
    p._reset_memory_for_profile()
    text = "Réunion à Helsinki\n<b>plain text</b> " + ("long note " * 70)
    facts = [{"id": 71, "topic": "work", "content": text},
             {"id": 72, "topic": "", "content": "a separate note"}]
    try:
        p._mem_fill_facts(facts)
        p._mem_fact_query.setText("reunion work")
        assert p.mem_facts_list.count() == 1
        p.mem_facts_list.setCurrentRow(0)
        assert p.mem_facts_list.currentItem().data(Qt.UserRole) == 71
        assert p._mem_fact_preview.toPlainText() == text
        p._mem_fact_copy.click()
        assert QApplication.clipboard().text() == text
        p._mem_fill_facts(facts)
        assert p.mem_facts_list.currentItem().data(Qt.UserRole) == 71
        p._mem_fact_topic.setCurrentIndex(p._mem_fact_topic.findData(""))
        assert p.mem_facts_list.count() == 0 and not p.btn_mem_fact_edit.isEnabled()
        p._apply_ui_language("es")
        assert p._mem_fact_topic.itemText(0) == tr("memory.workbench_topics", "es")
        assert p._mem_digest_period.itemText(1) == tr("memory.workbench_three", "es")
        assert p._mem_fact_count.text() == tr("memory.workbench_no_match", "es")
        p._mem_fact_topic.setCurrentIndex(0)
        p.mem_facts_list.setCurrentRow(0)
        monkeypatch.setattr(QInputDialog, "getMultiLineText", lambda *a: ("A first line\nA second line", True))
        p.btn_mem_fact_edit.click()
        assert sent[-1]["content"] == "A first line\nA second line"
        assert sent[-1]["expected_profile"] == p._profile_v
        monkeypatch.setattr(QMessageBox, "question", lambda *a: QMessageBox.No)
        p.btn_mem_fact_del.click()
        assert sent[-1]["action"] == "edit"
        monkeypatch.setattr(QMessageBox, "question", lambda *a: QMessageBox.Yes)
        p.btn_mem_fact_del.click()
        assert sent[-1]["action"] == "forget" and sent[-1]["id"] == 71
        p._mem_digest_period.setCurrentIndex(1)
        p.btn_mem_digest.click()
        request = sent[-1]
        assert request["hours"] == 72 and not p.btn_mem_digest.isEnabled()
        reply = {"action": "daily_digest", "ok": True,
                 "result": {"markdown": "<b>digest</b>\nFull text"}, "profile": p._profile_v}
        p._handle_bus_mind_result({**reply, "rid": "stale"}, "mind.result")
        assert not p.mem_digest_lab.toPlainText() and not p.btn_mem_digest.isEnabled()
        p._handle_bus_mind_result({**reply, "rid": request["rid"]}, "mind.result")
        assert p.btn_mem_digest.isEnabled()
        p._mem_digest_copy.click()
        assert QApplication.clipboard().text() == "<b>digest</b>\nFull text"
        p._reset_memory_for_profile()
        p._handle_bus_mind_list({"kind": "notes", "items": facts, "profile": "other", "ok": True}, "mind.list")
        assert p.mem_facts_list.count() == 0 and not p._mem_fact_query.text()
        assert not p._mem_digest_copy.isEnabled()
    finally:
        QApplication.clipboard().clear()
        p._reset_memory_for_profile()
        p._mem_digest_period.setCurrentIndex(0)
        p._apply_ui_language(locale)


@pytest.mark.checkup_ui
def test_aurora_pinned_sections_are_shared_by_start_and_tools_but_not_profiles(panel, monkeypatch, tmp_path):
    from PySide6.QtWidgets import QPushButton
    from noah.ui import panel_shell_controls_mixin as shell

    p, app = panel
    monkeypatch.setattr(shell, "app_data_dir", lambda: tmp_path)
    p._restore_aurora_pins()
    assert not p._aurora_pinned_pages
    p.show()
    p._focus_aurora_start()
    p.input.setText("Черновик не отправлять")
    catalog_entry = next(button for button in p._aurora_welcome_page.findChildren(QPushButton)
                         if button.text() == p._aurora_text("aurora.tools"))
    before = len(p.bus.sent)
    catalog_entry.click()
    assert p.stack.currentIndex() == p.PAGE_AURORA_TOOLS
    assert p.input.text() == "Черновик не отправлять"
    assert not p.bus.sent[before:]

    menu = p._aurora_pin_editor.menu()
    p._populate_aurora_pin_menu(menu)
    item = next(action for entry in menu.actions() if entry.menu()
                for action in entry.menu().actions()
                if action.text() == p._aurora_tool_buttons[p.PAGE_FILES].text())
    item.trigger()
    assert p._aurora_pinned_pages == [p.PAGE_FILES]
    for page in (p.PAGE_PROJECTS, p.PAGE_MEMORY, p.PAGE_REMIND):
        assert p._set_aurora_tool_pinned(page, True)
    assert not p._set_aurora_tool_pinned(p.PAGE_STUDIO, True)
    assert p._set_aurora_tool_pinned(p.PAGE_FILES, True)
    assert p._aurora_pinned_pages == [p.PAGE_FILES, p.PAGE_PROJECTS, p.PAGE_MEMORY, p.PAGE_REMIND]
    settings, key = p._aurora_pin_storage()
    assert settings.value(key)[0] == "nav.files"

    search = p._aurora_tools_search
    all_results = p._aurora_tools_count.text()
    search.setText(p._aurora_tool_buttons[p.PAGE_FILES].text())
    assert p._aurora_pinned_tools[0].isHidden()
    assert p._matching_aurora_tools() == [p._aurora_tool_buttons[p.PAGE_FILES]]
    search.clear()
    assert not p._aurora_pinned_tools[0].isHidden()
    assert p._aurora_tools_count.text() == all_results

    p._focus_aurora_start()
    app.processEvents()
    group, buttons = p._aurora_pinned_welcome
    assert group.isVisible() and all(button.isVisible() for button in buttons)
    buttons[0].click()
    assert p.stack.currentIndex() == p.PAGE_FILES and p.input.text() == "Черновик не отправлять"
    p._set_profile("Work/A")
    assert not p._aurora_pinned_pages and not p._aurora_recent_pages and group.isHidden()
    assert p._set_aurora_tool_pinned(p.PAGE_STUDIO, True)
    p._set_profile("work/a")
    assert not p._aurora_pinned_pages
    p._set_profile("Work/A")
    assert p._aurora_pinned_pages == [p.PAGE_STUDIO]
    p._apply_ui_language("en")
    assert buttons[0].text() == p._aurora_tool_buttons[p.PAGE_STUDIO].text()
    p._populate_aurora_pin_menu(menu)
    remove = next(entry.menu() for entry in menu.actions()
                  if entry.text() == p._aurora_text("aurora.unpin_tool"))
    remove.actions()[0].trigger()
    assert not p._aurora_pinned_pages
    p._restore_aurora_pins()
    assert not p._aurora_pinned_pages


@pytest.mark.checkup_ui
def test_aurora_tools_keyboard_moves_between_results_without_accidental_open(panel):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    p, app = panel
    p.show()
    p._focus_aurora_tools()
    app.processEvents()
    search = p._aurora_tools_search
    search.clear()
    first, second = p._matching_aurora_tools()[:2]
    QTest.keyClick(search, Qt.Key_Return)
    assert p.stack.currentIndex() == p.PAGE_AURORA_TOOLS and first.hasFocus()
    QTest.keyClick(first, Qt.Key_Down)
    assert second.hasFocus()
    QTest.keyClick(second, Qt.Key_Up)
    assert first.hasFocus()
    QTest.keyClick(first, Qt.Key_Up)
    assert search.hasFocus()
    QTest.keyClick(search, Qt.Key_Down)
    assert first.hasFocus()
    QTest.keyClick(first, Qt.Key_Escape)
    assert search.hasFocus()


@pytest.mark.checkup_ui
def test_aurora_pinned_welcome_wraps_at_normal_and_large_ui_scales(panel, monkeypatch, tmp_path):
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QLabel
    from noah.ui import panel_shell_controls_mixin as shell
    from noah.ui.theme import make_qss

    p, app = panel
    monkeypatch.setattr(shell, "app_data_dir", lambda: tmp_path)
    p._restore_aurora_pins()
    for page in (p.PAGE_FILES, p.PAGE_PROJECTS, p.PAGE_REMIND, p.PAGE_MEMORY):
        assert p._set_aurora_tool_pinned(page, True)
    p.show()
    p._focus_aurora_start()
    scroll = p._aurora_welcome_page
    for scale in (100, 125):
        p._ui_scale = scale
        p.setStyleSheet(make_qss(scale))
        size = (round(860 * scale / 100), round(560 * scale / 100))
        p.setMinimumSize(*size)
        p.resize(*size)
        for language in ("ru", "de"):
            p._apply_ui_language(language)
            QTest.qWait(30)  # allow the font and minimum-height layout passes
            for label in (p._aurora_greeting, p._aurora_welcome_hint):
                assert label.height() >= label.heightForWidth(label.width()), (
                    scale, language, label.objectName(), label.width(), label.height(), label.heightForWidth(label.width()))
            row, buttons = p._aurora_pinned_welcome
            scroll.ensureWidgetVisible(buttons[-1])
            app.processEvents()
            assert all(button.geometry().right() < row.width() for button in buttons)
            assert scroll.viewport().rect().contains(buttons[-1].mapTo(scroll.viewport(), buttons[-1].rect().center()))
        p.resize(round(1280 * scale / 100), round(820 * scale / 100))
        QTest.qWait(30)
        greeting = p._aurora_greeting
        natural = QLabel(greeting.text())
        natural.setFont(greeting.font())
        natural.setWordWrap(True)
        assert greeting.minimumHeight() <= natural.heightForWidth(greeting.width()) + 2


@pytest.mark.checkup_ui
def test_aurora_sections_return_to_origin_and_toggle_pins_without_leaving(panel, monkeypatch, tmp_path):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from noah.ui import panel_shell_controls_mixin as shell

    p, app = panel
    monkeypatch.setattr(shell, "app_data_dir", lambda: tmp_path)
    p._restore_aurora_pins()
    p.show()
    p._focus_aurora_start()
    p.input.setText("Черновик на старте")
    p._focus_aurora_tools()
    p._reset_aurora_tools_search()
    app.processEvents()
    files = p._aurora_tool_buttons[p.PAGE_FILES]
    search = p._aurora_tools_search
    search.setText(files.text())
    QTest.keyClick(search, Qt.Key_Down)
    assert files.hasFocus()
    QTest.keyClick(files, Qt.Key_Return)
    assert p.stack.currentIndex() == p.PAGE_FILES
    assert p._aurora_section_pin.text() == p._aurora_text("aurora.pin_tool")
    p._aurora_section_pin.click()
    assert p.stack.currentIndex() == p.PAGE_FILES
    assert p._aurora_section_pin.text() == p._aurora_text("aurora.unpin_tool")
    p._aurora_section_back.click()
    assert p.stack.currentIndex() == p.PAGE_AURORA_TOOLS
    assert search.text() == files.text() and files.hasFocus()

    p._focus_aurora_start()
    _, buttons = p._aurora_pinned_welcome
    buttons[0].click()
    assert p.stack.currentIndex() == p.PAGE_FILES
    assert p._aurora_section_back.text() == p._aurora_text("aurora.start")
    p._aurora_section_back.click()
    assert p.stack.currentIndex() == p.PAGE_CHAT and p._aurora_welcome
    assert buttons[0].hasFocus() and p.input.text() == "Черновик на старте"

    buttons[0].click()
    p._aurora_section_pin.click()
    p._aurora_section_back.click()
    assert p._aurora_welcome and p.input.hasFocus()
    assert not p._aurora_pinned_pages and p.input.text() == "Черновик на старте"
    assert not p._aurora_section_pin.isVisible()
    for page in (p.PAGE_PROJECTS, p.PAGE_MEMORY, p.PAGE_REMIND, p.PAGE_STUDIO):
        assert p._set_aurora_tool_pinned(page, True)
    p._switch_page(p.PAGE_FILES)
    assert p._aurora_section_pin.isVisible() and not p._aurora_section_pin.isEnabled()
    p._switch_page(p.PAGE_PROJECTS)
    assert p._aurora_section_pin.isEnabled()  # unpin still works at capacity


@pytest.mark.checkup_ui
def test_aurora_pinned_filter_search_and_empty_state(panel, monkeypatch, tmp_path):
    from noah.ui import panel_shell_controls_mixin as shell

    p, app = panel
    monkeypatch.setattr(shell, "app_data_dir", lambda: tmp_path)
    p._restore_aurora_pins()
    p.show()
    p._focus_aurora_tools()
    p._reset_aurora_tools_search()
    p._aurora_pinned_filter.click()
    app.processEvents()
    assert p._aurora_tools_empty.text() == p._aurora_text("aurora.pins_empty")
    assert p._aurora_tools_reset.text() == p._aurora_text("aurora.manage_pins")
    assert p._aurora_tools_count.text().startswith("0 /")
    assert p._set_aurora_tool_pinned(p.PAGE_FILES, True)
    assert p._set_aurora_tool_pinned(p.PAGE_MEMORY, True)
    assert p._aurora_tools_count.text().startswith("2 /")
    assert p._aurora_pinned_tools[0].isHidden()  # no duplicate card above the filter results
    search = p._aurora_tools_search
    search.setText(p._aurora_tool_buttons[p.PAGE_FILES].text())
    assert p._matching_aurora_tools() == [p._aurora_tool_buttons[p.PAGE_FILES]]
    p._open_single_aurora_tool()
    assert p.stack.currentIndex() == p.PAGE_FILES
    p._aurora_section_pin.click()
    p._aurora_section_back.click()
    assert search.hasFocus() and search.text() and p._aurora_pinned_filter.isChecked()
    assert p._aurora_tools_reset.text() == p._aurora_text("aurora.tools_reset")
    search.clear()
    assert p._matching_aurora_tools() == [p._aurora_tool_buttons[p.PAGE_MEMORY]]
    p._aurora_tools_categories.button(0).click()
    assert len(p._matching_aurora_tools()) == 20


@pytest.mark.checkup_ui
def test_aurora_profile_pin_storage_moves_and_clears(panel, monkeypatch, tmp_path):
    from noah.ui import panel_shell_controls_mixin as shell

    p, _app = panel
    monkeypatch.setattr(shell, "app_data_dir", lambda: tmp_path)
    settings, old = p._aurora_pin_storage("Ирина")
    _, new = p._aurora_pin_storage("Ира")
    _, neighbor = p._aurora_pin_storage("Другой")
    settings.setValue(old, ["nav.files"])
    settings.setValue(neighbor, ["nav.memory"])
    settings.sync()
    p._update_aurora_pin_profile("Ирина", "Ира")
    settings.sync()
    assert not settings.contains(old)
    assert settings.value(new) == ["nav.files"]
    p._update_aurora_pin_profile("Ира")
    settings.sync()
    assert not settings.contains(new)
    assert settings.value(neighbor) == ["nav.memory"]


def test_search_agents_discards_other_profiles_delayed_rag_result(panel):
    p, _app = panel
    p._set_profile("alice")
    p._handle_bus_search_agents_result({"profile": "alice", "message": "first"}, "search_agents.result")
    assert p.search_agents_out.toPlainText() == "first"
    p._set_profile("bob")
    assert not p.search_agents_out.toPlainText()
    p._handle_bus_search_agents_result({"profile": "alice", "message": "stale"}, "search_agents.result")
    assert not p.search_agents_out.toPlainText()
    p._handle_bus_search_agents_result({"profile": "bob", "message": "second"}, "search_agents.result")
    assert p.search_agents_out.toPlainText() == "second"


@pytest.mark.parametrize(("caption", "grant", "approve"), [
    ("Подключить телефон по QR", {}, None),
    ("QR с прямым эфиром (10 мин)", {"screen": True}, None),
    ("QR с управлением ПК (10 мин)", {"control": True}, False),
    ("QR с управлением ПК (10 мин)", {"control": True}, True),
])
@pytest.mark.checkup_ui
def test_mobile_qr_dialog_renders_a_real_qr_pixmap(panel, monkeypatch, caption, grant, approve):
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QDialog, QLabel, QMessageBox, QPushButton

    p, app = panel
    pytest.importorskip("qrcode")
    requests, prompts, observed = [], [], []
    order = []

    def pairing_request(action, **scope):
        requests.append((action, scope))
        order.append("request")
        if action == "issue":
            QTimer.singleShot(0, inspect_modal)
        return {
            "ok": True, "uri": "noah://connect?pair=" + "a" * 43 + "&lan=192.168.1.2%3A8800",
            "expires_in": 120, **scope,
        }

    def question(*args):
        prompts.append(args)
        order.append("prompt")
        return QMessageBox.StandardButton.Yes if approve else QMessageBox.StandardButton.No

    def inspect_modal():
        modal = app.activeModalWidget()
        if isinstance(modal, QDialog):
            for label in modal.findChildren(QLabel):
                if label.accessibleName() == "Одноразовый QR подключения к Ною":
                    pixmap = label.pixmap()
                    observed.append((pixmap.width(), pixmap.height()))
            modal.accept()

    monkeypatch.setattr(p, "_mobile_pairing_request", pairing_request)
    monkeypatch.setattr(QMessageBox, "question", question)
    p._aurora_buttons["settings"].click()
    p._settings_tabs.setCurrentIndex(1)

    def click(text):
        button = next(b for b in p._settings_tabs.currentWidget().findChildren(QPushButton) if b.text() == text)
        assert button.isVisibleTo(p) and button.isEnabled()
        button.click()

    click(caption)
    if approve is not None:
        assert len(prompts) == 1 and prompts[0][-1] == QMessageBox.StandardButton.No
    else:
        assert not prompts
    if approve is False:
        assert order == ["prompt"] and not requests and not observed
        return
    assert order == (["prompt", "request"] if approve else ["request"])
    assert requests == [("issue", grant)]
    assert observed and observed[0][0] == observed[0][1] >= 180
    click("Остановить экран и управление")
    assert requests[-1] == ("revoke-screen", {})


@pytest.mark.checkup_ui
def test_mobile_qr_windows_without_webrtc_keeps_basic_pairing_available(panel, monkeypatch):
    from PySide6.QtWidgets import QPushButton

    reason = "Прямой эфир и управление недоступны в установочной версии Windows."
    monkeypatch.setattr("noah.remote.screen_rtc.screen_rtc_unavailable_reason", lambda: reason)
    p, _app = panel
    p._aurora_buttons["settings"].click()
    p._settings_tabs.setCurrentIndex(1)
    tab = p._settings_tabs.currentWidget()
    buttons = {b.text(): b for b in tab.findChildren(QPushButton)}
    restricted = [buttons[caption] for caption in ("QR с прямым эфиром (10 мин)", "QR с управлением ПК (10 мин)")]
    original = [(button.isEnabled(), button.toolTip()) for button in restricted]
    note = p._mobile_screen_availability_note(*restricted)
    try:
        assert note is not None and note.text() == reason and note.wordWrap()
        assert all(not button.isEnabled() and button.toolTip() == reason for button in restricted)
        for caption in ("Подключить телефон по QR", "Остановить экран и управление", "Отключить QR-телефоны"):
            assert buttons[caption].isEnabled()
    finally:
        if note is not None:
            note.deleteLater()
        for button, (enabled, tooltip) in zip(restricted, original):
            button.setEnabled(enabled)
            button.setToolTip(tooltip)


@pytest.mark.checkup_ui
def test_mobile_qr_control_from_settings_redeems_and_revokes_live_server(panel, monkeypatch, tmp_path):
    import json
    from urllib.parse import parse_qs, urlsplit

    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QDialog, QLabel, QMessageBox, QPushButton

    import noah.remote as remote
    import requests

    p, app = panel
    pytest.importorskip("qrcode")
    owner = "fixture-owner-token"
    owner_file = tmp_path / "owner.token"
    owner_file.write_text(owner, encoding="utf-8")
    monkeypatch.setattr("noah.hub._token_path", lambda: owner_file)
    monkeypatch.setattr("noah.remote_share.app_data_dir", lambda: tmp_path)
    monkeypatch.setattr(remote, "lan_ip_candidates", lambda: ["192.168.17.2"])
    monkeypatch.setattr(remote._RemoteState, "start", lambda _self: None)
    monkeypatch.setattr(remote._RemoteState, "stop", lambda _self: None)
    monkeypatch.setattr(remote._RemoteState, "ask_chat", lambda _self, text, rid, session_id: {"ok": True, "answer": text})
    monkeypatch.setattr(QMessageBox, "question", lambda *args: QMessageBox.StandardButton.Yes)
    server = remote.RemoteServer(port=0, token=owner, relay_cfg={"enabled": False})
    server.start()
    try:
        base = f"http://127.0.0.1:{server.port}"
        monkeypatch.setattr(remote, "effective_remote_port", lambda _cfg: server.port)
        real_request = p._mobile_pairing_request
        issued, labels = [], []

        def close_qr():
            dialog = app.activeModalWidget()
            if isinstance(dialog, QDialog):
                labels.extend(label.text() for label in dialog.findChildren(QLabel))
                dialog.accept()

        def observe(action, **scope):
            result = real_request(action, **scope)
            if action == "issue" and result.get("ok"):
                issued.append(result)
                QTimer.singleShot(0, close_qr)
            return result

        monkeypatch.setattr(p, "_mobile_pairing_request", observe)
        p._aurora_buttons["settings"].click()
        p._settings_starter_buttons["aurora.settings_mobile"].click()
        group = p._settings_highlight
        assert group.objectName() == "mobilePairingSection"
        buttons = {b.text(): b for b in group.findChildren(QPushButton)}
        buttons["QR с управлением ПК (10 мин)"].click()
        assert len(issued) == 1 and issued[0]["control"] is True
        assert "Управление ПК · до 10 минут" in labels
        assert any(text.startswith("Одноразовый код · осталось") for text in labels)
        code = parse_qs(urlsplit(issued[0]["uri"]).query)["pair"][0]
        with requests.Session() as client:
            client.trust_env = False
            def post(path, body, token=None):
                headers = {"X-Noah-Token": token} if token else {}
                return client.post(base + path, json=body, headers=headers, timeout=3)

            path = "/api/mobile-pairing/exchange"
            response = post(path, {"code": code})
            assert response.status_code == 200
            token = json.loads(response.content)["token"]
            assert post(path, {"code": code}).status_code == 403
            assert server.state.mobile_pairing.screen_allowed(token, control=True)
            def permissions():
                return client.get(base + "/api/events", headers={"X-Noah-Token": token}, timeout=3).json()

            assert permissions() == {"ok": True, "events": [], "screen_allowed": True, "control_allowed": True}
            assert post("/api/share/upload", {"name": "sandbox.txt", "text": "fixture"}, token).status_code == 200
            buttons["Остановить экран и управление"].click()
            assert not server.state.mobile_pairing.screen_allowed(token)
            assert permissions() == {"ok": True, "events": [], "screen_allowed": False, "control_allowed": False}
            assert post("/api/chat", {"text": "sandbox"}, token).status_code == 200
            file = client.get(base + "/api/share/sandbox.txt", headers={"X-Noah-Token": token}, timeout=3)
            assert file.status_code == 200 and file.text == "fixture"
    finally:
        server.stop()


@pytest.mark.checkup_ui
def test_aurora_recovered_reminder_shows_banner_and_one_archive_row(panel, tmp_path, monkeypatch):
    import time
    from types import SimpleNamespace

    from noah.core_reminder_runtime import poll_due_reminders
    from noah.reminders import ReminderStore

    p, app = panel
    p._reset_reminders_for_profile()
    p.show()
    p._switch_page(p.PAGE_REMIND)
    app.processEvents()
    monkeypatch.setattr(p, 'tray', None)
    monkeypatch.setattr(p, 'island', None)
    monkeypatch.setattr(p, 'speaker', None)
    monkeypatch.setitem(p.cfg['ui'], 'notify_bubble', False)
    store = ReminderStore(tmp_path / 'reminders.db', p._profile_v)
    core = SimpleNamespace(_reminders=store, _stats_payload=lambda: {'type': 'test.stats'})
    shown = []
    online = False
    banner = p._show_banner

    def record_banner(title, text):
        shown.append(text)
        banner(title, text)

    monkeypatch.setattr(p, '_show_banner', record_banner)

    def send(message, *, queue_on_failure=True):
        if message['type'] == 'notify.show':
            assert not queue_on_failure
        if not online:
            return False
        p._on_bus(message)
        return True

    def poll():
        poll_due_reminders(core, SimpleNamespace(send=send), journal_log=lambda *a, **kw: None)

    try:
        text = 'Проверить письмо перед встречей'
        store.add(text, time.time() - 1)
        poll()
        assert not shown and store.pending_notifications()
        online = True
        poll()
        poll()
        assert shown == [text]
        assert p._banner.isVisible() and p._banner_text.text() == text
        p._reminder_tabs.setCurrentIndex(1)
        assert p.notify_list.count() == 1
        assert p._notifications_cache[0]['text'] == text
    finally:
        store.close()


def test_n8n_execution_history_button_sends_selected_workflow_id(panel):
    from PySide6.QtWidgets import QPushButton

    window, _app = panel
    button = next(button for button in window.findChildren(QPushButton)
                  if button.property('automation_action') == 'executions')
    old_name = window.auto_rule_name.text()
    try:
        window.auto_rule_name.setText('wf-fixture')
        button.click()
        msg = next(msg for msg in reversed(window.bus.sent) if msg['type'] == 'automation.action')
        assert msg['action'] == 'executions' and msg['workflow_id'] == 'wf-fixture'
    finally:
        window.auto_rule_name.setText(old_name)


def test_kanban_qt_move_keeps_card_and_workflow_selected(panel, tmp_path, monkeypatch):
    import noah
    from noah.core_handlers.automation import handle_automation
    from noah.workflow_builder import WorkflowEngine
    from types import SimpleNamespace

    window, _app = panel
    monkeypatch.setattr(noah, 'DATA_DIR', tmp_path)
    wf = WorkflowEngine(tmp_path).save_workflow({'name': 'Qt workflow'})
    replies = SimpleNamespace(send=lambda msg: window._handle_bus_automation_result(msg, msg['type']))

    def respond(message):
        handle_automation(None, replies, message, 'automation.action')

    respond({'action': 'wf_list'})
    assert window._active_wf_name == wf['name']
    assert window.wf_canvas._wf['id'] == wf['id']
    window.kb_col_cmb.setCurrentIndex(window.kb_col_cmb.findData('idea'))
    window.kb_title_ed.setText('Qt card')
    window._kanban_add_clicked()
    respond(window.bus.sent[-1])
    window._kanban_lists['idea'].setCurrentRow(0)
    card_id = window._kanban_selected_card_id()
    assert card_id
    window.kb_col_cmb.setCurrentIndex(window.kb_col_cmb.findData('plan'))
    window._kanban_move_clicked()
    respond(window.bus.sent[-1])
    assert window._kanban_lists['idea'].count() == 0
    assert window._kanban_lists['plan'].currentItem().text() == 'Qt card'
    assert window._kanban_selected_card_id() == card_id
    window._kanban_del_clicked()
    respond(window.bus.sent[-1])
    assert window._kanban_lists['plan'].count() == 0
    assert window._active_wf_name == wf['name'] and window.wf_canvas._wf['id'] == wf['id']


def test_mail_settings_save_preserves_custom_transport_and_account_identity(panel, monkeypatch):
    from copy import deepcopy
    from noah.ui import panel_bus_runtime_mixin as runtime

    window, _app = panel
    original = deepcopy(window.cfg)
    saved = []
    account = {'id': 'stable-fixture', 'label': 'Custom', 'enabled': False, 'address': 'old@example.test',
               'password': 'fixture', 'timeout': 24}
    monkeypatch.setattr(runtime.cfgmod, 'load', lambda *a, **kw: deepcopy(original))
    monkeypatch.setattr(runtime.cfgmod, 'save', lambda cfg: saved.append(deepcopy(cfg)))
    window._email_accounts_data[:] = [account]
    window.cmb_email_accounts.clear()
    window.cmb_email_accounts.addItem('Custom', 0)
    window.ed_email_addr.setText('renamed@example.test')
    window.sp_email_imap_port.setValue(1143)
    window.sp_email_smtp_port.setValue(1587)
    window.cmb_email_smtp_tls.setCurrentIndex(window.cmb_email_smtp_tls.findData("implicit"))
    window.cb_email_imap_ssl.setChecked(False)
    window._save_settings(silent=True)
    email = saved[-1]['email']
    selected, = email['accounts']
    assert selected['address'] == 'renamed@example.test'
    assert email['active_account'] == 'stable-fixture'
    assert (selected['imap_port'], selected['smtp_port'], selected['use_ssl']) == (1143, 1587, False)
    assert selected['smtp_tls_mode'] == email['smtp_tls_mode'] == 'implicit'
    assert (selected['id'], selected['label'], selected['enabled'], selected['timeout']) == ('stable-fixture', 'Custom', False, 24)


def test_mail_account_switch_keeps_edits_and_loads_active_account(monkeypatch):
    from copy import deepcopy
    from noah.ui import panel as panelmod

    config = deepcopy(panelmod.cfgmod.load())
    config['email'].update(address='old@example.test', active_account='custom-b', accounts=[
        {'id': 'custom-a', 'address': 'a@example.test', 'imap_port': 1143, 'smtp_port': 1587, 'use_ssl': False},
        {'id': 'custom-b', 'address': 'b@example.test', 'imap_port': 1993, 'smtp_port': 465, 'use_ssl': True},
    ])
    monkeypatch.setattr(panelmod.cfgmod, 'load', lambda *a, **kw: deepcopy(config))
    with _open_panel(persist=True) as (window, _app):
        saved = []
        monkeypatch.setattr(panelmod.cfgmod, 'save', lambda obj: saved.append(deepcopy(obj)))
        assert window.cmb_email_accounts.currentData() == 1
        assert window.ed_email_addr.text() == 'b@example.test'
        window.sp_email_smtp_port.setValue(2587)
        window.cmb_email_accounts.setCurrentIndex(0)
        assert window.ed_email_addr.text() == 'a@example.test'
        assert window.sp_email_imap_port.value() == 1143 and not window.cb_email_imap_ssl.isChecked()
        window.sp_email_imap_port.setValue(2143)
        window.cmb_email_accounts.setCurrentIndex(1)
        assert window.sp_email_smtp_port.value() == 2587
        window._save_settings(silent=True)
        email = saved[-1]['email']
        assert email['active_account'] == 'custom-b'
        assert [(a['id'], a['imap_port'], a['smtp_port']) for a in email['accounts']] == [
            ('custom-a', 2143, 1587), ('custom-b', 1993, 2587),
        ]


def test_mail_panel_opens_and_repairs_invalid_port_without_silent_fallback(monkeypatch):
    from copy import deepcopy
    from noah.actions import email_imap
    from noah.ui import panel as panelmod

    config = deepcopy(panelmod.cfgmod.load())
    config['email'].update(imap_port='invalid', accounts=[
        {'id': 'broken', 'address': 'user@example.test', 'imap_port': 'invalid', 'smtp_port': 465},
    ], active_account='broken')
    current = [config]
    monkeypatch.setattr(panelmod.cfgmod, 'load', lambda *a, **kw: deepcopy(current[0]))
    monkeypatch.setattr(panelmod.cfgmod, 'save', lambda obj: current.__setitem__(0, deepcopy(obj)))
    with _open_panel(persist=True) as (window, _app):
        assert window.sp_email_imap_port.value() == 0
        window._save_settings(silent=True)
        assert 'imap_port' in email_imap._cfg()['error']
        window.sp_email_imap_port.setValue(1143)
        window._save_settings(silent=True)
        assert email_imap._cfg()['imap_port'] == 1143
        assert 'error' not in email_imap._cfg()


def test_dictation_stop_delivers_one_result_to_chat_input(fresh_panel, monkeypatch):
    from threading import enumerate as running_threads
    from noah import dictation, voice

    window, _app = fresh_panel
    listeners = []

    class Listener:
        def __init__(self, on_text, **_):
            self.on_text = on_text
            listeners.append(self)

        def start(self):
            return True

        def stop(self):
            pass

    monkeypatch.setattr(voice, 'Listener', Listener)
    monkeypatch.setattr(dictation, 'insert_text_into_active_window', lambda *a, **kw: pytest.fail('chat dictation pasted externally'))
    assert getattr(window, '_dictation_mgr', None) is None
    window.input.setText('Черновик:')
    window._dictate_clicked('chat')
    # Wait for the startup worker without pumping unrelated Qt events.
    for worker in running_threads():
        if worker.name == "noah-dictation-start":
            worker.join(timeout=5)
    assert not window._dictation_start_pending
    assert window._dictation_mgr.active and len(listeners) == 1
    window._dictate_clicked('chat')
    assert window._dictation_mgr.status()['state'] == 'recognizing'
    listeners[0].on_text('голосовая заметка точка')
    listeners[0].on_text('duplicate')
    assert window.input.text() == 'Черновик: Голосовая заметка.'
    assert window._dictation_mgr.status()['history_count'] == 1

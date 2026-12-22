"""Регрессионные тесты визуального и функционального аудита 4 блоков интерфейса."""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


def _qt_works() -> bool:
    try:
        r = subprocess.run(
            [sys.executable, "-c", "from PySide6.QtWidgets import QApplication; app = QApplication([]); assert app is not None"],
            capture_output=True,
            timeout=10,
        )
        return r.returncode == 0
    except Exception:
        return False


needs_qt = pytest.mark.skipif(
    not _qt_works(),
    reason="Qt в этом окружении не загружается (нет libGL) — проверяется на хосте с Qt",
)


class _DummyBus:
    def __init__(self) -> None:
        self.sent: list[dict] = []

    def send(self, msg: dict) -> None:
        self.sent.append(dict(msg))


def test_empty_reminder_add_rejected_and_copy_icon_exists(tmp_path: Path, monkeypatch):
    from noah import config as cfgmod
    from noah import paths as pathsmod
    from noah.actions import reminders as rem_act
    from noah.core import NoahCore, _process_bus_message
    from noah.reminders import ReminderStore
    from noah.ui import icons

    assert "copy" in icons.icon_names()

    monkeypatch.setattr(pathsmod, "_config_override", str(tmp_path))
    monkeypatch.setattr(pathsmod, "_app_data_cache", None)
    monkeypatch.setattr(pathsmod, "_app_data_done", False)
    monkeypatch.setenv("NOAH_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(cfgmod, "CONFIG_PATH", tmp_path / "config.json")
    monkeypatch.setattr(rem_act, "DATA_DIR", tmp_path)
    monkeypatch.setattr(rem_act, "_store", None)
    monkeypatch.setattr(rem_act, "_active_profile", None)
    cfgmod.save(cfgmod.load())

    core = NoahCore(port=0)
    bus = _DummyBus()
    core._bus = bus
    core._reminders = ReminderStore(tmp_path / "reminders.db", profile="default")
    try:
        _process_bus_message(core, bus, {"type": "reminders.add", "text": "   ", "in_minutes": 10})
        res = [m for m in bus.sent if m.get("type") == "reminders.result"][-1]
        assert res["ok"] is False

        bus.sent.clear()
        _process_bus_message(core, bus, {"type": "reminders.list"})
        lst = [m for m in bus.sent if m.get("type") == "reminders.list"][-1]
        assert lst["items"] == []
    finally:
        core.stop()


def test_island_model_audio_volume_and_shelf_title_fallbacks():
    from noah.ui.island import IslandModel

    m = IslandModel()
    m.set_audio_sessions([{"name": "Browser", "volume": 42, "muted": False}])
    d = m.compute_display()
    assert d["audio_sessions"][0]["volume_pct"] == 42

    m.set_shelf_items([{"title": "notes.md", "path": "/tmp/notes.md", "size": 128}])
    assert m.shelf_items[0]["name"] == "notes.md"


@needs_qt
def test_quick_palette_and_island_visual_fixes(tmp_path: Path):
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication, QSpinBox

    from noah.quick_palette import create_quick_palette_widget
    from noah.ui.island import create_island_widget

    app = QApplication.instance() or QApplication([])
    assert app is not None

    qp = create_quick_palette_widget(lambda _cmd: None)
    try:
        qp._refresh("")
        assert qp.list_w.count() > 0
        assert qp.list_w.horizontalScrollBarPolicy() == Qt.ScrollBarAlwaysOff
        assert qp.list_w.textElideMode() == Qt.ElideRight
        for i in range(min(8, qp.list_w.count())):
            it = qp.list_w.item(i)
            assert not it.icon().isNull(), f"row {i} missing SVG icon"
            assert not it.text().startswith("•")
    finally:
        qp.close()

    isl = create_island_widget()
    try:
        assert isl._COMPACT_W >= 318
        assert isl._MINIMAL_W >= 228
        assert isl._tmr_min_spin.buttonSymbols() == QSpinBox.NoButtons
        assert isl._shelf_list.horizontalScrollBarPolicy() == Qt.ScrollBarAlwaysOff
        assert isl._timers_list.horizontalScrollBarPolicy() == Qt.ScrollBarAlwaysOff

        isl.model.start_pomodoro(minutes=25, label="Очень длинная фокус-сессия с длинным заголовком для теста")
        isl.refresh_display()
        assert isl._use_pet_glyph is False
        assert not isl._badge_lbl.pixmap().isNull()

        isl.model.reset_pomodoro()
        isl.model.start_timer(minutes=4, label="Чай с мятой и длинный комментарий для теста")
        isl._set_expanded(False)
        isl.refresh_display()
        assert isl._use_pet_glyph is False
        assert not isl._badge_lbl.pixmap().isNull()
        assert isl._title_lbl.text().endswith("…") or isl._title_lbl.text().endswith("...")
    finally:
        isl.close()


@needs_qt
def test_panel_home_tasks_chat_and_notifications_layout(tmp_path: Path):
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication

    from noah.ui.panel import NotificationBubble, Panel
    from scripts.swarm_common import isolated_env, live_hub_and_core

    app = QApplication.instance() or QApplication([])
    assert app is not None

    nb = NotificationBubble(
        "Очень длинный заголовок уведомления " * 4,
        "Очень длинный текст уведомления без переносов " * 8,
    )
    try:
        assert nb.btn_close.text() == "✕"
        assert nb.lab_title.wordWrap() is True
        assert nb.lab_text.wordWrap() is True
        assert nb.body.layout().contentsMargins().right() >= 36
    finally:
        nb.close()

    with isolated_env("noah_t4b_"):
        with live_hub_and_core(cfg_patch={"ui": {"avatar_renderer": "qpainter"}}) as (port, _hub, _core):
            w = Panel(port=port)
            try:
                w.resize(1280, 860)
                w._switch_page(w.PAGE_HOME)
                w.show()
                for _ in range(50):
                    app.processEvents()

                w._apply_home_widgets({
                    "tasks_summary": "1 из 2",
                    "tasks": [
                        {"id": "t1", "title": "Проверить перенос длинной строки в задаче на Главной странице без наездов", "done": False},
                        {"id": "t2", "title": "Сверить все иконки", "done": True},
                    ],
                })
                for _ in range(25):
                    app.processEvents()

                lay = w.home_widgets_list_layout
                assert lay.count() == 2
                r0 = lay.itemAt(0).widget().geometry()
                r1 = lay.itemAt(1).widget().geometry()
                assert r0.height() >= 20
                assert r1.y() >= r0.y() + r0.height()

                assert w.proactive_dnd_btn.text() == "Пауза 1ч"
                assert not w.proactive_dnd_btn.icon().isNull()

                w._pending_attachments = [{"name": "spec.md", "path": "/tmp/spec.md", "size": 100}]
                w._refresh_attach_bar()
                assert w.attach_lbl.text().startswith("Прикреплено (1/6):")
                assert "📎" not in w.attach_lbl.text()

                w._switch_page(w.PAGE_CHAT)
                w.resize(960, 760)
                w._update_artifact_from_text("```html\n<div>OK</div>\n```")
                for _ in range(15):
                    app.processEvents()
                assert w.chat_split.orientation() == Qt.Vertical
                w.resize(1440, 900)
                for _ in range(15):
                    app.processEvents()
                assert w.chat_split.orientation() == Qt.Horizontal
            finally:
                w.close()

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
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    from noah.ui import panel as panelmod

    mp = pytest.MonkeyPatch()
    p = None
    try:
        mp.setattr(panelmod.cfgmod, "save", lambda *a, **k: None, raising=False)
        mp.setattr(panelmod.ve.ENGINE, "build", lambda *a, **k: None, raising=False)
        mp.setattr(panelmod.Panel, "_audio_enum_start", lambda self: None, raising=False)

        class _DummyBus:
            def __init__(self, *a, **k):
                pass

            def start(self):
                pass

            def stop(self):
                pass

            def send(self, msg):
                pass

        mp.setattr(panelmod, "BusClient", _DummyBus, raising=False)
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

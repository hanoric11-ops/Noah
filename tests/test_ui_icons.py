"""Регрессия v0.36.1: панель НЕ падает на иконках (ValueError у QPixmap.fill).

Хозяин получал при запуске интерфейса:

    ФАТАЛЬНО: запуск Ной.exe — ValueError:
    'PySide6.QtGui.QPixmap.fill' called with wrong argument values:
      PySide6.QtGui.QPixmap.fill(PySide6.QtCore.QByteArray(b'\\x00\\x00\\x00\\x00'),)
    Found signature: QPixmap.fill(fillColor: Union[QColor, str, QRgba64,
                    Any, Qt.GlobalColor, int] = Instance(Qt.white))
    ...
    noah/ui/icons.py, line 137, in qicon
    noah/ui/panel.py, line 1497, in _build_sidebar

Qt 6.7+ убрал перегрузку fill(QByteArray) — панель умирала на первом же
разделе боковой панели. Теперь пустой холст заливается Qt.transparent.

Тесты не требуют дисплея: если PySide6/QtSvg в окружении нет — пропуск.
"""
import os
import subprocess
import sys

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


def _qt_works() -> bool:
    """Qt реально загружается в ЭТОМ процессе (нужны системные libGL и др.).

    В headless-песочнице PySide6 стоит, но QtGui не импортируется
    (libGL.so.1). Тогда тесты Qt пропускаем — на Windows/CI у хозяина
    они выполняются.
    """
    code = "from PySide6.QtGui import QPixmap; print(QPixmap(4, 4).width())"
    try:
        r = subprocess.run([sys.executable, "-c", code], capture_output=True,
                           text=True, timeout=60, env=dict(os.environ))
    except Exception:
        return False
    return r.returncode == 0


needs_qt = pytest.mark.skipif(
    not _qt_works(),
    reason="Qt в этом окружении не загружается (нет libGL) — проверяется у хозяина",
)

pytest.importorskip("PySide6")

from noah.ui import icons  # noqa: E402


@pytest.fixture(scope="module")
def app():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


@needs_qt
def test_all_icons_render_without_error(app):
    """Каждая встроенная иконка рендерится: ни одного исключения."""
    for name in icons.icon_names():
        assert icons.qpixmap(name) is not None, f"иконка {name} не отрисовалась"
        assert icons.qicon(name) is not None, f"QIcon {name} не собрался"


@needs_qt
def test_unknown_icon_is_transparent_placeholder(app):
    """Неизвестное имя — заглушка, а не исключение (UI не должен падать)."""
    ic = icons.qicon("такой-иконки-нет")
    assert ic is not None and not ic.isNull()


@needs_qt
def test_blank_pixmap_is_transparent(app):
    """Пустой холст под иконку — прозрачный (alpha = 0)."""
    pm = icons._blank_pixmap(16)
    assert pm.width() == 16 and pm.height() == 16
    img = pm.toImage()
    assert img.pixelColor(0, 0).alpha() == 0


def test_no_pixmap_fill_with_bytearray():
    """В коде иконок не должно остаться fill(QByteArray(...)) — старый API."""
    import inspect
    src = inspect.getsource(icons)
    code = "\n".join(ln for ln in src.splitlines()
                     if not ln.lstrip().startswith("#"))
    assert "fill(QByteArray" not in code
    assert "Qt.transparent" in code


@needs_qt
def test_render_failure_returns_none_instead_of_raising(app, monkeypatch):
    """Даже если QtSvg откажет — иконка отдаёт None, панель живёт."""
    monkeypatch.setattr(icons, "svg", lambda *a, **k: "<svg><не-разметка")
    assert icons.qicon("home") is None or not icons.qicon("home").isNull()

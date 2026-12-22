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
# Qt can be installed in a separate dependency directory in CI. Use the same
# environment for the availability probe and each clean render subprocess;
# other integration tests may change process-wide import paths afterwards.
_QT_CHILD_ENV = dict(os.environ)


def _qt_works() -> bool:
    """Qt реально загружается в ЭТОМ процессе (нужны системные libGL и др.).

    В headless-песочнице PySide6 стоит, но QtGui не импортируется
    (libGL.so.1). Тогда тесты Qt пропускаем — на Windows/CI у хозяина
    они выполняются.
    """
    code = ("from PySide6.QtWidgets import QApplication; from PySide6.QtGui import QPixmap; "
            "from PySide6.QtSvg import QSvgRenderer; app = QApplication([]); "
            "assert not QPixmap(4, 4).isNull()")
    try:
        r = subprocess.run([sys.executable, "-c", code], capture_output=True,
                           text=True, timeout=60, env=_QT_CHILD_ENV)
    except Exception:
        return False
    return r.returncode == 0


needs_qt = pytest.mark.skipif(
    not _qt_works(),
    reason="Qt в этом окружении не загружается (нет libGL) — проверяется у хозяина",
)

pytest.importorskip("PySide6")

from noah.ui import icons  # noqa: E402


def _in_qt_process(body: str) -> None:
    setup = "from PySide6.QtWidgets import QApplication\nfrom noah.ui import icons\napp = QApplication([])\n"
    result = subprocess.run([sys.executable, "-c", setup + body], capture_output=True, text=True, timeout=30,
                            env=_QT_CHILD_ENV)
    assert result.returncode == 0, result.stderr


@needs_qt
def test_all_icons_render_without_error():
    """Каждая встроенная иконка рендерится в процессе без заглушек Qt."""
    _in_qt_process("""
for name in icons.icon_names():
    pixmap, icon = icons.qpixmap(name), icons.qicon(name)
    assert pixmap is not None and not pixmap.isNull(), name
    assert icon is not None and not icon.isNull(), name
""")


@needs_qt
def test_unknown_icon_is_transparent_placeholder():
    _in_qt_process("ic = icons.qicon('такой-иконки-нет'); assert ic is not None and not ic.isNull()")


@needs_qt
def test_blank_pixmap_is_transparent():
    _in_qt_process("""
pm = icons._blank_pixmap(16)
assert pm.width() == 16 and pm.height() == 16
assert pm.toImage().pixelColor(0, 0).alpha() == 0
""")


def test_legacy_followups_use_font_independent_icons():
    assert icons.followup_label("⚡ Кратко тезисами") == ("Кратко тезисами", "zap")
    assert icons.followup_label("🛡️ Отчёт") == ("Отчёт", "shield")
    assert icons.followup_label("Другой совет") == ("Другой совет", None)


def test_no_pixmap_fill_with_bytearray():
    """В коде иконок не должно остаться fill(QByteArray(...)) — старый API."""
    import inspect
    src = inspect.getsource(icons)
    code = "\n".join(ln for ln in src.splitlines()
                     if not ln.lstrip().startswith("#"))
    assert "fill(QByteArray" not in code
    assert "Qt.transparent" in code


@needs_qt
def test_render_failure_returns_none_instead_of_raising():
    """Даже если QtSvg откажет — иконка отдаёт None, панель живёт."""
    _in_qt_process("icons.svg = lambda *a, **k: '<svg><не-разметка'; assert icons.qicon('home') is None")


@needs_qt
def test_aurora_icon_has_a_native_high_dpi_raster():
    _in_qt_process("""
from PySide6.QtCore import QSize
icon = icons.qicon('search', 22)
one = icon.pixmap(QSize(22, 22), 1.0)
two = icon.pixmap(QSize(22, 22), 2.0)
assert one.size() == QSize(22, 22) and one.devicePixelRatio() == 1
assert two.size() == QSize(44, 44) and two.devicePixelRatio() == 2
assert two.toImage() == icons.qpixmap('search', 44).toImage()
""")

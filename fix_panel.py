"""Точечная починка v0.36.2 — панель открывается после сбоев на старте.

Два отчёта хозяина, оба «ФАТАЛЬНО: запуск Ной.exe», оба ДО появления окна:

  30.11.2026, 00:34 — ValueError: 'PySide6.QtGui.QPixmap.fill' called with
      wrong argument values:  QPixmap.fill(QByteArray(b'\\x00\\x00\\x00\\x00'),)
      File "noah/ui/icons.py", line 137, in qicon
      File "noah/ui/panel.py", line 1497, in _build_sidebar
    (Qt 6.7+ убрал у QPixmap.fill перегрузку с QByteArray.)

  30.11.2026, 01:32 — TypeError: sequence item 0: expected str instance,
      tuple found
      File "noah/ui/panel.py", line 4409, in _settings_page
          _hosts_txt = "\\n".join(_hosts)
    (get_allowed_hosts() отдаёт пары (host, «зачем разрешён»), а код
     склеивал кортежи как строки.)

Скрипт правит ОБА места (каждое — только если оно ещё старое), делает
резервные копии .bak_ГГГГММДД_ЧЧММСС, проверяет результат компиляцией и
откатывает всё при любой неудаче. Только стандартная библиотека.

Запуск: python fix_panel.py  (или двойным кликом Noah_PatchPanel.bat).
Уже исправленная копия: «нечего чинить», файлы не трогаются.
"""
from __future__ import annotations

import io
import py_compile
import shutil
import sys
import time
from pathlib import Path

ICONS = Path("noah") / "ui" / "icons.py"
PANEL = Path("noah") / "ui" / "panel.py"
REPORT = Path("panel_patch_report.txt")
MARK = "noah-fix-362"

_lines: list[str] = []


def say(text: str = "") -> None:
    print(text)
    _lines.append(text)


def write_report(ok: bool) -> None:
    try:
        head = ("ОТЧЁТ ПОЧИНКИ ПАНЕЛИ (v0.36.2)\n"
                + "=" * 60 + "\n"
                + f"Время: {time.strftime('%Y-%m-%d %H:%M:%S')}\n"
                + f"Итог: {'ГОТОВО' if ok else 'НЕ УДАЛОСЬ'}\n\n")
        REPORT.write_text(head + "\n".join(_lines) + "\n", encoding="utf-8")
    except Exception:
        pass


def _backup(path: Path) -> Path:
    bak = path.with_name(path.name + time.strftime(".bak_%Y%m%d_%H%M%S"))
    shutil.copy2(path, bak)
    return bak


# ---------------------------------------------------------------- icons.py
OLD_FILL = 'pixmap.fill(QByteArray(b"\\x00\\x00\\x00\\x00"))'
NEW_FILL = 'pixmap.fill(Qt.transparent)   # ' + MARK


def fix_icons() -> tuple[bool, str]:
    """Заливка холста иконки: QByteArray -> Qt.transparent."""
    if not ICONS.is_file():
        return False, f"нет файла {ICONS}"
    src = io.open(ICONS, encoding="utf-8").read()
    if OLD_FILL not in src:
        return True, "icons.py: уже исправлен (старой заливки нет)"
    bak = _backup(ICONS)
    fixed = src.replace(OLD_FILL, NEW_FILL)
    if "from PySide6.QtCore import Qt" not in fixed:
        fixed = fixed.replace("        from PySide6.QtCore import QByteArray\n",
                              "        from PySide6.QtCore import QByteArray, Qt\n")
    io.open(ICONS, "w", encoding="utf-8").write(fixed)
    py_compile.compile(str(ICONS), doraise=True)   # на ошибку — откат снаружи
    return True, f"icons.py: заливка холста исправлена (копия {bak.name})"


# ---------------------------------------------------------------- panel.py
OLD_PANEL = (
    '        _hosts = supervisor_mod.get_allowed_hosts()\r\n'
    '        _base = [h for h, _w in _hosts if h in {x for x, _y in supervisor_mod.ALLOWED_HOSTS}]\r\n'
    '        _extra = [h for h, _w in _hosts if h not in set(_base)]\r\n'
    '        _hosts_txt = "\\n".join(_hosts)\r\n')
NEW_PANEL = (
    '        # ' + MARK + ': get_allowed_hosts() отдаёт пары (host, «зачем\r\n'
    '        # разрешён»), а здесь склеивались КОРТЕЖИ вместо строк:\r\n'
    '        # TypeError: sequence item 0: expected str instance, tuple found.\r\n'
    '        # Панель падала на странице НАСТРОЙКИ — окно не открывалось.\r\n'
    '        _hosts = supervisor_mod.get_allowed_hosts()\r\n'
    '        _base_names = {x for x, _y in supervisor_mod.ALLOWED_HOSTS}\r\n'
    '        _base = [h for h, _w in _hosts if h in _base_names]\r\n'
    '        _extra = [h for h, _w in _hosts if h not in _base_names]\r\n'
    '        _hosts_txt = "\\n".join(f"{h} — {w}" if w else h for h, w in _hosts)\r\n')


def fix_panel() -> tuple[bool, str]:
    """Белый список host на странице настроек: кортежи -> строки."""
    if not PANEL.is_file():
        return False, f"нет файла {PANEL}"
    src = io.open(PANEL, encoding="utf-8", newline="").read()
    if MARK in src or 'join(f"{h} — {w}" if w else h for h, w in _hosts)' in src:
        return True, "panel.py: уже исправлен"
    candidate = src
    if OLD_PANEL in candidate:
        candidate = candidate.replace(OLD_PANEL, NEW_PANEL, 1)
    # LF-вариант (на случай копии без CRLF)
    lf_old = OLD_PANEL.replace("\r\n", "\n")
    if lf_old in candidate:
        candidate = candidate.replace(lf_old, NEW_PANEL.replace("\r\n", "\n"), 1)
    if '        _hosts_txt = "\\n".join(_hosts)\n' in candidate:
        candidate = candidate.replace(
            '        _hosts_txt = "\\n".join(_hosts)\n',
            '        # ' + MARK + ': строки, а не кортежи (см. отчёт о сбое 01:32)\n'
            '        _hosts_txt = "\\n".join(f"{h} — {w}" if w else h\n'
            '                                for h, w in _hosts)\n', 1)
    if candidate == src:
        return False, ("panel.py: не нашёл строку склейки whitelist — "
                       "файл выглядит иначе, НЕ трогаю")
    bak = _backup(PANEL)
    io.open(PANEL, "w", encoding="utf-8", newline="").write(candidate)
    py_compile.compile(str(PANEL), doraise=True)   # на ошибку — откат снаружи
    return True, f"panel.py: whitelist исправлен (копия {bak.name})"


def main() -> int:
    if not ICONS.is_file() and not PANEL.is_file():
        say("ОШИБКА: рядом нет папки noah/ui/ с файлами Ноя.")
        say("Скопируйте ВСЕ файлы починки в папку Ноя (там, где лежат")
        say("noah\\ui\\panel.py и Noah_GUI.bat) и запустите снова.")
        write_report(False)
        return 1

    backups: list[Path] = []
    touched: list[Path] = []
    try:
        for path, fixer in ((ICONS, fix_icons), (PANEL, fix_panel)):
            if not path.is_file():
                say(f"пропуск: {path} нет")
                continue
            before = path.read_bytes()
            ok, msg = fixer()
            say(msg)
            if not ok:
                raise RuntimeError(msg)
            if path.read_bytes() != before:
                touched.append(path)
                baks = sorted(path.parent.glob(path.name + ".bak_*"))
                if baks:
                    backups.append(baks[-1])
    except Exception as exc:                      # noqa: BLE001 — любой сбой
        say(f"СБОЙ: {type(exc).__name__}: {exc}")
        for path in touched:
            baks = sorted(path.parent.glob(path.name + ".bak_*"))
            if baks:
                shutil.copy2(baks[-1], path)
                say(f"откатил {path} из {baks[-1].name}")
        write_report(False)
        return 3

    if not touched:
        say("")
        say("Нечего чинить: оба файла уже в порядке. Запускайте Noah_GUI.bat.")
        write_report(True)
        return 0

    say("")
    say("Проверка компиляцией: OK.")
    say("ГОТОВО. Запускайте Noah_GUI.bat.")
    write_report(True)
    return 0


if __name__ == "__main__":
    sys.exit(main())

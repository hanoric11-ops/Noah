"""Точечная починка v0.36.1 — панель больше не падает на иконках.

Отчёт о сбое хозяина 30.11.2026, 00:34:42:

    ФАТАЛЬНО: запуск Ной.exe — ValueError:
    'PySide6.QtGui.QPixmap.fill' called with wrong argument values:
      PySide6.QtGui.QPixmap.fill(PySide6.QtCore.QByteArray(b'\\x00\\x00\\x00\\x00'),)
    Found signature: QPixmap.fill(fillColor: Union[QColor, str, QRgba64,
                    Any, Qt.GlobalColor, int] = Instance(Qt.white))
      File "noah/ui/icons.py", line 137, in qicon
          pixmap.fill(QByteArray(b"\\x00\\x00\\x00\\x00"))
      File "noah/ui/panel.py", line 1497, in _build_sidebar
          _ic = _qicon(icon)

Qt 6.7+ убрал у QPixmap.fill перегрузку с QByteArray, и боковая панель
умирала на первом же разделе — окно не открывалось вовсе.

Что делает скрипт (только стандартная библиотека):
  1) в noah/ui/icons.py заменяет заливку холста на Qt.transparent
     (правильный прозрачный цвет, работает и на старом, и на новом Qt);
  2) делает резервную копию icons.py.bak_ГГГГММДД_ЧЧММСС;
  3) проверяет результат компиляцией; при любой неудаче откатывает файл
     из копии и честно пишет об этом в отчёт panel_patch_report.txt.
  Полная версия (v0.36.1) вдобавок делает иконки безопасными: сбой
  рендера одной иконки не валит запуск панели.

Запуск: python fix_panel.py  (или двойным кликом Noah_PatchPanel.bat).
Если копия обновлена целиком — скрипт просто скажет «нечего чинить».
"""
from __future__ import annotations

import io
import py_compile
import shutil
import sys
import time
from pathlib import Path

TARGET = Path("noah") / "ui" / "icons.py"
REPORT = Path("panel_patch_report.txt")
MARKER = "noah-fix-361-transparent-fill"

OLD_FILL = 'pixmap.fill(QByteArray(b"\\x00\\x00\\x00\\x00"))'
NEW_FILL = 'pixmap.fill(Qt.transparent)   # noah-fix-361-transparent-fill'

_lines: list[str] = []


def say(text: str = "") -> None:
    print(text)
    _lines.append(text)


def write_report(ok: bool, notes: list[str]) -> None:
    try:
        head = ("ОТЧЁТ ПОЧИНКИ ПАНЕЛИ (v0.36.1, иконки)\n"
                + "=" * 60 + "\n"
                + f"Время: {time.strftime('%Y-%m-%d %H:%M:%S')}\n"
                + f"Файл: {TARGET}\n"
                + f"Итог: {'ГОТОВО' if ok else 'НЕ УДАЛОСЬ'}\n\n")
        REPORT.write_text(head + "\n".join(notes) + "\n", encoding="utf-8")
    except Exception:
        pass


def main() -> int:
    if not TARGET.is_file():
        say(f"ОШИБКА: файла {TARGET} нет рядом с этим файлом.")
        say("Скопируйте ВСЕ файлы починки в папку Ноя (там, где лежат")
        say("noah\\ui\\icons.py и Noah_GUI.bat) и запустите снова.")
        write_report(False, _lines)
        return 1

    src = io.open(TARGET, encoding="utf-8").read()

    if MARKER in src or ("fill(QByteArray" not in src and "transparent" in src):
        say("Уже починено: в icons.py стоит правильная заливка холста.")
        say("Ничего не меняю. Запускайте Noah_GUI.bat.")
        write_report(True, _lines)
        return 0

    if OLD_FILL not in src:
        say("Не нашёл старую строку заливки холста в icons.py.")
        say("Файл выглядит иначе, чем ожидалось — НЕ трогаю его.")
        say("Обновите копию Ноя целиком (или пришлите этот отчёт в чат).")
        write_report(False, _lines)
        return 2

    backup = TARGET.with_name(
        TARGET.name + time.strftime(".bak_%Y%m%d_%H%M%S"))
    shutil.copy2(TARGET, backup)
    say(f"Резервная копия: {backup.name}")

    fixed = src.replace(OLD_FILL, NEW_FILL)
    # Qt в этом файле импортируется внутри функций — добавляем импорт в
    # общий блок (его видно только при рендере, до Qt дело доходит всегда).
    if "from PySide6.QtCore import Qt" not in fixed:
        fixed = fixed.replace(
            "        from PySide6.QtCore import QByteArray\n",
            "        from PySide6.QtCore import QByteArray, Qt\n")
    io.open(TARGET, "w", encoding="utf-8").write(fixed)
    say("Заливка холста заменена на Qt.transparent.")

    try:
        py_compile.compile(str(TARGET), doraise=True)
        say("Проверка компиляцией: OK.")
    except Exception as exc:  # noqa: BLE001 — любая ошибка = откат
        shutil.copy2(backup, TARGET)
        say(f"Проверка компиляцией НЕ прошла: {type(exc).__name__}: {exc}")
        say("Откатил icons.py из резервной копии — файл как был.")
        write_report(False, _lines)
        return 3

    say("")
    say("ГОТОВО. Запускайте Noah_GUI.bat.")
    say("Дополнительно: Noah_FixPython.bat больше не пишет ложное")
    say("«INSTALL FAILED», если не встал необязательный ruaccent.")
    write_report(True, _lines)
    return 0


if __name__ == "__main__":
    sys.exit(main())

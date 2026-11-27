"""Точечная починка noah/ui/panel.py — падение панели при пустом имени.

Баг (краш-отчёты хозяина 25.11.2026, 18:31 и 20:42): панель строит главную
страницу, функция _update_know_chips рисует плашки знаний и на строке

    f"Имя: {name or 'не сказано'}"

падает с UnboundLocalError: local variable 'name' referenced before
assignment. Причина: имя пользователя в профиле пустое, и на этом пути
переменная name не получает значения вовсе.

Что делает скрипт:
  1) находит в noah/ui/panel.py функцию _update_know_chips;
  2) вставляет в начало её тела безопасные значения по умолчанию
     (name и city) — при пустом профиле плашки покажут «не сказано»;
  2б) дополнительно сканирует тело функции на поля вида {X or '...'}
     (Имя/Город/О себе/...), которым нигде в теле не присваивается значение,
     и подстраховывает и их — чтобы после починки имени не упало
     следующее за ним такое же незаполненное поле (about и т.п.);
  3) делает резервную копию panel.py.bak_ГГГГММДД_ЧЧММСС рядом с файлом;
  4) проверяет результат компиляцией; при любой неудаче откатывает файл
     из копии и честно пишет об этом в отчёт panel_patch_report.txt.

Запуск: python fix_panel.py  (или двойным кликом Noah_PatchPanel.bat).
Скрипт использует только стандартную библиотеку — работает на любом
Питоне Ной (runtime/ или системном).
"""
from __future__ import annotations

import py_compile
import re
import shutil
import sys
import time
from pathlib import Path

TARGET = Path("noah") / "ui" / "panel.py"
REPORT = Path("panel_patch_report.txt")
FUNC = "_update_know_chips"
MARKER = "noah-fix-295-unbound"


def _read_source(path: Path) -> tuple[str, bool]:
    raw = path.read_bytes()
    bom = raw.startswith(b"\xef\xbb\xbf")
    return raw.decode("utf-8-sig"), bom


def _write_source(path: Path, text: str, bom: bool) -> None:
    data = text.encode("utf-8")
    path.write_bytes(b"\xef\xbb\xbf" + data if bom else data)


def _patch_text(text: str) -> tuple[str | None, str]:
    """Возвращает (новый текст, сообщение). None — патчить нечего/не вышло."""
    lines = text.splitlines(keepends=True)

    # 1. Найти строку def _update_know_chips(...):
    def_idx = None
    def_indent = ""
    found = 0
    for i, ln in enumerate(lines):
        m = re.match(r"^([ \t]*)def " + FUNC + r"\b.*:\s*(#.*)?$", ln.rstrip("\r\n"))
        if m:
            found += 1
            if def_idx is None:
                def_idx, def_indent = i, m.group(1)
    if def_idx is None:
        return None, ("ФУНКЦИЯ НЕ НАЙДЕНА: def " + FUNC +
                      " отсутствует в noah/ui/panel.py — пришлите сам файл Ною в чат")
    note = "(определение на строке " + str(def_idx + 1) + ")"
    if found > 1:
        note = "(найдено определений: " + str(found) + ", правлю первое, строка " \
               + str(def_idx + 1) + ")"

    # 2. Уже пропатчено?
    head = "".join(lines[def_idx:def_idx + 80])
    if MARKER in head:
        return None, "УЖЕ ПРОПАТЧЕНО ранее — повтор не нужен " + note

    # 3. Отступ тела: берём у первой непустой строки после def.
    body_indent = def_indent + "    "
    first_body = None
    j = def_idx + 1
    while j < len(lines) and not lines[j].strip():
        j += 1
    if j < len(lines):
        m2 = re.match(r"^([ \t]+)", lines[j])
        if m2 and len(m2.group(1)) > len(def_indent):
            body_indent = m2.group(1)
            first_body = j

    # 4. Не вставлять внутрь докстринга: если тело начинается с докстринга —
    #    вставляем ПОСЛЕ него (докстринг однострочный — сразу после него,
    #    многострочный — после закрывающей тройной кавычки).
    insert_at = def_idx + 1
    if first_body is not None:
        stripped = lines[first_body].strip()
        for triple in ('"""', "'''"):
            if stripped.startswith(triple):
                if stripped.count(triple) >= 2:
                    insert_at = first_body + 1
                else:
                    for k in range(first_body + 1,
                                   min(first_body + 61, len(lines))):
                        if triple in lines[k]:
                            insert_at = k + 1
                            break
                break

    # 4б. Доп. поля: собрать из тела функции имена вида {X or '...'}
    #     (Имя/Город/О себе/...), которым нигде в теле не присваивается
    #     значение, и подстраховать их тоже — иначе после починки name
    #     может упасть следующее такое же незаполненное поле (about и т.п.).
    def_ind = len(def_indent.expandtabs(4))
    body_end = len(lines)
    for j in range(insert_at, len(lines)):
        s = lines[j].expandtabs(4)
        if s.strip() and (len(s) - len(s.lstrip(" "))) <= def_ind:
            body_end = j
            break
    body = "".join(lines[insert_at:body_end])
    idiom_names: list[str] = []
    for m in re.finditer(r"\{(\w+)\s+or\s+(?:'[^']*'|\"[^\"]*\")", body):
        if m.group(1) not in idiom_names:
            idiom_names.append(m.group(1))
    extra: list[str] = []
    for n in idiom_names:
        if n in ("name", "city"):
            continue
        assigned = False
        for ln2 in lines[def_idx + 1:body_end]:
            s2 = ln2.strip()
            if (re.match(r"^" + re.escape(n) + r"\s*=[^=]", s2)
                    or re.match(r"^for\s+" + re.escape(n) + r"\b", s2)
                    or re.match(r"^(?:global|nonlocal)\b.*\b" + re.escape(n) + r"\b", s2)):
                assigned = True
                break
        if not assigned:
            extra.append(n)

    # 5. Перенос строк в файле — сохраняем как есть (CRLF или LF).
    eol = "\r\n" if any(l.endswith("\r\n") for l in lines) else "\n"
    block = [
        f"{body_indent}# {MARKER}: значения по умолчанию — при пустом профиле{eol}",
        f"{body_indent}# функция падала: UnboundLocalError: local variable 'name'{eol}",
        f'{body_indent}name = ""{eol}',
        f'{body_indent}city = ""{eol}',
    ]
    for n in extra:
        block.append(f'{body_indent}{n} = ""{eol}')
    new_lines = lines[:insert_at] + block + lines[insert_at:]
    msg = ("вставлены значения по умолчанию перед строкой "
           + str(insert_at + 1) + " " + note)
    if extra:
        msg += "; дополнительно подстрахованы: " + ", ".join(extra)
    return "".join(new_lines), msg


def _report(status: str, message: str) -> None:
    stamp = time.strftime("%Y-%m-%d %H:%M:%S")
    text = (
        "ОТЧЁТ ПОЧИНКИ ПАНЕЛИ (fix_panel.py)\n"
        "===================================\n"
        f"Время: {stamp}\n"
        f"Статус: {status}\n"
        f"Файл: noah/ui/panel.py\n"
        f"{message}\n"
    )
    REPORT.write_text(text, encoding="utf-8-sig")
    print(text)


def main() -> int:
    if not TARGET.is_file():
        _report("FAIL", "Файл не найден — сначала сделайте git pull в папке проекта")
        return 1
    try:
        text, bom = _read_source(TARGET)
    except UnicodeDecodeError:
        _report("FAIL", "Файл не в UTF-8 — пришлите сам файл noah/ui/panel.py Ною в чат")
        return 1

    try:
        new_text, msg = _patch_text(text)
        if new_text is None:
            already = msg.startswith("УЖЕ")
            _report("SKIP" if already else "FAIL", msg)
            return 0 if already else 1

        stamp = time.strftime("%Y%m%d_%H%M%S")
        backup_path = TARGET.with_name(TARGET.name + ".bak_" + stamp)
        shutil.copy2(TARGET, backup_path)
        _write_source(TARGET, new_text, bom)
        try:
            py_compile.compile(str(TARGET), doraise=True)
        except py_compile.PyCompileError as exc:
            try:
                _write_source(TARGET, text, bom)
                restored = "файл откачен из копии — panel.py остался прежним"
            except OSError:
                restored = ("ОТКАТ НЕ УДАЛСЯ — исходник сохранён в "
                            + backup_path.name
                            + ", переименуйте его обратно в panel.py")
            _report("FAIL", "Вставка не скомпилировалась — " + restored
                    + ". Пришлите файл noah/ui/panel.py Ною в чат. Детали: " + str(exc))
            return 1
        _report("OK", msg + ". Резервная копия: " + backup_path.name
                + ". Теперь запустите Noah_GUI.bat — панель должна открыться.")
        return 0
    except OSError as exc:
        _report("FAIL", "Ошибка чтения/записи: " + str(exc))
        return 1


if __name__ == "__main__":
    sys.exit(main())

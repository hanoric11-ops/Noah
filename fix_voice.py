"""Точечная починка noah/ui/panel.py — настройка «Язык голоса» (v0.30.8).

Просьба хозяина: голос — чистый русский (или другой язык, который
использует пользователь), выбирается в Настройках, без никаких смен
языка. Движок Ной (v0.30.8) уже понимает voice.language — этот скрипт
добавляет в панель Настроек выпадающий список «Язык голоса»:

  • «Русский» — Ной говорит и слушает ТОЛЬКО по-русски, латинские слова
    («Wi-Fi», «Windows») озвучиваются русскими буквами, иероглифы
    убираются — никаких смен языка посреди фразы;
  • «English» — уши слушают английский (whisper), быстрый русский GigaAM
    отключается автоматически.

Что делает скрипт:
  1) убирает задвоение «iv.addWidget(gb_ss)» (регрессия v0.30.5);
  2) вставляет в Настройках комбо «Язык голоса» (рядом с выбором голоса);
  3) вставляет в _save_settings сохранение и мгновенное применение языка
     (set_language у рта и ушей — без перезапуска Ной);
  4) делает резервную копию panel.py.bak_ГГГГММДД_ЧЧММСС рядом с файлом;
  5) проверяет результат компиляцией; при любой неудаче откатывает файл
     из копии и честно пишет об этом в отчёт voice_patch_report.txt;
  6) создаёт удобный Noah_FixVoice.bat (с правильными CRLF-переносами).

Запуск: python fix_voice.py  (или двойным кликом Noah_FixVoice.bat).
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
REPORT = Path("voice_patch_report.txt")
MARKER = "noah-fix-308-lang"

# куда вставить комбо: якорь группы «Голос и уши» (v0.30.5)
ANCHOR_UI = "iv.addWidget(gb_voice)"
# запасной якорь: блок выбора голоса (кнопка «Послушать»)
ANCHOR_UI_FALLBACK = "self.btn_voice_test.clicked.connect(self._voice_test)"
# куда вставить сохранение: комментарий перед чтением combo голоса
ANCHOR_SAVE = "# v0.30.3: выбранный голос — id голоса Kokoro (voice.tts_voice)"
ANCHOR_SAVE_FALLBACK = "idx = self.cmb_voice.currentIndex()"


def _read_source(path: Path) -> tuple[str, bool]:
    raw = path.read_bytes()
    bom = raw.startswith(b"\xef\xbb\xbf")
    return raw.decode("utf-8-sig"), bom


def _write_source(path: Path, text: str, bom: bool) -> None:
    data = text.encode("utf-8")
    path.write_bytes(b"\xef\xbb\xbf" + data if bom else data)


def _indent_of(line: str) -> str:
    m = re.match(r"^([ \t]*)", line)
    return m.group(1) if m else ""


def _ui_block(ind: str, eol: str, fallback: bool) -> str:
    """Комбо «Язык голоса» — блок вставки в Настройки."""
    lines = [
        f"{ind}# {MARKER}: язык голоса (v0.30.8) — один язык для рта и ушей{eol}",
        f'{ind}self.cmb_voice_lang = QComboBox(){eol}',
        f"{ind}try:{eol}",
        f"{ind}    _no_wheel(self.cmb_voice_lang){eol}",
        f"{ind}except Exception:{eol}",
        f"{ind}    pass{eol}",
        f'{ind}self.cmb_voice_lang.addItems(["Русский", "English"]){eol}',
        f"{ind}self.cmb_voice_lang.setToolTip({eol}",
        f'{ind}    "Единый язык голоса (v0.30.8): Ной говорит и слушает ТОЛЬКО\\n"{eol}',
        f'{ind}    "на выбранном языке, без автопереключений. Латинские слова\\n"{eol}',
        f'{ind}    "озвучиваются русскими буквами: Wi-Fi → «вай-фай»."){eol}',
        f"{ind}try:{eol}",
        f'{ind}    _vlang0 = str((self.cfg.get("voice") or {{}}).get("language", "ru") or "ru").strip().lower(){eol}',
        f'{ind}    self.cmb_voice_lang.setCurrentText("English" if _vlang0 == "en" else "Русский"){eol}',
        f"{ind}except Exception:{eol}",
        f"{ind}    pass{eol}",
    ]
    if fallback:
        # запасной путь: у группы может не быть формы flv — размещаем
        # комбо в ту же раскладку, где стоит кнопка «Послушать»
        lines += [
            f"{ind}try:{eol}",
            f"{ind}    _lay_lang = self.btn_voice_test.parentWidget().layout(){eol}",
            f"{ind}    _row_lang = QHBoxLayout(){eol}",
            f'{ind}    _row_lang.addWidget(QLabel("Язык голоса:")){eol}',
            f"{ind}    _row_lang.addWidget(self.cmb_voice_lang){eol}",
            f"{ind}    _lay_lang.addLayout(_row_lang){eol}",
            f"{ind}except Exception:{eol}",
            f"{ind}    pass{eol}",
        ]
    else:
        lines.append(f'{ind}flv.addRow("Язык голоса:", self.cmb_voice_lang){eol}')
    return "".join(lines)


def _save_block(ind: str, eol: str) -> str:
    """Сохранение и мгновенное применение языка в _save_settings."""
    return "".join([
        f"{ind}# {MARKER}: сохраняем и применяем язык голоса (v0.30.8){eol}",
        f"{ind}try:{eol}",
        f'{ind}    _has_lang = getattr(self, "cmb_voice_lang", None) is not None{eol}',
        f'{ind}    _vlang = "en" if _has_lang and self.cmb_voice_lang.currentText().strip().lower().startswith("engl") else "ru"{eol}',
        f'{ind}    cfg.setdefault("voice", {{}})["language"] = _vlang{eol}',
        f'{ind}    _mouth_lang = getattr(ve.ENGINE, "mouth", None){eol}',
        f'{ind}    if _mouth_lang is not None and hasattr(_mouth_lang, "set_language"):{eol}',
        f"{ind}        _mouth_lang.set_language(_vlang){eol}",
        f'{ind}    _ears_lang = getattr(ve.ENGINE, "ears", None){eol}',
        f'{ind}    if _ears_lang is not None and hasattr(_ears_lang, "set_language"):{eol}',
        f"{ind}        _ears_lang.set_language(_vlang){eol}",
        f"{ind}except Exception:{eol}",
        f"{ind}    pass{eol}",
    ])


def _patch_text(text: str) -> tuple[str | None, str]:
    """Возвращает (новый текст, сообщение). None — патчить нечего/не вышло."""
    lines = text.splitlines(keepends=True)
    eol = "\r\n" if any(l.endswith("\r\n") for l in lines) else "\n"

    # 1. Уже пропатчено?
    if MARKER in text:
        return None, "УЖЕ ПРОПАТЧЕНО ранее — повтор не нужен"

    msgs: list[str] = []

    # 2. Убрать задвоение «iv.addWidget(gb_ss)» (регрессия v0.30.5).
    #    Дедуп делаем ДО разборки на строки — все вставки пойдут по
    #    уже исправленному тексту.
    deduped = re.sub(
        r"(^\s*iv\.addWidget\(gb_ss\)\s*\r?\n)(?:\s*iv\.addWidget\(gb_ss\)\s*\r?\n)+",
        r"\1",
        text, flags=re.MULTILINE)
    if deduped != text:
        msgs.append("убрано задвоение iv.addWidget(gb_ss)")
        text = deduped
        lines = text.splitlines(keepends=True)

    # 3. Комбо «Язык голоса» в Настройках
    out_lines: list[str] = []
    ui_done = False
    ui_fallback = False
    for ln in lines:
        if not ui_done and ANCHOR_UI in ln:
            ind = _indent_of(ln)
            out_lines.append(_ui_block(ind, eol, fallback=False))
            out_lines.append(ln)
            ui_done = True
            continue
        if not ui_done and ANCHOR_UI_FALLBACK in ln:
            ind = _indent_of(ln)
            out_lines.append(ln)
            out_lines.append(_ui_block(ind, eol, fallback=True))
            ui_done = True
            ui_fallback = True
            continue
        out_lines.append(ln)
    if not ui_done:
        return None, ("ЯКОРЬ НАСТРОЕК НЕ НАЙДЕН: ни «" + ANCHOR_UI
                      + "», ни кнопка «Послушать» в noah/ui/panel.py — "
                      "пришлите сам файл Ною в чат")
    msgs.append("добавлен выпадающий список «Язык голоса» "
                + ("рядом с кнопкой «Послушать»" if ui_fallback
                   else "в группу «Голос и уши»"))

    # 4. Сохранение языка в _save_settings
    final_lines: list[str] = []
    save_done = False
    for ln in out_lines:
        if not save_done and (ANCHOR_SAVE in ln or ANCHOR_SAVE_FALLBACK in ln):
            final_lines.append(_save_block(_indent_of(ln), eol))
            final_lines.append(ln)
            save_done = True
            continue
        final_lines.append(ln)
    if not save_done:
        return None, ("ЯКОРЬ СОХРАНЕНИЯ НЕ НАЙДЕН: «" + ANCHOR_SAVE
                      + "» отсутствует в _save_settings — пришлите сам "
                      "файл Ною в чат")
    msgs.append("язык сохраняется в voice.language и применяется сразу "
                "(рот и уши, без перезапуска)")

    return "".join(final_lines), "; ".join(msgs)


def _write_bat() -> str:
    """Создать Noah_FixVoice.bat с правильными CRLF-переносами (один раз)."""
    bat = Path("Noah_FixVoice.bat")
    if bat.is_file():
        return ""
    bat.write_bytes(
        "@echo off\r\n"
        "chcp 65001 >nul\r\n"
        'cd /d "%~dp0"\r\n'
        "if exist runtime\\python.exe set PY=runtime\\python.exe\r\n"
        "if not exist runtime\\python.exe set PY=python\r\n"
        "%PY% fix_voice.py\r\n"
        "pause\r\n".encode("utf-8"))
    return "создан Noah_FixVoice.bat"


def _report(status: str, message: str) -> None:
    stamp = time.strftime("%Y-%m-%d %H:%M:%S")
    text = (
        "ОТЧЁТ ПОЧИНКИ ГОЛОСА (fix_voice.py)\n"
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
        bat_msg = _write_bat()
        if bat_msg:
            msg += "; " + bat_msg
        _report("OK", msg + ". Резервная копия: " + backup_path.name
                + ". Теперь запустите Noah_GUI.bat — в Настройках появится "
                "список «Язык голоса».")
        return 0
    except OSError as exc:
        _report("FAIL", "Ошибка чтения/записи: " + str(exc))
        return 1


if __name__ == "__main__":
    sys.exit(main())

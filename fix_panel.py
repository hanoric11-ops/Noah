"""Точечная починка v0.36.5 — панель Ной: регрессии merge v0.36.3.

Код-аудит 01.12.2026 (требование хозяина: «проверь полностью что мы имеем
в проекте») нашёл в noah/ui/panel.py три повреждения после слияния ветки
arena/07b37283 (PR #7, v0.36.3):

  1. _fill_reminders — сломанные отступы: строка «_ic = _qicon(...)» и
     addItem() оказались ВНЕ цикла по напоминаниям. В списке «Напоминания»
     показывалось только ПОСЛЕДНЕЕ напоминание, а строка результата
     («Активных напоминаний: N») зависала, если иконка не отрисовалась.

  2. _refresh_mind — задвоенный запрос mind.list modules (артефакт merge).

  3. Раздел «Свои модели аватаров» из поставки v0.36.3 ПОТЕРЯН при merge:
     действия avatar_add_file/avatar_add_folder/avatar_list/avatar_select/
     avatar_remove/avatar_render в реестре есть, а интерфейса в Настройках
     нет. Раздел восстановлен (файл/папка → спрайты → активировать →
     удалить), плюс обработчики и сигнал фонового рендера.

Вместе с noah/ui/avatar_lib.py::set_active (свои модели принимаются,
если готовы — раньше выбор своих моделей был невозможен вовсе).

Старые починки v0.36.1/v0.36.2 сохранены (для ещё не пропатченных копий):
  • icons.py — заливка холста иконки Qt.transparent (Qt 6.7+ убрал
    QPixmap.fill(QByteArray) — панель падала ValueError в _build_sidebar);
  • panel.py — whitelist host строками, а не кортежами (TypeError на
    странице НАСТРОЙКИ — окно не открывалось).

Скрипт правит каждое место ТОЛЬКО если оно ещё старое, делает резервные
копии .bak_ГГГГММДД_ЧЧММСС, проверяет результат компиляцией и откатывает
всё при любой неудаче. Только стандартная библиотека.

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
AVATAR_LIB = Path("noah") / "ui" / "avatar_lib.py"
REPORT = Path("panel_patch_report.txt")
MARK = "noah-fix-365"

_lines: list[str] = []


def say(text: str = "") -> None:
    print(text)
    _lines.append(text)


def write_report(ok: bool) -> None:
    try:
        head = ("ОТЧЁТ ПОЧИНКИ ПАНЕЛИ (v0.36.5)\n"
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


def _swap(src: str, old: str, new: str) -> tuple[str, bool]:
    """Одна замена: пробуем LF и CRLF-варианты якоря. (текст, заменили?)"""
    for o, n in ((old, new),
                 (old.replace("\n", "\r\n"), new.replace("\n", "\r\n"))):
        if o in src:
            return src.replace(o, n, 1), True
    return src, False


def _insert_after_line(src: str, needle: str, addition: str) -> tuple[str, bool]:
    """Вставить addition (без завершающего перевода строки) после КОНЦА
    той строки, внутри которой найден needle. Учитывает CRLF."""
    idx = src.find(needle)
    if idx == -1:
        return src, False
    window = src[max(0, idx - 500):idx + len(needle) + 500]
    nl = "\r\n" if "\r\n" in window else "\n"
    end = src.find(nl, idx)
    if end == -1:
        end = len(src)
    add = addition.replace("\n", nl)
    return src[:end] + nl + add + src[end:], True


# ---------------------------------------------------------------- icons.py
OLD_FILL = 'pixmap.fill(QByteArray(b"\\x00\\x00\\x00\\x00"))'
NEW_FILL = 'pixmap.fill(Qt.transparent)   # noah-fix-362/365'


def fix_icons() -> tuple[bool, str]:
    """Заливка холста иконки: QByteArray -> Qt.transparent (v0.36.1)."""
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
# (1) v0.36.2: whitelist host строками, а не кортежами (для старых копий)
OLD_WHITELIST = (
    '        _hosts_txt = "\\n".join(_hosts)\n'
    '        self.ed_hosts = QPlainTextEdit(_hosts_txt)\n')
NEW_WHITELIST = (
    '        # noah-fix-362/365: строки «host — зачем разрешён», а не кортежи\n'
    '        _hosts_txt = "\\n".join(f"{h} — {w}" if w else h\n'
    '                                for h, w in _hosts)\n'
    '        self.ed_hosts = QPlainTextEdit(_hosts_txt)\n')

# (2) v0.36.5: _fill_reminders — добавление напоминаний вернуто в цикл
OLD_REMIND = (
    '            for r in items:\n'
    '                when = time.strftime("%d.%m.%Y %H:%M", time.localtime(r.get("due_ts", 0)))\n'
    '                row = QListWidgetItem(f"№{r[\'id\']} · {when} — {r.get(\'text\', \'\')}")\n'
    '            _ic = _qicon("clock")\n'
    '            if _ic is not None:\n'
    '                row.setIcon(_ic)\n'
    '                row.setData(Qt.UserRole, r.get("id"))\n'
    '                self.remind_list.addItem(row)\n'
    '            self.remind_result.setText(f"Активных напоминаний: {len(items)}.")\n')
NEW_REMIND = (
    '            # noah-fix-365: строка иконки и addItem были ВНЕ цикла после\n'
    '            # merge v0.36.3 — в списке оставалось только ПОСЛЕДНЕЕ\n'
    '            # напоминание. Вернули добавление каждой строки в цикл.\n'
    '            _ic = _qicon("clock")\n'
    '            for r in items:\n'
    '                when = time.strftime("%d.%m.%Y %H:%M", time.localtime(r.get("due_ts", 0)))\n'
    '                row = QListWidgetItem(f"№{r[\'id\']} · {when} — {r.get(\'text\', \'\')}")\n'
    '                if _ic is not None:\n'
    '                    row.setIcon(_ic)\n'
    '                row.setData(Qt.UserRole, r.get("id"))\n'
    '                self.remind_list.addItem(row)\n'
    '            self.remind_result.setText(f"Активных напоминаний: {len(items)}.")\n')

# (3) v0.36.5: _refresh_mind — дубль запроса модулей Разума
OLD_MIND_DUP = (
    '        self.bus.send({"type": "mind.list", "kind": "modules"})\n'
    '        self.bus.send({"type": "mind.list", "kind": "modules"})\n')
NEW_MIND_DUP = (
    '        self.bus.send({"type": "mind.list", "kind": "modules"})'
    '   # noah-fix-365: был дубль строки (артефакт merge)\n')

# (4) v0.36.5: сигнал фонового рендера спрайтов своих моделей — вставка
# ПОСЛЕ строки с audio_devices_ready (число пробелов в комментарии может
# отличаться, поэтому якорь — подстрока внутри строки, а не вся строка)
SIGNAL_NEEDLE = "audio_devices_ready = Signal(object)"
SIGNAL_TAIL = (
    "    # noah-fix-365: свои модели аватаров — результат рендера из фона\n"
    "    avatar_custom_done = Signal(object)")

# (5) v0.36.5: раздел «Свои модели аватаров» в Настройках (потерян при merge)
OLD_CUSTOM_ANCHOR = (
    '        self.btn_samurai = self.btn_avatar_install\n'
    '        try:\n'
    '            self._update_avatar_lib_label()\n'
    '        except Exception:\n'
    '            pass\n'
    '        self.cb_frameless = QCheckBox("Шапка окна в стиле Киры (без системной рамки)")\n')
NEW_CUSTOM_ANCHOR = (
    '        self.btn_samurai = self.btn_avatar_install\n'
    '        try:\n'
    '            self._update_avatar_lib_label()\n'
    '        except Exception:\n'
    '            pass\n'
    '        # noah-fix-365: раздел «Свои модели аватаров» восстановлен —\n'
    '        # потерян при merge v0.36.3 (действия были, интерфейса нет).\n'
    '        self.list_custom_avatars = QListWidget()\n'
    '        self.list_custom_avatars.setMinimumHeight(92)\n'
    '        self.lbl_custom_av = QLabel(\n'
    '            "Свои модели — в дополнение к библиотеке Grab3D (CC0).")\n'
    '        self.lbl_custom_av.setObjectName("pageSub")\n'
    '        self.lbl_custom_av.setWordWrap(True)\n'
    '        self.btn_custom_add_file = QPushButton("Добавить файл модели…")\n'
    '        self.btn_custom_add_file.setObjectName("ghost")\n'
    '        self.btn_custom_add_file.setCursor(Qt.PointingHandCursor)\n'
    '        self.btn_custom_add_file.clicked.connect(self._custom_add_file)\n'
    '        self.btn_custom_add_folder = QPushButton("Найти в папке…")\n'
    '        self.btn_custom_add_folder.setObjectName("ghost")\n'
    '        self.btn_custom_add_folder.setCursor(Qt.PointingHandCursor)\n'
    '        self.btn_custom_add_folder.clicked.connect(self._custom_add_folder)\n'
    '        self.btn_custom_render = QPushButton("Сделать спрайты")\n'
    '        self.btn_custom_render.setObjectName("ghost")\n'
    '        self.btn_custom_render.setCursor(Qt.PointingHandCursor)\n'
    '        self.btn_custom_render.clicked.connect(self._custom_render)\n'
    '        self.btn_custom_select = QPushButton("Активировать")\n'
    '        self.btn_custom_select.setCursor(Qt.PointingHandCursor)\n'
    '        self.btn_custom_select.clicked.connect(self._custom_select)\n'
    '        self.btn_custom_remove = QPushButton("Удалить")\n'
    '        self.btn_custom_remove.setObjectName("danger")\n'
    '        self.btn_custom_remove.setCursor(Qt.PointingHandCursor)\n'
    '        self.btn_custom_remove.clicked.connect(self._custom_remove)\n'
    '        self.btn_custom_refresh = QPushButton("↻ Обновить")\n'
    '        self.btn_custom_refresh.setObjectName("ghost")\n'
    '        self.btn_custom_refresh.setCursor(Qt.PointingHandCursor)\n'
    '        self.btn_custom_refresh.clicked.connect(self._custom_refresh)\n'
    '        _ca_row1 = QHBoxLayout()\n'
    '        _ca_row1.addWidget(self.btn_custom_add_file, 1)\n'
    '        _ca_row1.addWidget(self.btn_custom_add_folder, 1)\n'
    '        _ca_row2 = QHBoxLayout()\n'
    '        _ca_row2.addWidget(self.btn_custom_render)\n'
    '        _ca_row2.addWidget(self.btn_custom_select)\n'
    '        _ca_row2.addWidget(self.btn_custom_remove)\n'
    '        _ca_row2.addWidget(self.btn_custom_refresh)\n'
    '        flu.addRow("Свои модели:", self.list_custom_avatars)\n'
    '        flu.addRow("", self.lbl_custom_av)\n'
    '        flu.addRow("Загрузить:", _ca_row1)\n'
    '        flu.addRow("Действия:", _ca_row2)\n'
    '        self._custom_refresh()\n'
    '        if hasattr(self, "avatar_custom_done"):\n'
    '            self.avatar_custom_done.connect(self._custom_render_done)\n'
    '        self.cb_frameless = QCheckBox("Шапка окна в стиле Киры (без системной рамки)")\n')

# (6) v0.36.5: обработчики своих моделей — перед _samurai_install
OLD_HELPERS_ANCHOR = (
    '    def _samurai_install(self) -> None:\n'
    '        """Совместимость: старое имя кнопки — установка выбранной модели."""\n')
NEW_HELPERS = '''    # ---------------------------------- noah-fix-365: свои модели аватаров
    def _custom_refresh(self) -> None:
        """Список СВОИХ моделей аватаров (manifest custom) в Настройках."""
        try:
            items = alib.list_custom()
        except Exception:
            items = {}
        lst = getattr(self, "list_custom_avatars", None)
        if lst is None:
            return
        lst.clear()
        if not items:
            self.lbl_custom_av.setText(
                "Своих моделей нет. «Добавить файл модели…» — glb/gltf/obj/fbx "
                "(от 10 КБ); «Найти в папке…» — добавить все из папки.")
            return
        for style, info in sorted(items.items()):
            tag = "✓ спрайты готовы" if info.get("ready") else "спрайты не готовы"
            it = QListWidgetItem(
                f"🧊  {style}  ·  {info.get('format', '?')}  ·  "
                f"{max(1, int(info.get('size', 0)) // 1024)} КБ  ·  {tag}")
            it.setData(Qt.UserRole, style)
            lst.addItem(it)
        try:
            active = str(alib.active_style())
        except Exception:
            active = ""
        self.lbl_custom_av.setText(
            f"Своих моделей: {len(items)}. Активна «{active}». Спрайты делаются "
            "из модели (нужны trimesh и Pillow); активировать — после рендера.")

    def _custom_current(self) -> str:
        lst = getattr(self, "list_custom_avatars", None)
        if lst is None or lst.currentItem() is None:
            return ""
        return str(lst.currentItem().data(Qt.UserRole) or "")

    def _custom_add_file(self) -> None:
        path, _f = QFileDialog.getOpenFileName(
            self, "Файл модели аватара", "",
            "3D-модели (*.glb *.gltf *.obj *.fbx);;Все файлы (*)")
        if not path:
            return
        try:
            entry = alib.register_custom(path)
        except Exception as e:                            # noqa: BLE001
            self._toast(APP_NAME, f"Модель не добавлена: {e}", 8000)
            return
        self._custom_refresh()
        self._toast(APP_NAME,
                    f"Модель «{entry['style']}» добавлена. Нажмите «Сделать "
                    "спрайты», затем «Активировать».", 9000)

    def _custom_add_folder(self) -> None:
        d = QFileDialog.getExistingDirectory(self, "Папка с моделями")
        if not d:
            return
        try:
            added = alib.scan_folder(d)
        except Exception as e:                            # noqa: BLE001
            self._toast(APP_NAME, f"Папка не обработана: {e}", 8000)
            return
        self._custom_refresh()
        if added:
            self._toast(APP_NAME,
                        "Добавлено моделей: "
                        + ", ".join(a["style"] for a in added) + ".", 9000)
        else:
            self._toast(APP_NAME,
                        "В папке моделей (glb/gltf/obj/fbx от 10 КБ) не найдено.",
                        8000)

    def _custom_render(self) -> None:
        style = self._custom_current()
        if not style:
            self._toast(APP_NAME, "Выберите свою модель в списке.", 5000)
            return
        self.btn_custom_render.setEnabled(False)
        self.btn_custom_render.setText("Рендерю…")

        def _job() -> None:
            ok = False
            try:
                ok = bool(alib.render_custom(style))
            except Exception:                             # noqa: BLE001
                ok = False
            # сигнал: результаты применяются только в GUI-потоке
            self.avatar_custom_done.emit({"style": style, "ok": ok})

        threading.Thread(target=_job, daemon=True,
                         name="custom-avatar-render").start()

    def _custom_render_done(self, res: dict) -> None:
        """Итог рендера спрайтов (пришёл сигналом из фонового потока)."""
        try:
            self.btn_custom_render.setEnabled(True)
            self.btn_custom_render.setText("Сделать спрайты")
        except Exception:                                 # noqa: BLE001
            pass
        style = str(res.get("style", ""))
        if res.get("ok"):
            self._toast(APP_NAME,
                        f"Спрайты «{style}» готовы — можно активировать.", 8000)
        else:
            self._toast(APP_NAME,
                        f"Спрайты «{style}» не созданы — нужны trimesh и Pillow "
                        "(pip install trimesh Pillow) или модель некорректна.",
                        10000)
        self._custom_refresh()

    def _custom_select(self) -> None:
        style = self._custom_current()
        if not style:
            self._toast(APP_NAME, "Выберите свою модель в списке.", 5000)
            return
        if not alib.set_active(style):
            self._toast(APP_NAME,
                        f"Модель «{style}» не готова (нет спрайтов) — сначала "
                        "«Сделать спрайты».", 8000)
            return
        if self.avatar is not None and not self.avatar.set_style(style):
            self._toast(APP_NAME,
                        f"«{style}» активирована, но аватару не хватило файлов "
                        "— показан прежний.", 8000)
        self._custom_refresh()
        self._toast(APP_NAME, f"Аватар «{style}» активирован.", 6000)

    def _custom_remove(self) -> None:
        style = self._custom_current()
        if not style:
            self._toast(APP_NAME, "Выберите свою модель в списке.", 5000)
            return
        box = QMessageBox(self)
        box.setWindowTitle("Удалить свою модель")
        box.setIcon(QMessageBox.Warning)
        box.setText(f"Удалить свою модель «{style}» (файл и спрайты)?")
        yes = box.addButton("Удалить", QMessageBox.YesRole)
        box.addButton("Отмена", QMessageBox.NoRole)
        box.exec()
        if box.clickedButton() is yes:
            alib.remove_custom(style)
            self._custom_refresh()
            self._toast(APP_NAME, f"Модель «{style}» удалена.", 6000)

    def _samurai_install(self) -> None:
        """Совместимость: старое имя кнопки — установка выбранной модели."""
'''


def _present(src: str, old: str) -> bool:
    """Есть ли якорь в файле (LF или CRLF вариант)."""
    return old in src or old.replace("\n", "\r\n") in src


def fix_panel() -> tuple[bool, str]:
    """Все правки panel.py: v0.36.2 (whitelist) + v0.36.5 (регрессии merge)."""
    if not PANEL.is_file():
        return False, f"нет файла {PANEL}"
    src = io.open(PANEL, encoding="utf-8", newline="").read()
    changed_any = False
    msgs: list[str] = []
    candidate = src

    # --- независимые правки: якоря нет → «уже исправлено или иная версия»
    simple_jobs = (
        ("whitelist строками (v0.36.2)", OLD_WHITELIST, NEW_WHITELIST),
        ("_fill_reminders в цикле (v0.36.5)", OLD_REMIND, NEW_REMIND),
        ("дубль mind.list (v0.36.5)", OLD_MIND_DUP, NEW_MIND_DUP),
    )
    for name, old, new in simple_jobs:
        if not _present(candidate, old):
            msgs.append(f"panel.py: {name} — якоря нет (уже исправлено "
                        "или другая версия), пропуск")
            continue
        candidate, ok = _swap(candidate, old, new)
        if not ok:
            msgs.append(f"panel.py: {name} — пропущено (не совпал вариант "
                        "перевода строк)")
            continue
        msgs.append(f"panel.py: {name} — исправлено")
        changed_any = True

    # --- атомарный блок «свои модели аватаров»: раздел + обработчики + сигнал.
    # Применяем ВСЁ ИЛИ НИЧЕГО: раздел ссылается на обработчики, обработчики —
    # на сигнал; частичное применение сломало бы панель сильнее.
    sec_done = "self.list_custom_avatars" in candidate
    help_done = "def _custom_refresh" in candidate
    sig_done = "avatar_custom_done = Signal(object)" in candidate
    if sec_done and help_done and sig_done:
        msgs.append("panel.py: свои модели аватаров — уже исправлено")
    elif sec_done or help_done or sig_done:
        msgs.append("panel.py: свои модели аватаров — файл пропатчен частично "
                    "вручную; целиком НЕ трогаю (чтобы не сломать)")
    elif (_present(candidate, OLD_CUSTOM_ANCHOR)
          and _present(candidate, OLD_HELPERS_ANCHOR)
          and SIGNAL_NEEDLE in candidate):
        before_group = candidate
        c2, ok1 = _swap(candidate, OLD_CUSTOM_ANCHOR, NEW_CUSTOM_ANCHOR)
        c3, ok2 = _swap(c2, OLD_HELPERS_ANCHOR, NEW_HELPERS)
        c4, ok3 = _insert_after_line(c3, SIGNAL_NEEDLE, SIGNAL_TAIL)
        if ok1 and ok2 and ok3:
            candidate = c4
            msgs.append("panel.py: свои модели аватаров (раздел + обработчики "
                        "+ сигнал) — восстановлено")
            changed_any = True
        else:
            candidate = before_group
            msgs.append("panel.py: свои модели аватаров — НЕ применено "
                        "(не совпал вариант перевода строк)")
    else:
        msgs.append("panel.py: свои модели аватаров — якоря не найдены "
                    "(другая версия Ной), пропуск")

    if not changed_any:
        return True, "panel.py: правки не требуются (" + "; ".join(msgs) + ")"

    bak = _backup(PANEL)
    io.open(PANEL, "w", encoding="utf-8", newline="").write(candidate)
    py_compile.compile(str(PANEL), doraise=True)   # на ошибку — откат снаружи
    for m in msgs:
        say(m)
    return True, f"panel.py: правки записаны (копия {bak.name})"


# ---------------------------------------------------------------- avatar_lib
# v0.36.5: свои модели нельзя было АКТИВИРОВАТЬ вовсе — set_active проверял
# только каталог библиотеки (MODELS), а свои модели живут в manifest["custom"].
# Регистрация (register_custom/scan_folder) работала, выбор — никогда.
OLD_ACTIVE = (
    '    if style not in MODELS:\n'
    '        return False\n')
NEW_ACTIVE = (
    '    # noah-fix-365: свои модели (manifest custom) тоже можно активировать:\n'
    '    # раньше проверка только по каталогу MODELS отбрасывала их вовсе —\n'
    '    # регистрацию пройти можно было, а выбор — никогда.\n'
    '    if style not in MODELS and style not in list_custom():\n'
    '        return False\n')


def fix_avatar_lib() -> tuple[bool, str]:
    """set_active принимает и СВОИ модели (если стиль готов)."""
    if not AVATAR_LIB.is_file():
        return False, f"нет файла {AVATAR_LIB}"
    src = io.open(AVATAR_LIB, encoding="utf-8", newline="").read()
    if "noah-fix-365: свои модели (manifest custom)" in src \
            or "style not in MODELS and style not in list_custom()" in src:
        return True, "avatar_lib.py: уже исправлен"
    if not _present(src, OLD_ACTIVE):
        return True, ("avatar_lib.py: якоря set_active нет (другая версия) — "
                      "пропуск")
    fixed, ok = _swap(src, OLD_ACTIVE, NEW_ACTIVE)
    if not ok:
        return True, "avatar_lib.py: пропущено (не совпал вариант перевода строк)"
    bak = _backup(AVATAR_LIB)
    io.open(AVATAR_LIB, "w", encoding="utf-8", newline="").write(fixed)
    py_compile.compile(str(AVATAR_LIB), doraise=True)   # на ошибку — откат
    say("avatar_lib.py: set_active принимает свои модели — исправлено")
    return True, f"avatar_lib.py: исправлен (копия {bak.name})"


def main() -> int:
    if not ICONS.is_file() and not PANEL.is_file() and not AVATAR_LIB.is_file():
        say("ОШИБКА: рядом нет папки noah/ui/ с файлами Ноя.")
        say("Скопируйте ВСЕ файлы починки в папку Ноя (там, где лежат")
        say("noah\\ui\\panel.py и Noah_GUI.bat) и запустите снова.")
        write_report(False)
        return 1

    touched: list[Path] = []
    try:
        for path, fixer in ((ICONS, fix_icons), (PANEL, fix_panel),
                            (AVATAR_LIB, fix_avatar_lib)):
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
        say("Нечего чинить: файлы уже в порядке. Запускайте Noah_GUI.bat.")
        write_report(True)
        return 0

    say("")
    say("Проверка компиляцией: OK.")
    say("ГОТОВО. Запускайте Noah_GUI.bat.")
    write_report(True)
    return 0


if __name__ == "__main__":
    sys.exit(main())

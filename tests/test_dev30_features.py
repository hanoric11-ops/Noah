"""Тесты адаптированных возможностей dev-3.0 в Ное:
  • atomic_io (Windows-ретраи и атомарная замена без оборванных записей)
  • file_leases + интеграция в AgentPool
  • artifacts (самодостаточный HTML + ZIP с pre-1980 timestamp)
  • run_bug_hunters / bug_hunters action (read-only параллельный скан + контракт REGISTRY)
  • quick_palette команды просмотра/помощи
  • интерактивный UI-вьюер, маркеры P/B/A, шпаргалка Ctrl+/ и режим подсказок ? (при наличии Qt GUI)
"""
from __future__ import annotations

import os
import zipfile
from pathlib import Path

import pytest

from noah.actions import REGISTRY
from noah.actions.code_review import run_bug_hunters_dict
from noah.agents import AgentPool
from noah.artifacts import build_bug_hunters_artifact, build_html_artifact, export_artifact_zip
from noah.atomic_io import atomic_write_json, atomic_write_text
from noah.file_leases import FileLeaseTable, file_lease_key
from noah.quick_palette import BUILTIN_PALETTE_COMMANDS


def test_atomic_write_retries_transient_permission_error(tmp_path: Path, monkeypatch):
    target = tmp_path / "nested" / "cfg.json"
    real_replace = os.replace
    calls = {"n": 0}

    def flaky_replace(src, dst):
        calls["n"] += 1
        if calls["n"] < 3:
            raise PermissionError(13, "Sharing violation simulated")
        return real_replace(src, dst)

    monkeypatch.setattr("noah.atomic_io.os.replace", flaky_replace)
    monkeypatch.setattr("noah.atomic_io.time.sleep", lambda _s: None)

    atomic_write_json(target, {"ok": True, "count": 42})
    assert calls["n"] == 3
    assert '"count": 42' in target.read_text(encoding="utf-8")
    leftover_tmps = list(target.parent.glob("*.tmp-*"))
    assert leftover_tmps == []


def test_atomic_write_does_not_follow_preexisting_temp_hardlink(tmp_path: Path, monkeypatch):
    target = tmp_path / "state.json"
    outside = tmp_path / "outside.txt"
    outside.write_text("protected", encoding="utf-8")
    temp_alias = tmp_path / f"{target.name}.tmp-{os.getpid()}-1"
    try:
        os.link(outside, temp_alias)
    except OSError:
        pytest.skip("filesystem does not support hardlinks")

    values = iter((1, 2))
    monkeypatch.setattr("noah.atomic_io._next_seq", lambda: next(values))
    atomic_write_text(target, "new state")

    assert target.read_text(encoding="utf-8") == "new state"
    assert outside.read_text(encoding="utf-8") == "protected"
    assert temp_alias.read_text(encoding="utf-8") == "protected"


def test_atomic_write_cleans_temp_on_permanent_error(tmp_path: Path, monkeypatch):
    target = tmp_path / "broken.txt"

    def always_fail(src, dst):
        raise ValueError("unexpected non-transient error")

    monkeypatch.setattr("noah.atomic_io.os.replace", always_fail)
    with pytest.raises(ValueError):
        atomic_write_text(target, "hello")
    assert not target.exists()
    assert list(tmp_path.glob("*.tmp-*")) == []


def test_file_lease_table_conflict_ttl_and_agent_pool(tmp_path: Path):
    f1 = tmp_path / "sub" / "main.py"
    f1.parent.mkdir()
    f1.write_text("print(1)\n", encoding="utf-8")
    alias = tmp_path / "sub" / ".." / "sub" / "main.py"
    assert file_lease_key(f1) == file_lease_key(alias)

    tbl = FileLeaseTable(default_ttl_s=60.0)
    r1 = tbl.claim(f1, "task_a", label="Агент А", now=1000.0)
    assert r1.granted is True

    # Конфликт для другой задачи
    r2 = tbl.claim(alias, "task_b", label="Агент Б", now=1010.0)
    assert r2.granted is False
    assert r2.holder_task_id == "task_a"
    assert r2.minutes_left >= 1

    # Повторное взятие той же задачей разрешено
    r3 = tbl.claim(alias, "task_a", now=1020.0, ttl_s=120.0)
    assert r3.granted is True

    # После истечения TTL вторая задача может забрать файл
    r4 = tbl.claim(f1, "task_b", now=1200.0)
    assert r4.granted is True
    assert tbl.release_task("task_b") == 1
    assert tbl.list_leases(now=1205.0) == []

    # Интеграция в AgentPool
    pool = AgentPool()
    c_res = pool.claim_file(str(f1), "task_pool_1", label="Тест")
    assert c_res.granted is True
    snap = pool.status_snapshot()
    assert len(snap["leases"]) == 1
    assert pool.release_task_leases("task_pool_1") == 1
    assert pool.active_file_leases() == []


def test_html_artifact_xss_escaping_and_pre1980_zip(tmp_path: Path):
    html_file = build_html_artifact(
        title='Отчёт <script>alert("xss")</script>',
        subtitle="Проверка фильтра",
        kpis=[{"label": "Находок", "value": 1, "filter_severity": "high", "tone": "warn"}],
        findings=[
            {
                "severity": "high",
                "file": "app.py",
                "line": 12,
                "category": "Безопасность",
                "title": "<img src=x onerror=alert(1)>",
                "detail": "Замените на безопасный вызов",
                "votes": 2,
            }
        ],
        source_code="x = eval(user_input)\n",
        out_path=tmp_path / "rep.html",
    )
    txt = html_file.read_text(encoding="utf-8")
    assert "<script>alert" not in txt
    assert "&lt;script&gt;alert" in txt
    assert "eval(user_input)" in txt
    assert "theme-dark" in txt

    # Архивация с дополнительным файлом с pre-1980 mtime
    old_file = tmp_path / "ancient.txt"
    old_file.write_text("old artifact data", encoding="utf-8")
    os.utime(old_file, (-500000, -500000))
    zpath = export_artifact_zip(html_file, extra_files=[old_file])
    assert zpath.is_file()
    with zipfile.ZipFile(zpath, "r") as zf:
        assert sorted(zf.namelist()) == ["ancient.txt", "rep.html"]


def test_bug_hunters_finds_issues_and_builds_artifact(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("NOAH_DATA_DIR", str(tmp_path / "data"))
    bad_py = tmp_path / "sample.py"
    bad_py.write_text(
        "import subprocess\n"
        "def run_cmd(u, items=[]):\n"
        "    try:\n"
        "        subprocess.run(u, shell=True)\n"
        "        return eval(u)\n"
        "    except:\n"
        "        pass\n",
        encoding="utf-8",
    )
    res = run_bug_hunters_dict(path=str(bad_py), count=5, use_llm=False, export_artifact=True)
    assert res["ok"] is True
    assert res["hunters_count"] == 5
    titles = "\n".join(f.get("title", "") for f in res["findings"])
    assert "shell=True" in titles
    assert "eval()" in titles
    assert "except:" in titles
    assert "Изменяемый аргумент" in titles
    art_p = Path(res["artifact_path"])
    assert art_p.is_file()
    assert "Bug Hunters" in art_p.read_text(encoding="utf-8")

    # Проверяем регистрацию действия bug_hunters
    act = REGISTRY.get("bug_hunters")
    assert act is not None
    assert act.risk == "safe"
    # Прямой вызов через action.func тоже работает
    out_str = act.func(code="x = eval('1')", count=2, use_llm=False, export_artifact=False)
    assert "eval()" in out_str

    # Также build_bug_hunters_artifact напрямую на словаре
    art2 = build_bug_hunters_artifact(res, out_path=tmp_path / "direct.html")
    assert art2.is_file()


def test_quick_palette_has_viewer_and_help_commands():
    ids = {c.id for c in BUILTIN_PALETTE_COMMANDS}
    assert "viewer.open" in ids
    assert "review.bug_hunters" in ids
    assert "help.shortcuts" in ids
    assert "help.screen_explain" in ids


def _qt_gui_available() -> bool:
    try:
        from PySide6.QtWidgets import QApplication
        if QApplication.instance() is None:
            os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
            QApplication([])
        return True
    except Exception:
        return False


@pytest.mark.skipif(not _qt_gui_available(), reason="Qt GUI / libGL недоступен в этом окружении")
def test_artifact_viewer_markers_shortcuts_and_help_mode(tmp_path: Path):
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtGui import QColor, QPixmap
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QPushButton, QVBoxLayout, QWidget

    from noah.ui.artifact_viewer import (
        AnnotatableImageCanvas,
        InteractiveReviewViewer,
        ScreenHelpController,
        ShortcutCheatsheetDialog,
    )

    # 1. Холст с маркерами P / B / A
    pm = QPixmap(400, 300)
    pm.fill(QColor("#20242c"))
    canvas = AnnotatableImageCanvas(prompt_for_note=False)
    canvas.set_pixmap(pm, "screen.png")
    canvas.add_marker("point", 0.25, 0.5, note="Кнопка съехала")
    canvas.add_marker("box", 0.1, 0.1, 0.6, 0.4, note="Поправить отступ")
    canvas.add_marker("arrow", 0.8, 0.8, 0.5, 0.5, note="Сюда фокус")
    assert len(canvas.markers) == 3
    out_png = canvas.export_annotated_png(tmp_path / "annotated.png")
    assert out_png is not None and out_png.is_file()
    prompt_txt = canvas.build_markers_prompt()
    assert "#1 [Точка" in prompt_txt
    assert "#2 [Область" in prompt_txt
    assert "#3 [Стрелка" in prompt_txt
    assert canvas.undo_marker() is True
    assert len(canvas.markers) == 2

    # 2. InteractiveReviewViewer + отправка в чат
    sent: list[tuple[str, list[str]]] = []
    md_file = tmp_path / "notes.md"
    md_file.write_text("# Заголовок\nСтрока для проверки\n", encoding="utf-8")
    viewer = InteractiveReviewViewer(
        initial_path=md_file,
        on_send_to_chat=lambda t, atts: sent.append((t, list(atts))),
    )
    viewer.add_review_comment("Строка для проверки", "Нужно уточнить")
    viewer.send_text_review_to_chat()
    assert len(sent) == 1
    assert "Строка для проверки" in sent[0][0]
    assert sent[0][1] == [str(md_file)]

    # 3. Шпаргалка клавиш
    cheat = ShortcutCheatsheetDialog()
    assert cheat.list_widget.count() > 5
    cheat.search_edit.setText("Ctrl+/")
    assert cheat.list_widget.count() >= 1
    cheat.close()

    # 4. Режим подсказок по экрану перехватывает клик вместо выполнения кнопки
    win = QWidget()
    lay = QVBoxLayout(win)
    clicked = {"n": 0}
    action_btn = QPushButton("Опасная кнопка")
    action_btn.setToolTip("Запускает действие")
    action_btn.clicked.connect(lambda: clicked.__setitem__("n", clicked["n"] + 1))
    help_btn = QPushButton("?")
    help_btn.setCheckable(True)
    lay.addWidget(action_btn)
    lay.addWidget(help_btn)
    win.resize(300, 150)
    win.show()

    ctrl = ScreenHelpController(win, toggle_button=help_btn)
    ctrl.activate()
    assert ctrl.active is True
    QTest.mouseClick(action_btn, Qt.LeftButton, pos=QPoint(10, 10))
    assert clicked["n"] == 0  # Действие НЕ сработало, сработала подсказка!
    ctrl.deactivate()
    assert ctrl.active is False
    win.close()

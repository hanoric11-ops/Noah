#!/usr/bin/env python3
"""Прогон #1 — Роль 4: UI-тестировщик / кликер по живой PySide6 Panel (Windows/PC)."""
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.swarm_common import (  # noqa: E402
    SwarmReporter,
    artifacts_dir,
    isolated_env,
    live_hub_and_core,
)


def _pump(app, ms: int = 80) -> None:
    end = time.monotonic() + (ms / 1000.0)
    while time.monotonic() < end:
        app.processEvents()
        time.sleep(0.015)


def _wait_until(app, pred, timeout_s: float = 5.0) -> bool:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        app.processEvents()
        if pred():
            return True
        time.sleep(0.025)
    app.processEvents()
    return bool(pred())


def _click_list_row(QTest, Qt, lw, row: int = 0) -> None:
    it = lw.item(row)
    assert it is not None, f"row {row} missing in {lw}"
    lw.scrollToItem(it)
    rect = lw.visualItemRect(it)
    QTest.mouseClick(lw.viewport(), Qt.LeftButton, Qt.NoModifier, rect.center())


def main() -> int:
    rep = SwarmReporter("Роль 4: UI-тестировщик / кликер (каждая кнопка, плагин и плашка)", 1)
    art = artifacts_dir()

    from PySide6.QtCore import QPoint, Qt, QTimer
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QFileDialog, QPushButton, QScrollArea

    QApplication.setAttribute(Qt.AA_DontUseNativeDialogs, True)
    if QApplication.instance() is None and hasattr(Qt, "AA_ShareOpenGLContexts"):
        QApplication.setAttribute(Qt.AA_ShareOpenGLContexts, True)
    app = QApplication.instance() or QApplication(sys.argv)

    qt_errors: list[str] = []
    try:
        from PySide6.QtCore import qInstallMessageHandler

        def _qt_msg_handler(_mode, _ctx, msg):
            txt = str(msg or "")
            if any(k in txt for k in ("Traceback", "CRITICAL", "QObject::connect", "Cannot queue arguments")):
                qt_errors.append(txt[:240])

        qInstallMessageHandler(_qt_msg_handler)
    except Exception:
        pass

    with isolated_env("noah_pass1_ui_") as tmp:
        # Создаём тестовый hot-plug плагин для живой проверки UI установки/переключения/удаления
        plug_src = tmp / "src_plug"
        (plug_src / "skills" / "ui-click-skill").mkdir(parents=True, exist_ok=True)
        (plug_src / "plugin.json").write_text(
            json.dumps({
                "name": "ui-click-plugin",
                "version": "1.2.3",
                "description": "Тестовый плагин для кликера UI",
                "enabled": True,
            }, ensure_ascii=False),
            encoding="utf-8",
        )
        (plug_src / "skills" / "ui-click-skill" / "SKILL.md").write_text(
            "---\nname: ui-click-skill\ndescription: Навык тестового плагина UI\n---\n"
            "Подробная инструкция тестового навыка из плагина.\n",
            encoding="utf-8",
        )

        from noah.skills import SkillRegistry
        from noah.ui.panel import NotificationBubble, Panel

        # На offscreen QPA (headless CI) используем встроенный QPainter-рендерер аватара,
        # чтобы Chromium WebEngine/OpenGL не падал при захвате экрана без GPU/дисплея.
        is_offscreen = os.environ.get("QT_QPA_PLATFORM", "").strip().lower() == "offscreen"
        ui_patch = {"show_avatar": True}
        if is_offscreen:
            ui_patch["avatar_renderer"] = "qpainter"
        with live_hub_and_core(cfg_patch={"ui": ui_patch, "voice": {"engine": "off"}}) as (port, _hub, core):
            win = Panel(port=port)
            win.resize(1280, 820)
            win.show()
            try:
                rep.check(
                    "Панель открылась и подключилась к живой шине + ядру",
                    lambda: (
                        _wait_until(app, lambda: win.bus.connected and "Подключение" not in win.status_label.text(), 8.0),
                        f"status={win.status_label.text()!r}, brain={win.brain_label.text()!r}",
                    ),
                )

                _pump(app, 250)
                win.grab().save(str(art / "pass1_home.png"))

                # 1. Видимая навигация Aurora: диалог, настройки и каталог разделов.
                def _check_all_nav():
                    def click_page(button, index):
                        assert button.isVisible() and button.isEnabled(), f"page {index}: button unavailable"
                        QTest.mouseClick(button, Qt.LeftButton)
                        _pump(app, 60)
                        assert win.stack.currentIndex() == index, f"page {index} did not activate"
                        page = win.stack.currentWidget()
                        assert page.width() >= 200 and page.height() >= 200, f"page {index} collapsed: {page.size()}"

                    primary = win._aurora_buttons
                    click_page(primary["chat"], win.PAGE_CHAT)
                    click_page(primary["settings"], win.PAGE_SETTINGS)
                    click_page(primary["tools"], win.PAGE_AURORA_TOOLS)
                    expected = set(range(win.PAGE_AURORA)) - {win.PAGE_CHAT, win.PAGE_SETTINGS}
                    assert set(win._aurora_tool_buttons) == expected
                    for index in sorted(expected):
                        if win.stack.currentIndex() != win.PAGE_AURORA_TOOLS:
                            click_page(primary["tools"], win.PAGE_AURORA_TOOLS)
                        button = win._aurora_tool_buttons[index]
                        scroll = button.parentWidget()
                        while scroll is not None and not isinstance(scroll, QScrollArea):
                            scroll = scroll.parentWidget()
                        assert scroll is not None, f"page {index}: tool is outside the scroll area"
                        scroll.ensureWidgetVisible(button)
                        _pump(app, 20)
                        click_page(button, index)
                    return f"проверено {len(expected) + 2} разделов и каталог инструментов"

                rep.check("Клик по всем разделам через навигацию Aurora", _check_all_nav)

                # 2. Все 12 плашек командного центра (PAGE_HOME)
                def _check_all_home_tiles():
                    tiles = getattr(win, "_home_tiles", {})
                    expected_pages = {
                        "dialogs": win.PAGE_CHAT,
                        "messages": win.PAGE_MEMORY,
                        "reminders": win.PAGE_REMIND,
                        "actions": win.PAGE_ACTIONS,
                        "memory": win.PAGE_MEMORY,
                        "system": win.PAGE_SETTINGS,
                        "vision": win.PAGE_SETTINGS,
                        "knowledge": win.PAGE_MEMORY,
                        "recent_dialogs": win.PAGE_CHAT,
                        "recent_reminders": win.PAGE_REMIND,
                        "recent_actions": win.PAGE_LOG,
                        "roadmap": win.PAGE_MIND,
                    }
                    assert set(tiles.keys()) == set(expected_pages.keys()), f"mismatch {tiles.keys()}"
                    for key, target_page in expected_pages.items():
                        win._switch_page(win.PAGE_HOME)
                        _pump(app, 40)
                        tile = tiles[key]
                        sa_h = win.stack.currentWidget().findChild(QScrollArea)
                        if sa_h is not None:
                            sa_h.ensureWidgetVisible(tile)
                            _pump(app, 25)
                        # Кликаем левый верхний отступ карточки (не перехватывается дочерней кнопкой)
                        QTest.mouseClick(tile, Qt.LeftButton, Qt.NoModifier, QPoint(12, 12))
                        _pump(app, 50)
                        assert win.stack.currentIndex() == target_page, (
                            f"Плашка '{key}' перевела на {win.stack.currentIndex()}, ожидалось {target_page}"
                        )
                    win._switch_page(win.PAGE_HOME)
                    _pump(app, 50)
                    return f"все {len(tiles)} плашек главной страницы переходят в нужные разделы"

                rep.check("Клик по всем 12 плашкам командного центра", _check_all_home_tiles)

                # 3. Плагины + системные навыки (PAGE_SKILLS)
                def _check_plugins_and_skills():
                    skills_btn = next(b for b in win.nav_buttons if int(b.property("page")) == win.PAGE_SKILLS)
                    QTest.mouseClick(skills_btn, Qt.LeftButton)
                    _pump(app, 200)
                    sa = win.stack.currentWidget().findChild(QScrollArea)
                    if sa is not None:
                        sa.ensureWidgetVisible(win.btn_plugin_install)
                        _pump(app, 50)

                    # Установка тестового плагина через кнопку «Подключить плагин…»
                    orig_get_dir = QFileDialog.getExistingDirectory
                    QFileDialog.getExistingDirectory = staticmethod(lambda *a, **k: str(plug_src))
                    try:
                        QTest.mouseClick(win.btn_plugin_install, Qt.LeftButton)
                    finally:
                        QFileDialog.getExistingDirectory = orig_get_dir

                    ok_inst = _wait_until(
                        app,
                        lambda: any(p.get("name") == "ui-click-plugin" for p in getattr(win, "_plugins_cache", [])),
                        5.0,
                    )
                    assert ok_inst, "ui-click-plugin не появился в списке после установки"
                    _pump(app, 120)
                    win.grab().save(str(art / "pass1_skills_plugins.png"))

                    # Клик по плагину в списке -> проверка detail
                    if sa is not None:
                        sa.ensureWidgetVisible(win.plugins_list)
                        _pump(app, 40)
                    installed = [p for p in win._plugins_cache
                                 if p.get("name") == "ui-click-plugin" and not p.get("builtin")]
                    assert len(installed) == 1 and installed[0].get("path"), (
                        f"Ожидался один установленный источник: {installed!r}"
                    )
                    plugin_path = installed[0]["path"]

                    def _click_installed_plugin():
                        rows = [i for i in range(win.plugins_list.count())
                                if win.plugins_list.item(i).data(Qt.UserRole) == plugin_path]
                        assert len(rows) == 1, f"Источник {plugin_path!r}: найденные строки {rows!r}"
                        _click_list_row(QTest, Qt, win.plugins_list, rows[0])
                        selected = win._plugin_current()
                        assert selected and selected.get("path") == plugin_path, (
                            f"После клика выбран другой источник: {selected!r}"
                        )

                    _click_installed_plugin()
                    _pump(app, 60)
                    assert "ui-click-plugin" in win.plugins_detail.text()
                    assert "ui-click-skill" in win.plugins_detail.text()

                    # Переключение плагина ВЫКЛ
                    if sa is not None:
                        sa.ensureWidgetVisible(win.btn_plugin_toggle)
                    QTest.mouseClick(win.btn_plugin_toggle, Qt.LeftButton)
                    ok_off = _wait_until(
                        app,
                        lambda: any(
                            p.get("path") == plugin_path and p.get("enabled") is False
                            for p in getattr(win, "_plugins_cache", [])
                        ),
                        5.0,
                    )
                    assert ok_off, "клик «Вкл / Выкл» не выключил плагин"
                    reg = SkillRegistry()
                    assert reg.get_skill("ui-click-skill") is None, "навык выключенного плагина остался активным"

                    # Переключение плагина ВКЛ обратно
                    _click_installed_plugin()
                    QTest.mouseClick(win.btn_plugin_toggle, Qt.LeftButton)
                    ok_on = _wait_until(
                        app,
                        lambda: any(
                            p.get("path") == plugin_path and p.get("enabled") is True
                            for p in getattr(win, "_plugins_cache", [])
                        ),
                        5.0,
                    )
                    assert ok_on, "повторный клик «Вкл / Выкл» не включил плагин"
                    reg2 = SkillRegistry()
                    assert reg2.get_skill("ui-click-skill") is not None

                    # Системный навык — клик прямо по первой выбираемой строке навыка (пропуская заголовки категорий)
                    if sa is not None:
                        sa.ensureWidgetVisible(win.system_skills_list)
                        _pump(app, 40)
                    assert win.system_skills_list.count() > 0
                    skill_row = next(
                        (i for i in range(win.system_skills_list.count())
                         if str(win.system_skills_list.item(i).data(Qt.UserRole) or "").strip()),
                        0,
                    )
                    _click_list_row(QTest, Qt, win.system_skills_list, skill_row)
                    _pump(app, 80)
                    assert win.system_skills_body.isVisible() and len(win.system_skills_body.text().strip()) > 10, (
                        f"system_skills_body не открылся (row={skill_row}, visible={win.system_skills_body.isVisible()}, "
                        f"text={win.system_skills_body.text()[:80]!r})"
                    )

                    # Удаление плагина кнопкой
                    if sa is not None:
                        sa.ensureWidgetVisible(win.btn_plugin_uninstall)
                        _pump(app, 40)
                    _click_installed_plugin()
                    QTest.mouseClick(win.btn_plugin_uninstall, Qt.LeftButton)
                    ok_del = _wait_until(
                        app,
                        lambda: not any(p.get("path") == plugin_path for p in getattr(win, "_plugins_cache", [])),
                        5.0,
                    )
                    assert ok_del, "плагин не удалился по кнопке «Удалить плагин»"
                    return f"install/click/toggle(off->on)/uninstall + клик по {win.system_skills_list.count()} SKILL.md OK"

                rep.check("Плагины (подключить/клик/вкл-выкл/удалить) + системные навыки", _check_plugins_and_skills)

                # 4. Чат + облачко уведомлений + "закрой это напоминание" + диалог подтверждения
                def _check_chat_notify_and_confirm():
                    chat_btn = next(b for b in win.nav_buttons if int(b.property("page")) == win.PAGE_CHAT)
                    QTest.mouseClick(chat_btn, Qt.LeftButton)
                    _pump(app, 100)

                    # Всплывающее облачко -> "закрой это напоминание"
                    win._on_bus({"type": "notify.show", "title": "Напоминание роя", "text": "Пора проверить облачко"})
                    _pump(app, 120)
                    assert len(NotificationBubble.bubbles()) >= 1, "облачко уведомления не появилось"

                    win.input.setText("закрой это напоминание")
                    QTest.mouseClick(win.send_btn, Qt.LeftButton)
                    ok_closed = _wait_until(app, lambda: len(NotificationBubble.bubbles()) == 0, 5.0)
                    assert ok_closed, "фраза «закрой это напоминание» не закрыла облачко"
                    win.grab().save(str(art / "pass1_chat.png"))

                    # Диалог подтверждения опасного действия (action.confirm_request -> Разрешить)
                    confirm_seen = []

                    def _click_confirm_modal():
                        mw = QApplication.activeModalWidget()
                        if mw is None:
                            QTimer.singleShot(60, _click_confirm_modal)
                            return
                        for b in mw.findChildren(QPushButton):
                            if "Разрешить" in b.text():
                                confirm_seen.append(b.text())
                                b.click()
                                return
                        mw.accept()

                    QTimer.singleShot(120, _click_confirm_modal)
                    win._on_bus({
                        "type": "action.confirm_request",
                        "id": "swarm_ui_conf",
                        "action": "sandbox_python",
                        "title": "Разрешить тестовое действие?",
                        "details": ["Тест подтверждения"],
                    })
                    _pump(app, 150)
                    assert confirm_seen, "модальный QMessageBox подтверждения не открылся"
                    return f"облачко закрыто голосовой/чат фразой + диалог подтверждения ({confirm_seen[0]}) OK"

                rep.check("Чат, облачко NotificationBubble -> notify.close_all, action.confirm_request", _check_chat_notify_and_confirm)

                # 5. Напоминания, Контакты, Проекты, Файлы, Действия, Журнал, Разум, Настройки, TitleBar, Аватар
                def _check_remaining_pages():
                    # Напоминания
                    win._switch_page(win.PAGE_REMIND)
                    _pump(app, 80)
                    win.rem_text.setText("проверить рой через 2 часа")
                    win._add_reminder_clicked()
                    _wait_until(app, lambda: win.remind_list.count() >= 1, 4.0)
                    assert win.remind_list.count() >= 1

                    # Контакты
                    win._switch_page(win.PAGE_CONTACTS)
                    _pump(app, 80)
                    win.ct_name.setText("ТестРой")
                    win.ct_phone.setText("+79001112233")
                    win._contact_add_clicked()
                    _wait_until(app, lambda: win.contacts_list.count() >= 1, 4.0)
                    assert win.contacts_list.count() >= 1

                    # Проекты
                    win._switch_page(win.PAGE_PROJECTS)
                    _pump(app, 80)
                    win.pr_name.setText("NoahTestProj")
                    win.pr_path.setText(str(tmp))
                    win._project_add_clicked()
                    _wait_until(app, lambda: win.projects_list.count() >= 1, 4.0)
                    assert win.projects_list.count() >= 1

                    # Проводник / Действия / Журнал
                    win._switch_page(win.PAGE_FILES)
                    _pump(app, 80)
                    win.files_search.setText("README")
                    win._files_search_clicked()
                    _pump(app, 120)

                    win._switch_page(win.PAGE_ACTIONS)
                    _wait_until(app, lambda: win.actions_list.count() > 10, 4.0)
                    assert win.actions_list.count() > 10

                    win._switch_page(win.PAGE_LOG)
                    _pump(app, 60)
                    win._load_journal_into_view()
                    assert len(win.log_view.toPlainText()) > 0

                    # Разум + скриншот
                    win._switch_page(win.PAGE_MIND)
                    _pump(app, 150)
                    win.mind_note_text.setText("Заметка прогона роя")
                    win._mind_add_note()
                    _pump(app, 150)
                    win.grab().save(str(art / "pass1_mind.png"))

                    # Настройки: 5 вкладок + переключатель простого/полного режима + Островок
                    win._switch_page(win.PAGE_SETTINGS)
                    _pump(app, 120)
                    stabs = getattr(win, "_settings_tabs", None)
                    assert stabs is not None and stabs.count() == 5, "ожидаются 5 вкладок, включая доступ и приватность"
                    for ti in range(stabs.count()):
                        stabs.setCurrentIndex(ti)
                        _pump(app, 50)
                    stabs.setCurrentIndex(1)  # Островок, Обучение и Мобильный
                    _pump(app, 60)
                    assert getattr(win, "cb_island", None) is not None and win.cb_island.isVisibleTo(stabs)
                    assert getattr(win, "island", None) is not None, "Островок не поднялся на старте"
                    stabs.setCurrentIndex(0)
                    cb = getattr(win, "cb_settings_simple", None)
                    if cb is not None:
                        cb.setChecked(False)
                        _pump(app, 80)
                        cb.setChecked(True)
                        _pump(app, 80)
                    win.grab().save(str(art / "pass1_settings.png"))

                    # TitleBar глобальный поиск
                    win.titlebar.search.setText("память")
                    _pump(app, 80)
                    assert win.titlebar.popup.count() >= 1, "поиск в шапке не показал вариантов"
                    win.titlebar.popup.hide()

                    # Студия 3D-аватаров (PAGE_AVATAR) + проверка состояний/действий/ракурса + скриншот
                    win._switch_page(win.PAGE_AVATAR)
                    _pump(app, 250)
                    for _lbl in ("Ждёт ответа", "🪑 Сесть / Встать", "🙅 Нет", "😴 Сон", "↺ Сбросить ракурс 3D"):
                        _b = next(
                            (x for x in win.stack.currentWidget().findChildren(QPushButton) if x.text() == _lbl),
                            None,
                        )
                        if _b is not None:
                            QTest.mouseClick(_b, Qt.LeftButton)
                            _pump(app, 60)
                    win._avatar_test_state("idle")
                    _pump(app, 120)
                    win.grab().save(str(art / "pass1_avatar_studio.png"))

                    # Безопасность, Студия и Appgen скриншоты
                    for _pg_idx, _shot in (
                        (win.PAGE_SECURITY, "pass1_security.png"),
                        (win.PAGE_STUDIO, "pass1_studio.png"),
                        (win.PAGE_APPGEN, "pass1_appgen.png"),
                    ):
                        win._switch_page(_pg_idx)
                        _pump(app, 120)
                        win.grab().save(str(art / _shot))

                    # Аватар
                    av = getattr(win, "avatar", None)
                    av_note = "avatar=None"
                    if av is not None:
                        av.set_state("thinking")
                        _pump(app, 50)
                        av.set_state("idle")
                        av_note = f"avatar_snap={len(av.animation_snapshot())}"
                    return f"все {len(win.nav_buttons)} разделов + TitleBar + {av_note} отработали без сбоев"

                rep.check("Напоминания/Контакты/Проекты/Файлы/Действия/Журнал/Разум/Настройки/Поиск/Аватар", _check_remaining_pages)

                rep.check(
                    "Отсутствие критических Qt-ошибок при кликах",
                    lambda: (len(qt_errors) == 0, f"errors={qt_errors[:3]}"),
                )
            finally:
                NotificationBubble.close_all()
                win._really_quit = True
                for tname in ("_home_timer", "_sensor_timer", "_rem_sync_timer", "_boot_timer", "_sessions_refresh", "_island_media_timer"):
                    t = getattr(win, tname, None)
                    if t is not None:
                        try:
                            t.stop()
                        except Exception:
                            pass
                win.close()
                _pump(app, 120)
                win.deleteLater()
                _pump(app, 60)

    ok = rep.write_report("swarm_pass1.md")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())

"""Регрессионные тесты аудита блока «Память и Дела» (reminders, memory, contacts, profiles)."""
from __future__ import annotations

import ast
import json
import sys
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


class _DummyBus:
    def __init__(self) -> None:
        self.sent: list[dict] = []

    def send(self, msg: dict) -> None:
        self.sent.append(msg)


def _setup_isolated_core(tmp_path: Path, monkeypatch):
    from noah import config as cfgmod
    from noah import paths as pathsmod
    from noah.actions import reminders as rem_act
    from noah.actions import companion as comp_act

    monkeypatch.setattr(pathsmod, "_config_override", str(tmp_path))
    monkeypatch.setattr(pathsmod, "_app_data_cache", None)
    monkeypatch.setattr(pathsmod, "_app_data_done", False)
    monkeypatch.setenv("NOAH_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(cfgmod, "CONFIG_PATH", tmp_path / "config.json")
    monkeypatch.setattr(rem_act, "DATA_DIR", tmp_path)
    monkeypatch.setattr(rem_act, "_store", None)
    monkeypatch.setattr(rem_act, "_active_profile", None)
    monkeypatch.setattr(comp_act, "DATA_DIR", tmp_path)

    cfg = cfgmod.load()
    cfgmod.save(cfg)

    from noah.core import NoahCore
    core = NoahCore(port=0)
    bus = _DummyBus()
    core._bus = bus
    return core, bus, cfgmod


def test_contacts_edit_by_id_and_json_vcf_import(tmp_path: Path, monkeypatch):
    from noah.core import _process_bus_message
    from noah.personal import PersonalStore

    ps = PersonalStore(tmp_path / "personal.db", profile="default")
    try:
        cid = ps.contacts_add("Ирина", phone="8-913-000-00-01", email="ir@example.com", note="друг")
        assert cid > 0

        # Переименование контакта по item_id обновляет существующую запись, не плодя дубликат
        cid2 = ps.contacts_add(
            "Ирина Смирнова",
            phone="8-913-000-00-02",
            email="irina@example.com",
            note="коллега\nвторая строка",
            item_id=cid,
        )
        assert cid2 == cid
        items = ps.contacts_list()
        assert len(items) == 1
        assert items[0]["name"] == "Ирина Смирнова"
        assert items[0]["phone"] == "8-913-000-00-02"

        # Экспорт/импорт vCard с экранированием переносов и параметрами (CHARSET/TYPE/folded lines)
        vcf_path = tmp_path / "out.vcf"
        cnt, _ = ps.contacts_export_vcf(vcf_path)
        assert cnt == 1

        raw_vcf = vcf_path.read_text(encoding="utf-8")
        assert "\\n" in raw_vcf

        custom_vcf = tmp_path / "phone.vcf"
        custom_vcf.write_text(
            "BEGIN:VCARD\r\n"
            "VERSION:3.0\r\n"
            "FN;CHARSET=UTF-8:Антон Петров\r\n"
            "TEL;TYPE=WORK,VOICE:+7 999 111-22-33\r\n"
            "EMAIL;TYPE=INTERNET:anton@example.org\r\n"
            "NOTE;CHARSET=UTF-8:первая строка\\nвторая\r\n"
            " строка\r\n"
            "END:VCARD\r\n",
            encoding="utf-8",
        )
        assert ps.contacts_import_vcf(custom_vcf) == 1
        found = ps.contacts_find("Антон")
        assert len(found) == 1
        assert found[0]["phone"] == "+7 999 111-22-33"
        assert found[0]["email"] == "anton@example.org"
        assert "вторая" in found[0]["note"]
    finally:
        ps.close()

    # Через ядро: contacts.import поддерживает .json и contacts.add поддерживает id
    core, bus, _ = _setup_isolated_core(tmp_path / "core_ctx", monkeypatch)
    try:
        json_file = tmp_path / "backup.json"
        json_file.write_text(
            json.dumps([
                {"name": "Борис", "phone": "+7-900-111-22-33", "email": "b@ex.ru", "note": "JSON"},
            ], ensure_ascii=False),
            encoding="utf-8",
        )
        bus.sent.clear()
        _process_bus_message(core, bus, {"type": "contacts.import", "path": str(json_file)})
        res = [m for m in bus.sent if m.get("type") == "personal.result"][-1]
        assert res["ok"] is True
        assert "1" in res["message"]

        contacts = core._personal.contacts_list(profile=core._profile)
        assert len(contacts) == 1 and contacts[0]["name"] == "Борис"
        bid = contacts[0]["id"]

        bus.sent.clear()
        _process_bus_message(core, bus, {
            "type": "contacts.add",
            "id": bid,
            "name": "Борис Иванов",
            "phone": "+7-900-999-88-77",
            "email": "bi@ex.ru",
            "note": "обновлён",
        })
        contacts2 = core._personal.contacts_list(profile=core._profile)
        assert len(contacts2) == 1
        assert contacts2[0]["id"] == bid
        assert contacts2[0]["name"] == "Борис Иванов"
    finally:
        try:
            core._memory.close()
            core._personal.close()
            core._reminders.close()
            if core._mind is not None:
                core._mind.close()
        except Exception:
            pass


def test_profile_rename_and_delete_syncs_all_stores(tmp_path: Path, monkeypatch):
    from noah.core import _process_bus_message
    from noah.home_widgets import HomeWidgetsStore
    from noah.actions import reminders as rem_act
    from noah.actions import companion as comp_act

    core, bus, cfgmod = _setup_isolated_core(tmp_path, monkeypatch)
    try:
        # Создаём второй профиль "Мария" и переключаемся на него
        _process_bus_message(core, bus, {"type": "profile.switch", "name": "Мария"})
        assert core._profile == "Мария"
        assert rem_act.get_store().profile == "Мария"

        # Наполняем все хранилища профиля "Мария": диалог, личное, напоминания, Разум, HomeWidgets
        core._memory.add("user", "Привет, я Мария")
        core._personal.prefs_add("привычки", "пьёт зелёный чай", profile="Мария")
        core._sync_pref_to_mind("привычки", "пьёт зелёный чай")
        rem_out = rem_act.reminders(action="add", text="Позвонить врачу", due="+30m")
        assert "Напоминание" in rem_out
        assert len(core._reminders.pending()) == 1

        hw = HomeWidgetsStore(data_dir=tmp_path, profile="Мария")
        hw.add_task("Прочитать отчёт")
        hw.park_task("Проверка квартала", context="таблица 2")

        # companion actions читают активный профиль "Мария"
        park_out = comp_act.park_resume(action="list")
        assert "Проверка квартала" in park_out
        dig_out = comp_act.daily_digest(hours=24)
        assert "Позвонить врачу" in dig_out
        assert "Проверка квартала" in dig_out

        # Факт-привычка сохраняется с kind="привычка" (не сбрасывается в "факт")
        notes_m = core._mind.knowledge.notes()
        assert any(n["kind"] == "привычка" and "зелёный чай" in n["content"] for n in notes_m)

        # Переименование активного профиля "Мария" -> "Маша" переносит и Mind, и HomeWidgets
        bus.sent.clear()
        _process_bus_message(core, bus, {
            "type": "profiles.edit",
            "old": "Мария",
            "new": "Маша",
            "user_name": "Мария Петрова",
            "user_city": "Казань",
        })
        assert core._profile == "Маша"
        assert any("зелёный чай" in n["content"] for n in core._mind.knowledge.notes())
        assert HomeWidgetsStore(data_dir=tmp_path, profile="Маша").snapshot()["tasks_total"] == 1
        assert not HomeWidgetsStore.profile_path(tmp_path, "Мария").exists()
        assert rem_act.get_store().profile == "Маша"

        # Правка факта памяти mind.action edit шлёт свежие mind.status и mind.list notes
        nid = core._mind.knowledge.notes()[0]["id"]
        bus.sent.clear()
        _process_bus_message(core, bus, {
            "type": "mind.action",
            "action": "edit",
            "id": nid,
            "content": "привычки: пьёт улун по утрам",
        })
        assert any(m.get("type") == "mind.status" for m in bus.sent)
        notes_msg = [m for m in bus.sent if m.get("type") == "mind.list" and m.get("kind") == "notes"]
        assert notes_msg and any("улун" in it["content"] for it in notes_msg[-1]["items"])

        # Удаление активного профиля "Маша" переключает ядро и чистит Mind + HomeWidgets
        bus.sent.clear()
        _process_bus_message(core, bus, {"type": "profiles.delete", "name": "Маша"})
        deleted_msg = [m for m in bus.sent if m.get("type") == "profiles.deleted"][-1]
        assert deleted_msg["ok"] is True
        assert deleted_msg["was_active"] is True
        assert core._profile == "default"
        assert rem_act.get_store().profile == "default"
        assert not HomeWidgetsStore.profile_path(tmp_path, "Маша").exists()
        assert core._mind.knowledge.notes() == []  # в default ничего не было
        # проверяем напрямую в БД, что для "Маша" в Mind не осталось записей
        left = core._mind.knowledge._conn.execute(
            "SELECT COUNT(*) FROM notes WHERE profile = ?", ("Маша",)
        ).fetchone()[0]
        assert left == 0
    finally:
        try:
            core._memory.close()
            core._personal.close()
            core._reminders.close()
            if core._mind is not None:
                core._mind.close()
        except Exception:
            pass


def test_reminders_midnight_phrase_and_colon_cleanup():
    from noah.reminders import parse_due, parse_reminder_input

    txt1, when1 = parse_reminder_input("напомни в 12 ночи выключить сервер")
    assert when1 is not None and when1.endswith("00:00")
    assert parse_due(when1) is not None
    assert "выключить сервер" in txt1

    txt2, when2 = parse_reminder_input("напомни через 5 мин: позвонить врачу")
    assert when2 == "+300s"
    assert txt2 == "позвонить врачу"


def test_panel_memory_remind_contacts_handlers_headless():
    """Проверка UI-логики panel.py через AST-извлечение методов без libGL."""
    from tests.panel_source import panel_implementation_source
    src = panel_implementation_source()
    tree = ast.parse(src)

    # Проверяем наличие returnPressed на строке ввода напоминания
    assert "self.rem_text.returnPressed.connect(self._add_reminder_clicked)" in src
    assert 'b_add = QPushButton("Добавить / сохранить")' in src

    # Извлекаем _switch_page, _contact_edit, _contact_add_clicked, _contact_delete
    panel_classes = [n for n in tree.body if isinstance(n, ast.ClassDef)
                     and (n.name == "Panel" or n.name.endswith("Mixin"))]
    wanted = {"_switch_page", "_sync_aurora_navigation", "_sync_aurora_section_path",
              "_remember_aurora_tool", "_contact_edit", "_contact_add_clicked", "_contact_delete"}
    fn_nodes = [n for cls in panel_classes for n in cls.body
                if isinstance(n, ast.FunctionDef) and n.name in wanted]
    mod = ast.Module(body=fn_nodes, type_ignores=[])
    ast.fix_missing_locations(mod)
    ns: dict = {"ui_tooltips": types.SimpleNamespace(apply_tooltips_to_tree=lambda *a, **k: None)}
    exec(compile(mod, "panel_extract", "exec"), ns)

    class _FakeLine:
        def __init__(self, v: str = "") -> None:
            self._v = v

        def text(self) -> str:
            return self._v

        def setText(self, v: str) -> None:
            self._v = v

        def clear(self) -> None:
            self._v = ""

    class _FakeLabel:
        def __init__(self) -> None:
            self.val = ""

        def setText(self, v: str) -> None:
            self.val = v

    class _FakePanel:
        PAGE_HOME = 0
        PAGE_CHAT = 1
        PAGE_REMIND = 2
        PAGE_MEMORY = 3
        PAGE_ACTIONS = 4
        PAGE_SETTINGS = 5
        PAGE_LOG = 6
        PAGE_USERS = 7
        PAGE_CONTACTS = 8
        PAGE_SKILLS = 9
        PAGE_PROJECTS = 10
        PAGE_FILES = 11
        PAGE_MIND = 12
        PAGE_STUDIO = 13
        PAGE_APPGEN = 14
        PAGE_ARCHMAP = 15
        PAGE_SECURITY = 16
        PAGE_AUTOMATION = 17
        PAGE_SEARCH_AGENTS = 18
        PAGE_MIND_PRO = 19
        PAGE_AVATAR = 20
        PAGE_SUPPORT = 21
        PAGE_AURORA = 22
        PAGE_LABELS = ()

        def __init__(self) -> None:
            self.bus = _DummyBus()
            self.nav_buttons = []
            self.stack = types.SimpleNamespace(setCurrentIndex=lambda _i: None,
                                               widget=lambda _i: None, count=lambda: 23)
            self.aurora_checks = {}
            self._aurora_buttons = {
                key: types.SimpleNamespace(setChecked=lambda checked, k=key:
                                           self.aurora_checks.__setitem__(k, checked))
                for key in ("chat", "tools", "settings")
            }
            self.ct_name = _FakeLine()
            self.ct_phone = _FakeLine()
            self.ct_email = _FakeLine()
            self.ct_note = _FakeLine()
            self.contacts_result = _FakeLabel()
            self._contacts_cache = [
                {"id": 42, "name": "Ирина", "phone": "111", "email": "", "note": ""},
            ]
            self._editing_contact_id = None
            self._ui_lang = "en"

        def _refresh_subtab_bar(self, _i): pass
        def _reflow_memory_grids(self): pass
        def _contact_current(self):
            return self._contacts_cache[0] if self._contacts_cache else None

        _switch_page = ns["_switch_page"]
        _sync_aurora_navigation = ns["_sync_aurora_navigation"]
        _sync_aurora_section_path = ns["_sync_aurora_section_path"]
        _remember_aurora_tool = ns["_remember_aurora_tool"]
        _contact_edit = ns["_contact_edit"]
        _contact_add_clicked = ns["_contact_add_clicked"]
        _contact_delete = ns["_contact_delete"]

    fp = _FakePanel()
    fp._switch_page(fp.PAGE_AURORA)
    assert fp.aurora_checks == {"chat": True, "tools": False, "settings": False}
    fp._switch_page(fp.PAGE_MEMORY)
    assert fp.aurora_checks == {"chat": False, "tools": True, "settings": False}
    sent_types = [(m.get("type"), m.get("action"), m.get("kind")) for m in fp.bus.sent]
    assert ("personal.list", None, "prefs") in sent_types
    assert ("mind.action", "what_i_know", None) in sent_types
    assert ("stats.get", None, None) in sent_types

    fp.bus.sent.clear()
    fp._contact_edit()
    assert fp._editing_contact_id == 42
    fp.ct_name.setText("Ирина Новая")
    fp._contact_add_clicked()
    add_msg = fp.bus.sent[-1]
    assert add_msg["type"] == "contacts.add"
    assert add_msg["id"] == 42
    assert add_msg["name"] == "Ирина Новая"
    assert fp._editing_contact_id is None

    # Удаление текущего редактируемого контакта сбрасывает _editing_contact_id и форму
    fp._contact_edit()
    assert fp._editing_contact_id == 42
    fp._contact_delete()
    assert fp._editing_contact_id is None
    assert fp.ct_name.text() == ""
    assert fp.bus.sent[-1] == {"type": "contacts.delete", "id": 42}

    # Проверяем наличие сброса состояния при profiles.deleted(was_active=True) и profile.changed
    assert 'if msg.get("was_active"):' in src
    assert 'self.bus.send({"type": "mind.action", "action": "what_i_know"})' in src


def test_home_widgets_cyrillic_profiles_isolated(tmp_path: Path):
    from noah.home_widgets import HomeWidgetsStore

    s_def = HomeWidgetsStore(data_dir=tmp_path, profile="default")
    s_mar = HomeWidgetsStore(data_dir=tmp_path, profile="Мария")
    s_ir = HomeWidgetsStore(data_dir=tmp_path, profile="Ирина")
    assert s_def.path != s_mar.path
    assert s_def.path != s_ir.path
    assert s_mar.path != s_ir.path

    s_def.add_task("Задача default")
    s_mar.add_task("Задача Мария")
    s_ir.add_task("Задача Ирина")
    assert [t["title"] for t in s_def.snapshot()["tasks"]] == ["Задача default"]
    assert [t["title"] for t in s_mar.snapshot()["tasks"]] == ["Задача Мария"]
    assert [t["title"] for t in s_ir.snapshot()["tasks"]] == ["Задача Ирина"]


def test_aurora_send_requires_review_for_unseen_attachments():
    import ast
    from types import SimpleNamespace
    from tests.panel_source import panel_implementation_source

    tree = ast.parse(panel_implementation_source())
    method = next(node for node in ast.walk(tree)
                  if isinstance(node, ast.FunctionDef) and node.name == "_aurora_send")
    namespace = {}
    exec(compile(ast.Module(body=[method], type_ignores=[]), "aurora_extract", "exec"), namespace)
    events = []
    panel = SimpleNamespace(
        PAGE_CHAT=1, _aurora_input=SimpleNamespace(text=lambda: "draft"),
        input=SimpleNamespace(setFocus=lambda: events.append("focus")),
        _switch_page=lambda page: events.append(page),
        _send=lambda: events.append("send"), _pending_attachments=[{"name": "notes.txt"}],
    )
    namespace["_aurora_send"](panel)
    assert events == [panel.PAGE_CHAT, "focus"]
    panel._pending_attachments.clear()
    events.clear()
    namespace["_aurora_send"](panel)
    assert events == ["send"]


def test_aurora_navigation_preferences_preserve_fresh_config():
    import ast
    from types import SimpleNamespace
    from tests.panel_source import panel_implementation_source

    tree = ast.parse(panel_implementation_source())
    method = next(node for node in ast.walk(tree)
                  if isinstance(node, ast.FunctionDef) and node.name == "_remember_geometry")
    fresh = {"ui": {"scale": 125}, "voice": {"wake_enabled": False}}
    saved = []
    namespace = {"cfgmod": SimpleNamespace(load=lambda: fresh, save=saved.append)}
    exec(compile(ast.Module(body=[method], type_ignores=[]), "aurora_extract", "exec"), namespace)
    panel = SimpleNamespace(
        cfg={"voice": {"wake_enabled": True}}, width=lambda: 1000, height=lambda: 700,
        isMaximized=lambda: False, _sidebar_widget=SimpleNamespace(isHidden=lambda: False),
        _command_dock=SimpleNamespace(isHidden=lambda: True),
    )
    namespace["_remember_geometry"](panel)
    assert saved == [{"ui": {"scale": 125, "window": {"w": 1000, "h": 700, "max": False},
                             "classic_navigation": True, "auxiliary_controls": False},
                      "voice": {"wake_enabled": False}}]


def test_tray_exit_saves_layout_before_quitting_qt():
    import ast
    from types import SimpleNamespace
    from tests.panel_source import panel_implementation_source

    tree = ast.parse(panel_implementation_source())
    method = next(node for node in ast.walk(tree)
                  if isinstance(node, ast.FunctionDef) and node.name == "_quit_app")
    events = []
    namespace = {
        "QApplication": SimpleNamespace(quit=lambda: events.append("quit")),
        "NotificationBubble": SimpleNamespace(close_all=lambda: None),
    }
    exec(compile(ast.Module(body=[method], type_ignores=[]), "aurora_extract", "exec"), namespace)
    panel = SimpleNamespace(
        _remember_geometry=lambda: events.append("save"),
        bus=SimpleNamespace(stop=lambda: events.append("stop")),
        avatar=None, island=None, tray=None,
    )
    namespace["_quit_app"](panel)
    assert events == ["save", "stop", "quit"]

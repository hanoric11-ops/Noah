"""Дым-тест панели БЕЗ Qt: проверка, что вызываемый код v0.36.4 собран верно.

Qt в headless-песочнице не грузится (нет libGL), поэтому настоящий
tests/test_panel_smoke.py здесь пропускается. А панель хозяин открывает
каждый день — значит, ошибка «x is not defined» в обработчике настроек
или в конструкторе окна должна ловиться и здесь.

Приём: подсовываем пустышку PySide6 в sys.modules, импортируем
noah.ui.panel (он весь на классах и импортах верхнего уровня — код
внутри методов не исполняется) и проверяем:
  • в методах панели и аватара нет обращений к необъявленным именам
    (pyflakes по исходникам — реальная проверка «NameError при клике»);
  • новые обработчики v0.36.4 (установка аватара, библиотека, голоса)
    существуют и вызывают то, что должны.
"""
from __future__ import annotations

import ast
import importlib
import io
import sys
import types
from contextlib import contextmanager
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _read(rel: str) -> str:
    return io.open(ROOT / rel, encoding="utf-8", newline="").read()


def _read_panel_bundle() -> str:
    files = [ROOT / "noah" / "ui" / name for name in (
        "panel_helpers.py", "panel_components.py", "panel_controls_mixin.py",
        "panel_navigation_home_mixin.py", "panel_content_mixin.py", "panel_settings_mixin.py",
        "panel_notifications_mixin.py", "panel_conversation_mixin.py", "panel_bus_runtime_mixin.py",
        "panel_memory_mixin.py", "panel_studio_security_mixin.py", "panel_studio_mixin.py", "panel_tools_pages_mixin.py",
        "panel_bus_dispatch_mixin.py", "panel_provider_settings_mixin.py", "panel_security_hosts_mixin.py",
        "panel_bus_message_handlers_mixin.py",
        "panel_bus_chat_voice_handlers_mixin.py",
        "panel_bus_action_notification_handlers_mixin.py",
        "panel_bus_core_state_handlers_mixin.py",
        "panel_bus_feature_result_handlers_mixin.py",
        "panel_home_dashboard_mixin.py", "panel_home_sensors_mixin.py", "panel_home_widgets_mixin.py",
        "panel_shell_controls_mixin.py", "panel_audio_devices_mixin.py", "panel_dictation_mixin.py", "panel_voice_controls_mixin.py", "panel_profile_controls_mixin.py",
        "panel_avatar_provisioning_mixin.py", "panel_avatar_setup_mixin.py", "panel_avatar_persona_mixin.py", "panel_island_lifecycle_mixin.py",
        "panel_avatar_page_mixin.py", "panel_avatar_preview_mixin.py", "panel_avatar_gallery_mixin.py",
        "panel_chat_render_mixin.py", "panel_chat_input_mixin.py", "panel_proactive_mixin.py", "panel_sessions_mixin.py",
        "panel_settings_sections_mixin.py", "panel_settings_core_mixin.py",
        "panel_mind_knowledge_mixin.py", "panel_skills_mixin.py",
        "panel_avatar_lifecycle_mixin.py", "panel_lifecycle_mixin.py", "panel_window_mixin.py", "panel_accounts_mixin.py",
        "panel_files_mixin.py", "panel_support_mixin.py", "panel_knowledge_mixin.py", "panel_avatar_mixin.py",
    )]
    return "\n".join(p.read_text(encoding="utf-8") for p in files)


class _Anything:
    """Пустышка: любой вызов/атрибут/индексация — снова пустышка."""

    def __init__(self, *a, **k):
        pass

    def __call__(self, *a, **k):
        return _Anything()

    def __getattr__(self, name):
        return _Anything()

    def __setattr__(self, name, value):
        pass

    def __getitem__(self, item):
        return _Anything()

    def __iter__(self):
        return iter(())


def _install_fake_qt() -> None:
    """Минимальные заглушки PySide6, чтобы импорт noah.ui.panel прошёл."""
    if "PySide6" in sys.modules:
        return
    qt = types.ModuleType("PySide6")
    for name in ("QtCore", "QtGui", "QtWidgets", "QtSvg", "QtNetwork"):
        mod = types.ModuleType(f"PySide6.{name}")
        mod.__getattr__ = lambda _name: _Anything          # type: ignore
        setattr(qt, name, mod)
        sys.modules[f"PySide6.{name}"] = mod
    sys.modules["PySide6"] = qt


def test_panel_module_has_no_undefined_names():
    pytest.importorskip("pyflakes")
    from pyflakes.api import checkPath
    from pyflakes.reporter import Reporter

    class _Collect:
        def __init__(self):
            self.bad: list[str] = []

        def unexpectedError(self, filename, msg):
            self.bad.append(f"{filename}: {msg}")

        def syntaxError(self, filename, msg, lineno, offset, text):
            self.bad.append(f"{filename}:{lineno}: {msg}")

        def flake(self, message):
            if "undefined name" in str(message) or "is not defined" in str(message):
                self.bad.append(str(message))

    out = io.StringIO()
    Reporter(out, out)          # поток отчёта не нужен — собираем сами
    collector = _Collect()
    for rel in ("noah/ui/panel.py", "noah/ui/avatar.py",
                "noah/ui/avatar_lib.py", "noah/voice_engine.py",
                "noah/loadguard.py"):
        checkPath(str(ROOT / rel), collector)
    assert not collector.bad, "неопределённые имена (NameError при клике):\n" + \
        "\n".join(collector.bad)


def test_panel_class_defines_v0364_handlers():
    tree = ast.parse(_read("noah/ui/panel.py") + "\n" + _read_panel_bundle())
    methods: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef):
            methods.add(node.name)
    for need in ("_fill_voice_combo", "_voice_test", "_update_voice_status",
                 "_avatar_style_changed", "_avatar_install",
                 "_avatar_install_done", "_update_avatar_lib_label",
                 "_samurai_install"):
        assert need in methods, f"пропал обработчик панели: {need}"
    src = _read("noah/ui/panel.py") + "\n" + _read_panel_bundle()
    # выбор движка речи убран — только честная надпись Blue TTS
    assert "cmb_tts_engine = None" in src
    assert '"kokoro"' not in src
    # библиотека аватаров: список моделей, а не два фиксированных стиля
    assert "alib.list_models()" in src
    assert "alib.download_portrait" in src


def test_avatar_and_lib_import_without_qt(monkeypatch, tmp_path):
    """avatar_lib не зависит от Qt; «не готовый» стиль честно даёт android."""
    import noah.ui.avatar_lib as alib
    monkeypatch.setattr(alib, "AVATARS_DIR", tmp_path / "avatars")
    monkeypatch.setattr(alib, "MANIFEST_FILE", tmp_path / "manifest.json")
    assert alib.active_style() == "android"
    assert alib.style_ready("android")
    assert not alib.style_ready("samurai")


@contextmanager
def stub_qt_panel():
    """Временно подменить PySide6 стабами, импортировать noah.ui.panel и вернуть sys.modules в исходное состояние."""
    class _Meta(type):
        def __getattr__(cls, name):
            if name.startswith("__"):
                raise AttributeError(name)
            return _Any()

    class _Base(metaclass=_Meta):
        def __init__(self, *a, **k):
            pass

        def __getattr__(self, name):
            return _Any()

    class _Any:
        def __init__(self, *a, **k):
            pass

        def __call__(self, *a, **k):
            return _Any()

        def __getattr__(self, name):
            return _Any()

        def __getitem__(self, key):
            return _Any()

        def __or__(self, other):
            return _Any()

        def __ror__(self, other):
            return _Any()

        def __iter__(self):
            return iter(())

    def _factory(*a, **k):
        return _Any()

    saved_mods = {
        k: sys.modules.get(k)
        for k in list(sys.modules)
        if k == "PySide6" or k.startswith("PySide6.") or k == "noah.ui" or k.startswith("noah.ui.")
    }
    try:
        fake = types.ModuleType("PySide6")
        for name in ("QtCore", "QtGui", "QtWidgets", "QtSvg"):
            mod = types.ModuleType(f"PySide6.{name}")

            def _get(name, _base=_Base, _sig=_factory):
                if name.startswith("__"):
                    raise AttributeError(name)
                return _base if name[:1].isupper() else _sig

            mod.__getattr__ = _get
            setattr(fake, name, mod)
            sys.modules[f"PySide6.{name}"] = mod
        sys.modules["PySide6"] = fake
        for k in list(sys.modules):
            if k == "noah.ui" or k.startswith("noah.ui."):
                sys.modules.pop(k, None)
        noah_pkg = sys.modules.get("noah")
        if noah_pkg is not None and hasattr(noah_pkg, "ui"):
            try:
                delattr(noah_pkg, "ui")
            except Exception:
                pass
        yield importlib.import_module("noah.ui.panel")
    finally:
        for k in list(sys.modules):
            if k == "PySide6" or k.startswith("PySide6.") or k == "noah.ui" or k.startswith("noah.ui."):
                sys.modules.pop(k, None)
        noah_pkg = sys.modules.get("noah")
        if noah_pkg is not None and hasattr(noah_pkg, "ui"):
            try:
                delattr(noah_pkg, "ui")
            except Exception:
                pass
        for k, v in saved_mods.items():
            if v is not None:
                sys.modules[k] = v
                if k == "noah.ui" and noah_pkg is not None:
                    setattr(noah_pkg, "ui", v)
                elif k.startswith("noah.ui."):
                    ui_pkg = sys.modules.get("noah.ui")
                    if ui_pkg is not None:
                        setattr(ui_pkg, k.split(".", 2)[2], v)


def test_panel_module_imports_with_stub_qt():
    """Модуль панели импортируется целиком (ловит ошибки уровня класса).

    Qt-тесты у хозяина строят настоящее окно; здесь нужна дешёвая проверка,
    что noah/ui/panel.py импортируется без NameError/ImportError — именно
    такие ошибки ломали запуск в v0.36.1–v0.36.2.
    """
    with stub_qt_panel() as mod:
        assert hasattr(mod, "Panel")
        import inspect
        fit_settings = inspect.signature(mod.Panel._fit_active_settings_tab)
        assert next(iter(fit_settings.parameters), None) == "self", (
            "_fit_active_settings_tab must remain an instance method so Qt signal "
            "connections bind the Panel instance"
        )
        mro = mod.Panel.__mro__
        assert len(mro) == len(set(mro)), "Panel MRO содержит повторяющиеся классы"
        mro_names = [cls.__name__ for cls in mro]
        for name in (
            "_PanelBusChatVoiceHandlersMixin",
            "_PanelBusActionNotificationHandlersMixin",
            "_PanelBusCoreStateHandlersMixin",
            "_PanelBusFeatureResultHandlersMixin",
            "_PanelBusDispatchMixin",
        ):
            assert mro_names.count(name) == 1, f"MRO должен содержать {name} ровно один раз"
        assert max(mro_names.index(name) for name in mro_names if name.endswith("HandlersMixin")) < mro_names.index("_PanelBusDispatchMixin")
        panel_mixins = [cls for cls in mro if cls.__name__.startswith("_Panel")]
        empty_mixins = [cls.__name__ for cls in panel_mixins if not any(callable(value) for name, value in cls.__dict__.items() if not name.startswith("__"))]
        assert empty_mixins == ["_PanelBusMessageHandlersMixin"], f"Лишние пустые mixins в MRO: {empty_mixins}"
        owners: dict[str, list[str]] = {}
        for cls in panel_mixins:
            for name, value in cls.__dict__.items():
                if callable(value) and not name.startswith("__"):
                    owners.setdefault(name, []).append(cls.__name__)
        collisions = {name: classes for name, classes in owners.items() if len(classes) > 1}
        assert not collisions, f"Повторяющиеся методы Panel mixins: {collisions}"


def test_activity_view_filters_local_journal_lines():
    """Activity View filtering stays local and supports categories plus text search."""
    from types import SimpleNamespace

    class _Filter:
        def __init__(self, value):
            self.value = value
        def currentIndex(self):
            return self.value

    class _Text:
        def __init__(self, value):
            self.value = value
        def text(self):
            return self.value

    class _View:
        def setPlainText(self, value):
            self.value = value

    with stub_qt_panel() as mod:
        panel = SimpleNamespace(
            _activity_lines=[
                "2026-01-01 [i] голос: уши запущены",
                "2026-01-01 [!] панель: ошибка запуска",
                "2026-01-01 [i] api: ключ отозван",
            ],
            _activity_filter=_Filter(1),
            _activity_search=_Text("ошибка"),
            log_view=_View(),
        )
        mod.Panel._render_activity_log(panel)
        assert panel.log_view.value == "2026-01-01 [!] панель: ошибка запуска"


def test_privacy_pause_stops_and_restores_capture_settings(monkeypatch):
    """The overview pause disables mic/screen options and restores their saved values."""
    import copy
    from types import SimpleNamespace

    with stub_qt_panel() as mod:
        state = {
            "voice": {"wake_enabled": True},
            "ui": {"voice_input": True},
            "screensense": {"enabled": True},
            "privacy": {},
        }
        method_globals = mod.Panel._toggle_privacy_pause.__globals__
        cfg_module = method_globals["cfgmod"]
        journal_module = method_globals["journal"]
        monkeypatch.setattr(cfg_module, "load", lambda: copy.deepcopy(state))
        fail_save = False

        def _save(value):
            if fail_save:
                raise OSError("disk unavailable")
            state.clear()
            state.update(copy.deepcopy(value))
        monkeypatch.setattr(cfg_module, "save", _save)
        monkeypatch.setattr(journal_module, "log", lambda *a, **k: None)
        monkeypatch.setattr(journal_module, "error", lambda *a, **k: None)

        warnings = []
        monkeypatch.setitem(method_globals, "QMessageBox",
                            SimpleNamespace(warning=lambda *args: warnings.append(args)))
        calls = []
        class _Bus:
            def send(self, payload):
                calls.append(payload)
        class _Button:
            def setText(self, text):
                self.text = text
        class _Checkbox:
            checked = True

            def __init__(self, blocked=False):
                self.blocked = blocked

            def blockSignals(self, blocked):
                previous, self.blocked = self.blocked, blocked
                return previous

            def setChecked(self, checked):
                if self.checked != checked and not self.blocked:
                    calls.append({"autosave": True})
                self.checked = checked

        panel = SimpleNamespace(
            cb_wake=_Checkbox(), cb_voice_in=_Checkbox(), cb_ss_on=_Checkbox(blocked=True),
            _privacy_pause_snapshot=None,
            _privacy_pause_btn=_Button(),
            bus=_Bus(),
            _set_ears_state=lambda enabled: calls.append({"wake_ui": enabled}),
            _refresh_access_overview=lambda: None,
            _listener=None,
        )
        fail_save = True
        mod.Panel._toggle_privacy_pause(panel)
        assert panel._privacy_pause_snapshot is None
        assert state["voice"]["wake_enabled"] is True
        assert not calls
        fail_save = False
        mod.Panel._toggle_privacy_pause(panel)
        assert state["voice"]["wake_enabled"] is False
        assert state["ui"]["voice_input"] is False
        assert state["screensense"]["enabled"] is False
        assert panel._privacy_pause_btn.text == "Возобновить микрофон и экран"
        paused_calls = list(calls)
        fail_save = True
        mod.Panel._toggle_privacy_pause(panel)
        assert panel._privacy_pause_snapshot == state["privacy"]["pause_restore"]
        assert state["voice"]["wake_enabled"] is False
        assert calls == paused_calls
        assert len(warnings) == 2
        fail_save = False
        mod.Panel._toggle_privacy_pause(panel)
        assert state["voice"]["wake_enabled"] is True
        assert state["ui"]["voice_input"] is True
        assert state["screensense"]["enabled"] is True
        assert "pause_restore" not in state["privacy"]
        assert panel.cb_wake.checked and panel.cb_voice_in.checked and panel.cb_ss_on.checked
        assert not panel.cb_wake.blocked and not panel.cb_voice_in.blocked and panel.cb_ss_on.blocked
        assert [event for event in calls if "type" in event] == [
            {"type": "voice.wake_toggle", "enabled": False}, {"type": "config.updated"},
            {"type": "voice.wake_toggle", "enabled": True}, {"type": "config.updated"},
        ]
        assert {"autosave": True} not in calls


def test_bus_dispatch_has_one_handler_for_each_message_type():
    """Диспетчер покрывает все типы сообщений ровно одним специализированным обработчиком."""
    from tests.panel_source import panel_implementation_source

    tree = ast.parse(panel_implementation_source())
    dispatch_cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "_PanelBusDispatchMixin")
    dispatch = next(n for n in dispatch_cls.body if isinstance(n, ast.FunctionDef) and n.name == "_on_bus")
    root = next(n for n in dispatch.body if isinstance(n, ast.If))
    mapping: dict[str, str] = {}
    branch = root
    while True:
        values: list[str] = []
        if isinstance(branch.test, ast.Compare):
            for value in branch.test.comparators:
                if isinstance(value, ast.Constant) and isinstance(value.value, str):
                    values.append(value.value)
                elif isinstance(value, (ast.Tuple, ast.List)):
                    values.extend(item.value for item in value.elts if isinstance(item, ast.Constant) and isinstance(item.value, str))
        assert len(branch.body) == 1 and isinstance(branch.body[0], ast.Return)
        call = branch.body[0].value
        assert isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute)
        handler = call.func.attr
        for message_type in values:
            assert message_type not in mapping, f"Дублируется диспетчеризация {message_type}"
            mapping[message_type] = handler
        if not branch.orelse:
            break
        assert len(branch.orelse) == 1 and isinstance(branch.orelse[0], ast.If)
        branch = branch.orelse[0]

    implementations = {
        node.name
        for cls in tree.body if isinstance(cls, ast.ClassDef) and cls.name.endswith("HandlersMixin")
        for node in cls.body if isinstance(node, ast.FunctionDef) and node.name.startswith("_handle_bus_")
    }
    assert set(mapping.values()) == implementations
    assert len(mapping) == 71


def test_settings_page_source_mentions_blue_only():
    src = _read("noah/ui/panel.py") + "\n" + _read_panel_bundle()
    assert "Это единственный движок речи" in src
    # кнопка установки аватара подписана по-новому
    assert "Установить выбранный аватар" in src

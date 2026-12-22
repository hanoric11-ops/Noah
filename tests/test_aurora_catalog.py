"""Exercise tool routing without a Qt installation."""
import ast
from types import SimpleNamespace

from noah.i18n import tr
from tests.panel_source import panel_implementation_source


class _Signal:
    def connect(self, callback):
        self.callback = callback


class _Action:
    def __init__(self, text, owner=None):
        self.text = text
        self.page = None
        self.checked = False
        self.triggered = _Signal()
        self.toggled = _Signal()

    def setCheckable(self, value):
        self.checkable = value

    def setChecked(self, value):
        self.checked = value

    def setData(self, page):
        self.page = page


class _Menu:
    def __init__(self, title_or_owner, parent=None):
        self.title = title_or_owner if parent is not None else ""
        self.owner = parent or title_or_owner
        self.groups = []
        self.actions = []

    def addMenu(self, submenu):
        self.groups.append((submenu.title, submenu))

    def addAction(self, value):
        action = value if isinstance(value, _Action) else _Action(value)
        self.actions.append(action)
        return action


def test_aurora_catalog_localizes_and_routes_every_legacy_tool():
    tree = ast.parse(panel_implementation_source())
    constants = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name):
            name = node.targets[0].id
            if name in {"PAGE_AURORA", "_ALL_GROUPS_SPEC", "_PAGE_I18N_KEYS"}:
                constants[name] = ast.literal_eval(node.value)
    method = next(node for node in ast.walk(tree)
                  if isinstance(node, ast.FunctionDef) and node.name == "_aurora_tools_menu")
    namespace = {"QMenu": _Menu, "QAction": _Action, "_qicon": lambda _icon: None}
    exec(compile(ast.Module(body=[method], type_ignores=[]), "aurora_catalog", "exec"), namespace)
    selected = []
    panel = SimpleNamespace(
        **constants, PAGE_CHAT=1, PAGE_SETTINGS=5,
        _aurora_text=lambda key: tr(key, "en"), _switch_page=selected.append,
        stack=SimpleNamespace(currentIndex=lambda: 11),
        _populate_profile_menu=lambda menu: None,
        _set_aurora_classic_menu=lambda enabled: None,
        _sidebar_widget=SimpleNamespace(isHidden=lambda: True),
        _command_dock=SimpleNamespace(isHidden=lambda: True, setVisible=lambda enabled: None),
    )
    menu = namespace["_aurora_tools_menu"](panel)
    entries = [action for _, submenu in menu.groups for action in submenu.actions]
    assert sorted(action.page for action in entries) == sorted(
        set(range(panel.PAGE_AURORA)) - {panel.PAGE_CHAT, panel.PAGE_SETTINGS})
    assert [action.page for action in entries if action.checked] == [11]
    for action in entries:
        assert action.text == tr(panel._PAGE_I18N_KEYS[action.page], "en")
        action.triggered.callback(True)
    assert selected == [action.page for action in entries]

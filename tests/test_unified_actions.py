"""v0.34.0: единые фасады `files` / `system` / `clipboard`.

Оптимизация количества: действия, объединенные по областям, должны
выполнять все под-действия как раньше.
"""
import sys
import types

if "requests" not in sys.modules:
    req = types.ModuleType("requests")

    class _Exc(Exception):
        pass

    req.exceptions = types.ModuleType("requests.exceptions")
    req.exceptions.RequestException = _Exc
    req.exceptions.ConnectionError = _Exc
    req.exceptions.Timeout = _Exc
    req.get = lambda *a, **k: None
    req.post = lambda *a, **k: None
    req.request = lambda *a, **k: None
    sys.modules["requests"] = req

from noah.actions import REGISTRY  # noqa: E402


def _execute(name, args):
    return REGISTRY[name].func(**args)


def test_unified_registration_and_risk():
    for n in ("files", "system", "clipboard"):
        assert n in REGISTRY
    # read-поддействия safe, write — confirm
    assert REGISTRY["files"].risk_for({"action": "list"}) == "safe"
    assert REGISTRY["files"].risk_for({"action": "mkdir"}) == "confirm"
    assert REGISTRY["files"].risk_for({"action": "delete"}) == "confirm"
    assert REGISTRY["system"].risk_for({"action": "status"}) == "safe"
    assert REGISTRY["clipboard"].risk_for({"action": "history"}) == "safe"
    assert REGISTRY["clipboard"].risk_for({"action": "write"}) == "confirm"


def test_unified_files_read_actions(tmp_path, monkeypatch):
    from noah.paths import set_data_dir_override
    set_data_dir_override(str(tmp_path))
    d = tmp_path / "docs"
    d.mkdir()
    (d / "note.txt").write_text("текст заметки", encoding="utf-8")
    # list
    out = _execute("files", {"action": "list", "path": str(d)})
    assert "note.txt" in out
    # find
    out = _execute("files", {"action": "find", "folder": str(d), "pattern": "*.txt"})
    assert "note.txt" in out
    # read
    out = _execute("files", {"action": "read", "path": str(d / "note.txt")})
    assert "текст заметки" in out
    # info
    out = _execute("files", {"action": "info", "path": str(d / "note.txt")})
    assert "файл" in out
    # index (без индекса — честный пропуск)
    out = _execute("files", {"action": "index", "text": "note"})
    assert "индекс" in out


def test_unified_file_read_returns_full_content_by_default_with_optional_limit(tmp_path):
    content = "long file content " * 3_000
    path = tmp_path / "large.txt"
    path.write_text(content, encoding="utf-8")

    full_result = _execute("files", {"action": "read", "path": str(path)})
    limited_result = _execute("files", {
        "action": "read",
        "path": str(path),
        "max_chars": 9_000,
    })

    assert full_result == content
    assert len(full_result) > 40_000
    assert limited_result.startswith(content[:9_000])
    assert "файл обрезан" in limited_result
    assert str(len(content)) in limited_result


def test_unified_files_write_actions(tmp_path, monkeypatch):
    from noah.paths import set_data_dir_override
    set_data_dir_override(str(tmp_path))
    # mkdir
    out = _execute("files", {"action": "mkdir", "path": str(tmp_path / "new")})
    assert "создана" in out
    # write
    out = _execute("files", {"action": "write", "path": str(tmp_path / "a.txt"),
                              "content": "hello"})
    assert "Записан" in out
    # append
    out = _execute("files", {"action": "write", "path": str(tmp_path / "a.txt"),
                              "content": " world", "append": True})
    assert "Дописано" in out
    # rename
    out = _execute("files", {"action": "rename", "path": str(tmp_path / "a.txt"),
                              "new_name": "b.txt"})
    assert "Переименовано" in out
    # move
    out = _execute("files", {"action": "move", "path": str(tmp_path / "b.txt"),
                              "folder": str(tmp_path / "new")})
    assert "Перемещено" in out
    # copy
    out = _execute("files", {"action": "copy", "path": str(tmp_path / "new" / "b.txt"),
                              "folder": str(tmp_path)})
    assert "Скопировано" in out


def test_unified_files_unknown_action():
    out = _execute("files", {"action": "nope"})
    assert "неизвестное под-действие" in out


def test_unified_system_actions():
    out = _execute("system", {"action": "time"})
    assert "Сейчас" in out
    out = _execute("system", {"action": "disk"})
    assert "Место на дисках" in out
    out = _execute("system", {"action": "status"})
    assert "ОС:" in out
    out = _execute("system", {"action": "nope"})
    assert "неизвестное под-действие" in out


def test_unified_clipboard_actions(tmp_path, monkeypatch):
    from noah.paths import set_data_dir_override
    set_data_dir_override(str(tmp_path))
    out = _execute("clipboard", {"action": "history"})
    assert "История буфера" in out or "Недавние копирования" in out
    out = _execute("clipboard", {"action": "nope"})
    assert "неизвестное под-действие" in out
    # write без PySide6 — честный пропуск/ошибка платформы, не падение
    out = _execute("clipboard", {"action": "write", "text": "x"})
    assert isinstance(out, str)


def test_lazy_requests_proxy_does_not_import_at_module_level():
    """v0.34.0 (пункт 3/4): requests не импортируется при старте.

    Модули держат proxy; сам requests в sys.modules не появляется до
    первого фактического внешнего запроса.
    """
    import importlib
    import sys

    # удалим requests и перезагрузим модуль web — импорт не должен его
    # вернуть в sys.modules
    saved = sys.modules.pop("requests", None)
    try:
        import noah.actions.web as webmod
        importlib.reload(webmod)
        assert "requests" not in sys.modules, \
            "requests импортируется на уровне модуля (старый путь)"
        # proxy существует и работает: доступ к атрибуту грузит requests
        assert webmod.requests is not None
        _ = webmod.requests.get
        assert "requests" in sys.modules, "proxy не грузит requests"
    finally:
        sys.modules.pop("requests", None)
        if saved is not None:
            sys.modules["requests"] = saved


def test_ui_icons_svg_valid():
    """v0.34.2 (пункт 5): все иконки UI — корректные SVG."""
    import xml.etree.ElementTree as ET
    from noah.ui.icons import svg, icon_names, has_icon
    names = icon_names()
    assert len(names) >= 35
    for n in names:
        ET.fromstring(svg(n))
    # цвет через currentColor
    assert "currentColor" in svg("brain")
    assert has_icon("brain") and not has_icon("nonexistent-xyz")


def test_panel_uses_svg_icons():
    """v0.34.2: панель использует имена SVG-иконок (без эмодзи-иколок)."""
    from tests.panel_source import panel_implementation_source
    src = panel_implementation_source()
    assert "from noah.ui import icons as _icons" in src
    assert "(12, \"brain\", \"Разум\")" in src
    assert "_qicon(" in src
    # эмодзи-иконки навигации удалены
    for emoji in ("🗂", "📁", "⚡", "💬", "🧠", "🔔", "📷", "🌐"):
        assert f'"{emoji}"' not in src.replace('"📄', '"'), f"осталось эмодзи-иконка {emoji}"


def test_files_system_path_guard():
    """v0.34.3 (пункт 6): запись/удаление в системные пути запрещено."""
    from noah.actions.files import _is_forbidden_write, write_text_file, delete_to_trash
    from pathlib import Path
    # системные пути
    for p in ("/etc", "/etc/passwd", "/boot", "/usr/bin",
              "c:/windows/system32", "C:\\Windows\\System32",
              "c:/program files", "/var/run"):
        assert _is_forbidden_write(Path(p)), f"не заблокирован: {p}"
    # обычные пути — разрешены
    for p in ("/home/user/file.txt", "C:/Users/x/file.txt",
              "/tmp/f.txt", "c:/temp/f.txt"):
        assert not _is_forbidden_write(Path(p)), f"ложная блокировка: {p}"
    # действия честно отказывают
    out = write_text_file("/etc/noah_attack.txt", "x")
    assert "Запрет" in out
    out = delete_to_trash("/etc/noah_attack.txt")
    assert "Запрет" in out


def test_remote_token_uses_compare_digest():
    """v0.34.4 (пункт 6): сравнение токенов — hmac.compare_digest."""
    src = open("noah/remote/__init__.py", encoding="utf-8").read()
    assert "hmac.compare_digest" in src
    hub = open("noah/hub.py", encoding="utf-8").read()
    assert "_hmac.compare_digest" in hub

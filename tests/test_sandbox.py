"""Тесты песочницы («клетка», требование №6).

Проверяем:
- действия зарегистрированы с правильными уровнями риска;
- запуск команды в песочнице (тайм-аут, захват вывода);
- пустая команда — честный пропуск;
- несуществующая команда — честный отчёт, не ошибка;
- журнал запусков ведётся.
"""
import os
import sys
import types

if "requests" not in sys.modules:
    req = types.ModuleType("requests")

    class _Exc(Exception):
        pass

    req.exceptions = types.ModuleType("requests.exceptions")
    req.exceptions.RequestException = _Exc
    sys.modules["requests"] = req

import noah.actions as A  # noqa: E402
from noah.actions import execute  # noqa: E402


def test_sandbox_actions_registered():
    for n in ("sandbox_status", "sandbox_run", "sandbox_python", "sandbox_list"):
        assert n in A.REGISTRY, f"не зарегистрировано {n}"
    assert A.REGISTRY["sandbox_status"].risk_for({}) == "safe"
    assert A.REGISTRY["sandbox_run"].risk_for({}) == "confirm"
    assert A.REGISTRY["sandbox_python"].risk_for({}) == "confirm"
    assert A.REGISTRY["sandbox_list"].risk_for({}) == "safe"


def test_sandbox_python_confirmation_explains_scope_and_network():
    details = "\\n".join(A.REGISTRY["sandbox_python"].details({
        "code": "print(2 + 2)", "timeout": 999, "allow_network": True,
    }))
    assert "изолированной песочнице" in details
    assert "300 с" in details
    assert "сети: разрешён по whitelist" in details
    assert "print(2 + 2)" in details


def test_sandbox_python_runs_code(tmp_path):
    from noah.paths import set_data_dir_override
    set_data_dir_override(str(tmp_path))
    out = execute("sandbox_python", {"code": "print(2+2)", "timeout": 10})
    assert "OK" in out
    assert "4" in out


def test_sandbox_python_captures_error(tmp_path):
    from noah.paths import set_data_dir_override
    set_data_dir_override(str(tmp_path))
    out = execute("sandbox_python", {"code": "raise ValueError('бычок')"})
    assert "код 1" in out
    assert "бычок" in out


def test_sandbox_python_empty_code(tmp_path):
    from noah.paths import set_data_dir_override
    set_data_dir_override(str(tmp_path))
    out = execute("sandbox_python", {"code": "  "})
    assert "пустой код" in out


def test_sandbox_python_timeout(tmp_path):
    from noah.paths import set_data_dir_override
    set_data_dir_override(str(tmp_path))
    out = execute("sandbox_python", {"code": "import time; time.sleep(30)",
                                     "timeout": 1})
    assert "прервано" in out


def test_sandbox_run_captures_output(tmp_path):
    from noah.paths import set_data_dir_override
    set_data_dir_override(str(tmp_path))
    out = execute("sandbox_run", {"command": [sys.executable, "-c", "print(6*7)"],
                                 "timeout": 10})
    assert "OK" in out
    assert "42" in out


def test_sandbox_run_empty_command(tmp_path):
    from noah.paths import set_data_dir_override
    set_data_dir_override(str(tmp_path))
    out = execute("sandbox_run", {"command": []})
    assert "пустая команда" in out


def test_sandbox_run_missing_command(tmp_path):
    from noah.paths import set_data_dir_override
    set_data_dir_override(str(tmp_path))
    out = execute("sandbox_run", {"command": ["__definitely_not_a_cmd__"]})
    assert "не найдена" in out


def test_sandbox_files_actions(tmp_path, monkeypatch):
    from noah.paths import set_data_dir_override
    set_data_dir_override(str(tmp_path))
    out = execute("sandbox_files", {"action": "list"})
    assert "файлов в клетке пока нет" in out
    # запись
    out = execute("sandbox_files", {"action": "write", "filename": "test.txt",
                                    "content": "привет пескочинке"})
    assert "записан" in out
    out = execute("sandbox_files", {"action": "list"})
    assert "test.txt" in out
    # недопустимое имя (path traversal)
    out = execute("sandbox_files", {"action": "write", "filename": "../evil.txt",
                                    "content": "x"})
    assert "недопустимо" in out
    # очистка
    out = execute("sandbox_files", {"action": "clean"})
    assert "очищено" in out
    out = execute("sandbox_files", {"action": "list"})
    assert "файлов в клетке пока нет" in out


def test_sandbox_files_risk_levels():
    from noah.actions import REGISTRY
    act = REGISTRY["sandbox_files"]
    assert act.risk_for({"action": "list"}) == "safe"
    assert act.risk_for({"action": "write"}) == "confirm"
    assert act.risk_for({"action": "clean"}) == "confirm"


def test_sandbox_journal(tmp_path):
    from noah.paths import set_data_dir_override
    set_data_dir_override(str(tmp_path))
    execute("sandbox_run", {"command": [sys.executable, "-c", "print(1)"]})
    listing = execute("sandbox_list", {})
    assert "запусков" in listing
    # журнал есть
    assert os.path.isfile(os.path.join(str(tmp_path), "sandbox", "runs.jsonl"))

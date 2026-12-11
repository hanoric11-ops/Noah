"""Guardrails for the first modular-monolith boundaries."""
from __future__ import annotations

import ast
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _imports(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    out: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module:
            out.add(node.module)
        elif isinstance(node, ast.Import):
            out.update(alias.name for alias in node.names)
    return out


def test_action_implementations_use_registry_contract_not_package_facade():
    offenders: list[str] = []
    for path in (ROOT / "noah").rglob("*.py"):
        if path.name in {"__init__.py", "registry.py", "builtins.py"}:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not isinstance(node, ast.ImportFrom) or node.module != "noah.actions":
                continue
            if any(alias.name in {"Action", "register"} for alias in node.names):
                offenders.append(path.relative_to(ROOT).as_posix())
                break
    assert not offenders, f"Action implementations should import noah.actions.registry: {offenders}"


def test_actions_facade_preserves_public_registry_api():
    import noah.actions as actions
    from noah.actions import registry

    assert actions.Action is registry.Action
    assert actions.REGISTRY is registry.REGISTRY
    assert actions.register is registry.register
    assert "archmap_generate" in actions.REGISTRY
    assert actions.get_tools_schema()


def test_builtin_plugins_load_lazily_but_legacy_registry_access_still_works():
    code = r'''import sys
import noah.actions
assert "noah.actions.builtins" not in sys.modules
assert "noah.actions.studio" not in sys.modules
from noah.actions import REGISTRY
assert "archmap_generate" in REGISTRY
assert "noah.actions.builtins" in sys.modules
'''
    env = dict(os.environ)
    env["PYTHONPATH"] = str(ROOT) + os.pathsep + env.get("PYTHONPATH", "")
    result = subprocess.run(
        [sys.executable, "-c", code],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0, result.stdout + result.stderr


def test_feature_bus_handlers_do_not_depend_on_core_or_ui_modules():
    handlers = ROOT / "noah" / "core_handlers"
    for path in handlers.glob("*.py"):
        if path.name == "__init__.py":
            continue
        imports = _imports(path)
        assert "noah.core" not in imports, path.name
        assert not any(name == "noah.ui" or name.startswith("noah.ui.") for name in imports), path.name

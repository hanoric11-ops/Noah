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


def test_core_bus_adapter_has_no_back_edge_to_core_or_ui():
    imports = _imports(ROOT / "noah" / "core_bus.py")
    assert "noah.core" not in imports
    assert not any(name == "noah.ui" or name.startswith("noah.ui.") for name in imports)


def test_chat_turn_orchestrator_has_no_back_edge_to_core_or_ui():
    imports = _imports(ROOT / "noah" / "core_chat.py")
    assert "noah.core" not in imports
    assert not any(name == "noah.ui" or name.startswith("noah.ui.") for name in imports)


def test_chat_runtime_has_no_back_edge_to_core_or_ui():
    imports = _imports(ROOT / "noah" / "core_chat_runtime.py")
    assert "noah.core" not in imports
    assert not any(name == "noah.ui" or name.startswith("noah.ui.") for name in imports)


def test_chat_pipeline_stages_have_no_back_edge_to_core_or_ui():
    for name in (
        "core_chat_prepare.py",
        "core_chat_tools.py",
        "core_chat_routing.py",
        "core_chat_context.py",
        "core_chat_cache.py",
    ):
        imports = _imports(ROOT / "noah" / name)
        assert "noah.core" not in imports, name
        assert not any(
            module == "noah.ui" or module.startswith("noah.ui.")
            for module in imports
        ), name


def test_non_chat_message_runtime_has_no_back_edge_to_core_or_ui():
    imports = _imports(ROOT / "noah" / "core_message_runtime.py")
    assert "noah.core" not in imports
    assert not any(name == "noah.ui" or name.startswith("noah.ui.") for name in imports)


def test_home_action_domains_have_no_back_edge_to_core_or_ui():
    for name in (
        "core_home_runtime.py",
        "core_home_media.py",
        "core_home_shelf.py",
        "core_home_island.py",
    ):
        imports = _imports(ROOT / "noah" / name)
        assert "noah.core" not in imports, name
        assert not any(
            module == "noah.ui" or module.startswith("noah.ui.")
            for module in imports
        ), name


def test_personal_and_profile_runtimes_have_no_back_edge_to_core_or_ui():
    for name in ("core_personal_runtime.py", "core_profile_runtime.py"):
        imports = _imports(ROOT / "noah" / name)
        assert "noah.core" not in imports, name
        assert not any(
            module == "noah.ui" or module.startswith("noah.ui.")
            for module in imports
        ), name


def test_background_and_usage_runtimes_have_no_back_edge_to_core_or_ui():
    for name in ("core_background_runtime.py", "core_usage_runtime.py"):
        imports = _imports(ROOT / "noah" / name)
        assert "noah.core" not in imports, name
        assert not any(
            module == "noah.ui" or module.startswith("noah.ui.")
            for module in imports
        ), name


def test_status_runtime_module_has_no_back_edge_to_core_or_ui():
    imports = _imports(ROOT / "noah" / "core_status_runtime.py")
    assert "noah.core" not in imports
    assert not any(
        module == "noah.ui" or module.startswith("noah.ui.")
        for module in imports
    )


def test_runtime_config_module_has_no_back_edge_to_core_or_ui():
    imports = _imports(ROOT / "noah" / "core_config_runtime.py")
    assert "noah.core" not in imports
    assert not any(
        module == "noah.ui" or module.startswith("noah.ui.")
        for module in imports
    )


def test_voice_runtime_module_has_no_back_edge_to_core_or_ui():
    imports = _imports(ROOT / "noah" / "core_voice_runtime.py")
    assert "noah.core" not in imports
    assert not any(
        module == "noah.ui" or module.startswith("noah.ui.")
        for module in imports
    )


def test_voice_service_facade_keeps_core_monkeypatch_points(monkeypatch):
    from noah import core

    matcher_calls = []
    log_calls = []
    monkeypatch.setattr(
        core,
        "_is_stop_command",
        lambda text, **kwargs: matcher_calls.append((text, kwargs)) or True,
    )
    monkeypatch.setattr(
        core,
        "journal_log",
        lambda *args, **kwargs: log_calls.append((args, kwargs)),
    )

    service = core.VoiceService({"voice": {}}, lambda _message: None)
    service._on_barge_in = lambda _text="": None
    service.open_followup = lambda: None
    service._on_command("проверка")
    service._fail_wake("fake wake failure")

    assert matcher_calls == [("проверка", {"wake_word": "ной"})]
    assert log_calls and log_calls[0][0][:2] == ("ядро", "voice_wake_error")


def test_core_reexports_shared_bus_protocol_contracts():
    from noah import core, core_bus

    assert core._KNOWN_TYPES is core_bus._KNOWN_TYPES
    assert core._is_stop_command is core_bus._is_stop_command
    assert core._chat_model_label is core_bus._chat_model_label
    assert core._core_info_payload is core_bus._core_info_payload


def test_native_core_domains_depend_only_on_shared_registry():
    package = ROOT / "noah" / "_native_core"
    domains = ("audio.py", "index.py", "game.py")
    for name in domains:
        tree = ast.parse((package / name).read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                assert not any(
                    alias.name.startswith("noah._native_core.")
                    for alias in node.names
                ), (name, node.lineno)
            elif isinstance(node, ast.ImportFrom):
                if node.level:
                    assert node.level == 1 and node.module == "registry", (name, node.lineno)
                elif node.module:
                    assert not node.module.startswith("noah._native_core."), (name, node.lineno)

    registry_imports = _imports(package / "registry.py")
    assert not any(
        name.startswith("noah._native_core.") for name in registry_imports
    )

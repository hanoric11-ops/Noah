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
        "core_chat_preflight.py",
        "core_chat_prompt.py",
        "core_chat_tools.py",
        "core_chat_routing.py",
        "core_chat_context.py",
        "core_chat_cache.py",
        "core_chat_stream.py",
        "core_chat_language.py",
        "core_chat_errors.py",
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


def test_extracted_core_runtimes_have_no_back_edge_to_core_or_ui():
    for name in (
        "core_service_runtime.py",
        "core_reminder_runtime.py",
        "core_confirmation_runtime.py",
        "core_file_runtime.py",
        "core_init_runtime.py",
        "core_integrations_runtime.py",
        "core_infrastructure_runtime.py",
        "core_capability_init_runtime.py",
        "core_lifecycle_runtime.py",
        "core_mind_runtime.py",
        "core_state_init_runtime.py",
        "core_dispatch_runtime.py",
    ):
        imports = _imports(ROOT / "noah" / name)
        assert "noah.core" not in imports, name
        assert not any(
            module == "noah.ui" or module.startswith("noah.ui.")
            for module in imports
        ), name


def test_handle_message_facade_preserves_core_patch_points(monkeypatch):
    from noah import core

    captured = {}
    result = object()
    monkeypatch.setattr(
        core,
        "_handle_message_runtime",
        lambda instance, message, **ports: captured.update(
            instance=instance,
            message=message,
            ports=ports,
        ) or result,
    )
    patched = {
        "process_chat_turn": object(),
        "process_non_chat_message": object(),
        "app_data_dir": object(),
        "journal_log": object(),
        "Path": object(),
        "datetime": object(),
        "ClipStore": object(),
        "whats_on_screen": object(),
    }
    for name, value in patched.items():
        monkeypatch.setattr(core, name, value)

    fake_core = object()
    message = {"type": "chat", "content": "hello"}
    assert core.NoahCore.handle_message(fake_core, message) is result
    assert captured == {
        "instance": fake_core,
        "message": message,
        "ports": {
            "process_chat_turn": patched["process_chat_turn"],
            "process_non_chat_message": patched["process_non_chat_message"],
            "app_data_dir": patched["app_data_dir"],
            "journal_log": patched["journal_log"],
            "path_class": patched["Path"],
            "datetime_module": patched["datetime"],
            "clip_store_class": patched["ClipStore"],
            "screen_reader": patched["whats_on_screen"],
        },
    }


def test_core_storage_init_facade_preserves_core_patch_points(monkeypatch):
    from noah import core

    captured = {}
    result = object()
    monkeypatch.setattr(
        core,
        "_initialize_core_storage_runtime",
        lambda instance, **ports: captured.update(
            instance=instance,
            ports=ports,
        ) or result,
    )
    patched = {
        "load_config": object(),
        "app_data_dir": object(),
        "os": object(),
        "Path": object(),
        "Memory": object(),
        "PersonalStore": object(),
        "ReminderStore": object(),
        "journal_log": object(),
    }
    for name, value in patched.items():
        monkeypatch.setattr(core, name, value)

    fake_core = object()
    assert core.NoahCore._initialize_storage(fake_core) is result
    assert captured == {
        "instance": fake_core,
        "ports": {
            "load_config_fn": patched["load_config"],
            "app_data_dir": patched["app_data_dir"],
            "os_module": patched["os"],
            "path_class": patched["Path"],
            "memory_factory": patched["Memory"],
            "personal_store_factory": patched["PersonalStore"],
            "reminder_store_factory": patched["ReminderStore"],
            "journal_log_fn": patched["journal_log"],
        },
    }


def test_optional_integration_facade_preserves_core_app_data_dir_patch_point(monkeypatch):
    from noah import core

    captured = {}
    patched_data_dir = object()
    monkeypatch.setattr(
        core,
        "_initialize_integrations_runtime",
        lambda instance, **ports: captured.update(instance=instance, ports=ports),
    )
    monkeypatch.setattr(core, "app_data_dir", patched_data_dir)

    fake_core = object()
    assert core.NoahCore._initialize_optional_integrations(fake_core) is None
    assert captured == {
        "instance": fake_core,
        "ports": {"app_data_dir": patched_data_dir},
    }


def test_capability_init_facades_preserve_core_patch_points(monkeypatch):
    from noah import core

    calls = []
    monkeypatch.setattr(
        core,
        "_initialize_skills_runtime",
        lambda instance, **ports: calls.append(("skills", instance, ports)),
    )
    monkeypatch.setattr(
        core,
        "_initialize_action_registry_runtime",
        lambda instance, **ports: calls.append(("actions", instance, ports)),
    )
    patched = {
        "SkillRegistry": object(),
        "journal_log": object(),
    }
    for name, value in patched.items():
        monkeypatch.setattr(core, name, value)

    fake_core = object()
    core.NoahCore._initialize_skills(fake_core)
    core.NoahCore._initialize_action_registry(fake_core)

    assert calls == [
        (
            "skills",
            fake_core,
            {
                "skill_registry_factory": patched["SkillRegistry"],
                "journal_log_fn": patched["journal_log"],
            },
        ),
        (
            "actions",
            fake_core,
            {"journal_log_fn": patched["journal_log"]},
        ),
    ]


def test_capability_runtime_facades_preserve_core_patch_points(monkeypatch):
    from noah import core

    calls = []
    registry_factory = object()
    action_entries = [object()]
    monkeypatch.setattr(core, "SkillRegistry", registry_factory)
    monkeypatch.setattr(
        core,
        "_skills_context_runtime",
        lambda instance, text, **ports: calls.append(
            ("skills_context", instance, text, ports)
        ) or "skill block",
    )
    monkeypatch.setattr(
        core,
        "_actions_registry_runtime",
        lambda: calls.append(("actions_registry",)) or action_entries,
    )

    fake_core = object()
    assert core.NoahCore._skills_context(fake_core, "query") == "skill block"
    assert core.NoahCore._actions_registry(fake_core) is action_entries
    assert calls == [
        (
            "skills_context",
            fake_core,
            "query",
            {"skill_registry_factory": registry_factory},
        ),
        ("actions_registry",),
    ]


def test_remaining_helper_facades_preserve_runtime_patch_points(monkeypatch):
    from noah import core

    calls = []
    quick_result = {"ok": True}
    language_result = "fr"
    parsed_steps = [{"text": "step", "target": "step"}]
    args = {"url": "https://example.test"}
    monkeypatch.setattr(
        core,
        "_quick_run_runtime",
        lambda instance, name, values=None: calls.append(
            ("quick_run", instance, name, values)
        ) or quick_result,
    )
    monkeypatch.setattr(
        core,
        "_active_language_runtime",
        lambda instance: calls.append(("active_language", instance)) or language_result,
    )
    monkeypatch.setattr(
        core,
        "_parse_steps_runtime",
        lambda raw: calls.append(("parse_steps", raw)) or parsed_steps,
    )
    monkeypatch.setattr(
        core,
        "_set_bg_active_runtime",
        lambda instance, active: calls.append(("background_active", instance, active)),
    )

    fake_core = object()
    assert core.NoahCore._quick_run(fake_core, "open_url", args) is quick_result
    assert core.NoahCore._active_language(fake_core) == language_result
    assert core.NoahCore._parse_steps("legacy steps") is parsed_steps
    assert core.NoahCore._set_bg_active(fake_core, True) is None
    assert calls == [
        ("quick_run", fake_core, "open_url", args),
        ("active_language", fake_core),
        ("parse_steps", "legacy steps"),
        ("background_active", fake_core, True),
    ]


def test_runtime_state_facade_preserves_core_threading_patch_point(monkeypatch):
    from noah import core

    captured = {}
    patched_threading = object()
    monkeypatch.setattr(
        core,
        "_initialize_core_state_runtime",
        lambda instance, **ports: captured.update(instance=instance, ports=ports),
    )
    monkeypatch.setattr(core, "threading", patched_threading)

    fake_core = object()
    core.NoahCore._initialize_runtime_state(fake_core)

    assert captured == {
        "instance": fake_core,
        "ports": {"threading_module": patched_threading},
    }


def test_infrastructure_init_facade_preserves_core_patch_points(monkeypatch, tmp_path):
    from noah import core

    captured = {}
    patched_factory = object()
    patched_log = object()
    monkeypatch.setattr(
        core,
        "_initialize_infrastructure_runtime",
        lambda instance, data_dir, **ports: captured.update(
            instance=instance,
            data_dir=data_dir,
            ports=ports,
        ),
    )
    monkeypatch.setattr(core, "FileIndex", patched_factory)
    monkeypatch.setattr(core, "journal_log", patched_log)

    fake_core = object()
    core.NoahCore._initialize_infrastructure_services(fake_core, tmp_path)

    assert captured == {
        "instance": fake_core,
        "data_dir": tmp_path,
        "ports": {
            "file_index_factory": patched_factory,
            "journal_log_fn": patched_log,
        },
    }


def test_isolated_supervisor_facade_preserves_core_os_patch_point(
    monkeypatch, tmp_path,
):
    from noah import core

    captured = {}
    result = object()
    monkeypatch.setattr(
        core,
        "_connect_isolated_supervisor_runtime",
        lambda instance, data_dir, **ports: captured.update(
            instance=instance,
            data_dir=data_dir,
            ports=ports,
        ) or result,
    )
    patched_os = object()
    monkeypatch.setattr(core, "os", patched_os)

    fake_core = object()
    assert core.NoahCore._connect_isolated_supervisor(
        fake_core, tmp_path, spawn_if_missing=False
    ) is result
    assert captured == {
        "instance": fake_core,
        "data_dir": tmp_path,
        "ports": {
            "spawn_if_missing": False,
            "os_module": patched_os,
        },
    }


def test_get_active_profile_facade_preserves_runtime_patch_point(monkeypatch):
    from noah import core

    captured = {}
    monkeypatch.setattr(
        core,
        "_get_active_profile_runtime",
        lambda instance: captured.update(instance=instance) or "profile-x",
    )
    fake_core = object()

    assert core.NoahCore._get_active_profile(fake_core) == "profile-x"
    assert captured == {"instance": fake_core}


def test_mind_database_migration_facade_preserves_runtime_and_logger_patch_points(monkeypatch):
    from noah import core

    captured = {}
    data_dir = object()
    patched_log = object()
    monkeypatch.setattr(core, "journal_log", patched_log)
    monkeypatch.setattr(
        core,
        "_migrate_mind_db_runtime",
        lambda path, **ports: captured.update(data_dir=path, ports=ports),
    )

    assert core._migrate_mind_db(data_dir) is None
    assert captured == {
        "data_dir": data_dir,
        "ports": {"journal_log_fn": patched_log},
    }


def test_mind_init_facades_preserve_core_patch_points(monkeypatch):
    from noah import core

    calls = []
    monkeypatch.setattr(
        core,
        "_initialize_mind_runtime",
        lambda instance, **ports: calls.append(("initialize", instance, ports)),
    )
    monkeypatch.setattr(
        core,
        "_confirm_mind_startup_runtime",
        lambda instance: calls.append(("confirm", instance)),
    )
    patched = {
        "Mind": object(),
        "_migrate_mind_db": object(),
        "app_data_dir": object(),
        "journal_log": object(),
    }
    for name, value in patched.items():
        monkeypatch.setattr(core, name, value)

    fake_core = object()
    core.NoahCore._initialize_mind(fake_core)
    core.NoahCore._confirm_mind_startup(fake_core)

    assert calls == [
        (
            "initialize",
            fake_core,
            {
                "mind_factory": patched["Mind"],
                "migrate_mind_db": patched["_migrate_mind_db"],
                "app_data_dir": patched["app_data_dir"],
                "journal_log_fn": patched["journal_log"],
            },
        ),
        ("confirm", fake_core),
    ]


def test_mind_runtime_facades_preserve_core_patch_points(monkeypatch):
    from noah import core

    calls = []
    patched_log = object()
    monkeypatch.setattr(core, "journal_log", patched_log)
    monkeypatch.setattr(
        core,
        "_preprocess_mind_runtime",
        lambda instance, text, **ports: calls.append(
            ("preprocess", instance, text, ports)
        ) or "quick reply",
    )
    monkeypatch.setattr(
        core,
        "_mind_context_runtime",
        lambda instance, text: calls.append(("context", instance, text)) or "facts",
    )
    monkeypatch.setattr(
        core,
        "_sync_preference_to_mind_runtime",
        lambda instance, category, value: calls.append(
            ("sync", instance, category, value)
        ),
    )
    monkeypatch.setattr(
        core,
        "_handle_mind_tool_runtime",
        lambda instance, action, **kwargs: calls.append(
            ("tool", instance, action, kwargs)
        ) or {"ok": True},
    )

    fake_core = object()
    assert core.NoahCore._mind_preprocess(fake_core, "hello") == "quick reply"
    assert core.NoahCore._mind_context(fake_core, "question") == "facts"
    assert core.NoahCore._sync_pref_to_mind(fake_core, "habits", "tea") is None
    assert core.NoahCore._handle_mind_tool(
        fake_core, "search", topic="habits"
    ) == {"ok": True}
    assert calls == [
        ("preprocess", fake_core, "hello", {"journal_log_fn": patched_log}),
        ("context", fake_core, "question"),
        ("sync", fake_core, "habits", "tea"),
        ("tool", fake_core, "search", {"topic": "habits"}),
    ]


def test_stop_facade_preserves_core_lifecycle_patch_points(monkeypatch):
    from noah import core

    captured = {}
    monkeypatch.setattr(
        core,
        "_stop_core_runtime",
        lambda instance, **ports: captured.update(instance=instance, ports=ports),
    )
    patched = {
        "journal_log": object(),
        "threading": object(),
        "time": object(),
    }
    for name, value in patched.items():
        monkeypatch.setattr(core, name, value)

    fake_core = object()
    assert core.NoahCore.stop(fake_core) is None
    assert captured == {
        "instance": fake_core,
        "ports": {
            "journal_log_fn": patched["journal_log"],
            "threading_module": patched["threading"],
            "time_module": patched["time"],
        },
    }


def test_serve_forever_facade_preserves_core_patch_points(monkeypatch):
    from noah import core

    captured = {}
    monkeypatch.setattr(
        core,
        "_serve_forever_runtime",
        lambda port, **ports: captured.update(port=port, ports=ports) or 7,
    )
    patched = {
        "NoahCore": object(),
        "VoiceService": object(),
        "load_config": object(),
        "journal_log": object(),
        "app_data_dir": object(),
        "_chat_model_label": object(),
        "_core_info_payload": object(),
        "_dispatch_bus_message": object(),
        "_CORE_BUS_HINT": object(),
        "os": object(),
        "queue": object(),
        "time": object(),
        "threading": object(),
    }
    for name, value in patched.items():
        monkeypatch.setattr(core, name, value)

    assert core.serve_forever(8765) == 7
    assert captured["port"] == 8765
    assert captured["ports"] == {
        "core_factory": patched["NoahCore"],
        "voice_service_factory": patched["VoiceService"],
        "load_config_fn": patched["load_config"],
        "journal_log_fn": patched["journal_log"],
        "app_data_dir": patched["app_data_dir"],
        "chat_model_label": patched["_chat_model_label"],
        "core_info_payload": patched["_core_info_payload"],
        "dispatch_bus_message": patched["_dispatch_bus_message"],
        "core_bus_hint": patched["_CORE_BUS_HINT"],
        "os_module": patched["os"],
        "queue_module": patched["queue"],
        "time_module": patched["time"],
        "threading_module": patched["threading"],
    }


def test_confirmation_facades_preserve_core_patch_points(monkeypatch):
    from noah import core

    calls = []

    def _recorder(name, result=None):
        def _call(*args, **kwargs):
            calls.append((name, args, kwargs))
            return result
        return _call

    monkeypatch.setattr(core, "_handle_early_bus_message_runtime", _recorder("early"))
    monkeypatch.setattr(core, "_resolve_confirm_response_runtime", _recorder("resolve", True))
    monkeypatch.setattr(core, "_list_pending_confirms_runtime", _recorder("list", [{"id": "r1"}]))
    monkeypatch.setattr(core, "_save_action_override_runtime", _recorder("save"))
    monkeypatch.setattr(core, "_request_confirm_via_bus_runtime", _recorder("request", False))
    monkeypatch.setattr(core, "_cancel_chat_runtime", _recorder("cancel"))
    patched_load = object()
    patched_save = object()
    patched_threading = object()
    patched_time = object()
    monkeypatch.setattr(core, "load_config", patched_load)
    monkeypatch.setattr(core, "save_config", patched_save)
    monkeypatch.setattr(core, "threading", patched_threading)
    monkeypatch.setattr(core, "time", patched_time)

    fake_core = object()
    early_message = {"type": "chat.cancel"}
    confirm_message = {"id": "r1", "approved": True}
    core.NoahCore._on_bus_early(fake_core, early_message)
    assert core.NoahCore._resolve_confirm_response(fake_core, confirm_message) is True
    assert core.NoahCore.list_pending_confirms(fake_core) == [{"id": "r1"}]
    core.NoahCore._save_action_override(fake_core, "cleanup_temp", "safe")
    assert core.NoahCore._request_confirm_via_bus(fake_core, "cleanup_temp", {}) is False
    core.NoahCore.cancel_chat(fake_core)

    assert calls == [
        ("early", (fake_core, early_message), {}),
        ("resolve", (fake_core, confirm_message), {}),
        ("list", (fake_core,), {}),
        (
            "save",
            (fake_core, "cleanup_temp", "safe"),
            {"load_config_fn": patched_load, "save_config_fn": patched_save},
        ),
        (
            "request",
            (fake_core, "cleanup_temp", {}),
            {"threading_module": patched_threading, "time_module": patched_time},
        ),
        ("cancel", (fake_core,), {}),
    ]


def test_reopen_stores_facade_preserves_core_store_factories(monkeypatch):
    from noah import core

    captured = {}
    personal_store_factory = object()
    reminder_store_factory = object()
    monkeypatch.setattr(
        core,
        "_reopen_stores_runtime",
        lambda instance, profile, **ports: captured.update(
            instance=instance,
            profile=profile,
            ports=ports,
        ),
    )
    monkeypatch.setattr(core, "PersonalStore", personal_store_factory)
    monkeypatch.setattr(core, "ReminderStore", reminder_store_factory)

    fake_core = object()
    core.NoahCore._reopen_stores(fake_core, "Alice")

    assert captured == {
        "instance": fake_core,
        "profile": "Alice",
        "ports": {
            "personal_store_factory": personal_store_factory,
            "reminder_store_factory": reminder_store_factory,
        },
    }


def test_file_action_facades_preserve_core_patch_points(monkeypatch):
    from noah import core

    calls = []
    patched_factory = object()
    patched_data_dir = object()
    patched_log = object()
    monkeypatch.setattr(
        core,
        "_get_fileindex_runtime",
        lambda instance, **ports: calls.append(("get", instance, ports)) or "index",
    )
    monkeypatch.setattr(
        core,
        "_files_action_runtime",
        lambda instance, action, message, **ports: (
            calls.append(("action", instance, action, message, ports)) or {"ok": True}
        ),
    )
    monkeypatch.setattr(
        core,
        "_open_path_runtime",
        lambda path: calls.append(("open", path)),
    )
    monkeypatch.setattr(core, "FileIndex", patched_factory)
    monkeypatch.setattr(core, "app_data_dir", patched_data_dir)
    monkeypatch.setattr(core, "journal_log", patched_log)

    fake_core = object()
    message = {"query": "report"}
    assert core.NoahCore._get_fileindex(fake_core) == "index"
    assert core.NoahCore._files_action(fake_core, "files.search", message) == {"ok": True}
    core.NoahCore._open_path("/tmp/report.txt")

    assert calls == [
        (
            "get",
            fake_core,
            {"file_index_factory": patched_factory, "app_data_dir": patched_data_dir},
        ),
        (
            "action",
            fake_core,
            "files.search",
            message,
            {"journal_log": patched_log},
        ),
        ("open", "/tmp/report.txt"),
    ]


def test_in_process_service_facades_preserve_core_patch_points(monkeypatch):
    from noah import core

    calls = []
    monkeypatch.setattr(
        core,
        "_start_core_service",
        lambda instance, bind, sock, **ports: calls.append(("start", instance, bind, sock, ports)),
    )
    monkeypatch.setattr(
        core,
        "_run_core_service_loop",
        lambda instance, **ports: calls.append(("loop", instance, ports)),
    )
    patched_log = object()
    patched_hint = object()
    patched_dispatch = object()
    patched_payload = object()
    monkeypatch.setattr(core, "journal_log", patched_log)
    monkeypatch.setattr(core, "_CORE_BUS_HINT", patched_hint)
    monkeypatch.setattr(core, "_dispatch_bus_message", patched_dispatch)
    monkeypatch.setattr(core, "_core_info_payload", patched_payload)

    fake_core = object()
    core.NoahCore.start(fake_core, "0.0.0.0", "/tmp/noah.sock")
    core.NoahCore._serve_loop(fake_core)

    assert calls == [
        (
            "start",
            fake_core,
            "0.0.0.0",
            "/tmp/noah.sock",
            {"journal_log_fn": patched_log, "core_bus_hint": patched_hint},
        ),
        (
            "loop",
            fake_core,
            {
                "journal_log_fn": patched_log,
                "dispatch_bus_message": patched_dispatch,
                "core_info_payload": patched_payload,
            },
        ),
    ]


def test_serve_forever_reports_missing_hub_via_compatibility_hooks(monkeypatch, capsys):
    import socket
    from noah import core

    class _ClosedSocket:
        def __enter__(self):
            return self

        def __exit__(self, *_exc):
            return False

        def settimeout(self, _timeout):
            pass

        def connect_ex(self, address):
            attempts.append(address)
            return 1

    class _NoDelay:
        @staticmethod
        def sleep(_seconds):
            pass

    attempts = []
    log_calls = []
    monkeypatch.setattr(socket, "socket", lambda *_args, **_kwargs: _ClosedSocket())
    monkeypatch.setattr(core, "load_config", lambda: {"hub_port": 4321})
    monkeypatch.setattr(core, "journal_log", lambda *args, **kwargs: log_calls.append((args, kwargs)))
    monkeypatch.setattr(core, "time", _NoDelay)

    assert core.serve_forever(0) == 2
    assert attempts == [("127.0.0.1", 4321)] * 24
    assert log_calls == [(
        ("ядро", "serve_no_bus"),
        {"detail": "шина ws://127.0.0.1:4321 не поднялась", "level": "e"},
    )]
    assert "шина на порту 4321 не поднялась" in capsys.readouterr().out.lower()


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
    domains = ("audio.py", "index.py", "game.py", "text.py")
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

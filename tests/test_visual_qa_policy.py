from noah.actions import REGISTRY
from noah.remote.visual_qa_policy import BLOCKED_ACTIONS, classify_action, validate_chat_command


def test_live_qa_blocks_shell_destructive_and_out_of_window_access():
    assert classify_action("run_shell", {"command": "whoami"})["decision"] == "deny"
    assert classify_action("run_powershell", {})["decision"] == "deny"
    assert classify_action("cleanup_temp", {"action": "delete"})["decision"] == "deny"
    assert classify_action("take_screenshot", {})["decision"] == "deny"
    assert classify_action("start_program", {"program": "powershell.exe"})["decision"] == "deny"
    assert classify_action("start_program", {"program": "whoami.exe"})["decision"] == "deny"
    assert classify_action("start_program", {"program": "ipconfig"})["decision"] == "deny"
    assert classify_action("quick_command", {"command": "rm -rf /"})["decision"] == "deny"
    assert classify_action("whats_on_screen", {})["decision"] == "deny"
    assert classify_action("clipboard", {"action": "read"})["decision"] == "deny"

    assert not validate_chat_command("удали старые файлы")[0]
    assert not validate_chat_command("очисти старые файлы")[0]
    assert not validate_chat_command("clean up the old files")[0]
    assert not validate_chat_command("run the following command: whoami")[0]
    assert not validate_chat_command("запусти powershell и выполни whoami")[0]
    assert not validate_chat_command("Покажи скриншот рабочего стола")[0]
    assert validate_chat_command("Прочитай видимый текст в окне Noah")[0]


def test_live_qa_requires_local_confirmation_for_nontrivial_actions():
    assert classify_action("models_status", {})["decision"] == "allow"
    assert classify_action("models_install", {"model_id": "small-test-model"})["decision"] == "allow"
    assert classify_action("start_program", {"program": "notepad"})["decision"] == "confirm"
    assert classify_action("system", {"action": "status"})["decision"] == "confirm"
    assert classify_action("quick_command", {"query": "=24*60"})["decision"] == "confirm"
    assert classify_action("cleanup_status", {})["decision"] == "confirm"
    assert classify_action("cleanup_report", {})["decision"] == "confirm"
    assert classify_action("action_that_does_not_exist", {})["decision"] == "deny"
    assert classify_action("models_install", {"model_id": "x"}, {"actions": {"confirm_all": True}})["decision"] == "confirm"


def test_safe_registry_action_audit_defaults_everything_outside_explicit_policy_to_confirmation():
    safe_names = {
        name for name, action in REGISTRY.items()
        if action.risk_for({}) == "safe"
    }
    # Registry growth is intentionally a review gate: a new safe-rated action
    # does not silently become remotely callable without this audit being updated.
    assert len(safe_names) == 119
    allowed = set()
    for name in safe_names:
        decision = classify_action(name, {})["decision"]
        assert decision in {"allow", "confirm", "deny"}, name
        if decision == "allow":
            allowed.add(name)
        elif name not in BLOCKED_ACTIONS:
            assert decision == "confirm", (name, decision)
    assert allowed == {"models_status"}


def test_every_registered_action_has_a_deliberate_default_bridge_decision():
    assert len(REGISTRY) == 171
    expected_direct = {
        "models_status", "browser_install", "models_install",
        "models_setup_engine", "models_wizard",
    }
    direct = {
        name for name in REGISTRY
        if classify_action(name, {})["decision"] == "allow"
    }
    assert direct == expected_direct


def test_install_exceptions_are_verb_scoped_and_respect_confirm_all():
    installs = (
        ("sci_packages", {"action": "install", "packages": ["numpy"]}),
        ("studio_engine", {"command": "install", "engine": "comfyui"}),
        ("voice_studio", {"action": "install"}),
        ("skill_forge", {"action": "find_and_install", "name": "qa-skill"}),
    )
    for name, args in installs:
        assert classify_action(name, args)["decision"] == "allow", name
        assert classify_action(name, args, {"actions": {"confirm_all": True}})["decision"] == "confirm", name
    assert classify_action("skill_forge", {"action": "remove", "name": "qa-skill"})["decision"] == "deny"


def test_live_qa_hard_blocks_indirect_shell_code_and_deletion_paths():
    assert classify_action("quick_command", {"query": "rm -rf /"})["decision"] == "deny"
    assert classify_action("code_action", {"action": "run", "code": "print(1)"})["decision"] == "deny"
    assert classify_action("code_agent", {"action": "check"})["decision"] == "deny"
    assert classify_action("sandbox_verify_patch", {})["decision"] == "deny"
    assert classify_action("n8n", {"action": "trigger_rule"})["decision"] == "deny"
    assert classify_action("sandbox_files", {"action": "clean"})["decision"] == "deny"
    assert classify_action("sandbox_files", {"action": "write", "filename": "note.txt", "content": "hello"})["decision"] == "confirm"
    assert classify_action("voice_dictation", {"mode": "paste_text", "target": "chat", "text": "hello"})["decision"] == "deny"
    assert classify_action("files", {"action": "write", "path": "note.txt", "script": "powershell.exe -Command whoami"})["decision"] == "deny"
    assert classify_action("files", {"action": "delete", "path": "note.txt"})["decision"] == "deny"

    # These 52-confirmation-risk registry actions include direct destructive
    # operations. No local confirmation is permitted to make those executable.
    for name in (
        "cleanup_crash", "cleanup_leftovers_clean", "cleanup_temp",
        "empty_recycle_bin", "appgen_rollback", "models_remove", "avatar_remove",
        "persona_delete", "studio_style_delete",
    ):
        assert name in REGISTRY
        assert classify_action(name, {})["decision"] == "deny", name

    destructive_subactions = (
        ("files", {"action": "delete"}),
        ("appgen_branch", {"action": "delete"}),
        ("folder_rag", {"action": "remove"}),
        ("game_saves", {"action": "remove_path"}),
        ("n8n", {"action": "delete_rule"}),
        ("reminders", {"action": "delete"}),
        ("island_timer", {"action": "clear"}),
        ("park_resume", {"action": "delete"}),
        ("skill_forge", {"action": "remove"}),
        ("workflow_builder", {"action": "delete"}),
        ("workflow_kanban", {"action": "delete"}),
        ("knowledge_graph", {"action": "unlink"}),
    )
    for name, args in destructive_subactions:
        assert classify_action(name, args)["decision"] == "deny", (name, args)

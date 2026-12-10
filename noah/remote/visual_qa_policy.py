"""Fail-closed action policy for the temporary Windows visual-QA bridge.

The bridge is narrower than Noah's normal local UI: arbitrary shell/OS command
execution and destructive operations are denied. Only an explicit, small set of
read-only actions and owner-authorized installations may run without confirmation;
every other action requires confirmation shown on the Windows machine itself.
"""
from __future__ import annotations

import re
from typing import Any


BLOCKED_ACTIONS = frozenset({
    "run_shell",
    "run_powershell",
    "sandbox_run",
    "sandbox_python",
    "cli_hands",
    "mcp_bridge",
    "gui_agent",
    "ouroboros",
    # These read from or alter parts of the PC outside the Noah window. The
    # bridge is allowed to publish only the Noah HWND, never the whole desktop.
    "take_screenshot",
    "whats_on_screen",
    "screen_events",
    "translate_screen",
    "game_coach",
    "clipboard",
    "vault_secrets",
    # Dictation can listen to the microphone or paste into whichever window has
    # focus; the bridge is deliberately limited to Noah's authenticated chat.
    "voice_dictation",
    # These registry entries explicitly delete user or application data; local
    # confirmation cannot override the user's no-deletion constraint.
    "cleanup_crash",
    "cleanup_temp",
    "empty_recycle_bin",
    "appgen_rollback",
    "models_remove",
    "avatar_remove",
    "persona_delete",
    "studio_style_delete",
    # The self-update verifier executes subprocesses and recursively removes
    # its temporary worktree, so even a nominally safe invocation is out of scope.
    "sandbox_verify_patch",
})

_DESTRUCTIVE_WORDS = frozenset({
    "delete", "remove", "uninstall", "erase", "wipe", "forget",
    "clear", "clean", "cleanup", "truncate", "drop", "purge", "shred",
    "destroy", "format", "unlink",
})
_SHELL_ACTION_WORDS = frozenset({
    "shell", "powershell", "powershell.exe", "pwsh", "cmd", "cmd.exe",
    "terminal", "commandline", "command_line", "os_command", "python_exec",
    "execute_command", "run_command", "shell_exec",
})
_CONTROL_ARG_KEYS = frozenset({
    "action", "operation", "op", "command", "mode", "task", "method",
})
_SHELL_TEXT_RE = re.compile(
    r"(?i)(?<![\w])(?:powershell(?:\.exe)?|pwsh(?:\.exe)?|cmd(?:\.exe)?|bash|zsh|sh|"
    r"wsl(?:\.exe)?|terminal|rundll32(?:\.exe)?|regsvr32(?:\.exe)?|mshta(?:\.exe)?|"
    r"cscript(?:\.exe)?|wscript(?:\.exe)?|diskpart|shutdown(?:\.exe)?|taskkill(?:\.exe)?|"
    r"schtasks(?:\.exe)?|hostname(?:\.exe)?|whoami(?:\.exe)?|ipconfig(?:\.exe)?|netstat(?:\.exe)?|"
    r"systeminfo(?:\.exe)?|tasklist(?:\.exe)?|reg(?:\.exe)?|regedit(?:\.exe)?|sc(?:\.exe)?|net(?:\.exe)?|"
    r"wmic(?:\.exe)?|wevtutil(?:\.exe)?|eventcreate(?:\.exe)?|bcdedit(?:\.exe)?|fsutil(?:\.exe)?|"
    r"icacls(?:\.exe)?|takeown(?:\.exe)?|robocopy(?:\.exe)?|xcopy(?:\.exe)?|copy(?:\.exe)?|"
    r"move(?:\.exe)?|attrib(?:\.exe)?|where(?:\.exe)?|findstr(?:\.exe)?|powercfg(?:\.exe)?|"
    r"chkdsk(?:\.exe)?|sfc(?:\.exe)?|dism(?:\.exe)?|msiexec(?:\.exe)?|netsh(?:\.exe)?|"
    r"runas(?:\.exe)?|logoff(?:\.exe)?|gpupdate(?:\.exe)?|gpresult(?:\.exe)?|route(?:\.exe)?|"
    r"arp(?:\.exe)?|ping(?:\.exe)?|tracert(?:\.exe)?|nslookup(?:\.exe)?|curl(?:\.exe)?|wget(?:\.exe)?|"
    r"systemctl|service|pkill|kill|ps|top|grep|find|cat|ls|cp|mv|df|du|chmod|chown|mount|umount|sed|awk|git|"
    r"rm|rmdir|del(?:\.exe)?|format(?:\.com)?|reboot|pip(?:3)?|npm|npx|"
    r"winget|choco|scoop|apt(?:-get)?|sudo)(?![\w])|"
    r"\bpythonw?(?:\.exe)?\s+-[cm]\b|\bnode(?:\.exe)?\s+-e\b|"
    r"\b(?:rm\s+-[^\s]*r|rmdir\s+/s|del\s+/[fp]|format\s+[a-z]:|reboot|reg(?:\.exe)?\s+delete)\b"
)
_SHELL_EXECUTABLE_RE = re.compile(
    r"(?i)(?<![\w])(?:powershell(?:\.exe)?|pwsh(?:\.exe)?|cmd(?:\.exe)?|bash|zsh|sh|"
    r"wsl(?:\.exe)?|rundll32(?:\.exe)?|regsvr32(?:\.exe)?|mshta(?:\.exe)?|"
    r"cscript(?:\.exe)?|wscript(?:\.exe)?|diskpart|shutdown(?:\.exe)?|taskkill(?:\.exe)?|"
    r"schtasks(?:\.exe)?|hostname(?:\.exe)?|whoami(?:\.exe)?|ipconfig(?:\.exe)?|netstat(?:\.exe)?|"
    r"systeminfo(?:\.exe)?|tasklist(?:\.exe)?|reg(?:\.exe)?|regedit(?:\.exe)?|sc(?:\.exe)?|net(?:\.exe)?|"
    r"wmic(?:\.exe)?|wevtutil(?:\.exe)?|eventcreate(?:\.exe)?|bcdedit(?:\.exe)?|fsutil(?:\.exe)?|"
    r"icacls(?:\.exe)?|takeown(?:\.exe)?|robocopy(?:\.exe)?|xcopy(?:\.exe)?|copy(?:\.exe)?|"
    r"move(?:\.exe)?|attrib(?:\.exe)?|where(?:\.exe)?|findstr(?:\.exe)?|powercfg(?:\.exe)?|"
    r"chkdsk(?:\.exe)?|sfc(?:\.exe)?|dism(?:\.exe)?|msiexec(?:\.exe)?|netsh(?:\.exe)?|"
    r"runas(?:\.exe)?|logoff(?:\.exe)?|gpupdate(?:\.exe)?|gpresult(?:\.exe)?|route(?:\.exe)?|"
    r"arp(?:\.exe)?|ping(?:\.exe)?|tracert(?:\.exe)?|nslookup(?:\.exe)?|curl(?:\.exe)?|wget(?:\.exe)?|"
    r"systemctl|service|pkill|kill|ps|top|grep|find|cat|ls|cp|mv|df|du|chmod|chown|mount|umount|sed|awk|git|"
    r"rm|rmdir|del(?:\.exe)?|format(?:\.com)?|reboot|"
    r"pythonw?(?:\.exe)?|node(?:\.exe)?|pip(?:3)?|npm|npx|"
    r"winget|choco|scoop|apt(?:-get)?|sudo)(?![\w])"
)
_RUN_VERBS = frozenset({"run", "execute", "trigger", "start", "apply", "run_workflow"})
_COMPOSITE_ACTIONS = frozenset({
    "agent_plan", "automation_pro", "n8n", "workflow_builder",
})

# The owner explicitly authorized installations. Keep that grant explicit and
# verb-scoped so unrelated actions in the same registry are not silently exempt.
_INSTALL_ACTIONS = frozenset({
    "browser_install",
    "models_install",
    "models_setup_engine",
    "models_wizard",
})

# Registry "safe" means that Noah's local workflow expects no confirmation; it
# does not grant this remote bridge permission to read arbitrary local data or
# cause side effects. Keep the direct-execution list intentionally tiny. Every
# other non-blocked action — including safe-rated actions — requires a fresh
# confirmation displayed on the Windows PC.
_SAFE_DIRECT_ACTIONS = frozenset({"models_status"})


_CHAT_OUT_OF_WINDOW_RE = re.compile(
    r"(?i)(?:\b(?:screen|desktop|screenshot|clipboard)\b|"
    r"\b(?:what(?:'s| is)?\s+on\s+(?:the\s+)?screen|capture\s+(?:the\s+)?screen)\b|"
    r"экран[а-яё]*|рабоч[а-яё]*\s+стол[а-яё]*|скриншот[а-яё]*|буфер\s+обмена)"
)

_CHAT_BLOCK_RE = re.compile(
    r"(?i)(?:"
    r"\b(?:delete|remove|uninstall|erase|wipe|clear|clean|cleanup|purge|shred|destroy|format|truncate|drop|forget)\b|"
    r"\b(?:run|execute)\s+(?:the\s+)?(?:following\s+)?(?:command|script|code)\b|"
    r"\b(?:run\s+shell|run\s+powershell|shell\s+command|command\s+prompt|terminal\s+command)\b|"
    r"\b(?:powershell(?:\.exe)?|pwsh(?:\.exe)?|cmd(?:\.exe)?|bash|zsh|sh|terminal)\b|"
    r"\b(?:rm|rmdir|del(?:\.exe)?|format(?:\.com)?|shutdown(?:\.exe)?|reboot|taskkill(?:\.exe)?|"
    r"diskpart|sudo|apt(?:-get)?|winget|choco|reg(?:\.exe)?\s+delete|sc(?:\.exe)?\s+delete|"
    r"pip(?:3)?\s+install|pythonw?(?:\.exe)?\s+-[cm]|node(?:\.exe)?\s+-e|npm\s+(?:install|run)|npx)\b|"
    r"удал[а-яё]*|сотр[а-яё]*|очист[а-яё]*|забуд[а-яё]*|деинстал[а-яё]*|"
    r"командн[а-яё]*\s+строк[а-яё]*|команд[а-яё]*\s+(?:ос|операционн[а-яё]*\s+систем[а-яё]*|windows|виндовс)"
    r")"
)


def is_forbidden_chat_request(text: str) -> bool:
    """Conservatively reject explicit delete/OS-shell requests on the bridge."""
    return bool(_CHAT_BLOCK_RE.search(str(text or "")))


def is_hard_blocked_action_name(name: str) -> bool:
    """Name-only guard, suitable for removing tools from a model's tool schema."""
    clean = str(name or "").strip().lower()
    if not clean or clean in BLOCKED_ACTIONS:
        return True
    parts = [p for p in re.split(r"[_.\-]+", clean) if p]
    # The existing cleanup_* registry actions are read-only reports/scans; they
    # are not a request to delete data. Unknown actions still fail at registry
    # lookup, and an explicit `action: clean` remains destructive below.
    if clean.startswith("cleanup_"):
        parts = [part for part in parts if part != "cleanup"]
    return bool(
        clean in _SHELL_ACTION_WORDS
        or _DESTRUCTIVE_WORDS.intersection(parts)
        or _SHELL_ACTION_WORDS.intersection(parts)
    )


def _walk_values(value: Any):
    if isinstance(value, dict):
        for key, child in value.items():
            yield str(key).strip().lower(), child
            yield from _walk_values(child)
    elif isinstance(value, (list, tuple)):
        for child in value:
            yield "", child
            yield from _walk_values(child)


def _control_values(args: dict[str, Any]) -> list[str]:
    values: list[str] = []
    for key, value in _walk_values(args or {}):
        if key not in _CONTROL_ARG_KEYS:
            continue
        if isinstance(value, (str, int, float)) and not isinstance(value, bool):
            values.append(str(value).strip().lower())
    return values


def _destructive_args(args: dict[str, Any]) -> bool:
    for value in _control_values(args):
        parts = [p for p in re.split(r"[\W_]+", value) if p]
        if _DESTRUCTIVE_WORDS.intersection(parts):
            return True
    return False


def _shell_args(args: dict[str, Any]) -> bool:
    command_keys = _CONTROL_ARG_KEYS | {"arguments", "script", "code"}
    program_keys = {"program", "executable", "app", "application"}
    for key, value in _walk_values(args or {}):
        if not isinstance(value, str):
            continue
        if key in command_keys and _SHELL_TEXT_RE.search(value):
            return True
        if key in program_keys and _SHELL_EXECUTABLE_RE.search(value):
            return True
    return False


def _is_allowed_install(name: str, args: dict[str, Any]) -> bool:
    clean = str(name or "").strip().lower()
    arg = {str(k).lower(): v for k, v in (args or {}).items()}
    if clean in _INSTALL_ACTIONS:
        return True
    if clean == "sci_packages":
        return str(arg.get("action") or "status").strip().lower() == "install"
    if clean == "studio_engine":
        return str(arg.get("command") or "status").strip().lower() == "install"
    if clean == "voice_studio":
        return str(arg.get("action") or "status").strip().lower() == "install"
    if clean == "skill_forge":
        return str(arg.get("action") or "").strip().lower() in {"install", "find_and_install"}
    return False


def classify_action(
    name: str,
    args: dict[str, Any] | None = None,
    config: dict[str, Any] | None = None,
) -> dict[str, str]:
    """Return ``allow``, ``confirm`` or ``deny`` for a bridge-originated action.

    This check is applied both to explicit action requests and to model tool calls
    from the dedicated visual-QA chat channel. It deliberately fails closed when
    an action is unknown or policy evaluation raises an error.
    """
    clean = str(name or "").strip()
    action_args = args if isinstance(args, dict) else {}
    low = clean.lower()
    if is_hard_blocked_action_name(low):
        return {"decision": "deny", "reason": "Удаление и команды ОС/оболочки заблокированы в live-мосте."}
    if _destructive_args(action_args):
        return {"decision": "deny", "reason": "Операции удаления/очистки заблокированы в live-мосте."}
    if _shell_args(action_args):
        return {"decision": "deny", "reason": "Команды оболочки и ОС заблокированы в live-мосте."}

    subaction = str(action_args.get("action") or "").strip().lower()
    if low == "quick_command":
        query = str(action_args.get("query") or "")
        if is_forbidden_chat_request(query) or _SHELL_TEXT_RE.search(query):
            return {"decision": "deny", "reason": "Команды оболочки и операции удаления заблокированы в live-мосте."}
    if low == "code_action" and subaction == "run":
        return {"decision": "deny", "reason": "Удалённый запуск пользовательского кода запрещён в live-мосте."}
    if low == "code_agent" and subaction == "check":
        return {"decision": "deny", "reason": "Запуск проверок и команд проекта запрещён в live-мосте."}
    if low == "n8n" and subaction in {"trigger_rule", "run", "run_workflow", "n8n_run_workflow"}:
        return {"decision": "deny", "reason": "Удалённый запуск произвольного workflow запрещён в live-мосте."}
    if low in _COMPOSITE_ACTIONS and set(_control_values(action_args)) & _RUN_VERBS:
        return {
            "decision": "deny",
            "reason": "Запуск составного сценария заблокирован: его вложенные шаги нельзя проверить поштучно.",
        }

    try:
        from noah.actions import REGISTRY, effective_risk
        action = REGISTRY.get(clean)
        if action is None:
            return {"decision": "deny", "reason": f"Неизвестное действие: {clean or '(пустое имя)'}."}
        risk = str(effective_risk(clean, action_args, config) or "confirm").strip().lower()
    except Exception:
        return {"decision": "deny", "reason": "Не удалось проверить политику действия; запрос заблокирован."}

    if risk == "deny":
        return {"decision": "deny", "reason": "Действие запрещено правилами Ноя."}

    actions_cfg = (config or {}).get("actions") if isinstance(config, dict) else {}
    actions_cfg = actions_cfg if isinstance(actions_cfg, dict) else {}
    override = str((actions_cfg.get("overrides") or {}).get(clean, "") or "").strip().lower()
    requires_global_confirm = bool(actions_cfg.get("confirm_all", False)) or override == "confirm"

    if _is_allowed_install(clean, action_args) and not requires_global_confirm:
        return {"decision": "allow", "reason": "Установка разрешена владельцем для этой сессии."}
    if risk == "safe" and low in _SAFE_DIRECT_ACTIONS:
        return {"decision": "allow", "reason": "Действие явно разрешено как безопасный статус."}
    return {"decision": "confirm", "reason": "Требуется подтверждение на самом ПК."}


def validate_chat_command(text: str, max_chars: int = 2000) -> tuple[bool, str]:
    clean = str(text or "").strip()
    if not clean:
        return False, "Введите сообщение."
    if len(clean) > max_chars:
        return False, f"Сообщение длиннее лимита {max_chars} символов."
    if "\x00" in clean:
        return False, "Нулевой байт в сообщении запрещён."
    if is_forbidden_chat_request(clean):
        return False, "Удаление и команды ОС/оболочки заблокированы в live-мосте."
    if _CHAT_OUT_OF_WINDOW_RE.search(clean):
        return False, "Live-мост читает только окно Noah; запросы к экрану ПК, буферу обмена и рабочему столу запрещены."
    return True, ""

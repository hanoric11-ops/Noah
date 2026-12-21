"""Действия компаньонов Ноя: System Informer, SillyTavern, Ouroboros и Winhance."""
from __future__ import annotations

import json

from noah.actions.registry import Action, register
from noah import companions as cmp


def system_informer(
    action: str = "status",
    limit: int = 12,
    include_network: bool = True,
    dry_run: bool = False,
) -> str:
    """Управление System Informer и живая инспекция процессов/сети ПК."""
    act = str(action or "status").strip().lower()
    if act == "status":
        return json.dumps(cmp.detect_system_informer(), ensure_ascii=False, indent=2)
    if act == "inspect":
        return json.dumps(
            cmp.inspect_system_informer(limit=limit, include_network=bool(include_network)),
            ensure_ascii=False,
            indent=2,
        )
    if act == "install":
        return json.dumps(cmp.install_system_informer(dry_run=bool(dry_run)), ensure_ascii=False, indent=2)
    if act == "start":
        return json.dumps(cmp.start_system_informer(), ensure_ascii=False, indent=2)
    if act == "stop":
        return json.dumps(cmp.stop_system_informer(), ensure_ascii=False, indent=2)
    return f"Неизвестное действие system_informer: «{act}» (доступно: status, inspect, install, start, stop)."


def sillytavern(
    action: str = "status",
    port: int = 8000,
    target_dir: str = "",
    direction: str = "both",
    remote_port: int = 8800,
    llama_port: int = 8080,
    dry_run: bool = False,
) -> str:
    """Управление SillyTavern: статус, мост /v1 к Ною, обмен карточками PNG/JSON и запуск."""
    act = str(action or "status").strip().lower()
    if act == "status":
        return json.dumps(cmp.detect_sillytavern(port=port), ensure_ascii=False, indent=2)
    if act == "table_status":
        return json.dumps(cmp.sillytavern_table_status(), ensure_ascii=False, indent=2)
    if act == "bridge_config":
        return json.dumps(cmp.sillytavern_bridge_config(remote_port=remote_port, llama_port=llama_port), ensure_ascii=False, indent=2)
    if act == "install":
        return json.dumps(cmp.install_sillytavern(target_dir=target_dir, dry_run=bool(dry_run)), ensure_ascii=False, indent=2)
    if act == "start":
        return json.dumps(cmp.start_sillytavern(port=port), ensure_ascii=False, indent=2)
    if act == "stop":
        return json.dumps(cmp.stop_sillytavern(), ensure_ascii=False, indent=2)
    if act == "sync_cards":
        return json.dumps(cmp.sync_sillytavern_cards(direction=direction, st_dir=target_dir), ensure_ascii=False, indent=2)
    return f"Неизвестное действие sillytavern: «{act}» (доступно: status, table_status, bridge_config, install, start, stop, sync_cards)."


def ouroboros(
    action: str = "status",
    prompt: str = "",
    workspace: str = "",
    name: str = "",
    port: int = cmp.OUROBOROS_DEFAULT_PORT,
    dry_run: bool = False,
    timeout_s: float = 180.0,
) -> str:
    """Управление агентом Ouroboros строго в изолированной песочнице Ноя."""
    act = str(action or "status").strip().lower()
    if act == "status":
        return json.dumps(cmp.detect_ouroboros(port=port), ensure_ascii=False, indent=2)
    if act == "install":
        return json.dumps(cmp.install_ouroboros(dry_run=bool(dry_run)), ensure_ascii=False, indent=2)
    if act == "prepare_workspace":
        return json.dumps(cmp.prepare_ouroboros_workspace(source_dir=workspace, name=name), ensure_ascii=False, indent=2)
    if act == "start":
        return json.dumps(cmp.start_ouroboros(port=port), ensure_ascii=False, indent=2)
    if act == "stop":
        return json.dumps(cmp.stop_ouroboros(), ensure_ascii=False, indent=2)
    if act == "delegate":
        return json.dumps(
            cmp.delegate_ouroboros(prompt=prompt, workspace=workspace, port=port, dry_run=bool(dry_run), timeout_s=timeout_s),
            ensure_ascii=False,
            indent=2,
        )
    return f"Неизвестное действие ouroboros: «{act}» (доступно: status, install, prepare_workspace, start, stop, delegate)."


def winhance(
    action: str = "status",
    profile: str = "balanced",
    auto_backup: bool = True,
    dry_run: bool = False,
) -> str:
    """Управление Winhance: пресеты оптимизации Windows и безопасный запуск с автобэкапом."""
    act = str(action or "status").strip().lower()
    if act == "status":
        return json.dumps(cmp.detect_winhance(), ensure_ascii=False, indent=2)
    if act == "advise":
        return json.dumps(cmp.advise_winhance(profile=profile), ensure_ascii=False, indent=2)
    if act == "install":
        return json.dumps(cmp.install_winhance(dry_run=bool(dry_run)), ensure_ascii=False, indent=2)
    if act == "start":
        return json.dumps(cmp.start_winhance(auto_backup=bool(auto_backup)), ensure_ascii=False, indent=2)
    if act == "stop":
        return json.dumps(cmp.stop_winhance(), ensure_ascii=False, indent=2)
    return f"Неизвестное действие winhance: «{act}» (доступно: status, advise, install, start, stop)."


def _safe_with_dry(safe_acts: tuple[str, ...]):
    def _risk(args: dict) -> str:
        act = str((args or {}).get("action", "status")).strip().lower()
        if act in safe_acts:
            return "safe"
        if act in ("install", "delegate") and bool((args or {}).get("dry_run", False)):
            return "safe"
        return "confirm"
    return _risk


register(Action(
    name="system_informer",
    description="System Informer (winsiderss): статус, живая инспекция процессов/сети и эвристика аномалий ПК, установка и запуск.",
    parameters={
        "type": "object",
        "properties": {
            "action": {"type": "string", "enum": ["status", "inspect", "install", "start", "stop"], "default": "status"},
            "limit": {"type": "integer", "default": 12},
            "include_network": {"type": "boolean", "default": True},
            "dry_run": {"type": "boolean", "default": False},
        },
        "required": ["action"],
    },
    risk=_safe_with_dry(("status", "inspect")),
    func=system_informer,
    details_fn=lambda a: [f"System Informer: {a.get('action', 'status')}"],
))

register(Action(
    name="sillytavern",
    description="SillyTavern: статус, OpenAI /v1 мост к Ною, обмен карточками PNG/JSON с персонами и запуск.",
    parameters={
        "type": "object",
        "properties": {
            "action": {"type": "string", "enum": ["status", "table_status", "bridge_config", "install", "start", "stop", "sync_cards"], "default": "status"},
            "port": {"type": "integer", "default": 8000},
            "target_dir": {"type": "string", "default": ""},
            "direction": {"type": "string", "enum": ["both", "to_sillytavern", "from_sillytavern"], "default": "both"},
            "remote_port": {"type": "integer", "default": 8800},
            "llama_port": {"type": "integer", "default": 8080},
            "dry_run": {"type": "boolean", "default": False},
        },
        "required": ["action"],
    },
    risk=_safe_with_dry(("status", "table_status", "bridge_config")),
    func=sillytavern,
    details_fn=lambda a: [f"SillyTavern: {a.get('action', 'status')}"],
))

register(Action(
    name="ouroboros",
    description="Ouroboros (razzant): изолированный агент-подрядчик (песочница, патч-ревью, защита живого ядра Ноя).",
    parameters={
        "type": "object",
        "properties": {
            "action": {"type": "string", "enum": ["status", "install", "prepare_workspace", "start", "stop", "delegate"], "default": "status"},
            "prompt": {"type": "string", "default": ""},
            "workspace": {"type": "string", "default": ""},
            "name": {"type": "string", "default": ""},
            "port": {"type": "integer", "default": cmp.OUROBOROS_DEFAULT_PORT},
            "dry_run": {"type": "boolean", "default": False},
            "timeout_s": {"type": "number", "default": 180.0},
        },
        "required": ["action"],
    },
    risk=_safe_with_dry(("status",)),
    func=ouroboros,
    details_fn=lambda a: [f"Ouroboros: {a.get('action', 'status')}"],
))

register(Action(
    name="winhance",
    description="Winhance (memstechtips): пресеты оптимизации/деблоата Windows, установка и запуск с автобэкапом os_backup.",
    parameters={
        "type": "object",
        "properties": {
            "action": {"type": "string", "enum": ["status", "advise", "install", "start", "stop"], "default": "status"},
            "profile": {"type": "string", "enum": ["balanced", "gaming", "privacy", "debloat"], "default": "balanced"},
            "auto_backup": {"type": "boolean", "default": True},
            "dry_run": {"type": "boolean", "default": False},
        },
        "required": ["action"],
    },
    risk=_safe_with_dry(("status", "advise")),
    func=winhance,
    details_fn=lambda a: [f"Winhance: {a.get('action', 'status')}"],
))


register(Action(name="sillytavern_probe_model", description="Проверить точную локальную модель llama.cpp для SillyTavern, без генерации и передачи секретов.",
                parameters={"type": "object", "properties": {}, "required": []}, risk="safe",
                func=lambda: json.dumps(cmp.probe_sillytavern_model(), ensure_ascii=False)))
register(Action(name="sillytavern_table", description="Запустить локальный ролевой стол SillyTavern с одной выбранной карточкой в отдельной папке.",
                parameters={"type": "object", "properties": {"persona_slug": {"type": "string"},
                            "port": {"type": "integer", "minimum": 1024, "maximum": 65535}},
                            "required": ["persona_slug"]}, risk="confirm",
                func=lambda **kw: json.dumps(cmp.start_sillytavern_table(**kw), ensure_ascii=False),
                details_fn=lambda a: [f"Копировать только карточку: {a.get('persona_slug', '')}",
                                      "Новый локальный стол; журнал и память Ноя не копируются."],
                risk_policy=lambda _args, _cfg: "confirm", policy_locked=True,
                enforce_authorization=True, rememberable=False))

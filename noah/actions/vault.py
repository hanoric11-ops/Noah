"""Действие vault_secrets — локальный шифрованный сейф секретов, .env-инжектор и сканер утечек."""
from __future__ import annotations

import json
from pathlib import Path

from noah.actions.registry import Action, register
from noah.secrets_vault import get_vault, scan_project_leaks

_SAFE_VAULT_SUBS = {"envs", "list", "audit", "scan_leaks", "check_expiry", "get_masked"}


def vault_secrets(
    action: str = "list",
    env: str = "dev",
    key: str = "",
    value: str = "",
    note: str = "",
    ttl_days: int = 0,
    path: str = "",
    dotenv_text: str = "",
    inject_process: bool = False,
    limit: int = 30,
) -> str:
    """Управление шифрованным сейфом секретов, .env-файлами и проверка утечек ключей."""
    act = str(action or "list").strip().lower()
    vault = get_vault()

    if act == "envs":
        return json.dumps({"ok": True, "environments": vault.list_envs()}, ensure_ascii=False, indent=2)

    if act == "list":
        items = vault.list_secrets(env=env)
        return json.dumps({"ok": True, "env": env, "count": len(items), "items": items}, ensure_ascii=False, indent=2)

    if act == "get_masked":
        if not key:
            return "Укажите key для просмотра маскированного секрета."
        return json.dumps(vault.get_secret(key, env=env, unmask=False), ensure_ascii=False, indent=2)

    if act == "get_unmasked":
        if not key:
            return "Укажите key для чтения секрета."
        return json.dumps(vault.get_secret(key, env=env, unmask=True), ensure_ascii=False, indent=2)

    if act == "set":
        if not key or not value:
            return "Укажите key и value для сохранения секрета."
        res = vault.set_secret(key, value, env=env, note=note, ttl_days=int(ttl_days or 0))
        return json.dumps(res, ensure_ascii=False, indent=2)

    if act == "delete":
        if not key:
            return "Укажите key для удаления."
        return json.dumps(vault.delete_secret(key, env=env), ensure_ascii=False, indent=2)

    if act == "check_expiry":
        items = vault.check_expiring(within_days=max(1, int(ttl_days or 7)))
        return json.dumps({"ok": True, "expiring": items, "count": len(items)}, ensure_ascii=False, indent=2)

    if act == "audit":
        logs = vault.audit_log(limit=int(limit or 30))
        return json.dumps({"ok": True, "events": logs, "count": len(logs)}, ensure_ascii=False, indent=2)

    if act == "scan_leaks":
        target = str(path or ".").strip() or "."
        return json.dumps(scan_project_leaks(target), ensure_ascii=False, indent=2)

    if act == "import_dotenv":
        src = dotenv_text or path
        if not src:
            return "Укажите path к .env файлу или текст dotenv_text."
        return json.dumps(vault.import_dotenv(src, env=env), ensure_ascii=False, indent=2)

    if act == "export_dotenv":
        out_p = Path(path).resolve() if str(path or "").strip() else None
        res = vault.export_dotenv(env=env, out_path=out_p, inject_process=bool(inject_process))
        # Не возвращаем открытое тело dotenv в ответ, если пользователь просил только записать/инъектировать
        if out_p or inject_process:
            res = {k: v for k, v in res.items() if k != "dotenv"}
        return json.dumps(res, ensure_ascii=False, indent=2)

    if act == "rotate_key":
        return json.dumps(vault.rotate_master_key(), ensure_ascii=False, indent=2)

    return (
        f"Неизвестное под-действие vault_secrets: «{act}». "
        "Доступно: envs, list, get_masked, get_unmasked, set, delete, check_expiry, "
        "audit, scan_leaks, import_dotenv, export_dotenv, rotate_key."
    )


def _vault_risk(args: dict) -> str:
    act = str((args or {}).get("action") or "list").strip().lower()
    return "safe" if act in _SAFE_VAULT_SUBS else "confirm"


register(Action(
    name="vault_secrets",
    description=(
        "Локальный шифрованный сейф секретов (clean-room): хранение API-ключей по средам "
        "(dev/staging/prod), сканер утечек в коде (scan_leaks), срок жизни и .env-импорт/экспорт."
    ),
    parameters={
        "type": "object",
        "properties": {
            "action": {
                "type": "string",
                "enum": [
                    "envs", "list", "get_masked", "get_unmasked", "set", "delete",
                    "check_expiry", "audit", "scan_leaks", "import_dotenv", "export_dotenv", "rotate_key",
                ],
                "default": "list",
            },
            "env": {"type": "string", "default": "dev", "description": "Среда: dev, staging, prod."},
            "key": {"type": "string", "default": "", "description": "Имя секрета (например OPENAI_API_KEY)."},
            "value": {"type": "string", "default": "", "description": "Значение секрета (только для set)."},
            "note": {"type": "string", "default": "", "description": "Заметка к секрету."},
            "ttl_days": {"type": "integer", "default": 0, "description": "Срок жизни секрета в днях (или горизонт check_expiry)."},
            "path": {"type": "string", "default": "", "description": "Путь к папке/файлу для scan_leaks или .env для import/export."},
            "dotenv_text": {"type": "string", "default": "", "description": "Текст формата KEY=VALUE для import_dotenv."},
            "inject_process": {"type": "boolean", "default": False, "description": "Подгрузить секреты среды в os.environ текущего процесса."},
            "limit": {"type": "integer", "default": 30, "description": "Лимит событий для audit."},
        },
        "required": [],
    },
    risk=_vault_risk,
    func=vault_secrets,
    details_fn=lambda a: [f"Сейф секретов: {a.get('action', 'list')} ({a.get('env', 'dev')})"],
))

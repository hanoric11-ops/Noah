"""Реестр действий Ной.

Каждое действие имеет уровень риска:
  safe    — только чтение, выполняется сразу;
  confirm — изменяет систему, требует подтверждения пользователя.
  risk может быть функцией от аргументов: (args: dict) -> "safe" | "confirm"
  (например, start_program безопасен без аргументов, но с аргументами — confirm).

Схема параметров совместима с форматом tools (Ollama / OpenAI).
"""
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Callable, Optional


_AUTHORIZED_ACTION: ContextVar[str] = ContextVar("noah_authorized_action", default="")


def runtime_authorized(action_name: str) -> bool:
    """Return true only while registry.execute invokes this approved action."""
    active_action = _AUTHORIZED_ACTION.get()
    return bool(active_action) and active_action == str(action_name)


@dataclass
class Action:
    name: str
    description: str
    parameters: dict
    risk: "str | Callable[[dict], str]"   # "safe" | "confirm" или функция от args
    func: Callable[..., str]
    details_fn: Optional[Callable[[dict], list[str]]] = None  # человекочитаемые детали для подтверждения
    risk_policy: Optional[Callable[[dict, dict | None], str]] = None  # динамический риск с конфигом пользователя
    policy_locked: bool = False  # blanket override=safe не может опустить риск ниже risk_policy
    enforce_authorization: bool = False  # registry.execute проверяет подтверждение, а не только UI-шлюз
    rememberable: bool = True  # можно ли запоминать одобрение через общий диалог подтверждения

    def risk_for(self, args: dict) -> str:
        try:
            return self.risk(args or {}) if callable(self.risk) else self.risk  # type: ignore[return-value]
        except Exception:
            return "confirm"  # в случае сбоя — перестраховка

    def effective_risk_for(self, args: dict, cfg: dict | None = None) -> str:
        """Получить динамический риск, допускающий чтение пользовательской политики."""
        if self.risk_policy is None:
            return self.risk_for(args)
        try:
            risk = str(self.risk_policy(args or {}, cfg)).strip().lower()
            return risk if risk in ("safe", "confirm", "deny") else "confirm"
        except Exception:
            return "confirm"

    def title(self, args: dict) -> str:
        return f"Разрешить действие «{self.description}»?"

    def details(self, args: dict) -> list[str]:
        if self.details_fn:
            try:
                rows = self.details_fn(args or {})
                if rows:
                    return rows
            except Exception:
                pass
        return [f"{k}: {v}" for k, v in (args or {}).items()]


REGISTRY: dict[str, Action] = {}


def register(action: Action) -> None:
    REGISTRY[action.name] = action


def effective_risk(name: str, args: dict | None = None, cfg: dict | None = None) -> str:
    """Риск действия с учётом пользовательских правил и непонижаемых risk floors."""
    action = REGISTRY.get(name)
    base = action.effective_risk_for(args or {}, cfg) if action is not None else "safe"
    try:
        act_cfg = ((cfg or {}).get("actions") or {}) if isinstance(cfg, dict) else {}
        overrides = act_cfg.get("overrides") or {}
        rule = str(overrides.get(str(name), "") or "").strip().lower()
    except Exception:
        # Malformed policy data must never weaken a protected operation.
        return "confirm"
    if action is not None and action.policy_locked:
        # Разрешено повышать строгость или полностью запрещать действие, но
        # нельзя обходить operation-level policy общей пометкой "safe".
        if rule == "deny":
            return "deny"
        if rule == "confirm" or bool(act_cfg.get("confirm_all", False)):
            return "confirm"
        return base
    if rule in ("safe", "confirm", "deny"):
        return rule
    if bool(act_cfg.get("confirm_all", False)):
        return "confirm"
    return base


def get_tools_schema() -> list[dict]:
    """Формат tools для Ollama / OpenAI-совместимых API."""
    return [
        {
            "type": "function",
            "function": {
                "name": a.name,
                "description": a.description,
                "parameters": a.parameters,
            },
        }
        for a in REGISTRY.values()
    ]


class ActionFailure(str):
    """Text-compatible gateway failure with a machine-readable outcome."""

    def __new__(cls, message: str, status: str = "error"):
        value = super().__new__(cls, message)
        value.status = status
        return value


def execute(
    name: str,
    args: dict,
    *,
    confirmed: bool = False,
) -> str:
    """Выполнить действие; защищённые capability дополнительно проверяют этот шлюз.

    ``confirmed`` — внутренний флаг доверенного вызывающего кода после отдельного
    подтверждения в UI. Он не является параметром инструмента и никогда не берётся
    из словаря ``args``.
    """
    action = REGISTRY.get(name)
    if action is None:
        return ActionFailure(f"Неизвестное действие: {name}")
    action_args = args or {}
    if not isinstance(action_args, dict):
        return ActionFailure(f"Неверные параметры для «{name}»: ожидался объект аргументов.")

    if action.enforce_authorization:
        try:
            from noah.config import load
            policy_cfg = load(strict_policy=True)
            if not isinstance(policy_cfg, dict):
                raise ValueError("Invalid action permissions")
        except Exception:
            return ActionFailure("Политика разрешений недоступна; действие не запущено.")
        try:
            risk = effective_risk(name, action_args, policy_cfg)
        except Exception:
            risk = "confirm"
        if risk == "deny":
            return ActionFailure(f"Действие «{name}» запрещено настройками разрешений пользователя.", "denied")
        if risk == "confirm" and confirmed is not True:
            return ActionFailure(f"Действие «{name}» не выполнено: требуется отдельное подтверждение пользователя.", "confirmation_required")

        if (policy_cfg.get("supervisor") or {}).get("isolated_worker") is True:
            try:
                from noah.paths import app_data_dir
                from noah.supervisor_worker import SupervisorIpcClient

                client = SupervisorIpcClient.from_data_dir(app_data_dir(), timeout=0.5)
                responding = client is not None and client.ping().get("ok") is True
            except Exception:
                responding = False
            if not responding:
                return ActionFailure("Изолированный Надзиратель не отвечает; защищённое действие не запущено.")

    call_args = dict(action_args)
    if action.enforce_authorization:
        # Не доверяем одноимённому ключу от tool caller; разрешение существует
        # только в локальном контексте выполнения после policy gate.
        call_args.pop("_runtime_authorized", None)
    auth_context = _AUTHORIZED_ACTION.set(
        str(name) if action.enforce_authorization and confirmed is True else ""
    )
    try:
        try:
            from noah.supervisor import clear_thread_whitelist_block
            clear_thread_whitelist_block()
        except Exception:
            pass
        result = action.func(**call_args)
        if isinstance(result, ActionFailure):
            return result
        out = str(result)
        try:
            from noah.supervisor import pop_recent_whitelist_block, format_whitelist_blocked_message
            low = out.lower()
            if "не внесён в белые списки" not in low and "not in the guardian whitelist" not in low:
                blk = pop_recent_whitelist_block(max_age_s=6.0, clear=False, thread_only=True)
                if blk and any(m in low for m in ("ошибка", "недоступ", "сбой", "не удалось", "таймаут")):
                    pop_recent_whitelist_block(max_age_s=6.0, clear=True, thread_only=True)
                    return ActionFailure(format_whitelist_blocked_message(
                        str(blk.get("service") or blk.get("host") or ""),
                        url=str(blk.get("url") or ""),
                        reason=str(blk.get("reason") or ""),
                    ), "denied")
        except Exception:
            pass
        return out
    except TypeError as e:
        return ActionFailure(f"Неверные параметры для «{name}»: {e}")
    except Exception as e:
        try:
            from noah.supervisor import find_whitelist_block_in_exception
            blk = find_whitelist_block_in_exception(e)
            if blk is not None:
                return ActionFailure(str(blk), "denied")
        except Exception:
            pass
        return ActionFailure(f"Ошибка выполнения «{name}»: {e}")
    finally:
        _AUTHORIZED_ACTION.reset(auth_context)

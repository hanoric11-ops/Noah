"""Реестр действий Ной.

Каждое действие имеет уровень риска:
  safe    — только чтение, выполняется сразу;
  confirm — изменяет систему, требует подтверждения пользователя.
  risk может быть функцией от аргументов: (args: dict) -> "safe" | "confirm"
  (например, start_program безопасен без аргументов, но с аргументами — confirm).

Схема параметров совместима с форматом tools (Ollama / OpenAI).
"""
from dataclasses import dataclass
from typing import Callable, Optional


@dataclass
class Action:
    name: str
    description: str
    parameters: dict
    risk: "str | Callable[[dict], str]"   # "safe" | "confirm" или функция от args
    func: Callable[..., str]
    details_fn: Optional[Callable[[dict], list[str]]] = None  # человекочитаемые детали для подтверждения

    def risk_for(self, args: dict) -> str:
        try:
            return self.risk(args or {}) if callable(self.risk) else self.risk  # type: ignore[return-value]
        except Exception:
            return "confirm"  # в случае сбоя — перестраховка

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
    """Риск действия с учётом пользовательских правил (actions.overrides / confirm_all)."""
    action = REGISTRY.get(name)
    base = action.risk_for(args or {}) if action is not None else "safe"
    act_cfg = ((cfg or {}).get("actions") or {}) if isinstance(cfg, dict) else {}
    overrides = act_cfg.get("overrides") or {}
    rule = str(overrides.get(str(name), "") or "").strip().lower()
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


def execute(name: str, args: dict) -> str:
    action = REGISTRY.get(name)
    if action is None:
        return f"Неизвестное действие: {name}"
    try:
        try:
            from noah.supervisor import clear_thread_whitelist_block
            clear_thread_whitelist_block()
        except Exception:
            pass
        out = str(action.func(**(args or {})))
        try:
            from noah.supervisor import pop_recent_whitelist_block, format_whitelist_blocked_message
            low = out.lower()
            if "не внесён в белые списки" not in low and "not in the guardian whitelist" not in low:
                blk = pop_recent_whitelist_block(max_age_s=6.0, clear=False, thread_only=True)
                if blk and any(m in low for m in ("ошибка", "недоступ", "сбой", "не удалось", "таймаут")):
                    pop_recent_whitelist_block(max_age_s=6.0, clear=True, thread_only=True)
                    return format_whitelist_blocked_message(
                        str(blk.get("service") or blk.get("host") or ""),
                        url=str(blk.get("url") or ""),
                        reason=str(blk.get("reason") or ""),
                    )
        except Exception:
            pass
        return out
    except TypeError as e:
        return f"Неверные параметры для «{name}»: {e}"
    except Exception as e:
        try:
            from noah.supervisor import find_whitelist_block_in_exception
            blk = find_whitelist_block_in_exception(e)
            if blk is not None:
                return str(blk)
        except Exception:
            pass
        return f"Ошибка выполнения «{name}»: {e}"

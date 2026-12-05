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
        return str(action.func(**(args or {})))
    except TypeError as e:
        return f"Неверные параметры для «{name}»: {e}"
    except Exception as e:
        return f"Ошибка выполнения «{name}»: {e}"


# Наполнение реестра
from noah.actions import files as _files  # noqa: E402,F401
from noah.actions import system as _system  # noqa: E402,F401  (Фаза 2: программы, PowerShell, система)
from noah.actions import reminders as _reminders  # noqa: E402,F401  (Фаза 2: напоминания)
from noah.actions import vision as _vision  # noqa: E402,F401  (Фаза 4: зрение — «что на экране»)
from noah.actions import clip as _clip  # noqa: E402,F401  (Фаза 4: память буфера обмена)
from noah.actions import web as _web  # noqa: E402,F401  (Фаза 4.6: поиск в интернете)
from noah.actions import code_review as _code_review  # noqa: E402,F401  (v0.32.0: гибридный анализ кода AST+VirusTotal)
from noah.actions import n8n as _n8n  # noqa: E402,F401  (v0.32.1: рабочие потоки n8n)
from noah.actions import browser_use as _browser_use  # noqa: E402,F401  (v0.32.1: интернет в отдельном headless-браузере)
from noah.skills import list_skills as _list_skills  # noqa: E402,F401  (v0.32.2: системные навыки SKILL.md)
from noah.actions import telegram as _telegram  # noqa: E402,F401  (v0.33.3: фаза 8 — интеграция Telegram)
from noah.actions import discord as _discord  # noqa: E402,F401  (v0.33.3: фаза 8 — интеграция Discord)
from noah.actions import gmail as _gmail  # noqa: E402,F401  (v0.33.3: фаза 8 — интеграция Gmail)
from noah.actions import email_imap as _email_imap  # noqa: E402,F401  (стандартный IMAP/SMTP для Яндекс.Почты и др.)
from noah.actions import studio as _studio  # noqa: E402,F401  (v0.33.4: требование №1 — внутренняя студия)
from noah.actions import appgen as _appgen  # noqa: E402,F401  (v0.33.5: требование №2 — генератор приложений)
from noah.actions import archmap as _archmap  # noqa: E402,F401  (v0.33.6: требование №3 — карта архитектуры)
from noah.actions import sandbox as _sandbox  # noqa: E402,F401  (v0.33.7: требование №6 — песочница)
from noah.actions import cleanup as _cleanup  # noqa: E402,F401  (v0.33.9: фаза 7 — аналитика и чистка)
from noah.actions import office as _office  # noqa: E402,F401  (v0.33.16: офис-файлы Word/Excel/PowerPoint/PDF)
from noah.actions import brain as _brain  # noqa: E402,F401  (v0.33.25: адаптивный мозг — оптимизация §6)
from noah.actions import models as _models  # noqa: E402,F401  (v0.34.9: пункт 1 — standalone exe + локальные модели)
from noah.actions import avatar as _avatar  # noqa: E402,F401  (v0.36.3: свои модели аватаров)
from noah.actions import job_search as _job_search  # noqa: E402,F401  (Этап 1: ai-job-search)
from noah.actions import code_action as _code_action  # noqa: E402,F401  (Этап 2: Code-as-action)
from noah.actions import mcp as _mcp  # noqa: E402,F401  (Этап 2: MCP-слой)
from noah.actions import agents as _agents  # noqa: E402,F401  (Этап 2: планировщик и пул под-агентов)
from noah.actions import cli_hands as _cli_hands  # noqa: E402,F401  (Этап 3: CLI-адаптер cli-anything)
from noah.actions import gui_agent as _gui_agent  # noqa: E402,F401  (Этап 3: GUI-агент UI-TARS-desktop)
from noah.actions import skill_forge as _skill_forge  # noqa: E402,F401  (Этап 3: автосоздание навыков hermes-agent)
from noah.actions import voice_studio as _voice_studio  # noqa: E402,F401  (Этап 3: эмоции, диалоги, Qwen3-TTS)
from noah.actions import security_audit as _security_audit  # noqa: E402,F401  (Этап 5: check_url + reverse_audit)
from noah.actions import sci_packages as _sci_packages  # noqa: E402,F401  (Этап 1 п. 1.5: ленивый менеджер научных библиотек)
from noah.actions import system_os as _system_os  # noqa: E402,F401  (Этап 2 п. 2.3: персонализация ОС и бэкапы/реестр)
from noah.actions import game_saves as _game_saves  # noqa: E402,F401  (Этап 2 п. 2.5: автобэкап и анализ сохранений игр)
from noah.actions import game_bridge as _game_bridge  # noqa: E402,F401  (v0.37 шаг 7: №29 Airi game bridge)
from noah.actions import gateway as _gateway  # noqa: E402,F401  (Этап 2/5: мессенджер-шлюз и A2A)
from noah.actions import sync_companion as _sync_companion  # noqa: E402,F401  (Этап 4/6: PairDrop + Syncthing sync)
from noah import personas as _personas  # noqa: E402,F401  (v0.37.0: карточки персонажей №30 SillyTavern)
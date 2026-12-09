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
from noah.actions import gmail as _gmail  # noqa: E402,F401  (интеграция Gmail)
from noah.actions import email_imap as _email_imap  # noqa: E402,F401  (стандартный IMAP/SMTP для Яндекс.Почты и др.)
from noah.actions import studio as _studio  # noqa: E402,F401  (внутренняя студия)
from noah.actions import appgen as _appgen  # noqa: E402,F401  (генератор приложений)
from noah.actions import archmap as _archmap  # noqa: E402,F401  (карта архитектуры)
from noah.actions import sandbox as _sandbox  # noqa: E402,F401  (песочница)
from noah.actions import cleanup as _cleanup  # noqa: E402,F401  (аналитика и чистка диска)
from noah.actions import office as _office  # noqa: E402,F401  (офис-файлы Word/Excel/PowerPoint/PDF)
from noah.actions import brain as _brain  # noqa: E402,F401  (адаптивный выбор модели)
from noah.actions import models as _models  # noqa: E402,F401  (локальные модели)
from noah.actions import avatar as _avatar  # noqa: E402,F401  (свои модели аватаров)
from noah.actions import job_search as _job_search  # noqa: E402,F401  (поиск работы и резюме)
from noah.actions import code_action as _code_action  # noqa: E402,F401  (Code-as-action)
from noah.actions import mcp as _mcp  # noqa: E402,F401  (MCP-слой)
from noah.actions import agents as _agents  # noqa: E402,F401  (планировщик и пул под-агентов)
from noah.actions import cli_hands as _cli_hands  # noqa: E402,F401  (CLI-адаптер)
from noah.actions import gui_agent as _gui_agent  # noqa: E402,F401  (экранный GUI-агент)
from noah.actions import skill_forge as _skill_forge  # noqa: E402,F401  (создание пользовательских навыков)
from noah.actions import voice_studio as _voice_studio  # noqa: E402,F401  (эмоции, диалоги, Qwen3-TTS)
from noah.actions import security_audit as _security_audit  # noqa: E402,F401  (check_url + reverse_audit)
from noah.actions import sci_packages as _sci_packages  # noqa: E402,F401  (менеджер научных библиотек)
from noah.actions import system_os as _system_os  # noqa: E402,F401  (персонализация ОС и бэкапы/реестр)
from noah.actions import game_saves as _game_saves  # noqa: E402,F401  (автобэкап и анализ сохранений игр)
from noah.actions import game_bridge as _game_bridge  # noqa: E402,F401  (игровой мост)
from noah.actions import gateway as _gateway  # noqa: E402,F401  (мессенджер-шлюз и A2A)
from noah.actions import sync_companion as _sync_companion  # noqa: E402,F401  (синхронизация и обмен файлами)
from noah.actions import companions as _companions  # noqa: E402,F401  (System Informer, SillyTavern, Ouroboros, Winhance)
from noah.actions import helix as _helix  # noqa: E402,F401  (NeMo Helix: Guardrails, Compass, Evals, Hardener, Prompt Master)
from noah.actions import music as _music  # noqa: E402,F401  (Блок 2: музыка, диктовка, переводчик экрана)
from noah.actions import companion as _companion  # noqa: E402,F401  (Блок 3: Companion Life и Граф знаний)
from noah.actions import automation_pro as _automation_pro  # noqa: E402,F401  (Блок 4: Workflow Builder, Folder RAG, Code Agent)
from noah.actions import game_coach as _game_coach  # noqa: E402,F401  (Блок 5: Игровой коуч и быстрая палитра команд)
from noah.actions import vault as _vault  # noqa: E402,F401  (Шифрованный сейф секретов и сканер утечек)
from noah.actions import cad3d as _cad3d  # noqa: E402,F401  (Декларативный 3D/CAD движок с pipe-DSL)
from noah import personas as _personas  # noqa: E402,F401  (карточки персонажей)
"""Умный подбор и автоустановка навыков по описанию задачи (clean-room).

Вдохновлён идеей «навыка, который сам ищет и ставит нужные навыки»
под формулировку задачи, но полностью реализован с нуля под реестр
``SKILL.md`` и кузницу ``noah.skill_forge.SkillForge``.

Умеет:
  1. Ранжировать все установленные системные и пользовательские навыки Ноя
     с учётом двуязычных RU↔EN синонимов и категорий.
  2. Предлагать готовые проверяемые рецепты (``INSTALLABLE_BLUEPRINTS``),
     если подходящего навыка ещё нет локально.
  3. Устанавливать найденный рецепт (или синтезировать новый SKILL.md через
     ``SkillForge``) в ``data/skills/<slug>/SKILL.md`` и горячо перезагружать
     ``SkillRegistry`` без перезапуска Ноя.
"""
from __future__ import annotations

from pathlib import Path
import re
from typing import Any

from noah.skill_forge import SkillForge, normalize_skill_slug
from noah.skills import _RU_KEYWORDS, _registry, reload_registry

_TOKEN_RE = re.compile(r"[a-zа-яё0-9_-]{2,}", re.IGNORECASE)

# Расширение намерений RU/EN -> теги/ключи навыков
_INTENT_EXPANSIONS: dict[str, tuple[str, ...]] = {
    "секрет": ("secrets", "vault", "env", "key", "token", "security", "audit"),
    "ключ": ("secrets", "vault", "env", "api", "key", "token"),
    "парол": ("secrets", "vault", "env", "security"),
    "env": ("secrets", "vault", "env", "dotenv"),
    "утечк": ("secrets", "vault", "security", "pii"),
    "дизайн": ("design", "unslop", "ui", "ux", "frontend", "css"),
    "интерфейс": ("design", "unslop", "ui", "ux", "react", "web"),
    "слоп": ("unslop", "design", "ui"),
    "сайт": ("unslop", "design", "web", "appgen", "frontend"),
    "верст": ("unslop", "design", "css", "html"),
    "3d": ("3d", "modeling", "cad", "mesh", "stl", "glb"),
    "модел": ("3d", "modeling", "cad", "mesh"),
    "чертёж": ("3d", "cad", "stl", "modeling"),
    "чертеж": ("3d", "cad", "stl", "modeling"),
    "stl": ("3d", "cad", "modeling"),
    "glb": ("3d", "cad", "modeling"),
    "шестерн": ("3d", "cad", "gear"),
    "навык": ("skill", "find", "forge"),
    "скилл": ("skill", "find", "forge"),
    "установ": ("install", "find", "skill"),
    "fastapi": ("fastapi", "api", "pydantic", "backend", "python"),
    "бэкенд": ("fastapi", "api", "backend", "sql", "sqlite"),
    "база": ("sql", "sqlite", "fts5", "database"),
    "поиск": ("research", "web", "sqlite", "fts5"),
    "react": ("react", "frontend", "ui", "typescript"),
    "ci": ("ci", "github", "actions", "workflow", "release"),
    "github": ("git", "github", "ci", "actions"),
    "докер": ("docker", "container", "hardening"),
    "docker": ("docker", "container", "hardening"),
    "тест": ("test", "pytest", "playwright", "e2e"),
    "cli": ("cli", "argparse", "terminal", "command"),
    "парс": ("web", "scraping", "playwright", "research"),
}


INSTALLABLE_BLUEPRINTS: dict[str, dict[str, Any]] = {
    "env-secrets-hygiene": {
        "title": "Гигиена .env и секретов",
        "description": (
            "Secure secrets, API keys, and .env workflows using Noah encrypted vault, "
            "environment isolation (dev/staging/prod), and pre-commit leak scanning."
        ),
        "keywords": ["env", "secrets", "vault", "api", "token", "dotenv", "leak", "секреты", "ключи"],
        "goal": "Изолировать API-ключи, токены и .env по средам без утечки в Git и логи.",
        "steps": [
            "Проверь проект сканером `vault_secrets(action='scan_leaks', path=...)` на открытые токены.",
            "Перенеси найденные ключи в шифрованный сейф `vault_secrets(action='set', env='dev', ...)`.",
            "Убедись, что `.env`, `*.key` и `secrets.vault.json` не попадают в коммиты и внешние URL.",
            "Настрой срок жизни (ttl_days) для временных токенов и проверяй ротацию через `check_expiry`.",
        ],
        "rules": [
            "Никогда не печатай незамаскированные ключи в чат, логи или SKILL.md.",
            "Разделяй секреты по средам dev / staging / prod.",
        ],
    },
    "fastapi-service-arch": {
        "title": "Чистая архитектура FastAPI + SQLite",
        "description": (
            "Build clean FastAPI REST APIs with Pydantic v2 validation, structured errors, "
            "SQLite WAL persistence, and typed pytest endpoints."
        ),
        "keywords": ["fastapi", "api", "pydantic", "rest", "backend", "uvicorn", "бэкенд"],
        "goal": "Спроектировать и собрать надёжный FastAPI-сервис с валидацией и тестами.",
        "steps": [
            "Раздели слои: `schemas.py` (Pydantic модели), `store.py` (SQLite WAL), `routes.py` (тонкие хендлеры).",
            "Добавь явный `/health` эндпоинт и единый обработчик ошибок с HTTP-кодами 4xx/5xx.",
            "Не храни секреты в коде — считывай через переменные окружения / `vault_secrets`.",
            "Покрой эндпоинты тестами через `TestClient` (успех, 422 валидация, 404).",
        ],
        "rules": [
            "Все SQL-запросы только параметризованные.",
            "Не блокируй async loop тяжёлыми синхронными вызовами.",
        ],
    },
    "react-ui-clean": {
        "title": "Чистый React/TS UI без слопа",
        "description": (
            "Design and refactor React and TypeScript interfaces with clear visual hierarchy, "
            "real error/empty/loading states, keyboard focus, and zero generic AI slop."
        ),
        "keywords": ["react", "tsx", "jsx", "frontend", "component", "ui", "дизайн", "компонент"],
        "goal": "Собрать отзывчивый React-интерфейс с честными состояниями и доступностью.",
        "steps": [
            "Определи главное действие экрана и убери лишние рекламные/декоративные баннеры.",
            "Реализуй три обязательных состояния каждого запроса: loading, error + Retry, empty.",
            "Используй семантические `<button>`/`<label>` и видимый `:focus-visible`.",
            "Прогони результат через `design_unslop(action='audit')` до финального ответа.",
        ],
        "rules": [
            "Не используй `<div onClick>` без `role` и `tabIndex`.",
            "Никаких выдуманных KPI-заглушек и Lorem ipsum.",
        ],
    },
    "sqlite-fts5-search": {
        "title": "Локальный полнотекстовый поиск SQLite FTS5",
        "description": (
            "Implement fast local full-text search with SQLite WAL + FTS5, unicode61 tokenizer, "
            "prefix matching, and BM25 ranking in pure Python stdlib."
        ),
        "keywords": ["sqlite", "fts5", "search", "bm25", "поиск", "база", "индекс"],
        "goal": "Построить быстрый оффлайн-поиск по документам и заметкам на SQLite FTS5.",
        "steps": [
            "Включи `PRAGMA journal_mode=WAL; PRAGMA synchronous=NORMAL;` при открытии БД.",
            "Создай виртуальную таблицу `CREATE VIRTUAL TABLE docs_fts USING fts5(title, body, tokenize='unicode61')`.",
            "Экранируй спецсимволы запроса пользователя перед `MATCH`, поддержи префиксный поиск `term*`.",
            "Сортируй выдачу по `bm25(docs_fts)` и возвращай сниппеты с подсветкой совпадений.",
        ],
        "rules": [
            "Проверяй доступность FTS5 в сборке SQLite и держи fallback на LIKE при необходимости.",
        ],
    },
    "ci-release-pipeline": {
        "title": "CI/CD и проверка релизов",
        "description": (
            "Configure GitHub Actions CI workflows, pytest matrix, license/secret checks, "
            "and reproducible release packaging."
        ),
        "keywords": ["ci", "cd", "github", "actions", "release", "pipeline", "тесты", "сборка"],
        "goal": "Автоматизировать тестирование, аудит секретов/лицензий и сборку релиза.",
        "steps": [
            "Добавь прогон `pytest`, линтера и контрактных проверок на каждый push и PR.",
            "Включи статическую проверку утечек секретов и валидацию файлов лицензий (`LICENSES/`).",
            "Кэшируй зависимости корректно и фиксируй версии инструментов.",
        ],
        "rules": [
            "Никаких токенов в открытых логах CI и никаких небезопасных `pull_request_target` с checkout PR-кода.",
        ],
    },
    "cli-tool-craft": {
        "title": "Проектирование удобных CLI-инструментов",
        "description": (
            "Design predictable command-line tools in Python with argparse subcommands, "
            "--json output mode, meaningful exit codes, and clean stdin/stdout handling."
        ),
        "keywords": ["cli", "argparse", "terminal", "command", "tool", "консоль"],
        "goal": "Сделать понятную CLI-утилиту для людей и автоматических скриптов.",
        "steps": [
            "Выдели чёткие подкоманды, единый флаг `--json` для машинного вывода и `--help` с примерами.",
            "Ошибки пиши в `stderr` и возвращай ненулевой код возврата (2 для аргументов, 1 для сбоев).",
            "Поддержи чтение из файла и из `stdin` (`-`) без скрытых интерактивных промптов.",
        ],
        "rules": [
            "Не мешай прогресс-лог и полезный результат в один поток stdout.",
        ],
    },
    "docker-hardening": {
        "title": "Безопасный Dockerfile и Compose",
        "description": (
            "Build slim multi-stage Docker images running as non-root user with pinned base tags, "
            "healthchecks, and zero baked-in secrets."
        ),
        "keywords": ["docker", "dockerfile", "compose", "container", "докер", "контейнер"],
        "goal": "Собрать компактный и безопасный контейнер для запуска сервиса.",
        "steps": [
            "Используй multi-stage сборку и минимальный базовый образ с фиксированной версией.",
            "Добавь непривилегированного пользователя (`USER appuser`) и `HEALTHCHECK`.",
            "Передавай секреты только через runtime environment/secrets, а не через `ARG`/`ENV` в образе.",
        ],
        "rules": [
            "Добавь `.dockerignore` (исключи `.git`, `.venv`, `.env`, `tests`).",
        ],
    },
    "playwright-e2e-flows": {
        "title": "Стабильные E2E тесты в Playwright",
        "description": (
            "Write flake-free browser end-to-end tests using semantic locators, "
            "web-first assertions, and isolated browser contexts."
        ),
        "keywords": ["playwright", "e2e", "browser", "selenium", "браузер", "тестирование"],
        "goal": "Покрыть ключевые пользовательские сценарии стабильными автотестами браузера.",
        "steps": [
            "Выбирай локаторы по ролям и доступным именам (`getByRole`, `getByLabel`) вместо хрупких CSS-путей.",
            "Заменяй `sleep()` на web-first ожидания (`expect(locator).toBeVisible()`).",
            "Изолируй состояние между тестами через свежий контекст/фикстуру.",
        ],
        "rules": [
            "Не привязывай тесты к случайным текстовым эмодзи или внутренним ID стилей.",
        ],
    },
}


def _tokenize_intent(text: str) -> list[str]:
    low = str(text or "").lower()
    raw_tokens = _TOKEN_RE.findall(low)
    expanded: list[str] = list(raw_tokens)
    for stem, extra in _INTENT_EXPANSIONS.items():
        if stem in low:
            expanded.extend(extra)
    seen: set[str] = set()
    uniq: list[str] = []
    for tok in expanded:
        if tok not in seen:
            seen.add(tok)
            uniq.append(tok)
    return uniq


def find_skills_for_task(
    task_description: str,
    *,
    top_k: int = 6,
    include_blueprints: bool = True,
) -> dict[str, Any]:
    """Подобрать подходящие установленные навыки и готовые рецепты под задачу."""
    query = str(task_description or "").strip()
    if not query:
        return {"ok": False, "error": "Опишите задачу, для которой нужно подобрать навык.", "installed": [], "blueprints": []}

    tokens = _tokenize_intent(query)
    low_q = query.lower()

    reg = _registry()
    all_skills = reg.list_skills()
    # Обратная мапа RU-ключей -> skill
    skill_ru: dict[str, list[str]] = {}
    for kw, names in _RU_KEYWORDS.items():
        for nm in names:
            skill_ru.setdefault(nm, []).append(kw)

    scored_installed: list[dict[str, Any]] = []
    for s in all_skills:
        name = str(s.get("name") or "")
        desc = str(s.get("description") or "")
        title = str(s.get("title") or "")
        hay_name = name.lower()
        hay_desc = f"{title} {desc}".lower()
        ru_kws = skill_ru.get(name, [])

        score = 0
        matched: list[str] = []
        if hay_name in low_q:
            score += 18
            matched.append(name)
        for kw in ru_kws:
            if kw in low_q:
                score += 8
                matched.append(kw)
        for tok in tokens:
            if tok in hay_name.split("-"):
                score += 7
                matched.append(tok)
            elif len(tok) >= 3 and tok in hay_name:
                score += 4
                matched.append(tok)
            elif len(tok) >= 3 and tok in hay_desc:
                score += 3
                matched.append(tok)
        if score >= 4:
            scored_installed.append({
                "name": name,
                "title": title or name,
                "description": desc,
                "category": s.get("category_label") or "",
                "score": score,
                "matched": sorted(set(matched))[:6],
                "source": "installed",
            })

    scored_installed.sort(key=lambda x: (-x["score"], x["name"]))
    k_lim = max(1, min(15, int(top_k or 6)))
    top_installed = scored_installed[:k_lim]

    installed_names = {s["name"] for s in all_skills}
    top_blueprints: list[dict[str, Any]] = []
    if include_blueprints:
        scored_bp: list[dict[str, Any]] = []
        for slug, bp in INSTALLABLE_BLUEPRINTS.items():
            bp_kws = [str(w).lower() for w in bp.get("keywords", [])]
            bp_desc = str(bp.get("description") or "").lower()
            score = 0
            matched = []
            for tok in tokens:
                if tok in bp_kws or tok in slug:
                    score += 8
                    matched.append(tok)
                elif len(tok) >= 3 and tok in bp_desc:
                    score += 3
                    matched.append(tok)
            if score >= 6:
                scored_bp.append({
                    "slug": slug,
                    "title": bp["title"],
                    "description": bp["description"],
                    "score": score,
                    "already_installed": slug in installed_names,
                    "matched": sorted(set(matched))[:6],
                    "source": "blueprint",
                })
        scored_bp.sort(key=lambda x: (-x["score"], x["slug"]))
        top_blueprints = scored_bp[:k_lim]

    return {
        "ok": True,
        "query": query,
        "tokens": tokens[:12],
        "installed": top_installed,
        "blueprints": top_blueprints,
    }


def _synthesize_fallback_skill(query: str, forge: SkillForge) -> tuple[bool, str, str]:
    """Если готового рецепта нет — собрать чистый рабочий навык напрямую из задачи."""
    words = [w for w in re.findall(r"[A-Za-z0-9]+", query.lower()) if len(w) >= 2]
    if not words:
        # Транслитерация основных кириллических букв для slug
        tr = {
            "а": "a", "б": "b", "в": "v", "г": "g", "д": "d", "е": "e", "ё": "e",
            "ж": "zh", "з": "z", "и": "i", "й": "y", "к": "k", "л": "l", "м": "m",
            "н": "n", "о": "o", "п": "p", "р": "r", "с": "s", "т": "t", "у": "u",
            "ф": "f", "х": "h", "ц": "ts", "ч": "ch", "ш": "sh", "щ": "sch",
            "ы": "y", "э": "e", "ю": "yu", "я": "ya",
        }
        lat = "".join(tr.get(c, c if c.isalnum() else "-") for c in query.lower())
        words = [w for w in lat.split("-") if len(w) >= 2][:4]
    slug = normalize_skill_slug("-".join(words[:4]) or "custom-task-skill")
    steps = [
        f"Проанализируй входные данные и контекст задачи: «{query[:140]}».",
        "Подбери подходящие инструменты из REGISTRY (files/code_review/appgen/vault_secrets/cad_model_3d).",
        "Выполни задачу поэтапно с проверкой результата тестами или статическим аудитом.",
        "Зафиксируй итоговый результат и следующие шаги без лишних шаблонных допущений.",
    ]
    return forge.save_skill(
        slug,
        goal=f"Выполнение повторяющейся задачи: {query[:160]}",
        steps=steps,
        description=f"Пользовательский автонавык для задачи: {query[:160]}",
        rules=["Все действия с записью/запуском подтверждать пользователем."],
    )


def find_and_install_skill(
    task_description: str,
    *,
    skills_dir: str | Path | None = None,
    prefer_blueprint: bool = True,
) -> dict[str, Any]:
    """Найти подходящий навык под задачу; если нужно — сразу установить/собрать и активировать."""
    res = find_skills_for_task(task_description, top_k=5, include_blueprints=True)
    if not res.get("ok"):
        return res

    forge = SkillForge(skills_dir=skills_dir)
    bps = res.get("blueprints") or []
    if prefer_blueprint and bps:
        top_bp = bps[0]
        slug = top_bp["slug"]
        if not top_bp.get("already_installed"):
            bp_data = INSTALLABLE_BLUEPRINTS[slug]
            ok, path_saved, msg = forge.save_skill(
                slug,
                goal=bp_data["goal"],
                steps=bp_data["steps"],
                description=bp_data["description"],
                rules=bp_data.get("rules") or [],
            )
            if ok:
                reload_registry()
            return {
                "ok": ok,
                "mode": "installed_blueprint",
                "slug": slug,
                "path": path_saved,
                "message": msg,
                "also_matched_installed": res.get("installed") or [],
            }

    # Если уже есть уверенно совпадающий установленный навык (score >= 12)
    inst = res.get("installed") or []
    if inst and inst[0]["score"] >= 12:
        best = inst[0]
        return {
            "ok": True,
            "mode": "already_installed",
            "slug": best["name"],
            "description": best["description"],
            "score": best["score"],
            "installed_candidates": inst,
        }

    # Иначе синтезируем новый специализированный навык под задачу пользователя
    ok, path_saved, msg = _synthesize_fallback_skill(task_description, forge)
    if ok:
        reload_registry()
    return {
        "ok": ok,
        "mode": "synthesized",
        "path": path_saved,
        "message": msg,
        "installed_candidates": inst,
    }

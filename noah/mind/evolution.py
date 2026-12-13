"""Движок саморазвития Ноя.

Поддерживает:
  • управление режимом самоанализа («включи/выключи саморазвитие» и API);
  • цикл самоанализа: сбор фактов → модель (роль selfdev) →
    отчёт с датой → уроки в память → идеи в бэклог;
  • бэклог улучшений со статусами (новая/одобрена/отклонена/сделана);
  • предложения (proposals) в профильном каталоге Mind (legacy для default): код саморазвитием
    не перезаписывается автоматически, каждое изменение проверяется
    Надзирателем и утверждается пользователем.

Ничего не бросает при недоступности модели, формируя сводку по фактам.
"""
from __future__ import annotations

import ast
import datetime as _dt
import hashlib
import json
import re
import shutil
import sqlite3
import stat
import threading
import time
import uuid
from pathlib import Path
from typing import Callable

import noah.atomic_io as atomic_io
from noah.selfdev_protocol import normalise_identifier
from noah.selfdev_paths import (
    AliasVerificationError,
    PROTECTED_SELFDEV_PATHS,
    is_protected_selfdev_path,
    normalise_selfdev_path,
    resolve_selfdev_target,
)

try:                                    # журнал Ной — не критичен
    from noah.journal import log as _jlog
except Exception:                       # pragma: no cover — песочница/тесты
    def _jlog(*a, **k):
        pass

_STATUSES = ("новая", "одобрена", "отклонена", "сделана")
_USAGE_TIME_BUCKETS = frozenset({"morning", "afternoon", "evening", "night"})
_USAGE_MAX_ITEMS = 20
_USAGE_MAX_USES = 1_000_000_000
_USAGE_MAX_SECONDS = 365 * 24 * 60 * 60
_CJK_RE = re.compile(r"[\u4e00-\u9fff\u3400-\u4dbf\uf900-\ufaff\u3040-\u30ff\uac00-\ud7af]+")


def _has_bad_lang(text: str) -> bool:
    s = str(text or "")
    if not s.strip():
        return False
    if _CJK_RE.search(s):
        return True
    cyr = len(re.findall(r"[а-яА-ЯёЁ]", s))
    lat = len(re.findall(r"[A-Za-z]", s))
    return cyr < 8 and lat >= 25


def _iso(ts: float) -> str:
    return _dt.datetime.fromtimestamp(ts).strftime("%d.%m.%Y %H:%M")


class EvolutionEngine:
    """Саморазвитие Ной: циклы самоанализа, летопись, бэклог идей, proposals."""

    def __init__(self, mind_dir: str | Path, knowledge=None, brain=None,
                 cfg: dict | None = None, version: str = "",
                 base_dir: str | Path | None = None,
                 usage_provider: Callable[..., list[dict]] | None = None,
                 usage_patterns_enabled: bool = False,
                 brain_local_only: bool = False):
        self.dir = Path(mind_dir)
        self.dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.dir = self.dir.resolve(strict=True)
        self.reviews_dir = self.dir / "reviews"
        self.proposals_dir = self.dir / "proposals"
        self.checkpoints_dir = self.dir / "checkpoints"
        for private_dir in (self.reviews_dir, self.proposals_dir, self.checkpoints_dir):
            private_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
            if private_dir.is_symlink() or private_dir.resolve(strict=True) != private_dir:
                raise ValueError(f"Mind private directory must not be a symlink: {private_dir}")
        self.knowledge = knowledge
        self._brain = brain                      # callable(system, user) -> str|None
        self._brain_local_only = bool(brain_local_only)
        self._cfg = dict(cfg or {})
        usage_cfg = self._cfg.get("usage_patterns") or {}
        try:
            retention_days = int(usage_cfg.get("retention_days", 90) or 90)
        except (TypeError, ValueError, OverflowError):
            retention_days = 90
        self._usage_retention_days = max(7, min(365, retention_days))
        self._usage_patterns_enabled = bool(usage_patterns_enabled)
        self._usage_provider = usage_provider if self._usage_patterns_enabled else None
        self.version = str(version or "")
        self.base_dir = Path(base_dir) if base_dir else None
        self.recovery = UpdateRecovery(self)
        self._busy = threading.Lock()            # один самоанализ за раз
        self._state_lock = threading.RLock()
        self._last_user_activity = 0.0           # когда пользователь последний раз писал в чат
        for database_name in (
            "ideas.db", "ideas.db-wal", "ideas.db-shm", "ideas.db-journal",
        ):
            database_path = self._resolve_private_target(database_name)
            try:
                database_info = database_path.lstat()
            except FileNotFoundError:
                continue
            if (
                not stat.S_ISREG(database_info.st_mode)
                or database_info.st_nlink != 1
            ):
                raise PermissionError(
                    f"Mind database path must be a private regular file: {database_path}"
                )
        ideas_db = self._resolve_private_target("ideas.db")
        self._ideas_conn = sqlite3.connect(str(ideas_db),
                                           timeout=10, check_same_thread=False)
        self._ideas_conn.execute("""
            CREATE TABLE IF NOT EXISTS ideas (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT NOT NULL,
                detail TEXT NOT NULL DEFAULT '',
                origin TEXT NOT NULL DEFAULT 'самоанализ',
                status TEXT NOT NULL DEFAULT 'новая',
                priority INTEGER NOT NULL DEFAULT 1,
                created REAL NOT NULL,
                decided REAL,
                note TEXT NOT NULL DEFAULT ''
            )""")
        self._ideas_conn.commit()
        self._prune_usage_reflections()

    # ------------------------------------------------------------------ состояние
    def _state_path(self) -> Path:
        return self.dir / "evolution_state.json"

    def _resolve_private_target(self, value: object) -> Path:
        """Resolve a Mind data path without allowing protected-code aliases."""
        project_root = (
            self.base_dir or Path(__file__).resolve().parent.parent.parent
        ).resolve()
        target, _relative = resolve_selfdev_target(
            self.dir, value, protected_root=project_root,
        )
        return target

    def _load_state(self) -> dict:
        with self._state_lock:
            try:
                state_path = self._resolve_private_target("evolution_state.json")
                return json.loads(state_path.read_text(encoding="utf-8"))
            except Exception:
                return {}

    def _save_state(self, state: dict) -> None:
        with self._state_lock:
            try:
                state_path = self._resolve_private_target("evolution_state.json")
            except (TypeError, ValueError, PermissionError):
                return
            payload = json.dumps(state, ensure_ascii=False, indent=1)
            try:
                atomic_io.atomic_write_text(state_path, payload, encoding="utf-8")
            except Exception as exc:
                # Never fall back to an in-place write after an atomic failure:
                # it could follow a raced symlink or mutate a hardlink alias.
                _jlog("разум", "state_write_error", detail=f"{type(exc).__name__}: {exc}", level="e")

    def set_evolve(self, on: bool) -> dict:
        with self._state_lock:
            st = self._load_state()
            st["evolve"] = bool(on)
            st.setdefault("interval_min", int(self._cfg.get("evolve_interval_min", 60)))
            st.setdefault("cycles", 0)
            self._save_state(st)
        _jlog("разум", "evolve_switch", detail="включено" if on else "выключено")
        return st

    def evolve_enabled(self) -> bool:
        return bool(self._load_state().get("evolve", False))

    # ------------------------------------------------------------------ факты
    def _prune_usage_reflections(self) -> None:
        if self.knowledge is None:
            return
        try:
            prune = getattr(self.knowledge, "prune_usage_reflections", None)
            if callable(prune):
                prune(self._usage_retention_days)
        except Exception:
            pass

    def configure_usage_patterns(
        self,
        *,
        enabled: bool,
        retention_days: int,
        usage_provider: Callable[..., list[dict]] | None,
    ) -> None:
        """Apply opt-in and retention changes without rebuilding the Mind."""
        try:
            days = max(7, min(365, int(retention_days)))
        except (TypeError, ValueError, OverflowError):
            days = 90
        enabled = bool(enabled)
        with self._state_lock:
            self._usage_retention_days = days
            usage_cfg = self._cfg.get("usage_patterns")
            if not isinstance(usage_cfg, dict):
                usage_cfg = {}
                self._cfg["usage_patterns"] = usage_cfg
            usage_cfg.update({
                "enabled": enabled,
                "retention_days": days,
            })
            if enabled:
                self._usage_provider = usage_provider
                self._usage_patterns_enabled = True
            else:
                self._usage_patterns_enabled = False
                self._usage_provider = None
        self._prune_usage_reflections()

    def _collect_usage_patterns(self) -> list[dict] | None:
        """Получить только ограниченные, повторно проверенные агрегаты по opt-in."""
        if not self._usage_patterns_enabled or self._usage_provider is None:
            return None
        try:
            rows = self._usage_provider(limit=_USAGE_MAX_ITEMS)
        except Exception:
            return None
        if not isinstance(rows, list):
            return None

        safe_items: dict[tuple[str, str, str], dict] = {}
        for row in rows[:_USAGE_MAX_ITEMS]:
            if not isinstance(row, dict):
                continue
            source = row.get("source")
            bucket = row.get("time_bucket")
            if (not isinstance(source, str)
                    or source not in ("noah_function", "os_app")
                    or not isinstance(bucket, str)
                    or bucket not in _USAGE_TIME_BUCKETS):
                continue
            try:
                subject_id = normalise_identifier(
                    row.get("subject_id"), source=source,
                )
            except (TypeError, ValueError):
                continue
            uses = row.get("uses")
            active_seconds = row.get("active_seconds")
            days = row.get("days")
            if (type(uses) is not int or not 0 <= uses <= _USAGE_MAX_USES
                    or type(active_seconds) is not int
                    or not 0 <= active_seconds <= _USAGE_MAX_SECONDS
                    or type(days) is not int or not 1 <= days <= 365
                    or (source == "noah_function" and active_seconds != 0)
                    or (uses == 0 and active_seconds == 0)):
                continue
            key = (source, subject_id, bucket)
            current = safe_items.get(key)
            if current is None:
                safe_items[key] = {
                    "source": source,
                    "subject_id": subject_id,
                    "time_bucket": bucket,
                    "uses": uses,
                    "active_seconds": active_seconds,
                    "days": days,
                }
            else:
                current["uses"] = min(_USAGE_MAX_USES, current["uses"] + uses)
                current["active_seconds"] = min(
                    _USAGE_MAX_SECONDS,
                    current["active_seconds"] + active_seconds,
                )
                current["days"] = max(current["days"], days)
        return list(safe_items.values())[:_USAGE_MAX_ITEMS]

    def collect_facts(self) -> dict:
        """Сбор диагностических фактов о состоянии проекта и окружения."""
        self._prune_usage_reflections()
        facts: dict = {
            "version": self.version,
            "time": _dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        }
        # размер кода
        if self.base_dir is not None:
            try:
                py = list((self.base_dir / "noah").rglob("*.py"))
                facts["python_files"] = len([p for p in py
                                             if "__pycache__" not in p.parts])
            except Exception:
                pass
        # журнал: сколько ошибок в хвосте (живой файл, не трогаем)
        for cand in (self.dir.parent / "journal.log", self.dir / "journal.log"):
            try:
                if cand.is_file():
                    tail = cand.read_text(encoding="utf-8", errors="ignore")[-200000:]
                    lines = tail.splitlines()
                    errs = [ln for ln in lines
                            if " ERROR " in ln or " CRITICAL " in ln]
                    facts["journal_errors_tail"] = len(errs)
                    facts["journal_last_error"] = errs[-1][:200] if errs else ""
                    break
            except Exception:
                pass
        # память и идеи
        try:
            if self.knowledge is not None:
                facts["memory"] = self.knowledge.stats()
        except Exception:
            pass
        try:
            facts["ideas"] = self.ideas_stats()
        except Exception:
            pass
        # Агрегаты пользовательской активности доступны только при явном opt-in.
        # Внутри сохраняются лишь ID, грубая временная корзина и счётчики.
        usage_patterns = self._collect_usage_patterns()
        if usage_patterns is not None:
            facts["usage_patterns"] = usage_patterns
        # пульс задач (если рядом лежит selfdev_heartbeat.json)
        hb = self.dir.parent / "selfdev_heartbeat.json"
        try:
            if hb.is_file():
                facts["heartbeat"] = json.loads(
                    hb.read_text(encoding="utf-8")).get("beats")
        except Exception:
            pass
        # NeMo Compass: диагностика повторяющихся сбоев трейсов
        try:
            from noah.helix.traces import run_compass_analysis
            comp = run_compass_analysis(data_dir=self.dir.parent, persist=False, limit=120)
            if comp.get("traces_analyzed", 0) > 0:
                facts["compass"] = {
                    "traces": comp.get("traces_analyzed", 0),
                    "insights": [i.get("title", "") for i in (comp.get("insights") or [])[:4]],
                }
        except Exception:
            pass
        return facts

    @staticmethod
    def _redact_usage_identifiers(text: str, items: list[dict]) -> str:
        """Не переносить буквальные IDs из телеметрии в долговечные выводы."""
        result = str(text or "")
        tokens: list[tuple[str, str]] = []
        for item in items:
            if not isinstance(item, dict):
                continue
            identifier = str(item.get("subject_id") or "").strip()
            if not identifier:
                continue
            replacement = (
                "функция Noah" if item.get("source") == "noah_function"
                else "приложение"
            )
            variants = {identifier}
            if item.get("source") == "os_app" and "." in identifier:
                stem = identifier.rsplit(".", 1)[0]
                if stem:
                    variants.add(stem)
            tokens.extend((token, replacement) for token in variants)
        for token, replacement in sorted(tokens, key=lambda pair: len(pair[0]), reverse=True):
            result = re.sub(
                rf"(?<!\w){re.escape(token)}(?!\w)",
                replacement,
                result,
                flags=re.IGNORECASE,
            )
        return result

    def _facts_text(self, facts: dict, lessons: list[str], *,
                    include_usage_patterns: bool = False) -> str:
        lines = ["ФАКТЫ О СОСТОЯНИИ НОЙ (реальные показатели):"]
        if facts.get("version"):
            lines.append(f"- Версия: {facts['version']}")
        if facts.get("time"):
            lines.append(f"- Текущее время: {facts['time']}")
        if "python_files" in facts:
            lines.append(
                f"- Модулей кода в проекте (размер кодовой базы, не показатель активности): "
                f"{facts['python_files']}"
            )
        if "journal_errors_tail" in facts:
            errs = int(facts.get("journal_errors_tail") or 0)
            lines.append(f"- Ошибок в свежей части журнала: {errs}")
            if errs and facts.get("journal_last_error"):
                lines.append(f"- Последняя ошибка журнала: {facts['journal_last_error']}")
        if isinstance(facts.get("memory"), dict):
            mem = facts["memory"]
            lines.append(
                f"- Память: заметок {mem.get('notes', mem.get('total', 0))}, "
                f"тем {mem.get('topics', 0)}"
            )
        if isinstance(facts.get("ideas"), dict):
            id_st = facts["ideas"]
            lines.append(
                f"- Идеи развития: всего {id_st.get('total', 0)}, "
                f"новых {id_st.get('pending', id_st.get('new', 0))}"
            )
        if "heartbeat" in facts:
            lines.append(f"- Циклов пульса системы: {facts['heartbeat']}")
        if isinstance(facts.get("compass"), dict):
            cp = facts["compass"]
            ins = cp.get("insights") or []
            lines.append(
                f"- NeMo Compass: трейсов={cp.get('traces', 0)}, "
                f"устойчивых инсайтов={len(ins)}"
                + (f" ({'; '.join(ins)})" if ins else "")
            )
        if include_usage_patterns and isinstance(facts.get("usage_patterns"), list):
            items = facts["usage_patterns"]
            lines.append(
                "- Opt-in агрегаты использования ПК (только локальная обработка; "
                "ID, грубая временная корзина, число использований и активное время; "
                "без содержимого действий):"
            )
            if not items:
                lines.append("  - За срок хранения пока нет агрегированных наблюдений.")
            bucket_names = {
                "morning": "утро", "afternoon": "день",
                "evening": "вечер", "night": "ночь",
            }
            for item in items[:_USAGE_MAX_ITEMS]:
                bucket = bucket_names.get(item.get("time_bucket"), "")
                days = int(item.get("days", 0) or 0)
                uses = int(item.get("uses", 0) or 0)
                if item.get("source") == "noah_function":
                    lines.append(
                        f"  - Функция Noah {item.get('subject_id')}: {uses} использований, "
                        f"{days} дн., чаще: {bucket}."
                    )
                elif item.get("source") == "os_app":
                    seconds = int(item.get("active_seconds", 0) or 0)
                    lines.append(
                        f"  - Приложение {item.get('subject_id')}: "
                        f"активно {seconds} сек., запусков {uses}, "
                        f"{days} дн., чаще: {bucket}."
                    )
        if lessons:
            lines.append("Последние уроки из памяти:")
            lines += [f"- {l}" for l in lessons[:8]]
        return "\n".join(lines)

    # ------------------------------------------------------------------ цикл
    def review_now(self, trigger: str = "пользователь", background: bool = True) -> str:
        """Запустить самоанализ. По умолчанию — в фоне, не блокируя чат."""
        if self._busy.locked():
            return "Самоанализ уже идёт — подождите немного, потом скажите «что ты надумал»."
        if background:
            threading.Thread(target=self._run_cycle_safe, args=(trigger,), daemon=True,
                             name="noah-mind-review").start()
            return ("Принято — провожу самоанализ. Это займёт минуту: "
                    "потом скажите «что ты надумал», отчёт сохранится в памяти.")
        return self._run_cycle_safe(trigger)

    def _run_cycle_safe(self, trigger: str = "пользователь") -> str:
        try:
            with self._busy:
                return self._cycle(trigger)
        except Exception as exc:                     # noqa: BLE001 — не падаем
            _jlog("разум", "review_error",
                  detail=f"{type(exc).__name__}: {exc}", level="e")
            return "Самоанализ сорвался (ошибка записана в журнал)."

    def _cycle(self, trigger: str) -> str:
        facts = self.collect_facts()
        lessons: list[str] = []
        try:
            if self.knowledge is not None:
                lessons = [n["content"] for n in
                           self.knowledge.notes(kind="урок", limit=8)]
        except Exception:
            pass

        report_body = ""
        new_lessons: list[str] = []
        new_ideas: list[tuple[str, str]] = []
        usage_items = facts.get("usage_patterns")
        use_usage_patterns = bool(
            self._usage_patterns_enabled
            and self._brain_local_only
            and self._brain is not None
            and isinstance(usage_items, list)
            and usage_items
        )
        if self._brain is not None:
            system = (
                "Ты — внутренний наблюдатель Ной. Тебе дают реальные показатели "
                "состояния системы (ошибки журнала, память, идеи, циклы пульса). "
                "Размер кодовой базы (модулей кода) — это просто архитектура, "
                "НЕ оценивай его как «низкую или высокую активность». "
                "ВАЖНО: ОТВЕЧАЙ СТРОГО ТОЛЬКО НА РУССКОМ ЯЗЫКЕ (кириллицей). "
                "Запрещены любые китайские иероглифы, английские фразы, разметка и код.\n"
                "Ответь СТРОГО строками вида:\n"
                "ВЫВОД: <1–2 законченных предложения на русском языке по существу состояния системы>\n"
                "УРОК: <что учесть на будущее, на русском>\n"
                "ИДЕЯ: <конкретное улучшение на русском | детали на русском>\n"
                "Максимум 3 УРОКА и 3 ИДЕИ."
            )
            if use_usage_patterns:
                system += (
                    "\nСтатистика активности дана только для локальной обработки. "
                    "Используй её исключительно для обобщённых улучшений Noah; не "
                    "делай выводов о личности или частной жизни пользователя. Не "
                    "повторяй названия приложений, ID функций, счётчики и длительности "
                    "в выводе, уроках или идеях."
                )
            facts_prompt = self._facts_text(
                facts, lessons, include_usage_patterns=use_usage_patterns,
            )
            try:
                if use_usage_patterns:
                    report_body = str(self._brain(
                        system, facts_prompt, local_only=True,
                    ) or "")
                else:
                    report_body = str(self._brain(system, facts_prompt) or "")
            except Exception as exc:
                report_body = ""
                _jlog("разум", "brain_error",
                      detail=f"{type(exc).__name__}: {exc}", level="e")
            if report_body and _has_bad_lang(report_body):
                try:
                    correction_system = (
                        "Перепиши и переведи следующий отчёт СТРОГО НА РУССКИЙ ЯЗЫК "
                        "(только кириллица, сохраняя строки ВЫВОД:, УРОК:, ИДЕЯ: и формат `название | детали`). "
                        "Ни одного китайского иероглифа и английских фраз быть не должно."
                    )
                    if use_usage_patterns:
                        correction_system += (
                            " Не воспроизводи названия приложений, ID функций, "
                            "счётчики или длительности."
                        )
                        fixed = str(self._brain(
                            correction_system, report_body, local_only=True,
                        ) or "")
                    else:
                        fixed = str(self._brain(correction_system, report_body) or "")
                    if fixed and not _has_bad_lang(fixed):
                        report_body = fixed
                    else:
                        report_body = _CJK_RE.sub("", fixed or report_body).strip()
                except Exception:
                    report_body = _CJK_RE.sub("", report_body).strip()
            if report_body and _has_bad_lang(report_body):
                report_body = (
                    "ВЫВОД: система работает штатно; проверка выполнена по локальным метрикам "
                    f"(ошибок в хвосте журнала: {facts.get('journal_errors_tail', 0)}, "
                    f"заметок памяти: {(facts.get('memory') or {}).get('notes', 0)})."
                )
            if use_usage_patterns:
                report_body = self._redact_usage_identifiers(report_body, usage_items)
            for raw in report_body.splitlines():
                line = _CJK_RE.sub("", raw).strip()
                if not line:
                    continue
                if line.upper().startswith("УРОК:"):
                    val = line[5:].strip()[:300]
                    if val and re.search(r"[а-яА-ЯёЁ]", val):
                        new_lessons.append(val)
                elif line.upper().startswith("ИДЕЯ:"):
                    rest = line[5:].strip()[:400]
                    title, _, detail = rest.partition("|")
                    if re.search(r"[а-яА-ЯёЁ]", rest):
                        new_ideas.append((title.strip()[:120] or "Идея",
                                          detail.strip()[:400]))
        if not report_body:
            report_body = ("ВЫВОД: мозг недоступен — собраны только факты, "
                           "размышление будет в следующий раз, когда мозг ответит.")

        if use_usage_patterns and not self._usage_patterns_enabled:
            # Consent may be revoked while a local model is working. Do not
            # persist a result derived from the previously collected aggregates.
            return "Согласие на учет активности отключено; вывод цикла не сохранен."

        # В архиве оставляем только факт обработки агрегатов, но не копируем
        # идентификаторы и ряды usage за пределы БД со сроком хранения.
        archived_facts = dict(facts)
        if isinstance(archived_facts.get("usage_patterns"), list):
            archived_facts["usage_patterns"] = {
                "included_in_local_only_request": use_usage_patterns,
                "details_archived": False,
            }
        # отчёт с датой в файл (летопись на диске)
        now = time.time()
        stamp = _dt.datetime.fromtimestamp(now).strftime("%Y-%m-%d_%H%M%S")
        archived_report_body = report_body
        if use_usage_patterns:
            # Общая папка reviews не является профильно-изолированной.
            # Подробный ответ уже сохранится ниже в профильной летописи знаний.
            archived_report_body = (
                "ВЫВОД: выполнен локальный самоанализ с профильно-изолированными "
                "агрегатами; подробности находятся в летописи активного профиля."
            )
        try:
            path = self._resolve_private_target(f"reviews/{stamp}.md")
        except (OSError, RuntimeError, TypeError, ValueError):
            path = None
        if path is not None:
            atomic_io.atomic_write_text(
                path,
                f"# Самоанализ Ной — {stamp}\n\n- триггер: {trigger}\n"
                f"- версия: {self.version}\n\n## Факты\n```json\n"
                + json.dumps(archived_facts, ensure_ascii=False, indent=1)
                + "\n```\n\n## Размышление\n" + archived_report_body + "\n",
                encoding="utf-8",
            )
        self._prune_reviews()

        # Обычные уроки → долговременная память. Usage-инсайты остаются только
        # в профильно-изолированной reflection с тем же TTL, что и агрегаты.
        if not use_usage_patterns:
            for lesson in new_lessons:
                try:
                    if self.knowledge is not None:
                        self.knowledge.remember(lesson, topic="урок", kind="урок",
                                                importance=2, source="самоанализ")
                except Exception:
                    pass
        added_titles: list[str] = []
        for title, detail in new_ideas:
            if use_usage_patterns:
                # ideas.db is shared by Mind instances; keep usage-driven ideas
                # only in the active profile's reflection, never in that backlog.
                continue
            existed = False
            with self._state_lock:
                existed = bool(self._ideas_conn.execute(
                    "SELECT 1 FROM ideas WHERE LOWER(title) = LOWER(?) AND status IN ('новая', 'одобрена') LIMIT 1",
                    (str(title or "").strip()[:120],),
                ).fetchone())
            if not existed:
                iid = self.idea_add(title, detail, origin="самоанализ")
                if iid:
                    added_titles.append(str(title or "").strip()[:120])

        # Serialize the final consent check with the profile-scoped write. A
        # runtime opt-out that wins this lock prevents a late result from being
        # committed after the earlier post-inference check.
        try:
            if self.knowledge is not None:
                with self._state_lock:
                    if use_usage_patterns and not self._usage_patterns_enabled:
                        return "Согласие на учет активности отключено; вывод цикла не сохранен."
                    self.knowledge.add_reflection(
                        "usage_selfdev" if use_usage_patterns else "самоанализ",
                        f"Цикл саморазвития ({trigger})", report_body)
        except Exception:
            pass

        with self._state_lock:
            st = self._load_state()
            last_cons = float(st.get("last_consolidation", 0.0) or 0.0)
            if (self.knowledge is not None and not use_usage_patterns
                    and (now - last_cons) >= 12 * 3600):
                try:
                    from noah.mind.memory import MemoryConsolidator
                    MemoryConsolidator().consolidate(self.knowledge)
                    st["last_consolidation"] = now
                except Exception:
                    pass
            st["last_cycle"] = now
            st["cycles"] = int(st.get("cycles", 0)) + 1
            st["evolve"] = bool(st.get("evolve", False))
            st["last_new_ideas_count"] = len(added_titles)
            if added_titles:
                st["last_idea_title"] = added_titles[0]
            st.setdefault("interval_min", int(self._cfg.get("evolve_interval_min", 60)))
            is_night_trig = "ноч" in str(trigger or "").lower()
            if is_night_trig:
                st["night_cycles"] = int(st.get("night_cycles", 0)) + 1
                st["last_night_cycle"] = now
                st["last_mode"] = "night"
            else:
                st["background_cycles"] = int(st.get("background_cycles", 0)) + 1
                st["last_background_cycle"] = now
                st["last_mode"] = "background"
            self._save_state(st)
        _jlog("разум", "review_done",
              detail=f"режим: {st['last_mode']}, уроки: {len(new_lessons)}, идеи: {len(added_titles)}")
        return report_body

    def mark_user_activity(self, ts: float | None = None) -> None:
        """Отметить активность пользователя (чтобы фоновый анализ не мешал диалогу)."""
        self._last_user_activity = float(ts if ts is not None else time.time())

    def _is_night_hour(self, now: float | None = None) -> bool:
        """Проверить, попадает ли текущее время в вторичное ночное окно."""
        start_h = int(self._cfg.get("night_start_hour", 23)) % 24
        end_h = int(self._cfg.get("night_end_hour", 7)) % 24
        hour = _dt.datetime.fromtimestamp(now if now is not None else time.time()).hour
        if start_h == end_h:
            return False
        if start_h < end_h:
            return start_h <= hour < end_h
        return hour >= start_h or hour < end_h

    def _prune_reviews(self, keep: int | None = None) -> None:
        try:
            keep = int(keep or self._cfg.get("reviews_keep", 20))
            files = sorted(self.reviews_dir.glob("*.md"))
            for old in files[:-keep] if len(files) > keep else []:
                old.unlink(missing_ok=True)
        except Exception:
            pass

    def pulse(self, now: float | None = None, user_busy: bool = False) -> dict | None:
        """Пульс из TaskManager: приоритет — фоновый анализ, ночной — вторичный.

        1) background_first (по умолчанию): в приоритете регулярный фоновый
           самоанализ во время работы ПК (после небольшой паузы в диалоге).
           Если ПК остался включённым ночью, дополнительно проводится ночной
           вторичный цикл (не чаще раза за ночь).
        2) background_only: только фоновые циклы.
        3) night_only: только ночные циклы.
        """
        st = self._load_state()
        if not st.get("evolve", False):
            return None
        cur_ts = float(now if now is not None else time.time())
        mode = str(self._cfg.get("selfdev_mode", "background_first") or "background_first").strip().lower()
        idle_wait = max(0, int(self._cfg.get("idle_wait_sec", 180)))

        # Если пользователь прямо сейчас в диалоге — фоновый цикл мягко уступает ему GPU/CPU
        if user_busy or (self._last_user_activity > 0.0 and (cur_ts - self._last_user_activity) < idle_wait):
            return None

        # 1. Приоритет: фоновый анализ (работает днём/вечером, не зависит от ночного простоя)
        if mode in ("background_first", "background_only"):
            bg_min = self._cfg.get("background_interval_min") or st.get("interval_min") or self._cfg.get("evolve_interval_min", 60)
            interval = max(5, int(bg_min)) * 60
            last_bg = float(st.get("last_background_cycle") or st.get("last_cycle") or 0.0)
            if cur_ts - last_bg >= interval:
                text = self._run_cycle_safe("пульс-фон")
                st2 = self._load_state()
                return {
                    "mode": "background",
                    "cycles": int(st2.get("cycles", 0)),
                    "background_cycles": int(st2.get("background_cycles", 0)),
                    "new_ideas_count": int(st2.get("last_new_ideas_count", 0) or 0),
                    "latest_idea_title": str(st2.get("last_idea_title") or ""),
                    "text": text,
                }

        # 2. Вторичный режим: ночной анализ (дополнительный проход, если ПК не выключен)
        night_on = bool(self._cfg.get("night_secondary_enabled", True))
        if mode in ("background_first", "night_only") and (mode == "night_only" or night_on):
            if self._is_night_hour(cur_ts):
                last_night = float(st.get("last_night_cycle") or 0.0)
                if cur_ts - last_night >= 8 * 3600:
                    text = self._run_cycle_safe("ночь (вторичный)")
                    st2 = self._load_state()
                    return {
                        "mode": "night",
                        "cycles": int(st2.get("cycles", 0)),
                        "night_cycles": int(st2.get("night_cycles", 0)),
                        "new_ideas_count": int(st2.get("last_new_ideas_count", 0) or 0),
                        "latest_idea_title": str(st2.get("last_idea_title") or ""),
                        "text": text,
                    }
        return None

    # ------------------------------------------------------------------ идеи
    def _ideas_conn_check(self) -> None:
        self._ideas_conn.execute("SELECT 1")

    def idea_add(self, title: str, detail: str = "",
                 origin: str = "самоанализ", priority: int = 1) -> int:
        title = str(title or "").strip()[:120]
        if not title:
            return 0
        with self._state_lock:
            cur = self._ideas_conn.execute(
                "INSERT INTO ideas (title, detail, origin, status, priority, created) "
                "VALUES (?, ?, ?, 'новая', ?, ?)",
                (title, str(detail or "")[:400], str(origin)[:30],
                 max(0, min(2, int(priority or 1))), time.time()))
            self._ideas_conn.commit()
            return int(cur.lastrowid or 0)

    def ideas(self, status: str | None = None, limit: int = 50) -> list[dict]:
        q = ("SELECT id, title, detail, origin, status, priority, created, "
             "decided, note FROM ideas")
        args: list = []
        if status:
            q += " WHERE status = ?"
            args.append(str(status))
        q += " ORDER BY priority DESC, id DESC LIMIT ?"
        args.append(int(limit))
        with self._state_lock:
            rows = self._ideas_conn.execute(q, args).fetchall()
        return [{"id": r[0], "title": r[1], "detail": r[2], "origin": r[3],
                 "status": r[4], "priority": r[5], "created": r[6],
                 "decided": r[7], "note": r[8]} for r in rows]

    def ideas_stats(self) -> dict:
        with self._state_lock:
            rows = self._ideas_conn.execute(
                "SELECT status, COUNT(*) FROM ideas GROUP BY status").fetchall()
        return {r[0]: r[1] for r in rows}

    def idea_approve(self, idea_id: int, by: str = "пользователь") -> dict:
        """Одобрить идею → файл-предложение. КОД НЕ МЕНЯЕТСЯ (порядок Ной)."""
        with self._state_lock:
            row = self._ideas_conn.execute(
                "SELECT title, detail, origin FROM ideas WHERE id = ?",
                (int(idea_id),)).fetchone()
            if not row:
                return {"status": "error", "message": "Нет такой идеи"}
            stamp = _dt.datetime.now().strftime("%Y%m%d_%H%M%S")
            try:
                p = self._resolve_private_target(
                    f"proposals/idea_{int(idea_id):04d}_{stamp}.md",
                )
            except (OSError, RuntimeError, TypeError, ValueError):
                return {"status": "error", "message": "Небезопасный путь файла предложения."}
            self._ideas_conn.execute(
                "UPDATE ideas SET status = 'одобрена', decided = ?, note = ? "
                "WHERE id = ?",
                (time.time(), f"одобрил: {by}", int(idea_id)))
            self._ideas_conn.commit()
        atomic_io.atomic_write_text(
            p,
            f"# Предложение №{int(idea_id)}: {row[0]}\n\n"
            f"- автор: {row[2]}\n- одобрил: {by}\n- статус: ОДОБРЕНО\n\n"
            f"## Суть\n{row[1] or '(без деталей)'}\n\n"
            "## Порядок Ной\nИзменения кода НЕ применялись автоматически. "
            "Реализация проходит через обслуживающую сессию и Надзирателя.\n",
            encoding="utf-8",
        )
        _jlog("разум", "idea_approved", detail=f"№{idea_id} → {p.name}")
        return {"status": "ok", "id": int(idea_id), "proposal": str(p)}

    def idea_reject(self, idea_id: int, by: str = "пользователь") -> bool:
        with self._state_lock:
            cur = self._ideas_conn.execute(
                "UPDATE ideas SET status = 'отклонена', decided = ?, note = ? "
                "WHERE id = ?", (time.time(), f"отклонил: {by}", int(idea_id)))
            self._ideas_conn.commit()
        return bool(cur.rowcount)

    def idea_done(self, idea_id: int, note: str = "") -> bool:
        with self._state_lock:
            cur = self._ideas_conn.execute(
                "UPDATE ideas SET status = 'сделана', decided = ?, note = ? "
                "WHERE id = ?", (time.time(), str(note or "выполнено")[:200],
                                 int(idea_id)))
            self._ideas_conn.commit()
        return bool(cur.rowcount)

    @staticmethod
    def verify_proposal_in_sandbox(
        patch_files: dict[str, str] | None = None,
        *,
        run_selftest: bool = True,
        run_code_review: bool = True,
    ) -> dict:
        """Предварительная проверка патча саморазвития: двухфазное код-ревью + изолированная песочница."""
        normalised_patch: dict[str, str] = {}
        seen_paths: set[str] = set()
        try:
            patch_items = (patch_files or {}).items()
            for rel_raw, content in patch_items:
                rel = normalise_selfdev_path(rel_raw)
                path_key = rel.casefold()
                if path_key in seen_paths:
                    return {"ok": False, "reason": "duplicate_path", "error": f"Повторяющийся путь патча: {rel_raw}"}
                seen_paths.add(path_key)
                if is_protected_selfdev_path(rel):
                    message = f"Файл {rel} защищён политикой Надзирателя и не может изменяться патчем саморазвития."
                    return {"ok": False, "reason": "protected_path", "error": message, "output": message}
                normalised_patch[rel] = str(content)
        except (AttributeError, TypeError, ValueError) as exc:
            return {"ok": False, "reason": "invalid_path", "error": f"Недопустимый путь патча: {exc}"}

        if run_code_review and normalised_patch:
            try:
                from noah.actions.code_review import two_phase_code_review
                for rel_p, content in normalised_patch.items():
                    rev = two_phase_code_review(
                        code=content,
                        path=rel_p,
                        use_llm=False,
                    )
                    if rev.get("verdict") == "block":
                        return {
                            "ok": False,
                            "reason": "code_review_block",
                            "file": rel_p,
                            "issues": list(rev.get("issues") or []),
                            "output": str(rev.get("summary") or "Отклонено двухфазным код-ревью."),
                        }
            except Exception:
                pass
        from noah.actions.sandbox import test_patch_in_sandbox
        return test_patch_in_sandbox(patch_files=normalised_patch, run_selftest=run_selftest)

    # ------------------------------------------------------------ чекпоинты
    _PROTECTED_FILES = PROTECTED_SELFDEV_PATHS

    def create_checkpoint(self, label: str = "auto",
                          files: list[str] | None = None) -> dict:
        """Сохранить атомарный чекпоинт состояния саморазвития и выбранных файлов."""
        created_at = time.time()
        created_dt = _dt.datetime.fromtimestamp(created_at)
        checkpoints_root = self.checkpoints_dir.resolve()
        cp_id = ""
        cp_dir = self.checkpoints_dir
        for _attempt in range(16):
            cp_id = (
                f"cp_{created_dt.strftime('%Y%m%d_%H%M%S')}_"
                f"{int(created_at * 1000) % 1000:03d}_{uuid.uuid4().hex}"
            )
            cp_dir = self.checkpoints_dir / cp_id
            try:
                # Exclusive creation prevents reusing an attacker-prepared
                # checkpoint directory, symlink, or hard-linked destination.
                cp_dir.mkdir(mode=0o700)
                break
            except FileExistsError:
                continue
        else:
            raise RuntimeError("Could not allocate a unique checkpoint directory")

        cp_root = cp_dir.resolve(strict=True)
        if cp_root.parent != checkpoints_root:
            raise ValueError("Checkpoint directory escaped its trusted root")
        cp_files_dir = cp_root / "files"
        cp_files_dir.mkdir(mode=0o700)

        root = (self.base_dir or Path(__file__).resolve().parent.parent.parent).resolve()
        targets: list[str] = []
        manifest_hashes: dict[str, str] = {}
        seen_paths: set[str] = set()

        # Сохраняем state-файлы разума, не следуя symlink/hardlink наружу.
        for sf in ("evolution_state.json",):
            try:
                sp, _state_rel = resolve_selfdev_target(
                    self.dir, sf, protected_root=root,
                )
                state_dst, _checkpoint_rel = resolve_selfdev_target(
                    cp_root, sf, protected_root=root,
                )
            except AliasVerificationError:
                shutil.rmtree(cp_root, ignore_errors=True)
                raise
            except (TypeError, ValueError, PermissionError):
                continue
            if sp.is_file():
                try:
                    state_info = sp.lstat()
                except OSError as exc:
                    shutil.rmtree(cp_root, ignore_errors=True)
                    raise AliasVerificationError(
                        f"Cannot verify Mind state file {sf}"
                    ) from exc
                if (
                    not stat.S_ISREG(state_info.st_mode)
                    or state_info.st_nlink != 1
                ):
                    continue
                data = sp.read_bytes()
                atomic_io.atomic_write_bytes(state_dst, data)
                manifest_hashes[f"mind/{sf}"] = hashlib.sha256(data).hexdigest()

        # Сохраняем указанные файлы проекта
        for rel_raw in (files or []):
            try:
                rel = normalise_selfdev_path(rel_raw)
            except (TypeError, ValueError):
                continue
            if is_protected_selfdev_path(rel):
                continue
            path_key = rel.casefold()
            if path_key in seen_paths:
                continue
            seen_paths.add(path_key)
            try:
                src, _canonical_rel = resolve_selfdev_target(root, rel)
            except AliasVerificationError:
                shutil.rmtree(cp_root, ignore_errors=True)
                raise
            except (TypeError, ValueError, PermissionError):
                continue
            if not src.is_file():
                continue
            try:
                source_info = src.lstat()
            except OSError as exc:
                shutil.rmtree(cp_root, ignore_errors=True)
                raise AliasVerificationError(
                    f"Cannot verify checkpoint source {rel}"
                ) from exc
            if (
                not stat.S_ISREG(source_info.st_mode)
                or source_info.st_nlink != 1
            ):
                continue
            try:
                dst, _checkpoint_rel = resolve_selfdev_target(
                    cp_root, f"files/{rel}", protected_root=root,
                )
            except AliasVerificationError:
                shutil.rmtree(cp_root, ignore_errors=True)
                raise
            except (TypeError, ValueError, PermissionError):
                continue
            dst.parent.mkdir(parents=True, exist_ok=True)
            data = src.read_bytes()
            atomic_io.atomic_write_bytes(dst, data)
            manifest_hashes[rel] = hashlib.sha256(data).hexdigest()
            targets.append(rel)

        meta = {
            "id": cp_id,
            "label": str(label or "auto")[:80],
            "created": created_at,
            "created_iso": _iso(created_at),
            "version": self.version,
            "files": targets,
            "hashes": manifest_hashes,
        }
        try:
            manifest_path, _manifest_rel = resolve_selfdev_target(
                cp_root, "checkpoint.json", protected_root=root,
            )
        except AliasVerificationError:
            shutil.rmtree(cp_root, ignore_errors=True)
            raise
        atomic_io.atomic_write_text(
            manifest_path,
            json.dumps(meta, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        self._prune_checkpoints(keep=12)
        _jlog("разум", "checkpoint_created", detail=f"{cp_id} ({len(targets)} файлов)")
        return meta

    def _prune_checkpoints(self, keep: int = 12) -> None:
        try:
            dirs = sorted(
                [d for d in self.checkpoints_dir.iterdir() if d.is_dir() and d.name.startswith("cp_")],
                key=lambda p: p.name,
            )
            for old in dirs[:-keep] if len(dirs) > keep else []:
                shutil.rmtree(old, ignore_errors=True)
        except Exception:
            pass

    def list_checkpoints(self, limit: int = 20) -> list[dict]:
        out: list[dict] = []
        try:
            checkpoints_root = self.checkpoints_dir.resolve(strict=True)
            project_root = (
                self.base_dir or Path(__file__).resolve().parent.parent.parent
            ).resolve()
            entries = sorted(
                self.checkpoints_dir.iterdir(), key=lambda p: p.name, reverse=True,
            )
            max_items = max(1, int(limit or 20))
        except (OSError, RuntimeError, TypeError, ValueError):
            return out
        for cp_dir in entries:
            try:
                cp_info = cp_dir.lstat()
                if not stat.S_ISDIR(cp_info.st_mode):
                    continue
                cp_root = cp_dir.resolve(strict=True)
                if cp_dir.absolute() != cp_root or cp_root.parent != checkpoints_root:
                    continue
                meta_path, _meta_rel = resolve_selfdev_target(
                    cp_root, "checkpoint.json", protected_root=project_root,
                )
                meta_info = meta_path.lstat()
                if (
                    not stat.S_ISREG(meta_info.st_mode)
                    or meta_info.st_nlink != 1
                ):
                    continue
                meta = json.loads(meta_path.read_text(encoding="utf-8"))
                if not isinstance(meta, dict) or meta.get("id") != cp_root.name:
                    continue
                out.append(meta)
            except AliasVerificationError:
                # Do not return a partial view when an alias cannot be verified.
                return []
            except (OSError, RuntimeError, UnicodeError, json.JSONDecodeError, PermissionError):
                continue
            if len(out) >= max_items:
                break
        return out

    def rollback_checkpoint(self, checkpoint_id: str) -> dict:
        """Восстановить состояние и файлы из чекпоинта (без права менять Надзирателя)."""
        cp_id = str(checkpoint_id or "").strip()
        if (
            not cp_id
            or any(char in cp_id for char in ("/", "\\", ":", "\x00"))
            or ".." in cp_id
        ):
            return {"status": "error", "message": "Некорректный ID чекпоинта."}
        cp_dir = self.checkpoints_dir / cp_id
        try:
            checkpoints_root = self.checkpoints_dir.resolve(strict=True)
            cp_info = cp_dir.lstat()
            cp_root = cp_dir.resolve(strict=True)
        except (OSError, RuntimeError):
            return {"status": "error", "message": "Некорректный путь чекпоинта."}
        if (
            not stat.S_ISDIR(cp_info.st_mode)
            or cp_dir.absolute() != cp_root
            or cp_root.parent != checkpoints_root
        ):
            return {"status": "error", "message": "Путь чекпоинта не является каноническим."}
        root = (self.base_dir or Path(__file__).resolve().parent.parent.parent).resolve()
        try:
            meta_path, _meta_rel = resolve_selfdev_target(
                cp_root, "checkpoint.json", protected_root=root,
            )
            meta_info = meta_path.lstat()
        except AliasVerificationError:
            return {"status": "error", "message": "Не удалось проверить алиасы манифеста чекпоинта."}
        except PermissionError:
            return {"status": "error", "message": "Манифест чекпоинта связан с защищённым файлом."}
        except (OSError, RuntimeError, TypeError, ValueError):
            return {"status": "error", "message": f"Чекпоинт «{cp_id}» не найден."}
        if (
            not stat.S_ISREG(meta_info.st_mode)
            or meta_info.st_nlink != 1
        ):
            return {"status": "error", "message": "Манифест чекпоинта должен быть приватным обычным файлом."}
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError):
            return {"status": "error", "message": "Некорректный манифест чекпоинта."}
        if not isinstance(meta, dict) or meta.get("id") != cp_id:
            return {"status": "error", "message": "Некорректный манифест чекпоинта."}
        hashes = meta.get("hashes", {})
        if not isinstance(hashes, dict):
            return {"status": "error", "message": "Некорректная таблица контрольных сумм чекпоинта."}
        raw_files = meta.get("files") or []
        if not isinstance(raw_files, list):
            return {"status": "error", "message": "Некорректный список файлов чекпоинта."}

        safe_state: tuple[Path, Path] | None = None
        for sf in ("evolution_state.json",):
            state_source = cp_root / sf
            if not (state_source.exists() or state_source.is_symlink()):
                continue
            try:
                state_src, _state_src_rel = resolve_selfdev_target(
                    cp_root, sf, protected_root=root,
                )
                state_dst, _state_dst_rel = resolve_selfdev_target(
                    self.dir, sf, protected_root=root,
                )
            except PermissionError:
                return {"status": "error", "message": "Файл состояния чекпоинта связан с защищённым файлом."}
            except (TypeError, ValueError) as exc:
                return {"status": "error", "message": f"Недопустимый путь файла состояния: {exc}"}
            if not state_src.is_file():
                return {"status": "error", "message": "Файл состояния чекпоинта отсутствует или повреждён."}
            try:
                state_info = state_src.lstat()
            except OSError:
                return {"status": "error", "message": "Не удалось проверить файл состояния чекпоинта."}
            if (
                not stat.S_ISREG(state_info.st_mode)
                or state_info.st_nlink != 1
            ):
                return {"status": "error", "message": "Файл состояния чекпоинта не должен иметь жёстких ссылок."}
            expected_state = hashes.get(f"mind/{sf}")
            if expected_state and hashlib.sha256(state_src.read_bytes()).hexdigest() != expected_state:
                return {"status": "error", "message": "Повреждена контрольная сумма состояния чекпоинта."}
            safe_state = (state_src, state_dst)

        files_root = cp_root / "files"
        try:
            files_root_info = files_root.lstat()
        except FileNotFoundError:
            files_root_info = None
        except OSError:
            return {"status": "error", "message": "Некорректный каталог файлов чекпоинта."}
        if files_root_info is not None and not stat.S_ISDIR(files_root_info.st_mode):
            return {"status": "error", "message": "Каталог файлов чекпоинта должен быть обычным каталогом."}
        try:
            files_root_resolved = files_root.resolve(strict=files_root_info is not None)
        except (OSError, RuntimeError):
            return {"status": "error", "message": "Некорректный каталог файлов чекпоинта."}
        if (
            not files_root_resolved.is_relative_to(cp_root)
            or files_root_resolved != files_root
        ):
            return {"status": "error", "message": "Каталог файлов чекпоинта выходит за его пределы."}

        safe_targets: list[tuple[str, str, Path]] = []
        seen_paths: set[str] = set()
        for raw_rel in raw_files:
            try:
                rel = normalise_selfdev_path(raw_rel)
            except (TypeError, ValueError):
                return {"status": "error", "message": f"Недопустимый путь в чекпоинте: {raw_rel}"}
            if is_protected_selfdev_path(rel):
                return {"status": "error", "message": f"Файл {rel} защищён Надзирателем."}
            path_key = rel.casefold()
            if path_key in seen_paths:
                return {"status": "error", "message": f"Повторяющийся путь в чекпоинте: {rel}"}
            seen_paths.add(path_key)
            try:
                dst, _canonical_rel = resolve_selfdev_target(root, rel)
            except PermissionError:
                return {"status": "error", "message": f"Путь {rel} указывает на защищённый файл."}
            except (TypeError, ValueError) as exc:
                return {"status": "error", "message": f"Недопустимая цель чекпоинта {rel}: {exc}"}
            safe_targets.append((str(raw_rel), rel, dst))

        # Validate sources and hashes before restoring state or project files.
        safe_files: list[tuple[str, str, Path, Path]] = []
        for raw_rel, rel, dst in safe_targets:
            try:
                src, _canonical_rel = resolve_selfdev_target(
                    files_root_resolved, rel, protected_root=root,
                )
            except PermissionError:
                return {"status": "error", "message": f"Источник {rel} связан с защищённым файлом."}
            except (TypeError, ValueError) as exc:
                return {"status": "error", "message": f"Недопустимый путь файла чекпоинта {rel}: {exc}"}
            if not src.is_file():
                return {"status": "error", "message": f"В чекпоинте отсутствует файл {rel}."}
            try:
                source_info = src.lstat()
            except OSError:
                return {"status": "error", "message": f"Не удалось проверить файл чекпоинта {rel}."}
            if (
                not stat.S_ISREG(source_info.st_mode)
                or source_info.st_nlink != 1
            ):
                return {"status": "error", "message": f"Файл чекпоинта {rel} не должен иметь жёстких ссылок."}
            expected = hashes.get(raw_rel, hashes.get(rel))
            if expected and hashlib.sha256(src.read_bytes()).hexdigest() != expected:
                return {"status": "error", "message": f"Повреждена контрольная сумма файла {rel}."}
            safe_files.append((raw_rel, rel, src, dst))

        restored: list[str] = []
        if safe_state is not None:
            state_src, state_dst = safe_state
            state_dst.parent.mkdir(parents=True, exist_ok=True)
            atomic_io.atomic_write_bytes(state_dst, state_src.read_bytes())

        for _raw_rel, rel, src, dst in safe_files:
            dst.parent.mkdir(parents=True, exist_ok=True)
            atomic_io.atomic_write_bytes(dst, src.read_bytes())
            restored.append(rel)

        _jlog("разум", "checkpoint_rollback", detail=f"{cp_id} -> {len(restored)} файлов")
        return {
            "status": "ok",
            "checkpoint_id": cp_id,
            "restored": restored,
        }

    def propose_and_verify_patch(
        self,
        title: str,
        patch_files: dict[str, str],
        *,
        description: str = "",
        test_targets: list[str] | None = None,
        run_selftest: bool = True,
    ) -> dict:
        """Безопасный конвейер для предложений по саморазвитию:
        checkpoint -> EvolutionWorktree -> triad_review -> safe_test_supervisor -> proposal.
        Никогда не перезаписывает живой код автоматически.
        """
        if not patch_files:
            return {"status": "error", "ok": False, "message": "Патч пуст."}

        normalised_patch: dict[str, str] = {}
        seen_paths: set[str] = set()
        try:
            patch_items = patch_files.items()
            for raw_path, content in patch_items:
                rel = normalise_selfdev_path(raw_path)
                path_key = rel.casefold()
                if path_key in seen_paths:
                    return {"status": "error", "ok": False, "message": f"Повторяющийся путь патча: {raw_path}"}
                seen_paths.add(path_key)
                if is_protected_selfdev_path(rel):
                    return {
                        "status": "blocked",
                        "ok": False,
                        "message": f"Файл {rel} защищён Надзирателем и не может изменяться самоэволюцией.",
                    }
                normalised_patch[rel] = str(content)
        except (AttributeError, TypeError, ValueError) as exc:
            return {"status": "error", "ok": False, "message": f"Недопустимый путь патча: {exc}"}
        if not normalised_patch:
            return {"status": "error", "ok": False, "message": "Патч пуст."}

        rel_list = list(normalised_patch)
        cp = self.create_checkpoint(label=f"pre_patch:{str(title or 'patch')[:40]}", files=rel_list)
        triad = triad_review(normalised_patch, brain=self._brain)
        if triad.get("verdict") == "block":
            return {
                "status": "blocked",
                "ok": False,
                "checkpoint_id": cp["id"],
                "triad": triad,
                "message": "Патч отклонён тройным ревью (triad_review).",
            }

        from noah.actions.sandbox import EvolutionWorktree, safe_test_supervisor
        try:
            with EvolutionWorktree(repo_root=self.base_dir) as wt:
                wt_path = wt.create(
                    patch_files=normalised_patch,
                    include_tests=bool(test_targets),
                )
                sup_res = safe_test_supervisor(
                    wt_path,
                    changed_files=wt.written_files,
                    test_targets=test_targets,
                    run_selftest=run_selftest,
                )
        except Exception as exc:
            return {
                "status": "error",
                "ok": False,
                "checkpoint_id": cp["id"],
                "triad": triad,
                "message": f"Ошибка worktree/супервизора: {exc}",
            }

        ok = bool(sup_res.get("ok")) and triad.get("verdict") in ("approve", "needs_review")
        stamp = _dt.datetime.now().strftime("%Y%m%d_%H%M%S")
        try:
            prop_file = self._resolve_private_target(
                f"proposals/verified_patch_{stamp}.md",
            )
        except (OSError, RuntimeError, TypeError, ValueError):
            return {
                "status": "error",
                "ok": False,
                "checkpoint_id": cp["id"],
                "triad": triad,
                "supervisor": sup_res,
                "message": "Небезопасный путь файла предложения.",
            }
        atomic_io.atomic_write_text(
            prop_file,
            f"# Проверенный патч саморазвития: {title}\n\n"
            f"- Чекпоинт до проверки: `{cp['id']}`\n"
            f"- Triad review: **{triad.get('verdict')}**\n"
            f"- Test supervisor: **{'PASS' if sup_res.get('ok') else 'FAIL'}** ({sup_res.get('stage')})\n"
            f"- Файлы: {', '.join(rel_list)}\n\n"
            f"## Описание\n{description or '(нет)'}\n\n"
            "## Порядок Ноя\nЖивой код Ноя не перезаписан автоматически.\n",
            encoding="utf-8",
        )
        return {
            "status": "ok" if ok else "failed",
            "ok": ok,
            "checkpoint_id": cp["id"],
            "triad": triad,
            "supervisor": sup_res,
            "proposal": str(prop_file),
        }

    # ------------------------------------------------------------------ отчёты
    def last_report(self, limit_lines: int = 14) -> str:
        refl: list[dict] = []
        try:
            if self.knowledge is not None:
                refl = self.knowledge.reflections(limit=1)
        except Exception:
            pass
        if refl:
            body = str(refl[0]["body"] or "").strip()
            lines = [ln for ln in body.splitlines() if ln.strip()]
            return "\n".join(lines[:limit_lines]) if lines else "Отчёт пуст."
        return "Пока нет ни одного самоанализа — скажите «проверь себя»."

    def status_summary(self) -> str:
        st = self._load_state()
        cycles = int(st.get("cycles", 0))
        bg_cycles = int(st.get("background_cycles", 0))
        night_cycles = int(st.get("night_cycles", 0))
        last = st.get("last_cycle", 0)
        stats = self.ideas_stats()
        ideas_txt = ", ".join(f"{k}: {v}" for k, v in stats.items()) or "нет идей"
        last_txt = _iso(last) if last else "ещё не было"
        mode = "включено" if st.get("evolve", False) else "выключено (включить: «включи саморазвитие»)"
        sched = str(self._cfg.get("selfdev_mode", "background_first") or "background_first")
        sched_ru = {
            "background_first": "приоритет: фоновый; ночной: вторичный",
            "background_only": "только фоновый",
            "night_only": "только ночной",
        }.get(sched, sched)
        return (f"Саморазвитие: {mode} ({sched_ru}); циклов: {cycles} "
                f"(фон: {bg_cycles}, ночь: {night_cycles}); последний: {last_txt}; "
                f"идеи — {ideas_txt}")

    def close(self) -> None:
        """Close the local ideas database connection."""
        try:
            with self._state_lock:
                self._ideas_conn.close()
        except Exception:
            pass


def triad_review(patch_files: dict[str, str], brain=None) -> dict:
    """Тройное ревью патча:
    1) Security Guard — защита Надзирателя, DLP секретов и опасных вызовов;
    2) Architect — синтаксис AST, CRLF-контракт panel.py, чистота модулей;
    3) Test/Quality Auditor — проверка полноты (и LLM-проверка если brain передан).
    """
    issues: list[dict] = []
    sec_ok = True
    arch_ok = True
    qual_ok = True
    brain_note = "проверено локально (без LLM)"
    normalised_patch: dict[str, str] = {}
    seen_paths: set[str] = set()

    try:
        patch_items = (patch_files or {}).items()
    except AttributeError:
        patch_items = ()
        sec_ok = False
        issues.append({
            "role": "security_guard",
            "severity": "block",
            "file": "",
            "message": "Патч должен быть словарём путей и содержимого.",
        })

    for rel_raw, content in patch_items:
        try:
            rel = normalise_selfdev_path(rel_raw)
        except (TypeError, ValueError) as exc:
            sec_ok = False
            issues.append({
                "role": "security_guard",
                "severity": "block",
                "file": str(rel_raw or ""),
                "message": f"Недопустимый путь патча: {exc}",
            })
            continue
        path_key = rel.casefold()
        if path_key in seen_paths:
            sec_ok = False
            issues.append({
                "role": "security_guard",
                "severity": "block",
                "file": rel,
                "message": f"Повторяющийся путь патча: {rel}",
            })
            continue
        seen_paths.add(path_key)
        if is_protected_selfdev_path(rel):
            sec_ok = False
            issues.append({
                "role": "security_guard",
                "severity": "block",
                "file": rel,
                "message": f"Изменение защищённого файла Надзирателя запрещено: {rel}",
            })
            continue
        normalised_patch[rel] = str(content)

    for rel, content in normalised_patch.items():
        text = str(content or "")
        # 1) Security Guard (two_phase_code_review фаза 1)
        try:
            from noah.actions.code_review import two_phase_code_review
            rev = two_phase_code_review(code=text, path=rel, use_llm=False)
            phase1 = rev.get("phase1") if isinstance(rev, dict) else None
            critical = phase1.get("critical") if isinstance(phase1, dict) else []
            code_dlp_only = bool(critical) and all(
                str(item).startswith("DLP: похоже на код/скрипт") for item in critical
            )
            if rev.get("verdict") == "block" and not code_dlp_only:
                sec_ok = False
            for review_issue in (rev.get("issues") or []):
                if (
                    code_dlp_only
                    and isinstance(review_issue, str)
                    and review_issue.startswith("DLP: похоже на код/скрипт")
                ):
                    continue
                if isinstance(review_issue, dict):
                    issue_data = dict(review_issue)
                    issue_data.setdefault("severity", "warn")
                else:
                    issue_data = {"severity": "warn", "message": str(review_issue)}
                issues.append({"role": "security_guard", "file": rel, **issue_data})
        except Exception:
            pass

        # 2) Architect (AST для .py, CRLF для panel.py)
        if rel.endswith(".py"):
            try:
                ast.parse(text)
            except SyntaxError as se:
                arch_ok = False
                issues.append({
                    "role": "architect",
                    "severity": "block",
                    "file": rel,
                    "message": f"Синтаксическая ошибка: {se.msg} (строка {se.lineno})",
                })
        if rel == "noah/ui/panel.py":
            raw_b = text.encode("utf-8")
            if raw_b.replace(b"\r\n", b"").count(b"\n") > 0:
                arch_ok = False
                issues.append({
                    "role": "architect",
                    "severity": "block",
                    "file": rel,
                    "message": "panel.py должен сохранять строгие переводы строк CRLF.",
                })

        # 3) Test/Quality Auditor
        if rel.endswith(".py") and len(text.strip()) < 10:
            qual_ok = False
            issues.append({
                "role": "test_auditor",
                "severity": "warn",
                "file": rel,
                "message": "Подозрительно пустой Python-патч.",
            })

    if brain is not None and sec_ok and arch_ok:
        try:
            summary_src = "\n".join(
                f"--- {p} ({len(str(c))} симв.) ---\n{str(c)[:1200]}"
                for p, c in list((patch_files or {}).items())[:3]
            )
            ans = brain(
                "Ты ревьюер кода (triad_review). Кратко оцени риски патча на русском: "
                "начни со слова ОДОБРЕНО или ВНИМАНИЕ и 1-2 строки вывода.",
                summary_src,
            )
            if ans:
                brain_note = str(ans).strip()[:300]
                if "БЛОК" in brain_note.upper() or "ОПАСН" in brain_note.upper():
                    qual_ok = False
        except Exception:
            pass

    has_block = (not sec_ok) or (not arch_ok) or any(i.get("severity") == "block" for i in issues)
    if has_block:
        verdict = "block"
    elif (not qual_ok) or issues:
        verdict = "needs_review"
    else:
        verdict = "approve"

    return {
        "verdict": verdict,
        "roles": {
            "security_guard": "ok" if sec_ok else "block",
            "architect": "ok" if arch_ok else "block",
            "test_auditor": "ok" if qual_ok else "warn",
        },
        "issues": issues,
        "brain_note": brain_note,
    }


class UpdateRecovery:
    """Аварийное восстановление при сбое обновления/саморазвития."""

    def __init__(self, engine: EvolutionEngine) -> None:
        self._engine = engine
        self._path = engine.dir / "recovery_state.json"

    def load(self) -> dict:
        try:
            path = self._engine._resolve_private_target("recovery_state.json")
            data = json.loads(path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}

    def save(self, data: dict) -> None:
        path = self._engine._resolve_private_target("recovery_state.json")
        atomic_io.atomic_write_text(
            path,
            json.dumps(data, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    def mark_update_begin(self, checkpoint_id: str, label: str = "update") -> dict:
        st = {
            "pending_verification": True,
            "checkpoint_id": str(checkpoint_id),
            "label": str(label or "update")[:80],
            "started": time.time(),
            "boot_failures": 0,
            "last_recovered_from": str(self.load().get("last_recovered_from") or ""),
        }
        self.save(st)
        return st

    def mark_update_ok(self) -> dict:
        cur = self.load()
        cur["pending_verification"] = False
        cur["boot_failures"] = 0
        cur["last_ok"] = time.time()
        self.save(cur)
        return cur

    def confirm_boot_ok(self) -> dict:
        """Подтвердить успешный запуск только если ожидалась проверка обновления."""
        if not self._path.exists():
            return {"status": "clean"}
        cur = self.load()
        if not cur.get("pending_verification"):
            return {"status": "clean"}
        return self.mark_update_ok()

    def startup_begin_boot(self, max_failures: int = 2) -> dict:
        """Вызывается в начале старта ядра: при повторном незавершённом старте откатывает обновление."""
        if not self._path.exists():
            return {"status": "clean", "recovered": False}
        cur = self.load()
        if not cur.get("pending_verification"):
            return {"status": "clean", "recovered": False}
        cp_id = str(cur.get("checkpoint_id") or "").strip()
        attempts = int(cur.get("boot_attempts", 0) or 0)
        if attempts >= max(1, int(max_failures)) and cp_id:
            rb = self._engine.rollback_checkpoint(cp_id)
            if rb.get("status") == "ok":
                cur["pending_verification"] = False
                cur["boot_attempts"] = 0
                cur["last_recovered_from"] = cp_id
                cur["last_recovered_at"] = time.time()
                self.save(cur)
                _jlog("разум", "update_recovery_rollback",
                      detail=f"автооткат при старте на чекпоинт {cp_id} после {attempts} сбоев")
                return {
                    "status": "recovered",
                    "recovered": True,
                    "checkpoint_id": cp_id,
                    "restored": rb.get("restored") or [],
                }
            return {
                "status": "recovery_failed",
                "recovered": False,
                "checkpoint_id": cp_id,
                "error": rb.get("message", ""),
            }
        cur["boot_attempts"] = attempts + 1
        self.save(cur)
        return {
            "status": "watching",
            "recovered": False,
            "checkpoint_id": cp_id,
            "boot_attempts": cur["boot_attempts"],
        }

    def check_and_recover_on_startup(self, *, failed: bool = False,
                                     max_failures: int = 2) -> dict:
        """Проверить флаг обновления на старте и при повторном сбое откатить к чекпоинту."""
        cur = self.load()
        if not cur.get("pending_verification"):
            return {"status": "clean", "recovered": False}

        cp_id = str(cur.get("checkpoint_id") or "").strip()
        failures = int(cur.get("boot_failures", 0) or 0) + (1 if failed else 1)
        cur["boot_failures"] = failures
        self.save(cur)

        if failures >= max(1, int(max_failures)) and cp_id:
            rb = self._engine.rollback_checkpoint(cp_id)
            if rb.get("status") == "ok":
                cur["pending_verification"] = False
                cur["last_recovered_from"] = cp_id
                cur["last_recovered_at"] = time.time()
                self.save(cur)
                _jlog("разум", "update_recovery_rollback",
                      detail=f"откат на чекпоинт {cp_id} после {failures} сбоев")
                return {
                    "status": "recovered",
                    "recovered": True,
                    "checkpoint_id": cp_id,
                    "restored": rb.get("restored") or [],
                }
            return {
                "status": "recovery_failed",
                "recovered": False,
                "checkpoint_id": cp_id,
                "error": rb.get("message", ""),
            }
        return {
            "status": "watching",
            "recovered": False,
            "checkpoint_id": cp_id,
            "boot_failures": failures,
        }


def format_review_summary(text: str, max_len: int = 240) -> str:
    """Сделать аккуратную сводку отчёта самоанализа для баннера (без обрыва слов)."""
    raw = str(text or "").strip()
    if not raw:
        return "Самоанализ завершён."
    vyvod = ""
    first_other = ""
    for line in raw.splitlines():
        ln = line.strip()
        if not ln:
            continue
        if ln.upper().startswith("ВЫВОД:"):
            vyvod = ln[6:].strip()
            break
        if not first_other:
            first_other = ln
    cleaned = vyvod or first_other or raw
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    limit = max(40, int(max_len or 240))
    if len(cleaned) <= limit:
        return cleaned
    head = cleaned[:limit]
    # Стараемся обрезать по концу предложения, если оно занимает больше половины лимита
    for sep in (". ", "! ", "? "):
        idx = head.rfind(sep)
        if idx >= limit // 2:
            return head[: idx + 1].strip()
    # Иначе — по ближайшему пробелу перед оборванным словом + «…»
    sp = head.rfind(" ")
    if sp >= limit // 3:
        head = head[:sp].rstrip(" ,;:-—")
    return head.rstrip() + "…"

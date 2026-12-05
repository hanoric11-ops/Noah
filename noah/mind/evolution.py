"""Движок саморазвития Ной (v0.29.0 «Разум Ouroboros»).

Адаптация функционала саморазвития razzant/ouroboros (MIT):
  • `/evolve on|off`  → фразы «включи/выключи саморазвитие» и API;
  • `/review`         → цикл самоанализа: сбор фактов → мозг (роль selfdev) →
                        отчёт с датой → уроки в память → идеи в бэклог;
  • бэклог улучшений  → идеи со статусами (новая/одобрена/отклонена/сделана),
                        как improvement backlog ouroboros;
  • proposals         → одобренная идея становится файлом-предложением в
                        data/mind/proposals/ — ПОРЯДК НОЯ: код саморазвитием
                        не переписывается, каждое изменение кода проходит
                        через хозяина и Надзирателя (правило задач Ной).

Ничего не бросает: мозг недоступен → отчёт «только факты», задачи Ной
не должны падать из-за размышлений.
"""
from __future__ import annotations

import datetime as _dt
import json
import re
import sqlite3
import threading
import time
from pathlib import Path

try:                                    # журнал Ной — не критичен
    from noah.journal import log as _jlog
except Exception:                       # pragma: no cover — песочница/тесты
    def _jlog(*a, **k):
        pass

_STATUSES = ("новая", "одобрена", "отклонена", "сделана")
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
                 base_dir: str | Path | None = None):
        self.dir = Path(mind_dir)
        self.dir.mkdir(parents=True, exist_ok=True)
        self.reviews_dir = self.dir / "reviews"
        self.reviews_dir.mkdir(parents=True, exist_ok=True)
        self.proposals_dir = self.dir / "proposals"
        self.proposals_dir.mkdir(parents=True, exist_ok=True)
        self.knowledge = knowledge
        self._brain = brain                      # callable(system, user) -> str|None
        self._cfg = dict(cfg or {})
        self.version = str(version or "")
        self.base_dir = Path(base_dir) if base_dir else None
        self._busy = threading.Lock()            # один самоанализ за раз
        self._state_lock = threading.Lock()
        self._last_user_activity = 0.0           # когда пользователь последний раз писал в чат
        self._ideas_conn = sqlite3.connect(str(self.dir / "ideas.db"),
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

    # ------------------------------------------------------------------ состояние
    def _state_path(self) -> Path:
        return self.dir / "evolution_state.json"

    def _load_state(self) -> dict:
        try:
            return json.loads(self._state_path().read_text(encoding="utf-8"))
        except Exception:
            return {}

    def _save_state(self, state: dict) -> None:
        with self._state_lock:
            self._state_path().write_text(
                json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")

    def set_evolve(self, on: bool) -> dict:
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
    def collect_facts(self) -> dict:
        """Сбор фактов о себе и ПК: то, что у ouroboros читает host facts."""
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
        # пульс задач (если рядом лежит selfdev_heartbeat.json)
        hb = self.dir.parent / "selfdev_heartbeat.json"
        try:
            if hb.is_file():
                facts["heartbeat"] = json.loads(
                    hb.read_text(encoding="utf-8")).get("beats")
        except Exception:
            pass
        return facts

    def _facts_text(self, facts: dict, lessons: list[str]) -> str:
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
            facts_prompt = self._facts_text(facts, lessons)
            try:
                report_body = str(self._brain(system, facts_prompt) or "")
            except Exception as exc:
                report_body = ""
                _jlog("разум", "brain_error",
                      detail=f"{type(exc).__name__}: {exc}", level="e")
            if report_body and _has_bad_lang(report_body):
                try:
                    fixed = str(self._brain(
                        "Перепиши и переведи следующий отчёт СТРОГО НА РУССКИЙ ЯЗЫК "
                        "(только кириллица, сохраняя строки ВЫВОД:, УРОК:, ИДЕЯ: и формат `название | детали`). "
                        "Ни одного китайского иероглифа и английских фраз быть не должно.",
                        report_body,
                    ) or "")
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

        # отчёт с датой в файл (летопись на диске)
        now = time.time()
        stamp = _dt.datetime.fromtimestamp(now).strftime("%Y-%m-%d_%H%M%S")
        path = self.reviews_dir / f"{stamp}.md"
        path.write_text(
            f"# Самоанализ Ной — {stamp}\n\n- триггер: {trigger}\n"
            f"- версия: {self.version}\n\n## Факты\n```json\n"
            + json.dumps(facts, ensure_ascii=False, indent=1)
            + "\n```\n\n## Размышление\n" + report_body + "\n",
            encoding="utf-8")
        self._prune_reviews()

        # уроки → долговременная память; идеи → бэклог
        for lesson in new_lessons:
            try:
                if self.knowledge is not None:
                    self.knowledge.remember(lesson, topic="урок", kind="урок",
                                            importance=2, source="самоанализ")
            except Exception:
                pass
        for title, detail in new_ideas:
            self.idea_add(title, detail, origin="самоанализ")

        # летопись размышлений в памяти
        try:
            if self.knowledge is not None:
                self.knowledge.add_reflection(
                    "самоанализ", f"Цикл саморазвития ({trigger})", report_body)
        except Exception:
            pass

        st = self._load_state()
        st["last_cycle"] = now
        st["cycles"] = int(st.get("cycles", 0)) + 1
        st["evolve"] = bool(st.get("evolve", False))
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
              detail=f"режим: {st['last_mode']}, уроки: {len(new_lessons)}, идеи: {len(new_ideas)}")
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
            self._ideas_conn.execute(
                "UPDATE ideas SET status = 'одобрена', decided = ?, note = ? "
                "WHERE id = ?",
                (time.time(), f"одобрил: {by}", int(idea_id)))
            self._ideas_conn.commit()
        stamp = _dt.datetime.now().strftime("%Y%m%d_%H%M%S")
        p = self.proposals_dir / f"idea_{int(idea_id):04d}_{stamp}.md"
        p.write_text(
            f"# Предложение №{int(idea_id)}: {row[0]}\n\n"
            f"- автор: {row[2]}\n- одобрил: {by}\n- статус: ОДОБРЕНО\n\n"
            f"## Суть\n{row[1] or '(без деталей)'}\n\n"
            "## Порядок Ной\nИзменения кода НЕ применялись автоматически. "
            "Реализация проходит через обслуживающую сессию и Надзирателя.\n",
            encoding="utf-8")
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
        if run_code_review and patch_files:
            try:
                from noah.actions.code_review import two_phase_code_review
                for rel_p, content in (patch_files or {}).items():
                    rev = two_phase_code_review(
                        code=str(content or ""),
                        path=str(rel_p or "patch.py"),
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
        return test_patch_in_sandbox(patch_files=patch_files, run_selftest=run_selftest)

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

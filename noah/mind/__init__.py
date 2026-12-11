"""Разум Ной — фасад интеграции подсистем памяти, саморазвития и модулей.

Локально и приватно на устройстве пользователя:

  • ПАМЯТЬ            → noah/mind/memory.py: долговременные факты с версиями,
                        летопись размышлений, сохраняется между запусками;
  • САМОРАЗВИТИЕ      → noah/mind/evolution.py: циклы самоанализа (роль
                        selfdev), отчёты с датой, бэклог идей, предложения
                        (код не переписывается автоматически без подтверждения);
  • МОДУЛИ ПО ЗАПРОСУ → noah/mind/modules.py: встроенные + манифесты,
                        запуск по фразе, в фоне, с тайм-аутом.

Быстрые пути Разума (phrase shortcuts) проверяются до вызова модели в
NoahCore.handle_message:
  «запомни …» / «что ты помнишь» / «проверь себя» / «что ты надумал» /
  «включи саморазвитие» / «выключи саморазвитие» / «запусти модуль …» /
  «результат модуля» / «идеи» / «принять идею N» / «отклонить идею N».

Разум никогда не бросает исключения наружу и не трогает шину,
пути данных и блок Надзирателя.
"""
from __future__ import annotations

import re
import threading
from pathlib import Path

try:
    from noah import BASE_DIR
except Exception:                       # pragma: no cover — прямой запуск
    BASE_DIR = Path(__file__).resolve().parent.parent.parent

try:
    from noah.paths import data_root
except Exception:                       # pragma: no cover
    def data_root() -> Path:
        return Path(__file__).resolve().parent.parent.parent / "data"

try:
    from noah.journal import log as _jlog
except Exception:                       # pragma: no cover
    def _jlog(*a, **k):
        pass

from noah.mind.memory import KnowledgeStore
from noah.mind.knowledge import SemanticLayer
from noah.mind.evolution import EvolutionEngine
from noah.mind.modules import ModuleRegistry


class Mind:
    """Фасад Разума: память + саморазвитие + модули по запросу."""

    def __init__(self, data_dir: str | Path | None = None,
                 profile: str = "default", cfg: dict | None = None,
                 version: str = "", usage_provider=None):
        cfg = dict(cfg or {})
        mcfg = dict(cfg.get("mind") or {})
        usage_cfg = dict(mcfg.get("usage_patterns") or {})
        usage_patterns_enabled = bool(usage_cfg.get("enabled", False))
        if not usage_patterns_enabled:
            usage_provider = None
        root = Path(data_dir) if data_dir else Path(data_root()) / "mind"
        root.mkdir(parents=True, exist_ok=True)
        self.dir = root
        self.profile = str(profile or "default")
        self.knowledge = KnowledgeStore(root / "memory.db", profile=self.profile)
        self.semantic = SemanticLayer(self.knowledge, profile=self.profile)
        self.evolution = EvolutionEngine(
            root, knowledge=self.knowledge, brain=self._ask_brain,
            cfg=mcfg, version=version, base_dir=BASE_DIR,
            usage_provider=usage_provider,
            usage_patterns_enabled=usage_patterns_enabled,
            brain_local_only=True,
        )
        self.modules = ModuleRegistry(
            root, base_dir=BASE_DIR,
            modules_dir=(mcfg.get("modules_dir") or None),
            store=self.knowledge)
        self._brain_lock = threading.Lock()
        self._router = None
        self._router_sig: str = ""
        self._pending_confirm: str | None = None
        self._dialogue_mem = None

    def set_dialogue_memory(self, mem) -> None:
        """Привязать историю диалогов (noah.memory.Memory) для поиска и консолидации."""
        self._dialogue_mem = mem

    def set_profile(self, profile: str) -> None:
        """Переключить активный профиль Разума (KnowledgeStore + SemanticLayer)."""
        prof = str(profile or "default")
        self.profile = prof
        self.knowledge.profile = prof
        self.semantic.profile = prof

    def reset_router(self) -> None:
        """Сбросить кэш маршрутизатора (после смены настроек мозгов)."""
        with self._brain_lock:
            self._router = None
            self._router_sig = ""

    def mark_user_activity(self, ts: float | None = None) -> None:
        """Сообщить движку саморазвития о диалоге с пользователем."""
        try:
            self.evolution.mark_user_activity(ts=ts)
        except Exception:
            pass

    # ------------------------------------------------------------ мозг (роль selfdev)
    def _ask_brain(self, system: str, user: str, *,
                   local_only: bool = False) -> str | None:
        """Вызов selfdev; при анализе desktop-агрегатов принудительно исключает облако."""
        import json as _json
        _cfg: dict = {}
        try:
            from noah.config import load as load_config
            _cfg = load_config() or {}
        except Exception:
            _cfg = {}

        brains_cfg = _cfg.get("brains") or {}
        privacy_cfg = _cfg.get("privacy") or {}
        try:
            sig = _json.dumps({"brains": brains_cfg, "privacy": privacy_cfg}, sort_keys=True, ensure_ascii=False)
        except Exception:
            sig = ""

        with self._brain_lock:
            router = self._router
            same = bool(router is not None and (not sig or sig == self._router_sig))
        if not same:
            try:
                from noah.brains import Router
                router = Router(brains_cfg, privacy_cfg)
                with self._brain_lock:
                    self._router = router
                    self._router_sig = sig
            except Exception as exc:
                _jlog("разум", "router_init_error",
                      detail=f"{type(exc).__name__}: {exc}", level="e")
                return None

        try:
            prep = getattr(router, "prepare_role_server", None)
            if callable(prep):
                prep("selfdev", cfg=_cfg)
        except Exception as exc:
            _jlog("разум", "selfdev_server_warn",
                  detail=f"{type(exc).__name__}: {exc}", level="w")

        try:
            chat_kwargs = {"tools": None, "role": "selfdev", "on_delta": None}
            if local_only:
                chat_kwargs["local_only"] = True
            content, _tcs, _label = router.chat(
                [{"role": "system", "content": system},
                 {"role": "user", "content": user}],
                **chat_kwargs)
            return content
        except Exception as exc:
            _jlog("разум", "brain_error",
                  detail=f"{type(exc).__name__}: {exc}", level="e")
            return None

    # ------------------------------------------------------------ быстрые пути
    def preprocess(self, text: str) -> str | None:
        """Быстрые ответы Разума до мозга; None — пусть отвечает мозг."""
        t = str(text or "").strip()
        low = t.lower().strip(" !.?…")
        if not low:
            return None

        # 1) «запомни(, что) …» / «помни, что …»
        m = re.match(r"^(?:ной[,!\s]+)?(?:ну\s+)?(?:пожалуйста\s+)?"
                     r"(?:запомни(?:,?\s*что)?|помни(?:,?\s*что)?|запиши(?:\s+в\s+память)?(?:,?\s*что)?)[,:\s]+(.+)$",
                     t, flags=re.IGNORECASE)
        if m:
            content = m.group(1).strip().rstrip(" .")
            if content:
                nid = self.knowledge.remember(content, source="пользователь", importance=2)
                if nid:
                    try:
                        self.semantic.index_note(nid, content, source="пользователь")
                        self.semantic.cognify(content, source="пользователь", store_note=False, note_id=nid)
                    except Exception:
                        pass
                    return (f"Запомнил в постоянную память: «{content[:160]}». "
                            "Переживёт любой перезапуск.")
                return "С этим уже знаком — вторую копию в память не кладу."

        # 2) саморазвитие вкл/выкл/статус
        if re.search(r"(?:включи|запусти|включить)\s+(?:режим\s+)?саморазвит", low):
            self.evolution.set_evolve(True)
            return ("Саморазвитие включено: буду раз в час тихо оглядывать себя "
                    "и собирать идеи. Код сам не правлю — каждое изменение "
                    "сначала показываю вам.")
        if re.search(r"(?:выключи|останови|отключи)\s+(?:режим\s+)?саморазвит", low):
            self.evolution.set_evolve(False)
            return "Саморазвитие выключено. Память и модули по запросу продолжат работать."
        if re.search(r"(?:статус|состояние)\s+(?:саморазвит|разума)", low) \
                or low in ("статус разума", "как ты развиваешься"):
            return self.evolution.status_summary()

        # 3) самоанализ
        if re.search(r"(проверь|проверьте)\s+(себя|себя,?\s*ноя|себя\s*ноя)", low) \
                or low in ("самоанализ", "отчёт о развитии", "самообследование") \
                or re.search(r"(?:сделай|запусти)\s+самоанализ", low):
            return self.evolution.review_now(trigger="пользователь")

        # 4) результат самоанализа
        if low in ("что ты надумал", "что надумал", "результат самоанализа",
                   "результаты самоанализа", "последний отчёт") \
                or re.search(r"(?:что)\s+(?:ты\s+)?надума(?:л|ешь)", low):
            return self.evolution.last_report()

        # 5) идеи: список / принять / отклонить / сделано
        m_app = re.search(r"(?:приня(?:ть|л)|одобри(?:ть|л)?)\s+(?:идею|предложение)\s*№?\s*(\d+)", low)
        if m_app:
            num = int(m_app.group(1))
            res = self.evolution.idea_approve(num, by="пользователь")
            if res.get("status") == "ok":
                return (f"Идея №{num} одобрена: файл-предложение готов в "
                        "data/mind/proposals. Код сам не правлю — реализуем "
                        "вместе на обслуживании.")
            return f"Идеи №{num} нет — посмотрите список: скажите «идеи»."
        m_rej = re.search(r"(?:отклони(?:ть|л)?|нет)\s+(?:идею|предложение)\s*№?\s*(\d+)", low)
        if m_rej:
            num = int(m_rej.group(1))
            return ("Идея отклонена, в бэклоге помечена."
                    if self.evolution.idea_reject(num)
                    else f"Идеи №{num} не нашлось.")
        if re.search(r"идея\s*№?\s*(\d+)\s+сделана", low) or \
                re.search(r"(?:сделано|выполнено)\s+идея\s*№?\s*(\d+)", low):
            num = int(re.search(r"№?\s*(\d+)", low).group(1))
            return ("Поздравляю нас: идея закрыта."
                    if self.evolution.idea_done(num)
                    else f"Идеи №{num} не нашлось.")
        if low in ("идеи", "список идей", "что ты хочешь улучшить", "бэклог"):
            items = self.evolution.ideas(limit=8)
            if not items:
                return ("Бэклог улучшений пуст. Включите саморазвитие — и "
                        "после самоанализа идеи появятся здесь.")
            lines = ["Мой бэклог улучшений (новая — жду вашего решения):"]
            for it in items:
                mark = {"новая": "•", "одобрена": "✔", "отклонена": "✗",
                        "сделана": "★"}.get(it["status"], "•")
                lines.append(f"{mark} №{it['id']} [{it['status']}] "
                             f"{it['title'][:80]}")
            lines.append("Одобрить: «принять идею N», отклонить: «отклонить идею N».")
            return "\n".join(lines)

        # 6) модули по запросу
        m = re.match(r"^(?:запусти(?:ть)?|выполни(?:ть)?)\s+модуль\s+(.+)$", low)
        if m:
            name = m.group(1).strip(" «»\"")
            confirmed = low.startswith("подтверждаю") or "подтверждаю" in low
            res = self.modules.run_async(name, confirmed=confirmed)
            if res.get("status") == "started":
                return res["message"]
            return res.get("message", "Модуль не запустился.")
        if low.startswith("подтверждаю") and self._pending_confirm:
            name = self._pending_confirm
            self._pending_confirm = None
            res = self.modules.run_async(name, confirmed=True)
            return res.get("message", "Запускаю.")
        if low in ("результат модуля", "результаты модуля"):
            return self.modules.last_result()
        mod = self.modules.find_by_phrase(low)
        if mod is not None and re.search(
                r"(провер|покажи|запусти|диагност|здоров|сводк)", low):
            res = self.modules.run_async(mod["name"],
                                         confirmed="подтверждаю" in low)
            if res.get("status") == "need_confirm":
                self._pending_confirm = mod["name"]
            return res.get("message", "Запускаю модуль.")

        # 7) «что ты помнишь» — ТОЛЬКО общие запросы о всей памяти, не предметные вопросы
        if re.fullmatch(
            r"(?:ной[,!\s]+)?(?:что\s+(?:ты\s+)?(?:помнишь|знаешь)(?:\s+(?:про\s+меня|обо\s+мне))?|"
            r"моя\s+память|твоя\s+память|покажи\s+память|что\s+помнишь)",
            low,
        ):
            return self.knowledge.digest()

        # 8) «найди в диалогах …» / «что мы обсуждали про …»
        m_dlg = re.match(
            r"^(?:ной[,!\s]+)?(?:найди|поищи|вспомни)\s+в\s+диалог[аеиух]*\s+(?:про\s+|о\s+|об\s+)?(.+)$",
            low,
        ) or re.match(
            r"^(?:ной[,!\s]+)?что\s+мы\s+(?:обсуждали|говорили)\s+(?:про|о|об)\s+(.+?)[\s?!.]*$",
            low,
        )
        if m_dlg and self._dialogue_mem is not None:
            q_str = m_dlg.group(1).strip()
            hits = self._dialogue_mem.search_dialogues(q_str, limit=6)
            if not hits:
                return f"В прошлых диалогах этого профиля упоминаний «{q_str}» не нашлось."
            lines = [f"Нашла в прошлых диалогах по запросу «{q_str}»:"]
            for h in hits:
                who = "Вы" if h.get("role") == "user" else "Ной"
                lines.append(f"• [{who}] {str(h.get('content') or '')[:140]}")
            return "\n".join(lines)

        return None

    # ------------------------------------------------------------ контекст мозга
    def context_block(self, user_text: str, top_k: int | None = None) -> str | None:
        """Блок «Память Ной» для контекста диалога (короткий, релевантный).

        Объединяет семантический поиск по долговременной памяти,
        multi-hop граф знаний и активную карточку-личность.
        """
        try:
            k = int(top_k or 6)
            sem = self.semantic.context_block(user_text, top_k=k)
            graph = self.knowledge.graph_context(user_text)
            if sem:
                parts = [sem]
                if graph and graph not in sem:
                    parts.append(graph)
            else:
                parts = [self.knowledge.context_block(user_text, top_k=k)]
                if graph:
                    parts.append(graph)
            # v0.37.0: активная карточка-личность — в тот же блок контекста;
            # карточки нет — блок не меняется ни на символ.
            try:
                from noah import personas as _personas
                persona = _personas.persona_block()
                if persona:
                    parts.append(persona)
            except Exception:
                pass
            return "\n\n".join(p for p in parts if p) or None
        except Exception:
            return None

    def cognify_turn(self, user_text: str) -> dict | None:
        """Авто-извлечение триплетов/фактов из реплики пользователя (если явные)."""
        try:
            from noah.mind.knowledge import extract_knowledge_triplets
            txt = str(user_text or "").strip()
            if len(txt) < 10:
                return None
            triplets = extract_knowledge_triplets(txt)
            if not triplets:
                return None
            return self.semantic.cognify(txt, source="диалог", store_note=True)
        except Exception:
            return None

    # ------------------------------------------------------------ пульс задач
    def pulse(self) -> dict | None:
        """Вызывается задачей selfdev в TaskManager (раз в 30 минут)."""
        try:
            return self.evolution.pulse()
        except Exception:
            return None

    # ------------------------------------------------------------ API для ядра/UI
    def mind_action(self, action: str = "status", **kw) -> dict:
        """Команды Разума: msg_type 'mind' в шине / tool-обработчик 'mind'."""
        a = str(action or "status").lower()
        try:
            if a == "remember":
                txt = str(kw.get("content", ""))
                nid = self.knowledge.remember(txt,
                                              topic=kw.get("topic"),
                                              kind=kw.get("kind", "факт"),
                                              importance=int(kw.get("importance", 1)),
                                              source=str(kw.get("source", "ядро")))
                if nid:
                    self.semantic.index_note(nid, txt, source=str(kw.get("source", "ядро")))
                    self.semantic.cognify(txt, source=str(kw.get("source", "ядро")), store_note=False, note_id=nid)
                return {"status": "ok", "id": nid} if nid else \
                    {"status": "ignored", "message": "пусто или дубликат"}
            if a == "cognify":
                return self.semantic.cognify(
                    str(kw.get("text", "")),
                    source=str(kw.get("source", "диалог")),
                    topic=kw.get("topic"),
                    importance=int(kw.get("importance", 1)),
                    store_note=bool(kw.get("store_note", True)),
                )
            if a == "ingest_doc":
                return self.semantic.ingest_document(
                    str(kw.get("path", "")),
                    source=str(kw.get("source", "")),
                    topic=kw.get("topic"),
                )
            if a == "semantic_search":
                res = self.semantic.retrieve(
                    str(kw.get("query", "")),
                    top_k=int(kw.get("top_k", 6)),
                    hops=int(kw.get("hops", 2)),
                )
                return {"status": "ok", **res}
            if a == "graph_traverse":
                seeds = kw.get("seeds") or [str(kw.get("name", ""))]
                if isinstance(seeds, str):
                    seeds = [seeds]
                paths = self.semantic.traverse_graph(
                    [str(s) for s in seeds if str(s).strip()],
                    hops=int(kw.get("hops", 2)),
                    max_paths=int(kw.get("max_paths", 12)),
                )
                return {"status": "ok", "paths": paths}
            if a == "search":
                return {"status": "ok",
                        "items": self.knowledge.search(str(kw.get("query", "")),
                                                       top_k=int(kw.get("top_k", 6)))}
            if a == "digest":
                return {"status": "ok", "text": self.knowledge.digest()}
            if a == "forget":
                return {"status": "ok" if self.knowledge.forget(int(kw["id"]))
                        else "not_found"}
            if a == "edit":
                nid = int(kw["id"])
                new_txt = str(kw.get("content", ""))
                ok = self.knowledge.edit(nid, new_txt)
                if ok and new_txt.strip():
                    self.semantic.index_note(nid, new_txt, source=str(kw.get("source", "правка")))
                return {"status": "ok" if ok else "not_found"}
            if a == "history":
                return {"status": "ok", "items": self.knowledge.history(int(kw["id"]))}
            if a == "reflections":
                return {"status": "ok",
                        "items": self.knowledge.reflections(int(kw.get("limit", 10)))}
            if a == "reflection_add":
                nid = self.knowledge.add_reflection(
                    str(kw.get("kind", "mobile_usage")),
                    str(kw.get("title", "отчёт")),
                    str(kw.get("body", "")),
                    profile=self.profile)
                return {"status": "ok", "id": nid} if nid else \
                    {"status": "ignored", "message": "пустой размышление"}
            if a == "remember_mobile":
                # привычки телефонного использования → общая память
                nid = self.knowledge.remember(
                    str(kw.get("content", "")),
                    topic=kw.get("topic"), kind=kw.get("kind", "привычка"),
                    importance=int(kw.get("importance", 2)),
                    source=str(kw.get("source", "самосовершенствование")))
                return {"status": "ok", "id": nid} if nid else \
                    {"status": "ignored", "message": "пусто или дубликат"}
            if a == "graph_link":
                ok = self.knowledge.graph_link(str(kw.get("src", "")),
                                               str(kw.get("dst", "")),
                                               str(kw.get("relation", "связь")))
                return {"status": "ok"} if ok else {
                    "status": "ignored", "message": "пустая сущность — связь не создана"}
            if a == "graph_query":
                node = self.knowledge.graph_node(str(kw.get("name", "")))
                return {"status": "ok", "node": node} if node else \
                    {"status": "not_found", "message": "сущность не найдена в графе знаний"}
            if a == "graph_stats":
                st = self.knowledge.graph_stats()
                if not st.get("nodes"):
                    try:
                        for n in (self.knowledge.notes(limit=60) or []):
                            txt = str(n.get("content") or "").strip()
                            if txt:
                                self.semantic.cognify(
                                    txt,
                                    source=str(n.get("source") or "память"),
                                    store_note=False,
                                    note_id=int(n.get("id") or 0),
                                )
                        st = self.knowledge.graph_stats()
                    except Exception:
                        pass
                return {"status": "ok", **st}
            if a == "graph_export":
                return {"status": "ok", "graph": self.knowledge.graph_export()}
            if a == "graph_import":
                added = self.knowledge.graph_import(kw.get("graph") or {})
                return {"status": "ok", "added": added}
            if a == "review_now":
                bg = bool(kw.get("background", not bool(kw.get("sync", False))))
                return {"status": "ok",
                        "text": self.evolution.review_now(trigger="ядро", background=bg)}
            if a == "review_status":
                return {"status": "ok", "text": self.evolution.status_summary(),
                        "last_report": self.evolution.last_report()}
            if a in ("evolve_on", "evolve_off"):
                st = self.evolution.set_evolve(a == "evolve_on")
                return {"status": "ok", "evolve": bool(st.get("evolve"))}
            if a == "ideas":
                return {"status": "ok",
                        "items": self.evolution.ideas(status=kw.get("status"))}
            if a == "idea_add":
                nid = self.evolution.idea_add(str(kw.get("title", "")),
                                              str(kw.get("detail", "")),
                                              origin=str(kw.get("origin", "пользователь")))
                return {"status": "ok", "id": nid} if nid else {"status": "ignored"}
            if a == "approve_idea":
                return self.evolution.idea_approve(int(kw["id"]), by="ядро")
            if a == "reject_idea":
                return {"status": "ok" if self.evolution.idea_reject(int(kw["id"]))
                        else "not_found"}
            if a == "done_idea":
                return {"status": "ok" if self.evolution.idea_done(
                            int(kw["id"]), str(kw.get("note", ""))) else "not_found"}
            if a == "modules":
                return {"status": "ok", "items": self.modules.list_modules()}
            if a == "run_module":
                if kw.get("sync"):
                    return self.modules.run(str(kw.get("name", "")),
                                            confirmed=bool(kw.get("confirmed")))
                return self.modules.run_async(str(kw.get("name", "")),
                                              confirmed=bool(kw.get("confirmed")))
            if a == "module_result":
                return {"status": "ok", "text": self.modules.last_result()}
            if a == "consolidate":
                from noah.mind.memory import MemoryConsolidator
                cons = MemoryConsolidator()
                return cons.consolidate(
                    self.knowledge,
                    dialogue_memory=self._dialogue_mem,
                    brain=(self._ask_brain if kw.get("use_brain") else None),
                )
            if a == "daily_digest":
                from noah.mind.memory import MemoryConsolidator
                cons = MemoryConsolidator()
                return cons.build_daily_digest(
                    self.knowledge,
                    parked_tasks=kw.get("parked_tasks"),
                    reminders=kw.get("reminders"),
                    hours=int(kw.get("hours", 24) or 24),
                )
            if a == "what_i_know":
                lim = max(10, min(300, int(kw.get("limit", 100) or 100)))
                return {
                    "status": "ok",
                    "notes": self.knowledge.notes(limit=lim),
                    "graph": self.knowledge.graph_stats(),
                    "reflections": self.knowledge.reflections(limit=10),
                }
            if a == "dialogue_search":
                q = str(kw.get("query", "")).strip()
                if not self._dialogue_mem:
                    return {"status": "ok", "items": [], "message": "Диалоговая БД не привязана."}
                items = self._dialogue_mem.search_dialogues(q, limit=int(kw.get("limit", 12)))
                return {"status": "ok", "items": items}
            if a == "checkpoints":
                return {"status": "ok", "items": self.evolution.list_checkpoints(limit=int(kw.get("limit", 20)))}
            if a == "checkpoint_create":
                cp = self.evolution.create_checkpoint(
                    label=str(kw.get("label", "manual")),
                    files=kw.get("files"),
                )
                return {"status": "ok", "checkpoint": cp}
            if a == "rollback_checkpoint":
                return self.evolution.rollback_checkpoint(str(kw["checkpoint_id"]))
            if a == "recovery_status":
                return {"status": "ok", "recovery": self.evolution.recovery.load()}
            if a == "triad_verify":
                patch_files = kw.get("patch_files") or {}
                if kw.get("run_sandbox", True):
                    return self.evolution.propose_and_verify_patch(
                        title=str(kw.get("title", "patch")),
                        patch_files=patch_files,
                        description=str(kw.get("description", "")),
                        test_targets=kw.get("test_targets"),
                    )
                from noah.mind.evolution import triad_review
                return {"status": "ok", "triad": triad_review(patch_files, brain=(self._ask_brain if kw.get("use_brain") else None))}
            if a == "status":
                return {"status": "ok",
                        "evolve": self.evolution.evolve_enabled(),
                        "memory": self.knowledge.stats(),
                        "evolution": self.evolution.status_summary(),
                        "checkpoints": len(self.evolution.list_checkpoints(limit=50)),
                        "modules": [m["name"] for m in self.modules.list_modules()]}
            return {"status": "unknown_action", "action": a}
        except KeyError as exc:
            return {"status": "error", "message": f"нет аргумента {exc}"}
        except Exception as exc:                     # noqa: BLE001 — не падаем
            return {"status": "error", "message": f"{type(exc).__name__}: {exc}"}

    def status_summary(self) -> str:
        try:
            st = self.knowledge.stats()
            return (f"Разум Ной активен: память {st['notes']} фактов, "
                    f"{st['reflections']} размышлений; "
                    + self.evolution.status_summary())
        except Exception:
            return "Разум Ной активен (память ещё не читалась)."

    def close(self) -> None:
        try:
            self.knowledge.close()
        except Exception:
            pass

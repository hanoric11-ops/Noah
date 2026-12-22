"""Personal-store operations and deterministic personal chat shortcuts."""
from __future__ import annotations

from collections.abc import Callable
from typing import Any


def personal_chat_fast(core: Any, text: str, *, path_class: Any) -> str | None:
    """Implementation delegated by the compatible NoahCore method."""
    self = core
    Path = path_class
    import difflib
    import re as _re
    raw = str(text or "").strip()
    if not raw:
        return None
    low = _re.sub(r"\s+", " ", raw.lower().replace("ё", "е")).strip()

    # 1) Мои проекты
    if _re.fullmatch(
        r"(?:покажи\s+)?(?:мои\s+проекты|список\s+проектов|какие\s+(?:у\s+меня\s+)?проекты)\s*[?.!]*",
        low,
    ):
        if self._personal is None:
            return "Раздел проектов сейчас недоступен."
        items = self._personal.projects_list(profile=self._profile)
        if not items:
            return ("Сохранённых проектов пока нет. Добавьте папку в разделе "
                    "«Проекты» — и сможете открывать её фразой «открой проект Имя».")
        lines = [f"Ваши проекты ({len(items)}):"]
        for p in items[:20]:
            mark = "✓" if Path(str(p.get("path", ""))).exists() else "?"
            lines.append(f"• {p.get('name', '?')} — {p.get('path', '')} [{mark}]")
        lines.append("Открыть: «открой проект Имя».")
        return "\n".join(lines)

    # 2) Открой проект [имя] (в т.ч. «открой proect» / «да, открой проект ...»)
    m_proj = _re.fullmatch(
        r"(?:ну\s+)?(?:пожалуйста\s+)?(?:да[,!\s]+)?(?:открой|открыть)\s+"
        r"(?:мой\s+)?(?:проект|proect|project)(?:\s+(.+?))?\s*[.!?]*",
        low,
    )
    if m_proj and not _re.search(r"\bи\s+(?:проверь|напиши|сделай|создай|перескажи|объясни)\b", low):
        if self._personal is None:
            return "Раздел проектов сейчас недоступен."
        items = self._personal.projects_list(profile=self._profile)
        q_orig = (m_proj.group(1) or "").strip(" «»\"'")
        # очищаем хвост вроде «proect»/«проект» если дублируется
        q = _re.sub(r"^(?:проект|proect|project)\s+", "", q_orig).strip()
        if not items:
            return ("Проектов пока нет. Откройте раздел «Проекты» и добавьте папку проекта — "
                    "после этого фраза «открой проект Имя» откроет её сразу.")
        proj = None
        if q:
            proj = self._personal.projects_find(q, profile=self._profile)
            if proj is None:
                # нечёткий подбор по имени проекта (опечатки/латиница)
                names = [str(p.get("name", "")) for p in items]
                close = difflib.get_close_matches(q, [n.lower() for n in names], n=1, cutoff=0.5)
                if close:
                    proj = next((p for p in items if str(p.get("name", "")).lower() == close[0]), None)
                elif q in ("proect", "project") and len(items) == 1:
                    proj = items[0]
        elif len(items) == 1:
            proj = items[0]
        else:
            names_txt = ", ".join(str(p.get("name", "?")) for p in items[:10])
            return f"У вас несколько проектов: {names_txt}. Напишите: «открой проект <имя>»."

        if proj is None:
            names_txt = ", ".join(str(p.get("name", "?")) for p in items[:10])
            return f"Проект «{q or q_orig}» не найден. Сохранённые проекты: {names_txt}."
        path = str(proj.get("path", "") or "")
        if path and Path(path).exists():
            self._open_path(path)
            return f"Открыл папку проекта «{proj.get('name', '?')}»: {path}"
        return f"Проект «{proj.get('name', '?')}» есть в списке, но путь на диске не найден: {path}"

    # 3) Мои навыки / Запусти навык <имя>
    if _re.fullmatch(
        r"(?:покажи\s+)?(?:мои\s+навыки|список\s+навыков|какие\s+(?:у\s+меня\s+)?навыки)\s*[?.!]*",
        low,
    ):
        if self._personal is None:
            return "Раздел навыков сейчас недоступен."
        items = self._personal.skills_list(profile=self._profile)
        if not items:
            return ("Пользовательских навыков пока нет. Создайте навык в разделе «Навыки» — "
                    "затем запускайте его командой «запусти навык Имя».")
        lines = [f"Ваши навыки ({len(items)}):"]
        for s in items[:20]:
            lines.append(f"• {s.get('name', '?')} (#{s.get('id', '?')})")
        lines.append("Запуск: «запусти навык Имя».")
        return "\n".join(lines)

    m_skill = _re.fullmatch(
        r"(?:ну\s+)?(?:пожалуйста\s+)?(?:запусти(?:ть)?|выполни(?:ть)?)\s+навык\s+(.+?)\s*[.!?]*",
        low,
    )
    if m_skill:
        if self._personal is None:
            return "Раздел навыков сейчас недоступен."
        q = m_skill.group(1).strip(" «»\"'")
        sk = self._personal.skills_find(q, profile=self._profile)
        if sk is None:
            items = self._personal.skills_list(profile=self._profile)
            known = ", ".join(str(s.get("name", "?")) for s in items[:10]) or "пока нет"
            return f"Навык «{q}» не найден. Доступные навыки: {known}."
        logs = self._run_skill_steps(sk)
        return f"Навык «{sk.get('name', q)}» выполнен: " + ("; ".join(logs) if logs else "готово.")

    # 4) Найди / Открой файл <имя>
    m_file = _re.fullmatch(
        r"(?:ну\s+)?(?:пожалуйста\s+)?(найди|найти|поищи|открой|открыть)\s+файл\s+([^,\n]{1,80}?)\s*[.!?]*",
        low,
    )
    if m_file and not _re.search(
        r"\bи\s+(?:прочитай|перескажи|проверь|удали|скопируй|переименуй|объясни|дополни|исправь|отредактируй|переведи|посчитай)\b",
        low,
    ):
        verb = m_file.group(1)
        q = m_file.group(2).strip(" «»\"'")
        if not q:
            return None
        idx = self._get_fileindex()
        items = idx.search(q, limit=10)
        if not items:
            st = idx.status() or {}
            note = " Индекс ещё строится в фоне." if st.get("scanning") else ""
            return f"Файл по запросу «{q}» в индексе не найден (проиндексировано файлов: {st.get('files', 0)}).{note}"
        if verb in ("открой", "открыть"):
            top = items[0]
            p = str(top.get("path", "") or "")
            if p and Path(p).exists():
                self._open_path(p)
                return f"Открыл файл: {p}"
            return f"Нашёл запись «{top.get('name', q)}» ({p}), но файл больше не существует на диске."
        lines = [f"Нашёл по запросу «{q}» ({len(items)}):"]
        for it in items[:8]:
            lines.append(f"• {it.get('name', '?')} — {it.get('path', '')}")
        return "\n".join(lines)

    # 5) Закрыть облачко уведомления / напоминания («закрой это напоминание»)
    if _re.fullmatch(
        r"(?:ну\s+)?(?:пожалуйста\s+)?(?:закрой|убери|скрой|спрячь)\s+"
        r"(?:это\s+|все\s+|всё\s+)?(?:напоминани[ея]|уведомлени[ея]|облачко|баннер)\s*[.!?]*",
        low,
    ):
        bus = getattr(self, "_bus", None)
        if bus is not None:
            try:
                bus.send({"type": "notify.close_all"})
            except Exception:
                pass
        return "Закрыл уведомление на экране."

    return None


def save_wizard(core: Any, message: dict, *, journal_log: Callable[..., Any]) -> bool:
    """Implementation delegated by the compatible NoahCore method."""
    self = core
    try:
        name = str(message.get("name", "") or "").strip()
        city = str(message.get("city", "") or "").strip()
        prefs = message.get("prefs") or {}
        prof = self._config.setdefault("profiles", {})
        data = prof.setdefault("data", {}).setdefault(self._profile, {})
        data["user_name"] = name
        data["user_city"] = city
        data["wizard_done"] = True
        # глобальные user_name/user_city (для мозга и погоды)
        self._config["user_name"] = name
        self._config["user_city"] = city
        from noah.config import save as _save
        _save(self._config)
        # предпочтения → PersonalStore
        n = 0
        if prefs and self._personal is not None:
            for cat, vals in prefs.items():
                for v in vals:
                    try:
                        self._personal.prefs_add(str(cat), str(v),
                                                 profile=self._profile)
                        self._sync_pref_to_mind(str(cat), str(v))
                        n += 1
                    except Exception:
                        pass
        message["_prefs_saved"] = n
        journal_log("ядро", "wizard_saved",
                    detail=f"профиль {self._profile!r} имя={name!r} "
                           f"город={city!r} предпочтений={n}")
        return True
    except Exception as exc:
        journal_log("ядро", "wizard_save_error",
                    detail=f"{type(exc).__name__}: {exc}", level="e")
        return False


def personal_list(core: Any, kind: str, *, journal_log: Callable[..., Any]) -> list[dict]:
    """Implementation delegated by the compatible NoahCore method."""
    self = core
    if self._personal is None:
        return []
    try:
        if kind == "prefs":
            return self._personal.prefs_list(profile=self._profile)
        if kind == "contacts":
            return self._personal.contacts_list(profile=self._profile)
        if kind == "skills":
            return self._personal.skills_list(profile=self._profile)
        if kind == "projects":
            return self._personal.projects_list(profile=self._profile)
    except Exception as exc:
        journal_log("ядро", "personal_list_error",
                    detail=f"{kind}: {type(exc).__name__}: {exc}",
                    level="e")
    return []


def personal_mutate(core: Any, action: str, message: dict, *, app_data_dir: Callable[..., Any], journal_log: Callable[..., Any]) -> dict:
    """Implementation delegated by the compatible NoahCore method."""
    self = core
    if self._personal is None:
        return {"ok": False, "kind": action,
                "message": "личная база не доступна"}
    try:
        if action == "prefs.add":
            _pcat = str(message.get("category", ""))
            _pval = str(message.get("value", ""))
            self._personal.prefs_add(_pcat, _pval,
                                     profile=self._profile)
            self._sync_pref_to_mind(_pcat, _pval)
            return {"ok": True, "kind": "prefs",
                    "message": "Предпочтение добавлено."}
        if action == "prefs.delete":
            ok = self._personal.prefs_delete(int(message.get("id", 0)),
                                             profile=self._profile)
            return {"ok": bool(ok), "kind": "prefs",
                    "message": "Предпочтение удалено." if ok
                               else "Не удалось удалить."}
        if action == "contacts.add":
            raw_cid = message.get("id")
            cid = int(raw_cid) if raw_cid else None
            saved_id = self._personal.contacts_add(
                str(message.get("name", "")),
                str(message.get("phone", "")),
                str(message.get("email", "")),
                str(message.get("note", "")),
                profile=self._profile,
                item_id=cid,
                **({"strict": True} if message.get("strict") is True else {}),
            )
            if saved_id > 0:
                status = "Контакт обновлён." if cid else "Контакт добавлен."
            elif not str(message.get("name") or "").strip() or message.get("strict") is not True:
                status = "Укажите имя контакта."
            elif cid:
                status = "Контакт больше не существует."
            else:
                status = "Контакт с таким именем уже есть. Выберите его для редактирования."
            return {"ok": saved_id > 0, "kind": "contacts", "id": saved_id, "message": status}
        if action == "contacts.delete":
            ok = self._personal.contacts_delete(int(message.get("id", 0)),
                                                profile=self._profile)
            return {"ok": bool(ok), "kind": "contacts",
                    "message": "Контакт удалён." if ok
                               else "Не удалось удалить."}
        if action == "contacts.import":
            imp_path = str(message.get("path", "") or "").strip()
            if imp_path.lower().endswith(".json"):
                n = self._personal.contacts_import_json(imp_path, profile=self._profile)
            else:
                n = self._personal.contacts_import_vcf(imp_path, profile=self._profile)
            return {"ok": n > 0, "kind": "contacts",
                    "message": f"Импортировано контактов: {n}."}
        if action == "contacts.export":
            fmt = str(message.get("format", "vcf") or "vcf").strip().lower()
            if fmt not in ("vcf", "json"):
                fmt = "vcf"
            exp_dir = app_data_dir() / "exports"
            exp_dir.mkdir(parents=True, exist_ok=True)
            target = exp_dir / f"contacts_{self._profile}.{fmt}"
            if fmt == "json":
                n, out_p = self._personal.contacts_export_json(target, profile=self._profile)
            else:
                n, out_p = self._personal.contacts_export_vcf(target, profile=self._profile)
            return {"ok": True, "kind": "contacts", "path": str(out_p),
                    "message": f"Экспортировано контактов: {n} → {out_p}"}
        if action == "skills.add":
            self._personal.skills_add(str(message.get("name", "")),
                                      self._parse_steps(message.get("steps")),
                                      str(message.get("author", "вы")),
                                      profile=self._profile)
            return {"ok": True, "kind": "skills",
                    "message": "Навык сохранён."}
        if action == "skills.delete":
            ok = self._personal.skills_delete(int(message.get("id", 0)),
                                              profile=self._profile)
            return {"ok": bool(ok), "kind": "skills",
                    "message": "Навык удалён." if ok
                               else "Не удалось удалить."}
        if action == "skills.run":
            sk = self._personal.skills_find(str(message.get("id", "")),
                                            profile=self._profile)
            if not sk:
                return {"ok": False, "kind": "skills",
                        "message": "Навык не найден."}
            step_logs = self._run_skill_steps(sk)
            summary = "; ".join(step_logs) if step_logs else "шагов нет"
            return {"ok": True, "kind": "skills", "skill": sk,
                    "message": f"Навык «{sk.get('name')}» выполнен: {summary[:220]}"}
        if action == "projects.add":
            project_id = message.get("id")
            options = {"item_id": int(project_id)} if project_id is not None else {}
            if message.get("strict") is True:
                options["strict"] = True
            saved = self._personal.projects_add(str(message.get("name", "")),
                                                str(message.get("path", "")),
                                                str(message.get("note", "")),
                                                profile=self._profile, **options)
            return {"ok": saved > 0, "kind": "projects", "id": saved,
                    "message": ("Проект обновлён." if project_id is not None else "Проект добавлен.")
                    if saved else "Не удалось сохранить: проверьте имя, путь и совпадения в списке."}
        if action == "projects.delete":
            ok = self._personal.projects_delete(int(message.get("id", 0)),
                                                profile=self._profile)
            return {"ok": bool(ok), "kind": "projects",
                    "message": "Проект удалён." if ok
                               else "Не удалось удалить."}
        if action == "projects.open":
            pid = int(message.get("id") or 0)
            p = next((item for item in self._personal.projects_list(profile=self._profile)
                      if item["id"] == pid), None)
            if p:
                from noah.project_folders import project_folder_path
                status = project_folder_path(p.get("path"))
                if not status:
                    return {"ok": False, "kind": "projects", "message": "Папка проекта недоступна."}
                self._open_path(status)
                return {"ok": True, "kind": "projects",
                        "message": f"Открыт проект «{p.get('name')}»."}
            return {"ok": False, "kind": "projects",
                    "message": "Проект не найден."}
    except Exception as exc:
        journal_log("ядро", "personal_mutate_error",
                    detail=f"{action}: {type(exc).__name__}: {exc}",
                    level="e")
        return {"ok": False, "kind": action,
                "message": f"Ошибка: {exc}"}


def parse_steps(raw) -> list[dict]:
    """Split the legacy newline-separated skill steps into text/target items."""
    steps = []
    for line in str(raw or "").splitlines():
        line = line.strip()
        if line:
            steps.append({"text": line, "target": line})
    return steps


def run_skill_steps(core: Any, sk: dict) -> list[str]:
    """Исполнить шаги пользовательского навыка (открыть/сказать/поиск/напомнить)."""
    self = core
    logs: list[str] = []
    bus = getattr(self, "_bus", None)
    raw_steps = sk.get("steps") or []
    if isinstance(raw_steps, str):
        step_list = self._parse_steps(raw_steps)
    elif isinstance(raw_steps, list):
        step_list = raw_steps
    else:
        step_list = []
    for st in step_list:
        if isinstance(st, str):
            raw = st.strip()
        elif isinstance(st, dict):
            raw = str(st.get("text") or st.get("target") or "").strip()
        else:
            continue
        if not raw:
            continue
        head, sep, tail = raw.partition(":")
        cmd = head.strip().lower() if sep else ""
        arg = tail.strip() if sep else raw
        try:
            if cmd in ("открыть", "open", "запустить", "run"):
                if arg.startswith(("http://", "https://")) and self._action_execute:
                    res = self._action_execute("open_url", {"url": arg})
                elif self._action_execute:
                    res = self._action_execute("start_program", {"program": arg})
                else:
                    self._open_path(arg)
                    res = f"открыто: {arg}"
                logs.append(str(res)[:80])
            elif cmd in ("сказать", "say", "озвучить"):
                if bus is not None:
                    bus.send({"type": "voice.speak", "text": arg})
                logs.append(f"сказано: {arg[:40]}")
            elif cmd in ("поиск", "найти", "search") and self._action_execute:
                res = self._action_execute("web_search", {"query": arg})
                logs.append(str(res)[:80])
            elif cmd in ("напомнить", "напоминание", "remind"):
                rtxt, _, rwhen = arg.partition("|")
                if self._reminders is not None and rtxt.strip():
                    from noah.reminders import parse_due, parse_reminder_input
                    if rwhen.strip():
                        ts = parse_due(rwhen.strip())
                        clean_txt = rtxt.strip()
                    else:
                        clean_txt, expr = parse_reminder_input(arg)
                        ts = parse_due(expr) if expr else None
                    if ts is not None:
                        self._reminders.add(clean_txt, ts)
                        logs.append(f"напоминание: {clean_txt[:40]}")
                    else:
                        logs.append(f"не понял время: {arg[:40]}")
            else:
                if self._action_execute:
                    res = self._action_execute("start_program", {"program": raw})
                    logs.append(str(res)[:80])
        except Exception as exc:
            logs.append(f"ошибка ({raw[:30]}): {exc}")
    return logs

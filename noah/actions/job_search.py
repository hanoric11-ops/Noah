"""Инструмент поиска работы ai-job-search (Этап 1, приоритет хозяина).

Локальный помощник соискателя поверх SQLite с изоляцией по профилям:
  • профиль кандидата (должность, навыки, опыт, зарплата, формат, резюме);
  • трекер вакансий и откликов (saved / applied / interview / offer / rejected);
  • разбор совместимости (match & gap-анализ на русском и английском);
  • черновики сопроводительных писем без выдумывания опыта;
  • подготовка к техническому и STAR-собеседованию;
  • безопасные поисковые ссылки (hh.ru, Хабр Карьера, SuperJob) с DLP-проверкой.
"""
from __future__ import annotations

import json
import re
import sqlite3
import time
from pathlib import Path
from urllib.parse import quote_plus

from noah.actions import Action, register
from noah.paths import app_data_dir

VALID_STATUSES = ("saved", "applied", "interview", "offer", "rejected")
STATUS_LABELS = {
    "saved": "сохранена",
    "applied": "отклик отправлен",
    "interview": "собеседование",
    "offer": "оффер",
    "rejected": "отказ",
}
VALID_FORMATS = ("remote", "hybrid", "office", "any")

# Нормализация популярных технических и рабочих навыков (RU/EN синонимы).
_SKILL_ALIASES: dict[str, str] = {
    "python": "python",
    "питон": "python",
    "py": "python",
    "javascript": "javascript",
    "js": "javascript",
    "джаваскрипт": "javascript",
    "typescript": "typescript",
    "ts": "typescript",
    "тайпскрипт": "typescript",
    "fastapi": "fastapi",
    "фастапи": "fastapi",
    "django": "django",
    "джанго": "django",
    "flask": "flask",
    "фласк": "flask",
    "react": "react",
    "реакт": "react",
    "vue": "vue",
    "vuejs": "vue",
    "next": "nextjs",
    "nextjs": "nextjs",
    "node": "nodejs",
    "nodejs": "nodejs",
    "postgresql": "postgresql",
    "postgres": "postgresql",
    "постгрес": "postgresql",
    "sqlite": "sqlite",
    "sql": "sql",
    "скуль": "sql",
    "redis": "redis",
    "редис": "redis",
    "docker": "docker",
    "докер": "docker",
    "kubernetes": "kubernetes",
    "k8s": "kubernetes",
    "кубер": "kubernetes",
    "кубернетес": "kubernetes",
    "git": "git",
    "гит": "git",
    "linux": "linux",
    "линукс": "linux",
    "ci/cd": "ci/cd",
    "cicd": "ci/cd",
    "github actions": "github actions",
    "pytest": "pytest",
    "unittest": "unittest",
    "rest": "rest api",
    "rest api": "rest api",
    "graphql": "graphql",
    "grpc": "grpc",
    "websocket": "websockets",
    "websockets": "websockets",
    "asyncio": "asyncio",
    "асинхрон": "asyncio",
    "llm": "llm",
    "rag": "rag",
    "langchain": "langchain",
    "pytorch": "pytorch",
    "torch": "pytorch",
    "onnx": "onnx",
    "ml": "machine learning",
    "machine learning": "machine learning",
    "машинное обучение": "machine learning",
    "nlp": "nlp",
    "opencv": "opencv",
    "pandas": "pandas",
    "numpy": "numpy",
    "go": "go",
    "golang": "go",
    "rust": "rust",
    "c++": "c++",
    "cpp": "c++",
    "java": "java",
    "c#": "c#",
    "csharp": "c#",
    "html": "html",
    "css": "css",
    "tailwind": "tailwind",
    "figma": "figma",
    "фигма": "figma",
    "qa": "qa",
    "тестирование": "qa",
    "автотесты": "qa",
    "аналитика": "analytics",
    "analytics": "analytics",
    "excel": "excel",
    "эксель": "excel",
    "1с": "1c",
    "1c": "1c",
    "английский": "english",
    "english": "english",
}

_KNOWN_CANONICAL_SKILLS = sorted(set(_SKILL_ALIASES.values()))

_RU_STOPWORDS = {
    "и", "в", "во", "на", "с", "со", "к", "по", "для", "от", "до", "из", "у",
    "о", "об", "за", "при", "или", "а", "но", "не", "что", "как", "мы", "вы",
    "опыт", "работы", "знание", "умение", "навыки", "требования", "будет",
    "плюсом", "задачи", "компания", "команда", "проект", "проектов", "разработка",
    "разработки", "поддержка", "создание", "ведение", "участие", "работа",
    "удаленно", "удалённо", "гибрид", "офис", "полная", "занятость", "лет",
    "года", "год", "отличное", "уверенное", "понимание", "принципов", "хорошее",
    "and", "or", "the", "with", "for", "from", "experience", "skills", "work",
    "team", "using", "knowledge", "strong", "good", "required", "plus", "years",
}


def _db_path() -> Path:
    return app_data_dir() / "job_search.db"


def _resolve_profile(profile: str | None = None) -> str:
    raw = str(profile or "").strip()
    if not raw:
        try:
            from noah.config import load as _load_cfg
            cfg = _load_cfg() or {}
            raw = str((cfg.get("profiles") or {}).get("active") or "default").strip()
        except Exception:
            raw = "default"
    cleaned = re.sub(r"[^a-zA-Z0-9а-яА-ЯёЁ_.:-]+", "_", raw).strip("_")
    return (cleaned or "default")[:64]


def _connect() -> sqlite3.Connection:
    p = _db_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(p))
    conn.execute("""
        CREATE TABLE IF NOT EXISTS candidate_profiles (
            profile TEXT PRIMARY KEY,
            role TEXT DEFAULT '',
            skills TEXT DEFAULT '[]',
            experience_years REAL DEFAULT 0.0,
            salary_min INTEGER DEFAULT 0,
            work_format TEXT DEFAULT 'any',
            city TEXT DEFAULT '',
            resume_text TEXT DEFAULT '',
            updated REAL NOT NULL
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS vacancies (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            profile TEXT NOT NULL DEFAULT 'default',
            title TEXT NOT NULL,
            company TEXT DEFAULT '',
            url TEXT DEFAULT '',
            salary TEXT DEFAULT '',
            work_format TEXT DEFAULT 'any',
            requirements TEXT DEFAULT '',
            status TEXT NOT NULL DEFAULT 'saved',
            notes TEXT DEFAULT '',
            created REAL NOT NULL,
            updated REAL NOT NULL
        )
    """)
    conn.commit()
    return conn


def _parse_skills_input(skills: str | list[str] | None) -> list[str]:
    if not skills:
        return []
    if isinstance(skills, (list, tuple)):
        items = [str(x).strip() for x in skills if str(x).strip()]
    else:
        items = [x.strip() for x in re.split(r"[,;\n/|]+", str(skills)) if x.strip()]
    out: list[str] = []
    seen: set[str] = set()
    for it in items:
        low = it.lower().strip()
        canon = _SKILL_ALIASES.get(low, low)
        if canon and canon not in seen:
            seen.add(canon)
            out.append(canon)
    return out


def extract_skills(text: str) -> list[str]:
    """Извлечь нормализованные навыки из произвольного текста (RU/EN)."""
    low = str(text or "").lower()
    if not low.strip():
        return []
    found: list[str] = []
    seen: set[str] = set()

    # 1. Известные навыки и синонимы (по границам слов/символов)
    for alias, canon in _SKILL_ALIASES.items():
        if len(alias) <= 2 and alias not in ("go", "py", "js", "ts", "ml", "qa", "c#", "1с", "1c"):
            continue
        pat = r"(?<![a-zа-яё0-9_])" + re.escape(alias) + r"(?![a-zа-яё0-9_])"
        if re.search(pat, low):
            if canon not in seen:
                seen.add(canon)
                found.append(canon)

    # 2. Латинские технические термины (включая CamelCase / технологии)
    for m in re.finditer(r"\b[a-z][a-z0-9.+#/-]{1,24}\b", low):
        tok = m.group(0).strip(".-/")
        if not tok or tok in _RU_STOPWORDS or len(tok) < 2:
            continue
        canon = _SKILL_ALIASES.get(tok, tok)
        if canon in _KNOWN_CANONICAL_SKILLS and canon not in seen:
            seen.add(canon)
            found.append(canon)

    return found


def _load_candidate(conn: sqlite3.Connection, prof: str) -> dict:
    row = conn.execute(
        "SELECT role, skills, experience_years, salary_min, work_format, "
        "city, resume_text, updated FROM candidate_profiles WHERE profile = ?",
        (prof,),
    ).fetchone()
    if not row:
        return {
            "profile": prof, "role": "", "skills": [], "experience_years": 0.0,
            "salary_min": 0, "work_format": "any", "city": "",
            "resume_text": "", "updated": 0.0,
        }
    try:
        skills = json.loads(row[1] or "[]")
        if not isinstance(skills, list):
            skills = []
    except Exception:
        skills = []
    return {
        "profile": prof,
        "role": row[0] or "",
        "skills": [str(s).lower() for s in skills if str(s).strip()],
        "experience_years": float(row[2] or 0.0),
        "salary_min": int(row[3] or 0),
        "work_format": row[4] or "any",
        "city": row[5] or "",
        "resume_text": row[6] or "",
        "updated": float(row[7] or 0.0),
    }


def _profile_set(prof: str, role: str = "", skills: str | list[str] | None = None,
                 experience_years: float | None = None, salary_min: int | None = None,
                 work_format: str = "", city: str = "", resume_text: str = "") -> str:
    conn = _connect()
    try:
        cur = _load_candidate(conn, prof)
        new_role = str(role).strip()[:120] if role else cur["role"]
        parsed_skills = _parse_skills_input(skills)
        if resume_text:
            for sk in extract_skills(resume_text):
                if sk not in parsed_skills:
                    parsed_skills.append(sk)
        if parsed_skills:
            merged = list(cur["skills"]) if not skills else []
            for sk in parsed_skills:
                if sk not in merged:
                    merged.append(sk)
            new_skills = merged
        else:
            new_skills = cur["skills"]
        new_exp = cur["experience_years"]
        if experience_years is not None and str(experience_years).strip() != "":
            try:
                new_exp = float(experience_years)
            except (TypeError, ValueError):
                pass
        new_sal = cur["salary_min"]
        if salary_min is not None and str(salary_min).strip() != "":
            try:
                new_sal = int(float(salary_min))
            except (TypeError, ValueError):
                pass
        wf = str(work_format or cur["work_format"] or "any").strip().lower()
        if wf not in VALID_FORMATS:
            wf = "any"
        new_city = str(city).strip()[:80] if city else cur["city"]
        new_resume = str(resume_text).strip()[:12000] if resume_text else cur["resume_text"]
        now = time.time()
        conn.execute(
            """
            INSERT INTO candidate_profiles
                (profile, role, skills, experience_years, salary_min, work_format, city, resume_text, updated)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(profile) DO UPDATE SET
                role=excluded.role,
                skills=excluded.skills,
                experience_years=excluded.experience_years,
                salary_min=excluded.salary_min,
                work_format=excluded.work_format,
                city=excluded.city,
                resume_text=excluded.resume_text,
                updated=excluded.updated
            """,
            (prof, new_role, json.dumps(new_skills, ensure_ascii=False),
             max(0.0, new_exp), max(0, new_sal), wf, new_city, new_resume, now),
        )
        conn.commit()
    finally:
        conn.close()
    return (
        f"Профиль соискателя ({prof}) сохранён: "
        f"роль={new_role or 'не указана'}, навыков={len(new_skills)}, "
        f"опыт={new_exp:g} лет, формат={wf}"
        + (f", город={new_city}" if new_city else "")
    )


def _profile_get(prof: str) -> str:
    conn = _connect()
    try:
        c = _load_candidate(conn, prof)
    finally:
        conn.close()
    if not c["updated"]:
        return (
            f"Профиль соискателя ({prof}) пока пуст. "
            "Заполните через job_search(action='profile_set', role=..., skills=..., work_format=...)."
        )
    lines = [
        f"Профиль соискателя ({prof}):",
        f"- Целевая должность: {c['role'] or 'не указана'}",
        f"- Навыки ({len(c['skills'])}): {', '.join(c['skills']) if c['skills'] else 'не указаны'}",
        f"- Опыт: {c['experience_years']:g} лет",
        f"- Ожидания по зарплате: от {c['salary_min']}" if c["salary_min"] else "- Ожидания по зарплате: не указаны",
        f"- Формат работы: {c['work_format']}",
    ]
    if c["city"]:
        lines.append(f"- Город: {c['city']}")
    if c["resume_text"]:
        lines.append(f"- Резюме: {len(c['resume_text'])} симв. сохранено")
    return "\n".join(lines)


def _vacancy_add(prof: str, title: str, company: str = "", url: str = "",
                 salary: str = "", work_format: str = "any",
                 requirements: str = "", vacancy_text: str = "",
                 status: str = "saved", notes: str = "") -> str:
    title = str(title or "").strip()[:160]
    if not title:
        return "Укажите название вакансии (title)."
    st = str(status or "saved").strip().lower()
    if st not in VALID_STATUSES:
        st = "saved"
    wf = str(work_format or "any").strip().lower()
    if wf not in VALID_FORMATS:
        wf = "any"
    req_text = str(requirements or vacancy_text or "").strip()[:15000]
    now = time.time()
    conn = _connect()
    try:
        cur = conn.execute(
            "INSERT INTO vacancies "
            "(profile, title, company, url, salary, work_format, requirements, status, notes, created, updated) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (prof, title, str(company or "")[:120], str(url or "")[:400],
             str(salary or "")[:80], wf, req_text, st,
             str(notes or "")[:2000], now, now),
        )
        conn.commit()
        vid = int(cur.lastrowid or 0)
    finally:
        conn.close()
    return f"Вакансия #{vid} сохранена ({STATUS_LABELS[st]}): {title}" + (f" — {company}" if company else "")


def _vacancy_list(prof: str, status: str = "", limit: int = 30) -> str:
    conn = _connect()
    try:
        q = ("SELECT id, title, company, salary, work_format, status, url "
             "FROM vacancies WHERE profile = ?")
        args: list = [prof]
        if status and status in VALID_STATUSES:
            q += " AND status = ?"
            args.append(status)
        q += " ORDER BY updated DESC LIMIT ?"
        try:
            lim = max(1, min(100, int(limit or 30)))
        except (TypeError, ValueError):
            lim = 30
        args.append(lim)
        rows = conn.execute(q, args).fetchall()
    finally:
        conn.close()
    if not rows:
        return f"Сохранённых вакансий для профиля {prof} пока нет."
    lines = [f"Вакансии ({prof}, найдено {len(rows)}):"]
    for vid, title, comp, sal, wf, st, url in rows:
        parts = [f"#{vid} [{STATUS_LABELS.get(st, st)}] {title}"]
        if comp:
            parts.append(f"@ {comp}")
        if sal:
            parts.append(f"({sal})")
        if wf and wf != "any":
            parts.append(f"[{wf}]")
        if url:
            parts.append(url)
        lines.append("- " + " ".join(parts))
    return "\n".join(lines)


def _vacancy_update(prof: str, vacancy_id: int, status: str = "",
                    notes: str = "", requirements: str = "") -> str:
    try:
        vid = int(vacancy_id)
    except Exception:
        return "Укажите корректный числовой vacancy_id."
    conn = _connect()
    try:
        row = conn.execute(
            "SELECT status, notes, requirements FROM vacancies WHERE id = ? AND profile = ?",
            (vid, prof),
        ).fetchone()
        if not row:
            return f"Вакансия #{vid} не найдена в профиле {prof}."
        new_st = str(status or "").strip().lower() or row[0]
        if new_st not in VALID_STATUSES:
            return f"Недопустимый статус «{new_st}». Доступно: {', '.join(VALID_STATUSES)}."
        new_notes = str(notes).strip()[:2000] if notes else row[1]
        new_req = str(requirements).strip()[:15000] if requirements else row[2]
        conn.execute(
            "UPDATE vacancies SET status = ?, notes = ?, requirements = ?, updated = ? "
            "WHERE id = ? AND profile = ?",
            (new_st, new_notes, new_req, time.time(), vid, prof),
        )
        conn.commit()
    finally:
        conn.close()
    return f"Вакансия #{vid} обновлена: статус «{STATUS_LABELS.get(new_st, new_st)}»."


def _get_vacancy_row(prof: str, vacancy_id: int | None) -> dict | None:
    if vacancy_id is None or str(vacancy_id).strip() == "":
        return None
    try:
        vid = int(vacancy_id)
    except (TypeError, ValueError):
        return None
    conn = _connect()
    try:
        r = conn.execute(
            "SELECT id, title, company, url, salary, work_format, requirements, status, notes "
            "FROM vacancies WHERE id = ? AND profile = ?",
            (vid, prof),
        ).fetchone()
    finally:
        conn.close()
    if not r:
        return None
    return {
        "id": r[0], "title": r[1], "company": r[2], "url": r[3],
        "salary": r[4], "work_format": r[5], "requirements": r[6],
        "status": r[7], "notes": r[8],
    }


def _candidate_skills_set(candidate: dict, extra_skills: str | list[str] | None = None) -> list[str]:
    out = list(candidate.get("skills") or [])
    for s in _parse_skills_input(extra_skills):
        if s not in out:
            out.append(s)
    if candidate.get("resume_text"):
        for s in extract_skills(candidate["resume_text"]):
            if s not in out:
                out.append(s)
    return out


def _analyze_match(prof: str, vacancy_text: str = "", vacancy_id: int | None = None,
                   skills: str | list[str] | None = None, title: str = "",
                   company: str = "") -> dict:
    conn = _connect()
    try:
        cand = _load_candidate(conn, prof)
    finally:
        conn.close()
    vac = _get_vacancy_row(prof, vacancy_id)
    v_title = title or (vac["title"] if vac else "") or "Вакансия"
    v_comp = company or (vac["company"] if vac else "")
    v_text = str(vacancy_text or (vac["requirements"] if vac else "") or "").strip()
    cand_skills = _candidate_skills_set(cand, extra_skills=skills)
    vac_skills = extract_skills(v_text + "\n" + v_title)

    # Дополнительно ловим ключевые слова (иностранные/бизнес-требования), если список пуст
    if not vac_skills and v_text:
        tokens = [
            t.lower() for t in re.findall(r"[A-Za-zА-Яа-яЁё0-9+#.-]{3,24}", v_text)
            if t.lower() not in _RU_STOPWORDS
        ]
        seen_t: set[str] = set()
        for t in tokens:
            if t not in seen_t:
                seen_t.add(t)
                vac_skills.append(t)
            if len(vac_skills) >= 12:
                break

    cand_set = set(cand_skills)
    matched = [s for s in vac_skills if s in cand_set]
    missing = [s for s in vac_skills if s not in cand_set]
    extra = [s for s in cand_skills if s not in set(vac_skills)]
    pct = int(round((len(matched) / len(vac_skills)) * 100)) if vac_skills else 0
    return {
        "candidate": cand,
        "vacancy": vac,
        "title": v_title,
        "company": v_comp,
        "vacancy_text": v_text,
        "cand_skills": cand_skills,
        "vac_skills": vac_skills,
        "matched": matched,
        "missing": missing,
        "extra": extra,
        "score_pct": pct,
    }


def _match_report(prof: str, vacancy_text: str = "", vacancy_id: int | None = None,
                  skills: str | list[str] | None = None, title: str = "",
                  company: str = "") -> str:
    res = _analyze_match(prof, vacancy_text=vacancy_text, vacancy_id=vacancy_id,
                         skills=skills, title=title, company=company)
    if not res["vacancy_text"] and not res["vac_skills"]:
        return "Передайте текст вакансии (vacancy_text) или ID сохранённой вакансии (vacancy_id)."
    if not res["cand_skills"]:
        return "Профиль соискателя пуст — сначала сохраните навыки/резюме через profile_set или передайте skills."

    hdr = f"Разбор совместимости: {res['title']}" + (f" ({res['company']})" if res["company"] else "")
    lines = [
        hdr,
        f"- Совпадение по стеку: {res['score_pct']}% ({len(res['matched'])}/{len(res['vac_skills'])})",
        f"- Совпадают: {', '.join(res['matched']) if res['matched'] else 'нет прямых совпадений'}",
        f"- Пробелы (нужно подтянуть / уточнить): {', '.join(res['missing']) if res['missing'] else 'критичных пробелов не найдено'}",
    ]
    if res["extra"]:
        lines.append(f"- Дополнительные плюсы кандидата: {', '.join(res['extra'][:8])}")

    vac = res["vacancy"]
    cand = res["candidate"]
    if vac and cand["work_format"] != "any" and vac["work_format"] != "any":
        if cand["work_format"] == vac["work_format"]:
            lines.append(f"- Формат работы совпадает: {vac['work_format']}")
        else:
            lines.append(f"- Внимание по формату: вы ищете {cand['work_format']}, в вакансии {vac['work_format']}")

    lines.append("- Что улучшить перед откликом:")
    if res["matched"]:
        lines.append(f"  1) Вынести в верхнюю часть резюме проекты с: {', '.join(res['matched'][:5])}.")
    if res["missing"]:
        lines.append(f"  2) Подготовить краткие примеры или план изучения по: {', '.join(res['missing'][:4])}.")
    else:
        lines.append("  1) Можно откликаться сразу и приложить таргетированное сопроводительное письмо.")
    return "\n".join(lines)


def _cover_letter(prof: str, vacancy_text: str = "", vacancy_id: int | None = None,
                  title: str = "", company: str = "", lang: str = "ru") -> str:
    res = _analyze_match(prof, vacancy_text=vacancy_text, vacancy_id=vacancy_id,
                         title=title, company=company)
    cand = res["candidate"]
    role = res["title"] if res["title"] != "Вакансия" else (cand["role"] or "специалист")
    comp = res["company"] or ("вашу команду" if str(lang).lower() != "en" else "your team")
    matched = res["matched"] or res["cand_skills"][:5]
    skills_str = ", ".join(matched[:6]) if matched else "профильный стек"
    exp = cand["experience_years"]

    if str(lang).lower().startswith("en"):
        exp_line = f" with {exp:g}+ years of hands-on experience" if exp > 0 else ""
        return (
            f"Subject: Application for {role}" + (f" at {res['company']}" if res["company"] else "") + "\n\n"
            f"Hello,\n\n"
            f"I am writing to apply for the {role} position at {comp}. "
            f"I bring practical background{exp_line}, focusing on {skills_str}.\n\n"
            f"My core strengths align closely with your requirements ({skills_str}), "
            f"and I would welcome the chance to discuss how I can contribute to {comp} from day one.\n\n"
            f"Thank you for your time and consideration.\n"
            f"Best regards"
        )

    exp_line = f" (практический опыт {exp:g} лет)" if exp > 0 else ""
    gap_note = (
        f"\nОтдельно отмечу готовность быстро закрыть смежные задачи по направлениям: {', '.join(res['missing'][:3])}."
        if res["missing"] else ""
    )
    return (
        f"Сопроводительное письмо — {role}" + (f" ({res['company']})" if res["company"] else "") + "\n\n"
        f"Здравствуйте!\n\n"
        f"Откликаюсь на позицию «{role}» в {comp}. Моя специализация и подтверждённая практика{exp_line} "
        f"напрямую пересекаются с ключевыми требованиями вакансии: {skills_str}.\n\n"
        f"Буду рад(а) обсудить задачи команды, показать релевантные кейсы и ответить на технические вопросы на собеседовании.{gap_note}\n\n"
        f"Спасибо за внимание к отклику!"
    )


def _interview_prep(prof: str, vacancy_text: str = "", vacancy_id: int | None = None,
                    title: str = "", company: str = "") -> str:
    res = _analyze_match(prof, vacancy_text=vacancy_text, vacancy_id=vacancy_id,
                         title=title, company=company)
    focus = (res["matched"][:4] + res["missing"][:4]) or res["cand_skills"][:5] or ["базовый стек"]
    lines = [
        f"Подготовка к собеседованию: {res['title']}" + (f" ({res['company']})" if res["company"] else ""),
        "1. Технический блок (что освежить и проверить на практике):",
    ]
    for sk in focus[:5]:
        lines.append(f"   - {sk}: ключевые грабли продакшена, производительность, отладка, пример из реальной задачи.")
    if res["missing"]:
        lines.append(f"2. Закрытие пробелов (высокий риск вопросов): {', '.join(res['missing'][:5])}.")
    else:
        lines.append("2. Пробелов по базовому стеку не выявлено — фокус на архитектуре и метриках.")
    lines.extend([
        "3. Поведенческие вопросы (подготовить 3 истории по схеме STAR — Ситуация/Задача/Действие/Результат):",
        "   - Самая сложная техническая проблема и как вы её диагностировали;",
        "   - Компромисс по срокам/качеству или разногласие в команде;",
        "   - Проект/улучшение, давший измеримый результат.",
        "4. Вопросы работодателю:",
        "   - Как устроен испытательный срок и критерии успеха за первые 3 месяца?",
        "   - Какие главные технические вызовы стоят перед командой в ближайшие полгода?",
    ])
    return "\n".join(lines)


def _search_urls(prof: str, query: str = "", city: str = "", remote: bool | None = None) -> str:
    conn = _connect()
    try:
        cand = _load_candidate(conn, prof)
    finally:
        conn.close()
    q_text = str(query or cand["role"] or "").strip()
    if not q_text:
        return "Укажите поисковый запрос (query) или задайте целевую должность в профиле."

    from noah.supervisor import inspect_outgoing_text
    ok, why = inspect_outgoing_text(q_text)
    if not ok:
        return f"Запрос заблокирован надзирателем (DLP): {why}"

    c_city = str(city or cand["city"] or "").strip()
    is_remote = remote if remote is not None else (cand["work_format"] == "remote")
    q_full = f"{q_text} {c_city}".strip() if (c_city and not is_remote) else q_text
    enc = quote_plus(q_full)

    hh_url = f"https://hh.ru/search/vacancy?text={enc}" + ("&schedule=remote" if is_remote else "")
    habr_url = f"https://career.habr.com/vacancies?q={enc}" + ("&remote=true" if is_remote else "")
    sj_url = f"https://www.superjob.ru/vacancy/search/?keywords={enc}" + ("&remote_work=1" if is_remote else "")

    lines = [
        f"Поисковые ссылки по запросу «{q_full}»" + (" (удалённо)" if is_remote else "") + ":",
        f"- HeadHunter: {hh_url}",
        f"- Хабр Карьера: {habr_url}",
        f"- SuperJob: {sj_url}",
    ]
    return "\n".join(lines)


def _status(prof: str) -> str:
    conn = _connect()
    try:
        cand = _load_candidate(conn, prof)
        rows = conn.execute(
            "SELECT status, COUNT(*) FROM vacancies WHERE profile = ? GROUP BY status",
            (prof,),
        ).fetchall()
    finally:
        conn.close()
    counts = {st: 0 for st in VALID_STATUSES}
    for st, cnt in rows:
        counts[str(st)] = int(cnt)
    total = sum(counts.values())
    lines = [
        f"Статус ai-job-search (профиль {prof}):",
        f"- Целевая роль: {cand['role'] or 'не задана'} (навыков: {len(cand['skills'])}, формат: {cand['work_format']})",
        f"- Вакансий в трекере: {total} (" + ", ".join(f"{STATUS_LABELS[s]}: {counts[s]}" for s in VALID_STATUSES) + ")",
    ]
    return "\n".join(lines)


def job_search(action: str = "status", **kwargs) -> str:
    """Единый фасад поиска работы (ai-job-search)."""
    act = str(action or "status").strip().lower()
    prof = _resolve_profile(kwargs.get("profile"))

    if act == "status":
        return _status(prof)
    if act == "profile_set":
        return _profile_set(
            prof,
            role=str(kwargs.get("role", "")),
            skills=kwargs.get("skills"),
            experience_years=kwargs.get("experience_years"),
            salary_min=kwargs.get("salary_min"),
            work_format=str(kwargs.get("work_format", "")),
            city=str(kwargs.get("city", "")),
            resume_text=str(kwargs.get("resume_text", "")),
        )
    if act == "profile_get":
        return _profile_get(prof)
    if act == "vacancy_add":
        return _vacancy_add(
            prof,
            title=str(kwargs.get("title", "")),
            company=str(kwargs.get("company", "")),
            url=str(kwargs.get("url", "")),
            salary=str(kwargs.get("salary", "")),
            work_format=str(kwargs.get("work_format", "any")),
            requirements=str(kwargs.get("requirements", "")),
            vacancy_text=str(kwargs.get("vacancy_text", "")),
            status=str(kwargs.get("status", "saved")),
            notes=str(kwargs.get("notes", "")),
        )
    if act == "vacancy_list":
        try:
            _lim = int(kwargs.get("limit", 30) or 30)
        except (TypeError, ValueError):
            _lim = 30
        return _vacancy_list(
            prof,
            status=str(kwargs.get("status", "")),
            limit=_lim,
        )
    if act == "vacancy_update":
        return _vacancy_update(
            prof,
            vacancy_id=kwargs.get("vacancy_id"),
            status=str(kwargs.get("status", "")),
            notes=str(kwargs.get("notes", "")),
            requirements=str(kwargs.get("requirements", "")),
        )
    if act == "match":
        return _match_report(
            prof,
            vacancy_text=str(kwargs.get("vacancy_text", "")),
            vacancy_id=kwargs.get("vacancy_id"),
            skills=kwargs.get("skills"),
            title=str(kwargs.get("title", "")),
            company=str(kwargs.get("company", "")),
        )
    if act == "cover_letter":
        return _cover_letter(
            prof,
            vacancy_text=str(kwargs.get("vacancy_text", "")),
            vacancy_id=kwargs.get("vacancy_id"),
            title=str(kwargs.get("title", "")),
            company=str(kwargs.get("company", "")),
            lang=str(kwargs.get("lang", "ru")),
        )
    if act == "interview_prep":
        return _interview_prep(
            prof,
            vacancy_text=str(kwargs.get("vacancy_text", "")),
            vacancy_id=kwargs.get("vacancy_id"),
            title=str(kwargs.get("title", "")),
            company=str(kwargs.get("company", "")),
        )
    if act == "search_urls":
        return _search_urls(
            prof,
            query=str(kwargs.get("query", "")),
            city=str(kwargs.get("city", "")),
            remote=kwargs.get("remote"),
        )
    return (
        f"Неизвестное под-действие job_search: «{act}». "
        "Доступно: status, profile_set, profile_get, vacancy_add, vacancy_list, "
        "vacancy_update, match, cover_letter, interview_prep, search_urls."
    )


def _job_risk(args: dict) -> str:
    act = str((args or {}).get("action", "status")).strip().lower()
    if act in ("profile_set", "vacancy_add", "vacancy_update"):
        return "confirm"
    return "safe"


register(Action(
    name="job_search",
    description=(
        "Помощник по поиску работы (ai-job-search): профиль соискателя, "
        "трекер вакансий/откликов, разбор совместимости (match/gap), "
        "сопроводительное письмо, подготовка к собеседованию и поисковые ссылки."
    ),
    parameters={
        "type": "object",
        "properties": {
            "action": {
                "type": "string",
                "enum": [
                    "status", "profile_set", "profile_get",
                    "vacancy_add", "vacancy_list", "vacancy_update",
                    "match", "cover_letter", "interview_prep", "search_urls",
                ],
                "description": "Под-действие поиска работы",
            },
            "profile": {"type": "string", "description": "Профиль пользователя (изолированный)"},
            "role": {"type": "string", "description": "Целевая должность"},
            "skills": {"type": "string", "description": "Навыки через запятую"},
            "experience_years": {"type": "number", "description": "Опыт в годах"},
            "salary_min": {"type": "integer", "description": "Минимальная желаемая зарплата"},
            "work_format": {"type": "string", "enum": ["remote", "hybrid", "office", "any"]},
            "city": {"type": "string", "description": "Город поиска"},
            "resume_text": {"type": "string", "description": "Текст резюме"},
            "vacancy_id": {"type": "integer", "description": "ID сохранённой вакансии"},
            "title": {"type": "string", "description": "Название вакансии"},
            "company": {"type": "string", "description": "Компания"},
            "url": {"type": "string", "description": "Ссылка на вакансию"},
            "salary": {"type": "string", "description": "Зарплатная вилка"},
            "requirements": {"type": "string", "description": "Требования вакансии"},
            "vacancy_text": {"type": "string", "description": "Полный текст вакансии"},
            "status": {"type": "string", "enum": list(VALID_STATUSES)},
            "notes": {"type": "string", "description": "Заметки по вакансии"},
            "query": {"type": "string", "description": "Запрос для поиска вакансий"},
            "remote": {"type": "boolean", "description": "Фильтр удалённой работы"},
            "lang": {"type": "string", "description": "Язык письма: ru или en"},
            "limit": {"type": "integer", "description": "Лимит списка вакансий"},
        },
        "required": ["action"],
    },
    risk=_job_risk,
    func=job_search,
))

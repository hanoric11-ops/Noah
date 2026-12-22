"""Личное хранилище Ной (v0.9.0 «Личный Ной»): всё в SQLite data/personal.db.

Четыре раздела, у КАЖДОГО — колонка profile (приватность как у диалогов):

  • prefs     — «что хозяин любит»: кино, игры, музыка, еда, работа,
                интересы, цели… — Ной использует это для рекомендаций
                и персональных ответов;
  • contacts  — контакты (имя, телефон, e-mail, заметка) + экспорт/импорт
                vCard (.vcf) и JSON: файл можно переслать на телефон или
                другому человеку — «пересылка с устройства на устройство»;
  • skills    — навыки: последовательности шагов, созданные хозяином
                или самим Ноем по просьбе в чате;
  • projects  — проекты разработчика: папка/путь + заметка, открываются
                одной командой или кнопкой.

Все операции потокобезопасны (один lock), база локальная и не покидает ПК.
"""
import json
import re
import sqlite3
import threading
import time
from pathlib import Path

# Категории предпочтений (порядок = порядок в разделе «Память»).
# v0.9.1: «имя» и «город» из списка УДАЛЕНЫ — это данные профиля, а не вкусы.
# Раньше анкета брала категории отсюда и спрашивала имя/город ДВАЖДЫ
# (плюс отдельные страницы) — хозяин просил короче: 3 окна, без еды/питомцев.
PREF_CATEGORIES: list[tuple[str, str, str]] = [
    ("кино", "🎬", "Любимые фильмы и сериалы"),
    ("игры", "🎮", "Любимые игры"),
    ("музыка", "🎵", "Любимая музыка и исполнители"),
    ("еда", "🍲", "Любимая еда и напитки"),
    ("работа", "💼", "Чем занимаетесь, профессия"),
    ("привычки", "🔁", "Привычки и режим дня"),
    ("интересы", "✨", "Увлечения и интересы"),
    ("цели", "🎯", "Цели и планы"),
    ("питомцы", "🐾", "Домашние животные"),
    ("спорт", "⚽", "Спорт и активность"),
    ("прочее", "📎", "Всё остальное важное"),
]
PREF_IDS = [c[0] for c in PREF_CATEGORIES]

# Вопросы анкеты-знакомства (v0.9.1: три окна вместо четырнадцати).
# Хозяин: «питомцы, еда, прочее можно убрать — слишком загружает».
WIZARD_STEPS: list[tuple[str, str, list[tuple[str, str, str]]]] = [
    # (заголовок страницы, подзаголовок, [(ключ, заголовок поля, подсказка)])
    ("👤  Давайте познакомимся",
     "Два коротких вопроса: имя — чтобы обращаться к вам, город — для точной "
     "погоды. Всё хранится ТОЛЬКО на этом компьютере. Можно пропустить.",
     [("имя", "Как вас зовут?", "Например: Алексей"),
      ("город", "В каком вы городе?", "Например: Москва")]),
    ("🎬  Что вы любите смотреть, играть, слушать?",
     "Через запятую — и я буду подбирать рекомендации под вас. "
     "Можно пропустить любой вопрос.",
     [("кино", "Фильмы и сериалы", "Например: Матрица, Интерстеллар…"),
      ("игры", "Игры", "Например: Cyberpunk, танки…"),
      ("музыка", "Музыка", "Например: Кино, Раммштайн, хардбасс…")]),
    ("💼  Дело и увлечения",
     "Последнее окно — чем занимаетесь и что вам интересно. "
     "Дальше я всё запомню сам.",
     [("работа", "Работа, ремесло", "Например: программист, учитель…"),
      ("интересы", "Интересы", "Например: рыбалка, авто, книги…")]),
]

# Подсказки категории по словам («я люблю пиццу» → еда)
_PREF_CATEGORY_HINTS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("кино", ("фильм", "сериал", "кино", "мультип", "комеди", "ужастик")),
    ("игры", ("игр", "играть", "стим", "танк", "дота", "майнкрафт", "контр-страйк", "кс")),
    ("музыка", ("музык", "песн", "исполнител", "группу", "трек", "слуша", "рок", "рэп")),
    ("еда", ("еда", "пицц", "борщ", "суши", "кофе", "чай", "шоколад", "сладост",
             "блюд", "готов", "кушать", "мясо", "рыбу")),
    ("работа", ("работ", "программирова", "код", "кодить", "python", "разработ")),
    ("привычки", ("привыч", "обычно", "каждый день", "каждое утро", "по утрам",
                  "по вечерам", "перед сном", "ложусь", "просыпаюсь", "режим")),
    ("спорт", ("спорт", "футбол", "хоккей", "шахмат", "зал", "бег", "велосипед")),
    ("питомцы", ("кош", "собак", "котов", "пёс", "хомяк", "попуга", "рыбк")),
)


def prefs_category_guess(what: str) -> str:
    """«я люблю пиццу» → «еда»; «люблю танки» → «игры»; иначе «интересы»."""
    low = str(what or "").lower()
    for cat, keys in _PREF_CATEGORY_HINTS:
        if any(k in low for k in keys):
            return cat
    return "интересы"


_AUTO_PREF_PATTERNS: tuple[tuple[re.Pattern, str | None], ...] = (
    (re.compile(r"(?:^|[.!?;]\s*)(?:моя\s+|у\s+меня\s+(?:есть\s+)?)?привычка\s*(?:—|-|:|это)?\s*([^.!?\n]{3,90})", re.I), "привычки"),
    (re.compile(r"(?:^|[.!?;]\s*)(?:я\s+)?привык(?:ла|ну|а)?\s+([^.!?\n]{3,90})", re.I), "привычки"),
    (re.compile(r"(?:^|[.!?;]\s*)(?:я\s+)?(?:обычно|всегда|каждый\s+(?:день|вечер)|каждое\s+утро|регулярно|по\s+утрам|по\s+вечерам|перед\s+сном|на\s+выходных)\s+([^.!?\n]{3,90})", re.I), "привычки"),
    (re.compile(r"(?:^|[.!?;]\s*)(?:утром|вечером|днём|ночью)\s+я\s+(?:обычно\s+|всегда\s+)?([^.!?\n]{3,85})", re.I), "привычки"),
    (re.compile(r"(?:^|[.!?;]\s*)(?:I\s+(?:usually|always|often)|my\s+habit\s+is(?:\s+to)?)\s+([^.!?\n]{3,90})", re.I), "привычки"),
    (re.compile(r"(?:^|[.!?;]\s*)мо[йяе]\s+любим(?:ый|ая|ое|ые)\s+(?:фильм|сериал)\s*(?:—|-|:|это)?\s*([^.!?\n]{2,60})", re.I), "кино"),
    (re.compile(r"(?:^|[.!?;]\s*)мо[йяе]\s+любим(?:ый|ая|ое|ые)\s+(?:игра)\s*(?:—|-|:|это)?\s*([^.!?\n]{2,60})", re.I), "игры"),
    (re.compile(r"(?:^|[.!?;]\s*)мо[йяе]\s+любим(?:ый|ая|ое|ые)\s+(?:музыка|песня|группа)\s*(?:—|-|:|это)?\s*([^.!?\n]{2,60})", re.I), "музыка"),
    (re.compile(r"(?:^|[.!?;]\s*)(?:моя\s+цель|я\s+планирую|хочу\s+научиться)\s*(?:—|-|:|это)?\s*([^.!?\n]{3,80})", re.I), "цели"),
    (re.compile(r"(?:^|[.!?;]\s*)(?:я\s+)?(?:очень\s+)?(?:люблю|обожаю|предпочитаю)\s+([^.!?\n]{3,70})", re.I), None),
    (re.compile(r"(?:^|[.!?;]\s*)(?:я\s+)?не\s+(?:люблю|пью|ем)\s+([^.!?\n]{3,70})", re.I), "привычки"),
)

_QUESTION_START_RE = re.compile(
    r"^\s*(?:а\s+|ну\s+)?(?:ты\s+)?(?:знаешь|помнишь|скажи|подскажи|что|кто|где|когда|почему|зачем|как|какие|ли)\b",
    re.I,
)


def extract_prefs_from_text(text: str) -> list[tuple[str, str]]:
    """Выделить предпочтения и привычки из естественной реплики пользователя."""
    raw = str(text or "").strip()
    if not raw or len(raw) > 800:
        return []
    clauses = re.split(r"(?<=[.!?\n])\s+|\n+", raw)
    found: list[tuple[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for clause in clauses:
        cl = clause.strip()
        if not cl or "?" in cl or _QUESTION_START_RE.match(cl):
            continue
        # Снимаем ведущее «запомни(, что) …» чтобы достать реальную привычку/вкус
        cl_norm = re.sub(
            r"^(?:ну\s+)?(?:пожалуйста\s+)?(?:запомни|помни|учти)(?:,?\s*что)?[,:\s]+",
            "",
            cl,
            flags=re.I,
        ).strip()
        for candidate in ((cl_norm,) if cl_norm != cl else ()) + (cl,):
            for rx, forced_cat in _AUTO_PREF_PATTERNS:
                for m in rx.finditer(candidate):
                    val = re.sub(r"\s+", " ", (m.group(1) or "").strip(" ,.;:—-\"'"))
                    if len(val) < 3 or val.lower().startswith(("когда ", "чтобы ", "если ", "как ", "почему ", "ли ")):
                        continue
                    full_match = m.group(0).strip(" ,.;:—-\"'")
                    if forced_cat == "привычки" and not re.search(r"^(?:привычка|обычно|всегда|часто)", val, re.I):
                        # Сохраняем контекст вроде «не пью кофе» или «по утрам бегаю»
                        if re.search(r"\b(?:не\s+(?:люблю|пью|ем)|по\s+утрам|по\s+вечерам|перед\s+сном|каждый\s+день|каждое\s+утро|на\s+выходных|утром|вечером)\b", full_match, re.I):
                            val = re.sub(r"^(?:я\s+)+", "", full_match, flags=re.I).strip(" ,.;:—-\"'")
                    cat = forced_cat or prefs_category_guess(m.group(0))
                    key = (cat, val.lower())
                    if key not in seen:
                        seen.add(key)
                        found.append((cat, val[:90]))
    return found[:6]


def _now() -> float:
    return time.time()


class PersonalStore:
    def __init__(self, db_path: str | Path, profile: str = "default"):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.profile = str(profile or "default")
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        c = self._conn
        c.execute("""
            CREATE TABLE IF NOT EXISTS prefs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                profile TEXT NOT NULL DEFAULT 'default',
                category TEXT NOT NULL,
                value TEXT NOT NULL,
                ts REAL NOT NULL
            )""")
        c.execute("""
            CREATE TABLE IF NOT EXISTS contacts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                profile TEXT NOT NULL DEFAULT 'default',
                name TEXT NOT NULL,
                phone TEXT DEFAULT '',
                email TEXT DEFAULT '',
                note TEXT DEFAULT '',
                ts REAL NOT NULL
            )""")
        c.execute("""
            CREATE TABLE IF NOT EXISTS skills (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                profile TEXT NOT NULL DEFAULT 'default',
                name TEXT NOT NULL,
                steps TEXT NOT NULL DEFAULT '[]',
                author TEXT DEFAULT 'вы',
                enabled INTEGER NOT NULL DEFAULT 1,
                ts REAL NOT NULL
            )""")
        c.execute("""
            CREATE TABLE IF NOT EXISTS projects (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                profile TEXT NOT NULL DEFAULT 'default',
                name TEXT NOT NULL,
                path TEXT NOT NULL DEFAULT '',
                note TEXT DEFAULT '',
                ts REAL NOT NULL
            )""")
        c.commit()

    # ------------------------------------------------------------------ prefs
    def prefs_list(self, category: str | None = None, profile: str | None = None) -> list[dict]:
        # v0.30.5: категория — первый параметр (было наоборот: calling
        # prefs_list("кино") ставило "кино" в profile, а не в category,
        # и возвращало пустой список). profile почти всегда по умолчанию.
        prof = profile or self.profile
        q = "SELECT id, category, value, ts FROM prefs WHERE profile = ?"
        args: list = [prof]
        if category:
            q += " AND category = ?"
            args.append(str(category))
        q += " ORDER BY id ASC"
        with self._lock:
            rows = self._conn.execute(q, args).fetchall()
        return [{"id": r[0], "category": r[1], "value": r[2], "ts": r[3]} for r in rows]

    def prefs_add(self, category: str, value: str, profile: str | None = None) -> int:
        prof = profile or self.profile
        category = str(category or "прочее").strip().lower()[:30]
        value = str(value or "").strip()[:300]
        if not value:
            return 0
        # дубликат в той же категории не плодим
        # (lower() в SQLite не умеет кириллицу — сравниваем в Python)
        with self._lock:
            rows = self._conn.execute(
                "SELECT id, value FROM prefs WHERE profile = ? AND category = ?",
                (prof, category)).fetchall()
            val_low = value.lower()
            dup = next((r for r in rows if str(r[1]).lower() == val_low), None)
            if dup:
                return int(dup[0])
            cur = self._conn.execute(
                "INSERT INTO prefs (profile, category, value, ts) VALUES (?, ?, ?, ?)",
                (prof, category, value, _now()))
            self._conn.commit()
            return int(cur.lastrowid or 0)

    def prefs_delete(self, item_id: int, profile: str | None = None) -> bool:
        prof = profile or self.profile
        with self._lock:
            cur = self._conn.execute(
                "DELETE FROM prefs WHERE id = ? AND profile = ?", (int(item_id), prof))
            self._conn.commit()
        return bool(cur.rowcount)

    def prefs_clear_category(self, category: str, profile: str | None = None) -> int:
        prof = profile or self.profile
        with self._lock:
            cur = self._conn.execute(
                "DELETE FROM prefs WHERE profile = ? AND category = ?",
                (prof, str(category)))
            self._conn.commit()
        return cur.rowcount or 0

    def prefs_context_block(self, profile: str | None = None, limit: int = 24) -> str:
        """Компактная сводка привычек и предпочтений пользователя для системного промпта."""
        items = self.prefs_list(profile=profile)
        if not items:
            return ""
        # Сначала приоритетно берём привычки и работу/цели, затем остальные вкусы
        grouped: dict[str, list[str]] = {}
        for it in items:
            cat = str(it.get("category") or "прочее").strip()
            val = str(it.get("value") or "").strip()
            if not val:
                continue
            vals = grouped.setdefault(cat, [])
            if val not in vals:
                vals.append(val)
        ordered = ["привычки", "работа", "цели"]
        for cat in grouped:
            if cat not in ordered:
                ordered.append(cat)
        lines: list[str] = ["Проверенные привычки, факты и предпочтения пользователя:"]
        used = 0
        for cat in ordered:
            vals = grouped.get(cat)
            if not vals:
                continue
            take = vals[: max(1, min(6, limit - used))]
            if not take:
                break
            lines.append(f"- {cat}: {'; '.join(take)}")
            used += len(take)
            if used >= limit:
                break
        return "\n".join(lines) if len(lines) > 1 else ""

    # ------------------------------------------------------------------ контакты
    def contacts_list(self, profile: str | None = None) -> list[dict]:
        prof = profile or self.profile
        with self._lock:
            rows = self._conn.execute(
                "SELECT id, name, phone, email, note, ts FROM contacts "
                "WHERE profile = ? ORDER BY name COLLATE NOCASE ASC",
                (prof,)).fetchall()
        return [{"id": r[0], "name": r[1], "phone": r[2], "email": r[3],
                 "note": r[4], "ts": r[5]} for r in rows]

    def contacts_add(self, name: str, phone: str = "", email: str = "",
                     note: str = "", profile: str | None = None,
                     item_id: int | None = None, *, strict: bool = False) -> int:
        prof = profile or self.profile
        name = str(name or "").strip()[:80]
        if not name:
            return 0
        clean_phone = str(phone or "").strip()[:40]
        clean_email = str(email or "").strip()[:80]
        clean_note = str(note or "").strip()[:200]
        with self._lock:
            if item_id is not None and int(item_id or 0) > 0:
                cur = self._conn.execute(
                    "UPDATE contacts SET name = ?, phone = ?, email = ?, note = ? "
                    "WHERE id = ? AND profile = ?",
                    (name, clean_phone, clean_email, clean_note, int(item_id), prof))
                if cur.rowcount:
                    self._conn.commit()
                    return int(item_id)
                if strict:
                    return 0
            # SQLite lower() не умеет кириллицу — сравниваем в Python
            rows = self._conn.execute(
                "SELECT id, name FROM contacts WHERE profile = ?", (prof,)).fetchall()
            dup = next((r for r in rows if str(r[1]).lower() == name.lower()), None)
            if dup and strict:
                return 0
            if dup:      # обновляем существующий контакт
                self._conn.execute(
                    "UPDATE contacts SET phone = ?, email = ?, note = ? WHERE id = ?",
                    (clean_phone, clean_email, clean_note, int(dup[0])))
                self._conn.commit()
                return int(dup[0])
            cur = self._conn.execute(
                "INSERT INTO contacts (profile, name, phone, email, note, ts) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (prof, name, clean_phone, clean_email, clean_note, _now()))
            self._conn.commit()
            return int(cur.lastrowid or 0)

    def contacts_delete(self, item_id: int, profile: str | None = None) -> bool:
        prof = profile or self.profile
        with self._lock:
            cur = self._conn.execute(
                "DELETE FROM contacts WHERE id = ? AND profile = ?", (int(item_id), prof))
            self._conn.commit()
        return bool(cur.rowcount)

    def contacts_find(self, query: str, profile: str | None = None) -> list[dict]:
        """Поиск по имени/телефону/заметке.

        ВАЖНО: SQLite lower() и LIKE не работают с кириллицей (только ASCII),
        поэтому приводим к нижнему регистру в Python — надёжно для «ирина».
        """
        prof = profile or self.profile
        q = re.sub(r"[^\wа-яё ]+", " ", str(query or ""), flags=re.IGNORECASE).strip()
        if not q:
            return []
        words = [w.lower() for w in q.split()[:4] if w]
        if not words:
            return []
        items = self.contacts_list(prof)
        out = []
        for c in items:
            hay = " ".join([c.get("name", ""), c.get("phone", ""),
                            c.get("email", ""), c.get("note", "")]).lower()
            if any(w in hay for w in words):
                out.append(c)
            if len(out) >= 8:
                break
        return out

    # -------------------------------------------------- пересылка на устройства
    @staticmethod
    def _vcf_escape(val: object) -> str:
        s = str(val or "").replace("\r\n", "\n").replace("\r", "\n")
        return s.replace("\\", "\\\\").replace("\n", "\\n")

    @staticmethod
    def _vcf_unescape(val: str) -> str:
        return (
            str(val or "")
            .replace("\\n", "\n")
            .replace("\\N", "\n")
            .replace("\\,", ",")
            .replace("\\;", ";")
            .replace("\\\\", "\\")
            .strip()
        )

    def contacts_export_vcf(self, path: str | Path, profile: str | None = None) -> tuple[int, Path]:
        """vCard 3.0 — читается Android/iPhone/Outlook: пересылка на телефон."""
        prof = profile or self.profile
        items = self.contacts_list(prof)
        out: list[str] = []
        for it in items:
            nm = " ".join(str(it.get("name") or "").splitlines()).strip()
            out += ["BEGIN:VCARD", "VERSION:3.0"]
            out.append(f"FN:{nm}")
            out.append(f"N:{nm};;;;")
            if it.get("phone"):
                ph = " ".join(str(it["phone"]).splitlines()).strip()
                out.append(f"TEL;TYPE=CELL:{ph}")
            if it.get("email"):
                em = " ".join(str(it["email"]).splitlines()).strip()
                out.append(f"EMAIL:{em}")
            if it.get("note"):
                out.append(f"NOTE:{self._vcf_escape(it['note'])}")
            out.append("END:VCARD")
        p = Path(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("\r\n".join(out) + "\r\n", encoding="utf-8")
        return len(items), p

    def contacts_export_json(self, path: str | Path, profile: str | None = None) -> tuple[int, Path]:
        prof = profile or self.profile
        items = self.contacts_list(prof)
        p = Path(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(items, ensure_ascii=False, indent=1), encoding="utf-8")
        return len(items), p

    def contacts_import_vcf(self, path: str | Path, profile: str | None = None) -> int:
        """Импорт vCard: пропускает контакты без имени, дубликаты обновляет."""
        prof = profile or self.profile
        try:
            raw = Path(path).read_text(encoding="utf-8", errors="ignore")
        except Exception:
            return 0
        # Разворачиваем folded lines по RFC 2426 (CRLF + пробел/таб)
        unfolded_lines: list[str] = []
        for raw_ln in raw.splitlines():
            if raw_ln[:1] in (" ", "\t") and unfolded_lines:
                unfolded_lines[-1] += raw_ln[1:]
            else:
                unfolded_lines.append(raw_ln)
        n = 0
        in_card = False
        fn, n_fallback, tel, mail, note = "", "", "", "", ""
        for line in unfolded_lines:
            key, _, val = line.strip().partition(":")
            key_l = key.lower()
            key_base = key_l.split(";", 1)[0].split(".")[-1]
            if key_base == "begin" and val.strip().lower() == "vcard":
                in_card, fn, n_fallback, tel, mail, note = True, "", "", "", "", ""
            elif key_base == "fn" and in_card:
                fn = self._vcf_unescape(val)
            elif key_base == "n" and in_card and not n_fallback:
                parts = [p.strip() for p in val.split(";") if p.strip()]
                if parts:
                    n_fallback = " ".join(parts[:2])
            elif key_base == "tel" and in_card:
                tel = tel or val.strip()
            elif key_base == "email" and in_card:
                mail = mail or val.strip()
            elif key_base == "note" and in_card:
                note = note or self._vcf_unescape(val)
            elif key_base == "end" and val.strip().lower() == "vcard" and in_card:
                in_card = False
                name_final = fn or n_fallback
                if name_final:
                    self.contacts_add(name_final, tel, mail, note, prof)
                    n += 1
        return n

    def contacts_import_json(self, path: str | Path, profile: str | None = None) -> int:
        prof = profile or self.profile
        try:
            items = json.loads(Path(path).read_text(encoding="utf-8"))
        except Exception:
            return 0
        n = 0
        for it in items if isinstance(items, list) else []:
            if isinstance(it, dict) and it.get("name"):
                self.contacts_add(str(it["name"]), str(it.get("phone", "")),
                                  str(it.get("email", "")), str(it.get("note", "")), prof)
                n += 1
        return n

    # ------------------------------------------------------------------ навыки
    def skills_list(self, profile: str | None = None) -> list[dict]:
        prof = profile or self.profile
        with self._lock:
            rows = self._conn.execute(
                "SELECT id, name, steps, author, enabled, ts FROM skills "
                "WHERE profile = ? ORDER BY id ASC", (prof,)).fetchall()
        out = []
        for r in rows:
            try:
                steps = json.loads(r[2])
            except Exception:
                steps = []
            out.append({"id": r[0], "name": r[1], "steps": steps,
                        "author": r[3], "enabled": bool(r[4]), "ts": r[5]})
        return out

    def skills_add(self, name: str, steps: list[dict] | str, author: str = "вы",
                   profile: str | None = None) -> int:
        prof = profile or self.profile
        name = str(name or "").strip()[:60]
        if isinstance(steps, str):
            steps_list: list = [{"text": ln.strip(), "target": ln.strip()}
                                for ln in steps.splitlines() if ln.strip()]
        elif isinstance(steps, (list, tuple)):
            steps_list = list(steps)
        else:
            steps_list = []
        if not name or not steps_list:
            return 0
        with self._lock:
            # SQLite lower() не умеет кириллицу — сравниваем в Python
            rows = self._conn.execute(
                "SELECT id, name FROM skills WHERE profile = ?", (prof,)).fetchall()
            dup = next((r for r in rows if str(r[1]).lower() == name.lower()), None)
            payload = json.dumps(steps_list[:20], ensure_ascii=False)
            if dup:      # перезапись существующего навыка тем же именем
                self._conn.execute(
                    "UPDATE skills SET steps = ?, author = ?, enabled = 1 WHERE id = ?",
                    (payload, str(author)[:20], int(dup[0])))
                self._conn.commit()
                return int(dup[0])
            cur = self._conn.execute(
                "INSERT INTO skills (profile, name, steps, author, enabled, ts) "
                "VALUES (?, ?, ?, ?, 1, ?)", (prof, name, payload, str(author)[:20], _now()))
            self._conn.commit()
            return int(cur.lastrowid or 0)

    def skills_delete(self, item_id: int, profile: str | None = None) -> bool:
        prof = profile or self.profile
        with self._lock:
            cur = self._conn.execute(
                "DELETE FROM skills WHERE id = ? AND profile = ?", (int(item_id), prof))
            self._conn.commit()
        return bool(cur.rowcount)

    def skills_find(self, text: str, profile: str | None = None) -> dict | None:
        """«запусти навык чай» или id → навык по ID или имени."""
        prof = profile or self.profile
        raw = str(text or "").strip()
        if raw.isdigit():
            sid = int(raw)
            for s in self.skills_list(prof):
                if int(s.get("id") or 0) == sid:
                    return s
        t = re.sub(r"^\s*(?:ну\s+)?(?:пожалуйста\s+)?"
                   r"(?:запусти(?:ть)?|выполни(?:ть)?|включи(?:ть)?|открой(?:те)?)\s+"
                   r"(?:навык|скилл|сценарий|команду)\s*", "", raw,
                   flags=re.IGNORECASE).strip(" !.?…")
        t = re.sub(r"\s*(?:навык|скилл|сценарий)\s*$", "", t, flags=re.IGNORECASE).strip()
        if not t:
            return None
        low = t.lower()
        for s in self.skills_list(prof):
            name = str(s.get("name", ""))
            if name.lower() == low:
                return s
        for s in self.skills_list(prof):
            name = str(s.get("name", ""))
            if low in name.lower() or name.lower() in low:
                return s
        return None

    # ------------------------------------------------------------------ проекты
    def projects_list(self, profile: str | None = None) -> list[dict]:
        prof = profile or self.profile
        with self._lock:
            rows = self._conn.execute(
                "SELECT id, name, path, note, ts FROM projects "
                "WHERE profile = ? ORDER BY name COLLATE NOCASE ASC", (prof,)).fetchall()
        return [{"id": r[0], "name": r[1], "path": r[2], "note": r[3], "ts": r[4]}
                for r in rows]

    def projects_add(self, name: str, path: str, note: str = "",
                     profile: str | None = None, *, item_id: int | None = None,
                     strict: bool = False) -> int:
        prof = profile or self.profile
        name = str(name or "").strip()[:80]
        path = str(path or "").strip()[:400]
        if not name or not path:
            return 0
        with self._lock:
            # SQLite lower() не умеет кириллицу — сравниваем в Python
            rows = self._conn.execute(
                "SELECT id, name FROM projects WHERE profile = ?", (prof,)).fetchall()
            dup = next((r for r in rows if str(r[1]).lower() == name.lower()), None)
            if item_id is not None:
                if dup and int(dup[0]) != item_id:
                    return 0
                cur = self._conn.execute(
                    "UPDATE projects SET name = ?, path = ?, note = ? WHERE id = ? AND profile = ?",
                    (name, path, str(note or "").strip()[:200], item_id, prof))
                self._conn.commit()
                return item_id if cur.rowcount else 0
            if dup and strict:
                return 0
            if dup:
                self._conn.execute(
                    "UPDATE projects SET path = ?, note = ? WHERE id = ?",
                    (path, str(note or "").strip()[:200], int(dup[0])))
                self._conn.commit()
                return int(dup[0])
            cur = self._conn.execute(
                "INSERT INTO projects (profile, name, path, note, ts) VALUES (?, ?, ?, ?, ?)",
                (prof, name, path, str(note or "").strip()[:200], _now()))
            self._conn.commit()
            return int(cur.lastrowid or 0)

    def projects_delete(self, item_id: int, profile: str | None = None) -> bool:
        prof = profile or self.profile
        with self._lock:
            cur = self._conn.execute(
                "DELETE FROM projects WHERE id = ? AND profile = ?", (int(item_id), prof))
            self._conn.commit()
        return bool(cur.rowcount)

    def projects_find(self, text: str, profile: str | None = None) -> dict | None:
        prof = profile or self.profile
        raw = str(text or "").strip()
        if raw.isdigit():
            pid = int(raw)
            for p in self.projects_list(prof):
                if int(p.get("id") or 0) == pid:
                    return p
        t = re.sub(r"^\s*(?:ну\s+)?(?:пожалуйста\s+)?"
                   r"(?:открой(?:те)?|запусти(?:ть)?|покажи)\s+(?:проект|проэкт)\s*",
                   "", raw, flags=re.IGNORECASE).strip(" !.?…")
        if not t:
            return None
        low = t.lower()
        for p in self.projects_list(prof):
            if str(p.get("name", "")).lower() == low:
                return p
        for p in self.projects_list(prof):
            if low in str(p.get("name", "")).lower():
                return p
        return None

    # ------------------------------------------------------------------ переезд профиля
    def rename_profile(self, old: str, new: str) -> None:
        with self._lock:
            for table in ("prefs", "contacts", "skills", "projects"):
                self._conn.execute(
                    f"UPDATE {table} SET profile = ? WHERE profile = ?", (new, old))
            self._conn.commit()

    def delete_profile(self, name: str) -> None:
        with self._lock:
            for table in ("prefs", "contacts", "skills", "projects"):
                self._conn.execute(f"DELETE FROM {table} WHERE profile = ?", (name,))
            self._conn.commit()

    def close(self) -> None:
        try:
            with self._lock:
                self._conn.close()
        except Exception:
            pass

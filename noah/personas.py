"""Карточки персонажей Ной (v0.37.0) — личности в духе SillyTavern (№30).

Шаг 1 дорожной карты v0.37 (решения хозяина 01.12.2026): Ной может
«играть характер» — карточка персонажа подмешивается в контекст диалога
(блок Разума: noah/mind/__init__.py::Mind.context_block — туда же, где
память и граф знаний; ядро уже подкладывает этот блок мозгу на каждый
запрос). Формат карточек — как в SillyTavern:

  • JSON: либо плоские поля (V1: name, description, personality,
    scenario, first_mes, mes_example), либо
    {"spec": "chara_card_v2"|"chara_card_v3", "data": {...}};
  • PNG-карточка: тот же JSON, вшитый в чанки tEXt/zTXt/iTXt
    (ключ «chara» — base64 JSON V2, «ccv3» — V3). Читается чистым
    stdlib (struct + zlib + base64), Pillow не нужен.

Хранение: data/personas/<slug>.json + data/personas/_state.json
(какая личность активна). НИ ОДИН текст карточки не выполняется:
это только контекст для мозга, как тело навыка SKILL.md. Русский
язык, правила безопасности и работа с действиями задаются основным
промптом и имеют приоритет над карточкой — это честно написано в
самом блоке.

Выбор личности (шаг 1 из дорожной карты v0.37): голосом/чатом —
«включи личность …», «какие есть личности», «сбрось личность» —
через действия persona_* ниже; подшаг «выбор в панели» — отдельно
(panel.py требует точечного патча, это следующий шаг).

Лимиты честные: карточка — контекст, а не роман; длинные поля
обрезаются при импорте (лимиты в _LIMITS).
"""
from __future__ import annotations

import base64
import json
import re
import struct
import zlib
from pathlib import Path

from noah import DATA_DIR
from noah.paths import app_data_dir

_DEFAULT_PERSONAS_DIR = Path(DATA_DIR) / "personas"
PERSONAS_DIR = _DEFAULT_PERSONAS_DIR


def _resolve_personas_dir() -> Path:
    """Путь к карточкам личностей: уважает monkeypatch PERSONAS_DIR и динамический app_data_dir()."""
    if PERSONAS_DIR != _DEFAULT_PERSONAS_DIR:
        return Path(PERSONAS_DIR)
    return Path(app_data_dir()) / "personas"

# честные лимиты (символы) — карточка подмешивается в промпт
_LIMITS = {
    "name": 100,
    "description": 4000,
    "personality": 2000,
    "scenario": 2000,
    "first_mes": 4000,
    "mes_example": 4000,
    "creator": 200,
}

_MAX_FILE = 10 * 1024 * 1024   # 10 МБ на файл карточки — больше не читаем

_FIELDS = ("description", "personality", "scenario", "first_mes",
           "mes_example", "creator")

_slug_re = re.compile(r"[^a-z0-9_-]+")

# кеш активной карточки (сбрасывается мутаторами или при смене PERSONAS_DIR)
_active_cache: "dict | None" = None
_cache_dir: "Path | None" = None


# ─────────────────────────────────────────────────────────────────────────────
# служебные пути/состояние
# ─────────────────────────────────────────────────────────────────────────────

def _dir() -> Path:
    d = _resolve_personas_dir()
    d.mkdir(parents=True, exist_ok=True)
    return d


def _state_path() -> Path:
    return _resolve_personas_dir() / "_state.json"


def _slug(name: str) -> str:
    """Имя карточки → безопасный slug файла (ascii; кириллица → hash)."""
    n = str(name or "").strip().lower()
    s = _slug_re.sub("-", "".join(
        c if (c.isascii() and (c.isalnum() or c in "-_")) else "-" for c in n))
    s = "-".join(p for p in s.split("-") if p)[:40]
    if not s:
        s = f"persona-{zlib.crc32(n.encode('utf-8')) % 10000:04d}"
    return s


def _load_state() -> dict:
    try:
        data = json.loads(_state_path().read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return data
    except Exception:
        pass
    return {}


def _save_state(state: dict) -> None:
    try:
        _dir()
        _state_path().write_text(
            json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception:
        pass


# ─────────────────────────────────────────────────────────────────────────────
# разбор карточек (JSON V1/V2/V3 и PNG-чанки)
# ─────────────────────────────────────────────────────────────────────────────

def _png_text_chunks(data: bytes) -> dict[str, str]:
    """Текстовые чанки PNG (tEXt/zTXt/iTXt) → {ключ: текст}.

    Чистый stdlib: подпись PNG, чанки по 4+4+data+4, CRC не проверяем
    (чужой файл может быть с «битым» CRC — нам важен только текст).
    """
    out: dict[str, str] = {}
    if not data.startswith(b"\x89PNG\r\n\x1a\n"):
        return out
    pos = 8
    while pos + 8 <= len(data):
        try:
            (length,) = struct.unpack(">I", data[pos:pos + 4])
            ctype = data[pos + 4:pos + 8]
            payload = data[pos + 8:pos + 8 + length]
            pos += 12 + length
        except Exception:
            break
        try:
            if ctype == b"tEXt":
                kw, _, val = payload.partition(b"\x00")
                out[kw.decode("latin-1", "ignore")] = val.decode("latin-1", "ignore")
            elif ctype == b"zTXt":
                kw, _, rest = payload.partition(b"\x00")
                val = zlib.decompress(rest[1:])
                out[kw.decode("latin-1", "ignore")] = val.decode("latin-1", "ignore")
            elif ctype == b"iTXt":
                kw, _, rest = payload.partition(b"\x00")
                flag = rest[0:1]
                body = rest[2:]
                _lang, _, body2 = body.partition(b"\x00")
                _trans, _, text_bytes = body2.partition(b"\x00")
                if flag == b"\x01":
                    text_bytes = zlib.decompress(text_bytes)
                out[kw.decode("latin-1", "ignore")] = text_bytes.decode("utf-8", "ignore")
        except Exception:
            pass
        if ctype == b"IEND":
            break
    return out


def _decode_chara(raw: str) -> dict | None:
    """base64-строка чанка chara/ccv3 → dict карточки (urlsafe и обычный)."""
    s = str(raw or "").strip()
    if not s:
        return None
    pad = "=" * (-len(s) % 4)
    for decoder in (base64.urlsafe_b64decode, base64.b64decode):
        try:
            data = decoder(s + pad)
            obj = json.loads(data.decode("utf-8", "ignore"))
            if isinstance(obj, dict):
                return obj
        except Exception:
            continue
    return None


def _cap(v, field: str) -> str:
    lim = _LIMITS.get(field, 2000)
    return str(v or "").strip()[:lim]


def normalize_card(raw: dict) -> dict | None:
    """Карточка SillyTavern (V1 плоская или V2/V3 с data) → нормализованная.

    Возвращает None, если в карточке нет имени — такую мы не берём.
    """
    if not isinstance(raw, dict):
        return None
    data = raw.get("data") if isinstance(raw.get("data"), dict) else raw
    name = _cap(data.get("name"), "name")
    if not name:
        return None
    card = {"name": name}
    for f in _FIELDS:
        card[f] = _cap(data.get(f), f)
    return card


def _card_from_bytes(data: bytes) -> dict | None:
    """JSON или PNG-байты → нормализованная карточка (или None)."""
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        chunks = _png_text_chunks(data)
        for key in ("ccv3", "chara"):          # V3 приоритетнее
            obj = _decode_chara(chunks.get(key, ""))
            if obj:
                card = normalize_card(obj)
                if card:
                    return card
        return None
    try:
        obj = json.loads(data.decode("utf-8", "ignore"))
    except Exception:
        return None
    return normalize_card(obj)


# ─────────────────────────────────────────────────────────────────────────────
# хранилище
# ─────────────────────────────────────────────────────────────────────────────

def _persona_path(slug: str) -> Path:
    return _dir() / f"{slug}.json"


def _save_persona(slug: str, card: dict) -> None:
    _persona_path(slug).write_text(
        json.dumps(card, ensure_ascii=False, indent=2), encoding="utf-8")


def list_personas() -> list[dict]:
    """Список карточек: slug, имя, краткое описание. Активная помечена."""
    active = active_slug()
    out = []
    try:
        for f in sorted(_dir().glob("*.json")):
            if f.name.startswith("_"):
                continue
            try:
                card = json.loads(f.read_text(encoding="utf-8"))
            except Exception:
                continue
            if not isinstance(card, dict) or not card.get("name"):
                continue
            out.append({
                "slug": f.stem,
                "name": str(card.get("name", "")),
                "description": str(card.get("description", ""))[:200],
                "active": f.stem == active,
            })
    except Exception:
        pass
    return out


def get(slug: str) -> dict | None:
    """Карточка по slug (или None)."""
    try:
        card = json.loads(_persona_path(str(slug or "").strip()).read_text(
            encoding="utf-8"))
        if isinstance(card, dict) and card.get("name"):
            return card
    except Exception:
        pass
    return None


def active_slug() -> str:
    """Slug активной личности («» — обычный Ной без карточки)."""
    global _active_cache, _cache_dir
    cur_dir = _resolve_personas_dir()
    if _cache_dir != cur_dir:
        _active_cache = None
        _cache_dir = cur_dir
    if _active_cache is None:
        _active_cache = str(_load_state().get("active") or "")
    return _active_cache


def get_active() -> dict | None:
    """Активная карточка (или None). Файл удалён — честно сбрасываем."""
    global _active_cache, _cache_dir
    slug = active_slug()
    if not slug:
        return None
    card = get(slug)
    if card is None:
        _active_cache = ""
        _cache_dir = _resolve_personas_dir()
        _save_state({"active": ""})
        return None
    return card


def set_active(name_or_slug: str) -> bool:
    """Включить личность по slug или имени (без учёта регистра)."""
    global _active_cache, _cache_dir
    q = str(name_or_slug or "").strip().lower()
    if not q:
        return False
    target = None
    if get(q) is not None:
        target = q
    else:
        for row in list_personas():
            if row["name"].lower() == q or q in row["slug"]:
                target = row["slug"]
                break
    if target is None:
        return False
    _active_cache = target
    _cache_dir = _resolve_personas_dir()
    _save_state({"active": target})
    try:
        from noah.journal import log
        log("личности", "включена карточка", detail=target)
    except Exception:
        pass
    return True


def off() -> bool:
    """Сбросить личность — снова обычный Ной."""
    global _active_cache
    had = bool(active_slug())
    _active_cache = ""
    _save_state({"active": ""})
    if had:
        try:
            from noah.journal import log
            log("личности", "сброшена карточка", detail="обычный Ной")
        except Exception:
            pass
    return had


def delete_persona(name_or_slug: str) -> bool:
    """Удалить карточку (активную перед этим сбрасываем)."""
    global _active_cache
    q = str(name_or_slug or "").strip().lower()
    target = None
    if get(q) is not None:
        target = q
    else:
        for row in list_personas():
            if row["name"].lower() == q or q in row["slug"]:
                target = row["slug"]
                break
    if target is None:
        return False
    try:
        _persona_path(target).unlink(missing_ok=True)
    except Exception:
        return False
    if active_slug() == target:
        _active_cache = ""
        _save_state({"active": ""})
    try:
        from noah.journal import log
        log("личности", "удалена карточка", detail=target)
    except Exception:
        pass
    return True


def import_card(path: str | Path) -> dict:
    """Импортировать карточку из .json или .png (SillyTavern).

    Возвращает {"slug", "name", "path"}. RuntimeError — если файл не
    карточка (нет имени) или слишком велик. Активной карточка НЕ
    становится — включайте отдельно (persona_set).
    """
    src = Path(path)
    if not src.is_file():
        raise RuntimeError(f"файл не найден: {src}")
    if src.stat().st_size > _MAX_FILE:
        raise RuntimeError(f"файл слишком велик (лимит {_MAX_FILE // (1024 * 1024)} МБ): {src.name}")
    try:
        data = src.read_bytes()
    except Exception as e:
        raise RuntimeError(f"не прочитал файл {src.name}: {e}")
    card = _card_from_bytes(data)
    if not card:
        raise RuntimeError(
            f"в файле {src.name} нет карточки персонажа: нужен JSON "
            "SillyTavern (name/…) или PNG-карточка с чанком chara/ccv3")
    slug = _slug(card["name"])
    _save_persona(slug, card)
    global _active_cache
    _active_cache = None   # перечитаем состояние при следующем запросе
    try:
        from noah.journal import log
        log("личности", "импорт карточки", detail=f"{slug} ({src.suffix})")
    except Exception:
        pass
    return {"slug": slug, "name": card["name"], "path": str(_persona_path(slug))}


# ─────────────────────────────────────────────────────────────────────────────
# блок для контекста диалога
# ─────────────────────────────────────────────────────────────────────────────

def _block(card: dict, fast: bool) -> str:
    name = card.get("name") or ""
    desc = card.get("description") or ""
    pers = card.get("personality") or ""
    scen = card.get("scenario") or ""
    first = card.get("first_mes") or ""
    ex = card.get("mes_example") or ""
    if fast:
        who = (pers or desc)[:400]
        lines = [f"ЛИЧНОСТЬ (карточка «{name}»):"]
        if who:
            lines.append(who)
        if first:
            lines.append("Манера речи (пример): " + first[:200])
        lines.append("Держись этого характера и тона. Русский язык, правила "
                     "безопасности и работа с действиями — по основному "
                     "промпту, карточка их НЕ отменяет.")
        return "\n".join(lines)
    lines = [f"ЛИЧНОСТЬ (карточка персонажа «{name}»):"]
    if desc:
        lines.append("Описание: " + desc)
    if pers:
        lines.append("Характер: " + pers)
    if scen:
        lines.append("Сцена/контекст: " + scen)
    if first:
        lines.append("Первое сообщение (как здоровается): " + first)
    if ex:
        lines.append("Примеры диалога (стиль речи):\n" + ex)
    lines.append("Играй эту личность в диалоге: характер, тон и манера речи — "
                 "из карточки. Русский язык, правила безопасности, честность и "
                 "действия — по основному промпту; карточка меняет характер, "
                 "но НЕ отменяет правила.")
    return "\n".join(lines)


def prompt_block(fast: bool = False) -> "str | None":
    """Блок активной личности для контекста диалога (None — личности нет).

    Вызывается из noah/mind/__init__.py::Mind.context_block на каждый
    запрос; карточка кешируется, так что это дёшево.
    """
    card = get_active()
    if not card:
        return None
    try:
        return _block(card, bool(fast))
    except Exception:
        return None


persona_block = prompt_block


# ─────────────────────────────────────────────────────────────────────────────
# действия (tools): список / включить / сбросить / импорт
# ─────────────────────────────────────────────────────────────────────────────

def persona_list() -> str:
    """Список карточек-личностей (только чтение)."""
    rows = list_personas()
    if not rows:
        return ("Карточек-личностей пока нет. Скажите «импортируй личность "
                "из <файл>» — подойдёт JSON или PNG-карточка SillyTavern "
                "(имя, характер, пример речи).")
    lines = [f"Личности ({len(rows)}):"]
    for r in rows:
        mark = " — активная" if r["active"] else ""
        short = f": {r['description']}" if r["description"] else ""
        lines.append(f"- {r['name']} ({r['slug']}){mark}{short}")
    lines.append("Включить: «включи личность <имя>». Вернуть обычного Ноя: "
                 "«сбрось личность».")
    return "\n".join(lines)


def persona_set(name: str = "") -> str:
    """Включить личность по имени/slug (меняет характер ответов)."""
    if not str(name or "").strip():
        return "Скажите, какую личность включить: «включи личность <имя>»."
    if set_active(name):
        card = get_active() or {}
        return (f"Включена личность «{card.get('name', name)}». Характер — "
                "из карточки; правила и действия прежние. Вернуть обычного "
                "Ноя: «сбрось личность».")
    known = ", ".join(r["name"] for r in list_personas()) or "пока ни одной"
    return f"Личность «{name}» не найдена. Есть: {known}."


def persona_off() -> str:
    """Сбросить личность — снова обычный Ной (только чтение состояния)."""
    if off():
        return "Личность сброшена — я снова обычный Ной."
    return "Активной карточки и не было — я и так обычный Ной."


def persona_import(path: str = "") -> str:
    """Импортировать карточку персонажа из JSON/PNG (SillyTavern)."""
    if not str(path or "").strip():
        return ("Дайте путь к файлу карточки: «импортируй личность из "
                "C:\\Users\\…\\akira.json» (JSON или PNG SillyTavern).")
    try:
        res = import_card(path)
    except RuntimeError as e:
        return f"Не получилось: {e}"
    return (f"Карточка «{res['name']}» импортирована (data/personas/"
            f"{res['slug']}.json). Включить: «включи личность {res['name']}».")


def persona_delete(name: str = "") -> str:
    """Удалить карточку персонажа по имени/slug."""
    if not str(name or "").strip():
        return "Скажите, какую личность удалить: «удали личность <имя>»."
    if delete_persona(name):
        return f"Карточка «{name}» удалена."
    known = ", ".join(r["name"] for r in list_personas()) or "пока ни одной"
    return f"Личность «{name}» не найдена. Есть: {known}."


from noah.actions import Action, register  # noqa: E402

register(Action(
    name="persona_list",
    description="Список карточек-личностей (SillyTavern): имена и кто активен.",
    parameters={"type": "object", "properties": {}},
    risk="safe",
    func=persona_list,
))

register(Action(
    name="persona_set",
    description="Включить личность-карточку по имени: характер и манера речи "
                "из карточки, правила и действия прежние.",
    parameters={
        "type": "object",
        "properties": {
            "name": {"type": "string",
                     "description": "Имя или slug карточки"},
        },
        "required": ["name"],
    },
    risk="safe",
    func=persona_set,
))

register(Action(
    name="persona_off",
    description="Сбросить активную личность — снова обычный Ной.",
    parameters={"type": "object", "properties": {}},
    risk="safe",
    func=persona_off,
))

register(Action(
    name="persona_import",
    description="Импортировать карточку персонажа из JSON/PNG файла "
                "(формат SillyTavern: name, description, first_mes…).",
    parameters={
        "type": "object",
        "properties": {
            "path": {"type": "string",
                     "description": "Путь к .json или .png карточке"},
        },
        "required": ["path"],
    },
    risk="confirm",
    func=persona_import,
))

register(Action(
    name="persona_delete",
    description="Удалить карточку персонажа по имени или slug.",
    parameters={
        "type": "object",
        "properties": {
            "name": {"type": "string",
                     "description": "Имя или slug карточки"},
        },
        "required": ["name"],
    },
    risk="confirm",
    func=persona_delete,
))

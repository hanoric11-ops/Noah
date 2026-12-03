"""Библиотека аватаров Ной (v0.36.4) — Grab3D, CC0 1.0.

Хозяин (30.11.2026): «Аватар самурай это не просто аватар, а отдельный
проект с библиотекой моделей — ознакомься с ссылкой… и это даст выбор
аватаров». Так и есть: Grab3D — библиотека 3D-моделей в общественном
достоянии (CC0 1.0, без регистрации и без указания авторства), а самурай
в ней — лишь одна из моделей. Поэтому здесь, а не «один самурай»:

  • КАТАЛОГ (`GRAB3D_MODELS`) — модели персонажей с настоящими адресами
    файлов Grab3D: /dl/<slug>/<slug>.glb (полная), <slug>-light.glb
    (лёгкая) и <slug>-rigged/<slug>-rigged.glb (со скелетом и анимацией
    ходьбы/бега). Адреса проверены на сайте 30.11.2026;
  • ВЫБОР — хозяин выбирает модель в настройках (панель → «Стиль
    аватара»), выбор помнится в manifest.json;
  • ПОРТРЕТ — тяжёлый GLB (12–29 МБ, 800 тыс. треугольников) на слабом
    ПК рисовать живьём нельзя. Поэтому у аватара три честных уровня:
      1) спрайты состояний (PNG), если их отрендерили из GLB
         (noah/ui/render_sprites.py — нужны trimesh + Pillow);
      2) портрет модели (превью Grab3D, ~30 КБ) — скачивается мгновенно
         и работает всегда, даже без trimesh/Pillow;
      3) встроенный андроид (QPainter) — если нет ни того, ни другого.
    Что именно сейчас работает — видно в `status()`, причина — в журнале;
  • ЛИЦЕНЗИЯ — CC0 1.0: скачивание без логина, использование личное и
    коммерческое, указание автора не требуется (LICENSE.txt модели
    лежит рядом с файлом на Grab3D).
"""
from __future__ import annotations

import json
from pathlib import Path

from noah import DATA_DIR

AVATARS_DIR = Path(DATA_DIR) / "avatars"
MANIFEST_FILE = AVATARS_DIR / "manifest.json"

GRAB3D = "https://grab3d.com"
GRAB3D_LICENSE = "CC0 1.0 (общественное достояние)"
# Превью модели (то же, что видно в каталоге Grab3D): 400 px, ~30 КБ.
GRAB3D_PREVIEW = "https://grab3d.com/m/{slug}/thumb-400.webp"
GRAB3D_PAGE = "https://grab3d.com/models/{category}/{slug}/"


def glb_urls(slug: str) -> dict[str, str]:
    """Адреса GLB-вариантов модели на Grab3D (полная/лёгкая/со скелетом)."""
    return {
        "full": f"https://grab3d.com/dl/{slug}/{slug}.glb",
        "light": f"https://grab3d.com/dl/{slug}/{slug}-light.glb",
        "rigged": f"https://grab3d.com/dl/{slug}-rigged/{slug}-rigged.glb",
    }


# ─────────────────────────────────────────────────────────────────────────────
# Каталог моделей-аватаров (Grab3D, CC0 1.0)
# slug — часть адреса на Grab3D и имя файла у нас; name — подпись для панели.
# ─────────────────────────────────────────────────────────────────────────────
GRAB3D_MODELS: dict[str, dict] = {
    "samurai": {"name": "Самурай", "category": "characters",
                "desc": "Красные лакированные доспехи, катана, рогатый шлем."},
    "android": {"name": "Фарфоровый андроид", "category": "characters",
                "desc": "Фарфоровые сегменты, янтарные глаза — в духе Ной."},
    "robot": {"name": "Робот", "category": "sci-fi",
              "desc": "Металлический корпус, чёрный визор, два голубых глаза."},
    "cyborg": {"name": "Киборг", "category": "characters",
               "desc": "Человек с механической рукой и ногой, куртка-бомбер."},
    "ninja": {"name": "Ниндзя", "category": "characters",
              "desc": "Индиго-одежды, маска, короткий меч за спиной."},
    "elf": {"name": "Эльф", "category": "characters",
            "desc": "Остроконечные уши, зелёная туника, компас на поясе."},
    "orc": {"name": "Орк", "category": "characters",
            "desc": "Степной наездник, клыки, шафрановый кафтан."},
    "pirate": {"name": "Пират", "category": "characters",
               "desc": "Треуголка с пером, сабля, синий камзол."},
    "armored-knight": {"name": "Рыцарь", "category": "characters",
                       "desc": "Серебряные доспехи, синий плащ, меч."},
    "sci-fi-soldier": {"name": "Солдат будущего", "category": "characters",
                       "desc": "Белая броня, голубые акценты, шлем."},
    "astronaut-in-spacesuit": {"name": "Космонавт", "category": "characters",
                               "desc": "Скафандр, золотой визор, ранец."},
    "skeleton-warrior": {"name": "Скелет-воин", "category": "characters",
                         "desc": "Бронзовый шлем, красная боевая юбка."},
    "vampire": {"name": "Вампир", "category": "characters",
                "desc": "Чёрный сюртук с красной подкладкой, клыки."},
    "plague-doctor": {"name": "Чумной доктор", "category": "characters",
                      "desc": "Маска-клюв, широкополая шляпа, длинный плащ."},
    "witch": {"name": "Ведьма", "category": "characters",
              "desc": "Баклажанная шляпа с травами, фартук с баночками."},
    "king": {"name": "Зимний король", "category": "characters",
             "desc": "Серебряная корона, горностай, бордовый дублет."},
    "queen": {"name": "Королева пустыни", "category": "characters",
              "desc": "Высокий головной убор, лазурный воротник."},
    "wizard": {"name": "Волшебник", "category": "characters",
               "desc": "Высокий волшебник в мантии (рядом с ведьмой и рыцарем)."},
    "dwarf": {"name": "Гном", "category": "characters",
              "desc": "Медно-рыжая борода, лупа ювелира, фартук."},
    "goblin": {"name": "Гоблин-мастеровой", "category": "characters",
               "desc": "Латунные очки, лоскутный сюртук, пояс с инструментом."},
    "troll": {"name": "Мостовой тролль", "category": "characters",
              "desc": "Мшистая кожа, жёлтые цветы на плечах, кора вместо килта."},
    "alien-grey": {"name": "Серый пришелец", "category": "characters",
                   "desc": "Большая голова, чёрные миндалевидные глаза."},
    "stylized-mannequin": {"name": "Деревянный манекен", "category": "characters",
                           "desc": "Ясень и орех, шаровые суставы — нейтрально."},
    "scientist": {"name": "Учёный", "category": "characters",
                  "desc": "Белый халат, очки, седые кудри."},
    "doctor": {"name": "Врач", "category": "characters",
               "desc": "Халат, стетоскоп, очки."},
    "nurse": {"name": "Медсестра", "category": "characters",
              "desc": "Малиновая форма, стетоскоп, бейдж."},
    "chef": {"name": "Повар", "category": "characters",
             "desc": "Колпак, белый китель, клетчатые брюки."},
    "businessman": {"name": "Бизнесмен", "category": "characters",
                    "desc": "Тёмно-синий костюм в тонкую полоску, оранжевый галстук."},
    "police-officer": {"name": "Полицейский", "category": "characters",
                       "desc": "Тёмно-синяя форма, фуражка, тактический жилет."},
    "firefighter": {"name": "Пожарный", "category": "characters",
                    "desc": "Боевая одежда, жёлтые полосы, каска."},
    "construction-worker": {"name": "Строитель", "category": "characters",
                            "desc": "Каска, оранжевый жилет, пояс с инструментом."},
    "farmer": {"name": "Фермер", "category": "characters",
               "desc": "Соломенная шляпа, клетчатая рубашка, комбинезон."},
    "steampunk-inventor": {"name": "Стимпанк-изобретатель", "category": "characters",
                           "desc": "Цилиндр с латунными очками, кожаный фартук."},
    "hooded-rogue": {"name": "Разбойник в капюшоне", "category": "characters",
                     "desc": "Капюшон, зелёный шарф, длинный кожаный плащ."},
    "santa-claus": {"name": "Дед Мороз", "category": "characters",
                    "desc": "Красный бархат, белая борода, мешок."},
    "child": {"name": "Ребёнок", "category": "characters",
              "desc": "Жёлтый дождевик, красные сапожки."},
    "hoodie-teen": {"name": "Подросток", "category": "characters",
                    "desc": "Зелёное худи, рюкзак, кроссовки."},
    "woman": {"name": "Женщина (casual)", "category": "characters",
              "desc": "Рыжие волосы, ржавый блейзер, джинсы."},
    "man": {"name": "Мужчина (casual)", "category": "characters",
            "desc": "Борода, оливковая куртка-бомбер, кроссовки."},
}

# Встроенный аватар — рисуется QPainter, файлов не требует.
BUILTIN = "android_qpainter"


def _model_entry(slug: str) -> dict:
    """Полная запись модели для панели/статуса (имя, размеры, адреса)."""
    m = GRAB3D_MODELS[slug]
    return {
        "name": str(m["name"]),
        "style": slug,
        "builtin": False,
        "source": "Grab3D.com",
        "license": GRAB3D_LICENSE,
        "category": str(m.get("category", "characters")),
        "desc": str(m.get("desc", "")),
        "formats": ["glb", "fbx", "blend", "usdz"],
        "page": GRAB3D_PAGE.format(category=m.get("category", "characters"),
                                   slug=slug),
        "preview": GRAB3D_PREVIEW.format(slug=slug),
        "urls": glb_urls(slug),
        "url": GRAB3D,
    }


MODELS: dict[str, dict] = {
    "android": {
        "name": "Андроид-аватар (встроенный)",
        "style": "android",
        "builtin": True,
        "desc": "RK900-подобный андроид, нарисованный QPainter — без файлов.",
    },
}
for _slug in GRAB3D_MODELS:
    MODELS[_slug] = _model_entry(_slug)


def models_dir() -> Path:
    """Папка моделей аватаров (создаётся при первом потреблении)."""
    AVATARS_DIR.mkdir(parents=True, exist_ok=True)
    return AVATARS_DIR


def style_dir(style: str) -> Path:
    """Папка стиля БЕЗ создания (для проверок в панели: 39 моделей)."""
    return AVATARS_DIR / style


def sprite_dir(style: str) -> Path:
    """Папка спрайтов для стиля (PNG-показы для каждого состояния)."""
    d = style_dir(style)
    d.mkdir(parents=True, exist_ok=True)
    return d


def model_file(style: str, fmt: str = "glb") -> Path:
    """Путь к скачанной модели (без проверки наличия)."""
    return AVATARS_DIR / f"{style}.{fmt}"


def portrait_file(style: str) -> Path:
    """Путь к портрету модели (превью Grab3D, our copy в папке спрайтов)."""
    return AVATARS_DIR / style / "portrait.webp"


# ─────────────────────────────────────────────────────────────────────────────
# Манифест пользовательского выбора
# ─────────────────────────────────────────────────────────────────────────────

def load_manifest() -> dict:
    """Читать манифест пользовательских выборов (кто активен)."""
    if not MANIFEST_FILE.exists():
        return {"active": "android"}
    try:
        data = json.loads(MANIFEST_FILE.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or "active" not in data:
            return {"active": "android"}
        return data
    except Exception:
        return {"active": "android"}


def save_manifest(data: dict) -> None:
    """Записать манифест (активный стиль + история + варианты моделей)."""
    try:
        AVATARS_DIR.mkdir(parents=True, exist_ok=True)
        MANIFEST_FILE.write_text(
            json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception:
        pass


def active_style() -> str:
    """Текущий активный стиль аватара (с проверкой готовности)."""
    style = str(load_manifest().get("active", "android"))
    if style != "android" and not style_ready(style):
        # Модель/спрайты/портрет нет — честно возвращаем android
        return "android"
    return style


def set_active(style: str, variant: str = "") -> bool:
    """Выбрать активный стиль. Возвращает True, если стиль готов."""
    if style not in MODELS and style not in list_custom():
        return False
    if style != "android" and not style_ready(style):
        return False
    data = load_manifest()
    data["active"] = style
    if variant:
        data["variant"] = str(variant)
    data.setdefault("history", []).append(style)
    data["history"] = data["history"][-5:]
    save_manifest(data)
    return True


# ─────────────────────────────────────────────────────────────────────────────
# v0.36.3: СВОИ модели аватаров (локальные файлы + поиск в папке)
# ─────────────────────────────────────────────────────────────────────────────

# Поддерживаемые форматы 3D-моделей
CUSTOM_FORMATS = ("glb", "gltf", "obj", "fbx")
CUSTOM_MIN_SIZE = 10_000   # 10 КБ — ниже — не модель, а ошибочный файл


def _custom_dir() -> Path:
    """Папка с файлами пользовательских моделей (копии для безопасности)."""
    d = AVATARS_DIR / "custom"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _normalize_name(name: str) -> str:
    """Имя стиля из имени файла: без расширения, нижний регистр, безопасный.

    Пробелы и не-латинские символы — через «-»: стиль — идентификатор
    папки спрайтов, лучше без пробелов.
    """
    n = str(name or "").strip().lower()
    n = n.rsplit(".", 1)[0] if "." in n else n
    n = "".join(c if (c.isalnum() or c in "-_") else "-" for c in n)
    n = "-".join(filter(None, (part for part in n.split("-"))))
    return (n or "custom")[:40]


def _valid_model_file(path: Path) -> str | None:
    """Проверить файл как 3D-модель: расширение + размер. Возвращает fmt."""
    ext = path.suffix.lower().lstrip(".")
    if ext not in CUSTOM_FORMATS:
        return None
    if not path.exists() or path.stat().st_size < CUSTOM_MIN_SIZE:
        return None
    return ext


def register_custom(path: str | Path, name: str | None = None) -> dict:
    """Зарегистрировать локальную модель как свой аватар.

    Файл копируется в data/avatars/custom/ (оригинал не трогается),
    записывается в манифест. Имя стиля — из имени файла (или явно).
    Возвращает запись манифеста; RuntimeError — если файл не модель.
    """
    src = Path(path)
    fmt = _valid_model_file(src)
    if fmt is None:
        raise RuntimeError(
            f"неверный файл модели: {src.name} — нужен "
            + "/".join("." + f for f in CUSTOM_FORMATS)
            + f" (минимум {CUSTOM_MIN_SIZE // 1024} КБ)")
    style = _normalize_name(name or src.stem)
    dst = _custom_dir() / f"{style}.{fmt}"
    try:
        import shutil
        if dst.exists():
            dst.unlink()
        shutil.copy2(src, dst)
    except Exception as e:
        raise RuntimeError(f"не скопировал файл модели в папку аватаров: {e}")
    data = load_manifest()
    custom = data.setdefault("custom", {})
    custom[style] = {"format": fmt, "source": str(src), "size": dst.stat().st_size}
    data.setdefault("history", []).append(style)
    save_manifest(data)
    return {"style": style, "format": fmt, "path": str(dst),
            "size": dst.stat().st_size}


def scan_folder(folder: str | Path) -> list[dict]:
    """Найти модели в папке и зарегистрировать каждую. Возвращает добавленные."""
    root = Path(folder)
    if not root.is_dir():
        raise RuntimeError(f"папка не существует: {root}")
    added: list[dict] = []
    for p in sorted(root.rglob("*")):
        if p.is_file() and _valid_model_file(p):
            try:
                added.append(register_custom(p))
            except RuntimeError:
                continue
    return added


def custom_path(style: str) -> Path | None:
    """Путь к зарегистрированной пользовательской модели."""
    data = load_manifest()
    entry = (data.get("custom") or {}).get(style)
    if not entry:
        return None
    for fmt in CUSTOM_FORMATS:
        p = _custom_dir() / f"{style}.{fmt}"
        if p.exists():
            return p
    return None


def list_custom() -> dict[str, dict]:
    """Все зарегистрированные пользовательские модели (то, что на диске)."""
    data = load_manifest()
    out: dict[str, dict] = {}
    for style, entry in (data.get("custom") or {}).items():
        p = custom_path(style)
        if p is not None:
            out[style] = {
                "format": entry.get("format", p.suffix.lower().lstrip(".")),
                "source": entry.get("source", ""),
                "size": p.stat().st_size,
                "ready": sprites_ready(style),
            }
    return out


def remove_custom(style: str) -> bool:
    """Удалить регистрацию (и файл) пользовательской модели."""
    data = load_manifest()
    custom = data.get("custom") or {}
    if style not in custom:
        return False
    p = custom_path(style)
    if p is not None:
        try:
            p.unlink(missing_ok=True)
        except Exception:
            pass
    # и спрайты этого стиля
    sd = sprite_dir(style)
    try:
        for f in sd.glob("*.png"):
            f.unlink(missing_ok=True)
    except Exception:
        pass
    custom.pop(style, None)
    data["custom"] = custom
    save_manifest(data)
    return True


def render_custom(style: str, size: int = 150) -> bool:
    """Сгенерировать спрайты для пользовательской модели (trimesh/Pillow).

    Запускает render_sprites в subprocess (как для Самурай) — тяжёлый
    процесс не блокирует интерфейс. Возвращает True, если спрайты готовы.
    """
    p = custom_path(style)
    if p is None:
        return False
    import subprocess
    import sys
    try:
        r = subprocess.run(
            [sys.executable, "-m", "noah.ui.render_sprites",
             "--model", str(p), "--style", style, "--size", str(size)],
            capture_output=True, text=True, timeout=300)
        return r.returncode == 0 and sprites_ready(style)
    except Exception:
        return False


# ─────────────────────────────────────────────────────────────────────────────
# Проверка готовности
# ─────────────────────────────────────────────────────────────────────────────

STATES = ("idle", "thinking", "acting", "waiting_confirm", "error")


def sprites_ready(style: str) -> bool:
    """Есть ли спрайты для стиля (PNG для каждого состояния)."""
    if style == "android":
        return True
    d = style_dir(style)
    try:
        for state in STATES:
            p = d / f"{state}.png"
            if not p.exists() or p.stat().st_size < 100:
                return False
    except OSError:
        return False
    return True


def portrait_ready(style: str) -> bool:
    """Есть ли портрет модели (превью Grab3D) — работает без trimesh."""
    if style == "android":
        return True
    for name in ("portrait.webp", "portrait.png", "portrait.jpg"):
        p = AVATARS_DIR / style / name
        if p.exists() and p.stat().st_size > 500:
            return True
    return False


def portrait_path(style: str) -> Path | None:
    """Путь к готовому портрету или None."""
    for name in ("portrait.webp", "portrait.png", "portrait.jpg"):
        p = AVATARS_DIR / style / name
        if p.exists() and p.stat().st_size > 500:
            return p
    return None


def style_ready(style: str) -> bool:
    """Стиль можно показывать? (спрайты, портрет или хотя бы модель)."""
    if style == "android":
        return True
    return sprites_ready(style) or portrait_ready(style) or model_ready(style)


def model_ready(style: str) -> bool:
    """Есть ли скачанная 3D-модель для стиля."""
    if style == "android":
        return True
    for fmt in ("glb", "gltf", "fbx"):
        p = model_file(style, fmt)
        if p.exists() and p.stat().st_size > 10_000:
            return True
    return False


def model_path(style: str) -> Path | None:
    """Путь к скачанной модели или None."""
    if style == "android":
        return None
    for fmt in ("glb", "gltf", "fbx"):
        p = model_file(style, fmt)
        if p.exists() and p.stat().st_size > 10_000:
            return p
    return None


def status() -> dict:
    """Общий отчёт о библиотеке: что готово, что нет."""
    out = {}
    for key, m in MODELS.items():
        out[key] = {
            **m,
            "sprites_ready": sprites_ready(key),
            "portrait_ready": portrait_ready(key),
            "model_ready": model_ready(key),
            "ready": style_ready(key),
            "model_path": str(model_path(key)) if model_path(key) else "",
            # v0.36.4: путь БЕЗ создания папки — панель только спрашивает
            "sprite_dir": str(style_dir(key)),
        }
    out["active"] = active_style()
    return out


def list_models(only_ready: bool = False) -> list[dict]:
    """Список моделей с готовностью для UI."""
    st = status()
    rows = [st[key] for key in MODELS]
    if only_ready:
        rows = [r for r in rows if r.get("ready")]
    return rows


def installed_count() -> tuple[int, int]:
    """(готовых, всего) — для строки статуса в настройках."""
    total = len(MODELS)
    ready = sum(1 for r in list_models() if r.get("ready"))
    return ready, total


# ─────────────────────────────────────────────────────────────────────────────
# Скачивание модели и портрета через dlman
# ─────────────────────────────────────────────────────────────────────────────

def download_model(slug: str, variant: str = "glb", progress=None,
                   on_done=None) -> Path:
    """Скачать GLB-модель выбранного аватара с Grab3D (атомарно, с журналом).

    variant: "glb" (полная, 12–29 МБ) | "light" (1K-текстуры, ~12 МБ) |
    "rigged" (со скелетом и ходьбой/бегом).
    Возвращает путь к скачанному GLB.
    """
    from noah.dlman import download
    if slug not in GRAB3D_MODELS:
        raise ValueError(f"модель «{slug}» не из библиотеки Grab3D")
    variant = str(variant or "glb").strip().lower()
    if variant not in ("glb", "light", "rigged"):
        variant = "glb"
    url = glb_urls(slug)[variant]
    dst = model_file(slug, "glb")
    return download(f"avatar.{slug}.{variant}", url, dst, min_size=10_000,
                    progress=progress, on_done=on_done,
                    note_done=f"модель «{MODELS[slug]['name']}» уже скачана")


def download_portrait(slug: str, progress=None, on_done=None) -> Path:
    """Скачать портрет модели (превью Grab3D, ~30 КБ) — мгновенный аватар.

    Работает без trimesh и Pillow: Qt показывает webp сам. Если превью
    недоступно — честная ошибка dlman, аватар остаётся прежним.
    """
    from noah.dlman import download
    if slug not in GRAB3D_MODELS:
        raise ValueError(f"модель «{slug}» не из библиотеки Grab3D")
    dst = portrait_file(slug)
    dst.parent.mkdir(parents=True, exist_ok=True)
    return download(f"avatar.{slug}.portrait",
                    GRAB3D_PREVIEW.format(slug=slug), dst, min_size=500,
                    progress=progress, on_done=on_done,
                    note_done=f"портрет «{MODELS[slug]['name']}» уже скачан")

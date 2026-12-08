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
import mimetypes
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import quote, unquote, urlparse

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


# Категории для галереи персонажей (ui_group)
GALLERY_CATEGORIES = (
    ("all", "Все"),
    ("builtin", "Встроенные 3D"),
    ("scifi", "Кибер / Sci-Fi"),
    ("fantasy", "Фэнтези"),
    ("professions", "Профессии"),
    ("casual", "Персонажи"),
    ("custom", "Мои файлы"),
)

_STYLE_GROUP_MAP = {
    "robot": "scifi",
    "cyborg": "scifi",
    "sci-fi-soldier": "scifi",
    "astronaut-in-spacesuit": "scifi",
    "alien-grey": "scifi",
    "steampunk-inventor": "scifi",
    "android": "scifi",
    "grab3d-android": "scifi",
    "samurai": "fantasy",
    "ninja": "fantasy",
    "elf": "fantasy",
    "orc": "fantasy",
    "pirate": "fantasy",
    "armored-knight": "fantasy",
    "skeleton-warrior": "fantasy",
    "vampire": "fantasy",
    "plague-doctor": "fantasy",
    "witch": "fantasy",
    "king": "fantasy",
    "queen": "fantasy",
    "wizard": "fantasy",
    "dwarf": "fantasy",
    "goblin": "fantasy",
    "troll": "fantasy",
    "hooded-rogue": "fantasy",
    "scientist": "professions",
    "doctor": "professions",
    "nurse": "professions",
    "chef": "professions",
    "businessman": "professions",
    "police-officer": "professions",
    "firefighter": "professions",
    "construction-worker": "professions",
    "farmer": "professions",
}


def _model_entry(slug: str, style_id: str | None = None) -> dict:
    """Полная запись модели для панели/статуса (имя, размеры, адреса)."""
    m = GRAB3D_MODELS[slug]
    ui_group = _STYLE_GROUP_MAP.get(style_id or slug, "casual")
    return {
        "name": str(m["name"]),
        "style": style_id or slug,
        "grab_slug": slug,
        "builtin": False,
        "source": "Grab3D.com",
        "license": GRAB3D_LICENSE,
        "category": str(m.get("category", "characters")),
        "ui_group": ui_group,
        "ui_badge": "CC0 3D",
        "desc": str(m.get("desc", "")),
        "formats": ["glb", "fbx", "blend", "usdz"],
        "page": GRAB3D_PAGE.format(category=m.get("category", "characters"),
                                   slug=slug),
        "preview": GRAB3D_PREVIEW.format(slug=slug),
        "urls": glb_urls(slug),
        "url": GRAB3D,
    }


def _resolve_grab3d_slug(style: str) -> str:
    """Вернуть slug на Grab3D для стиля (учитывает алиас grab3d-android)."""
    s = str(style or "").strip()
    if s in GRAB3D_MODELS:
        return s
    entry = MODELS.get(s)
    if isinstance(entry, dict):
        gs = str(entry.get("grab_slug") or "").strip()
        if gs in GRAB3D_MODELS:
            return gs
    return ""


def is_grab3d_style(style: str) -> bool:
    """Является ли стиль моделью каталога Grab3D."""
    return bool(_resolve_grab3d_slug(style))


MODELS: dict[str, dict] = {
    "android": {
        "name": "Ной (Квантовая Сфера Core)",
        "style": "android",
        "builtin": True,
        "web3d_supported": True,
        "ui_group": "builtin",
        "ui_badge": "Встроенный 3D + 2D",
        "desc": "Модернизированная квантовая сфера в стиле Джарвиса: плазменное ядро и кристалл, стеклянная Fresnel-оболочка, 48-лучевой голосовой эквалайзер, 480 нейрочастиц и 5 прецизионных гиро-колец.",
    },
    "aria-3d": {
        "name": "Ария (Астральный Оракул)",
        "style": "aria-3d",
        "builtin": True,
        "web3d_supported": True,
        "ui_group": "builtin",
        "ui_badge": "Встроенный 3D + 2D",
        "desc": "Парящая крылатая сущность с короной и 4 сочленёнными крыльями, выразительным 3D-лицом, живыми глазами/губами, 4 HUD-орбитами и 420 частицами.",
    },
    "anime-girl": {
        "name": "Мира (Аниме-девушка)",
        "style": "anime-girl",
        "builtin": True,
        "web3d_supported": True,
        "ui_group": "builtin",
        "ui_badge": "Встроенный 3D + 2D",
        "desc": "Оригинальная 3D аниме-девушка в духе Stella/Astra: большие блестящие глаза, румянец, липсинк, два хвостика и юбка с пружинной физикой, живая пластика тела и рук.",
    },
    "anime-boy": {
        "name": "Кай (Аниме-парень)",
        "style": "anime-boy",
        "builtin": True,
        "web3d_supported": True,
        "ui_group": "builtin",
        "ui_badge": "Встроенный 3D + 2D",
        "desc": "Оригинальный 3D аниме-парень в духе Stella/Astra: выразительные глаза, липсинк, многослойная причёска и шарф с пружинной физикой, стильный бомбер и живая пластика.",
    },
}
for _slug in GRAB3D_MODELS:
    if _slug not in MODELS:
        MODELS[_slug] = _model_entry(_slug)
    else:
        _alias = f"grab3d-{_slug}"
        if _alias not in MODELS:
            MODELS[_alias] = _model_entry(_slug, style_id=_alias)


def is_builtin(style: str) -> bool:
    """Встроенный аватар, который работает локально без скачивания файлов."""
    return str(style or "").strip() in ("android", "aria-3d", "anime-girl", "anime-boy")


def web3d_dir() -> Path:
    """Папка статических файлов 3D-сцены (Three.js + @pixiv/three-vrm)."""
    try:
        from noah import RESOURCE_DIR
        cand = Path(RESOURCE_DIR) / "noah" / "ui" / "web3d"
        if cand.is_dir():
            return cand
    except Exception:
        pass
    return Path(__file__).resolve().parent / "web3d"


def web3d_ready() -> bool:
    """Проверить, что локальный 3D-рендерер (index.html, scene.js, Three/VRM) на месте."""
    d = web3d_dir()
    return all(
        (d / rel).is_file()
        for rel in (
            "index.html",
            "scene.js",
            "vendor/three.module.js",
            "vendor/three-vrm.module.min.js",
            "vendor/jsm/loaders/GLTFLoader.js",
        )
    )


def profile_avatar_style(cfg: dict | None, profile: str | None = None) -> str:
    """Вернуть стиль аватара для профиля (или общий ui.avatar_style)."""
    if not isinstance(cfg, dict):
        return "android"
    profs = cfg.get("profiles") if isinstance(cfg.get("profiles"), dict) else {}
    act = str(profile or profs.get("active") or "default").strip() or "default"
    pdata = (profs.get("data") or {}).get(act) if isinstance(profs.get("data"), dict) else {}
    if isinstance(pdata, dict) and str(pdata.get("avatar_style") or "").strip():
        return str(pdata["avatar_style"]).strip()
    ui = cfg.get("ui") if isinstance(cfg.get("ui"), dict) else {}
    return str(ui.get("avatar_style") or "android").strip() or "android"


def bind_profile_avatar(cfg: dict, profile: str | None, style: str) -> str:
    """Привязать стиль аватара к профилю пользователя (и ui.avatar_style для активного)."""
    st = str(style or "android").strip() or "android"
    ui = cfg.setdefault("ui", {})
    prev_ui = str(ui.get("avatar_style") or "android").strip() or "android"
    profs = cfg.setdefault("profiles", {})
    active_p = str(profs.get("active") or "default").strip() or "default"
    act = str(profile or active_p).strip() or "default"
    data_map = profs.setdefault("data", {})
    if act != "default":
        d_def = data_map.get("default")
        if isinstance(d_def, dict) and not str(d_def.get("avatar_style") or "").strip():
            d_def["avatar_style"] = prev_ui
        elif "default" not in data_map:
            data_map["default"] = {"avatar_style": prev_ui}
    pdata = data_map.setdefault(act, {})
    if isinstance(pdata, dict):
        pdata["avatar_style"] = st
    if profile is None or act == active_p:
        ui["avatar_style"] = st
    return st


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
    if not is_builtin(style) and not style_ready(style):
        # Модель/спрайты/портрет нет — честно возвращаем android
        return "android"
    return style


def set_active(style: str, variant: str = "") -> bool:
    """Выбрать активный стиль. Возвращает True, если стиль готов."""
    if style not in MODELS and style not in list_custom():
        return False
    if not is_builtin(style) and not style_ready(style):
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

# Поддерживаемые форматы 3D-моделей (включая VRM с мимикой/липсинком!)
CUSTOM_FORMATS = ("vrm", "glb", "gltf", "obj", "fbx")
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


def run_render_sprites(style: str, model_path: "str | Path | None" = None, size: int = 150) -> bool:
    """Сгенерировать PNG-спрайты состояний безопасно и для исходников, и для frozen Noah.exe."""
    import subprocess
    import sys

    if getattr(sys, "frozen", False):
        try:
            from noah.ui import render_sprites as _rs
            mpath = Path(model_path) if model_path is not None else None
            _rs.render(model_path=mpath, style=style, size=int(size or 150))
            return sprites_ready(style)
        except Exception:
            return False

    cmd = [sys.executable, "-m", "noah.ui.render_sprites", "--style", style]
    if model_path is not None:
        cmd.extend(["--model", str(model_path)])
    if int(size or 150) != 150:
        cmd.extend(["--size", str(int(size))])
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
        return r.returncode == 0 and sprites_ready(style)
    except Exception:
        return False


def render_custom(style: str, size: int = 150) -> bool:
    """Сгенерировать спрайты для пользовательской модели (trimesh/Pillow).

    Безопасно работает и в исходниках (subprocess), и в собранном Noah.exe (in-process).
    """
    p = custom_path(style)
    if p is None:
        return False
    return run_render_sprites(style=style, model_path=p, size=size)


# ─────────────────────────────────────────────────────────────────────────────
# Проверка готовности
# ─────────────────────────────────────────────────────────────────────────────

STATES = ("idle", "thinking", "acting", "waiting_confirm", "error")


def sprites_ready(style: str) -> bool:
    """Есть ли спрайты для стиля (PNG для каждого состояния)."""
    if is_builtin(style):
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
    if is_builtin(style):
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
    """Стиль можно показывать? (встроенный, спрайты, портрет, каталожная модель или custom .vrm)."""
    if is_builtin(style):
        return True
    cp = custom_path(style)
    if cp is not None and cp.suffix.lower() == ".vrm":
        return True
    return sprites_ready(style) or portrait_ready(style) or model_ready(style)


def model_ready(style: str) -> bool:
    """Есть ли скачанная каталожная 3D-модель (.vrm/.glb/.gltf/.fbx) для стиля."""
    if is_builtin(style):
        return True
    return model_path(style) is not None


def model_path(style: str) -> Path | None:
    """Путь к скачанной модели каталога или None."""
    if is_builtin(style):
        return None
    for fmt in ("vrm", "glb", "gltf", "fbx"):
        p = model_file(style, fmt)
        if p.exists() and p.stat().st_size > 10_000:
            return p
    return None


def resolve_3d_model_path(style: str) -> Path | None:
    """Путь к любой 3D-модели (.vrm/.glb/.gltf) — каталожной или импортированной в custom/."""
    if is_builtin(style):
        return None
    mp = model_path(style)
    if mp is not None and mp.suffix.lower() in (".vrm", ".glb", ".gltf"):
        return mp
    cp = custom_path(style)
    if cp is not None and cp.suffix.lower() in (".vrm", ".glb", ".gltf"):
        return cp
    return None


def glb_has_skeleton(path: Path | str | None) -> bool:
    """Быстро проверить по JSON-заголовку GLB/VRM/GLTF, содержит ли файл скелет (`skins`)."""
    if path is None:
        return False
    p = Path(path)
    try:
        if not p.is_file() or p.stat().st_size < 20:
            return False
        ext = p.suffix.lower()
        if ext == ".gltf":
            data = json.loads(p.read_text(encoding="utf-8", errors="ignore"))
            return bool(isinstance(data, dict) and data.get("skins"))
        if ext not in (".glb", ".vrm"):
            return False
        import struct
        with p.open("rb") as fh:
            hdr = fh.read(12)
            if len(hdr) < 12 or hdr[:4] != b"glTF":
                return False
            c_hdr = fh.read(8)
            if len(c_hdr) < 8:
                return False
            c_len, c_type = struct.unpack("<II", c_hdr)
            if c_type != 0x4E4F534A or c_len <= 0 or c_len > 16 * 1024 * 1024:
                return False
            raw_json = fh.read(c_len)
        data = json.loads(raw_json.decode("utf-8", errors="ignore"))
        return bool(isinstance(data, dict) and data.get("skins"))
    except Exception:
        return False


def model_has_skeleton(style: str) -> bool:
    """Есть ли у выбранной модели на диске реальный 3D-скелет (`skins`)."""
    if is_builtin(style):
        return True
    mp = resolve_3d_model_path(style) or model_path(style)
    return glb_has_skeleton(mp)


def status() -> dict:
    """Общий отчёт о библиотеке: что готово, что нет."""
    out = {}
    for key, m in MODELS.items():
        mp = resolve_3d_model_path(key) or model_path(key)
        out[key] = {
            **m,
            "sprites_ready": sprites_ready(key),
            "portrait_ready": portrait_ready(key),
            "model_ready": mp is not None or is_builtin(key),
            "rigged": is_builtin(key) or glb_has_skeleton(mp),
            "ready": style_ready(key),
            "model_path": str(mp) if mp else "",
            "has_vrm": bool(mp and mp.suffix.lower() == ".vrm"),
            # v0.36.4: путь БЕЗ создания папки — панель только спрашивает
            "sprite_dir": str(style_dir(key)),
        }
    for ckey, centry in list_custom().items():
        if ckey in out:
            continue
        cp = custom_path(ckey)
        fmt = str(centry.get("format") or (cp.suffix.lstrip(".") if cp else "glb"))
        out[ckey] = {
            "name": f"{ckey} (свой {fmt.upper()})",
            "style": ckey,
            "builtin": False,
            "custom": True,
            "ui_group": "custom",
            "ui_badge": f"Свой {fmt.upper()}",
            "web3d_supported": fmt.lower() in ("vrm", "glb", "gltf"),
            "source": "Пользовательский файл",
            "license": "Локальная модель",
            "desc": f"Импортированная 3D-модель ({fmt.upper()}).",
            "sprites_ready": sprites_ready(ckey),
            "portrait_ready": portrait_ready(ckey),
            "model_ready": cp is not None,
            "rigged": glb_has_skeleton(cp),
            "ready": style_ready(ckey),
            "model_path": str(cp) if cp else "",
            "has_vrm": bool(cp and cp.suffix.lower() == ".vrm"),
            "sprite_dir": str(style_dir(ckey)),
        }
    out["active"] = active_style()
    return out


def list_models(only_ready: bool = False, include_custom: bool = True) -> list[dict]:
    """Список моделей (встроенные, Grab3D и пользовательские .vrm/.glb) для UI."""
    st = status()
    keys = list(MODELS.keys())
    if include_custom:
        for k in st:
            if k != "active" and k not in MODELS:
                keys.append(k)
    rows = [st[k] for k in keys if k in st]
    if only_ready:
        rows = [r for r in rows if r.get("ready")]
    return rows


def installed_count() -> tuple[int, int]:
    """(готовых, всего) — для строки статуса в настройках."""
    rows = list_models()
    total = len(rows)
    ready = sum(1 for r in rows if r.get("ready"))
    return ready, total


_WEB3D_STATIC_EXTS = frozenset({
    ".html", ".js", ".mjs", ".css", ".json", ".txt",
    ".webp", ".png", ".jpg", ".jpeg",
})
_WEB3D_MODEL_EXTS = frozenset({
    ".vrm", ".glb", ".gltf", ".bin", ".webp", ".png", ".jpg", ".jpeg",
})

_WEB3D_MIME = {
    ".html": "text/html; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".mjs": "application/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".vrm": "model/gltf-binary",
    ".glb": "model/gltf-binary",
    ".gltf": "model/gltf+json",
    ".webp": "image/webp",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".txt": "text/plain; charset=utf-8",
}


class Web3DAssetServer:
    """Локальный read-only HTTP-сервер (127.0.0.1) для 3D-сцены WebEngine.

    Chromium блокирует ES importmap / fetch(.vrm/.glb) на схеме file:// из-за
    CORS, поэтому отдача идёт строго по loopback HTTP с проверкой границ
    папок (web3d_dir и AVATARS_DIR) и белого списка расширений.
    """

    def __init__(self, static_root: Path | None = None,
                 models_root: Path | None = None) -> None:
        self._static_root = Path(static_root or web3d_dir()).resolve()
        self._models_root = Path(models_root or AVATARS_DIR).resolve()
        self._httpd: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None
        self._port: int = 0
        self._lock = threading.Lock()

    @property
    def port(self) -> int:
        return self._port

    def base_url(self) -> str:
        return f"http://127.0.0.1:{self._port}" if self._port else ""

    def model_url_for_path(self, model_path_arg: Path | str) -> str:
        """Собрать локальный URL /models/... для файла модели внутри models_root."""
        if not self._port:
            return ""
        p = Path(model_path_arg).resolve()
        try:
            rel = p.relative_to(self._models_root)
        except ValueError:
            return ""
        parts = "/".join(quote(part) for part in rel.parts)
        return f"{self.base_url()}/models/{parts}"

    def _resolve_target(self, raw_path: str) -> Path | None:
        clean = unquote(urlparse(raw_path).path or "/")
        if "\x00" in clean:
            return None
        if clean.startswith("/models/"):
            rel_str = clean[len("/models/"):].lstrip("/")
            base = self._models_root
            allowed_exts = _WEB3D_MODEL_EXTS
        else:
            rel_str = "index.html" if clean in ("/", "") else clean.lstrip("/")
            base = self._static_root
            allowed_exts = _WEB3D_STATIC_EXTS
        if not rel_str:
            return None
        rel = Path(rel_str)
        if rel.is_absolute() or ".." in rel.parts:
            return None
        candidate = (base / rel).resolve()
        try:
            if not candidate.is_relative_to(base):
                return None
        except Exception:
            return None
        if not candidate.is_file():
            return None
        if candidate.suffix.lower() not in allowed_exts:
            return None
        return candidate

    def start(self) -> int:
        with self._lock:
            if self._httpd is not None and self._port:
                return self._port
            owner = self

            class _Handler(BaseHTTPRequestHandler):
                protocol_version = "HTTP/1.1"

                def do_GET(self) -> None:  # noqa: N802
                    target = owner._resolve_target(self.path)
                    if target is None:
                        body = b"Not Found"
                        self.send_response(404)
                        self.send_header("Content-Type", "text/plain; charset=utf-8")
                        self.send_header("Content-Length", str(len(body)))
                        self.end_headers()
                        self.wfile.write(body)
                        return
                    try:
                        data = target.read_bytes()
                    except OSError:
                        body = b"Read Error"
                        self.send_response(500)
                        self.send_header("Content-Type", "text/plain")
                        self.send_header("Content-Length", str(len(body)))
                        self.end_headers()
                        self.wfile.write(body)
                        return
                    ext = target.suffix.lower()
                    ctype = _WEB3D_MIME.get(ext) or mimetypes.guess_type(target.name)[0] or "application/octet-stream"
                    self.send_response(200)
                    self.send_header("Content-Type", ctype)
                    self.send_header("Content-Length", str(len(data)))
                    self.send_header("Cache-Control", "no-store")
                    self.end_headers()
                    self.wfile.write(data)

                def log_message(self, format: str, *args) -> None:
                    return

            self._httpd = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
            self._port = int(self._httpd.server_address[1])
            self._thread = threading.Thread(
                target=self._httpd.serve_forever,
                daemon=True,
                name="noah-web3d-assets",
            )
            self._thread.start()
            return self._port

    def stop(self) -> None:
        with self._lock:
            httpd = self._httpd
            self._httpd = None
            self._port = 0
        if httpd is not None:
            try:
                httpd.shutdown()
            except Exception:
                pass
            try:
                httpd.server_close()
            except Exception:
                pass


# ─────────────────────────────────────────────────────────────────────────────
# Скачивание модели и портрета через dlman
# ─────────────────────────────────────────────────────────────────────────────

def download_model(slug: str, variant: str = "glb", progress=None,
                   on_done=None, force: bool = False,
                   only_variant: bool = False) -> Path:
    """Скачать GLB-модель выбранного аватара с Grab3D (атомарно, с fallback).

    variant: "full"/"glb" (полная), "light" (1K-текстуры), "rigged" (со скелетом)
    или "auto" (rigged -> light -> full).
    """
    from noah.dlman import download
    remote_slug = _resolve_grab3d_slug(slug)
    if not remote_slug:
        raise ValueError(f"модель «{slug}» не из библиотеки Grab3D")
    v = str(variant or "glb").strip().lower()
    if only_variant:
        cand_key = "full" if v == "glb" else v
        order = [cand_key] if cand_key in ("full", "light", "rigged") else ["rigged"]
    elif v in ("glb", "full"):
        order = ["full", "light", "rigged"]
    elif v == "light":
        order = ["light", "full", "rigged"]
    elif v in ("rigged", "auto"):
        order = ["rigged", "light", "full"]
    else:
        order = ["full", "light", "rigged"]

    urls = glb_urls(remote_slug)
    dst = model_file(slug, "glb")
    model_name = str((MODELS.get(slug) or GRAB3D_MODELS.get(remote_slug) or {}).get("name", slug))
    dl_kw = {"force": True} if force else {}
    last_err: Exception | None = None
    for cand in order:
        url = urls.get(cand)
        if not url:
            continue
        try:
            return download(
                f"avatar.{slug}.{cand}", url, dst, min_size=10_000,
                progress=progress, on_done=on_done,
                note_done=f"модель «{model_name}» уже скачана",
                **dl_kw,
            )
        except Exception as e:
            last_err = e
            continue
    if last_err is not None:
        raise last_err
    raise RuntimeError(f"не найден адрес скачивания для «{slug}»")


def download_portrait(slug: str, progress=None, on_done=None) -> Path:
    """Скачать портрет модели (превью Grab3D, ~30 КБ) — мгновенный аватар.

    Работает без trimesh и Pillow: Qt показывает webp сам. Если превью
    недоступно — честная ошибка dlman, аватар остаётся прежним.
    """
    from noah.dlman import download
    remote_slug = _resolve_grab3d_slug(slug)
    if not remote_slug:
        raise ValueError(f"модель «{slug}» не из библиотеки Grab3D")
    dst = portrait_file(slug)
    dst.parent.mkdir(parents=True, exist_ok=True)
    model_name = str((MODELS.get(slug) or GRAB3D_MODELS.get(remote_slug) or {}).get("name", slug))
    return download(f"avatar.{slug}.portrait",
                    GRAB3D_PREVIEW.format(slug=remote_slug), dst, min_size=500,
                    progress=progress, on_done=on_done,
                    note_done=f"портрет «{model_name}» уже скачан")

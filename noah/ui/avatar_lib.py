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

# Встроенный 2D fallback (портрет/сфера), если файл модели удалён.
BUILTIN = "android_qpainter"


# Категории для галереи персонажей (ui_group)
GALLERY_CATEGORIES = (
    ("all", "Все"),
    ("builtin", "Встроенные 3D"),
    ("vrm", "Аниме VRM"),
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
    "android": "builtin",
    "grab3d-android": "scifi",
    "quaternius-robot": "scifi",
    "orion-cc0": "scifi",
    "vroid-b": "vrm",
    "vroid-vita": "vrm",
    "vroid-vivi": "vrm",
    "vroid-victoria": "vrm",
    "vroid-shino": "vrm",
    "vroid-fumiriya": "vrm",
    "quaternius-dino": "fantasy",
    "quaternius-bunny": "casual",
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


BUILTIN_MODEL_SPECS: dict[str, dict] = {
    "android": {
        "filename": "robot-expressive.glb",
        "preview": "android.png",
        "name": "Ной (RobotExpressive · CC0)",
        "source": "Three.js / Quaternius + Don McCurdy",
        "source_url": "https://github.com/mrdoob/three.js/tree/dev/examples/models/gltf/RobotExpressive",
        "license": "CC0 1.0 (Public Domain)",
        "ui_badge": "Встроенный 3D · CC0",
        "desc": "Дружелюбный 3D-робот из открытой библиотеки Three.js / Quaternius (CC0 1.0): 14 скелетных анимаций (ходьба, приветствие, танец, кивок) и живая мимика.",
    },
    "aria-3d": {
        "filename": "aria-vrm1.vrm",
        "preview": "aria-3d.png",
        "name": "Ария (Pixiv VRM 1.0)",
        "source": "pixiv Inc. (@pixiv/three-vrm)",
        "source_url": "https://github.com/pixiv/three-vrm",
        "license": "VRM Public License 1.0",
        "ui_badge": "Встроенный VRM 1.0",
        "desc": "Открытая 3D аниме-персонаж от pixiv Inc. (VRM 1.0, 54 кости, MToon): физика волос, отслеживание взгляда, моргание и липсинк.",
    },
    "seed-san": {
        "filename": "seed-san.vrm",
        "preview": "seed-san.png",
        "name": "Сид (Seed-san · VRM 1.0)",
        "source": "VirtualCast Inc. (VRM Consortium)",
        "source_url": "https://vrm.dev",
        "license": "VRM Public License 1.0",
        "ui_badge": "Встроенный VRM 1.0",
        "desc": "Официальный открытый VRM 1.0 персонаж Seed-san (51 кость, 18 выражений, кибер-манипулятор, SpringBones).",
    },
    "cat-cc0": {
        "filename": "avatar-cat.glb",
        "preview": "cat-cc0.png",
        "name": "Кот (Quaternius · CC0)",
        "source": "Quaternius / Poly.pizza",
        "source_url": "https://poly.pizza",
        "license": "CC0 1.0 (Public Domain)",
        "ui_badge": "Встроенный 3D · CC0",
        "desc": "Компактный чиби-кот из открытого набора Quaternius (CC0 1.0) с 9 встроенными анимациями (покой, прогулка, танец, прыжок).",
    },
    "dragon-cc0": {
        "filename": "avatar-dragon.glb",
        "preview": "dragon-cc0.png",
        "name": "Дракон (Quaternius · CC0)",
        "source": "Quaternius / Poly.pizza",
        "source_url": "https://quaternius.com",
        "license": "CC0 1.0 (Public Domain)",
        "ui_badge": "Встроенный 3D · CC0",
        "desc": "Крылатый чиби-дракон из открытого набора Quaternius (CC0 1.0) с анимацией парения, быстрого полёта и реакции.",
    },
}

MODEL_3D_SOURCES: list[dict[str, str]] = [
    {"title": "Grab3D (каталог 39 CC0 3D-аватаров GLB/FBX)", "url": "https://grab3d.com", "where": "Онлайн-каталог персонажей"},
    {"title": "VRoid Sample VRM Collection (madjin/vrm-samples)", "url": "https://github.com/madjin/vrm-samples", "where": "Опциональные онлайн VRM-персонажи (скачиваются по выбору пользователя)"},
    {"title": "Quaternius GLB Assets (prior-mindset-assets)", "url": "https://github.com/khhvmc5g6f-eng/prior-mindset-assets", "where": "Онлайн GLB-аватары (Робот, Динозавр, Кролик)"},
    {"title": "Three.js RobotExpressive (mrdoob/three.js)", "url": "https://github.com/mrdoob/three.js", "where": "Web3D-рендерер и встроенный робот Ной"},
    {"title": "Pixiv three-vrm (pixiv/three-vrm)", "url": "https://github.com/pixiv/three-vrm", "where": "Загрузчик VRM, физика SpringBones и Ария"},
    {"title": "VRM Consortium (vrm.dev)", "url": "https://vrm.dev", "where": "Стандарт VRM 1.0 и персонаж Seed-san"},
    {"title": "VRoid Hub (hub.vroid.com)", "url": "https://hub.vroid.com", "where": "Каталог VRM-персонажей для импорта"},
    {"title": "Poly.pizza (poly.pizza)", "url": "https://poly.pizza", "where": "Открытые CC0 3D-модели (Кот, Дракон)"},
    {"title": "Quaternius (quaternius.com)", "url": "https://quaternius.com", "where": "Бесплатные анимированные CC0 3D-паки"},
    {"title": "Khronos glTF 2.0 Sample Assets", "url": "https://github.com/KhronosGroup/glTF-Sample-Assets", "where": "Спецификация и эталоны GLB/glTF"},
]


def get_3d_source_links() -> list[dict[str, str]]:
    """Вернуть проверенный перечень источников 3D-моделей, используемых в проекте."""
    return [dict(x) for x in MODEL_3D_SOURCES]

ONLINE_OPENSOURCE_MODELS: dict[str, dict] = {
    "anime-girl": {
        "name": "Мира (VRoid Sample A)",
        "ext": "vrm",
        "url": "https://github.com/madjin/vrm-samples/raw/master/vroid/stable/AvatarSample_A.vrm",
        "source": "pixiv VRoid Studio (AvatarSample_A)",
        "license": "VRoid Sample License (Free, Non-CC0)",
        "ui_group": "vrm",
        "ui_badge": "VRoid VRM · Скачать",
        "desc": (
            "Девушка в стиле мягкого аниме от pixiv VRoid Studio (54 кости, "
            "15 лицевых выражений, липсинк A/I/U/E/O, SpringBones). "
            "Опциональная модель — скачивается Ноем по выбору пользователя "
            "по лицензии VRoid Sample Model (см. LICENSES/VRoid-AvatarSample-Notice.txt)."
        ),
    },
    "anime-boy": {
        "name": "Кай (VRoid Sample C)",
        "ext": "vrm",
        "url": "https://github.com/madjin/vrm-samples/raw/master/vroid/stable/AvatarSample_C.vrm",
        "source": "pixiv VRoid Studio (AvatarSample_C)",
        "license": "VRoid Sample License (Free, Non-CC0)",
        "ui_group": "vrm",
        "ui_badge": "VRoid VRM · Скачать",
        "desc": (
            "Аниме-персонаж от pixiv VRoid Studio (54 кости, 14 лицевых "
            "выражений, естественная пластика, липсинк и взгляд за курсором). "
            "Опциональная модель — скачивается Ноем по выбору пользователя "
            "по лицензии VRoid Sample Model (см. LICENSES/VRoid-AvatarSample-Notice.txt)."
        ),
    },
    "vroid-b": {
        "name": "Нова (VRoid Sample B)",
        "ext": "vrm",
        "url": "https://github.com/madjin/vrm-samples/raw/master/vroid/stable/AvatarSample_B.vrm",
        "source": "pixiv VRoid Studio",
        "license": "VRoid Sample License (Free)",
        "ui_group": "vrm",
        "ui_badge": "Open VRM",
        "desc": "Неоновая аниме-девушка VRoid Sample B (54 кости, липсинк, мимика и SpringBones).",
    },
    "vroid-vita": {
        "name": "Вита (VRoid Vita)",
        "ext": "vrm",
        "url": "https://github.com/madjin/vrm-samples/raw/master/vroid/beta/Vita.vrm",
        "source": "pixiv VRoid Studio",
        "license": "VRoid Sample License (Free)",
        "ui_group": "vrm",
        "ui_badge": "Open VRM",
        "desc": "Аниме-персонаж Vita из открытой коллекции VRoid Samples.",
    },
    "vroid-vivi": {
        "name": "Виви (VRoid Vivi)",
        "ext": "vrm",
        "url": "https://github.com/madjin/vrm-samples/raw/master/vroid/beta/Vivi.vrm",
        "source": "pixiv VRoid Studio",
        "license": "VRoid Sample License (Free)",
        "ui_group": "vrm",
        "ui_badge": "Open VRM",
        "desc": "Стильная аниме-модель Vivi из открытой коллекции VRoid Samples.",
    },
    "vroid-victoria": {
        "name": "Виктория (VRoid Victoria)",
        "ext": "vrm",
        "url": "https://github.com/madjin/vrm-samples/raw/master/vroid/beta/Victoria_Rubin.vrm",
        "source": "pixiv VRoid Studio",
        "license": "VRoid Sample License (Free)",
        "ui_group": "vrm",
        "ui_badge": "Open VRM",
        "desc": "Персонаж Victoria Rubin из открытой коллекции VRoid Samples.",
    },
    "vroid-shino": {
        "name": "Шино (VRoid Shino)",
        "ext": "vrm",
        "url": "https://github.com/madjin/vrm-samples/raw/master/vroid/beta/Sendagaya_Shino.vrm",
        "source": "pixiv VRoid Studio",
        "license": "VRoid Sample License (Free)",
        "ui_group": "vrm",
        "ui_badge": "Open VRM",
        "desc": "Модель Sendagaya Shino из открытой коллекции VRoid Samples.",
    },
    "vroid-fumiriya": {
        "name": "Фумирия (VRoid Fumiriya)",
        "ext": "vrm",
        "url": "https://github.com/madjin/vrm-samples/raw/master/vroid/beta/Sakurada_Fumiriya.vrm",
        "source": "pixiv VRoid Studio",
        "license": "VRoid Sample License (Free)",
        "ui_group": "vrm",
        "ui_badge": "Open VRM",
        "desc": "Аниме-персонаж Sakurada Fumiriya из открытой коллекции VRoid Samples.",
    },
    "quaternius-robot": {
        "name": "Ретро-робот (Quaternius CC0)",
        "ext": "glb",
        "url": "https://github.com/khhvmc5g6f-eng/prior-mindset-assets/raw/main/avatar-robot.glb",
        "source": "Quaternius / Poly.pizza",
        "license": "CC0 1.0 (Public Domain)",
        "ui_group": "scifi",
        "ui_badge": "CC0 GLB",
        "desc": "Открытый 3D-робот Quaternius (CC0 1.0) из коллекции Poly.pizza.",
    },
    "quaternius-dino": {
        "name": "Динозавр (Quaternius CC0)",
        "ext": "glb",
        "url": "https://github.com/khhvmc5g6f-eng/prior-mindset-assets/raw/main/avatar-dino.glb",
        "source": "Quaternius / Poly.pizza",
        "license": "CC0 1.0 (Public Domain)",
        "ui_group": "fantasy",
        "ui_badge": "CC0 GLB",
        "desc": "Дружелюбный чиби-динозавр со скелетными анимациями (CC0 1.0).",
    },
    "quaternius-bunny": {
        "name": "Кролик (Quaternius CC0)",
        "ext": "glb",
        "url": "https://github.com/khhvmc5g6f-eng/prior-mindset-assets/raw/main/avatar-bunny.glb",
        "source": "Quaternius / Poly.pizza",
        "license": "CC0 1.0 (Public Domain)",
        "ui_group": "casual",
        "ui_badge": "CC0 GLB",
        "desc": "Компактный анимированный чиби-кролик Quaternius (CC0 1.0).",
    },
}

MODELS: dict[str, dict] = {}
for _bk, _bv in BUILTIN_MODEL_SPECS.items():
    MODELS[_bk] = {
        "name": _bv["name"],
        "style": _bk,
        "builtin": True,
        "builtin_file": _bv["filename"],
        "builtin_preview": _bv["preview"],
        "web3d_supported": True,
        "source": _bv["source"],
        "source_url": _bv.get("source_url", ""),
        "license": _bv["license"],
        "ui_group": "builtin",
        "ui_badge": _bv["ui_badge"],
        "desc": _bv["desc"],
    }
for _ok, _ov in ONLINE_OPENSOURCE_MODELS.items():
    MODELS[_ok] = {
        "name": _ov["name"],
        "style": _ok,
        "builtin": False,
        "opensource_url": _ov["url"],
        "source_url": _ov["url"],
        "opensource_ext": _ov["ext"],
        "web3d_supported": True,
        "source": _ov["source"],
        "license": _ov["license"],
        "ui_group": _ov["ui_group"],
        "ui_badge": _ov["ui_badge"],
        "desc": _ov["desc"],
    }
for _slug in GRAB3D_MODELS:
    if _slug not in MODELS:
        MODELS[_slug] = _model_entry(_slug)
    else:
        _alias = f"grab3d-{_slug}"
        if _alias not in MODELS:
            MODELS[_alias] = _model_entry(_slug, style_id=_alias)


def is_builtin(style: str) -> bool:
    """Встроенный open-source 3D-аватар, работающий локально без скачивания."""
    return str(style or "").strip() in BUILTIN_MODEL_SPECS


def builtin_model_path(style: str) -> Path | None:
    """Путь к встроенной open-source .glb/.vrm модели в noah/ui/web3d/models/."""
    spec = BUILTIN_MODEL_SPECS.get(str(style or "").strip())
    if not spec:
        return None
    p = web3d_dir() / "models" / spec["filename"]
    return p if p.is_file() and p.stat().st_size > 1000 else None


def builtin_preview_path(style: str) -> Path | None:
    """Путь к локальной PNG-превьюшке встроенного open-source аватара."""
    spec = BUILTIN_MODEL_SPECS.get(str(style or "").strip())
    if not spec:
        return None
    p = web3d_dir() / "models" / "previews" / spec["preview"]
    return p if p.is_file() and p.stat().st_size > 200 else None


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
    """Путь к готовому портрету (превью встроенной/каталожной модели) или None."""
    bp = builtin_preview_path(style)
    if bp is not None:
        return bp
    for name in ("portrait.webp", "portrait.png", "portrait.jpg"):
        p = AVATARS_DIR / style / name
        if p.exists() and p.stat().st_size > 500:
            return p
    return None


def is_valid_3d_geometry_file(path: Path | str | None) -> bool:
    """Проверить, что локальный .vrm/.glb/.gltf/.obj содержит валидную 3D-структуру."""
    if path is None:
        return False
    p = Path(path)
    try:
        if not p.is_file() or p.stat().st_size < 120:
            return False
        ext = p.suffix.lower()
        if ext in (".glb", ".vrm"):
            with p.open("rb") as fh:
                hdr = fh.read(12)
            return len(hdr) >= 12 and hdr[:4] == b"glTF"
        if ext == ".gltf":
            txt = p.read_text(encoding="utf-8", errors="ignore")[:131072]
            data = json.loads(txt)
            return isinstance(data, dict) and ("asset" in data or "meshes" in data or "nodes" in data)
        if ext == ".obj":
            has_v = False
            has_f = False
            with p.open("r", encoding="utf-8", errors="ignore") as fh:
                for idx, line in enumerate(fh):
                    if idx > 8000 or (has_v and has_f):
                        break
                    s = line.lstrip()
                    if s.startswith("v "):
                        has_v = True
                    elif s.startswith("f "):
                        has_f = True
            return has_v and has_f
    except Exception:
        return False
    return False


_ARCH_HUMAN_BONES = frozenset({
    "hips", "pelvis", "spine", "chest", "upperchest", "neck", "head",
    "shoulder", "upperarm", "lowerarm", "forearm", "hand", "palm",
    "upperleg", "lowerleg", "thigh", "shin", "foot",
})


def inspect_model_metadata(path: Path | str | None, style_hint: str = "") -> dict:
    """Быстрая мета-классификация 3D-файла (архетип, лицо, кости) без WebGL."""
    import re
    import struct

    base = {
        "archetype": "object",
        "subtype": "prop_device",
        "archetype_label": "Предмет / Объект",
        "mouth_source": "pulse",
        "has_vrm": False,
        "bones_count": 0,
        "morph_count": 0,
        "clip_count": 0,
    }
    p = Path(path) if path is not None else None
    hint_low = f"{style_hint} {(p.stem if p else '')}".lower()
    ext = p.suffix.lower() if p else ""

    node_names: list[str] = [hint_low]
    morph_names: list[str] = []
    clip_names: list[str] = []
    vrm_exprs: list[str] = []
    has_vrm = False
    bones_count = 0

    if p is not None and p.is_file():
        try:
            gltf = None
            if ext in (".glb", ".vrm"):
                with p.open("rb") as fh:
                    hdr = fh.read(12)
                    if len(hdr) == 12 and hdr[:4] == b"glTF":
                        c_hdr = fh.read(8)
                        if len(c_hdr) == 8:
                            c_len, c_type = struct.unpack("<II", c_hdr)
                            if c_type == 0x4E4F534A and 0 < c_len <= 16 * 1024 * 1024:
                                gltf = json.loads(fh.read(c_len).decode("utf-8", errors="ignore"))
            elif ext == ".gltf":
                gltf = json.loads(p.read_text(encoding="utf-8", errors="ignore"))
            elif ext == ".obj":
                verts: list[tuple[float, float, float]] = []
                obj_names: list[str] = [p.stem]
                with p.open("r", encoding="utf-8", errors="ignore") as fh:
                    for idx, raw in enumerate(fh):
                        if idx > 40_000:
                            break
                        s = raw.strip()
                        if s.startswith(("o ", "g ")):
                            obj_names.append(s[2:].strip())
                        elif s.startswith("v "):
                            parts = s.split()
                            if len(parts) >= 4:
                                try:
                                    verts.append((float(parts[1]), float(parts[2]), float(parts[3])))
                                except ValueError:
                                    pass
                node_names.extend(obj_names)
                if len(verts) >= 16:
                    xs = [v[0] for v in verts]
                    ys = [v[1] for v in verts]
                    zs = [v[2] for v in verts]
                    cx = (min(xs) + max(xs)) * 0.5
                    cy = (min(ys) + max(ys)) * 0.5
                    cz = (min(zs) + max(zs)) * 0.5
                    sx = max(1e-4, max(xs) - min(xs))
                    sy = max(1e-4, max(ys) - min(ys))
                    sz = max(1e-4, max(zs) - min(zs))
                    cubic_ratio = max(sx, sy, sz) / max(1e-4, min(sx, sy, sz))
                    radii = [((v[0] - cx) ** 2 + (v[1] - cy) ** 2 + (v[2] - cz) ** 2) ** 0.5 for v in verts]
                    mean_r = sum(radii) / len(radii)
                    cv = ((sum((r - mean_r) ** 2 for r in radii) / len(radii)) ** 0.5 / mean_r) if mean_r > 1e-4 else 1.0
                    if cubic_ratio <= 1.28 and cv <= 0.145:
                        base.update({
                            "archetype": "sphere",
                            "subtype": "energy_orb",
                            "archetype_label": "Шар / Сфера",
                        })
                        return base

            if isinstance(gltf, dict):
                exts = gltf.get("extensions") or {}
                has_vrm = bool(ext == ".vrm" or "VRM" in exts or "VRMC_vrm" in exts)
                nodes = gltf.get("nodes") or []
                skins = gltf.get("skins") or []
                joint_ids: set[int] = set()
                for sk in skins:
                    for j in sk.get("joints") or []:
                        if isinstance(j, int):
                            joint_ids.add(j)
                bones_count = len(joint_ids)
                for n in nodes:
                    if isinstance(n, dict) and n.get("name"):
                        node_names.append(str(n["name"]))
                for mesh in gltf.get("meshes") or []:
                    if isinstance(mesh, dict):
                        if mesh.get("name"):
                            node_names.append(str(mesh["name"]))
                        t_names = (mesh.get("extras") or {}).get("targetNames") or []
                        for tn in t_names:
                            morph_names.append(str(tn))
                        for prim in mesh.get("primitives") or []:
                            pt = (prim.get("extras") or {}).get("targetNames") or []
                            for tn in pt:
                                morph_names.append(str(tn))
                for anim in gltf.get("animations") or []:
                    if isinstance(anim, dict) and anim.get("name"):
                        clip_names.append(str(anim["name"]))
                if has_vrm:
                    v0 = exts.get("VRM") or {}
                    for bg in (v0.get("blendShapeMaster") or {}).get("blendShapeGroups") or []:
                        if bg.get("presetName") or bg.get("name"):
                            vrm_exprs.append(str(bg.get("presetName") or bg.get("name")).lower())
                    v1 = exts.get("VRMC_vrm") or {}
                    preset = (v1.get("expressions") or {}).get("preset") or {}
                    vrm_exprs.extend(str(k).lower() for k in preset.keys())
        except Exception:
            pass

    joined = " ".join(node_names + clip_names).lower()
    tokens = set(re.findall(r"[a-zа-яё0-9]+", re.sub(r"([a-z])([A-Z])", r"\1 \2", " ".join(node_names + clip_names)).lower()))

    human_role_hits = sum(1 for kw in _ARCH_HUMAN_BONES if kw in joined)
    has_wings = bool(re.search(r"wing|крыл|feather|pinion", joined))
    has_tail = bool(re.search(r"(?<![a-z])(tail|хвост)", joined)) and not bool(re.search(r"hair_?tail|ponytail|pigtail|twintail", joined))
    is_dragon = bool(tokens & {"dragon", "wyvern", "drake", "дракон"})
    is_fantasy = is_dragon or bool(tokens & {"griffin", "phoenix", "pegasus", "unicorn", "demon", "fairy", "monster", "golem", "slime", "ghost", "spirit", "фэнтези", "монстр", "слайм"})
    is_feline = bool(tokens & {"cat", "kitten", "kitty", "neko", "feline", "tiger", "lion", "кот", "кошка"})
    is_canine = bool(tokens & {"dog", "puppy", "wolf", "fox", "hound", "собака", "волк", "лиса"})
    is_bird = bool(tokens & {"bird", "owl", "eagle", "crow", "raven", "parrot", "duck", "птица", "сова"})
    is_aqua = bool(tokens & {"fish", "shark", "whale", "dolphin", "рыба", "акула"})
    is_sphere = bool(tokens & {"sphere", "orb", "ball", "globe", "planet", "eyeball", "шар", "сфера"})
    is_robot = bool(tokens & {"robot", "android", "cyborg", "mech", "mecha", "робот", "андроид"})
    is_human = bool(tokens & {"human", "man", "woman", "girl", "boy", "person", "character", "samurai", "knight", "ninja", "avatar", "anime", "vroid", "человек"})
    is_prop = bool(tokens & {"chair", "table", "cup", "mug", "sword", "weapon", "book", "crystal", "gem", "box", "cube", "lamp", "vehicle", "car", "ship", "drone", "кристалл", "предмет"})

    if has_vrm:
        arch, sub, lbl = "humanoid", "human_vrm", ("Гуманоид (VRM с крыльями)" if has_wings else "Гуманоид (VRM)")
    elif human_role_hits >= 5 and not (is_dragon or (has_wings and is_fantasy)):
        arch = "humanoid"
        sub = "robot_humanoid" if is_robot else "human_rigged"
        lbl = "Гуманоид-робот" if is_robot else "Гуманоид (со скелетом)"
    elif is_sphere and bones_count <= 2 and not is_human and not is_prop:
        arch, sub, lbl = "sphere", "energy_orb", "Шар / Сфера"
    elif is_dragon or (is_fantasy and not is_human) or (has_wings and not is_bird and human_role_hits < 5):
        arch = "fantasy"
        sub = "dragon" if is_dragon else ("winged_creature" if has_wings else "fantasy_biped")
        lbl = "Фэнтези-существо (дракон)" if is_dragon else "Фэнтези-существо"
    elif is_feline or is_canine or is_bird or is_aqua or ((has_tail or bool(tokens & {"animal", "pet", "quadruped", "животное"})) and human_role_hits < 5 and not is_prop):
        arch = "animal"
        if is_feline:
            sub, lbl = "feline", "Животное (кошачье)"
        elif is_canine:
            sub, lbl = "canine", "Животное (псовое)"
        elif is_bird:
            sub, lbl = "bird", "Животное (птица)"
        elif is_aqua:
            sub, lbl = "aquatic", "Животное (водное)"
        else:
            sub, lbl = "quadruped", "Животное (питомец)"
    elif is_human and not is_prop:
        arch, sub, lbl = "humanoid", "human_static", "Гуманоид (авто-скелет)"
    else:
        arch, sub, lbl = "object", "prop_device", "Предмет / Объект"

    m_low = " ".join(morph_names).lower()
    has_mouth_morph = bool(re.search(r"mouth_?open|mouse_?open|jaw_?open|jawopen|viseme_aa|mth_a|fcl_mth_a|lip_a|\baa\b", m_low))
    has_jaw_bone = bool(re.search(r"jaw|mandible|lower_?beak|chin", joined))
    has_emo_morph = bool(re.search(r"smile|happy|surprised|angry|sad|joy", m_low))
    if has_vrm and (any(k in ("a", "aa", "ih", "ou", "ee", "oh") for k in vrm_exprs) or not vrm_exprs):
        mouth_src = "vrm-expr"
    elif has_mouth_morph:
        mouth_src = "morph"
    elif has_jaw_bone:
        mouth_src = "jaw-bone"
    elif has_emo_morph:
        mouth_src = "expressive-fallback"
    else:
        mouth_src = "pulse"

    return {
        "archetype": arch,
        "subtype": sub,
        "archetype_label": lbl,
        "mouth_source": mouth_src,
        "has_vrm": has_vrm,
        "bones_count": bones_count,
        "morph_count": len(morph_names),
        "clip_count": len(clip_names),
    }


def style_ready(style: str) -> bool:
    """Стиль можно показывать? (встроенный, спрайты, портрет, каталожная модель или свой 3D)."""
    if is_builtin(style):
        return True
    cp = custom_path(style)
    if cp is not None:
        ext = cp.suffix.lower()
        if ext == ".vrm":
            return True
        if ext in (".glb", ".gltf", ".obj") and is_valid_3d_geometry_file(cp):
            return True
    return sprites_ready(style) or portrait_ready(style) or model_ready(style)


def model_ready(style: str) -> bool:
    """Есть ли локальная 3D-модель (.vrm/.glb/.gltf/.obj/.fbx) для стиля."""
    if is_builtin(style):
        return builtin_model_path(style) is not None
    return model_path(style) is not None


def model_path(style: str) -> Path | None:
    """Путь к скачанной модели каталога или None."""
    if is_builtin(style):
        return None
    for fmt in ("vrm", "glb", "gltf", "obj", "fbx"):
        p = model_file(style, fmt)
        if p.exists() and p.stat().st_size > 10_000:
            return p
    return None


def resolve_3d_model_path(style: str) -> Path | None:
    """Путь к любой 3D-модели (.vrm/.glb/.gltf/.obj) — встроенной, каталожной или импортированной."""
    bm = builtin_model_path(style)
    if bm is not None:
        return bm
    mp = model_path(style)
    if mp is not None and mp.suffix.lower() in (".vrm", ".glb", ".gltf", ".obj"):
        return mp
    cp = custom_path(style)
    if cp is not None and cp.suffix.lower() in (".vrm", ".glb", ".gltf", ".obj"):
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
        meta = inspect_model_metadata(cp, style_hint=ckey)
        out[ckey] = {
            "name": f"{ckey} (свой {fmt.upper()})",
            "style": ckey,
            "builtin": False,
            "custom": True,
            "ui_group": "custom",
            "ui_badge": f"Свой {fmt.upper()} · {meta['archetype_label']}",
            "archetype": meta["archetype"],
            "subtype": meta["subtype"],
            "archetype_label": meta["archetype_label"],
            "mouth_source": meta["mouth_source"],
            "web3d_supported": fmt.lower() in ("vrm", "glb", "gltf", "obj"),
            "source": "Пользовательский файл",
            "license": "Локальная модель",
            "desc": f"Импортированная 3D-модель ({fmt.upper()}): {meta['archetype_label']}.",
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
    """Список моделей (встроенные, Grab3D и пользовательские .vrm/.glb/.obj) для UI."""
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
    ".vrm", ".glb", ".gltf", ".obj", ".bin", ".webp", ".png", ".jpg", ".jpeg",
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
    ".obj": "text/plain; charset=utf-8",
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
        """Собрать локальный URL /models/... или /builtin-models/... для 3D-модели."""
        if not self._port:
            return ""
        p = Path(model_path_arg).resolve()
        try:
            rel = p.relative_to(self._models_root)
            parts = "/".join(quote(part) for part in rel.parts)
            return f"{self.base_url()}/models/{parts}"
        except ValueError:
            pass
        builtin_root = (self._static_root / "models").resolve()
        try:
            rel = p.relative_to(builtin_root)
            parts = "/".join(quote(part) for part in rel.parts)
            return f"{self.base_url()}/builtin-models/{parts}"
        except ValueError:
            return ""

    def _resolve_target(self, raw_path: str) -> Path | None:
        clean = unquote(urlparse(raw_path).path or "/")
        if "\x00" in clean:
            return None
        if clean.startswith("/builtin-models/"):
            rel_str = clean[len("/builtin-models/"):].lstrip("/")
            base = (self._static_root / "models").resolve()
            allowed_exts = _WEB3D_MODEL_EXTS
        elif clean.startswith("/models/"):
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

def _extract_vrm_thumbnail(vrm_path: Path, slug: str) -> Path | None:
    """Извлечь встроенную миниатюру из заголовка .vrm (VRM0/VRM1) в portrait.png."""
    try:
        import struct
        data = vrm_path.read_bytes()
        if len(data) < 20 or data[:4] != b"glTF":
            return None
        pos = 12
        gltf = None
        blob = b""
        while pos + 8 <= len(data):
            clen, ctype = struct.unpack_from("<II", data, pos)
            pos += 8
            if pos + clen > len(data):
                break
            chunk = data[pos:pos + clen]
            pos += clen
            if ctype == 0x4E4F534A:
                gltf = json.loads(chunk.decode("utf-8", errors="ignore"))
            elif ctype == 0x004E4942:
                blob = chunk
        if not isinstance(gltf, dict) or not blob:
            return None
        ext = gltf.get("extensions") or {}
        img_idx = None
        vrm0 = ext.get("VRM") or {}
        tex_idx = (vrm0.get("meta") or {}).get("texture")
        textures = gltf.get("textures") or []
        if isinstance(tex_idx, int) and 0 <= tex_idx < len(textures):
            img_idx = textures[tex_idx].get("source")
        if img_idx is None:
            vrm1 = ext.get("VRMC_vrm") or {}
            ti = (vrm1.get("meta") or {}).get("thumbnailImage")
            if isinstance(ti, int):
                img_idx = ti
        images = gltf.get("images") or []
        if not isinstance(img_idx, int) or not (0 <= img_idx < len(images)):
            return None
        bv_idx = images[img_idx].get("bufferView")
        bvs = gltf.get("bufferViews") or []
        if not isinstance(bv_idx, int) or not (0 <= bv_idx < len(bvs)):
            return None
        bv = bvs[bv_idx]
        off = int(bv.get("byteOffset", 0) or 0)
        ln = int(bv.get("byteLength", 0) or 0)
        if ln <= 500 or off + ln > len(blob):
            return None
        dst = AVATARS_DIR / slug / "portrait.png"
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(blob[off:off + ln])
        return dst if dst.stat().st_size > 500 else None
    except Exception:
        return None


def download_model(slug: str, variant: str = "glb", progress=None,
                   on_done=None, force: bool = False,
                   only_variant: bool = False) -> Path:
    """Скачать открытую 3D-модель (VRoid/Quaternius Open-Source или Grab3D CC0)."""
    from noah.dlman import download
    dl_kw = {"force": True} if force else {}

    os_spec = ONLINE_OPENSOURCE_MODELS.get(slug)
    if os_spec is not None:
        ext = str(os_spec.get("ext") or "vrm")
        dst = model_file(slug, ext)
        path = download(
            f"avatar.{slug}.{ext}", os_spec["url"], dst, min_size=10_000,
            progress=progress, on_done=on_done,
            note_done=f"модель «{os_spec['name']}» уже скачана",
            **dl_kw,
        )
        if ext == "vrm":
            _extract_vrm_thumbnail(path, slug)
        return path

    remote_slug = _resolve_grab3d_slug(slug)
    if not remote_slug:
        raise ValueError(f"модель «{slug}» не найдена в открытом каталоге")
    v = str(variant or "glb").strip().lower()
    if only_variant:
        cand_key = "full" if v == "glb" else v
        order = [cand_key] if cand_key in ("full", "light", "rigged") else ["rigged"]
    elif v in ("glb", "full"):
        order = ["full", "light", "rigged"]
    elif v in ("light",):
        order = ["light", "full", "rigged"]
    elif v in ("rigged", "auto"):
        order = ["rigged", "light", "full"]
    else:
        order = ["full", "light", "rigged"]

    urls = glb_urls(remote_slug)
    dst = model_file(slug, "glb")
    model_name = str((MODELS.get(slug) or GRAB3D_MODELS.get(remote_slug) or {}).get("name", slug))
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
    """Получить портрет модели (встроенный preview, VRM thumbnail или превью Grab3D)."""
    bp = builtin_preview_path(slug)
    if bp is not None:
        return bp
    if slug in ONLINE_OPENSOURCE_MODELS:
        mp = model_path(slug)
        if mp is not None and mp.suffix.lower() == ".vrm":
            extracted = _extract_vrm_thumbnail(mp, slug)
            if extracted is not None:
                return extracted
        pp = portrait_path(slug)
        if pp is not None:
            return pp
        raise ValueError(f"у open-source модели «{slug}» портрет извлекается при загрузке 3D-файла")
    from noah.dlman import download
    remote_slug = _resolve_grab3d_slug(slug)
    if not remote_slug:
        raise ValueError(f"модель «{slug}» не найдена в открытом каталоге")
    dst = portrait_file(slug)
    dst.parent.mkdir(parents=True, exist_ok=True)
    model_name = str((MODELS.get(slug) or GRAB3D_MODELS.get(remote_slug) or {}).get("name", slug))
    return download(f"avatar.{slug}.portrait",
                    GRAB3D_PREVIEW.format(slug=remote_slug), dst, min_size=500,
                    progress=progress, on_done=on_done,
                    note_done=f"портрет «{model_name}» уже скачан")

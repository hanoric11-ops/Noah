"""Перенесено verbatim из noah.ui.avatar_lib (разрыв импортного цикла)."""
from __future__ import annotations

from pathlib import Path

from noah import DATA_DIR

AVATARS_DIR = Path(DATA_DIR) / "avatars"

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
        "source_url": "https://github.com/vrm-c/vrm-specification/tree/94e82dd346fa6cf0337c4421728640e5252dd38e/samples/Seed-san",
        "license": "VRM Public License 1.0",
        "ui_badge": "Встроенный VRM 1.0",
        "desc": "Официальный открытый VRM 1.0 персонаж Seed-san (51 кость, 18 выражений, кибер-манипулятор, SpringBones).",
    },
    "cat-cc0": {
        "filename": "avatar-cat.glb",
        "preview": "cat-cc0.png",
        "name": "Кот (Quaternius · CC0)",
        "source": "Quaternius / Poly.pizza",
        "source_url": "https://github.com/khhvmc5g6f-eng/prior-mindset-assets/blob/70ba06ae239e559929f4d8f82438de6c69dc55c5/avatar-cat.glb",
        "license": "CC0 1.0 (Public Domain)",
        "ui_badge": "Встроенный 3D · CC0",
        "desc": "Компактный чиби-кот из открытого набора Quaternius (CC0 1.0) с 9 встроенными анимациями (покой, прогулка, танец, прыжок).",
    },
    "dragon-cc0": {
        "filename": "avatar-dragon.glb",
        "preview": "dragon-cc0.png",
        "name": "Дракон (Quaternius · CC0)",
        "source": "Quaternius / Poly.pizza",
        "source_url": "https://github.com/khhvmc5g6f-eng/prior-mindset-assets/blob/70ba06ae239e559929f4d8f82438de6c69dc55c5/avatar-dragon.glb",
        "license": "CC0 1.0 (Public Domain)",
        "ui_badge": "Встроенный 3D · CC0",
        "desc": "Крылатый чиби-дракон из открытого набора Quaternius (CC0 1.0) с анимацией парения, быстрого полёта и реакции.",
    },
}

def is_builtin(style: str) -> bool:
    """Встроенный open-source 3D-аватар, работающий локально без скачивания."""
    return str(style or "").strip() in BUILTIN_MODEL_SPECS

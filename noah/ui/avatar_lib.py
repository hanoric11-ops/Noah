"""Библиотека аватаров Нои (v0.32.0).

Самурай (Grab3D.com) — не один аватар, а библиотека 3D-моделей,
разрешённых под CC0 1.0. Здесь управляется набор моделей-аватаров:
manifest, пути, загрузка и выбор.

Модель «Samurai» тяжёлая (~800 тыс. треугольников), поэтому отрисовка
идёт через офлайн-рендер поз/состояний в PNG-спрайты
(см. render_sprites.py); в аватаре появляется третий стиль «Самурай».
Живой 3D-рендер — опционально позже.

Если спрайты или модель отсутствуют — аватар честно падает на
обычный android-стиль и пишет причину в журнал (не молчит).
"""
from __future__ import annotations

import json
from pathlib import Path

from noah import DATA_DIR

AVATARS_DIR = Path(DATA_DIR) / "avatars"
MANIFEST_FILE = AVATARS_DIR / "manifest.json"

# ─────────────────────────────────────────────────────────────────────────────
# Манифест моделей
# ─────────────────────────────────────────────────────────────────────────────

MODELS: dict[str, dict] = {
    "android": {
        "name": "Андроид-аватар (встроенный)",
        "style": "android",
        "builtin": True,
        "desc": "RK900-подобный андроид, нарисованный QPainter — без тяжёлых файлов.",
    },
    "samurai": {
        "name": "Самурай (Grab3D)",
        "style": "samurai",
        "builtin": False,
        "source": "Grab3D.com",
        "license": "CC0 1.0 (public domain)",
        "formats": ["glb", "fbx", "blend", "usdz"],
        "desc": "3D-модель самурая из библиотеки Grab3D. Требует скачивания "
                "модели и генерации спрайтов (render_sprites.py).",
        "url": "https://grab3d.com",
    },
}


def models_dir() -> Path:
    """Папка моделей аватаров (создаётся при первом потреблении)."""
    AVATARS_DIR.mkdir(parents=True, exist_ok=True)
    return AVATARS_DIR


def sprite_dir(style: str) -> Path:
    """Папка спрайтов для стиля (PNG-показы для каждого состояния)."""
    d = AVATARS_DIR / style
    d.mkdir(parents=True, exist_ok=True)
    return d


def model_file(style: str, fmt: str = "glb") -> Path:
    """Путь к скачанной модели (без проверки наличия)."""
    return AVATARS_DIR / f"{style}.{fmt}"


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
    """Записать манифест (активный стиль + история)."""
    try:
        AVATARS_DIR.mkdir(parents=True, exist_ok=True)
        MANIFEST_FILE.write_text(
            json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception:
        pass


def active_style() -> str:
    """Текущий активный стиль аватару (с проверкой наличия спрайтов)."""
    style = str(load_manifest().get("active", "android"))
    if style != "android" and not sprites_ready(style):
        # Модель/спрайты нет — честно возвращаем android
        return "android"
    return style


def set_active(style: str) -> bool:
    """Выбрать активный стиль. Возвращает True, если стиль готов."""
    if style not in MODELS:
        return False
    if style != "android" and not sprites_ready(style):
        return False
    data = load_manifest()
    data["active"] = style
    data.setdefault("history", []).append(style)
    data["history"] = data["history"][-5:]
    save_manifest(data)
    return True


# ─────────────────────────────────────────────────────────────────────────────
# Проверка готовности
# ─────────────────────────────────────────────────────────────────────────────

def sprites_ready(style: str) -> bool:
    """Есть ли спрайты для стиля (PNG для каждого состояния)."""
    if style == "android":
        return True
    d = sprite_dir(style)
    needed = ["idle", "thinking", "acting", "waiting_confirm", "error"]
    for state in needed:
        p = d / f"{state}.png"
        if not p.exists() or p.stat().st_size < 100:
            return False
    return True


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
            "model_ready": model_ready(key),
            "model_path": str(model_path(key)) if model_path(key) else "",
            "sprite_dir": str(sprite_dir(key)),
        }
    out["active"] = active_style()
    return out


def list_models() -> list[dict]:
    """Список моделей с готовностью для UI."""
    return [status()[key] for key in MODELS]


# ─────────────────────────────────────────────────────────────────────────────
# Скачивание модели Самурай через dlman
# ─────────────────────────────────────────────────────────────────────────────

def download_samurai(url: str, progress=None, on_done=None) -> Path:
    """Скачать GLB-модель Самурай через dlman (атомарно, с журналом).

    url — прямой адрес GLB (Grab3D служба выдаёт файл по прямой ссылке;
    без логина, CC0). Если ссылка недоступна — честная ошибка из dlman.

    Возвращает путь к скачанному GLB.
    """
    from noah.dlman import download
    dst = model_file("samurai", "glb")
    return download("samurai_glb", url, dst, min_size=10_000,
                    progress=progress, on_done=on_done,
                    note_done="модель Самурай уже скачана")

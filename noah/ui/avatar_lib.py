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
    """Выбрать активный стиль. Возвращает True, если стиль готов.

    v0.36.3: стиль может быть из библиотеки (MODELS) ИЛИ пользовательской
    моделью (custom — см. register_custom). Для 3D-стилей требуются
    спрайты (sprites_ready).
    """
    if style not in MODELS and style not in list_custom():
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

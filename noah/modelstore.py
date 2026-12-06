"""Хранилище локальных моделей Ноя (автоподбор под железо и встроенный llama.cpp).

После установки Ной работает автономно:
  • при первом запуске сверяется с железом пользователя и
    РЕКОМЕНДУЕТ локальную модель, лучше подходящую для его ПК;
  • пользователь выбирает модель — начинается автоматическая загрузка
    модели в корень программы;
  • Ной работает с этой моделью БЕЗ Ollama и без сторонних программ —
    сервер llama.cpp запускается сам (noah/llama_server.py) внутри программы;
  • в настройках можно отказаться от облачных и использовать только
    локальные модели (route_mode = local_only), или наоборот
    (cloud_first) — см. brains.route_mode в config.json.

Модель — GGUF-файл, скачиваемый через noah/dlman.py (заяк: прогресс в
панеле, журнал downloads.json, атомарная докачка, «скачал один раз —
помнил всегда»). Модели живут в общей папке данных programs
(data_root()/models) — рядом с программой, независимо от exe/ bat-запуска.

Каталог CATALOG — подборка распространённых GGUF-моделей в трёх
профилях (everyday / balanced / strong). Скачивание — с HuggingFace,
проверка размера по заявленному min_size.
"""
from __future__ import annotations

import logging
import os
import shutil
import sys
import threading
from dataclasses import dataclass
from pathlib import Path

from noah import hwprobe
from noah.paths import app_data_dir

log = logging.getLogger("noah.modelstore")

# Профиль модели — для рекомендации по железу:
#   everyday — лёгкая, подойдёт на 8 ГБ ОЗУ, CPU-only;
#   balanced — средний баланс (16 ГБ ОЗУ, лёгкая видеокарта);
#   strong   — серьёзная модель (32 ГБ ОЗУ, VRAM 8+ ГБ).


@dataclass(frozen=True)
class ModelSpec:
    id: str
    name: str                       # человекочитаемое имя
    description: str
    size_gb: float                  # примерный размер GGUF (включая mmproj если есть)
    min_ram_gb: float
    disk_gb: float
    profile: str                    # everyday | balanced | strong
    filename: str
    url: str                        # HuggingFace GGUF
    min_vram_gb: float = 0.0        # 0 — подойдёт с выгрузкой на CPU/ОЗУ
    context: int = 4096             # контекст по умолчанию
    runtime_flavor: str = "stock"   # stock | prismml (нужен ли форк PrismML-Eng/llama.cpp)
    role_hint: str = "main"         # main | selfdev | all | vision
    recommended_temp: float | None = None
    recommended_top_p: float | None = None
    recommended_top_k: int | None = None
    mmproj_filename: str = ""
    mmproj_url: str = ""
    mmproj_size_gb: float = 0.0
    fallback_urls: tuple[str, ...] = ()


CATALOG: tuple[ModelSpec, ...] = (
    ModelSpec(
        id="qwen3-4b",
        name="Qwen3 4B (лёгкая)",
        description="Лёгкая чат-модель с инструментами — рутина, когнитивные "
                    "действия, быстрые ответы. Подойдёт на 8 ГБ ОЗУ.",
        size_gb=2.6, min_ram_gb=8.0, min_vram_gb=0.0, disk_gb=6.0,
        profile="everyday",
        filename="Qwen3-4B-Q4_K_M.gguf",
        url="https://huggingface.co/Qwen/Qwen3-4B-GGUF/resolve/main/"
            "Qwen3-4B-Q4_K_M.gguf",
        fallback_urls=(
            "https://huggingface.co/bartowski/Qwen_Qwen3-4B-GGUF/resolve/main/"
            "Qwen_Qwen3-4B-Q4_K_M.gguf",
            "https://hf-mirror.com/Qwen/Qwen3-4B-GGUF/resolve/main/"
            "Qwen3-4B-Q4_K_M.gguf",
        ),
        context=4096,
        runtime_flavor="stock",
        role_hint="main",
    ),
    ModelSpec(
        id="qwen25-7b",
        name="Qwen2.5 7B (баланс)",
        description="Баланс качества и скорости — разговор, действия, "
                    "навыки, длинный текст. Подойдёт на 16 ГБ ОЗУ.",
        size_gb=4.7, min_ram_gb=16.0, min_vram_gb=4.0, disk_gb=10.0,
        profile="balanced",
        filename="Qwen2.5-7B-Instruct-Q4_K_M.gguf",
        url="https://huggingface.co/bartowski/Qwen2.5-7B-Instruct-GGUF/resolve/main/"
            "Qwen2.5-7B-Instruct-Q4_K_M.gguf",
        fallback_urls=(
            "https://huggingface.co/unsloth/Qwen2.5-7B-Instruct-GGUF/resolve/main/"
            "Qwen2.5-7B-Instruct-Q4_K_M.gguf",
            "https://huggingface.co/mradermacher/Qwen2.5-7B-Instruct-GGUF/resolve/main/"
            "Qwen2.5-7B-Instruct.Q4_K_M.gguf",
            "https://hf-mirror.com/bartowski/Qwen2.5-7B-Instruct-GGUF/resolve/main/"
            "Qwen2.5-7B-Instruct-Q4_K_M.gguf",
        ),
        context=8192,
        runtime_flavor="stock",
        role_hint="main",
    ),
    ModelSpec(
        id="qwen25-14b",
        name="Qwen2.5 14B (сильная)",
        description="Сильная модель для сложных задач: длинный текст, код, "
                    "анализ. Подойдёт на 32 ГБ ОЗУ.",
        size_gb=9.0, min_ram_gb=32.0, min_vram_gb=8.0, disk_gb=16.0,
        profile="strong",
        filename="Qwen2.5-14B-Instruct-Q4_K_M.gguf",
        url="https://huggingface.co/bartowski/Qwen2.5-14B-Instruct-GGUF/resolve/main/"
            "Qwen2.5-14B-Instruct-Q4_K_M.gguf",
        fallback_urls=(
            "https://huggingface.co/unsloth/Qwen2.5-14B-Instruct-GGUF/resolve/main/"
            "Qwen2.5-14B-Instruct-Q4_K_M.gguf",
            "https://hf-mirror.com/bartowski/Qwen2.5-14B-Instruct-GGUF/resolve/main/"
            "Qwen2.5-14B-Instruct-Q4_K_M.gguf",
        ),
        context=8192,
        runtime_flavor="stock",
        role_hint="all",
    ),
    ModelSpec(
        id="qwen3-8b",
        name="Qwen3 8B (сбалансированная с размышлениями)",
        description="Сбалансированная модель с возможностью размышлений — "
                    "качественные ответы, длинный контекст.",
        size_gb=5.1, min_ram_gb=16.0, min_vram_gb=6.0, disk_gb=10.0,
        profile="balanced",
        filename="Qwen3-8B-Q4_K_M.gguf",
        url="https://huggingface.co/Qwen/Qwen3-8B-GGUF/resolve/main/"
            "Qwen3-8B-Q4_K_M.gguf",
        context=8192,
        runtime_flavor="stock",
        role_hint="main",
    ),
    ModelSpec(
        id="bonsai-2.5-27b-q2",
        name="Ternary Bonsai 2.5 27B (Q2_0 · PrismML / selfdev)",
        description="Тернарная 27B-модель на базе Qwen3.8-27B (75.6 SWE-bench, "
                    "лучший инструмент для selfdev и сложного кода). Формат Q2_0 "
                    "(~7.67 ГБ): работает на форке PrismML llama.cpp (и stock ≥ b11556) "
                    "с авто-выгрузкой слоёв в ОЗУ в пределах ≤ 8 ГБ VRAM.",
        size_gb=7.67, min_ram_gb=16.0, min_vram_gb=0.0, disk_gb=11.0,
        profile="strong",
        filename="Ternary-Bonsai-2.5-27B-Q2_0.gguf",
        url="https://huggingface.co/prism-ml/Ternary-Bonsai-2.5-27B-GGUF/resolve/main/"
            "Ternary-Bonsai-2.5-27B-Q2_0.gguf",
        context=8192,
        runtime_flavor="prismml",
        role_hint="selfdev",
        recommended_temp=1.0,
        recommended_top_p=0.95,
        recommended_top_k=20,
    ),
    ModelSpec(
        id="smolvlm-500m-vision",
        name="SmolVLM 500M Vision (лёгкая · глаза)",
        description="Сверхлёгкая мультимодальная модель зрения (550 МБ вместе с mmproj) — "
                    "распознаёт окна, текст и содержимое экрана даже на слабом ПК и без видеокарты.",
        size_gb=0.55, min_ram_gb=6.0, min_vram_gb=0.0, disk_gb=1.5,
        profile="everyday",
        filename="SmolVLM-500M-Instruct-Q8_0.gguf",
        url="https://huggingface.co/ggml-org/SmolVLM-500M-Instruct-GGUF/resolve/main/"
            "SmolVLM-500M-Instruct-Q8_0.gguf",
        mmproj_filename="mmproj-SmolVLM-500M-Instruct-Q8_0.gguf",
        mmproj_url="https://huggingface.co/ggml-org/SmolVLM-500M-Instruct-GGUF/resolve/main/"
                   "mmproj-SmolVLM-500M-Instruct-Q8_0.gguf",
        mmproj_size_gb=0.11,
        context=4096,
        runtime_flavor="stock",
        role_hint="vision",
    ),
    ModelSpec(
        id="qwen25-vl-3b-vision",
        name="Qwen2.5-VL 3B Vision (точная · глаза + OCR)",
        description="Сильная модель компьютерного зрения (2.8 ГБ вместе с mmproj) — "
                    "понимает русский интерфейс программ, текст, таблицы и контекст экрана.",
        size_gb=2.78, min_ram_gb=12.0, min_vram_gb=0.0, disk_gb=5.0,
        profile="balanced",
        filename="Qwen2.5-VL-3B-Instruct-Q4_K_M.gguf",
        url="https://huggingface.co/ggml-org/Qwen2.5-VL-3B-Instruct-GGUF/resolve/main/"
            "Qwen2.5-VL-3B-Instruct-Q4_K_M.gguf",
        mmproj_filename="mmproj-Qwen2.5-VL-3B-Instruct-Q8_0.gguf",
        mmproj_url="https://huggingface.co/ggml-org/Qwen2.5-VL-3B-Instruct-GGUF/resolve/main/"
                   "mmproj-Qwen2.5-VL-3B-Instruct-Q8_0.gguf",
        mmproj_size_gb=0.85,
        context=4096,
        runtime_flavor="stock",
        role_hint="vision",
    ),
)

_catalog_by_id: dict[str, ModelSpec] = {m.id: m for m in CATALOG}


def _is_isolated_data_env() -> bool:
    """True в тестах или при явном переопределении пути данных."""
    if os.environ.get("NOAH_DATA_DIR") or os.environ.get("PYTEST_CURRENT_TEST"):
        return True
    try:
        from noah import paths as _paths
        if getattr(_paths, "_config_override", None) is not None:
            return True
    except Exception:
        pass
    return False


def _dir_writable(path: Path) -> bool:
    try:
        path.mkdir(parents=True, exist_ok=True)
        probe = path / ".noah_write_test"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink(missing_ok=True)
        return True
    except Exception:
        return False


def discover_storage_candidates() -> list[dict]:
    """Собрать все доступные локальные диски/тома с оценкой свободного места."""
    app_models = app_data_dir() / "models"
    candidates: list[dict] = []
    seen_roots: set[str] = set()

    def _add_candidate(target_dir: Path, label: str, is_default: bool = False) -> None:
        try:
            anchor = str(target_dir.resolve().anchor or target_dir.resolve())
        except Exception:
            anchor = str(target_dir)
        # Для не-дефолтных томов дедуплицируем по точке монтирования/букве диска
        root_key = anchor.lower() if sys.platform == "win32" else str(target_dir)
        if not is_default and root_key in seen_roots:
            return
        try:
            probe_base = target_dir if target_dir.exists() else target_dir.parent
            while not probe_base.exists() and probe_base != probe_base.parent:
                probe_base = probe_base.parent
            du = shutil.disk_usage(probe_base)
            free_gb = round(du.free / (1 << 30), 2)
            total_gb = round(du.total / (1 << 30), 2)
        except Exception:
            return
        if not _dir_writable(target_dir):
            return
        seen_roots.add(root_key)
        candidates.append({
            "path": str(target_dir),
            "label": label,
            "mount": anchor,
            "free_gb": free_gb,
            "total_gb": total_gb,
            "is_default": is_default,
        })

    _add_candidate(app_models, f"Папка программы ({app_models})", is_default=True)
    if _is_isolated_data_env():
        return candidates

    if sys.platform == "win32":
        try:
            import ctypes
            drive_bits = ctypes.windll.kernel32.GetLogicalDrives()
            for idx in range(26):
                if not (drive_bits & (1 << idx)):
                    continue
                letter = chr(ord("A") + idx)
                root = f"{letter}:\\"
                if ctypes.windll.kernel32.GetDriveTypeW(root) != 3:  # DRIVE_FIXED
                    continue
                _add_candidate(Path(root) / "Noah" / "models", f"Диск {letter}:")
        except Exception:
            pass
    else:
        try:
            import psutil as _ps
            for part in _ps.disk_partitions(all=False):
                fstype = str(part.fstype or "").lower()
                mp = str(part.mountpoint or "")
                if not mp or fstype in ("squashfs", "tmpfs", "devtmpfs", "overlay"):
                    continue
                if any(mp.startswith(bad) for bad in ("/proc", "/sys", "/dev", "/run", "/snap")):
                    continue
                if "ro" in str(part.opts or "").split(","):
                    continue
                _add_candidate(Path(mp) / "NoahModels", f"Том {mp}")
        except Exception:
            pass

    candidates.sort(key=lambda c: (not c["is_default"], -c["free_gb"]))
    return candidates


def select_optimal_models_dir(
    required_gb: float = 0.0,
    *,
    persist: bool = True,
    candidates: list[dict] | None = None,
) -> tuple[Path, dict]:
    """Выбрать оптимальную папку хранения моделей с учётом свободного места на всех дисках."""
    default_dir = app_data_dir() / "models"
    if candidates is None:
        try:
            from noah.config import load as _load_cfg
            cfg = _load_cfg()
            saved = str((cfg.get("brains") or {}).get("models_dir") or "").strip()
        except Exception:
            saved = ""
        if saved:
            sp = Path(saved)
            try:
                if _dir_writable(sp):
                    du = shutil.disk_usage(sp)
                    s_free = round(du.free / (1 << 30), 2)
                    has_gguf = any(sp.glob("*.gguf"))
                    if has_gguf or s_free >= max(required_gb + 2.0, 4.0):
                        return sp, {"path": str(sp), "free_gb": s_free, "reason": "выбранная папка моделей"}
            except Exception:
                pass
        if _is_isolated_data_env():
            default_dir.mkdir(parents=True, exist_ok=True)
            try:
                du = shutil.disk_usage(default_dir)
                free_gb = round(du.free / (1 << 30), 2)
            except Exception:
                free_gb = 0.0
            return default_dir, {"path": str(default_dir), "free_gb": free_gb, "reason": "изолированный каталог"}
        cands = discover_storage_candidates()
    else:
        cands = list(candidates)

    if not cands:
        default_dir.mkdir(parents=True, exist_ok=True)
        return default_dir, {"path": str(default_dir), "free_gb": 0.0, "reason": "папка программы"}

    def_cand = next((c for c in cands if c.get("is_default")), cands[0])
    best_cand = max(cands, key=lambda c: float(c.get("free_gb") or 0.0))
    need = max(6.0, float(required_gb or 0.0) + 4.0)
    def_free = float(def_cand.get("free_gb") or 0.0)
    best_free = float(best_cand.get("free_gb") or 0.0)

    # Переносим на другой диск, если на диске программы мало места или он заметно теснее
    if (
        best_cand is not def_cand
        and (def_free < max(need, 16.0) and best_free >= max(need, def_free + 6.0))
    ):
        chosen = best_cand
        reason = (
            f"выбран оптимальный диск {chosen.get('mount') or chosen['path']} "
            f"(свободно {best_free:.1f} ГБ против {def_free:.1f} ГБ у папки программы)"
        )
    else:
        chosen = def_cand
        reason = f"папка рядом с программой (свободно {def_free:.1f} ГБ)"

    chosen_path = Path(chosen["path"])
    chosen_path.mkdir(parents=True, exist_ok=True)
    if persist and candidates is None:
        try:
            from noah.config import load as _load_cfg, save as _save_cfg
            cfg = _load_cfg()
            brains = cfg.setdefault("brains", {})
            if brains.get("models_dir") != str(chosen_path):
                brains["models_dir"] = str(chosen_path)
                _save_cfg(cfg)
        except Exception:
            pass
    return chosen_path, {**chosen, "reason": reason}


def models_dir() -> Path:
    """Папка локальных моделей (либо явно выбранный путь из config, либо data/models)."""
    try:
        from noah.config import load as _load_cfg
        saved = str(((_load_cfg().get("brains") or {}).get("models_dir")) or "").strip()
        if saved:
            sp = Path(saved)
            if _dir_writable(sp):
                return sp
    except Exception:
        pass
    p = app_data_dir() / "models"
    p.mkdir(parents=True, exist_ok=True)
    return p


def _search_model_dirs() -> list[Path]:
    dirs = [models_dir()]
    fallback = app_data_dir() / "models"
    if fallback not in dirs and fallback.is_dir():
        dirs.append(fallback)
    return dirs


def catalog() -> list[ModelSpec]:
    return list(CATALOG)


def model(model_id: str) -> ModelSpec | None:
    return _catalog_by_id.get(model_id)


def spec_for_model(model_ref: str) -> ModelSpec | None:
    """Найти ModelSpec по id, точному имени файла или stem (без .gguf)."""
    ref = str(model_ref or "").strip()
    if not ref:
        return None
    if ref in _catalog_by_id:
        return _catalog_by_id[ref]
    low = Path(ref).name.lower()
    stem = Path(ref).stem.lower()
    for spec in CATALOG:
        if spec.filename.lower() == low or Path(spec.filename).stem.lower() == stem:
            return spec
    return None


def resolve_model_path(model_ref: str) -> Path | None:
    """Разрешить путь к локальному .gguf по id из каталога, имени файла или пути."""
    ref = str(model_ref or "").strip()
    if not ref:
        return None
    direct = Path(ref)
    if direct.is_file():
        return direct
    spec = spec_for_model(ref)
    if spec is not None:
        for d in _search_model_dirs():
            p = d / spec.filename
            if p.is_file():
                return p
    for d in _search_model_dirs():
        cand = d / Path(ref).name
        if cand.is_file():
            return cand
        if not cand.suffix:
            cand_gguf = d / f"{cand.name}.gguf"
            if cand_gguf.is_file():
                return cand_gguf
    return None


def mmproj_path_for_model(model_ref: str) -> Path | None:
    """Найти путь к файлу mmproj для VLM-модели (если требуется и скачан)."""
    spec = spec_for_model(model_ref)
    if spec is None or not spec.mmproj_filename:
        return None
    for d in _search_model_dirs():
        p = d / spec.mmproj_filename
        if p.is_file():
            return p
    return None


def _model_path(spec: ModelSpec) -> Path:
    for d in _search_model_dirs():
        p = d / spec.filename
        if p.is_file():
            return p
    return models_dir() / spec.filename


def _mmproj_path(spec: ModelSpec) -> Path | None:
    if not spec.mmproj_filename:
        return None
    for d in _search_model_dirs():
        p = d / spec.mmproj_filename
        if p.is_file():
            return p
    return models_dir() / spec.mmproj_filename


# ------------------------------------------------------------- состояние

@dataclass
class ModelState:
    model_id: str
    installed: bool
    path: Path | None = None
    size_gb: float = 0.0
    selected: bool = False           # выбрана как основная локальная модель


def installed_models() -> list[ModelState]:
    """Что уже лежит в папке моделей."""
    from noah.config import load as _load_cfg
    cfg = _load_cfg()
    selected = ""
    try:
        selected = str(cfg.get("brains", {}).get("local", {}).get("model") or "")
    except Exception:
        pass
    out: list[ModelState] = []
    for spec in CATALOG:
        p = _model_path(spec)
        if p.exists():
            sz = p.stat().st_size
            mp = _mmproj_path(spec) if spec.mmproj_filename else None
            if mp is not None and mp.exists():
                sz += mp.stat().st_size
            out.append(ModelState(model_id=spec.id, installed=True, path=p,
                                  size_gb=round(sz / (1 << 30), 2),
                                  selected=(selected == spec.filename)))
    return out


def is_installed(model_id: str) -> bool:
    spec = model(model_id)
    if not spec or not _model_path(spec).exists():
        return False
    if spec.mmproj_filename:
        mp = _mmproj_path(spec)
        return bool(mp is not None and mp.exists())
    return True


def vision_models() -> list[ModelSpec]:
    """Список всех VLM-моделей зрения в каталоге."""
    return [s for s in CATALOG if s.role_hint == "vision"]


def selected_model_id() -> str:
    """ID модели, выбранной как основная локальная (по файлу в config)."""
    from noah.config import load as _load_cfg
    cfg = _load_cfg()
    filename = str(cfg.get("brains", {}).get("local", {}).get("model") or "")
    for spec in CATALOG:
        if spec.filename == filename:
            return spec.id
    return ""


def model_path_for_selected() -> Path | None:
    mid = selected_model_id()
    spec = model(mid) if mid else None
    return _model_path(spec) if spec else None


# ------------------------------------------------------------- рекомендация

def recommend(prof: dict | None = None, limit: int = 3,
              role: str = "main") -> list[tuple[ModelSpec, str]]:
    """Рекомендации по железу. Векторы: (ModelSpec, почему подойдёт).

    Порядок — от лучшей к худшей; подошедшие модели отсеяны честно
    (не хватает ОЗУ/VRAM/диска — с письменной причиной в reason).
    """
    p = prof or hwprobe.probe()
    ram = float(p.get("ram_gb") or 0.0)
    vram = float(p.get("gpu_vram_gb") or 0.0)
    disk = float(p.get("disk_free_gb") or 0.0)
    if prof is None and not _is_isolated_data_env():
        try:
            cands = discover_storage_candidates()
            if cands:
                disk = max([disk] + [float(c.get("free_gb") or 0.0) for c in cands])
        except Exception:
            pass
    cores = int(p.get("cpu_cores") or 0)
    want_role = str(role or "main").strip().lower()

    rows: list[tuple[ModelSpec, str, int]] = []
    for spec in CATALOG:
        if want_role == "vision":
            if spec.role_hint != "vision":
                continue
        elif spec.role_hint == "vision":
            continue
        if ram < spec.min_ram_gb:
            rows.append((spec, f"не хватает ОЗУ: нужно ≥{spec.min_ram_gb:g} ГБ, "
                               f"есть {ram:g} ГБ", -1))
            continue
        if spec.min_vram_gb and vram < spec.min_vram_gb:
            rows.append((spec, f"не хватает видеопамяти: нужно ≥{spec.min_vram_gb:g} ГБ, "
                               f"есть {vram:g} ГБ", -1))
            continue
        if disk < spec.disk_gb:
            rows.append((spec, f"не хватает места на диске: нужно ≥{spec.disk_gb:g} ГБ, "
                               f"есть {disk:g} ГБ", -1))
            continue
        # баллы качества под текущее железо
        score = 0
        reasons = []
        if spec.role_hint == "vision":
            if spec.id == "qwen25-vl-3b-vision":
                score += 4 if ram >= 12 else 2
                reasons.append("точное зрение + понимание русского текста на экране")
            else:
                score += 2
                reasons.append("быстрая компактная модель зрения")
        elif spec.profile == "everyday":
            score += 2 if ram >= 16 else 1
            reasons.append("лёгкая — подойдёт для ежедневных задач")
        elif spec.profile == "balanced":
            score += 3 if vram >= spec.min_vram_gb else 2
            if cores >= 8:
                score += 1
            reasons.append("баланс качества и скорости")
        else:
            score += 3 if (vram >= 8 or want_role == "selfdev") else 1
            if cores >= 8:
                score += 1
            reasons.append("сильная — для сложных задач")
        if want_role == "selfdev" and spec.role_hint == "selfdev":
            score += 4
            reasons.append("оптимальна для selfdev (фоновый самоанализ)")
        elif want_role == "main" and spec.role_hint == "selfdev" and vram < 6.0:
            score -= 2
            reasons.append("тяжёлая для чата на CPU, лучше для роли selfdev")
        if cores >= 8:
            reasons.append(f"ядра ЦП: {cores}")
        rows.append((spec, ", ".join(reasons), score))

    good = sorted((r for r in rows if r[2] >= 0), key=lambda r: -r[2])
    return [(spec, reason) for spec, reason, _ in good[:limit]]


def hardware_line(prof: dict | None = None) -> str:
    p = prof or hwprobe.probe()
    return (f"ЦП {p.get('cpu', 'неизвестен')} · ОЗУ {p.get('ram_gb', '?')} ГБ · "
            f"видеокарта {p.get('gpu_name') or 'нет'} "
            f"({p.get('gpu_vram_gb', 0) or 0} ГБ VRAM) · "
            f"свободно на диске {p.get('disk_free_gb', '?')} ГБ")


# ------------------------------------------------------------- установка

_lock = threading.Lock()


def install(model_id: str, *, progress=None, on_done=None,
            force: bool = False) -> Path:
    """Скачать и поставить модель в выбранный оптимальный каталог моделей.

    Для VLM-моделей (с mmproj) автоматически скачивает также mmproj-файл.
    Использует dlman (прогресс в панели, журнал, atomic-докачка).
    """
    spec = model(model_id)
    if spec is None:
        raise ValueError(f"нет такой модели в каталоге: {model_id}")
    if not _is_isolated_data_env():
        target_dir, _ = select_optimal_models_dir(required_gb=spec.disk_gb, persist=True)
    else:
        target_dir = models_dir()
    dst = _model_path(spec)
    if not dst.exists():
        dst = target_dir / spec.filename
    model_only_gb = max(0.05, float(spec.size_gb) - float(spec.mmproj_size_gb or 0.0))
    with _lock:
        import inspect as _insp
        from noah import dlman
        dl_kw: dict = {
            "min_size": int(model_only_gb * (1 << 30) * 0.75),
            "progress": progress,
            "on_done": (None if spec.mmproj_url else on_done),
            "force": force,
            "note_done": f"{spec.name} уже установлена",
        }
        try:
            if "fallback_urls" in _insp.signature(dlman.download).parameters and spec.fallback_urls:
                dl_kw["fallback_urls"] = spec.fallback_urls
        except Exception:
            pass
        path = dlman.download(key=f"model:{spec.id}", url=spec.url, dst=dst, **dl_kw)
        if spec.mmproj_url and spec.mmproj_filename:
            mp_dst = _mmproj_path(spec)
            if mp_dst is None or not mp_dst.exists():
                mp_dst = Path(path).parent / spec.mmproj_filename
            dlman.download(
                key=f"mmproj:{spec.id}", url=spec.mmproj_url, dst=mp_dst,
                min_size=int(max(0.05, float(spec.mmproj_size_gb or 0.1)) * (1 << 30) * 0.75),
                progress=progress,
                on_done=on_done,
                force=force,
                note_done=f"Проектор зрения для {spec.name} готов",
            )
    return path


def select(model_id: str, route_mode: str = "local_first") -> str:
    """Выбрать модель как основную локальную (или vision-модель зрения) и настроить конфиг."""
    from noah.config import load as _load_cfg, save as _save_cfg
    spec = model(model_id)
    if spec is None:
        raise ValueError(f"нет такой модели в каталоге: {model_id}")
    if not is_installed(model_id):
        raise ValueError(f"модель {spec.name} ещё не установлена — сначала скачайте")
    cfg = _load_cfg()
    if spec.role_hint == "vision":
        ss = cfg.setdefault("screensense", {})
        ss["enabled"] = True
        ss["vision_enabled"] = True
        ss["vision_model"] = spec.id
        _save_cfg(cfg)
        log.info("выбрана модель зрения %s (%s)", spec.name, spec.filename)
        return f"Модель зрения {spec.name} выбрана и включена."
    brains = cfg.setdefault("brains", {})
    local = brains.setdefault("local", {})
    local.update({
        "enabled": True,
        "provider": "llamacpp",       # собственная llama.cpp — без Ollama
        "model": spec.filename,
        "preferred_model": spec.filename,
        "num_ctx": spec.context,
        "keep_alive": "10m",
        "fast": True,
    })
    brains["route_mode"] = route_mode
    cfg.setdefault("firstrun", {}).update({
        "done": True,
        "chosen_model": model_id,
    })
    _save_cfg(cfg)
    log.info("выбрана локальная модель %s (%s), route_mode=%s",
             spec.name, spec.filename, route_mode)
    return f"Модель {spec.name} выбрана — Ной будет работать с ней локально."


def remove(model_id: str) -> str:
    """Удалить модель (и mmproj если есть) с диска. Если выбрана — сбросить настройки."""
    from noah.config import load as _load_cfg, save as _save_cfg
    spec = model(model_id)
    if spec is None:
        raise ValueError(f"нет такой модели в каталоге: {model_id}")
    p = _model_path(spec)
    removed = False
    if p.exists():
        p.unlink()
        removed = True
    mp = _mmproj_path(spec) if spec.mmproj_filename else None
    if mp is not None and mp.exists():
        mp.unlink()
    cfg = _load_cfg()
    brains = cfg.setdefault("brains", {})
    local = brains.setdefault("local", {})
    if local.get("model") == spec.filename:
        local["model"] = ""
        local["enabled"] = False
    ss = cfg.setdefault("screensense", {})
    if ss.get("vision_model") in (spec.id, spec.filename):
        ss["vision_model"] = "moondream"
    _save_cfg(cfg)
    return (f"Модель {spec.name} удалена." if removed
            else f"Модель {spec.name} не была установлена — настройки сброшены.")


# ------------------------------------------------------------- первый запуск

def needs_wizard() -> bool:
    """Нужно ли показать мастер первого запуска.

    Визард показывается, если:
      • flag firstrun.done ещё не включён;
      • и на диске нет ни одной модели из каталога.
    (Если модель уже установлена вручную или ранее — не трогаем.)
    """
    from noah.config import load as _load_cfg
    cfg = _load_cfg()
    try:
        done = bool(cfg.get("firstrun", {}).get("done"))
    except Exception:
        done = False
    if done:
        return False
    return not any(
        m.installed and (model(m.model_id) is None or model(m.model_id).role_hint != "vision")
        for m in installed_models()
    )


def wizard_state(prof: dict | None = None) -> dict:
    """Сводка для визарда: железо + рекомендации + состояние."""
    p = prof or hwprobe.probe()
    recs = recommend(p)
    return {
        "hardware": p,
        "hardware_line": hardware_line(p),
        "recommendations": [
            {"id": spec.id, "name": spec.name, "description": spec.description,
             "size_gb": spec.size_gb, "profile": spec.profile,
             "reason": reason}
            for spec, reason in recs
        ],
        "installed": [m.model_id for m in installed_models()],
    }


def status_line() -> str:
    """Человекочитаемая сводка состояния моделей."""
    st = installed_models()
    if st:
        parts = []
        for m in st:
            spec = model(m.model_id)
            tag = " (выбрана)" if m.selected else ""
            parts.append(f"{spec.name}{tag} — {m.size_gb:.1f} ГБ")
        return "Локальные модели: " + "; ".join(parts)
    return "Локальные модели: не установлены (первый запуск — визард подскажет)"

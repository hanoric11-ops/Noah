"""Хранилище локальных моделей Ной (пункт 1: standalone exe + авто-модель).

Закон пользователя (29.11.2026, пункт 1): после установки Ной должен работать
как ONE standalone-программа — запуск exe, и всё внутри:
  • при первом запуске Ной сверяется с железом пользователя и
    РЕКОМЕНДУЕТ локальную модель, лучше подходящую для его функционала;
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
    size_gb: float                  # примерный размер GGUF
    min_ram_gb: float
    disk_gb: float
    profile: str                    # everyday | balanced | strong
    filename: str
    url: str                        # HuggingFace GGUF
    min_vram_gb: float = 0.0        # 0 — подойдёт с выгрузкой на CPU/ОЗУ
    context: int = 4096             # контекст по умолчанию
    runtime_flavor: str = "stock"   # stock | prismml (нужен ли форк PrismML-Eng/llama.cpp)
    role_hint: str = "main"         # main | selfdev | all
    recommended_temp: float | None = None
    recommended_top_p: float | None = None
    recommended_top_k: int | None = None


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
        context=4096,
        runtime_flavor="stock",
        role_hint="main",
    ),
    ModelSpec(
        id="qwen25-7b",
        name="Qwen2.5 7B (баланс)",
        description="Баланс качества и скорости — разговор, действия, "
                    "навыки, длинный текст. Подойдёт на 16 ГБ ОЗУ.",
        size_gb=4.4, min_ram_gb=16.0, min_vram_gb=4.0, disk_gb=10.0,
        profile="balanced",
        filename="Qwen2.5-7B-Instruct-Q4_K_M.gguf",
        url="https://huggingface.co/Qwen/Qwen2.5-7B-Instruct-GGUF/resolve/main/"
            "qwen2.5-7b-instruct-q4_k_m.gguf",
        context=8192,
        runtime_flavor="stock",
        role_hint="main",
    ),
    ModelSpec(
        id="qwen25-14b",
        name="Qwen2.5 14B (сильная)",
        description="Сильная модель для сложных задач: длинный текст, код, "
                    "анализ. Подойдёт на 32 ГБ ОЗУ.",
        size_gb=8.5, min_ram_gb=32.0, min_vram_gb=8.0, disk_gb=16.0,
        profile="strong",
        filename="Qwen2.5-14B-Instruct-Q4_K_M.gguf",
        url="https://huggingface.co/Qwen/Qwen2.5-14B-Instruct-GGUF/resolve/main/"
            "qwen2.5-14b-instruct-q4_k_m.gguf",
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
)

_catalog_by_id: dict[str, ModelSpec] = {m.id: m for m in CATALOG}


def models_dir() -> Path:
    """Папка локальных моделей — в корень программы (data/ рядом с exe).

    v0.34.9 (пункт 1): пользователь просил модель скачиваться «в корень
    программы». app_data_dir() — data/ рядом с программой (exe), что
    и есть корень программы; данные не дублируются при exe↔ bat-запуске.
    """
    p = app_data_dir() / "models"
    p.mkdir(parents=True, exist_ok=True)
    return p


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
        p = _model_path(spec)
        if p.is_file():
            return p
    cand = models_dir() / Path(ref).name
    if cand.is_file():
        return cand
    if not cand.suffix:
        cand_gguf = models_dir() / f"{cand.name}.gguf"
        if cand_gguf.is_file():
            return cand_gguf
    return None


def _model_path(spec: ModelSpec) -> Path:
    return models_dir() / spec.filename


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
            out.append(ModelState(model_id=spec.id, installed=True, path=p,
                                  size_gb=round(p.stat().st_size / (1 << 30), 2),
                                  selected=(selected == spec.filename)))
    return out


def is_installed(model_id: str) -> bool:
    spec = model(model_id)
    return bool(spec and _model_path(spec).exists())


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
    cores = int(p.get("cpu_cores") or 0)
    want_role = str(role or "main").strip().lower()

    rows: list[tuple[ModelSpec, str, int]] = []
    for spec in CATALOG:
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
        # подыбалка: видеокарта + память делают модель «сильнее»
        score = 0
        reasons = []
        if spec.profile == "everyday":
            score += 2 if ram >= 16 else 1
            reasons.append("лёгкая — подойдёт для ежедневных задач")
        elif spec.profile == "balanced":
            score += 2 if vram >= spec.min_vram_gb else 1
            if cores >= 8:
                score += 1
            reasons.append("баланс качества и скорости")
        else:
            score += 2 if vram >= 8 else 1
            if cores >= 8:
                score += 1
            reasons.append("сильная — для сложных задач")
        if want_role == "selfdev" and spec.role_hint == "selfdev":
            score += 3
            reasons.append("оптимальна для selfdev (фоновый самоанализ)")
        elif want_role == "main" and spec.role_hint == "selfdev" and vram < 6.0:
            score -= 1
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
    """Скачать и поставить модель в корень программы.

    Использует dlman (прогресс в панели, журнал, atomic-докачка).
    Проверка размера — по заявленному размеру каталога.
    """
    spec = model(model_id)
    if spec is None:
        raise ValueError(f"нет такой модели в каталоге: {model_id}")
    dst = _model_path(spec)
    with _lock:
        from noah import dlman
        path = dlman.download(
            key=f"model:{spec.id}", url=spec.url, dst=dst,
            min_size=int(spec.size_gb * (1 << 30) * 0.8),  # 20% tolerance
            progress=progress, on_done=on_done, force=force,
            note_done=f"{spec.name} уже установлена",
        )
    return path


def select(model_id: str, route_mode: str = "local_first") -> str:
    """Выбрать модель как основную локальную и настроить route-mode.

    Нужно ли выбрать route_mode? Noah работает с локальной моделью через
    llama.cpp сервер, который запускается сам (llama_server). Настройки
    brains.local настраиваются здесь же.
    """
    from noah.config import load as _load_cfg, save as _save_cfg
    spec = model(model_id)
    if spec is None:
        raise ValueError(f"нет такой модели в каталоге: {model_id}")
    if not is_installed(model_id):
        raise ValueError(f"модель {spec.name} ещё не установлена — сначала скачайте")
    cfg = _load_cfg()
    brains = cfg.setdefault("brains", {})
    local = brains.setdefault("local", {})
    local.update({
        "enabled": True,
        "provider": "llamacpp",       # собственная llama.cpp — без Ollama
        "model": spec.filename,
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
    """Удалить модель с диска. Если выбрана — сбросить настройки."""
    from noah.config import load as _load_cfg, save as _save_cfg
    spec = model(model_id)
    if spec is None:
        raise ValueError(f"нет такой модели в каталоге: {model_id}")
    p = _model_path(spec)
    removed = False
    if p.exists():
        p.unlink()
        removed = True
    cfg = _load_cfg()
    brains = cfg.setdefault("brains", {})
    local = brains.setdefault("local", {})
    if local.get("model") == spec.filename:
        local["model"] = ""
        local["enabled"] = False
    _save_cfg(cfg)
    return (f"Модель {spec.name} удалена." if removed
            else f"Модель {spec.name} не была установлена — настройки сброшены.")


# ------------------------------------------------------------- первый запуск

def needs_wizard() -> bool:
    """Нужно ли показать визард первого запуска (пункт 1).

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
    return not any(m.installed for m in installed_models())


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

"""Оптимизатор моделей и квантование GGUF под доступный бюджет VRAM.

Задачи:
  • рассчитать потребление видеопамяти (веса + q8_0 KV-кэш + накладные) для
    квантов ``Q2_K``, ``IQ3_M``, ``Q3_K_M``, ``Q4_K_M``, ``Q5_K_M``, ``Q6_K``, ``Q8_0``;
  • подобрать оптимальный квант, укладывающийся в целевой бюджет Ноя (5–6 ГБ VRAM);
  • безопасно запустить локальный бинарник ``llama-quantize`` (если установлен)
    строго внутри разрешённого каталога моделей ``models_dir()`` без path traversal.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

from noah.paths import app_data_dir

# (bits_per_weight, quality_note)
QUANT_PROFILES: dict[str, tuple[float, str]] = {
    "Q2_K":   (3.35, "Ультра-компактный (для 3–4 ГБ VRAM и 14B–27B с оффлоадом)"),
    "IQ3_M":  (3.66, "Баланс компактности и логики при жёстком лимите VRAM"),
    "Q3_K_M": (3.91, "Хорошее качество при экономии ~25% VRAM относительно Q4_K_M"),
    "Q4_K_M": (4.85, "Золотой стандарт качества и скорости для 5–6 ГБ VRAM"),
    "Q5_K_M": (5.69, "Повышенная точность кода/анализа при наличии запаса VRAM"),
    "Q6_K":   (6.56, "Близко к FP16 без потери нюансов"),
    "Q8_0":   (8.50, "Эталонное квантование для 8+ ГБ VRAM / CPU"),
}

_QUANT_ORDER = ("Q8_0", "Q6_K", "Q5_K_M", "Q4_K_M", "Q3_K_M", "IQ3_M", "Q2_K")


def estimate_gguf_vram_gb(
    params_b: float,
    quant: str = "Q4_K_M",
    ctx: int = 4096,
) -> dict:
    """Оценить вес GGUF + KV-кэш (q8_0) + runtime overhead в ГБ."""
    p = max(0.3, float(params_b or 4.0))
    q = str(quant or "Q4_K_M").strip().upper()
    if q not in QUANT_PROFILES:
        q = "Q4_K_M"
    bpw, note = QUANT_PROFILES[q]
    weights_gb = (p * 1e9 * bpw / 8.0) / (1024 ** 3)
    # KV-кэш в q8_0 (~0.09 ГБ на 1B параметров на каждые 4096 контекста)
    kv_gb = max(0.15, p * 0.085 * (max(512, int(ctx or 4096)) / 4096.0))
    overhead_gb = 0.45
    total_gb = round(weights_gb + kv_gb + overhead_gb, 2)
    return {
        "params_b": round(p, 2),
        "quant": q,
        "weights_gb": round(weights_gb, 2),
        "kv_cache_gb": round(kv_gb, 2),
        "overhead_gb": overhead_gb,
        "total_vram_gb": total_gb,
        "note": note,
    }


def recommend_quant_for_vram(
    params_b: float = 4.0,
    vram_gb: float = 5.5,
    ctx: int = 4096,
) -> dict:
    """Выбрать наилучшее квантование GGUF, помещающееся в бюджет VRAM."""
    budget = max(2.0, float(vram_gb or 5.5))
    candidates = [estimate_gguf_vram_gb(params_b, q, ctx) for q in _QUANT_ORDER]
    chosen = None
    for c in candidates:
        if c["total_vram_gb"] <= budget:
            chosen = c
            break
    fits_full = chosen is not None
    if chosen is None:
        chosen = candidates[-1]  # Q2_K как минимальный вариант
    gpu_ratio = 1.0 if fits_full else max(0.15, min(0.95, budget / max(0.5, chosen["total_vram_gb"])))
    return {
        "budget_gb": round(budget, 2),
        "recommended": chosen,
        "fits_full_gpu": fits_full,
        "est_gpu_offload_pct": int(round(gpu_ratio * 100)),
        "candidates": candidates,
    }


def find_quantize_binary() -> Path | None:
    """Найти бинарник llama-quantize(.exe) рядом с проектом или в PATH."""
    exe_name = "llama-quantize.exe" if sys.platform == "win32" else "llama-quantize"
    env = str(os.environ.get("NOAH_LLAMA_QUANTIZE") or "").strip()
    if env and Path(env).is_file():
        return Path(env)
    try:
        from noah.llama_server import _project_bin_dirs, find_server_binary
        srv = find_server_binary()
        if srv is not None and (srv.parent / exe_name).is_file():
            return srv.parent / exe_name
        for bd in _project_bin_dirs():
            for cand in (bd / exe_name, bd / "prismml" / exe_name):
                if cand.is_file():
                    return cand
    except Exception:
        pass
    which = shutil.which(exe_name)
    return Path(which) if which else None


def _allowed_models_roots() -> list[Path]:
    roots = [Path(app_data_dir()) / "models"]
    try:
        from noah.modelstore import models_dir
        md = Path(models_dir())
        if md not in roots:
            roots.insert(0, md)
    except Exception:
        pass
    return [r.resolve() for r in roots]


def _resolve_model_path(raw_path: str) -> Path | None:
    s = str(raw_path or "").strip()
    if not s or ".." in Path(s).parts:
        return None
    roots = _allowed_models_roots()
    p = Path(s)
    cand = p.resolve() if p.is_absolute() else (roots[0] / p).resolve()
    for r in roots:
        try:
            cand.relative_to(r)
            return cand
        except ValueError:
            continue
    return None


def quantize_gguf(
    input_path: str,
    quant: str = "Q4_K_M",
    output_path: str = "",
) -> tuple[bool, str]:
    """Запустить llama-quantize над GGUF строго внутри каталога моделей."""
    q = str(quant or "Q4_K_M").strip().upper()
    if q not in QUANT_PROFILES:
        return False, f"Неподдерживаемый квант «{q}». Доступно: {', '.join(_QUANT_ORDER)}."

    src = _resolve_model_path(input_path)
    if src is None:
        return False, "Путь исходной модели должен находиться внутри папки models/ без '..'."
    if not src.is_file() or src.suffix.lower() != ".gguf":
        return False, f"Файл .gguf не найден: {src}"

    if str(output_path or "").strip():
        dst = _resolve_model_path(output_path)
        if dst is None:
            return False, "Выходной путь должен находиться внутри папки models/ без '..'."
    else:
        dst = src.with_name(f"{src.stem}-{q}.gguf")

    qbin = find_quantize_binary()
    if qbin is None:
        return False, (
            f"Бинарник llama-quantize не найден. Целевая команда: "
            f"llama-quantize \"{src}\" \"{dst}\" {q}"
        )

    dst.parent.mkdir(parents=True, exist_ok=True)
    proc = subprocess.run(
        [str(qbin), str(src), str(dst), q],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=1800,
    )
    if proc.returncode != 0 or not dst.is_file():
        tail = (proc.stderr or proc.stdout or "").strip()[-400:]
        return False, f"llama-quantize ошибка ({proc.returncode}): {tail}"
    sz_gb = dst.stat().st_size / (1024 ** 3)
    try:
        from noah.modelstore import sync_models_to_knowledge
        sync_models_to_knowledge(event="quantize", extra=dst.name)
    except Exception:
        pass
    return True, f"Квантование {q} готово: {dst} ({sz_gb:.2f} ГБ)."

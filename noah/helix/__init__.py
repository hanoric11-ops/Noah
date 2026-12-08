"""Интеграция возможностей NVIDIA NeMo Helix в Ной (Apache-2.0).

Включает локальные, автономные реализации ключевых подсистем NeMo Helix:
  • ``pii_shield``    — контекстный сканер PII/секретов (Luhn, API-ключи) и анонимайзер;
  • ``guardrails``    — детектор jailbreak / prompt-injection, I/O-фильтры и closed-book;
  • ``traces``        — локальный TraceRecorder (SQLite WAL) + Compass Analyst (Insights);
  • ``evals``         — метрики (ExactMatch, F1, BLEU, NumberCheck, ToolAcc, LLMJudge) + Eval Author;
  • ``hardener``      — Red-Teaming War-Game (Attack → Defend → Validate);
  • ``switchyard``    — маршрутизация моделей (random_routing, stage_router, capability_router);
  • ``prompt_master`` — диагностика/оптимизация промптов (Prompt Master + GA + Oracle Feedback);
  • ``synthesizer``   — безопасный синтез и очистка eval/SFT-датасетов.

Часть шаблонов, метрик и алгоритмов адаптирована из проекта NVIDIA-NeMo/nemo-helix
(Copyright (c) 2025-2026 NVIDIA CORPORATION & AFFILIATES, лицензия Apache-2.0).
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from noah.paths import app_data_dir

__all__ = [
    "helix_data_dir",
    "helix_status",
]


def helix_data_dir(data_dir: str | Path | None = None) -> Path:
    """Вернуть и создать рабочий каталог для данных NeMo Helix внутри data_dir."""
    base = Path(data_dir) if data_dir is not None else Path(app_data_dir())
    out = base / "helix"
    out.mkdir(parents=True, exist_ok=True)
    return out


def helix_status(data_dir: str | Path | None = None) -> dict[str, Any]:
    """Собрать сводный статус всех подсистем NeMo Helix в Ное."""
    from noah.helix.traces import get_trace_recorder
    from noah.helix.evals import list_eval_runs
    from noah.helix.hardener import list_hardener_runs
    from noah.helix.switchyard import get_switchyard_stats

    hdir = helix_data_dir(data_dir)
    rec = get_trace_recorder(data_dir)
    traces_count = rec.count_traces()
    insights_count = len(rec.list_insights(limit=100))
    eval_runs = list_eval_runs(data_dir=data_dir, limit=5)
    hardener_runs = list_hardener_runs(data_dir=data_dir, limit=5)
    return {
        "enabled": True,
        "data_dir": str(hdir),
        "traces_count": traces_count,
        "insights_count": insights_count,
        "eval_runs_count": len(eval_runs),
        "last_eval": eval_runs[0] if eval_runs else None,
        "hardener_runs_count": len(hardener_runs),
        "last_hardener": hardener_runs[0] if hardener_runs else None,
        "switchyard": get_switchyard_stats(),
    }

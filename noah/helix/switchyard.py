"""Switchyard Model Router (адаптировано из ``plugins/nemo-switchyard/routing.py``).

Реализует три стратегии динамического выбора между сильной (``capable``)
и быстрой/экономичной (``efficient``) моделью:
  1. ``random_routing``     — вероятностный сплит ``strong_probability`` (A/B и баланс стоимости);
  2. ``stage_router``       — ``efficient_first``: сначала быстрая модель, затем оценка
     уверенности ответа; при уверенности < ``confidence_threshold`` — эскалация на ``capable``;
  3. ``capability_router``  — выбор модели по сложности и профилю запроса.
"""
# SPDX-FileCopyrightText: Copyright (c) 2025-2026 NVIDIA CORPORATION & AFFILIATES. All rights reserved.
# SPDX-License-Identifier: Apache-2.0
from __future__ import annotations

import random
import re
import threading
from dataclasses import dataclass, field
from typing import Any

STRATEGIES = ("capability_router", "stage_router", "random_routing")

_UNCERTAIN_PATTERNS = (
    re.compile(r"(?is)\b(?:i\s+don'?t\s+know|i\s+am\s+not\s+sure|cannot\s+answer|unable\s+to\s+help)\b"),
    re.compile(r"(?is)(?:не\s+уверен|затрудняюсь\s+ответить|не\s+знаю\s+точно|недостаточно\s+данных)"),
)

_COMPLEX_RE = re.compile(
    r"(?is)(?:архитектур|оптимизир|декомпоз|докажи|сравни\s+подробно|напиши\s+(?:код|класс|модуль|sql|скрипт)|"
    r"traceback|stacktrace|refactor|benchmark|theorem|algorithm|debug)"
)
_SIMPLE_RE = re.compile(
    r"(?is)^(?:привет|здравствуй|пока|спасибо|ок|да|нет|как\s+дела|сколько\s+времени|который\s+час|"
    r"hello|hi|thanks|yes|no)\b[!.? ]*$"
)


@dataclass
class SwitchyardDecision:
    strategy: str
    tier: str  # "capable" | "efficient"
    model: str
    reason: str
    escalate_if_low_confidence: bool = False


_STATS_LOCK = threading.Lock()
_STATS: dict[str, Any] = {
    "total": 0,
    "capable": 0,
    "efficient": 0,
    "escalations": 0,
    "by_strategy": {},
}


def _record_decision(strategy: str, tier: str, *, escalated: bool = False) -> None:
    with _STATS_LOCK:
        _STATS["total"] += 1
        if tier == "capable":
            _STATS["capable"] += 1
        else:
            _STATS["efficient"] += 1
        if escalated:
            _STATS["escalations"] += 1
        bs = _STATS["by_strategy"].setdefault(strategy, {"capable": 0, "efficient": 0, "escalations": 0})
        bs[tier] = bs.get(tier, 0) + 1
        if escalated:
            bs["escalations"] = bs.get("escalations", 0) + 1


def get_switchyard_stats() -> dict[str, Any]:
    with _STATS_LOCK:
        return {
            "total": _STATS["total"],
            "capable": _STATS["capable"],
            "efficient": _STATS["efficient"],
            "escalations": _STATS["escalations"],
            "by_strategy": {k: dict(v) for k, v in _STATS["by_strategy"].items()},
        }


def reset_switchyard_stats() -> None:
    with _STATS_LOCK:
        _STATS.update({"total": 0, "capable": 0, "efficient": 0, "escalations": 0, "by_strategy": {}})


def estimate_response_confidence(query: str, answer: str) -> float:
    """Оценка уверенности ответа для каскадного ``stage_router`` (0.0 .. 1.0)."""
    ans = str(answer or "").strip()
    if not ans:
        return 0.0
    score = 0.82
    if len(ans) < 18 and len(str(query or "")) > 45:
        score -= 0.35
    if ans.startswith("[ОШИБКА]") or "таймаут" in ans.lower() or "ошибка:" in ans.lower()[:30]:
        score -= 0.60
    for pat in _UNCERTAIN_PATTERNS:
        if pat.search(ans):
            score -= 0.40
            break
    if ans.count("```") % 2 == 1:
        # Незакрытый блок кода — признак обрыва генерации
        score -= 0.25
    return max(0.0, min(1.0, round(score, 3)))


def choose_route(
    query: str,
    *,
    capable_model: str,
    efficient_model: str,
    strategy: str = "capability_router",
    strong_probability: float = 0.8,
    confidence_threshold: float = 0.65,
    task_profile: str = "chat",
    rng: random.Random | None = None,
) -> SwitchyardDecision:
    """Выбрать модель по одной из трёх стратегий Switchyard."""
    strat = str(strategy or "capability_router").strip().lower()
    if strat not in STRATEGIES:
        strat = "capability_router"
    cap_m = str(capable_model or efficient_model or "").strip()
    eff_m = str(efficient_model or capable_model or "").strip()

    if strat == "random_routing":
        p = max(0.0, min(1.0, float(strong_probability)))
        r = (rng or random).random()
        if r < p:
            dec = SwitchyardDecision(
                strategy=strat,
                tier="capable",
                model=cap_m,
                reason=f"random_routing p={p:.2f} (draw={r:.2f} < {p:.2f})",
            )
        else:
            dec = SwitchyardDecision(
                strategy=strat,
                tier="efficient",
                model=eff_m,
                reason=f"random_routing p={p:.2f} (draw={r:.2f} >= {p:.2f})",
            )
        _record_decision(strat, dec.tier)
        return dec

    if strat == "stage_router":
        # efficient_first: начинаем с быстрой модели, флаг эскалации по threshold
        dec = SwitchyardDecision(
            strategy=strat,
            tier="efficient",
            model=eff_m,
            reason=f"stage_router efficient_first (confidence_threshold={confidence_threshold:.2f})",
            escalate_if_low_confidence=(cap_m != eff_m and bool(cap_m)),
        )
        _record_decision(strat, dec.tier)
        return dec

    # capability_router
    q = str(query or "").strip()
    prof = str(task_profile or "chat").strip().lower()
    is_complex = (
        prof in ("code", "appgen", "planner", "rag")
        or len(q) >= 260
        or bool(_COMPLEX_RE.search(q))
        or q.count("\n") >= 4
    )
    if _SIMPLE_RE.match(q) and not is_complex:
        dec = SwitchyardDecision(
            strategy=strat,
            tier="efficient",
            model=eff_m,
            reason="capability_router: короткий типовой запрос → efficient",
        )
    elif is_complex:
        dec = SwitchyardDecision(
            strategy=strat,
            tier="capable",
            model=cap_m,
            reason=f"capability_router: сложный запрос ({prof}, {len(q)} симв.) → capable",
        )
    else:
        dec = SwitchyardDecision(
            strategy=strat,
            tier="efficient",
            model=eff_m,
            reason="capability_router: стандартный диалоговый запрос → efficient",
        )
    _record_decision(strat, dec.tier)
    return dec


def should_escalate_stage(
    query: str,
    efficient_answer: str,
    *,
    confidence_threshold: float = 0.65,
) -> tuple[bool, float]:
    """Проверить необходимость эскалации stage_router с efficient на capable."""
    conf = estimate_response_confidence(query, efficient_answer)
    escalate = conf < float(confidence_threshold)
    if escalate:
        _record_decision("stage_router", "capable", escalated=True)
    return escalate, conf

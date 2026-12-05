"""Метрики IPW (Intelligence-Per-Watt) и контроль бюджета VRAM 5–6 ГБ (Этап 2).

Паттерн open-jarvis: измеряем эффективность каждого вызова мозга — скорость
(tokens/sec), задержку, энергозатратность и занятую видеопамять (VRAM) —
чтобы маршрутизатор (Router) выбирал модель не только по качеству, но и в
рамках бюджета видеопамяти 5–6 ГБ.
"""
from __future__ import annotations

import re
import threading
import time
from dataclasses import asdict, dataclass

DEFAULT_VRAM_BUDGET_GB = 5.5
_PARAM_RE = re.compile(r"(\d+(?:\.\d+)?)\s*b\b", re.IGNORECASE)


def _estimate_tokens(text: str) -> int:
    try:
        from noah.context_manager import estimate_tokens
        return estimate_tokens(text)
    except Exception:
        s = str(text or "").strip()
        return max(1, len(s) // 3) if s else 0


def estimate_messages_tokens(messages: list[dict] | None) -> int:
    total = 0
    for m in messages or []:
        if isinstance(m, dict):
            total += 4 + _estimate_tokens(str(m.get("content", "") or ""))
    return total


def estimate_model_vram_gb(model_name: str) -> float:
    """Грубая оценка требуемой VRAM (в ГБ) по имени и квантованию модели."""
    name = str(model_name or "").strip().lower()
    if not name or name == "auto":
        return 3.5
    m = _PARAM_RE.search(name)
    if not m:
        if "mini" in name or "tiny" in name or "flash" in name:
            return 2.0
        if "bonsai" in name or "ternary" in name:
            return 7.7
        return 3.5
    params_b = float(m.group(1))
    # Тернарные / 1-2-битные кванты (PrismML PTQ1_0 / PQ2_0 / Q2_0) занимают в ~2.5-3 раза меньше VRAM
    if "ptq1" in name or "iq1" in name:
        return round(params_b * 0.22 + 0.5, 2)
    if "pq2" in name:
        return round(params_b * 0.27 + 0.5, 2)
    if "q2_0" in name or "q2_k" in name or "iq2" in name or "bonsai" in name or "ternary" in name:
        return round(params_b * 0.29 + 0.55, 2)
    if "q3_" in name or "iq3" in name:
        return round(params_b * 0.43 + 0.55, 2)
    # Для Q4_K_M: ~0.62 ГБ на 1B параметров + ~0.6 ГБ под контекст/активации
    return round(params_b * 0.62 + 0.6, 2)


def probe_gpu_vram() -> dict:
    """Текущее состояние видеопамяти через hwprobe.nvidia_load() (без исключений)."""
    try:
        from noah.hwprobe import nvidia_load
        g = nvidia_load()
    except Exception:
        g = None
    if not g:
        return {"gpu_present": False, "gpu_pct": 0.0,
                "vram_used_gb": 0.0, "vram_total_gb": 0.0}
    return {
        "gpu_present": True,
        "gpu_pct": round(float(g.get("util_pct") or 0.0), 1),
        "vram_used_gb": round(float(g.get("vram_used_mb") or 0.0) / 1024.0, 2),
        "vram_total_gb": round(float(g.get("vram_total_mb") or 0.0) / 1024.0, 2),
    }


def vram_headroom(budget_gb: float = DEFAULT_VRAM_BUDGET_GB,
                  gpu_info: dict | None = None) -> dict:
    """Оценить доступный запас VRAM относительно целевого бюджета (5–6 ГБ)."""
    budget = max(2.0, float(budget_gb or DEFAULT_VRAM_BUDGET_GB))
    info = dict(gpu_info) if gpu_info is not None else probe_gpu_vram()
    if not info.get("gpu_present"):
        return {
            "gpu_present": False,
            "budget_gb": round(budget, 2),
            "used_gb": 0.0,
            "total_gb": 0.0,
            "free_in_budget_gb": round(budget, 2),
            "status": "no_gpu",
        }
    used = float(info.get("vram_used_gb") or 0.0)
    total = float(info.get("vram_total_gb") or 0.0)
    effective_cap = min(budget, total) if total > 0 else budget
    free_in_budget = round(effective_cap - used, 2)
    if free_in_budget < 0.0 or used >= effective_cap * 0.95:
        status = "exceeded"
    elif free_in_budget < 1.2:
        status = "tight"
    else:
        status = "ok"
    return {
        "gpu_present": True,
        "budget_gb": round(effective_cap, 2),
        "used_gb": round(used, 2),
        "total_gb": round(total, 2),
        "gpu_pct": float(info.get("gpu_pct") or 0.0),
        "free_in_budget_gb": free_in_budget,
        "status": status,
    }


def _estimate_power_watts(provider: str, gpu_pct: float, vram_gb: float) -> float:
    prov = str(provider or "").lower()
    if "облак" in prov or "cloud" in prov or "groq" in prov or "openrouter" in prov:
        # Локально расходуется только сеть/парсинг (~8 Вт), удалённая стоимость учитывается отдельно
        return 12.0
    if vram_gb > 0 or gpu_pct > 5.0:
        return round(35.0 + min(180.0, gpu_pct * 1.1 + vram_gb * 6.0), 1)
    return 28.0


@dataclass
class InferenceMetric:
    provider: str
    model: str
    role: str
    task_type: str
    prompt_tokens: int
    completion_tokens: int
    latency_s: float
    tokens_per_sec: float
    vram_used_gb: float
    watts_est: float
    energy_j: float
    ipw_score: float
    ts: float


class IPWTracker:
    """Потокобезопасный журнал телеметрии IPW (Intelligence-Per-Watt)."""

    def __init__(self, max_records: int = 200):
        self._max = max(20, int(max_records))
        self._lock = threading.Lock()
        self._records: list[InferenceMetric] = []

    def record_inference(
        self,
        *,
        provider: str,
        model: str,
        role: str = "main",
        task_type: str = "simple",
        prompt_tokens: int = 0,
        completion_tokens: int = 0,
        latency_s: float = 0.0,
        gpu_info: dict | None = None,
    ) -> InferenceMetric:
        lat = max(0.001, float(latency_s or 0.001))
        ptok = max(0, int(prompt_tokens or 0))
        ctok = max(1, int(completion_tokens or 0))
        tps = round(ctok / lat, 2)
        g = dict(gpu_info) if gpu_info is not None else probe_gpu_vram()
        vram_gb = float(g.get("vram_used_gb") or 0.0)
        gpu_pct = float(g.get("gpu_pct") or 0.0)
        watts = _estimate_power_watts(provider, gpu_pct, vram_gb)
        energy_j = round(watts * lat, 2)
        # Intelligence-Per-Watt: производительность (tok/s), нормированная на энергозатраты
        task_weight = {"code": 1.25, "complex": 1.15, "planner": 1.2, "simple": 1.0}.get(task_type, 1.0)
        ipw = round((tps * task_weight) / max(1.0, watts / 10.0), 3)
        rec = InferenceMetric(
            provider=str(provider or "?"),
            model=str(model or "?"),
            role=str(role or "main"),
            task_type=str(task_type or "simple"),
            prompt_tokens=ptok,
            completion_tokens=ctok,
            latency_s=round(lat, 3),
            tokens_per_sec=tps,
            vram_used_gb=round(vram_gb, 2),
            watts_est=watts,
            energy_j=energy_j,
            ipw_score=ipw,
            ts=round(time.time(), 2),
        )
        with self._lock:
            self._records.append(rec)
            if len(self._records) > self._max:
                del self._records[:-self._max]
        return rec

    def recent(self, limit: int = 20) -> list[dict]:
        with self._lock:
            items = self._records[-max(1, int(limit)):]
            return [asdict(r) for r in items]

    def summary(self, budget_gb: float = DEFAULT_VRAM_BUDGET_GB,
                gpu_info: dict | None = None) -> dict:
        vram = vram_headroom(budget_gb=budget_gb, gpu_info=gpu_info)
        with self._lock:
            recs = list(self._records)
        if not recs:
            return {
                "calls": 0,
                "avg_tps": 0.0,
                "avg_latency_s": 0.0,
                "avg_ipw": 0.0,
                "total_tokens": 0,
                "total_energy_j": 0.0,
                "by_role": {},
                "vram": vram,
            }
        total_toks = sum(r.prompt_tokens + r.completion_tokens for r in recs)
        total_en = sum(r.energy_j for r in recs)
        avg_tps = round(sum(r.tokens_per_sec for r in recs) / len(recs), 2)
        avg_lat = round(sum(r.latency_s for r in recs) / len(recs), 3)
        avg_ipw = round(sum(r.ipw_score for r in recs) / len(recs), 3)

        by_role: dict[str, dict] = {}
        for r in recs:
            b = by_role.setdefault(r.role, {"calls": 0, "tps_sum": 0.0, "ipw_sum": 0.0, "last_model": r.model})
            b["calls"] += 1
            b["tps_sum"] += r.tokens_per_sec
            b["ipw_sum"] += r.ipw_score
            b["last_model"] = r.model
        role_stats = {
            role: {
                "calls": st["calls"],
                "avg_tps": round(st["tps_sum"] / st["calls"], 2),
                "avg_ipw": round(st["ipw_sum"] / st["calls"], 3),
                "last_model": st["last_model"],
            }
            for role, st in by_role.items()
        }
        return {
            "calls": len(recs),
            "avg_tps": avg_tps,
            "avg_latency_s": avg_lat,
            "avg_ipw": avg_ipw,
            "total_tokens": total_toks,
            "total_energy_j": round(total_en, 1),
            "by_role": role_stats,
            "vram": vram,
        }

    def recommend_model(
        self,
        *,
        task_type: str,
        routes: dict[str, str],
        local_model: str,
        budget_gb: float = DEFAULT_VRAM_BUDGET_GB,
        gpu_info: dict | None = None,
        unlimited: bool = False,
    ) -> dict:
        """Выбрать модель с учётом сложности задачи и бюджета VRAM (или без лимита при unlimited=True)."""
        vram = vram_headroom(budget_gb=budget_gb, gpu_info=gpu_info)
        preferred = str((routes or {}).get(task_type) or local_model or "qwen3:4b").strip()
        source = "routes" if (routes or {}).get(task_type) else "local"
        est_need = estimate_model_vram_gb(preferred)

        if unlimited:
            return {
                "task": task_type,
                "model": preferred,
                "source": "unlimited" if source == "local" else source,
                "est_vram_gb": est_need,
                "downgraded_from": "",
                "unlimited": True,
                "vram": vram,
            }

        # Если бюджет VRAM тесен или превышен — понижаем модель до лёгкой (simple / qwen3:4b)
        downgraded_from = ""
        if vram.get("gpu_present"):
            cap = float(vram.get("budget_gb") or budget_gb)
            free_budget = float(vram.get("free_in_budget_gb") or cap)
            too_big = est_need > cap or (vram.get("status") in ("tight", "exceeded") and est_need > max(2.2, free_budget + 1.5))
            if too_big:
                light = str((routes or {}).get("simple") or local_model or "qwen3:4b").strip()
                if light == preferred or estimate_model_vram_gb(light) > cap:
                    light = "qwen3:4b"
                if light != preferred:
                    downgraded_from = preferred
                    preferred = light
                    source = "ipw_vram_guard"
        elif est_need > float(budget_gb or DEFAULT_VRAM_BUDGET_GB) and (routes or {}).get("simple"):
            # Даже без nvidia-smi не выбираем 14B/32B при строгом лимите 5-6 ГБ, если задана лёгкая simple
            light = str(routes.get("simple") or "").strip()
            if light and estimate_model_vram_gb(light) <= float(budget_gb or DEFAULT_VRAM_BUDGET_GB):
                downgraded_from = preferred
                preferred = light
                source = "ipw_vram_guard"

        return {
            "task": task_type,
            "model": preferred,
            "source": source,
            "est_vram_gb": estimate_model_vram_gb(preferred),
            "downgraded_from": downgraded_from,
            "unlimited": False,
            "vram": vram,
        }

    def format_report(self, budget_gb: float = DEFAULT_VRAM_BUDGET_GB) -> str:
        s = self.summary(budget_gb=budget_gb)
        v = s["vram"]
        if v.get("gpu_present"):
            vram_str = (
                f"VRAM {v['used_gb']}/{v['total_gb']} ГБ "
                f"(бюджет {v['budget_gb']} ГБ, статус={v['status']})"
            )
        else:
            vram_str = f"GPU не найден (лимит-ориентир {v['budget_gb']} ГБ)"
        if not s["calls"]:
            return f"IPW: вызовов мозга пока нет · {vram_str}"
        lines = [
            f"IPW (вызовов: {s['calls']}): скорость {s['avg_tps']} tok/с, "
            f"ср. задержка {s['avg_latency_s']} с, IPW-индекс {s['avg_ipw']}, "
            f"энергия {s['total_energy_j']} Дж · {vram_str}"
        ]
        for role, info in sorted(s["by_role"].items()):
            lines.append(
                f"  • {role}: {info['calls']} выз., {info['avg_tps']} tok/с, "
                f"IPW {info['avg_ipw']} ({info['last_model']})"
            )
        return "\n".join(lines)


_GLOBAL_TRACKER = IPWTracker()


def get_tracker() -> IPWTracker:
    return _GLOBAL_TRACKER


TASK_PROFILES: tuple[str, ...] = ("chat", "code", "appgen", "studio", "rag", "planner")


def recommend_model_for_task(
    task_profile: str,
    query: str = "",
    *,
    cfg: dict | None = None,
    installed_models: list[str] | None = None,
    gpu_info: dict | None = None,
    unlimited: bool | None = None,
) -> dict:
    """Адаптивный подбор локальной/облачной модели по профилю задачи и ресурсам ПК."""
    if cfg is None:
        try:
            from noah.config import load as _load_cfg
            cfg = _load_cfg()
        except Exception:
            cfg = {}
    brains = (cfg or {}).get("brains") or {}
    unlim = bool(brains.get("unlimited_heavy_mode", False)) if unlimited is None else bool(unlimited)
    prof = str(task_profile or "chat").strip().lower()
    if prof not in TASK_PROFILES and prof not in ("selfdev", "guard"):
        prof = "chat"

    task_cfg = ((brains.get("task_models") or {}).get(prof)) or {}
    mode = str(task_cfg.get("mode") or "auto").strip().lower()
    if mode not in ("auto", "local", "cloud"):
        mode = "auto"

    local_cfg = brains.get("local") or {}
    cloud_cfg = brains.get("cloud") or {}
    role_model = str((brains.get("roles") or {}).get(prof) or "").strip()
    local_pref = str(task_cfg.get("local_model") or role_model or local_cfg.get("model") or "auto").strip()
    cloud_prov = str(task_cfg.get("cloud_provider") or cloud_cfg.get("provider") or "groq").strip()
    cloud_mod = str(task_cfg.get("cloud_model") or cloud_cfg.get("model") or "").strip()
    cloud_ready = bool(cloud_cfg.get("enabled") and str(cloud_cfg.get("api_key") or "").strip())

    # Оценка сложности запроса
    q_low = str(query or "").lower()
    heavy_kw = ("архитектур", "приложен", "fullstack", "fastapi", "книга", "глав", "рефактор",
                "код-ревью", "review", "rag", "исслед", "план", "многошаг")
    is_heavy = (
        prof in ("code", "appgen", "studio", "rag", "planner", "selfdev")
        or len(q_low) > 280
        or any(k in q_low for k in heavy_kw)
    )

    vram = vram_headroom(
        budget_gb=float(brains.get("vram_cap_gb") or brains.get("vram_budget_gb") or DEFAULT_VRAM_BUDGET_GB),
        gpu_info=gpu_info,
    )

    if mode == "cloud":
        return {
            "profile": prof,
            "mode": "cloud",
            "backend": "cloud",
            "provider": cloud_prov,
            "model": cloud_mod or cloud_prov,
            "unlimited": unlim,
            "reason": f"Профиль «{prof}»: явно выбран облачный бэкенд {cloud_prov}.",
            "vram": vram,
        }

    if mode == "local":
        return {
            "profile": prof,
            "mode": "local",
            "backend": "local",
            "provider": str(local_cfg.get("provider") or "llamacpp"),
            "model": local_pref,
            "unlimited": unlim,
            "reason": f"Профиль «{prof}»: явно выбрана локальная модель {local_pref}.",
            "vram": vram,
        }

    # mode == "auto": подбор по сложности задачи, железу и доступным моделям
    picked_local = local_pref
    if installed_models and (not local_pref or local_pref.lower() == "auto"):
        models_clean = [str(m).strip() for m in installed_models if str(m).strip()]
        if models_clean:
            if prof in ("code", "appgen", "rag"):
                code_cands = [m for m in models_clean if any(k in m.lower() for k in ("coder", "qwen", "llama", "deepseek", "bonsai"))]
                picked_local = (code_cands[-1] if is_heavy and code_cands else code_cands[0]) if code_cands else models_clean[0]
            elif prof in ("studio", "planner", "selfdev"):
                big_cands = sorted(models_clean, key=estimate_model_vram_gb, reverse=unlim or is_heavy)
                picked_local = big_cands[0]
            else:
                picked_local = models_clean[0]

    route_mode = str(brains.get("route_mode") or "local_first").strip().lower()
    if route_mode == "cloud_first" and cloud_ready and is_heavy:
        return {
            "profile": prof,
            "mode": "auto",
            "backend": "cloud",
            "provider": cloud_prov,
            "model": cloud_mod or cloud_prov,
            "unlimited": unlim,
            "reason": f"Автоподбор (cloud_first, сложная задача «{prof}»): {cloud_prov}/{cloud_mod or 'default'}.",
            "vram": vram,
        }

    # Если VRAM не хватает и снятие лимитов выключено, а облако настроено — предложим облако или лёгкую
    if not unlim and vram.get("gpu_present") and vram.get("status") == "exceeded" and cloud_ready and is_heavy:
        return {
            "profile": prof,
            "mode": "auto",
            "backend": "cloud",
            "provider": cloud_prov,
            "model": cloud_mod or cloud_prov,
            "unlimited": False,
            "reason": "Автоподбор: VRAM загружена, перенаправлено в облако.",
            "vram": vram,
        }

    return {
        "profile": prof,
        "mode": "auto",
        "backend": "local",
        "provider": str(local_cfg.get("provider") or "llamacpp"),
        "model": picked_local,
        "unlimited": unlim,
        "reason": (
            f"Автоподбор ({'без лимитов + оффлоад в ОЗУ' if unlim else 'по железу'}): "
            f"локальная модель {picked_local}."
        ),
        "vram": vram,
    }

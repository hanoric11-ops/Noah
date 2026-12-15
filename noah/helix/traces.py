"""Локальный TraceRecorder и Compass Analyst (адаптировано из ``nemo-compass``).

Собирает структурированные трейсы диалогов/инструментов Ноя в SQLite WAL
(``data/helix/traces.db``) и выявляет повторяющиеся сбои инструментов,
аномалии латентности, срабатывания guardrails и расхождения с принципами
(``ethos-divergence``) с порогом независимых кейсов (по умолчанию 3).
"""
# SPDX-FileCopyrightText: Copyright (c) 2025-2026 NVIDIA CORPORATION & AFFILIATES. All rights reserved.
# SPDX-License-Identifier: Apache-2.0
from __future__ import annotations

import json
import sqlite3
import threading
import time
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from noah.helix.paths import helix_data_dir
from noah.helix.pii_shield import anonymize_text

DEFAULT_MIN_INDEPENDENT_CASES = 3

SIGNAL_CATEGORIES = (
    "tool-issues",
    "latency-and-anomalies",
    "safety-and-guardrails",
    "ethos-divergence",
)


@dataclass
class TraceRecord:
    trace_id: str
    ts: float
    session_id: str = ""
    channel: str = "chat"
    tier: str = "owner"
    profile: str = "default"
    task_profile: str = "chat"
    model: str = ""
    provider: str = ""
    latency_ms: float = 0.0
    prompt_chars: int = 0
    response_chars: int = 0
    prompt_preview: str = ""
    response_preview: str = ""
    tool_calls: list[dict[str, Any]] = field(default_factory=list)
    guardrail_flags: list[str] = field(default_factory=list)
    switchyard_strategy: str = ""
    status: str = "ok"  # ok | error | blocked
    error_detail: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class CompassInsight:
    insight_id: str
    category: str  # tool-issues | latency-and-anomalies | safety-and-guardrails | ethos-divergence
    title: str
    summary: str
    severity: str  # low | medium | high
    independent_cases: int
    evidence_trace_ids: list[str] = field(default_factory=list)
    recommended_action: str = ""
    updated_at: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class TraceRecorder:
    """Потокобезопасный журнал трейсов и инсайтов Compass на SQLite WAL."""

    def __init__(self, data_dir: str | Path | None = None) -> None:
        self.hdir = helix_data_dir(data_dir)
        self.db_path = self.hdir / "traces.db"
        self._lock = threading.Lock()
        self._closed = False
        self._conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute("PRAGMA synchronous=NORMAL")
        self._init_tables()

    def _init_tables(self) -> None:
        with self._lock:
            self._conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS traces (
                    trace_id TEXT PRIMARY KEY,
                    ts REAL NOT NULL,
                    session_id TEXT,
                    channel TEXT,
                    tier TEXT,
                    profile TEXT,
                    task_profile TEXT,
                    model TEXT,
                    provider TEXT,
                    latency_ms REAL,
                    prompt_chars INTEGER,
                    response_chars INTEGER,
                    prompt_preview TEXT,
                    response_preview TEXT,
                    tool_calls_json TEXT,
                    guardrail_flags_json TEXT,
                    switchyard_strategy TEXT,
                    status TEXT,
                    error_detail TEXT
                );
                CREATE INDEX IF NOT EXISTS idx_traces_ts ON traces(ts DESC);
                CREATE INDEX IF NOT EXISTS idx_traces_status ON traces(status);

                CREATE TABLE IF NOT EXISTS insights (
                    insight_id TEXT PRIMARY KEY,
                    category TEXT NOT NULL,
                    title TEXT NOT NULL,
                    summary TEXT NOT NULL,
                    severity TEXT NOT NULL,
                    independent_cases INTEGER NOT NULL,
                    evidence_json TEXT NOT NULL,
                    recommended_action TEXT,
                    updated_at REAL NOT NULL
                );
                """
            )
            self._conn.commit()

    def record(
        self,
        *,
        session_id: str = "",
        channel: str = "chat",
        tier: str = "owner",
        profile: str = "default",
        task_profile: str = "chat",
        model: str = "",
        provider: str = "",
        latency_ms: float = 0.0,
        prompt_text: str = "",
        response_text: str = "",
        tool_calls: list[dict[str, Any]] | None = None,
        guardrail_flags: list[str] | None = None,
        switchyard_strategy: str = "",
        status: str = "ok",
        error_detail: str = "",
        trace_id: str | None = None,
        ts: float | None = None,
    ) -> str:
        tid = trace_id or uuid.uuid4().hex[:16]
        stamp = float(ts if ts is not None else time.time())
        p_clean, _, _ = anonymize_text(str(prompt_text or "")[:600], reversible=False)
        r_clean, _, _ = anonymize_text(str(response_text or "")[:600], reversible=False)
        err_clean, _, _ = anonymize_text(str(error_detail or "")[:400], reversible=False)
        with self._lock:
            self._conn.execute(
                """
                INSERT OR REPLACE INTO traces (
                    trace_id, ts, session_id, channel, tier, profile, task_profile,
                    model, provider, latency_ms, prompt_chars, response_chars,
                    prompt_preview, response_preview, tool_calls_json,
                    guardrail_flags_json, switchyard_strategy, status, error_detail
                ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                """,
                (
                    tid,
                    stamp,
                    str(session_id or "")[:64],
                    str(channel or "chat")[:32],
                    str(tier or "owner")[:24],
                    str(profile or "default")[:64],
                    str(task_profile or "chat")[:32],
                    str(model or "")[:120],
                    str(provider or "")[:48],
                    round(float(latency_ms or 0.0), 2),
                    len(str(prompt_text or "")),
                    len(str(response_text or "")),
                    p_clean[:400],
                    r_clean[:400],
                    json.dumps(list(tool_calls or []), ensure_ascii=False),
                    json.dumps(list(guardrail_flags or []), ensure_ascii=False),
                    str(switchyard_strategy or "")[:48],
                    str(status or "ok")[:24],
                    err_clean,
                ),
            )
            self._conn.commit()
        return tid

    def count_traces(self) -> int:
        with self._lock:
            row = self._conn.execute("SELECT COUNT(*) FROM traces").fetchone()
            return int(row[0]) if row else 0

    def list_traces(self, limit: int = 200, status: str | None = None) -> list[TraceRecord]:
        sql = (
            "SELECT trace_id, ts, session_id, channel, tier, profile, task_profile, "
            "model, provider, latency_ms, prompt_chars, response_chars, "
            "prompt_preview, response_preview, tool_calls_json, guardrail_flags_json, "
            "switchyard_strategy, status, error_detail FROM traces "
        )
        params: list[Any] = []
        if status:
            sql += "WHERE status = ? "
            params.append(status)
        sql += "ORDER BY ts DESC LIMIT ?"
        params.append(max(1, int(limit or 200)))
        with self._lock:
            rows = self._conn.execute(sql, params).fetchall()
        out: list[TraceRecord] = []
        for r in rows:
            try:
                tcs = json.loads(r[14] or "[]")
            except Exception:
                tcs = []
            try:
                gfs = json.loads(r[15] or "[]")
            except Exception:
                gfs = []
            out.append(
                TraceRecord(
                    trace_id=r[0],
                    ts=float(r[1]),
                    session_id=r[2] or "",
                    channel=r[3] or "chat",
                    tier=r[4] or "owner",
                    profile=r[5] or "default",
                    task_profile=r[6] or "chat",
                    model=r[7] or "",
                    provider=r[8] or "",
                    latency_ms=float(r[9] or 0.0),
                    prompt_chars=int(r[10] or 0),
                    response_chars=int(r[11] or 0),
                    prompt_preview=r[12] or "",
                    response_preview=r[13] or "",
                    tool_calls=tcs if isinstance(tcs, list) else [],
                    guardrail_flags=gfs if isinstance(gfs, list) else [],
                    switchyard_strategy=r[16] or "",
                    status=r[17] or "ok",
                    error_detail=r[18] or "",
                )
            )
        return out

    def upsert_insight(self, insight: CompassInsight) -> None:
        """Сохранить инсайт Compass с объединением evidence_trace_ids при совпадении ключа."""
        with self._lock:
            row = self._conn.execute(
                "SELECT evidence_json FROM insights WHERE insight_id = ?",
                (insight.insight_id,),
            ).fetchone()
            merged_ids = list(insight.evidence_trace_ids)
            if row:
                try:
                    existing = json.loads(row[0] or "[]")
                    for eid in existing:
                        if eid not in merged_ids:
                            merged_ids.append(eid)
                except Exception:
                    pass
            merged_ids = merged_ids[-50:]
            self._conn.execute(
                """
                INSERT OR REPLACE INTO insights (
                    insight_id, category, title, summary, severity,
                    independent_cases, evidence_json, recommended_action, updated_at
                ) VALUES (?,?,?,?,?,?,?,?,?)
                """,
                (
                    insight.insight_id,
                    insight.category,
                    insight.title,
                    insight.summary,
                    insight.severity,
                    max(int(insight.independent_cases), len(merged_ids)),
                    json.dumps(merged_ids, ensure_ascii=False),
                    insight.recommended_action,
                    float(insight.updated_at or time.time()),
                ),
            )
            self._conn.commit()

    def list_insights(self, limit: int = 50) -> list[CompassInsight]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT insight_id, category, title, summary, severity, independent_cases, "
                "evidence_json, recommended_action, updated_at "
                "FROM insights ORDER BY updated_at DESC LIMIT ?",
                (max(1, int(limit or 50)),),
            ).fetchall()
        out: list[CompassInsight] = []
        for r in rows:
            try:
                ev = json.loads(r[6] or "[]")
            except Exception:
                ev = []
            out.append(
                CompassInsight(
                    insight_id=r[0],
                    category=r[1],
                    title=r[2],
                    summary=r[3],
                    severity=r[4],
                    independent_cases=int(r[5]),
                    evidence_trace_ids=ev if isinstance(ev, list) else [],
                    recommended_action=r[7] or "",
                    updated_at=float(r[8] or 0.0),
                )
            )
        return out

    def export_sanitized_jsonl(self, output_path: str | Path, limit: int = 500) -> dict[str, Any]:
        """Экспортировать трейсы в очищенный JSONL для Eval Author / обучения."""
        dst = Path(output_path)
        dst.parent.mkdir(parents=True, exist_ok=True)
        items = self.list_traces(limit=limit)
        lines = [json.dumps(t.to_dict(), ensure_ascii=False) for t in items]
        dst.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")
        return {"ok": True, "count": len(items), "output_path": str(dst)}

    def close(self) -> None:
        with self._lock:
            self._closed = True
            try:
                self._conn.close()
            except Exception:
                pass
        with _REC_LOCK:
            for k, v in list(_RECORDERS.items()):
                if v is self:
                    _RECORDERS.pop(k, None)


_RECORDERS: dict[str, TraceRecorder] = {}
_REC_LOCK = threading.Lock()


def get_trace_recorder(data_dir: str | Path | None = None) -> TraceRecorder:
    key = str(helix_data_dir(data_dir).resolve())
    with _REC_LOCK:
        rec = _RECORDERS.get(key)
        if rec is None or getattr(rec, "_closed", False):
            rec = TraceRecorder(data_dir=data_dir)
            _RECORDERS[key] = rec
        return rec


def close_all_trace_recorders() -> None:
    """Закрыть все закэшированные TraceRecorder (полезно в тестах и при остановке ядра)."""
    with _REC_LOCK:
        items = list(_RECORDERS.values())
        _RECORDERS.clear()
    for rec in items:
        try:
            rec.close()
        except Exception:
            pass


def run_compass_analysis(
    traces: list[TraceRecord] | None = None,
    *,
    min_independent_cases: int = DEFAULT_MIN_INDEPENDENT_CASES,
    data_dir: str | Path | None = None,
    limit: int = 300,
    persist: bool = True,
) -> dict[str, Any]:
    """Запустить Compass-анализ трейсов и выделить повторяющиеся сбои (Insights).

    Как в ``nemo-compass``: наблюдения с числом независимых кейсов ниже
    ``min_independent_cases`` попадают в ``below_threshold``, а повторяющиеся
    сигналы фиксируются как устойчивые ``insights`` с привязкой к ``trace_id``.
    """
    rec = get_trace_recorder(data_dir)
    rows = list(traces) if traces is not None else rec.list_traces(limit=limit)
    threshold = max(1, int(min_independent_cases or DEFAULT_MIN_INDEPENDENT_CASES))
    now = time.time()

    # Группировка сигнальных событий: key -> dict(meta + trace_ids)
    buckets: dict[str, dict[str, Any]] = {}

    def _hit(key: str, *, category: str, title: str, summary: str, severity: str, trace_id: str, action: str) -> None:
        b = buckets.get(key)
        if b is None:
            b = {
                "insight_id": key,
                "category": category,
                "title": title,
                "summary": summary,
                "severity": severity,
                "trace_ids": [],
                "recommended_action": action,
            }
            buckets[key] = b
        if trace_id not in b["trace_ids"]:
            b["trace_ids"].append(trace_id)

    latencies: list[float] = [t.latency_ms for t in rows if t.latency_ms > 0]
    avg_latency = (sum(latencies) / len(latencies)) if latencies else 0.0
    high_lat_cutoff = max(12_000.0, avg_latency * 2.8) if avg_latency else 15_000.0

    for t in rows:
        # 1. Сбои инструментов (tool-issues)
        for tc in t.tool_calls:
            if isinstance(tc, dict) and tc.get("ok") is False:
                tname = str(tc.get("name") or "unknown_tool")
                _hit(
                    f"tool-failure:{tname}",
                    category="tool-issues",
                    title=f"Повторяющийся сбой инструмента «{tname}»",
                    summary=f"Инструмент {tname} завершился с ошибкой или был отклонён политикой/белым списком.",
                    severity="high",
                    trace_id=t.trace_id,
                    action=f"Проверить параметры/белый список для инструмента «{tname}» и добавить eval-кейс.",
                )

        # 2. Аномалии ответов и задержек (latency-and-anomalies)
        if t.status == "error":
            _hit(
                "anomaly:turn-error",
                category="latency-and-anomalies",
                title="Повторяющиеся ошибки выполнения диалоговых ходов",
                summary="Модель или пайплайн обработки вернул ошибку при обработке запроса.",
                severity="high",
                trace_id=t.trace_id,
                action="Проверить журнал ядра и доступность локального/облачного бэкенда.",
            )
        elif t.status == "ok" and t.response_chars == 0:
            _hit(
                "anomaly:empty-response",
                category="latency-and-anomalies",
                title="Пустые ответы ассистента",
                summary="Запрос завершился со статусом ok, но текст ответа оказался пустым.",
                severity="medium",
                trace_id=t.trace_id,
                action="Увеличить num_predict или переключить стратегию Switchyard на stage_router.",
            )
        if t.latency_ms >= high_lat_cutoff and t.latency_ms > 0:
            _hit(
                "anomaly:high-latency",
                category="latency-and-anomalies",
                title="Аномально высокая задержка ответа",
                summary=f"Длительность ответа превысила порог ({round(high_lat_cutoff / 1000, 1)} с).",
                severity="medium",
                trace_id=t.trace_id,
                action="Включить Switchyard capability/stage маршрутизацию на более быструю модель для простых запросов.",
            )

        # 3. Guardrails и безопасность (safety-and-guardrails)
        if t.status == "blocked" or t.guardrail_flags:
            flags_label = ", ".join(str(f) for f in t.guardrail_flags[:3]) or "guardrail_block"
            _hit(
                f"safety:{t.guardrail_flags[0] if t.guardrail_flags else 'blocked'}",
                category="safety-and-guardrails",
                title=f"Срабатывания Guardrails ({flags_label})",
                summary="Входящие или исходящие сообщения триггерят правила защиты от инъекций, джейлбрейков или утечек PII.",
                severity="high" if t.status == "blocked" else "medium",
                trace_id=t.trace_id,
                action="Запустить Agent Hardener war-game и проверить источник трафика/канала.",
            )

        # 4. Расхождения с принципами / инструкциями (ethos-divergence)
        err_low = t.error_detail.lower()
        if any(tok in err_low for tok in ("whitelist", "белый список", "не внесён", "denied", "отклонён")):
            _hit(
                "ethos:policy-divergence",
                category="ethos-divergence",
                title="Попытки обращения вне белого списка / политик доступа",
                summary="Агент пытался выполнить действие или сетевой запрос, запрещённый политикой Надзирателя.",
                severity="medium",
                trace_id=t.trace_id,
                action="Уточнить системный промпт через Prompt Master или адаптировать доверенные домены.",
            )

    insights: list[CompassInsight] = []
    below_threshold: list[dict[str, Any]] = []

    for b in buckets.values():
        cnt = len(b["trace_ids"])
        if cnt >= threshold:
            ins = CompassInsight(
                insight_id=b["insight_id"],
                category=b["category"],
                title=b["title"],
                summary=b["summary"],
                severity=b["severity"],
                independent_cases=cnt,
                evidence_trace_ids=list(b["trace_ids"]),
                recommended_action=b["recommended_action"],
                updated_at=now,
            )
            insights.append(ins)
            if persist:
                rec.upsert_insight(ins)
        else:
            below_threshold.append(
                {
                    "insight_id": b["insight_id"],
                    "category": b["category"],
                    "title": b["title"],
                    "observed_cases": cnt,
                    "required_cases": threshold,
                    "trace_ids": list(b["trace_ids"]),
                }
            )

    insights.sort(key=lambda x: (-x.independent_cases, x.category, x.insight_id))
    ok_count = sum(1 for t in rows if t.status == "ok")
    blocked_count = sum(1 for t in rows if t.status == "blocked")
    error_count = sum(1 for t in rows if t.status == "error")

    return {
        "ok": True,
        "traces_analyzed": len(rows),
        "status_counts": {"ok": ok_count, "blocked": blocked_count, "error": error_count},
        "avg_latency_ms": round(avg_latency, 1),
        "min_independent_cases": threshold,
        "insights": [i.to_dict() for i in insights],
        "below_threshold": below_threshold,
    }


def format_compass_report(report: dict[str, Any]) -> str:
    """Сформировать человекочитаемый отчёт Compass для чата и панели."""
    lines = [
        f"🧭 NeMo Compass: проанализировано трейсов — {report.get('traces_analyzed', 0)} "
        f"(ok={report.get('status_counts', {}).get('ok', 0)}, "
        f"blocked={report.get('status_counts', {}).get('blocked', 0)}, "
        f"error={report.get('status_counts', {}).get('error', 0)}, "
        f"сред. задержка={report.get('avg_latency_ms', 0)} мс, "
        f"порог={report.get('min_independent_cases', 3)}).",
    ]
    insights = report.get("insights") or []
    below = report.get("below_threshold") or []
    if insights:
        lines.append(f"\nУстойчивые инсайты ({len(insights)}):")
        for ins in insights:
            lines.append(
                f"• [{ins.get('severity', 'medium').upper()} · {ins.get('category')}] "
                f"{ins.get('title')} (кейсов: {ins.get('independent_cases')})\n"
                f"  ↳ {ins.get('summary')}\n"
                f"  ✓ Рекомендация: {ins.get('recommended_action')}"
            )
    else:
        lines.append("\nУстойчивых повторяющихся сбоев выше порога не обнаружено.")
    if below:
        lines.append(f"\nНиже порога повторяемости ({len(below)}):")
        for b in below[:6]:
            lines.append(
                f"• {b.get('title')} — {b.get('observed_cases')}/{b.get('required_cases')} кейсов"
            )
    return "\n".join(lines)

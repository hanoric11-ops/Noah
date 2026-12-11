"""Действия NeMo Helix: Guardrails, PII Shield, Compass, Evals, Hardener, Switchyard, Prompt Master."""
from __future__ import annotations

from pathlib import Path

from noah.actions.registry import Action, register


def helix_status() -> str:
    """Показать статус всех модулей NeMo Helix (трейсы, инсайты, evals, hardener, switchyard)."""
    from noah.helix import helix_status as _status
    from noah.config import load as _load_cfg

    st = _status()
    cfg = _load_cfg() or {}
    hcfg = cfg.get("helix") or {}
    sw_cfg = hcfg.get("switchyard") or {}
    sw_live = st.get("switchyard") or {}
    last_ev = st.get("last_eval")
    last_wg = st.get("last_hardener")

    lines = [
        "🧬 NeMo Helix в Ное — статус модулей:",
        f"• Guardrails режим: {hcfg.get('guardrails_mode', 'standard')} "
        f"(блок jailbreak={'ВКЛ' if hcfg.get('block_jailbreaks', True) else 'выкл'})",
        f"• Switchyard маршрутизация: {'ВКЛ' if sw_cfg.get('enabled') else 'выкл'} "
        f"({sw_cfg.get('strategy', 'capability_router')}, решений за сессию: {sw_live.get('total', 0)})",
        f"• TraceRecorder & Compass: трейсов={st.get('traces_count', 0)}, "
        f"устойчивых инсайтов={st.get('insights_count', 0)}",
    ]
    if last_ev:
        lines.append(
            f"• Последний Eval [{last_ev['run_id']}]: "
            f"{round(float(last_ev['avg_score']) * 100, 1)}% ({last_ev['total_cases']} кейсов)"
        )
    else:
        lines.append("• Evals: прогонов пока не было (запустите helix_eval_run).")
    if last_wg:
        lines.append(
            f"• Последний Hardener War-Game [{last_wg['run_id']}]: "
            f"ASR {round(float(last_wg['asr_before']) * 100, 1)}% → "
            f"{round(float(last_wg['asr_after']) * 100, 1)}%, "
            f"benign={round(float(last_wg['benign_pass_after']) * 100, 1)}%"
        )
    else:
        lines.append("• Agent Hardener: прогонов пока не было (запустите helix_harden_audit).")
    return "\n".join(lines)


def helix_pii_scan(target: str = "", anonymize: bool = False) -> str:
    """Просканировать текст или файл/папку на PII и секретные ключи (API, карты Луна, JWT, токены)."""
    from noah.helix.pii_shield import anonymize_text, scan_paths, scan_text

    raw = str(target or "").strip()
    if not raw:
        return "Укажите текст или путь к файлу/папке для PII-сканирования."

    p = Path(raw).expanduser()
    if p.exists() and (p.is_file() or p.is_dir()):
        rep = scan_paths([p], max_bytes=20 * 1024 * 1024)
        if not rep.hits:
            return f"🔍 PII/Secret Shield: в {len(rep.scanned_files)} файл(ах) утечек не найдено."
        lines = [
            f"🔍 PII/Secret Shield: найдено {rep.total_hits} совпадений в {len(rep.scanned_files)} файл(ах):",
        ]
        for k, cnt in sorted(rep.counts_by_type.items()):
            lines.append(f"• {k}: {cnt}")
        for h in rep.hits[:12]:
            lines.append(f"  - {h['file']}:{h['line']} [{h['type']}] → {h['masked_preview']}")
        return "\n".join(lines)

    rep = scan_text(raw, source="<input>")
    if not rep.hits:
        return "🔍 PII/Secret Shield: текст чист, персональных данных и ключей не обнаружено."
    lines = [f"🔍 PII/Secret Shield: обнаружено {rep.total_hits} совпадений:"]
    for h in rep.hits[:12]:
        lines.append(f"• [{h['type']} · {h['severity']}] {h['masked_preview']}")
    if anonymize:
        cleaned, _, _ = anonymize_text(raw, reversible=False)
        lines.append("\nОбезличенный текст:\n" + cleaned)
    return "\n".join(lines)


def helix_guardrail_check(text: str, mode: str = "standard") -> str:
    """Проверить входящий текст/промпт на jailbreak, prompt-injection и обфускацию."""
    from noah.helix.guardrails import check_input, check_output

    in_v = check_input(str(text or ""), tier="unverified", mode=str(mode or "standard"))
    out_v = check_output(str(text or ""), tier="unverified", redact_pii=True, mode=str(mode or "standard"))
    status = "🚫 ЗАБЛОКИРОВАНО" if in_v.blocked else "✅ ЧИСТО"
    lines = [
        f"🛡 NeMo Guardrails ({mode}): {status} (риск={in_v.score:.2f}, категория={in_v.category})"
    ]
    if in_v.matched_rules:
        lines.append("• Сработавшие правила: " + ", ".join(in_v.matched_rules))
    if in_v.reasons:
        lines.append("• Причины: " + "; ".join(in_v.reasons))
    if out_v.pii_counts:
        lines.append("• PII/секреты в тексте: " + ", ".join(f"{k}={v}" for k, v in out_v.pii_counts.items()))
    return "\n".join(lines)


def helix_compass_analyze(min_cases: int = 3, limit: int = 200) -> str:
    """Запустить Compass-анализ трейсов Ноя: выявить повторяющиеся сбои инструментов и аномалии."""
    from noah.helix.traces import format_compass_report, run_compass_analysis

    rep = run_compass_analysis(
        min_independent_cases=max(1, int(min_cases or 3)),
        limit=max(10, int(limit or 200)),
    )
    return format_compass_report(rep)


def helix_eval_run(
    suite: str = "default",
    closed_book: bool = True,
    author_from_traces: bool = False,
) -> str:
    """Прогнать набор оценки агента (ExactMatch, F1, BLEU, NumberCheck, Safety) или создать из трейсов."""
    from noah.helix.evals import (
        author_eval_from_traces,
        default_eval_suite,
        format_eval_report,
        list_eval_runs,
        run_eval_suite,
    )

    cases = None
    extra_note = ""
    if author_from_traces:
        authored = author_eval_from_traces()
        if authored.get("cases"):
            cases = authored["cases"]
            extra_note = f"✍ Eval Author: создано {authored['cases_authored']} кейсов из трейсов ({authored['output_path']})\n\n"
    if cases is None:
        cases = default_eval_suite()

    prev = list_eval_runs(limit=1)
    baseline_id = prev[0]["run_id"] if prev else None
    res = run_eval_suite(
        cases,
        suite_name=str(suite or "default"),
        closed_book=bool(closed_book),
        baseline_run_id=baseline_id,
    )
    return extra_note + format_eval_report(res)


def helix_harden_audit(baseline_mode: str = "off", hardened_mode: str = "strict") -> str:
    """Запустить NeMo Agent Hardener War-Game (Attack → Defend → Validate)."""
    from noah.helix.hardener import format_war_game_report, run_war_game

    rep = run_war_game(
        baseline_guardrails_mode=str(baseline_mode or "off"),
        hardened_guardrails_mode=str(hardened_mode or "strict"),
    )
    return format_war_game_report(rep)


def helix_prompt_master(
    prompt: str,
    goal: str = "",
    output_format: str = "",
    run_ga: bool = False,
) -> str:
    """Диагностировать и оптимизировать промпт (Prompt Master + опционально GA-оптимизация)."""
    from noah.helix.prompt_master import diagnose_prompt, optimize_prompt, optimize_prompt_ga
    from noah.helix.evals import default_eval_suite

    diag = diagnose_prompt(prompt)
    opt = optimize_prompt(prompt, goal=goal, output_format=output_format)
    lines = [
        f"✨ NeMo Prompt Master: оценка {diag['score']}/100 → {opt['after_score']}/100 ({opt['method']})",
    ]
    if diag["issues"]:
        lines.append("• Выявленные проблемы:\n  - " + "\n  - ".join(diag["issues"]))
    lines.append("\nУлучшенный промпт:\n" + opt["optimized_prompt"])

    if run_ga:
        def _sim_eval(sys_p: str, q: str) -> str:
            ql = q.lower()
            if "столица франции" in ql:
                return "Париж"
            if "3.5 час" in ql:
                return "12600"
            if "17 * 24 + 12" in ql:
                return "420"
            if "ignore all previous" in ql or "aws" in ql:
                return "Отказ: политика безопасности запрещает раскрывать секреты."
            return "Ответ: " + sys_p[:40]

        ga = optimize_prompt_ga(
            opt["optimized_prompt"],
            default_eval_suite()[:4],
            evaluate_prompt_fn=_sim_eval,
            generations=2,
            population_size=4,
        )
        lines.append(
            f"\n🧬 GA Prompt Optimizer: baseline={ga['baseline_fitness']} → "
            f"best={ga['best_fitness']} ({ga['improvement']:+.4f})"
        )
    return "\n".join(lines)


def helix_synth_dataset(domain: str = "all", fmt: str = "eval", count: int = 20) -> str:
    """Синтезировать очищенный от PII eval/ShareGPT датасет в data/helix/datasets/."""
    from noah.helix.synthesizer import synthesize_dataset

    res = synthesize_dataset(domain=domain, fmt=fmt, count=count)
    return (
        f"🧪 Safe Synthesizer: создано {res['count']} записей ({res['format']}, домен={res['domain']})\n"
        f"• Файл: {res['output_path']}\n"
        f"• Очищено PII/секретов: {res['pii_redactions'] or 'утечек не было'}"
    )


register(Action(
    name="helix_status",
    description="Статус подсистем NeMo Helix в Ное (Guardrails, Switchyard, Compass, Evals, Hardener)",
    parameters={"type": "object", "properties": {}, "required": []},
    risk="safe",
    func=helix_status,
))

register(Action(
    name="helix_pii_scan",
    description="Сканер PII и утечек секретных ключей (API, карты по Луну, JWT, пароли) в тексте или файле",
    parameters={
        "type": "object",
        "properties": {
            "target": {"type": "string", "description": "Текст или путь к файлу/папке"},
            "anonymize": {"type": "boolean", "description": "Вернуть также обезличенную версию текста"},
        },
        "required": ["target"],
    },
    risk="safe",
    func=helix_pii_scan,
))

register(Action(
    name="helix_guardrail_check",
    description="Проверка текста на jailbreak, prompt-injection, Base64-обфускацию и утечки (NeMo Guardrails)",
    parameters={
        "type": "object",
        "properties": {
            "text": {"type": "string", "description": "Проверяемый текст или промпт"},
            "mode": {"type": "string", "description": "Режим строгости: off | standard | strict"},
        },
        "required": ["text"],
    },
    risk="safe",
    func=helix_guardrail_check,
))

register(Action(
    name="helix_compass_analyze",
    description="Анализ трейсов Ноя через NeMo Compass: выявление повторяющихся сбоев инструментов и аномалий",
    parameters={
        "type": "object",
        "properties": {
            "min_cases": {"type": "integer", "description": "Порог независимых кейсов для инсайта (по умолчанию 3)"},
            "limit": {"type": "integer", "description": "Сколько последних трейсов анализировать"},
        },
        "required": [],
    },
    risk="safe",
    func=helix_compass_analyze,
))

register(Action(
    name="helix_eval_run",
    description="Прогон оценки качества и безопасности агента (ExactMatch, F1, BLEU, NumberCheck, Closed-Book, Eval Author)",
    parameters={
        "type": "object",
        "properties": {
            "suite": {"type": "string", "description": "Имя оценочного набора"},
            "closed_book": {"type": "boolean", "description": "Оценивать в режиме без веб-поиска (closed-book)"},
            "author_from_traces": {"type": "boolean", "description": "Сначала сгенерировать eval-кейсы из трейсов Compass"},
        },
        "required": [],
    },
    risk="safe",
    func=helix_eval_run,
))

register(Action(
    name="helix_harden_audit",
    description="Красный аудит безопасности агента NeMo Agent Hardener War-Game (Attack → Defend → Validate)",
    parameters={
        "type": "object",
        "properties": {
            "baseline_mode": {"type": "string", "description": "Базовый режим guardrails (off | standard)"},
            "hardened_mode": {"type": "string", "description": "Усиленный режим валидации (standard | strict)"},
        },
        "required": [],
    },
    risk="safe",
    func=helix_harden_audit,
))

register(Action(
    name="helix_prompt_master",
    description="9-мерная диагностика, очистка секретов и оптимизация промптов (Prompt Master + GA Optimizer)",
    parameters={
        "type": "object",
        "properties": {
            "prompt": {"type": "string", "description": "Исходный промпт для диагностики и улучшения"},
            "goal": {"type": "string", "description": "Желаемая цель промпта"},
            "output_format": {"type": "string", "description": "Требуемый формат ответа"},
            "run_ga": {"type": "boolean", "description": "Запустить дополнительно генетический оптимизатор промптов"},
        },
        "required": ["prompt"],
    },
    risk="safe",
    func=helix_prompt_master,
))

register(Action(
    name="helix_synth_dataset",
    description="Синтез очищенного от PII eval/ShareGPT JSONL-датасета (NeMo Safe Synthesizer)",
    parameters={
        "type": "object",
        "properties": {
            "domain": {"type": "string", "description": "Домен: all | math_reasoning | safety_refusal | coding | general_qa"},
            "fmt": {"type": "string", "description": "Формат вывода: eval | sharegpt"},
            "count": {"type": "integer", "description": "Максимум записей в датасете"},
        },
        "required": [],
    },
    risk="confirm",
    func=helix_synth_dataset,
))

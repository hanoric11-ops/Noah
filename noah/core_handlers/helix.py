"""Feature handler for the helix bus messages."""
from __future__ import annotations

from collections.abc import Callable
from typing import Any


def handle_helix(
    core: Any,
    bus: Any,
    message: dict[str, Any],
    msg_type: str,
    *,
    app_data_dir: Callable[..., Any],
) -> None:
    """Handle this feature without importing the core facade."""
    if msg_type == "helix.action":
        act = str(message.get("action", "status") or "status").strip().lower()
        from noah.actions import helix as _hx_act
        if act == "status":
            msg_out = _hx_act.helix_status()
        elif act == "compass":
            msg_out = _hx_act.helix_compass_analyze(
                min_cases=int(message.get("min_cases") or 3),
                limit=int(message.get("limit") or 200),
            )
        elif act == "eval":
            msg_out = _hx_act.helix_eval_run(
                suite=str(message.get("suite") or "default"),
                closed_book=bool(message.get("closed_book", True)),
                author_from_traces=bool(message.get("author_from_traces", False)),
            )
        elif act == "author_eval":
            msg_out = _hx_act.helix_eval_run(
                suite="authored_from_traces",
                closed_book=True,
                author_from_traces=True,
            )
        elif act == "harden":
            msg_out = _hx_act.helix_harden_audit(
                baseline_mode=str(message.get("baseline_mode") or "off"),
                hardened_mode=str(message.get("hardened_mode") or "strict"),
            )
        elif act == "pii_scan":
            tgt = str(message.get("target") or "").strip()
            if not tgt:
                tgt = str(app_data_dir() / "journal.log")
            msg_out = _hx_act.helix_pii_scan(target=tgt, anonymize=bool(message.get("anonymize", True)))
        elif act == "guardrail":
            msg_out = _hx_act.helix_guardrail_check(
                text=str(message.get("text") or ""),
                mode=str(message.get("mode") or "strict"),
            )
        elif act == "prompt_master":
            raw_p = str(message.get("prompt") or "").strip() or "Отвечай точно и кратко на вопросы пользователя."
            msg_out = _hx_act.helix_prompt_master(
                prompt=raw_p,
                goal=str(message.get("goal") or ""),
                output_format=str(message.get("output_format") or ""),
                run_ga=bool(message.get("run_ga", False)),
            )
        elif act == "synth":
            msg_out = _hx_act.helix_synth_dataset(
                domain=str(message.get("domain") or "all"),
                fmt=str(message.get("fmt") or "eval"),
                count=int(message.get("count") or 20),
            )
        else:
            msg_out = _hx_act.helix_status()
        bus.send({"type": "helix.result", "ok": True, "action": act, "message": msg_out})
        return

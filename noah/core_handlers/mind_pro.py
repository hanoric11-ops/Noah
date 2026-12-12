"""Feature handler for the mind pro bus messages."""
from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any


def handle_mind_pro(
    core: Any,
    bus: Any,
    message: dict[str, Any],
    msg_type: str,
    *,
    core_info_payload: Callable[..., Any],
) -> None:
    """Handle this feature without importing the core facade."""
    if msg_type == "mind_pro.action":
        act = str(message.get("action", "status") or "status").strip().lower()
        from noah.actions.brain import (
            brain_adaptive_status,
            brain_finetune_check,
            brain_finetune_run,
            brain_release_vram,
        )
        from noah.actions.code_review import code_review_gate
        msg_out = ""
        mp_ok = True
        mp_extra: dict = {}
        if act == "status":
            msg_out = brain_adaptive_status() + "\n\n" + brain_finetune_check()
        elif act == "release_vram":
            msg_out = brain_release_vram()
        elif act == "unlimited_toggle":
            val = bool(message.get("unlimited", False))
            from noah.config import load as _cload, save as _csave
            cfg = _cload()
            cfg.setdefault("brains", {})["unlimited_heavy_mode"] = val
            _csave(cfg)
            core.reload_runtime_config()
            try:
                bus.send(core_info_payload(core))
            except Exception:
                pass
            msg_out = f"Безлимитный режим тяжёлых операций: {'ВКЛ' if val else 'ВЫКЛ'}."
        elif act == "finetune_prepare":
            from noah.mind.finetune import export_sft_dataset
            res_ft = export_sft_dataset(
                include_journal=bool(message.get("include_journal", True)),
                unlimited=bool(message.get("unlimited", False)),
            )
            mp_extra["script_path"] = str(res_ft.get("script_path") or "")
            mp_extra["dataset_path"] = str(res_ft.get("dataset_path") or "")
            msg_out = (
                f"Пакет дообучения подготовлен ({res_ft['format']}):\n"
                f"• Принято примеров: {res_ft['accepted']} из {res_ft['candidates']} "
                f"(отсечено DLP: {res_ft['dropped_dlp']}, коротких: {res_ft['dropped_short']})\n"
                f"• Датасет: {res_ft['dataset_path']}\n"
                f"• Скрипт: {res_ft['script_path']}\n"
                f"• Целевой GGUF: {res_ft['plan']['export_gguf']} (~{res_ft['plan']['est_peak_vram_gb']} ГБ VRAM)"
            )
        elif act == "finetune_launch":
            msg_out = brain_finetune_run(
                script_path=str(message.get("script_path", "") or ""),
                dry_run=bool(message.get("dry_run", False)),
            )
            mp_ok = not any(w in msg_out.lower() for w in ("не найден", "ошибка", "не удалось"))
        elif act == "code_review":
            p = str(message.get("path", "") or "").strip()
            use_llm = bool(message.get("use_llm", False))
            if not p:
                mp_ok = False
                msg_out = "Укажите путь к файлу для проверки."
            else:
                msg_out = code_review_gate(path=p, use_llm=use_llm)
                mp_ok = not any(w in msg_out.lower() for w in ("не найден", "ошибка"))
        elif act == "consolidate":
            if core._mind is None:
                mp_ok = False
                msg_out = "Разум недоступен."
            else:
                res = core._mind.mind_action("consolidate", use_brain=bool(message.get("use_brain", False)))
                msg_out = str(res.get("summary") or json.dumps(res, ensure_ascii=False, indent=2))
        elif act == "checkpoints":
            if core._mind is None:
                mp_ok = False
                msg_out = "Разум недоступен."
            else:
                cps = core._mind.evolution.list_checkpoints(limit=15)
                rec = core._mind.evolution.recovery.load()
                lines = [f"Чекпоинтов саморазвития: {len(cps)}"]
                for cp in cps[:10]:
                    lines.append(f"• {cp.get('id')} — {cp.get('label')} ({cp.get('created_iso')})")
                if rec:
                    lines.append(
                        f"\nВосстановление: pending={bool(rec.get('pending_verification'))}, "
                        f"last_recovered={rec.get('last_recovered_from') or 'нет'}"
                    )
                msg_out = "\n".join(lines)
        bus.send({"type": "mind_pro.result", "ok": mp_ok, "action": act, "message": msg_out, **mp_extra})
        return

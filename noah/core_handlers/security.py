"""Feature handler for the security bus messages."""
from __future__ import annotations

from pathlib import Path
from typing import Any


def handle_security(
    core: Any,
    bus: Any,
    message: dict[str, Any],
    msg_type: str,
) -> None:
    """Handle this feature without importing the core facade."""
    if msg_type == "security.action":
        act = str(message.get("action", "status") or "status").strip().lower()
        msg_out = ""
        sec_extra: dict = {}
        if act == "status":
            from noah.actions.sandbox import sandbox_status
            from noah.supervisor import (
                get_allowed_hosts,
                get_recent_whitelist_blocks,
                is_allow_all_safe_sites,
                is_auto_adapt_enabled,
                is_whitelist_locked,
                verify_whitelist_integrity,
            )
            _hosts = get_allowed_hosts()
            _wl = verify_whitelist_integrity()
            _blocks = get_recent_whitelist_blocks(5)
            _sup_txt = (
                f"Надзиратель: whitelist {'ЗАБЛОКИРОВАН (строгий режим)' if is_whitelist_locked() else 'активен'}, "
                f"автоадаптация={'ВКЛ' if is_auto_adapt_enabled() else 'ВЫКЛ'}, "
                f"свободный доступ к безопасным сайтам={'ВКЛ' if is_allow_all_safe_sites() else 'ВЫКЛ'}, "
                f"доменов={len(_hosts)} (база={_wl.get('base_count')}, "
                f"авто={_wl.get('auto_count')}, свои={_wl.get('extra_count')})."
            )
            if _blocks:
                _sup_txt += "\nНедавние блокировки сервисов:\n" + "\n".join(
                    f"  • {b.get('service') or b.get('host')} — {b.get('reason') or 'вне белого списка'}"
                    for b in _blocks
                )
            msg_out = _sup_txt + "\n\n" + sandbox_status()
        elif act == "external_links":
            from noah.supervisor import get_project_external_links
            ext = get_project_external_links()
            lines = [
                f"Внешние источники моделей и 3D-ассетов (всего: {ext['total']}, "
                f"все в белом списке: {'ДА' if ext['all_whitelisted'] else 'ЕСТЬ БЛОКИРОВКИ'}):",
                "",
                "── HuggingFace (LLM, Vision, речь и зеркала) ──",
            ]
            for it in ext.get("huggingface") or []:
                lines.append(f"  • {it['title']}: {it['url']}")
            lines.append("")
            lines.append("── GitHub (движки, код проекта и 3D-коллекции) ──")
            for it in ext.get("github") or []:
                lines.append(f"  • {it['title']}: {it['url']}")
            lines.append("")
            lines.append("── 3D-модели и Web3D-каталоги (аватары и сцены) ──")
            for it in ext.get("models_3d") or []:
                lines.append(f"  • {it['title']} — {it['url']} ({it.get('where', '')})")
            if ext.get("blocked"):
                lines.append("\nЗаблокированные URL:")
                for bu in ext["blocked"]:
                    lines.append(f"  ✖ {bu}")
            msg_out = "\n".join(lines)
            sec_extra["external_links"] = ext
        elif act in ("adapt_whitelist", "adapt"):
            from noah.supervisor import adapt_whitelist_from_config, get_recent_whitelist_blocks
            rep = adapt_whitelist_from_config(who="security_panel")
            lines = [str(rep.get("summary") or "")]
            for it in rep.get("added") or []:
                lines.append(f"  + {it.get('host')} ({it.get('reason')}, доверие {it.get('score')}/100)")
            for it in rep.get("rejected") or []:
                lines.append(f"  ✖ {it.get('host')} — отклонено ({it.get('reason')})")
            blocks = get_recent_whitelist_blocks(5)
            if blocks:
                lines.append("\nНедавние блокировки запросов:")
                for b in blocks:
                    lines.append(f"  • {b.get('service') or b.get('host')} — {b.get('reason') or 'вне белого списка'}")
            msg_out = "\n".join(lines)
        elif act == "audit":
            from noah.actions.security_audit import codebase_security_audit
            target_p = str(message.get("path", ".") or ".")
            msg_out = codebase_security_audit(path=target_p)
            try:
                from noah.artifacts import build_security_audit_artifact
                art_p = build_security_audit_artifact({
                    "title": f"Аудит безопасности ({target_p})",
                    "summary": msg_out,
                    "findings": [],
                })
                sec_extra["artifact_path"] = str(art_p)
            except Exception:
                pass
        elif act == "bug_hunters":
            from noah.actions.code_review import run_bug_hunters_dict
            target_p = str(message.get("path", ".") or ".")
            count = int(message.get("count") or 3)
            use_llm = bool(message.get("use_llm", False))
            rep = run_bug_hunters_dict(
                path=target_p,
                code=str(message.get("code", "") or ""),
                diff=str(message.get("diff", "") or ""),
                count=count,
                use_llm=use_llm,
                export_artifact=True,
            )
            msg_out = str(rep.get("summary") or "")
            if rep.get("artifact_path"):
                sec_extra["artifact_path"] = str(rep["artifact_path"])
            sec_extra["findings_count"] = len(rep.get("findings") or [])
        elif act == "audit_url":
            from noah.actions.security_audit import check_url
            u = str(message.get("url", "") or "").strip()
            msg_out = check_url(u) if u else "Укажите URL или домен для проверки."
        elif act == "audit_file":
            from noah.actions.security_audit import reverse_audit
            fp = str(message.get("path", "") or "").strip()
            msg_out = reverse_audit(fp) if fp else "Укажите путь к файлу для анализа."
        elif act == "leftovers_scan":
            from noah.actions.cleanup import cleanup_leftovers_scan, find_leftover_tails
            msg_out = cleanup_leftovers_scan()
            tails = find_leftover_tails()
            sec_extra["leftover_paths"] = [
                str(it.get("path")) for it in tails
                if it.get("kind") == "dir" and it.get("path")
            ]
            sec_extra["leftover_items"] = [
                dict(it) for it in tails if isinstance(it, dict)
            ]
        elif act == "leftovers_clean":
            from noah.actions.cleanup import cleanup_leftovers_clean
            _paths = [str(x) for x in (message.get("paths") or []) if str(x).strip()]
            msg_out = cleanup_leftovers_clean(_paths) if _paths else "Укажите пути хвостов для карантинной очистки."
            if _paths:
                sec_extra["cleaned_paths"] = [p for p in _paths if not Path(p).exists()]
        elif act == "os_backup":
            from noah.actions.system_os import os_backup
            msg_out = os_backup(action=str(message.get("sub", "list") or "list"))
        elif act == "game_saves":
            from noah.actions.game_saves import game_saves
            msg_out = game_saves(action=str(message.get("sub", "list") or "list"))
        bus.send({"type": "security.result", "ok": True, "action": act, "message": msg_out, **sec_extra})
        return

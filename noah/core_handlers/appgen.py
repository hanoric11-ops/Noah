"""Feature handler for the appgen bus messages."""
from __future__ import annotations

import os
from typing import Any


def handle_appgen(
    core: Any,
    bus: Any,
    message: dict[str, Any],
    msg_type: str,
) -> None:
    """Handle this feature without importing the core facade."""
    if msg_type == "appgen.action":
        act = str(message.get("action", "list") or "list").strip().lower()
        from noah.actions.appgen import (
            _app_kind,
            _apps_dir,
            _path as _appgen_path,
            _slug as _appgen_slug,
            appgen_autofix,
            appgen_branch,
            appgen_files,
            appgen_generate,
            appgen_logs,
            appgen_revision_diff,
            appgen_start,
            appgen_stop,
            appgen_style,
            appgen_suggest_name,
            ui_ux_design,
        )
        slug = str(message.get("slug", "") or "").strip()
        msg_out = ""
        res_ok = True
        extra: dict = {}

        def _collect_apps() -> list[dict]:
            ad = _apps_dir()
            out: list[dict] = []
            if os.path.isdir(ad):
                for s in sorted(os.listdir(ad)):
                    full = os.path.join(ad, s)
                    if os.path.isdir(full):
                        out.append({"slug": s, "kind": _app_kind(full)})
            return out

        if act == "list":
            apps = _collect_apps()
            extra["apps"] = apps
            msg_out = f"Приложений: {len(apps)}"
        elif act == "generate":
            def _prog(pct, note):
                bus.send({"type": "appgen.progress", "pct": pct, "note": note})
            raw_name = str(message.get("name", "") or "").strip()
            desc = str(message.get("description", "") or "").strip()
            chosen_name = raw_name or appgen_suggest_name(description=desc)
            chosen_slug = _appgen_slug(chosen_name)
            msg_out = appgen_generate(
                name=chosen_name,
                description=desc,
                kind=str(message.get("kind", "web") or "web"),
                template=str(message.get("template", "default") or "default"),
                design_query=str(message.get("design_query", "") or ""),
                theme=str(message.get("theme", "") or ""),
                progress_cb=_prog,
            )
            res_ok = not ("уже существует" in msg_out.lower() or "ошибка" in msg_out.lower() or "не удалось" in msg_out.lower())
            extra["slug"] = chosen_slug
            app_dir = _appgen_path(chosen_slug)
            extra["app_dir"] = app_dir
            idx_file = os.path.join(app_dir, "index.html")
            if os.path.isfile(idx_file):
                extra["entry_file"] = idx_file
            extra["apps"] = _collect_apps()
        elif act in ("files", "start", "preview", "stop", "logs", "autofix", "branch", "style", "revision_diff") and not slug:
            res_ok = False
            msg_out = "Выберите приложение из списка или введите его имя."
        elif act == "files":
            msg_out = appgen_files(slug)
        elif act == "revision_diff":
            version = message.get("version", 0)
            if type(version) is not int or version < 0:
                res_ok = False
                msg_out = "Укажите неотрицательный номер ревизии (0 — последняя)."
            else:
                msg_out = appgen_revision_diff(slug, version)
        elif act in ("start", "preview"):
            res = appgen_start(slug, static_only=act == "preview")
            res_ok = bool(res.get("ok", True))
            msg_out = str(res.get("message") or "")
            extra["url"] = res.get("url", "")
            extra["slug"] = res.get("slug", slug)
        elif act == "stop":
            msg_out = appgen_stop(slug)
        elif act == "logs":
            msg_out = appgen_logs(slug)
        elif act == "autofix":
            msg_out = appgen_autofix(slug, error_log=str(message.get("error_log", "") or ""))
        elif act == "branch":
            msg_out = appgen_branch(
                slug,
                action=str(message.get("sub", "list") or "list"),
                branch=str(message.get("branch", "variant-1") or "variant-1"),
                theme=str(message.get("theme", "") or ""),
            )
        elif act == "style":
            msg_out = appgen_style(
                slug,
                theme=str(message.get("theme", "ocean") or "ocean"),
                design_query=str(message.get("design_query", "") or ""),
            )
        elif act == "ui_ux_design":
            msg_out = ui_ux_design(
                action=str(message.get("sub", "design_system") or "design_system"),
                query=str(message.get("design_query", "") or message.get("description", "") or "modern dark SaaS dashboard"),
                project_name=str(message.get("name", "") or "NoahApp"),
                domain=str(message.get("domain", "") or ""),
                stack=str(message.get("stack", "") or ""),
            )
        bus.send({"type": "appgen.result", "ok": res_ok, "action": act, "message": msg_out, **extra})
        return

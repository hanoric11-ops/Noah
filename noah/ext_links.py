"""Перенесено verbatim из noah.supervisor (разрыв импортного цикла)."""
from __future__ import annotations
from noah.supervisor import is_host_allowed

def get_project_external_links() -> dict:
    """Сводная карта проверенных внешних ссылок проекта: HuggingFace, GitHub и 3D-модели."""
    hf_links: list[dict] = []
    gh_links: list[dict] = []
    d3_links: list[dict] = []
    try:
        from noah.modelstore import get_external_model_links
        ms = get_external_model_links()
        hf_links = list(ms.get("huggingface") or [])
        gh_links = list(ms.get("github") or [])
    except Exception:
        pass
    try:
        from noah.ui.avatar_lib import get_3d_source_links
        d3_links = list(get_3d_source_links() or [])
    except Exception:
        pass
    all_links = hf_links + gh_links + d3_links
    blocked = [
        item["url"]
        for item in all_links
        if item.get("url") and not is_host_allowed(item["url"])
    ]
    return {
        "huggingface": hf_links,
        "github": gh_links,
        "models_3d": d3_links,
        "total": len(all_links),
        "blocked": blocked,
        "all_whitelisted": len(blocked) == 0,
    }

"""Ranking for Aurora's local, navigation-only search."""
from noah.ui.settings_search import catalog_search_text, settings_match


def match_score(query: str, title: str, *aliases: str) -> int:
    q = catalog_search_text(query.strip())
    if not q:
        return 0
    label = catalog_search_text(title)
    if q == label:
        return 4
    if label.startswith(q):
        return 3
    if q in label or settings_match(q, label):
        return 2
    if any(q in catalog_search_text(alias) for alias in aliases) or settings_match(
        q, *(catalog_search_text(alias) for alias in aliases)
    ):
        return 1
    return 0


SEARCH_SCOPES = {">": "workflow", "#": "page", "@": "session", "!": "action"}


def split_scope(query: str) -> tuple[str | None, str]:
    """An optional leading symbol narrows the list, including empty queries."""
    text = query.strip()
    if text and text[0] in SEARCH_SCOPES:
        return SEARCH_SCOPES[text[0]], text[1:].strip()
    return None, text

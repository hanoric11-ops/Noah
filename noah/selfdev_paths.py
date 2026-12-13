"""Canonical paths accepted by proposal-only self-development."""
PROTECTED_SELFDEV_PATHS = frozenset({
    "noah/supervisor.py",
    "noah/supervisor_worker.py",
})


def normalise_selfdev_path(value: object) -> str:
    """Return a safe slash-separated relative path, without dot aliases."""
    raw = str(value or "").replace("\\", "/")
    if not raw or raw.startswith("/") or "\x00" in raw or ":" in raw:
        raise ValueError("invalid self-development path")
    parts = raw.split("/")
    if any(part == ".." for part in parts):
        raise ValueError("self-development path escapes its root")
    normalised = "/".join(part for part in parts if part not in ("", "."))
    if not normalised:
        raise ValueError("empty self-development path")
    return normalised


def is_protected_selfdev_path(value: object) -> bool:
    """Check protected targets after canonicalising separators and dot segments."""
    return normalise_selfdev_path(value).casefold() in PROTECTED_SELFDEV_PATHS

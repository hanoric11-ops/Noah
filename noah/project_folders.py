"""Validate saved folder paths without resolving them against the app's cwd."""
from pathlib import Path


def project_folder_path(raw: object) -> str | None:
    if not isinstance(raw, str) or not raw.strip():
        return None
    try:
        path = Path(raw.strip()).expanduser()
        return str(path) if path.is_absolute() and path.is_dir() else None
    except (OSError, RuntimeError, ValueError):
        return None

"""Canonical paths accepted by proposal-only self-development."""
from __future__ import annotations

from pathlib import Path

PROTECTED_SELFDEV_PATHS = frozenset({
    "noah/supervisor.py",
    "noah/supervisor_worker.py",
})


class AliasVerificationError(PermissionError):
    """Raised when the filesystem prevents a trustworthy alias check."""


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


def resolve_selfdev_target(
    root: str | Path,
    value: object,
    *,
    protected_root: str | Path | None = None,
) -> tuple[Path, str]:
    """Resolve an allowed patch target and reject symlink/hardlink aliases.

    A lexical path can look harmless while resolving to a protected supervisor
    file. Reject such aliases before any reads or writes, and ensure the final
    target remains inside the supplied root.
    """
    rel = normalise_selfdev_path(value)
    root_path = Path(root).resolve()
    protected_root_path = Path(protected_root or root_path).resolve()
    try:
        target = (root_path / rel).resolve()
    except (OSError, RuntimeError) as exc:
        raise AliasVerificationError(
            f"Cannot verify whether {rel} stays inside its trusted root"
        ) from exc
    if not target.is_relative_to(root_path):
        raise ValueError("self-development path escapes its root")

    resolved_rel = normalise_selfdev_path(target.relative_to(root_path).as_posix())
    if is_protected_selfdev_path(resolved_rel):
        raise PermissionError(
            f"File {resolved_rel} is protected by the supervisor policy"
        )
    if resolved_rel.casefold() != rel.casefold():
        raise ValueError("self-development paths may not traverse symlinks")

    for protected_rel in PROTECTED_SELFDEV_PATHS:
        try:
            protected = (protected_root_path / protected_rel).resolve()
            aliases_protected = target.samefile(protected)
        except FileNotFoundError:
            continue
        except OSError as exc:
            raise AliasVerificationError(
                f"Cannot verify whether {rel} aliases protected file {protected_rel}"
            ) from exc
        if aliases_protected:
            raise PermissionError(
                f"File {rel} aliases protected file {protected_rel}"
            )
    return target, rel

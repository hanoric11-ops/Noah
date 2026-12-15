"""Utilities for source-level audits of the composed desktop panel."""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
UI_DIR = ROOT / "noah" / "ui"


def panel_implementation_source() -> str:
    """Return facade, shared components, and all mixin source for static audits."""
    files = [UI_DIR / "panel.py"]
    files.extend(sorted(p for p in UI_DIR.glob("panel_*.py") if p.name != "panel.py"))
    return "\n\n".join(p.read_text(encoding="utf-8") for p in files)

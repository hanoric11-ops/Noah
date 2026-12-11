"""Feature-specific bus handler extracted from the core dispatcher."""
from __future__ import annotations

from typing import Any


def handle_clipboard(core: Any, bus: Any, message: dict) -> None:
    """Handle one feature message while preserving the existing bus contract."""
    msg_type = str(message.get("type", ""))
    if msg_type == "clip.copied":
        txt = str(message.get("text", "") or "")
        if txt and core._cliplog_path:
            try:
                from noah.cliplog import ClipStore
                st = ClipStore(str(core._cliplog_path))
                try:
                    st.add(txt)
                finally:
                    st.close()
            except Exception:
                pass
        return

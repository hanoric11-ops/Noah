"""build_log.md — структурированный трекер саморазвития Ноя (§5, адаптация Sutando).

Единый append-only snapshot: что СДЕЛАНО, что В РАБОТЕ, что СЛЕДУЕТ.
Проактивный цикл саморазвития читает "next", работает, помечает done.

Формат build_log.md:
    # Build log Ноя
    ## Done
    - [ts] <item> — <результат/комментарий>
    ## In-flight
    - [ts] <item> — <кто/что>
    ## Next
    - <item> (приоритет)

workflow:
    bl = BuildLog()
    bl.next("добавить функцию X")     # в Next
    bl.start("добавить функцию X")    # In-flight
    bl.done("добавить функцию X", "готово")  # Done, удаляем из Next
    bl.snapshot()                      # текущий snapshot
"""
from __future__ import annotations

import time
from pathlib import Path


def build_log_path(data_dir: str | Path | None = None) -> Path:
    from noah import DATA_DIR
    base = Path(data_dir) if data_dir else Path(DATA_DIR)
    return base / "workspace" / "build_log.md"


class BuildLog:
    """Управление build_log.md (append-only, done/in-flight/next)."""

    def __init__(self, data_dir: str | Path | None = None) -> None:
        self.path = build_log_path(data_dir)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if not self.path.exists():
            self._write_header()

    def _read(self) -> str:
        try:
            return self.path.read_text(encoding="utf-8")
        except Exception:
            return ""

    def _write_header(self) -> None:
        self.path.write_text(
            "# Build log Ноя\n\n"
            "Append-only трекер саморазвития: что сделано, в работе, следующее.\n"
            "## Done\n\n## In-flight\n\n## Next\n", encoding="utf-8")

    def _sections(self) -> dict[str, list[str]]:
        """Разбить текущий файл на sections -> строки."""
        content = self._read()
        secs: dict[str, list[str]] = {"Done": [], "In-flight": [], "Next": []}
        current = None
        for line in content.splitlines():
            if line.startswith("## "):
                name = line[3:].strip()
                if name in secs:
                    current = name
                else:
                    current = None
                continue
            if current and line.strip().startswith("- ") and line.strip():
                secs[current].append(line.strip()[2:].strip())
        return secs

    def _rewrite(self, secs: dict[str, list[str]]) -> None:
        out = ["# Build log Ноя",
               "",
               "Append-only трекер саморазвития: что сделано, в работе, следующее.",
               ""]
        for name in ("Done", "In-flight", "Next"):
            out.append(f"## {name}\n")
            for item in secs.get(name, []):
                out.append(f"- {item}")
            out.append("")
        self.path.write_text("\n".join(out).rstrip() + "\n", encoding="utf-8")

    def _ts(self) -> str:
        return time.strftime("%Y-%m-%d %H:%M")

    # --------------------------------------------------------------- действия
    def next(self, item: str) -> None:
        """Добавить задачу в Next."""
        item = str(item or "").strip()
        if not item:
            return
        secs = self._sections()
        if item not in secs["Next"]:
            secs["Next"].append(item)
        self._rewrite(secs)

    def start(self, item: str) -> None:
        """Переместить задачу из Next в In-flight."""
        item = str(item or "").strip()
        secs = self._sections()
        if item in secs["Next"]:
            secs["Next"] = [x for x in secs["Next"] if x != item]
        if item not in secs["In-flight"]:
            secs["In-flight"].append(f"[{self._ts()}] {item}")
        self._rewrite(secs)

    def _strip_ts(self, x: str) -> str:
        """Убрать префикс времени [ts] для сравнения."""
        if x.startswith("[") and "] " in x:
            return x.split("] ", 1)[1]
        return x

    def _remove_item(self, secs: dict, item: str) -> None:
        """Удалить задачу из списка (с учётом [ts]-префикса)."""
        item = str(item or "").strip()
        secs["Next"] = [x for x in secs["Next"]
                        if self._strip_ts(x) != item]
        secs["In-flight"] = [x for x in secs["In-flight"]
                             if self._strip_ts(x) != item]

    def done(self, item: str, note: str = "") -> None:
        """Завершить задачу: переместить в Done."""
        item = str(item or "").strip()
        secs = self._sections()
        self._remove_item(secs, item)
        label = f"[{self._ts()}] {item}"
        if note:
            label += f" — {note}"
        secs["Done"].append(label)
        self._rewrite(secs)

    def drop(self, item: str) -> None:
        """Удалить задачу (из Next/In-flight)."""
        secs = self._sections()
        self._remove_item(secs, item)
        self._rewrite(secs)

    # --------------------------------------------------------------- просмотр
    def snapshot(self) -> dict:
        secs = self._sections()
        return {
            "done": secs["Done"],
            "in_flight": secs["In-flight"],
            "next": secs["Next"],
        }

    def next_item(self) -> str | None:
        """Следующая задача (первая в Next) для проактивного цикла."""
        secs = self._sections()
        if secs["Next"]:
            return secs["Next"][0]
        return None

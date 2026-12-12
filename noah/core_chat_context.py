"""Conversation history and attachment context construction."""
from __future__ import annotations

from collections.abc import Callable
from typing import Any


def get_context_messages(raw_msgs) -> list[dict]:
    """Преобразует сырые сообщения в формат контекста для модели."""
    result = []
    for msg in raw_msgs:
        role = msg.get("role", "user")
        content = msg.get("content", "")
        if isinstance(content, list):
            content = "".join(
                (item["text"] if isinstance(item, dict) else str(item))
                for item in content
                if isinstance(item, dict) or isinstance(item, str)
            )
        result.append({"role": role, "content": content})
    return result


def summarize_history(msgs: list[dict]) -> str:
    """Сжатие старой истории диалога в compact блок для контекста."""
    if not msgs:
        return ""
    try:
        from noah.context_manager import summarize_turns
        return summarize_turns(msgs, max_lines=30, max_chars=1800)
    except Exception:
        lines = ["Сжатый итог предыдущего диалога (детали — в долговременной памяти Ной):"]
        max_lines = 30
        for i, m in enumerate(msgs):
            if i >= max_lines:
                remaining = len(msgs) - i
                lines.append(f"- … и ещё {remaining} предыдущих сообщений (в долговременной памяти)")
                break
            role = m.get("role", "?")
            content = str(m.get("content", "")).strip()
            first = content[:60].replace("\n", " ")
            if len(content) > 60:
                first += "…"
            label = "пользователь" if role == "user" else "Ной"
            lines.append(f"- {label}: {first}")
        return "\n".join(lines)


def extract_attachments_context(
    core: Any,
    attachments: list | None,
    question: str = "",
    *,
    path_class: Any,
    app_data_dir: Callable[..., Any],
) -> tuple[str, list[str]]:
    """Прочитать прикреплённые в чате файлы (текст/офис/код/изображения)."""
    self = core
    Path = path_class
    if not attachments:
        return "", []
    blocks: list[str] = []
    labels: list[str] = []
    img_exts = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif"}
    text_exts = {
        ".txt", ".md", ".csv", ".tsv", ".json", ".yaml", ".yml", ".xml",
        ".html", ".htm", ".css", ".js", ".ts", ".jsx", ".tsx", ".py",
        ".java", ".c", ".cpp", ".h", ".cs", ".go", ".rs", ".sql",
        ".ini", ".cfg", ".conf", ".toml", ".log", ".bat", ".sh", ".ps1",
    }
    office_exts = {".docx", ".xlsx", ".xlsm", ".pptx", ".pdf"}
    for raw in list(attachments)[:6]:
        if isinstance(raw, dict):
            p_str = str(raw.get("path") or "").strip()
            name = str(raw.get("name") or (Path(p_str).name if p_str else "файл"))
        else:
            p_str = str(raw or "").strip()
            name = Path(p_str).name if p_str else "файл"
        if not p_str:
            continue
        p = Path(p_str).expanduser()
        labels.append(name)
        if not p.is_file():
            blocks.append(f"Вложение «{name}»: файл не найден ({p_str}).")
            continue
        ext = p.suffix.lower()
        try:
            file_size = int(p.stat().st_size)
        except Exception:
            file_size = 0
        if ext in img_exts:
            try:
                from noah.screensense import ScreenWatcher
                watcher = getattr(self, "_screenwatcher", None) or ScreenWatcher(self._config, app_data_dir())
                desc = watcher.describe_image(p, question=question)
            except Exception as exc:
                desc = f"Не удалось проанализировать изображение: {exc}"
            blocks.append(f"Вложенное изображение «{name}» ({p}):\n{desc}")
        elif ext in office_exts:
            try:
                from noah.actions.office import read_office
                txt = str(read_office(str(p), max_chars=9000) or "")
            except Exception as exc:
                txt = f"Не удалось прочитать документ: {exc}"
            blocks.append(f"Содержимое документа «{name}» ({p}):\n{txt[:9000]}")
        elif ext in text_exts or file_size <= 512_000:
            try:
                with p.open("rb") as fh:
                    raw_head = fh.read(65_536)
            except Exception:
                raw_head = b""
            is_binary = False
            if ext not in text_exts and raw_head:
                head_probe = raw_head[:2048]
                if b"\x00" in raw_head[:4096]:
                    is_binary = True
                else:
                    ctrl_cnt = sum(1 for b in head_probe if b < 32 and b not in (9, 10, 13))
                    if head_probe and (ctrl_cnt / len(head_probe)) > 0.10:
                        is_binary = True
            if is_binary:
                blocks.append(f"Вложен бинарный файл «{name}» ({p}, {file_size} байт).")
                continue
            txt = ""
            for enc in ("utf-8", "utf-8-sig", "cp1251", "latin-1"):
                try:
                    txt = raw_head.decode(enc)
                    break
                except Exception:
                    continue
            if txt:
                blocks.append(f"Содержимое файла «{name}» ({p}):\n{txt[:9000]}")
            else:
                blocks.append(f"Вложен бинарный файл «{name}» ({p}, {file_size} байт).")
        else:
            blocks.append(f"Вложен крупный файл «{name}» ({p}, {file_size} байт).")
    return "\n\n".join(blocks), labels

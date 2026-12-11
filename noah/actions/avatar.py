"""Действия Ной: управление аватарами (встроенные 3D-персонажи + Grab3D + свои 3D-модели).

  • avatar_add_file    — загрузить локальный файл модели (vrm/glb/gltf/obj/fbx);
  • avatar_add_folder  — найти модели в папке и добавить все;
  • avatar_list        — библиотека + свои модели со статусом (3D/скелет/спрайты);
  • avatar_select      — активировать модель (библиотека или свою);
  • avatar_remove      — удалить свою модель;
  • avatar_render      — сгенерировать 2D-спрайты для модели.

Встроенные 3D-персонажи (CC0 / VRM 1.0) — «android», «aria-3d», «seed-san», «cat-cc0», «dragon-cc0»;
плюс опциональные онлайн-модели (VRoid Samples, Quaternius, 39 моделей Grab3D CC0 — скачиваются по выбору пользователя) и свои локальные 3D-файлы.
"""
from noah.actions.registry import Action, register


def avatar_list() -> str:
    """Библиотека и свои модели аватаров (safe)."""
    from noah.ui import avatar_lib as alib
    lines = ["Библиотека аватаров:"]
    for m in alib.list_models():
        style = m["style"]
        if alib.is_builtin(style):
            ready = "✓ готов (встроенный 3D/2D персонаж)"
        elif alib.model_ready(style):
            rig = "скелет" if alib.model_has_skeleton(style) else "авто-риг 3D"
            ready = f"✓ готов (3D · {rig})"
        elif alib.style_ready(style):
            ready = "✓ готов (спрайты/портрет)"
        else:
            ready = "требует установки"
        src_url = str(m.get("source_url") or m.get("opensource_url") or m.get("page") or m.get("url") or "").strip()
        src_note = f" [{src_url}]" if src_url else ""
        lines.append(f"  · {m['name']} ({style}) — {ready}{src_note}")
    custom = alib.list_custom()
    if custom:
        lines.append("Свои модели:")
        for style, info in sorted(custom.items()):
            fmt = str(info.get("format") or "").lower()
            if fmt == "vrm":
                tag = "✓ готов (Web3D VRM)"
            elif info.get("ready"):
                tag = "✓ готов"
            elif fmt in ("glb", "gltf", "obj"):
                tag = "готов для Web3D (для 2D-режима можно avatar_render)"
            else:
                tag = "спрайты не готовы"
            lines.append(f"  · {style} ({info['format']}, "
                         f"{info['size'] // 1024} КБ) — {tag}")
    else:
        lines.append("Свои модели: не добавлены (загрузите файл или укажите папку)")
    sources = alib.get_3d_source_links()
    if sources:
        lines.append("\nПроверенные источники 3D-моделей проекта:")
        for s in sources:
            lines.append(f"  · {s['title']}: {s['url']} ({s['where']})")
    return "\n".join(lines)


def avatar_add_file(path: str) -> str:
    """Загрузить локальную модель аватара из файла (confirm)."""
    from noah.ui import avatar_lib as alib
    try:
        entry = alib.register_custom(path)
    except RuntimeError as e:
        return f"Не удалось добавить модель: {e}"
    fmt = str(entry.get("format") or "").lower()
    if fmt == "vrm" or (fmt in ("glb", "gltf", "obj") and alib.is_valid_3d_geometry_file(entry.get("path"))):
        hint = "Модель готова для Web3D — активируйте через avatar_select."
    else:
        hint = "Сгенерируйте спрайты (avatar_render) и активируйте (avatar_select)."
    return (f"Модель {entry['style']} ({entry['format']}, "
            f"{entry['size'] // 1024} КБ) добавлена. {hint}")


def avatar_add_folder(folder: str) -> str:
    """Найти модели в папке и добавить все (confirm)."""
    from noah.ui import avatar_lib as alib
    try:
        added = alib.scan_folder(folder)
    except RuntimeError as e:
        return f"Не удалось добавить модели: {e}"
    if not added:
        return f"В папке {folder} моделей (glb/gltf/obj/fbx) не найдено"
    names = ", ".join(a["style"] for a in added)
    return f"Добавлено моделей: {names}. Активируйте нужную (avatar_select)."


def avatar_select(style: str, install: bool = False) -> str:
    """Активировать модель аватара (при install=True скачивает онлайн-модель)."""
    from noah.ui import avatar_lib as alib
    st = str(style or "").strip()
    if install and not alib.is_builtin(st) and not alib.model_ready(st):
        if st in alib.ONLINE_OPENSOURCE_MODELS or alib.is_grab3d_style(st):
            try:
                alib.download_model(st)
            except Exception as exc:
                return f"Не удалось скачать модель «{st}»: {exc}"
    if not alib.set_active(st):
        if st in alib.ONLINE_OPENSOURCE_MODELS or alib.is_grab3d_style(st):
            return (f"Модель «{st}» ещё не скачана — нажмите «Скачать 3D и выбрать» "
                    "в Студии персонажа или вызовите avatar_select с install=True.")
        return (f"Не удалось активировать «{st}» — модель или спрайты "
                "ещё не готовы (сначала avatar_render).")
    return f"Аватар «{st}» активирован."


def avatar_remove(style: str) -> str:
    """Удалить свою модель (confirm)."""
    from noah.ui import avatar_lib as alib
    if not alib.remove_custom(style):
        return f"Модель «{style}» не найдена среди своих моделей"
    return f"Модель «{style}» удалена."


def avatar_render(style: str) -> str:
    """Сгенерировать спрайты для модели (confirm — тяжёлая операция)."""
    from noah.ui import avatar_lib as alib
    if style == "samurai":
        # Самурай — шаблон библиотеки: render по умолчанию
        from noah.ui import render_sprites
        created = render_sprites.render(style=style)
        ok = alib.sprites_ready(style)
        return (f"Готово: {len(created)} спрайтов" if ok
                else "Спрайты не созданы — нужны trimesh/Pillow")
    if alib.custom_path(style) is None:
        return f"Модель «{style}» не зарегистрирована"
    if alib.render_custom(style):
        return f"Спрайты для «{style}» готовы — можно активировать."
    return (f"Спрайты для «{style}» не созданы — нужны trimesh/Pillow "
            "(pip install trimesh Pillow) или модель некорректна.")


register(Action(
    name="avatar_list",
    description="Список аватаров: библиотека и свои модели.",
    parameters={"type": "object", "properties": {}},
    risk="safe",
    func=avatar_list,
))

register(Action(
    name="avatar_add_file",
    description="Загрузить локальный файл модели аватара.",
    parameters={
        "type": "object",
        "properties": {"path": {"type": "string",
                                "description": "Путь к файлу (glb/gltf/obj/fbx)."}},
        "required": ["path"],
    },
    risk="confirm",
    func=avatar_add_file,
))

register(Action(
    name="avatar_add_folder",
    description="Найти модели аватаров в папке и добавить все.",
    parameters={
        "type": "object",
        "properties": {"folder": {"type": "string", "description": "Путь к папке."}},
        "required": ["folder"],
    },
    risk="confirm",
    func=avatar_add_folder,
))

register(Action(
    name="avatar_select",
    description="Активировать модель аватара (библиотека или свою); с install=True скачивает онлайн-модель.",
    parameters={
        "type": "object",
        "properties": {
            "style": {"type": "string", "description": "Имя стиля."},
            "install": {"type": "boolean", "description": "Скачать онлайн-модель при отсутствии локально."},
        },
        "required": ["style"],
    },
    risk="confirm",
    func=avatar_select,
))

register(Action(
    name="avatar_remove",
    description="Удалить свою модель аватара.",
    parameters={
        "type": "object",
        "properties": {"style": {"type": "string", "description": "Имя стиля."}},
        "required": ["style"],
    },
    risk="confirm",
    func=avatar_remove,
))

register(Action(
    name="avatar_render",
    description="Сгенерировать спрайты для модели аватара.",
    parameters={
        "type": "object",
        "properties": {"style": {"type": "string", "description": "Имя стиля."}},
        "required": ["style"],
    },
    risk="confirm",
    func=avatar_render,
))

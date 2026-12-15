"""Действия Ноя для мессенджер-шлюза и A2A-протокола (Этапы 2 и 5)."""
from __future__ import annotations

import json

from noah.actions.registry import Action, register
from noah.gateway import get_gateway, send_a2a_task


def gateway_status() -> str:
    """Показать состояние шлюза каналов и rate-limiter (safe)."""
    st = get_gateway().status()
    rl = st.get("rate_limiter") or {}
    channels = st.get("channels") or {}
    ch_line = ", ".join(f"{k}: {v}" for k, v in sorted(channels.items())) or "пока пусто"
    return (
        "Шлюз Ноя:\n"
        f"• Обработано сообщений: {st.get('total_dispatched', 0)} (каналы: {ch_line})\n"
        f"• Блокировок rate-limit: {st.get('blocked_rate_limit', 0)}, DLP: {st.get('blocked_dlp', 0)}\n"
        f"• Лимиты (окно {rl.get('window_s', 60)} с): {rl.get('limits', {})}"
    )


def gateway_dispatch(
    channel: str,
    sender_id: str,
    text: str,
    profile: str = "",
) -> str:
    """Прогнать входящее сообщение канала через изоляцию и лимиты шлюза (confirm)."""
    res = get_gateway().dispatch_incoming(
        channel=channel,
        sender_id=sender_id,
        text=text,
        profile=profile,
    )
    status = "ОК" if res.get("ok") else f"БЛОК ({res.get('reason')})"
    return (
        f"Шлюз [{status}] — канал={res.get('channel')}, tier={res.get('tier')}, "
        f"профиль={res.get('profile', '—')}\n{res.get('reply', '')}"
    )


def a2a_send(
    url: str,
    task: str,
    from_node: str = "noah-local",
    kind: str = "task.request",
) -> str:
    """Отправить подписанную HMAC A2A-задачу на разрешённый узел Ноя (confirm)."""
    ok, msg, body = send_a2a_task(
        url=url,
        payload={"task": str(task or "").strip()},
        from_node=from_node,
        kind=kind,
    )
    if not ok:
        return f"A2A отказ: {msg}"
    preview = json.dumps(body, ensure_ascii=False)[:300]
    return f"{msg}\nОтвет узла: {preview}"


register(Action(
    name="gateway_status",
    description="Показать статус мультипользовательского шлюза каналов, лимиты и блокировки.",
    parameters={"type": "object", "properties": {}},
    risk="safe",
    func=gateway_status,
))

register(Action(
    name="gateway_dispatch",
    description="Проверить и маршрутизировать сообщение внешнего канала (Telegram/Discord/A2A) через изоляцию.",
    parameters={
        "type": "object",
        "properties": {
            "channel": {"type": "string", "description": "Канал: telegram, discord, a2a, external"},
            "sender_id": {"type": "string", "description": "Идентификатор отправителя"},
            "text": {"type": "string", "description": "Текст входящего сообщения"},
            "profile": {"type": "string", "description": "Опциональный профиль (не повышает права)"},
        },
        "required": ["channel", "sender_id", "text"],
    },
    risk="confirm",
    func=gateway_dispatch,
))

register(Action(
    name="a2a_send",
    description="Отправить подписанный HMAC-SHA256 конверт A2A на локальный или разрешённый узел Ноя.",
    parameters={
        "type": "object",
        "properties": {
            "url": {"type": "string", "description": "URL узла Ноя (localhost/127.0.0.1 или ALLOWED_HOSTS)"},
            "task": {"type": "string", "description": "Текст задачи/сообщения для узла"},
            "from_node": {"type": "string", "description": "Имя текущего узла", "default": "noah-local"},
            "kind": {"type": "string", "description": "Тип конверта: task.request или ping", "default": "task.request"},
        },
        "required": ["url", "task"],
    },
    risk="confirm",
    func=a2a_send,
))


def exo_status() -> str:
    """Показать состояние настроенных узлов LAN-кластера exo (safe)."""
    from noah.exo_cluster import probe_exo_cluster

    st = probe_exo_cluster()
    if not st.get("enabled", True):
        return "exo LAN-кластер выключен (brains.exo.enabled=false); сетевые узлы не опрашивались."
    lines = [f"exo LAN-кластер: онлайн {st['online']} из {st['total']} узлов."]
    for n in st["nodes"]:
        state = f"онлайн (модели: {', '.join(n['models']) or '—'})" if n["online"] else f"офлайн ({n['error']})"
        lines.append(f"• {n['node']}: {state}")
    return "\n".join(lines)


def exo_dispatch(prompt: str, node: str = "", model: str = "") -> str:
    """Отправить запрос на узел LAN-кластера exo с DLP-проверкой (confirm)."""
    from noah.exo_cluster import dispatch_exo_task

    _ok, msg = dispatch_exo_task(prompt=prompt, node=node, model=model)
    return msg


register(Action(
    name="exo_status",
    description="Проверить доступность настроенных локальных/LAN узлов распределённого вывода exo.",
    parameters={"type": "object", "properties": {}, "required": []},
    risk="safe",
    func=exo_status,
))

register(Action(
    name="exo_dispatch",
    description="Отправить задачу в локальный/LAN кластер exo через DLP-фильтр (требует подтверждения).",
    parameters={
        "type": "object",
        "properties": {
            "prompt": {"type": "string", "description": "Текст задачи для узла кластера."},
            "node": {"type": "string", "description": "URL узла exo (опционально).", "default": ""},
            "model": {"type": "string", "description": "ID модели на узле exo (опционально).", "default": ""},
        },
        "required": ["prompt"],
    },
    risk="confirm",
    func=exo_dispatch,
))


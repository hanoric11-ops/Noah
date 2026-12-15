"""Опциональный LAN-кластер вывода exo для Ноя.

Позволяет распределять тяжёлые OpenAI-совместимые запросы по явно заданным
локальным/LAN узлам (``brains.exo.nodes`` в ``config.json``, по умолчанию
``http://127.0.0.1:52415``).

Безопасность:
  • никогда не сканирует локальную сеть вслепую;
  • разрешает только localhost / private RFC1918 LAN узлы или хосты из
    белого списка ``supervisor.is_host_allowed``;
  • любой исходящий промпт проверяется через ``supervisor.inspect_outgoing_text``
    и маскируется через ``redact_sensitive_text``.
"""
from __future__ import annotations

import ipaddress
import urllib.parse

from noah.config import load as load_config
from noah.gateway import redact_sensitive_text
from noah.supervisor import inspect_outgoing_text, is_host_allowed

EXO_DEFAULT_PORT = 52415
DEFAULT_EXO_NODES = (f"http://127.0.0.1:{EXO_DEFAULT_PORT}",)


def is_safe_exo_url(url: str) -> bool:
    """Разрешать только http/https к localhost, private LAN IP или ALLOWED_HOSTS."""
    try:
        parsed = urllib.parse.urlparse(str(url or "").strip())
    except Exception:
        return False
    if (
        parsed.scheme not in ("http", "https")
        or not parsed.hostname
        or parsed.username is not None
        or parsed.password is not None
        or parsed.query
        or parsed.fragment
    ):
        return False
    try:
        _ = parsed.port
    except ValueError:
        return False
    host = parsed.hostname.strip().lower()
    if host in ("127.0.0.1", "localhost", "::1") or host.endswith(".local"):
        return True
    try:
        ip = ipaddress.ip_address(host)
        return bool(ip.is_private or ip.is_loopback)
    except ValueError:
        pass
    return is_host_allowed(host)


def _exo_enabled(cfg: dict | None = None) -> bool:
    """Fail closed: кластер используется только при явном enabled=true."""
    c = cfg if isinstance(cfg, dict) else (load_config() or {})
    return bool((((c.get("brains") or {}).get("exo") or {}).get("enabled", False)))


def configured_exo_nodes(cfg: dict | None = None) -> list[str]:
    """Вернуть проверенный список узлов только для явно включённого exo."""
    c = cfg if isinstance(cfg, dict) else (load_config() or {})
    if not _exo_enabled(c):
        return []
    raw = (((c.get("brains") or {}).get("exo") or {}).get("nodes")) or list(DEFAULT_EXO_NODES)
    out: list[str] = []
    for item in raw:
        u = str(item or "").strip().rstrip("/")
        if u and is_safe_exo_url(u) and u not in out:
            out.append(u)
    return out or list(DEFAULT_EXO_NODES)


def probe_exo_cluster(nodes: list[str] | None = None, timeout_s: float = 0.8) -> dict:
    """Опросить настроенные узлы exo (/v1/models) без широковещательного скана."""
    if not _exo_enabled():
        return {"enabled": False, "total": 0, "online": 0, "nodes": []}
    import requests

    targets = [u.rstrip("/") for u in (nodes or configured_exo_nodes()) if is_safe_exo_url(u)]
    results: list[dict] = []
    online = 0
    for base in targets:
        try:
            r = requests.get(
                f"{base}/v1/models", timeout=timeout_s, allow_redirects=False
            )
            if r.status_code == 200:
                data = r.json() if r.content else {}
                models = [str(m.get("id") or "") for m in (data.get("data") or []) if isinstance(m, dict)]
                results.append({"node": base, "online": True, "models": models, "error": ""})
                online += 1
            else:
                results.append({"node": base, "online": False, "models": [], "error": f"HTTP {r.status_code}"})
        except Exception as exc:
            results.append({"node": base, "online": False, "models": [], "error": type(exc).__name__})
    return {
        "total": len(targets),
        "online": online,
        "nodes": results,
    }


def dispatch_exo_task(
    prompt: str,
    node: str = "",
    model: str = "",
    max_tokens: int = 512,
    timeout_s: float = 30.0,
) -> tuple[bool, str]:
    """Отправить задачу на разрешённый узел exo с DLP-контролем (confirm)."""
    if not _exo_enabled():
        return False, "LAN-кластер exo выключен в настройках (brains.exo.enabled=false)."
    import requests

    text = str(prompt or "").strip()
    if not text:
        return False, "Пустой запрос для exo-кластера."
    dlp_ok, why = inspect_outgoing_text(text)
    if not dlp_ok:
        return False, f"Отправка в exo заблокирована DLP: {why}"
    clean_text = redact_sensitive_text(text)

    if str(node or "").strip():
        target = str(node).strip().rstrip("/")
        if not is_safe_exo_url(target):
            return False, f"Узел exo отклонён политикой безопасности: {target}"
    else:
        st = probe_exo_cluster()
        online_nodes = [n for n in st["nodes"] if n["online"]]
        if not online_nodes:
            return False, "Ни один настроенный узел exo не отвечает (проверьте exo_status)."
        target = online_nodes[0]["node"]
        if not model and online_nodes[0]["models"]:
            model = online_nodes[0]["models"][0]

    payload = {
        "model": str(model or "auto"),
        "messages": [{"role": "user", "content": clean_text}],
        "max_tokens": max(32, min(4096, int(max_tokens or 512))),
    }
    try:
        r = requests.post(
            f"{target}/v1/chat/completions",
            json=payload,
            timeout=timeout_s,
            allow_redirects=False,
        )
        if r.status_code != 200:
            return False, f"exo HTTP {r.status_code}: {r.text[:250]}"
        body = r.json() if r.content else {}
        choices = body.get("choices") or []
        reply = ""
        if choices and isinstance(choices[0], dict):
            reply = str(((choices[0].get("message") or {}).get("content")) or "").strip()
        return True, f"exo ({target}):\n{reply or '(пустой ответ)'}"
    except Exception as exc:
        return False, f"exo ошибка ({target}): {type(exc).__name__}: {exc}"

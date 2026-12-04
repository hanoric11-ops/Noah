"""Действия n8n (решение 28.11.2026): запуск рабочих потоков (workflows).

Интеграция с `n8n-io/n8n` — локальным автоматоризационным сервером.
n8n слушает локально (обычно http://127.0.0.1:5678) и управляет
рабочими потоками через REST API (https://n8n-io-n8n.mintlify.app/api/workflows):

  GET  /api/v1/workflows            — список потоков (active/inactive);
  GET  /api/v1/workflows/{id}       — один поток;
  POST /api/v1/workflows/{id}/run   — выполнить поток;
  GET  /api/v1/executions?workflowId={id}&limit=5 — последние выполнения.

Безопасность:
  • n8n — локальный сервис (localhost), трафик уходит только в локальную
    сеть, supervisor его пропускает (127.0.0.1 в whitelist).
  • `n8n_list_workflows` — safe (только чтение);
  • `n8n_run_workflow`    — confirm (запускает поток, который может менять
    данные), поэтому требует подтверждение пользователя.

Если n8n не установлен/не запущен — честный пропуск с инструкцией,
не ошибка. API-ключ и адрес читаются из config.json → "n8n".
"""
import json
import shutil

# v0.34.0 (пункт 3/4: минимизация нагрузки на старт): requests импортируется
# лениво через proxy — без него цепочка старта noah.core экономит ~60-90 мс.
# requests — жёсткая зависимость (requirements.txt), но в runtime он нужен
# только при реальном внешнем запросе.
class _LazyRequests:
    """Первый доступ к атрибуту импортирует requests.

    Если requests не установлен — поднимает ModuleNotFoundError; в
    вызовах защита отсутствия библиотеки остаётся на старых `requests is None`
    (proxy — объект, поэтому в installed-среде всё работает как раньше).
    """

    def __getattr__(self, name):
        if name == "_missing":
            return None
        import requests as _r
        return getattr(_r, name)


requests = _LazyRequests()


from noah.config import load as _load_cfg
from noah.actions import Action, register

DEFAULT_BASE = "http://127.0.0.1:5678"


def _cfg() -> dict:
    """Настройки n8n из конфига (section 'n8n' или верхние ключи)."""
    raw = _load_cfg() or {}
    sec = raw.get("n8n") or {}
    base = str(sec.get("base_url") or raw.get("n8n_base_url") or DEFAULT_BASE)
    key = str(sec.get("api_key") or raw.get("n8n_api_key") or "")
    timeout = int(sec.get("timeout") or 30)
    return {"base": base.rstrip("/"), "key": key, "timeout": timeout}


def save_config(base_url: str = "", api_key: str = "") -> dict:
    """Сохранить настройки подключения n8n в config.json."""
    from noah.config import load as _cload, save as _csave
    cfg = _cload()
    sec = cfg.setdefault("n8n", {})
    base = str(base_url or DEFAULT_BASE).strip().rstrip("/") or DEFAULT_BASE
    sec["base_url"] = base
    if api_key is not None:
        sec["api_key"] = str(api_key).strip()
    sec.setdefault("timeout", 30)
    _csave(cfg)
    return {"base": base, "key": sec.get("api_key", ""), "timeout": int(sec["timeout"])}


def _unavailable_message(cfg: dict) -> str:
    """Дружелюбное сообщение, когда сервер n8n не отвечает или не настроен."""
    base = cfg["base"]
    has_cli = bool(shutil.which("n8n"))
    if has_cli:
        return (
            f"n8n пока не запущен ({base} не отвечает). "
            "Локальный n8n найден на компьютере — запустите его командой "
            "`n8n start` или укажите адрес другого сервера в настройках n8n."
        )
    return (
        f"n8n пока не подключён ({base} не отвечает). "
        "Запустите сервер n8n (например, `npx n8n` или Docker) или укажите "
        "адрес внешнего сервера n8n и API-ключ в настройках подключения."
    )


def _headers(cfg: dict) -> dict:
    h = {"Accept": "application/json"}
    if cfg["key"]:
        h["X-N8N-API-KEY"] = cfg["key"]
    return h


def _api(cfg: dict, path: str, method: str = "GET", **kw) -> tuple[int, str]:
    """Низкоуровневый запрос к API n8n. Возвращает (status, text)."""
    if requests is None:
        return 0, "requests не установлен — действие недоступно в этом окружении."
    url = cfg["base"] + path
    try:
        r = requests.request(method, url, headers=_headers(cfg),
                             json=kw.get("json"), params=kw.get("params"),
                             timeout=cfg["timeout"])
        if r.status_code == 0:
            return 0, _unavailable_message(cfg)
        return r.status_code, r.text
    except requests.exceptions.ConnectionError:
        return 0, _unavailable_message(cfg)
    except requests.exceptions.Timeout:
        return 0, f"Таймаут при обращении к n8n ({cfg['timeout']} с). Проверьте сервер n8n."
    except Exception as e:
        return 0, f"Обращение к n8n не выполнено: {e}"


def _ping(cfg: dict) -> bool:
    """Проверка, что n8n жив (ответ на корневой или API-адрес)."""
    code, _ = _api(cfg, "/")
    return code != 0 and code < 500


# --------------------------------------------------------------- список потоков

def list_workflows(active: bool = True) -> str:
    """Список рабочих потоков n8n (только чтение)."""
    cfg = _cfg()
    code, text = _api(cfg, "/api/v1/workflows",
                      params={"active": str(bool(active)).lower(), "limit": 100})
    if code == 0:
        return text  # честное сообщение об ошибке соединения/библиотеки
    try:
        data = json.loads(text)
    except Exception:
        return f"n8n ответил (HTTP {code}), но не прислал JSON. Текст: {text[:200]}"
    items = data.get("data") or data.get("workflows") or (
        data if isinstance(data, list) else [])
    if not items:
        return "n8n отвечает, но потоков нет (или не заданы права для списка)."
    lines = [f"Рабочие потоки n8n ({len(items)}):"]
    for w in items:
        wid = w.get("id", "?")
        name = w.get("name", ("не назван" if wid == "?" else str(wid)))
        act = "активный" if w.get("active") else "остановлен"
        lines.append(f"  • {wid} — {name} [{act}]")
    lines.append("")
    lines.append("Запустить поток: действие n8n_run_workflow с его id или названием.")
    return "\n".join(lines)


# --------------------------------------------------------------- выполнение потока

def _find_workflow_id(cfg: dict, name_or_id: str) -> str | None:
    """По id или названию потока возвращаем id."""
    val = str(name_or_id or "").strip()
    if not val:
        return None
    if val.isdigit():
        return val
    code, text = _api(cfg, "/api/v1/workflows", params={"limit": 100})
    if code == 0:
        return None
    try:
        items = json.loads(text).get("data") or json.loads(text).get("workflows") or []
    except Exception:
        return None
    low = val.lower()
    for w in items:
        if (str(w.get("name", "")).strip().lower() == low
                or str(w.get("id", "")) == val):
            return str(w.get("id"))
    return None


def run_workflow(name_or_id: str) -> str:
    """Запустить рабочий поток n8n. Требует подтверждение (confirm)."""
    cfg = _cfg()
    wid = _find_workflow_id(cfg, name_or_id)
    if not wid:
        return (f"Поток «{name_or_id}» не найден. Сначала `n8n_list_workflows` — "
                "взгляните на действительные id/названия.")
    code, text = _api(cfg, f"/api/v1/workflows/{wid}/run", method="POST",
                      json={"startNodes": [], "runData": {}})
    if code == 0:
        return text  # честное сообщение об ошибке соединения/библиотеки
    if 200 <= code < 300:
        try:
            data = json.loads(text)
            if isinstance(data, dict) and "executionId" in data:
                return (f"Поток {wid} запущен — executionId {data['executionId']}. "
                        "Ход можно проверить в интерфейсе n8n или через "
                        f"`n8n_executions` для id {wid}.")
        except Exception:
            pass
        return f"Поток {wid} запущен (HTTP {code})."
    try:
        detail = json.loads(text)
    except Exception:
        detail = text[:200]
    return f"Ошибка при запуске потока {wid} (HTTP {code}): {detail}"


def executions(workflow_id: str = "", limit: int = 5) -> str:
    """Последние выполнения потока (для проверки результата запуска)."""
    cfg = _cfg()
    wid = str(workflow_id or "").strip()
    if not wid:
        return "Ошибка: не задан id потока."
    code, text = _api(cfg, "/api/v1/executions",
                      params={"workflowId": wid, "limit": max(1, min(int(limit or 5), 50))})
    if code == 0:
        return text
    try:
        data = json.loads(text)
    except Exception:
        return f"n8n ответил (HTTP {code}), но не прислал JSON."
    items = data.get("data") or (data if isinstance(data, list) else [])
    if not items:
        return f"Поток {wid}: нет выполнений."
    lines = [f"Последние выполнения потока {wid} ({len(items)}):"]
    for e in items:
        eid = e.get("id", "?")
        st = e.get("status", "?")
        mode = e.get("mode", "?")
        lines.append(f"  • {eid} — {mode} — {st}")
    return "\n".join(lines)


# ----------------------------------------------------------- регистрация действий

# ---------------------------------------------------------------- единый фасад `n8n` (v0.34.0)
# Оптимизация количества: 3 действий объединены в ОДНО `n8n`.

def n8n(action: str = "workflows", name_or_id: str = "", workflow_id: str = "",
        active: bool = True, limit: int = 5) -> str:
    """Единый фасад n8n. run — confirm, иначе safe."""
    a = str(action or "workflows").strip().lower()
    if a in ("workflows", "list_workflows", "n8n_list_workflows"):
        return list_workflows(active=active)
    if a in ("run", "run_workflow", "n8n_run_workflow"):
        return run_workflow(name_or_id or workflow_id)
    if a in ("executions", "n8n_executions"):
        return executions(workflow_id=workflow_id, limit=limit)
    return (f"n8n: неизвестное под-действие «{a}». "
            "Доступны: workflows, run, executions.")


def _n8n_risk(a: dict) -> str:
    return "confirm" if str(a.get("action", "")).strip().lower() == "run" else "safe"


register(Action(
    name="n8n",
    description="n8n: список потоков, запуск, выполнения. Под-действия: "
                "workflows, run, executions.",
    parameters={
        "type": "object",
        "properties": {
            "action": {"type": "string", "description": "workflows/run/executions.", "default": "workflows"},
            "name_or_id": {"type": "string", "description": "Поток для run."},
            "workflow_id": {"type": "string", "description": "Поток для executions."},
            "active": {"type": "boolean", "description": "Только активные потоки."},
            "limit": {"type": "integer", "description": "Лимит результатов."},
        },
        "required": [],
    },
    risk=_n8n_risk,
    func=n8n,
    details_fn=lambda a: [f"Под-действие: {a.get('action', 'workflows')}",
                          f"Поток: {a.get('name_or_id', '') or a.get('workflow_id', '')}"],
))

"""Действия n8n (решение 28.11.2026): запуск рабочих потоков (workflows).

Интеграция с `n8n-io/n8n` — локальным автоматоризационным сервером.
n8n слушает локально (обычно http://127.0.0.1:5678) и управляет
рабочими потоками через REST API (https://n8n-io-n8n.mintlify.app/api/workflows):

  GET  /api/v1/workflows            — список потоков (active/inactive);
  GET  /healthz/readiness          — готовность сервера без API-ключа;
  POST /webhook/<route>            — выполнить явно настроенный поток;
  GET  /api/v1/executions?workflowId={id}&limit=5 — последние выполнения.

Безопасность:
  • Автозапуск и вызов webhook — только на loopback. Удалённый REST API
    с ключом требует HTTPS и явного разрешения Надзирателя.
  • `n8n_list_workflows` — safe (только чтение);
  • `n8n_run_configured`  — confirm (запускает поток, который может менять
    данные), поэтому требует подтверждение пользователя.

Если n8n не установлен/не запущен — честный пропуск с инструкцией,
не ошибка. API-ключ и адрес читаются из config.json → "n8n".
"""
import json
import shutil
from threading import Lock
from pathlib import Path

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
from noah.actions.registry import Action, register, runtime_authorized
import re
from urllib.parse import urlsplit

DEFAULT_BASE = "http://127.0.0.1:5678"
_MAX_API_BODY_BYTES = 4 * 1024 * 1024


def _timeout(value: object) -> int:
    try:
        return max(1, min(120, int(value or 30)))
    except (TypeError, ValueError, OverflowError):
        return 30


def _cfg(raw: dict | None = None) -> dict:
    """Read one configuration snapshot for the complete request."""
    if raw is None:
        raw = _load_cfg() or {}
    sec = raw.get("n8n")
    if not isinstance(sec, dict):
        sec = {}
    base = str(sec.get("base_url") or raw.get("n8n_base_url") or DEFAULT_BASE).strip().rstrip("/")
    key = str(sec.get("api_key", raw.get("n8n_api_key")) or "").strip()
    return {"base": base or DEFAULT_BASE, "key": key, "timeout": _timeout(sec.get("timeout"))}


def save_config(base_url: str = "", api_key: str = "") -> dict:
    """Сохранить настройки подключения n8n в config.json."""
    from noah.config import load as _cload, save as _csave
    cfg = _cload()
    sec = cfg.get("n8n")
    if not isinstance(sec, dict):
        sec = cfg["n8n"] = {}
    base = str(base_url or DEFAULT_BASE).strip().rstrip("/") or DEFAULT_BASE
    sec["base_url"] = base
    if api_key is not None:
        sec["api_key"] = str(api_key).strip()
    sec["timeout"] = _timeout(sec.get("timeout"))
    _csave(cfg)
    return {"base": base, "key": sec.get("api_key", ""), "timeout": sec["timeout"]}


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
        "Запустите сервер n8n (например, установленный n8n CLI или Docker) или укажите "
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
    from noah.supervisor import clear_thread_whitelist_block, find_whitelist_block_in_exception, guard_outbound_url
    from noah.trusted_service_http import check_service_base

    base = cfg["base"]
    public = path == "/healthz/readiness"
    if path not in ("/healthz/readiness", "/api/v1/workflows", "/api/v1/executions") or method != "GET":
        return 0, "Этот маршрут n8n не поддерживается для чтения."
    clear_thread_whitelist_block()
    try:
        if cfg["key"] and not public:
            wl_ok, wl_msg = check_service_base(base, "n8n API")
        else:
            wl_ok, wl_msg = guard_outbound_url(base, service="n8n API")
    except Exception:
        return 0, "Не удалось проверить адрес n8n; запрос не выполнен."
    if not wl_ok:
        return 0, wl_msg
    url = base + path
    try:
        with requests.request(method, url, headers=_headers(cfg) if not public else {"Accept": "application/json"},
                              json=kw.get("json"), params=kw.get("params"),
                              timeout=cfg["timeout"], allow_redirects=False, stream=True) as response:
            code = response.status_code
            if code == 0:
                return 0, _unavailable_message(cfg)
            if not 200 <= code < 300:
                return code, ""
            body = bytearray()
            for chunk in response.iter_content(chunk_size=64 * 1024):
                if len(body) + len(chunk) > _MAX_API_BODY_BYTES:
                    return 0, "Ответ API n8n слишком большой; список не обработан."
                body.extend(chunk)
            return code, body.decode("utf-8-sig", errors="replace")
    except requests.exceptions.ConnectionError as exc:
        try:
            blk = find_whitelist_block_in_exception(exc, thread_only=True)
            if blk is not None:
                return 0, str(blk)
        except Exception:
            pass
        return 0, _unavailable_message(cfg)
    except requests.exceptions.Timeout:
        return 0, f"Таймаут при обращении к n8n ({cfg['timeout']} с). Проверьте сервер n8n."
    except Exception as e:
        try:
            blk = find_whitelist_block_in_exception(e, thread_only=True)
            if blk is not None:
                return 0, str(blk)
        except Exception:
            pass
        return 0, f"Обращение к n8n не выполнено: {type(e).__name__}."


def _ping(cfg: dict) -> bool:
    """Check n8n readiness without sending credentials."""
    code, text = _api({**cfg, "timeout": min(cfg["timeout"], 5)}, "/healthz/readiness")
    if code != 200:
        return False
    try:
        payload = json.loads(text)
    except (TypeError, ValueError, RecursionError):
        return False
    return isinstance(payload, dict) and payload.get("status") == "ok"


# --------------------------------------------------------------- список потоков

def _status_page(code: int, text: str, *fields: str) -> tuple[list[dict], object, str]:
    if code == 0:
        return [], None, text or "n8n API недоступен."
    if not 200 <= code < 300:
        return [], None, f"n8n не подтвердил запрос (HTTP {code})."
    try:
        data = json.loads(text)
    except (TypeError, ValueError, RecursionError):
        return [], None, f"n8n ответил (HTTP {code}), но не прислал JSON."
    cursor = None
    if isinstance(data, dict):
        cursor = data.get("nextCursor")
        data = next((data[field] for field in fields if field in data), None)
    if not isinstance(data, list) or any(not isinstance(row, dict) for row in data):
        return [], None, "n8n вернул неожиданный формат списка."
    return data, cursor, ""


def _status_rows(code: int, text: str, *fields: str) -> tuple[list[dict], str]:
    rows, _, error = _status_page(code, text, *fields)
    return rows, error


def probe_connection(base_url: str, api_key: str) -> tuple[bool, str]:
    """Verify that the proposed settings can actually read the n8n API."""
    cfg = {"base": base_url.strip().rstrip("/") or DEFAULT_BASE,
           "key": api_key.strip(), "timeout": 5}
    code, text = _api(cfg, "/api/v1/workflows", params={"limit": 1})
    if code in (401, 403):
        return False, f"n8n API не разрешил чтение (HTTP {code}). Проверьте API-ключ и его права."
    _, error = _status_rows(code, text, "data", "workflows")
    if error or not 200 <= code < 300:
        return False, error or "n8n API недоступен."
    return True, ""


def _status_label(value: object, *, limit: int = 120) -> str:
    if not isinstance(value, (str, int)):
        return "?"
    return " ".join(str(value).split())[:limit] or "?"


def list_workflows(active: bool | None = True) -> str:
    """Список рабочих потоков n8n (только чтение)."""
    cfg = _cfg()
    params: dict[str, str | int] = {"limit": 100}
    if active is not None:
        params["active"] = str(active).lower()
    items: list[dict] = []
    seen_ids: set[str] = set()
    seen_cursors: set[str] = set()
    partial = ""
    for _ in range(5):
        code, text = _api(cfg, "/api/v1/workflows", params=params)
        page, cursor, error = _status_page(code, text, "data", "workflows")
        if error:
            if not items:
                return error
            partial = error
            break
        for workflow in page:
            raw_id = workflow.get("id")
            if isinstance(raw_id, (str, int)) and not isinstance(raw_id, bool):
                identity = str(raw_id)
                if identity in seen_ids:
                    continue
                seen_ids.add(identity)
            if len(items) >= 500:
                partial = "достигнут лимит в 500 потоков."
                break
            items.append(workflow)
        if partial or cursor is None or cursor == "":
            break
        if (not isinstance(cursor, str) or len(cursor) > 2048 or cursor in seen_cursors
                or any(ord(char) < 32 or ord(char) == 127 for char in cursor)):
            partial = "сервер вернул некорректный или повторяющийся курсор."
            break
        seen_cursors.add(cursor)
        params = {**params, "cursor": cursor}
    else:
        partial = "достигнут лимит в 5 страниц."
    if not items and not partial:
        return "n8n отвечает, но потоков нет (или не заданы права для списка)."
    lines = [f"Рабочие потоки n8n ({len(items)}):"]
    for w in items:
        wid = _status_label(w.get("id"))
        name = _status_label(w.get("name") or wid)
        act = "активный" if w.get("active") else "остановлен"
        lines.append(f"  • {wid} — {name} [{act}]")
    if partial:
        lines.append(f"Список неполный: {partial}")
    lines.append("")
    lines.append("Запустить поток: действие n8n_run_configured с явно настроенным именем.")
    return "\n".join(lines)


# --------------------------------------------------------------- выполнение потока

def _webhook_target(name: str) -> str | None:
    raw = _load_cfg() or {}
    section = raw.get("n8n") or {}
    hooks = section.get("webhooks") if isinstance(section, dict) else None
    route = hooks.get(name) if isinstance(hooks, dict) else None
    if not isinstance(route, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", route):
        return None
    base = _cfg(raw)["base"]
    p = urlsplit(base)
    if (p.scheme not in ("http", "https") or p.hostname not in ("127.0.0.1", "::1")
            or p.username is not None or p.password is not None or p.path not in ("", "/")
            or p.query or p.fragment or p.port == 0):
        return None
    return f"{base}/webhook/{route}"


def run_workflow(name_or_id: str) -> str:
    """Invoke a user-configured local production webhook with no private payload."""
    if not runtime_authorized("n8n_run_configured"):
        return "Для запуска используйте n8n_run_configured и подтвердите конкретный настроенный поток."
    try:
        target = _webhook_target(name_or_id)
        if target is None:
            return "Нет разрешённого webhook для этого имени. Настройте n8n.webhooks и локальный адрес n8n."
        with requests.Session() as session:
            session.trust_env = False
            with session.post(target, timeout=(3, 15), stream=True, allow_redirects=False) as response:
                status = response.status_code
    except (OSError, ValueError, TypeError, AttributeError, ImportError):
        return "Запуск n8n не подтверждён. Проверьте состояние потока в n8n перед повтором."
    if 200 <= status < 300:
        return f"Webhook n8n принял запрос (HTTP {status}); завершение потока не проверено."
    return f"Webhook n8n не подтвердил запуск (HTTP {status}); автоматического повтора не было."


register(Action(name="n8n_run_configured", description="Запустить именованный локальный поток n8n через настроенный владельцем webhook без передачи данных.",
                parameters={"type": "object", "properties": {"name_or_id": {"type": "string"}},
                            "required": ["name_or_id"]},
                risk="confirm", func=run_workflow,
                details_fn=lambda args: [f"Поток n8n: {args.get('name_or_id', '')}",
                                         "Локальный webhook без входных данных. Поток может менять состояние."],
                risk_policy=lambda _args, _cfg: "confirm", policy_locked=True,
                enforce_authorization=True, rememberable=False))


def executions(workflow_id: str = "", limit: int = 5) -> str:
    """Последние выполнения потока (для проверки результата запуска)."""
    cfg = _cfg()
    wid = str(workflow_id or "").strip()
    if not wid:
        return "Укажите ID потока n8n из списка рабочих потоков."
    if len(wid) > 128 or any(ord(char) < 32 or ord(char) == 127 for char in wid):
        return "Некорректный ID потока n8n."
    try:
        page_limit = max(1, min(int(limit or 5), 50))
    except (TypeError, ValueError, OverflowError):
        return "Некорректный лимит истории n8n: ожидается число от 1 до 50."
    code, text = _api(cfg, "/api/v1/executions",
                      params={"workflowId": wid, "includeData": "false", "limit": page_limit})
    items, error = _status_rows(code, text, "data")
    if error:
        return error
    if not items:
        return f"Поток {wid}: нет выполнений."
    lines = [f"Последние выполнения потока {wid} ({len(items)}):"]
    for e in items:
        eid = _status_label(e.get("id"))
        st = _status_label(e.get("status"))
        mode = _status_label(e.get("mode"))
        lines.append(f"  • {eid} — {mode} — {st}")
    return "\n".join(lines)


# ----------------------------------------------------------- регистрация действий

# --------------------------------------------------------------- локальный движок правил и мастер n8n

_N8N_PROC = None
_N8N_START_LOCK = Lock()
_RULES_LOCK = Lock()


def _rules_path():
    from noah.paths import app_data_dir
    d = Path(app_data_dir()) / "n8n"
    d.mkdir(parents=True, exist_ok=True)
    return d / "rules.json"


def _load_rules(path: Path | None = None, *, strict: bool = False) -> list[dict]:
    try:
        data = json.loads((path if path is not None else _rules_path()).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return []
    except (OSError, ValueError, RecursionError):
        if strict:
            raise ValueError("Хранилище правил не читается.") from None
        return []
    if not isinstance(data, list) or any(not isinstance(row, dict) for row in data):
        if strict:
            raise ValueError("Неверный формат хранилища правил.")
        return []
    return data


def _save_rules(rules: list[dict], path: Path) -> None:
    from noah.atomic_io import atomic_write_json

    atomic_write_json(path, rules)


def detect_n8n() -> dict:
    """Проверить локальный n8n (порт 5678), бинарник n8n, npx/node/docker и локальные правила."""
    cfg = _cfg()
    alive = _ping(cfg)
    has_n8n = bool(shutil.which("n8n"))
    has_npx = bool(shutil.which("npx"))
    has_node = bool(shutil.which("node"))
    has_docker = bool(shutil.which("docker"))
    with _N8N_START_LOCK:
        exit_code = _N8N_PROC.poll() if _N8N_PROC is not None else None
        proc_running = _N8N_PROC is not None and exit_code is None
    rules = _load_rules()
    return {
        "alive": alive,
        "base_url": cfg["base"],
        "has_n8n_cli": has_n8n,
        "has_npx": has_npx,
        "has_node": has_node,
        "has_docker": has_docker,
        "managed_running": proc_running,
        "managed_exit_code": exit_code,
        "local_rules_count": len(rules),
    }


def format_n8n_status(st: dict | None = None) -> str:
    """Человекочитаемая сводка состояния n8n и локального движка правил (без сырого JSON)."""
    info = st if isinstance(st, dict) else detect_n8n()
    alive = bool(info.get("alive"))
    base = str(info.get("base_url") or DEFAULT_BASE)
    has_cli = bool(info.get("has_n8n_cli"))
    has_npx = bool(info.get("has_npx"))
    has_node = bool(info.get("has_node"))
    has_docker = bool(info.get("has_docker"))
    managed = bool(info.get("managed_running"))
    rules_cnt = int(info.get("local_rules_count") or 0)

    lines = [
        f"Сервер n8n ({base}): {'● сервер готов' if alive else '○ готовность не подтверждена'}",
        f"Инструменты на ПК: n8n CLI={'есть' if has_cli else 'нет'} · "
        f"Node.js={'есть' if has_node else 'нет'} · "
        f"npx={'есть' if has_npx else 'нет'} · "
        f"Docker={'есть' if has_docker else 'нет'}",
        f"Локальный движок правил «Триггер → Действие»: правил {rules_cnt} (работает офлайн без Node.js и n8n).",
    ]
    if not alive and isinstance(info.get("managed_exit_code"), int):
        lines.append(f"Последний локальный процесс n8n завершился (код {info['managed_exit_code']}). "
                     "Для диагностики запустите n8n вручную в терминале.")
    if managed and not alive:
        lines.append("⏳ Локальный процесс n8n запускается — подождите 10–20 секунд и нажмите «↻ Статус n8n».")
    elif not alive:
        if _local_start_env(base) is None:
            lines.append("Проверьте адрес и готовность внешнего сервера. Ной не запускает внешний n8n.")
        elif has_cli and has_node:
            lines.append("▶ Нажмите «▶ Запустить n8n», чтобы запустить установленный CLI.")
        elif has_docker:
            lines.append("💡 В системе найден Docker: можно запустить n8n контейнером "
                         "`docker run -p 127.0.0.1:5678:5678 n8nio/n8n` и нажать «⚙ Настроить n8n».")
        else:
            lines.append(
                "💡 Чтобы использовать внешний или локальный n8n:\n"
                "  1) Если n8n работает на другом ПК/сервере — нажмите «⚙ Настроить n8n» и укажите URL + API-ключ.\n"
                "  2) Для локального запуска n8n установите Node.js (nodejs.org) или Docker.\n"
                "  3) Либо сразу создавайте правила ниже (кнопка «➕ Добавить правило») — они выполняются встроенным движком Ноя."
            )
    return "\n".join(lines)


def _local_start_env(base: str) -> dict[str, str] | None:
    import os

    try:
        url = urlsplit(base)
        port = url.port if url.port is not None else 80
        if (url.scheme != "http" or url.hostname not in ("localhost", "127.0.0.1", "::1")
                or not port or url.path not in ("", "/") or url.query or url.fragment
                or url.username is not None or url.password is not None):
            return None
    except ValueError:
        return None
    return {**os.environ, "N8N_HOST": url.hostname, "N8N_PORT": str(port),
            "N8N_PROTOCOL": "http", "N8N_LISTEN_ADDRESS": "::1" if url.hostname == "::1" else "127.0.0.1"}


def setup_n8n(mode: str = "start") -> str:
    """Мастер установки и запуска локального n8n (confirm)."""
    import subprocess
    global _N8N_PROC
    m = str(mode or "start").strip().lower()
    if m == "start":
        st = detect_n8n()
        if st["alive"]:
            return f"n8n уже запущен и отвечает на {st['base_url']}."
        env = _local_start_env(st["base_url"])
        if env is None:
            return "Автозапуск доступен только для локального HTTP-адреса n8n без префикса пути. Внешний сервер запустите отдельно."
        cli = shutil.which("n8n")
        if cli is None:
            return "n8n CLI не установлен. Запуск не скачивает пакеты; сначала установите n8n или подключите существующий сервер."
        if not shutil.which("node"):
            return "Для запуска n8n CLI нужен совместимый Node.js в PATH."
        cmd = [cli, "start"]
        try:
            with _N8N_START_LOCK:
                if _N8N_PROC is not None and _N8N_PROC.poll() is None:
                    return "Локальный n8n уже запущен Ноем. Проверьте его готовность отдельно."
                _N8N_PROC = subprocess.Popen(
                    cmd,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    shell=False,
                    env=env,
                )
                pid = _N8N_PROC.pid
            return f"Запущен локальный процесс n8n (PID {pid}) для {st['base_url']}; готовность ещё не проверена."
        except Exception as exc:
            return f"Не удалось запустить n8n: {type(exc).__name__}."
    if m == "install":
        npm = shutil.which("npm")
        if not npm:
            return "Для установки n8n нужен Node.js/npm в PATH (или используйте встроенные правила Ноя)."
        try:
            proc = subprocess.run(
                [npm, "install", "--engine-strict", "-g", "n8n"],
                capture_output=True, text=True, timeout=300, shell=False,
            )
            if proc.returncode == 0:
                if shutil.which("n8n"):
                    return "n8n установлен глобально. Запустите через mode='start'."
                return "npm завершил установку, но n8n не найден в PATH. Добавьте каталог глобальных команд npm и повторите запуск."
            if "EBADENGINE" in ((proc.stderr or "") + (proc.stdout or "")):
                return "Версия Node.js несовместима с n8n или его зависимостями. Обновите Node.js и повторите установку."
            return f"Ошибка установки n8n (код {proc.returncode}). Для диагностики запустите npm в терминале."
        except subprocess.TimeoutExpired:
            return "Установка n8n не завершилась за 5 минут. Проверьте состояние npm перед повтором."
        except Exception as exc:
            return f"Ошибка установки n8n: {type(exc).__name__}."
    return f"Неизвестный режим setup_n8n: {m}. Доступно: start, install."


def list_local_rules() -> list[dict]:
    return _load_rules()


def add_local_rule(name: str, trigger: str = "manual", action_name: str = "brain_ipw",
                   action_args: dict | None = None, enabled: bool = True) -> dict:
    """Добавить правило автоматизации «Триггер → Действие» в локальный движок."""
    import uuid
    nm = str(name or "").strip()
    trig = str(trigger or "manual").strip()
    act = str(action_name or "").strip()
    if not nm or not act:
        return {"ok": False, "error": "Нужны name и action_name."}
    rule = {
        "id": f"rule_{uuid.uuid4().hex[:8]}",
        "name": nm[:80],
        "trigger": trig[:80],
        "action": act[:80],
        "args": dict(action_args or {}),
        "enabled": bool(enabled),
        "runs": 0,
    }
    try:
        path = _rules_path()
        with _RULES_LOCK:
            rules = _load_rules(path, strict=True)
            _save_rules([*rules, rule], path)
    except (OSError, ValueError, TypeError):
        return {"ok": False, "error": "Не удалось сохранить правило; проверьте хранилище правил."}
    return {"ok": True, "rule": rule}


def delete_local_rule(rule_id: str) -> dict:
    rid = str(rule_id or "").strip()
    try:
        path = _rules_path()
        with _RULES_LOCK:
            rules = _load_rules(path, strict=True)
            new_rules = [r for r in rules if r.get("id") != rid and r.get("name") != rid]
            if len(new_rules) == len(rules):
                return {"ok": False, "error": f"Правило «{rid}» не найдено."}
            _save_rules(new_rules, path)
    except (OSError, ValueError):
        return {"ok": False, "error": "Не удалось удалить правило; проверьте хранилище правил."}
    return {"ok": True, "deleted": rid}


def trigger_local_rule(rule_id_or_trigger: str, payload: dict | None = None) -> dict:
    """Run safe matching actions; a rule never substitutes for UI confirmation."""
    import inspect
    from noah.actions import REGISTRY, execute
    from noah.actions.registry import ActionFailure, effective_risk
    from noah.config import load

    key = str(rule_id_or_trigger or "").strip()
    try:
        path = _rules_path()
        with _RULES_LOCK:
            rules = _load_rules(path, strict=True)
    except (OSError, ValueError):
        return {"ok": False, "error": "Не удалось прочитать хранилище правил.", "results": []}
    matched = [r for r in rules if r.get("enabled", True) and (
        r.get("id") == key or r.get("name") == key or r.get("trigger") in (key, f"webhook:{key}")
    )]
    if not matched:
        return {"ok": False, "error": f"Нет активных правил для триггера «{key}».", "results": []}

    try:
        policy = load(strict_policy=True)
        if not isinstance(policy, dict):
            raise ValueError
    except Exception:
        return {"ok": False, "error": "Политика разрешений недоступна; правила не запущены.", "results": []}

    results: list[dict] = []
    successes: dict[str, int] = {}
    for rule in matched:
        act_name = str(rule.get("action") or "")
        result = {"id": rule.get("id"), "name": rule.get("name"), "ok": False}
        results.append(result)
        action = REGISTRY.get(act_name)
        if action is None:
            result["output"] = f"Действие «{act_name}» не найдено."
            continue
        try:
            act_args = dict(rule.get("args") or {})
            if isinstance(payload, dict) and payload:
                act_args.setdefault("payload", payload)
            sig = inspect.signature(action.func)
            if not any(p.kind == inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values()):
                act_args = {k: v for k, v in act_args.items() if k in sig.parameters}
            if action.risk_for(act_args) != "safe" or effective_risk(act_name, act_args, policy) != "safe":
                result["output"] = f"Действие «{act_name}» недоступно в правиле без отдельного подтверждения."
                continue
            output = execute(act_name, act_args)
        except Exception as exc:
            result["output"] = f"Не удалось выполнить действие: {type(exc).__name__}."
            continue
        result.update(ok=not isinstance(output, ActionFailure), output=str(output))
        if result["ok"] and isinstance(result["id"], str):
            successes[result["id"]] = successes.get(result["id"], 0) + 1

    completed = sum(result["ok"] for result in results)
    report = {"ok": completed == len(results), "triggered": completed, "matched": len(results), "results": results}
    if successes:
        try:
            with _RULES_LOCK:
                current = _load_rules(path, strict=True)
                for rule in current:
                    rid = rule.get("id")
                    if isinstance(rid, str) and rid in successes:
                        runs = rule.get("runs")
                        rule["runs"] = (runs if isinstance(runs, int) and runs >= 0 else 0) + successes[rid]
                _save_rules(current, path)
        except (OSError, TypeError, ValueError):
            report["ok"] = False
            report["error"] = "Действия обработаны, но счётчики запусков не сохранены. Не повторяйте запуск автоматически."
    return report


# ---------------------------------------------------------------- единый фасад `n8n` (v0.34.0 + 3.7)

def n8n(action: str = "workflows", name_or_id: str = "", workflow_id: str = "",
        active: bool | None = True, limit: int = 5, trigger: str = "manual",
        action_name: str = "", args_json: str = "", mode: str = "start") -> str:
    """Единый фасад n8n и локального движка правил автоматизации."""
    a = str(action or "workflows").strip().lower()
    if a in ("status", "detect"):
        return json.dumps(detect_n8n(), ensure_ascii=False, indent=2)
    if a == "setup":
        return setup_n8n(mode=mode)
    if a == "rules":
        rules = list_local_rules()
        if not rules:
            return "Локальных правил автоматизации пока нет. Добавьте через action='add_rule'."
        return json.dumps(rules, ensure_ascii=False, indent=2)
    if a == "add_rule":
        parsed_args = {}
        if args_json:
            try:
                parsed_args = json.loads(args_json)
            except (TypeError, ValueError, RecursionError):
                return json.dumps({"ok": False, "error": "Аргументы правила должны быть JSON-объектом."}, ensure_ascii=False)
            if not isinstance(parsed_args, dict):
                return json.dumps({"ok": False, "error": "Аргументы правила должны быть JSON-объектом."}, ensure_ascii=False)
        res = add_local_rule(
            name=name_or_id or f"Правило {trigger}",
            trigger=trigger,
            action_name=action_name or "brain_ipw",
            action_args=parsed_args,
        )
        return json.dumps(res, ensure_ascii=False, indent=2)
    if a == "delete_rule":
        return json.dumps(delete_local_rule(name_or_id or workflow_id), ensure_ascii=False, indent=2)
    if a == "trigger_rule":
        return json.dumps(
            trigger_local_rule(name_or_id or workflow_id or trigger),
            ensure_ascii=False, indent=2,
        )
    if a in ("workflows", "list_workflows", "n8n_list_workflows"):
        return list_workflows(active=active)
    if a in ("run", "run_workflow", "n8n_run_workflow"):
        return run_workflow(name_or_id or workflow_id)
    if a in ("executions", "n8n_executions"):
        return executions(workflow_id=workflow_id, limit=limit)
    return (f"n8n: неизвестное под-действие «{a}». "
            "Доступны: status, setup, workflows, run, executions, rules, add_rule, delete_rule, trigger_rule.")


def _n8n_risk(a: dict) -> str:
    act = str(a.get("action", "")).strip().lower()
    if act in ("run", "run_workflow", "n8n_run_workflow", "setup", "add_rule", "delete_rule", "trigger_rule"):
        return "confirm"
    return "safe"


register(Action(
    name="n8n",
    description="n8n и локальный движок правил «Триггер → Действие»: "
                "status, setup, workflows, run, executions, rules, add_rule, delete_rule, trigger_rule.",
    parameters={
        "type": "object",
        "properties": {
            "action": {"type": "string", "description": "status/setup/workflows/run/executions/rules/add_rule/delete_rule/trigger_rule.", "default": "workflows"},
            "name_or_id": {"type": "string", "description": "Поток или имя/id локального правила."},
            "workflow_id": {"type": "string", "description": "Поток для executions."},
            "active": {"type": "boolean", "description": "true — активные потоки; false — остановленные."},
            "limit": {"type": "integer", "description": "Лимит результатов."},
            "trigger": {"type": "string", "description": "Триггер локального правила (webhook/manual/schedule/keyword).", "default": "manual"},
            "action_name": {"type": "string", "description": "Имя действия Ноя для правила.", "default": ""},
            "args_json": {"type": "string", "description": "JSON-аргументы действия правила.", "default": ""},
            "mode": {"type": "string", "description": "Режим setup: start или install.", "default": "start"},
        },
        "required": [],
    },
    risk=_n8n_risk,
    func=n8n,
    details_fn=lambda a: [f"Под-действие: {a.get('action', 'workflows')}",
                          f"Поток/правило: {a.get('name_or_id', '') or a.get('workflow_id', '')}"],
))

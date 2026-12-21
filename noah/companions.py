"""Управление внешними компаньонами Ноя: System Informer, SillyTavern, Ouroboros и Winhance.

Принципы безопасности:
  1. Никакого ``shell=True`` и никаких слепых ``irm ... | iex`` удалённых скриптов.
  2. Все скачивания/клонирования проверяются через ``noah.supervisor.guard_outbound_url``.
  3. Ouroboros запускается ТОЛЬКО в изолированной песочнице ``data/sandbox/ouroboros_workspaces``
     (живой репозиторий Ноя и файлы ``noah/supervisor*.py`` защищены от прямой перезаписи),
     а порт сервера компаньона по умолчанию равен ``18765`` (без конфликта с шиной ``8765``).
  4. Winhance перед запуском автоматически создаёт снимок реестра и персонализации (``os_backup``).
"""
from __future__ import annotations

import json
import os
import platform
import re
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any
from urllib.request import Request, urlopen

from noah import BASE_DIR
from noah.paths import app_data_dir

_LOCK = threading.Lock()
_PROCS: dict[str, dict[str, Any]] = {}

OUROBOROS_DEFAULT_PORT = 18765
SILLYTAVERN_DEFAULT_PORT = 8000


def _companions_dir() -> Path:
    d = Path(app_data_dir()) / "companions"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _sandbox_ws_root() -> Path:
    d = Path(app_data_dir()) / "sandbox" / "ouroboros_workspaces"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _sandbox_patches_root() -> Path:
    d = Path(app_data_dir()) / "sandbox" / "ouroboros_patches"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _slug(name: str, default: str = "workspace") -> str:
    s = re.sub(r"[^a-zA-Z0-9_-]+", "-", str(name or "").strip().lower()).strip("-")[:48]
    return s or default


def _skip_auto_dl() -> bool:
    return str(os.environ.get("NOAH_SKIP_AUTO_DOWNLOAD", "") or "").strip() == "1"


def _guard_url(url: str) -> tuple[bool, str]:
    try:
        from noah.supervisor import guard_outbound_url
    except ImportError:
        return True, ""
    try:
        return guard_outbound_url(url, service="companions")
    except Exception as exc:
        return False, f"Ошибка проверки Надзирателя: {exc}"


def _http_alive(url: str, timeout: float = 0.8) -> bool:
    try:
        req = Request(url, headers={"User-Agent": "NoahCompanionCheck/1.0"})
        with urlopen(req, timeout=timeout) as resp:
            return 100 <= int(getattr(resp, "status", 200)) < 500
    except Exception:
        return False


def _stop_tracked_proc(key: str) -> dict[str, Any]:
    with _LOCK:
        rec = _PROCS.get(key)
        if not rec:
            return {"ok": True, "was_running": False, "note": f"Процесс {key} не запущен Ноем."}
        proc = rec.get("proc")
    if proc is None:
        return {"ok": True, "was_running": False}
    try:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=4)
            except Exception:
                proc.kill()
        with _LOCK:
            _PROCS.pop(key, None)
        return {"ok": True, "was_running": True, "stopped_pid": getattr(proc, "pid", None)}
    except Exception as exc:
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}


def _tracked_pid(key: str) -> int | None:
    with _LOCK:
        rec = _PROCS.get(key)
        if not rec:
            return None
        proc = rec.get("proc")
        if proc is not None and proc.poll() is None:
            return int(proc.pid)
        _PROCS.pop(key, None)
        return None


def _python_exec() -> str | None:
    if not getattr(sys, "frozen", False):
        return sys.executable
    return shutil.which("python") or shutil.which("py") or shutil.which("python3")


# ---------------------------------------------------------------------------
# 1. System Informer (winsiderss/systeminformer)
# ---------------------------------------------------------------------------

def detect_system_informer() -> dict[str, Any]:
    env_bin = str(os.environ.get("NOAH_SYSTEM_INFORMER_BIN", "") or "").strip()
    cands: list[Path] = []
    if env_bin:
        cands.append(Path(env_bin))
    pf = os.environ.get("ProgramFiles", r"C:\Program Files")
    pfx86 = os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")
    lad = os.environ.get("LOCALAPPDATA", "")
    cands.extend([
        Path(pf) / "SystemInformer" / "SystemInformer.exe",
        Path(pfx86) / "SystemInformer" / "SystemInformer.exe",
        Path(pf) / "Process Hacker 2" / "ProcessHacker.exe",
        _companions_dir() / "SystemInformer" / "SystemInformer.exe",
    ])
    if lad:
        cands.append(Path(lad) / "Programs" / "SystemInformer" / "SystemInformer.exe")

    found_bin = ""
    for c in cands:
        if c.is_file():
            found_bin = str(c)
            break
    if not found_bin:
        for nm in ("SystemInformer.exe", "SystemInformer", "ProcessHacker.exe"):
            w = shutil.which(nm)
            if w:
                found_bin = w
                break

    running_pids: list[int] = []
    tracked = _tracked_pid("system_informer")
    if tracked:
        running_pids.append(tracked)
    try:
        import psutil  # type: ignore
        for p in psutil.process_iter(["pid", "name"]):
            pname = str((p.info or {}).get("name") or "").lower()
            if pname in ("systeminformer.exe", "processhacker.exe", "systeminformer"):
                pid = int(p.info["pid"])
                if pid not in running_pids:
                    running_pids.append(pid)
    except Exception:
        pass

    return {
        "companion": "system_informer",
        "repo": "winsiderss/systeminformer",
        "platform": platform.system(),
        "installed": bool(found_bin),
        "binary_path": found_bin,
        "running": bool(running_pids),
        "running_pids": running_pids,
        "winget_available": bool(shutil.which("winget")),
        "releases_url": "https://github.com/winsiderss/si-builds/releases",
        "website": "https://systeminformer.com/downloads",
    }


def inspect_system_informer(limit: int = 12, include_network: bool = True) -> dict[str, Any]:
    """Живой снимок процессов, памяти, портов и эвристика подозрительных бинарников (psutil / stdlib)."""
    lim = max(3, min(40, int(limit or 12)))
    st = detect_system_informer()
    top_cpu: list[dict[str, Any]] = []
    top_mem: list[dict[str, Any]] = []
    suspicious: list[dict[str, Any]] = []
    net_conns: list[dict[str, Any]] = []
    total_procs = 0

    try:
        import psutil  # type: ignore

        procs: list[dict[str, Any]] = []
        susp_markers = ("\\temp\\", "/tmp/", "\\appdata\\local\\temp\\", "(deleted)")
        for p in psutil.process_iter(["pid", "ppid", "name", "exe", "memory_info", "cpu_percent", "num_threads"]):
            info = p.info or {}
            total_procs += 1
            mem = info.get("memory_info")
            rss_mb = round((getattr(mem, "rss", 0) or 0) / (1024 * 1024), 1)
            exe = str(info.get("exe") or "")
            rec = {
                "pid": int(info.get("pid") or 0),
                "ppid": int(info.get("ppid") or 0),
                "name": str(info.get("name") or "?"),
                "exe": exe,
                "rss_mb": rss_mb,
                "cpu_pct": round(float(info.get("cpu_percent") or 0.0), 1),
                "threads": int(info.get("num_threads") or 0),
            }
            procs.append(rec)
            low_exe = exe.lower()
            if low_exe and any(m in low_exe for m in susp_markers):
                suspicious.append({**rec, "reason": "запуск из временной/удалённой области"})

        top_cpu = sorted(procs, key=lambda r: (r["cpu_pct"], r["rss_mb"]), reverse=True)[:lim]
        top_mem = sorted(procs, key=lambda r: r["rss_mb"], reverse=True)[:lim]

        if include_network:
            pid_names = {r["pid"]: r["name"] for r in procs}
            try:
                for conn in psutil.net_connections(kind="inet"):
                    if conn.status not in ("LISTEN", "ESTABLISHED"):
                        continue
                    laddr = f"{conn.laddr.ip}:{conn.laddr.port}" if conn.laddr else ""
                    raddr = f"{conn.raddr.ip}:{conn.raddr.port}" if conn.raddr else ""
                    net_conns.append({
                        "pid": conn.pid,
                        "process": pid_names.get(conn.pid or -1, "?"),
                        "status": conn.status,
                        "local": laddr,
                        "remote": raddr,
                    })
                    if len(net_conns) >= lim * 2:
                        break
            except Exception:
                pass
    except Exception:
        # Фолбэк без psutil
        proc_dir = Path("/proc")
        if proc_dir.is_dir():
            for d in proc_dir.iterdir():
                if not d.name.isdigit():
                    continue
                total_procs += 1
                if len(top_mem) < lim:
                    try:
                        comm = (d / "comm").read_text(encoding="utf-8", errors="ignore").strip()
                    except Exception:
                        comm = "?"
                    top_mem.append({"pid": int(d.name), "name": comm, "rss_mb": 0.0, "cpu_pct": 0.0})

    return {
        "ok": True,
        "companion": st,
        "total_processes": total_procs,
        "top_cpu": top_cpu,
        "top_mem": top_mem,
        "network": net_conns,
        "suspicious": suspicious[:lim],
    }


def install_system_informer(dry_run: bool = False) -> dict[str, Any]:
    url_ok, url_reason = _guard_url("https://github.com/winsiderss/si-builds/releases")
    if not url_ok:
        return {"ok": False, "error": f"Заблокировано Надзирателем: {url_reason}"}

    is_win = platform.system() == "Windows"
    has_winget = bool(shutil.which("winget"))
    cmd = ["winget", "install", "--id", "Winsider.SystemInformer", "-e", "--accept-package-agreements", "--accept-source-agreements"]

    if dry_run or _skip_auto_dl():
        return {
            "ok": True,
            "dry_run": True,
            "platform": platform.system(),
            "command": cmd if has_winget else [],
            "releases_url": "https://github.com/winsiderss/si-builds/releases",
            "note": (
                "Предпросмотр установки System Informer через winget."
                if (is_win and has_winget)
                else "На Windows скачайте релиз System Informer с github.com/winsiderss/si-builds/releases или запустите winget; на Linux используйте inspect."
            ),
        }
    if not is_win or not has_winget:
        return {
            "ok": False,
            "error": "Автоустановка System Informer доступна на Windows с winget; либо скачайте с https://github.com/winsiderss/si-builds/releases",
        }
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=300, shell=False)
        return {
            "ok": proc.returncode == 0,
            "command": cmd,
            "output": ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip()[-1200:],
            "status": detect_system_informer(),
        }
    except Exception as exc:
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}


def start_system_informer() -> dict[str, Any]:
    st = detect_system_informer()
    if not st["installed"]:
        return {"ok": False, "error": "SystemInformer.exe не найден. Сначала выполните install или укажите NOAH_SYSTEM_INFORMER_BIN."}
    if st["running"]:
        return {"ok": True, "already_running": True, "pids": st["running_pids"], "binary_path": st["binary_path"]}
    try:
        proc = subprocess.Popen([st["binary_path"]], shell=False)
        with _LOCK:
            _PROCS["system_informer"] = {"proc": proc, "started_at": time.time()}
        return {"ok": True, "pid": proc.pid, "binary_path": st["binary_path"]}
    except Exception as exc:
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}


def stop_system_informer() -> dict[str, Any]:
    return _stop_tracked_proc("system_informer")


# ---------------------------------------------------------------------------
# 2. SillyTavern (SillyTavern/SillyTavern)
# ---------------------------------------------------------------------------

def detect_sillytavern(port: int = SILLYTAVERN_DEFAULT_PORT) -> dict[str, Any]:
    env_dir = str(os.environ.get("NOAH_SILLYTAVERN_DIR", "") or "").strip()
    cands: list[Path] = []
    if env_dir:
        cands.append(Path(env_dir))
    cands.extend([
        _companions_dir() / "SillyTavern",
        Path.home() / "SillyTavern",
        Path(r"C:\SillyTavern"),
        Path(r"D:\SillyTavern"),
    ])
    found_dir = ""
    for d in cands:
        if d.is_dir() and (d / "server.js").is_file() and (d / "package.json").is_file():
            found_dir = str(d)
            break

    char_count = 0
    if found_dir:
        cdir = Path(found_dir) / "data" / "default-user" / "characters"
        if cdir.is_dir():
            char_count = sum(1 for f in cdir.iterdir() if f.is_file() and f.suffix.lower() in (".json", ".png"))

    url = f"http://127.0.0.1:{int(port or SILLYTAVERN_DEFAULT_PORT)}"
    return {
        "companion": "sillytavern",
        "repo": "SillyTavern/SillyTavern",
        "installed": bool(found_dir),
        "install_dir": found_dir,
        "node_available": bool(shutil.which("node")),
        "npm_available": bool(shutil.which("npm")),
        "port": int(port or SILLYTAVERN_DEFAULT_PORT),
        "url": url,
        "running": bool(_tracked_pid("sillytavern")) or _sillytavern_port_in_use(int(port or SILLYTAVERN_DEFAULT_PORT)),
        "tracked_pid": _tracked_pid("sillytavern"),
        "characters_count": char_count,
    }


def sillytavern_bridge_config(remote_port: int = 8800, llama_port: int = 8080) -> dict[str, Any]:
    """Сформировать OpenAI-совместимые эндпоинты для подключения SillyTavern -> Ной (без секретов)."""
    try:
        from noah.config import load as _load_cfg
        cfg = _load_cfg() or {}
        remote_port = int(((cfg.get("remote") or {}).get("port")) or remote_port)
        llama_port = int(((cfg.get("brains") or {}).get("local") or {}).get("port") or llama_port)
    except Exception:
        pass
    return {
        "ok": True,
        "chat_completion_source": "Custom (OpenAI-compatible)",
        "primary_endpoint_noah": f"http://127.0.0.1:{remote_port}/v1",
        "direct_llamacpp_endpoint": f"http://127.0.0.1:{llama_port}/v1",
        "tts_endpoint_noah": f"http://127.0.0.1:{remote_port}/v1/audio/speech",
        "auth_note": "Для ролевого стола используйте прямой локальный llama.cpp. Не передавайте токен мобильного пульта.",
    }



def _sillytavern_port_in_use(port: int) -> bool:
    import socket

    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.5):
            return True
    except (OSError, OverflowError):
        return False


def sillytavern_table_status() -> dict[str, Any]:
    """Check HTTP reachability only for the one-card table started by Noah."""
    import http.client

    with _LOCK:
        tracked = dict(_PROCS.get("sillytavern") or {})
    proc = tracked.get("proc")
    if not tracked.get("isolated_table") or proc is None:
        return {"ok": False, "state": "not_tracked"}
    code = proc.poll()
    if code is not None:
        return {"ok": False, "state": "exited", "exit_code": code}
    port = tracked["port"]
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=1)
    result = {"pid": proc.pid, "url": f"http://127.0.0.1:{port}"}
    try:
        connection.request("GET", "/", headers={"Accept": "text/html"})
        status = connection.getresponse().status
        code = proc.poll()
        if code is not None:
            return {"ok": False, "state": "exited", "exit_code": code}
        return {**result, "ok": 200 <= status < 300,
                "state": "http_ready" if 200 <= status < 300 else "http_not_ready",
                "http_status": status, "inference_verified": False}
    except (OSError, http.client.HTTPException):
        return {**result, "ok": False, "state": "http_unavailable"}
    finally:
        connection.close()


def probe_sillytavern_model() -> dict[str, Any]:
    """Validate the configured loopback llama.cpp model without inference or secrets."""
    import http.client
    from urllib.parse import urlsplit
    from noah.config import load

    connection = None
    try:
        local = ((load() or {}).get("brains") or {}).get("local") or {}
        if local.get("enabled") is False or local.get("provider", "llamacpp") != "llamacpp":
            raise ValueError
        base = urlsplit(str(local.get("base_url") or "http://127.0.0.1:8080/v1"))
        if (base.scheme != "http" or base.hostname not in ("127.0.0.1", "localhost", "::1")
                or base.username is not None or base.password is not None or base.query or base.fragment
                or base.path.rstrip("/") not in ("", "/v1") or base.port == 0):
            raise ValueError
        host = "::1" if base.hostname == "::1" else "127.0.0.1"
        port = base.port or 80
        connection = http.client.HTTPConnection(host, port, timeout=3)
        connection.request("GET", "/v1/models", headers={"Accept": "application/json"})
        response = connection.getresponse()
        if response.status != 200:
            return {"ok": False, "error": f"Локальный каталог моделей вернул HTTP {response.status}."}
        data = response.read(65537)
        if len(data) > 65536:
            raise ValueError
        rows = json.loads(data).get("data")
        if not isinstance(rows, list):
            raise ValueError
        models = sorted({row["id"] for row in rows if isinstance(row, dict)
                         and isinstance(row.get("id"), str) and 0 < len(row["id"]) <= 250
                         and row["id"].isprintable()})
        chosen = str(local.get("model") or "auto")
        if chosen.lower() == "auto" and len(models) == 1:
            chosen = models[0]
        if chosen not in models:
            return {"ok": False, "error": "Выберите точную модель из локального каталога llama.cpp.",
                    "models": models}
        address = f"[{host}]" if ':' in host else host
        return {"ok": True, "endpoint": f"http://{address}:{port}/v1", "model": chosen,
                "verified": "catalog_only"}
    except (OSError, ValueError, TypeError, AttributeError, http.client.HTTPException):
        return {"ok": False, "error": "Локальный llama.cpp недоступен или его адрес/ответ не подходит для ролевого стола."}
    finally:
        if connection is not None:
            connection.close()


def start_sillytavern_table(persona_slug: str, port: int = SILLYTAVERN_DEFAULT_PORT) -> dict[str, Any]:
    """Start an isolated local data root with exactly one selected character card."""
    import base64
    import tempfile
    from noah import personas
    from noah.actions.registry import runtime_authorized

    if not runtime_authorized("sillytavern_table"):
        return {"ok": False, "error": "Запуск нового ролевого стола требует подтверждения."}
    if not re.fullmatch(r"[A-Za-z0-9_а-яА-ЯёЁ-]{1,80}", persona_slug or "") or type(port) is not int or not 1024 <= port <= 65535:
        return {"ok": False, "error": "Укажите ID карточки и локальный порт от 1024 до 65535."}
    card = personas.get(persona_slug)
    if not card:
        return {"ok": False, "error": "Выбранная карточка не найдена."}
    model = probe_sillytavern_model()
    if not model["ok"]:
        return model
    st = detect_sillytavern(port=port)
    node = shutil.which("node")
    if not st["installed"] or not node:
        return {"ok": False, "error": "Нужна уже установленная SillyTavern и Node.js; автозагрузки не выполнялись."}
    with _LOCK:
        tracked = _PROCS.get("sillytavern") or {}
        current = tracked.get("proc")
        if (current is not None and current.poll() is None) or st["running"]:
            return {"ok": False, "error": "SillyTavern уже запущен или порт занят; существующая сессия не изменена."}
        workspace = None
        try:
            from PIL import Image, PngImagePlugin
            roots = _companions_dir() / "sillytavern_tables"
            roots.mkdir(parents=True, exist_ok=True)
            workspace = Path(tempfile.mkdtemp(prefix="table-", dir=roots))
            cards = workspace / "default-user" / "characters"
            cards.mkdir(parents=True)
            fields = ("name", "description", "personality", "scenario", "first_mes", "mes_example")
            data = {key: str(card.get(key) or "")[:8000] for key in fields}
            data["name"] = data["name"] or persona_slug
            payload = {"spec": "chara_card_v2", "spec_version": "2.0", "data": data}
            meta = PngImagePlugin.PngInfo()
            meta.add_text("chara", base64.b64encode(json.dumps(payload, ensure_ascii=False).encode()).decode())
            Image.new("RGB", (64, 64), (52, 64, 91)).save(cards / "noah-character.png", pnginfo=meta)
            proc = subprocess.Popen([node, "server.js", "--port", str(port), "--listen=false",
                                     "--browserLaunchEnabled=false", "--dataRoot", str(workspace)],
                                    cwd=st["install_dir"], shell=False)
            _PROCS["sillytavern"] = {"proc": proc, "started_at": time.time(), "port": port, "isolated_table": True}
        except (OSError, ImportError, ValueError):
            if workspace is not None:
                shutil.rmtree(workspace, ignore_errors=True)
            return {"ok": False, "error": "Не удалось подготовить или запустить ролевой стол."}
    return {"ok": True, "state": "starting", "url": st["url"], "pid": proc.pid,
            "data_root": str(workspace), "character": data["name"], **model,
            "next": "Когда интерфейс откроется, выберите карточку и укажите локальные endpoint и model. Токен мобильного пульта не нужен."}


def install_sillytavern(target_dir: str = "", dry_run: bool = False) -> dict[str, Any]:
    repo_url = "https://github.com/SillyTavern/SillyTavern.git"
    for check_u in (repo_url, "https://registry.npmjs.org"):
        url_ok, url_reason = _guard_url(check_u)
        if not url_ok:
            return {"ok": False, "error": f"Заблокировано Надзирателем: {url_reason}"}

    dst = Path(target_dir).expanduser().resolve() if str(target_dir or "").strip() else (_companions_dir() / "SillyTavern")
    git_bin = shutil.which("git")
    npm_bin = shutil.which("npm")
    cmds = [
        [git_bin or "git", "clone", "--depth", "1", "--branch", "release", repo_url, str(dst)],
        [npm_bin or "npm", "install", "--omit=dev"],
    ]
    if dry_run or _skip_auto_dl():
        return {
            "ok": True,
            "dry_run": True,
            "install_dir": str(dst),
            "commands": cmds,
            "node_available": bool(shutil.which("node")),
            "npm_available": bool(npm_bin),
        }
    if not git_bin or not npm_bin or not shutil.which("node"):
        return {"ok": False, "error": "Для установки SillyTavern нужны git, node и npm в PATH."}
    try:
        if not (dst / "server.js").is_file():
            dst.parent.mkdir(parents=True, exist_ok=True)
            p1 = subprocess.run(cmds[0], capture_output=True, text=True, timeout=300, shell=False)
            if p1.returncode != 0:
                return {"ok": False, "error": f"git clone не удался: {(p1.stderr or p1.stdout)[-600:]}"}
        p2 = subprocess.run(cmds[1], cwd=str(dst), capture_output=True, text=True, timeout=600, shell=False)
        return {
            "ok": p2.returncode == 0,
            "install_dir": str(dst),
            "output": ((p2.stdout or "") + "\n" + (p2.stderr or "")).strip()[-1000:],
        }
    except Exception as exc:
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}


def start_sillytavern(port: int = SILLYTAVERN_DEFAULT_PORT) -> dict[str, Any]:
    st = detect_sillytavern(port=port)
    if not st["installed"]:
        return {"ok": False, "error": "SillyTavern не найден. Сначала выполните install или укажите NOAH_SILLYTAVERN_DIR."}
    if st["running"]:
        return {"ok": True, "already_running": True, "url": st["url"], "install_dir": st["install_dir"]}
    node_bin = shutil.which("node")
    if not node_bin:
        return {"ok": False, "error": "Node.js не найден в PATH."}
    try:
        proc = subprocess.Popen(
            [node_bin, "server.js", "--port", str(int(port or SILLYTAVERN_DEFAULT_PORT))],
            cwd=st["install_dir"],
            shell=False,
        )
        with _LOCK:
            _PROCS["sillytavern"] = {"proc": proc, "started_at": time.time(), "port": port}
        return {"ok": True, "pid": proc.pid, "url": st["url"], "install_dir": st["install_dir"]}
    except Exception as exc:
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}


def stop_sillytavern() -> dict[str, Any]:
    return _stop_tracked_proc("sillytavern")


def sync_sillytavern_cards(direction: str = "both", st_dir: str = "") -> dict[str, Any]:
    """Двусторонний обмен карточками персонажей JSON/PNG (chara_card_v2) между Ноем и SillyTavern."""
    from noah import personas

    target_dir = Path(st_dir).expanduser().resolve() if str(st_dir or "").strip() else None
    if target_dir is None:
        st = detect_sillytavern()
        if not st["installed"]:
            return {"ok": False, "error": "Папка SillyTavern не найдена. Передайте st_dir или установите SillyTavern."}
        target_dir = Path(st["install_dir"])

    chars_dir = target_dir / "data" / "default-user" / "characters"
    chars_dir.mkdir(parents=True, exist_ok=True)
    dir_norm = str(direction or "both").strip().lower()
    exported: list[str] = []
    imported: list[str] = []
    skipped: list[str] = []

    if dir_norm in ("both", "from_sillytavern", "import"):
        for fp in sorted(chars_dir.iterdir()):
            if not fp.is_file() or fp.suffix.lower() not in (".json", ".png"):
                continue
            try:
                info = personas.import_card(str(fp))
                imported.append(f"{fp.name}->{info.get('slug')}")
            except Exception as exc:
                skipped.append(f"{fp.name}:{exc}")

    if dir_norm in ("both", "to_sillytavern", "export"):
        for item in personas.list_personas():
            slug = str(item.get("slug") or "")
            card = personas.get(slug)
            if not card:
                continue
            v2_payload = {
                "spec": "chara_card_v2",
                "spec_version": "2.0",
                "data": {
                    "name": card.get("name", slug),
                    "description": card.get("description", ""),
                    "personality": card.get("personality", ""),
                    "scenario": card.get("scenario", ""),
                    "first_mes": card.get("first_mes", ""),
                    "mes_example": card.get("mes_example", ""),
                    "creator": card.get("creator", "Noah"),
                    "extensions": {"noah_slug": slug},
                },
            }
            out_file = chars_dir / f"{_slug(slug, 'card')}.json"
            out_file.write_text(json.dumps(v2_payload, ensure_ascii=False, indent=2), encoding="utf-8")
            exported.append(out_file.name)

    return {
        "ok": True,
        "characters_dir": str(chars_dir),
        "exported": exported,
        "imported": imported,
        "skipped": skipped[:10],
    }


# ---------------------------------------------------------------------------
# 3. Ouroboros (razzant/ouroboros) — строго изолированный подрядчик
# ---------------------------------------------------------------------------

def detect_ouroboros(port: int = OUROBOROS_DEFAULT_PORT) -> dict[str, Any]:
    env_bin = str(os.environ.get("NOAH_OUROBOROS_BIN", "") or "").strip()
    cli_bin = env_bin if (env_bin and Path(env_bin).is_file()) else (shutil.which("ouroboros") or "")
    pkg_installed = False
    try:
        import importlib.util
        pkg_installed = importlib.util.find_spec("ouroboros") is not None
    except Exception:
        pkg_installed = False
    clone_dir = _companions_dir() / "ouroboros"
    has_clone = (clone_dir / "ouroboros" / "cli.py").is_file()

    p = int(port or OUROBOROS_DEFAULT_PORT)
    if p == 8765:
        p = OUROBOROS_DEFAULT_PORT  # защита шины Ноя
    url = f"http://127.0.0.1:{p}"
    ws_list = sorted(d.name for d in _sandbox_ws_root().iterdir() if d.is_dir())

    return {
        "companion": "ouroboros",
        "repo": "razzant/ouroboros",
        "installed": bool(cli_bin or pkg_installed or has_clone),
        "cli_binary": cli_bin,
        "package_installed": pkg_installed,
        "clone_dir": str(clone_dir) if has_clone else "",
        "port": p,
        "url": url,
        "running": bool(_tracked_pid("ouroboros")) or _http_alive(url),
        "sandbox_workspaces": ws_list,
    }


def _is_inside_live_noah(path: Path) -> bool:
    try:
        resolved = path.resolve()
        sb_root = _sandbox_ws_root().resolve()
        if resolved == sb_root or resolved.is_relative_to(sb_root):
            return False
        base = Path(BASE_DIR).resolve()
        return resolved == base or resolved.is_relative_to(base)
    except Exception:
        return True


def prepare_ouroboros_workspace(source_dir: str = "", name: str = "") -> dict[str, Any]:
    """Создать изолированную копию проекта в ``data/sandbox/ouroboros_workspaces/<slug>``."""
    src = Path(source_dir).expanduser().resolve() if str(source_dir or "").strip() else Path(BASE_DIR).resolve()
    if not src.is_dir():
        return {"ok": False, "error": f"Исходный каталог не найден: {src}"}

    slug = _slug(name or src.name or "project", "project")
    dst = (_sandbox_ws_root() / slug).resolve()
    if dst.exists():
        shutil.rmtree(dst, ignore_errors=True)

    ignore = shutil.ignore_patterns(
        ".git", ".venv", "__pycache__", "node_modules", "runtime", "data",
        "dist", "build", "ci_artifacts", ".env", "config.json", "*.key", "*.pem",
    )
    shutil.copytree(src, dst, ignore=ignore, dirs_exist_ok=True)
    return {
        "ok": True,
        "source": str(src),
        "workspace": str(dst),
        "note": "Создана изолированная рабочая копия (живой Ной, data/ и ключи исключены).",
    }


def install_ouroboros(dry_run: bool = False) -> dict[str, Any]:
    repo_url = "https://github.com/razzant/ouroboros.git"
    for check_u in (repo_url, "https://pypi.org"):
        url_ok, url_reason = _guard_url(check_u)
        if not url_ok:
            return {"ok": False, "error": f"Заблокировано Надзирателем: {url_reason}"}

    dst = _companions_dir() / "ouroboros"
    git_bin = shutil.which("git")
    py_exe = _python_exec()
    cmds = [
        [git_bin or "git", "clone", "--depth", "1", repo_url, str(dst)],
        [py_exe or "python", "-m", "pip", "install", "-e", str(dst)],
    ]
    if dry_run or _skip_auto_dl():
        return {"ok": True, "dry_run": True, "install_dir": str(dst), "commands": cmds}
    if not git_bin or not py_exe:
        return {"ok": False, "error": "Для установки Ouroboros нужны git и системный Python в PATH."}
    try:
        if not (dst / "pyproject.toml").is_file():
            dst.parent.mkdir(parents=True, exist_ok=True)
            p1 = subprocess.run(cmds[0], capture_output=True, text=True, timeout=300, shell=False)
            if p1.returncode != 0:
                return {"ok": False, "error": f"git clone не удался: {(p1.stderr or p1.stdout)[-600:]}"}
        p2 = subprocess.run(cmds[1], capture_output=True, text=True, timeout=600, shell=False)
        return {
            "ok": p2.returncode == 0,
            "install_dir": str(dst),
            "output": ((p2.stdout or "") + "\n" + (p2.stderr or "")).strip()[-1000:],
        }
    except Exception as exc:
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}


def _ouroboros_argv(st: dict[str, Any]) -> list[str] | None:
    if st.get("cli_binary"):
        return [str(st["cli_binary"])]
    py_exe = _python_exec()
    if py_exe and st.get("package_installed"):
        return [py_exe, "-m", "ouroboros.cli"]
    if py_exe and st.get("clone_dir"):
        return [py_exe, str(Path(st["clone_dir"]) / "ouroboros" / "cli.py")]
    return None


def start_ouroboros(port: int = OUROBOROS_DEFAULT_PORT) -> dict[str, Any]:
    p = int(port or OUROBOROS_DEFAULT_PORT)
    if p == 8765:
        p = OUROBOROS_DEFAULT_PORT
    st = detect_ouroboros(port=p)
    if not st["installed"]:
        return {"ok": False, "error": "Ouroboros не установлен. Выполните install или укажите NOAH_OUROBOROS_BIN."}
    if st["running"]:
        return {"ok": True, "already_running": True, "url": st["url"]}
    base_argv = _ouroboros_argv(st)
    if not base_argv:
        return {"ok": False, "error": "Не найден исполняемый файл или Python для запуска Ouroboros."}
    try:
        env = dict(os.environ)
        env["OUROBOROS_SERVER_PORT"] = str(p)
        env["OUROBOROS_SERVER_HOST"] = "127.0.0.1"
        proc = subprocess.Popen(
            base_argv + ["server", "--host", "127.0.0.1", "--port", str(p), "--no-ui"],
            env=env,
            shell=False,
        )
        with _LOCK:
            _PROCS["ouroboros"] = {"proc": proc, "started_at": time.time(), "port": p}
        return {"ok": True, "pid": proc.pid, "url": st["url"], "port": p}
    except Exception as exc:
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}


def stop_ouroboros() -> dict[str, Any]:
    return _stop_tracked_proc("ouroboros")


def delegate_ouroboros(
    prompt: str,
    workspace: str = "",
    *,
    port: int = OUROBOROS_DEFAULT_PORT,
    dry_run: bool = False,
    timeout_s: float = 180.0,
) -> dict[str, Any]:
    """Делегировать headless-задачу в Ouroboros строго в изолированной песочнице с выводом patch-файла."""
    task = str(prompt or "").strip()
    if not task:
        return {"ok": False, "error": "Укажите текстовое задание (prompt) для Ouroboros."}

    try:
        from noah.supervisor import dlp_check
        dlp = dlp_check(task)
        if dlp is not None and not dlp[0]:
            return {"ok": False, "error": f"Задача отклонена DLP Надзирателя: {dlp[1]}"}
    except Exception:
        pass

    ws_raw = str(workspace or "").strip()
    if ws_raw:
        ws_path = Path(ws_raw).expanduser().resolve()
        if _is_inside_live_noah(ws_path):
            return {
                "ok": False,
                "error": (
                    "Заблокировано Надзирателем: нельзя запускать Ouroboros напрямую в живом каталоге Ноя. "
                    "Сначала вызовите prepare_workspace для создания копии в data/sandbox/ouroboros_workspaces/."
                ),
            }
    else:
        ws_path = (_sandbox_ws_root() / "default").resolve()
        ws_path.mkdir(parents=True, exist_ok=True)

    p = int(port or OUROBOROS_DEFAULT_PORT)
    if p == 8765:
        p = OUROBOROS_DEFAULT_PORT
    st = detect_ouroboros(port=p)
    base_argv = _ouroboros_argv(st) or ["ouroboros"]
    patch_file = _sandbox_patches_root() / f"patch_{int(time.time())}.diff"
    argv = base_argv + [
        "--url", f"http://127.0.0.1:{p}",
        "run", "--start",
        "--workspace", str(ws_path),
        "--no-stream",
        "--patch-out", str(patch_file),
        task,
    ]
    if dry_run:
        return {
            "ok": True,
            "dry_run": True,
            "installed": st["installed"],
            "workspace": str(ws_path),
            "patch_out": str(patch_file),
            "command": argv,
        }
    if not st["installed"]:
        return {"ok": False, "error": "Ouroboros не установлен. Выполните install или проверьте PATH."}
    try:
        proc = subprocess.run(
            argv,
            cwd=str(ws_path),
            capture_output=True,
            text=True,
            timeout=max(15.0, float(timeout_s or 180.0)),
            shell=False,
        )
        patch_preview = ""
        if patch_file.is_file():
            patch_preview = patch_file.read_text(encoding="utf-8", errors="replace")[:4000]
        return {
            "ok": proc.returncode == 0,
            "workspace": str(ws_path),
            "patch_out": str(patch_file) if patch_file.is_file() else "",
            "patch_preview": patch_preview,
            "output": ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip()[-1800:],
        }
    except Exception as exc:
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}


# ---------------------------------------------------------------------------
# 4. Winhance (memstechtips/Winhance) — оптимизация Windows с авто-бэкапом
# ---------------------------------------------------------------------------

_WINHANCE_PRESETS: dict[str, dict[str, Any]] = {
    "balanced": {
        "title": "Сбалансированная настройка Windows",
        "winhance_tabs": ["Windows Apps & Features", "System Optimizations -> Privacy", "Power Plan -> Balanced"],
        "noah_native_actions": ["os_backup(action='create')", "cleanup_leftovers_scan()", "os_personalize(action='status')"],
        "notes": "Удаляет только выбранный мусор UWP, ограничивает телеметрию без поломки Windows Update.",
    },
    "gaming": {
        "title": "Игровой профиль Windows",
        "winhance_tabs": ["Performance -> Game Mode & HAGS", "Background Apps cleanup", "Edge/OneDrive bloat trim"],
        "noah_native_actions": ["os_backup(action='create')", "game_saves(action='scan')", "system(action='status')"],
        "notes": "Снижает фоновые пробуждения, сохраняя игровые оверлеи и драйверы.",
    },
    "privacy": {
        "title": "Приватность и анти-телеметрия",
        "winhance_tabs": ["Privacy & Telemetry", "Copilot / Advertising ID off", "Diagnostic Data minimal"],
        "noah_native_actions": ["os_backup(action='create')", "supervisor_guard_status()", "cleanup_temp()"],
        "notes": "Отключает рекламные ID и диагностику, не отключая защитник Windows.",
    },
    "debloat": {
        "title": "Очистка предустановленных приложений (Debloat)",
        "winhance_tabs": ["Windows Apps -> Debloat preset", "Scheduled Tasks cleanup", "Legacy Capabilities audit"],
        "noah_native_actions": ["os_backup(action='create')", "cleanup_leftovers_scan()", "cleanup_temp()"],
        "notes": "Перед удалением UWP-пакетов Ной обязательно делает резервную точку os_backup.",
    },
}


def detect_winhance() -> dict[str, Any]:
    env_bin = str(os.environ.get("NOAH_WINHANCE_BIN", "") or "").strip()
    cands: list[Path] = []
    if env_bin:
        cands.append(Path(env_bin))
    pf = os.environ.get("ProgramFiles", r"C:\Program Files")
    lad = os.environ.get("LOCALAPPDATA", "")
    cands.extend([
        Path(pf) / "Winhance" / "Winhance.exe",
        _companions_dir() / "Winhance" / "Winhance.exe",
        _companions_dir() / "Winhance" / "Winhance.ps1",
    ])
    if lad:
        cands.append(Path(lad) / "Programs" / "Winhance" / "Winhance.exe")

    found_bin = ""
    for c in cands:
        if c.is_file():
            found_bin = str(c)
            break
    if not found_bin:
        for nm in ("Winhance.exe", "Winhance"):
            w = shutil.which(nm)
            if w:
                found_bin = w
                break

    clone_dir = _companions_dir() / "Winhance"
    has_repo = (clone_dir / "Winhance.sln").is_file() or (clone_dir / "Winhance.ps1").is_file()

    backups_count = 0
    try:
        from noah.actions.system_os import list_os_backups
        backups_count = len(list_os_backups())
    except Exception:
        pass

    return {
        "companion": "winhance",
        "repo": "memstechtips/Winhance",
        "platform": platform.system(),
        "installed": bool(found_bin or has_repo),
        "binary_path": found_bin,
        "clone_dir": str(clone_dir) if has_repo else "",
        "running": bool(_tracked_pid("winhance")),
        "os_backups_count": backups_count,
        "releases_url": "https://github.com/memstechtips/Winhance/releases",
        "website": "https://winhance.net",
    }


def advise_winhance(profile: str = "balanced") -> dict[str, Any]:
    key = str(profile or "balanced").strip().lower()
    preset = _WINHANCE_PRESETS.get(key) or _WINHANCE_PRESETS["balanced"]
    return {
        "ok": True,
        "profile": key if key in _WINHANCE_PRESETS else "balanced",
        "available_profiles": sorted(_WINHANCE_PRESETS.keys()),
        **preset,
        "status": detect_winhance(),
    }


def install_winhance(dry_run: bool = False) -> dict[str, Any]:
    repo_url = "https://github.com/memstechtips/Winhance.git"
    url_ok, url_reason = _guard_url(repo_url)
    if not url_ok:
        return {"ok": False, "error": f"Заблокировано Надзирателем: {url_reason}"}

    dst = _companions_dir() / "Winhance"
    git_bin = shutil.which("git")
    cmd = [git_bin or "git", "clone", "--depth", "1", repo_url, str(dst)]
    if dry_run or _skip_auto_dl():
        return {
            "ok": True,
            "dry_run": True,
            "install_dir": str(dst),
            "command": cmd,
            "releases_url": "https://github.com/memstechtips/Winhance/releases",
            "security_note": "Для GUI .exe скачайте подписанный Winhance.Installer.exe со страницы GitHub Releases (без слепого irm | iex).",
        }
    if not git_bin:
        return {"ok": False, "error": "git не найден в PATH. Либо скачайте Winhance.Installer.exe с github.com/memstechtips/Winhance/releases."}
    try:
        dst.parent.mkdir(parents=True, exist_ok=True)
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=300, shell=False)
        return {
            "ok": proc.returncode == 0,
            "install_dir": str(dst),
            "output": ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip()[-800:],
        }
    except Exception as exc:
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}


def start_winhance(auto_backup: bool = True) -> dict[str, Any]:
    st = detect_winhance()
    if platform.system() != "Windows":
        return {
            "ok": False,
            "error": "Запуск Winhance GUI доступен только на Windows 10/11 (на Linux используйте action='advise').",
            "status": st,
        }
    if not st["binary_path"] or not st["binary_path"].lower().endswith(".exe"):
        return {
            "ok": False,
            "error": "Winhance.exe не найден. Скачайте Winhance.Installer.exe с https://github.com/memstechtips/Winhance/releases.",
            "status": st,
        }
    backup_note = ""
    if auto_backup:
        try:
            from noah.actions.system_os import create_os_backup
            bkp = create_os_backup()
            backup_note = str(bkp.get("path") or bkp.get("id") or "created")
        except Exception as exc:
            backup_note = f"предупреждение бэкапа: {exc}"
    try:
        proc = subprocess.Popen([st["binary_path"]], shell=False)
        with _LOCK:
            _PROCS["winhance"] = {"proc": proc, "started_at": time.time()}
        return {
            "ok": True,
            "pid": proc.pid,
            "binary_path": st["binary_path"],
            "pre_launch_backup": backup_note,
        }
    except Exception as exc:
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}", "pre_launch_backup": backup_note}


def stop_winhance() -> dict[str, Any]:
    return _stop_tracked_proc("winhance")


def list_all_companions_status() -> dict[str, Any]:
    return {
        "system_informer": detect_system_informer(),
        "sillytavern": detect_sillytavern(),
        "ouroboros": detect_ouroboros(),
        "winhance": detect_winhance(),
    }

"""Управляемый сервер llama.cpp Ной (пункт 1: без Ollama, всё внутри).

Закон пользователя (29.11.2026, пункт 1): Ной должен работать как одна
standalone-программа — локальная модель запускается и работает БЕЗ Ollama
и без сторонних программ. сервер llama.cpp запускается Самим Ной как
внутренний процесс- child:

  • exe-сборка (scripts/build_exe.py) может содержать llama-server binary
    в bin/ (PyInstaller --add-data) — тогда это полностью внутри программы;
  • при запуске из исходников — используется llama-server из bin/
    проекта или из PATH (если пользователь уже ставил llama.cpp);
  • если binary нет — Ной честно сообщает, что локальная модель недоступна
    (и предлагает облачные мозги или скачивание llama.cpp-сервера).

Логика:
  • find_server_binary() — приоритет: переменная NOAH_LLAMA_SERVER,
    bundled (exe-директория / _MEIPASS), bin/ проекта, PATH;
  • LlamaServer — запуск/ожидание здоровья/остановка child-процесса;
  • is_up() / health() — проверка порта (TCP-соединение);
  • ensure_for_config() — читает config.json и, если выбрана локальная
    модель и провайдер llamacpp — запускает сервер в фоне (daemon-поток
    наблюдателя), при необходимости перезапускает.

llama-server работает как OpenAI-совместимый сервер (см. noah/brains/
llamacpp.py), т.к. ектор base_url — http://127.0.0.1:8080/v1.
"""
from __future__ import annotations

import logging
import os
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

log = logging.getLogger("noah.llama_server")

DEFAULT_PORT = 8080
DEFAULT_HOST = "127.0.0.1"
HEALTH_TIMEOUT_S = 20.0
_stop_evt: threading.Event | None = None
_proc: subprocess.Popen | None = None
_proc_lock = threading.RLock()
_reconf_lock = threading.Lock()
_managed_thread: threading.Thread | None = None
_running_params: tuple[str, int, str, int, str] | None = None


def _gpu_layers_arg(num_gpu) -> str:
    """Преобразовать настройку brains.local.num_gpu в аргумент --n-gpu-layers."""
    if num_gpu is None or isinstance(num_gpu, bool):
        return "auto"
    if isinstance(num_gpu, str):
        s = num_gpu.strip().lower()
        if not s or s == "auto":
            return "auto"
        try:
            num_gpu = int(s)
        except ValueError:
            return "auto"
    try:
        n = int(num_gpu)
    except (TypeError, ValueError):
        return "auto"
    return "auto" if n < 0 else str(n)


# ------------------------------------------------------------- поиск binary

def find_server_binary() -> Path | None:
    """Найти llama-server binary. Не бросает — честно None, если нет."""
    # 1) явный переопределение (тесты и продвинутые пользователи)
    env = str(os.environ.get("NOAH_LLAMA_SERVER") or "").strip()
    if env and Path(env).exists():
        return Path(env)
    # 2) bundled в exe (PyInstaller: --add-data bin/llama-server.*; лежит
    #    рядом с exe в dist/Noah/ или в распакованном _MEIPASS)
    cands: list[Path] = []
    base = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) \
        else Path(__file__).resolve().parent.parent
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        try:
            cands.append(Path(meipass) / "bin" / _server_exe_name())
        except Exception:
            pass
    cands.append(base / "bin" / _server_exe_name())
    for c in cands:
        if c.exists():
            return c
    # 3) llama-server в PATH (пользователь поставил llama.cpp отдельно)
    try:
        import shutil
        exe = shutil.which("llama-server")
        if exe:
            return Path(exe)
    except Exception:
        pass
    return None


def _server_exe_name() -> str:
    return "llama-server.exe" if sys.platform == "win32" else "llama-server"


# ------------------------------------------------------------- здоровье

def is_up(port: int = DEFAULT_PORT, host: str = DEFAULT_HOST,
          timeout: float = 1.5) -> bool:
    """Сервер отвечает на порт?"""
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def health(port: int = DEFAULT_PORT, host: str = DEFAULT_HOST) -> dict:
    """Формальный health-check: порты + running-состояние процесса."""
    return {
        "binary": str(find_server_binary()) if find_server_binary() else "",
        "running": is_up(port, host),
        "port": port,
        "host": host,
        "pid": _proc.pid if (_proc and _proc.poll() is None) else None,
    }


# ------------------------------------------------------------- процесс

_HELP_FLAGS_CACHE: dict[str, str] = {}


def _server_help(bin_path: Path) -> str:
    key = str(bin_path)
    if key in _HELP_FLAGS_CACHE:
        return _HELP_FLAGS_CACHE[key]
    if bin_path.suffix.lower() in (".py", ".bat", ".cmd", ".sh"):
        _HELP_FLAGS_CACHE[key] = ""
        return ""
    try:
        res = subprocess.run(
            [key, "--help"],
            capture_output=True, text=True, timeout=1.5,
            creationflags=(subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0),
        )
        txt = (res.stdout or "") + "\n" + (res.stderr or "")
    except Exception:
        txt = ""
    _HELP_FLAGS_CACHE[key] = txt
    return txt


def _spawn(spec_path: Path, port: int, host: str, ctx: int,
           n_gpu_layers: int | str | None = None) -> subprocess.Popen:
    """Запустить llama-server с моделью. child inherits nothing critical."""
    bin_path = find_server_binary()
    threads = max(2, min(8, (os.cpu_count() or 4) // 2))
    ngl = _gpu_layers_arg(n_gpu_layers)
    cmd = [
        str(bin_path),
        "--model", str(spec_path),
        "--host", host, "--port", str(port),
        "--ctx-size", str(ctx),
        "--n-gpu-layers", ngl,      # -1/None -> auto, 0 -> CPU, N -> N слоёв GPU
        "--parallel", "1",          # 1 слот KV-кэша: быстрее prefill и меньше VRAM
        "--threads", str(threads),
        "--no-web-ui",
    ]
    help_txt = _server_help(bin_path) if bin_path is not None else ""
    if "--flash-attn" in help_txt:
        cmd.append("--flash-attn")
    creationflags = 0
    if sys.platform == "win32":
        creationflags = subprocess.CREATE_NO_WINDOW
    return subprocess.Popen(cmd, stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL,
                            creationflags=creationflags)


def start(model_path: Path, port: int = DEFAULT_PORT,
          host: str = DEFAULT_HOST, ctx: int = 4096,
          n_gpu_layers: int | str | None = None) -> subprocess.Popen:
    """Запустить сервер и подождать здоровья. Raises RuntimeError."""
    global _proc, _running_params
    b = find_server_binary()
    if b is None:
        raise RuntimeError(
            "llama-server binary не найден. Ной не может запустить локальную "
            "модель без него — либо exe-сборка содержит bundled сервер (bin/), "
            "либо поставьте llama.cpp и перезапустите, либо используйте "
            "облачные мозги (route_mode) или скачайте сервер из bin/.")
    if is_up(port, host):
        log.info("llama-server уже работает на порту %s — не трогают", port)
        return _proc
    model_path = Path(model_path)
    if not model_path.exists():
        raise RuntimeError(f"модель не найдена: {model_path}")
    ngl = _gpu_layers_arg(n_gpu_layers)
    with _proc_lock:
        if _proc and _proc.poll() is None:
            log.info("старый llama-server ещё работает — перезапускаю")
            _stop()
        log.info("запускаю llama-server: %s (порт %s, ctx %s, gpu_layers %s)",
                 model_path.name, port, ctx, ngl)
        _proc = _spawn(model_path, port, host, ctx, n_gpu_layers=n_gpu_layers)
        _running_params = (str(model_path.resolve()), int(port), str(host), int(ctx), ngl)
    deadline = time.time() + HEALTH_TIMEOUT_S
    while time.time() < deadline:
        if is_up(port, host):
            log.info("llama-server поднялся (PID %s)", _proc.pid if _proc else "?")
            return _proc
        if _proc and _proc.poll() is not None:
            raise RuntimeError("llama-server завершился сразу после запуска — "
                               "проверьте модель и binary")
        time.sleep(0.5)
    raise RuntimeError(f"llama-server не поднялся за {HEALTH_TIMEOUT_S:.0f} с")


def _stop() -> None:
    global _proc, _running_params
    with _proc_lock:
        if _proc and _proc.poll() is None:
            try:
                _proc.terminate()
                _proc.wait(timeout=5)
            except Exception:
                try:
                    _proc.kill()
                except Exception:
                    pass
            log.info("llama-server остановлен")
        _proc = None
        _running_params = None


def stop() -> None:
    """Остановить управляемый сервер."""
    _stop()


# ------------------------------------------------------------- авто-запуск

def ensure_for_config() -> dict:
    """Запустить сервер по настройкам config.json, если это нужно.

    Условие: brains.local.enabled и provider == llamacpp и выбранная
    локальная модель есть на диске. Запуск в daemon-потоке, чтобы не
    блокировать старт GUI.
    """
    from noah.config import load as _load_cfg
    from noah.modelstore import model_path_for_selected
    cfg = _load_cfg()
    local = (cfg.get("brains", {}) or {}).get("local", {}) or {}
    if not local.get("enabled") or local.get("provider") != "llamacpp":
        return {"started": False, "reason": "локальные мозги не включены"}
    model_file = model_path_for_selected()
    if model_file is None or not model_file.exists():
        return {"started": False, "reason": "локальная модель ещё не установлена"}
    try:
        port = int(local.get("port") or DEFAULT_PORT)
    except Exception:
        port = DEFAULT_PORT
    try:
        ctx = int(local.get("num_ctx") or 4096)
    except Exception:
        ctx = 4096
    ngl = local.get("num_gpu")
    if is_up(port):
        return {"started": True, "reason": "уже работает", "port": port}
    global _managed_thread
    if _managed_thread and _managed_thread.is_alive():
        return {"started": True, "reason": "запуск уже идёт"}

    def _runner():
        try:
            proc = start(model_file, port=port, ctx=ctx, n_gpu_layers=ngl)
            if proc is not None:
                try:
                    from noah.brains.llamacpp import LlamaCppProvider
                    LlamaCppProvider(
                        base_url=f"http://{DEFAULT_HOST}:{port}/v1",
                        model=str(local.get("model") or model_file.stem),
                    ).warmup()
                except Exception:
                    pass
        except Exception as e:
            log.error("llama-server не запустился: %s", e)

    _managed_thread = threading.Thread(target=_runner, daemon=True,
                                       name="noah-llama-server")
    _managed_thread.start()
    return {"started": True, "reason": "запуск в фоне", "port": port}


def reconfigure_for_config() -> dict:
    """Если управляемый нами llama-server уже работает и изменились
    модель/контекст/num_gpu — перезапустить его с новыми параметрами в фоне."""
    with _proc_lock:
        managed_alive = _proc is not None and _proc.poll() is None
        cur_params = _running_params
    if not managed_alive or cur_params is None:
        return {"restarted": False, "reason": "управляемый сервер не активен"}
    from noah.config import load as _load_cfg
    from noah.modelstore import model_path_for_selected
    cfg = _load_cfg()
    local = (cfg.get("brains", {}) or {}).get("local", {}) or {}
    if not local.get("enabled") or local.get("provider") != "llamacpp":
        _stop()
        return {"restarted": False, "reason": "остановлен по настройкам"}
    model_file = model_path_for_selected()
    if model_file is None or not model_file.exists():
        return {"restarted": False, "reason": "модель не найдена"}
    try:
        port = int(local.get("port") or DEFAULT_PORT)
    except Exception:
        port = DEFAULT_PORT
    try:
        ctx = int(local.get("num_ctx") or 4096)
    except Exception:
        ctx = 4096
    ngl = local.get("num_gpu")
    want_params = (str(model_file.resolve()), port, DEFAULT_HOST, ctx, _gpu_layers_arg(ngl))
    if want_params == cur_params:
        return {"restarted": False, "reason": "параметры не изменились"}

    def _restart():
        with _reconf_lock:
            try:
                _stop()
                proc = start(model_file, port=port, ctx=ctx, n_gpu_layers=ngl)
                if proc is not None:
                    try:
                        from noah.brains.llamacpp import LlamaCppProvider
                        LlamaCppProvider(
                            base_url=f"http://{DEFAULT_HOST}:{port}/v1",
                            model=str(local.get("model") or model_file.stem),
                        ).warmup()
                    except Exception:
                        pass
            except Exception as e:
                log.error("llama-server перезапуск не удался: %s", e)

    threading.Thread(target=_restart, daemon=True, name="noah-llama-reconf").start()
    return {"restarted": True, "port": port, "n_gpu_layers": want_params[4]}

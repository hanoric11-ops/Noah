"""Управляемый сервер llama.cpp Ной (адаптивный формат + форк PrismML).

Закон пользователя: Ной работает как standalone-программа — локальные модели
запускаются БЕЗ Ollama. Этот модуль управляет внутренним процессом
`llama-server` с поддержкой:
  • обычных GGUF-моделей (Qwen3, Qwen2.5 и др.);
  • тернарной модели `Ternary-Bonsai-2.5-27B` (формат `Q2_0`, форк
    `PrismML-Eng/llama.cpp` или upstream `ggml-org/llama.cpp >= b11556`);
  • адаптивного бюджета VRAM (`<= 8.0 ГБ` для массовых пользователей) с
    автоматической выгрузкой слоёв в ОЗУ (`--n-gpu-layers`) и квантованием
    KV-кэша (`--cache-type-k q8_0 --cache-type-v q8_0`), чтобы и владельцы
    4–8 ГБ карт, и 11 ГБ GTX 1080 Ti получали оптимальный режим;
  • многопортового/ролевого запуска (`main` на 8080 + `selfdev` на 8081
    или безопасная подмена на одном порту при тесной видеопамяти).
"""
from __future__ import annotations

import inspect
import logging
import os
import re
import socket
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import zipfile
from pathlib import Path

log = logging.getLogger("noah.llama_server")

DEFAULT_PORT = 8080
DEFAULT_SELFDEV_PORT = 8081
DEFAULT_VISION_PORT = 8082
DEFAULT_HOST = "127.0.0.1"
HEALTH_TIMEOUT_S = 60.0
PRISMML_REPO = "PrismML-Eng/llama.cpp"
PRISMML_FALLBACK_TAG = "prism-b12232-f702476"
MIN_UPSTREAM_Q2_BUILD = 11556

_stop_evt: threading.Event | None = None
_proc: subprocess.Popen | None = None
_procs: dict[int, subprocess.Popen] = {}
_proc_lock = threading.RLock()
_reconf_lock = threading.Lock()
_managed_thread: threading.Thread | None = None
_running_params: tuple[str, int, str, int, str] | None = None
_running_by_port: dict[int, dict] = {}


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


def _server_exe_name() -> str:
    return "llama-server.exe" if sys.platform == "win32" else "llama-server"


def _project_bin_dirs() -> list[Path]:
    """Возможные папки bin/ (рядом с exe, _MEIPASS, корень проекта, data/bin)."""
    dirs: list[Path] = []
    base = (
        Path(sys.executable).resolve().parent
        if getattr(sys, "frozen", False)
        else Path(__file__).resolve().parent.parent
    )
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        try:
            dirs.append(Path(meipass) / "bin")
        except Exception:
            pass
    dirs.append(base / "bin")
    try:
        from noah.paths import app_data_dir
        dirs.append(app_data_dir() / "bin")
    except Exception:
        pass
    seen: list[Path] = []
    for d in dirs:
        if d not in seen:
            seen.append(d)
    return seen


# ------------------------------------------------------------- поиск binary

def find_server_binary(flavor: str = "auto") -> Path | None:
    """Найти llama-server binary. Не бросает — честно None, если нет.

    При flavor == 'prismml' приоритетно проверяет NOAH_LLAMA_SERVER_PRISMML
    и подкаталог bin/prismml/, затем общий bin/ и PATH.
    """
    exe_name = _server_exe_name()
    want_prism = str(flavor or "auto").strip().lower() == "prismml"

    if want_prism:
        env_p = str(os.environ.get("NOAH_LLAMA_SERVER_PRISMML") or "").strip()
        if env_p and Path(env_p).exists():
            return Path(env_p)

    # 1) явное переопределение (тесты и продвинутые пользователи)
    env = str(os.environ.get("NOAH_LLAMA_SERVER") or "").strip()
    if env and Path(env).exists():
        return Path(env)

    # 2) bundled в exe / bin/prismml / bin/ / data/bin/
    cands: list[Path] = []
    for bdir in _project_bin_dirs():
        if want_prism:
            cands.append(bdir / "prismml" / exe_name)
        cands.append(bdir / exe_name)
        if not want_prism:
            cands.append(bdir / "prismml" / exe_name)
    for c in cands:
        if c.exists():
            return c

    # 3) llama-server в PATH (пользователь поставил llama.cpp отдельно)
    try:
        import shutil
        exe = shutil.which(exe_name if sys.platform == "win32" else "llama-server")
        if exe:
            return Path(exe)
    except Exception:
        pass
    return None


# ------------------------------------------------------------- здоровье и версия

def is_up(port: int = DEFAULT_PORT, host: str = DEFAULT_HOST,
          timeout: float = 1.5) -> bool:
    """Сервер отвечает на порт?"""
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def health(port: int = DEFAULT_PORT, host: str = DEFAULT_HOST) -> dict:
    """Формальный health-check: порты + running-состояние процесса + версия."""
    b = find_server_binary()
    proc = _procs.get(int(port)) if int(port) in _procs else _proc
    pid = proc.pid if (proc and proc.poll() is None) else None
    info = {
        "binary": str(b) if b else "",
        "running": is_up(port, host),
        "port": port,
        "host": host,
        "pid": pid,
    }
    if b is not None:
        ver = server_version_info(b)
        info["flavor"] = "prismml" if ver["is_prismml"] else "stock"
        info["build"] = ver["build"]
    return info


_HELP_FLAGS_CACHE: dict[str, str] = {}
_VERSION_CACHE: dict[str, dict] = {}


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
            capture_output=True, text=True, timeout=10.0,
            creationflags=(subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0),
        )
        txt = (res.stdout or "") + "\n" + (res.stderr or "")
    except subprocess.TimeoutExpired:
        return ""
    except Exception:
        txt = ""
    _HELP_FLAGS_CACHE[key] = txt
    return txt


def server_version_info(bin_path: Path | None = None) -> dict:
    """Проверить версию llama-server: форк PrismML или номер сборки upstream."""
    b = bin_path or find_server_binary()
    if b is None or not Path(b).exists():
        return {"is_prismml": False, "build": 0, "raw": "", "supports_bonsai_q2": False}
    key = str(b)
    if key in _VERSION_CACHE:
        return dict(_VERSION_CACHE[key])
    if Path(b).suffix.lower() in (".py", ".bat", ".cmd", ".sh"):
        res = {"is_prismml": False, "build": MIN_UPSTREAM_Q2_BUILD, "raw": "stub", "supports_bonsai_q2": True}
        _VERSION_CACHE[key] = res
        return dict(res)
    raw = ""
    try:
        proc = subprocess.run(
            [key, "--version"],
            capture_output=True, text=True, timeout=2.5,
            creationflags=(subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0),
        )
        raw = ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip()
    except Exception:
        raw = ""
    low = (raw + " " + key).lower()
    is_prism = "prism" in low or "ptq1" in _server_help(Path(b)).lower()
    m = re.search(r"(?:version:\s*|build\s*|prism-)?b?(\d{4,6})\b", low)
    build = int(m.group(1)) if m else 0
    supports_q2 = bool(is_prism or build == 0 or build >= MIN_UPSTREAM_Q2_BUILD)
    res = {
        "is_prismml": is_prism,
        "build": build,
        "raw": raw[:240],
        "supports_bonsai_q2": supports_q2,
    }
    _VERSION_CACHE[key] = res
    return dict(res)


# ------------------------------------------------------------- адаптивный подбор параметров

def _is_bonsai_or_ternary(model_path: Path) -> bool:
    low = str(model_path.name if isinstance(model_path, Path) else model_path).lower()
    return "bonsai" in low or "ternary" in low or "ptq1" in low or "pq2" in low


def adaptive_launch_plan(
    model_path: Path,
    *,
    ctx: int | None = None,
    n_gpu_layers: int | str | None = None,
    vram_cap_gb: float = 8.0,
    prof: dict | None = None,
    flavor: str = "auto",
) -> dict:
    """Вычислить адаптивные параметры запуска llama-server (<= vram_cap_gb + ОЗУ offload)."""
    from noah.hardware import recommend_local_llm_settings
    from noah.modelstore import spec_for_model

    p = Path(model_path)
    spec = spec_for_model(p.name)
    size_gb = None
    if spec is not None:
        size_gb = spec.size_gb
    elif p.is_file():
        try:
            sz = p.stat().st_size / (1 << 30)
            if sz > 0.2:
                size_gb = round(sz, 2)
        except OSError:
            pass

    rec = recommend_local_llm_settings(
        model_name=p.name,
        prof=prof,
        vram_cap_gb=vram_cap_gb,
        model_size_gb=size_gb,
    )
    want_flavor = str(flavor or "auto").strip().lower()
    if want_flavor == "auto":
        if spec is not None and getattr(spec, "runtime_flavor", "stock") == "prismml":
            want_flavor = "prismml"
        elif _is_bonsai_or_ternary(p):
            want_flavor = "prismml"
        else:
            want_flavor = "stock"

    resolved_ngl = n_gpu_layers
    if resolved_ngl is None or str(resolved_ngl).strip().lower() in ("", "auto", "-1"):
        # Если модель не влезает целиком в лимит VRAM (<= 8 ГБ), ограничиваем слои GPU
        if rec["mode"] in ("hybrid", "cpu"):
            resolved_ngl = rec["num_gpu"]
        else:
            resolved_ngl = -1
    resolved_ctx = int(ctx or (spec.context if spec else 0) or rec.get("num_ctx") or 4096)

    return {
        "flavor": want_flavor,
        "n_gpu_layers": _gpu_layers_arg(resolved_ngl),
        "ctx": resolved_ctx,
        "cache_type_k": rec.get("cache_type_k", "f16"),
        "cache_type_v": rec.get("cache_type_v", "f16"),
        "flash_attn": bool(rec.get("flash_attn", True)),
        "mode": rec.get("mode", "gpu"),
        "vram_cap_gb": rec.get("vram_cap_gb", vram_cap_gb),
        "ram_offload_gb": rec.get("ram_offload_gb", 0.0),
        "reason": rec.get("reason", ""),
    }


# ------------------------------------------------------------- процесс

def _find_bin_compat(flavor: str = "auto") -> Path | None:
    """Вызов find_server_binary, совместимый с monkeypatch-заглушками без аргументов."""
    try:
        sig = inspect.signature(find_server_binary)
        params = sig.parameters.values()
        if any(p.kind == inspect.Parameter.VAR_KEYWORD or p.name == "flavor" for p in params):
            return find_server_binary(flavor=flavor)
    except (TypeError, ValueError):
        pass
    return find_server_binary()


def should_warmup_on_start(model_file: Path, plan: dict | None = None, local_cfg: dict | None = None) -> bool:
    """Решить, нужен ли немедленный прогрев модели сразу после запуска llama-server.

    Для тяжёлых моделей (>= 5.5 ГБ), гибридных GPU+CPU планов или нехватки свободной RAM
    немедленный warmup вызывает пиковую нагрузку на диск/ОЗУ/GPU ещё до первого запроса.
    """
    cfg = local_cfg if isinstance(local_cfg, dict) else {}
    if "warmup_on_start" in cfg and cfg.get("warmup_on_start") is not None:
        return bool(cfg.get("warmup_on_start"))
    try:
        size_gb = float(Path(model_file).stat().st_size) / (1024.0 ** 3)
    except Exception:
        size_gb = 0.0
    mode = str((plan or {}).get("mode") or "").lower()
    if mode in ("hybrid", "cpu") or size_gb >= 5.5:
        return False
    try:
        import psutil as _psutil
        avail_gb = float(_psutil.virtual_memory().available) / (1024.0 ** 3)
        if avail_gb < max(4.5, size_gb + 2.5):
            return False
    except Exception:
        pass
    return True


def _server_log_path(port: int) -> Path:
    return Path(tempfile.gettempdir()) / f"noah-llama-{int(port)}.log"


def _read_server_log_tail(port: int, limit: int = 800) -> str:
    try:
        p = _server_log_path(port)
        if not p.is_file():
            return ""
        txt = p.read_text(encoding="utf-8", errors="replace").strip()
        if len(txt) > limit:
            txt = "…" + txt[-limit:]
        return txt
    except Exception:
        return ""


def _spawn(spec_path: Path, port: int, host: str, ctx: int,
           n_gpu_layers: int | str | None = None,
           *,
           bin_path: Path | None = None,
           cache_type_k: str | None = None,
           cache_type_v: str | None = None,
           flash_attn: bool = True,
           flavor: str = "auto",
           mmproj_path: Path | None = None) -> subprocess.Popen:
    """Запустить llama-server с моделью, опциональным mmproj и адаптивными флагами."""
    bin_path = bin_path or _find_bin_compat(flavor=flavor)
    threads = max(2, min(6, (os.cpu_count() or 4) // 2))
    ngl = _gpu_layers_arg(n_gpu_layers)
    entry = [sys.executable, str(bin_path)] if (bin_path is not None and bin_path.suffix.lower() == ".py") else [str(bin_path)]
    cmd = entry + [
        "--model", str(spec_path),
        "--host", host, "--port", str(port),
        "--ctx-size", str(ctx),
        "--n-gpu-layers", ngl,      # -1/None -> auto, 0 -> CPU, N -> N слоёв GPU
        "--parallel", "1",          # 1 слот KV-кэша: быстрее prefill и меньше VRAM
        "--threads", str(threads),
    ]
    if mmproj_path is not None and Path(mmproj_path).is_file():
        cmd.extend(["--mmproj", str(mmproj_path)])
    help_txt = _server_help(bin_path) if bin_path is not None else ""
    if "--no-webui" in help_txt:
        cmd.append("--no-webui")
    elif "--no-web-ui" in help_txt:
        cmd.append("--no-web-ui")
    if "--no-warmup" in help_txt:
        cmd.append("--no-warmup")
    has_fa = "--flash-attn" in help_txt
    if has_fa and flash_attn:
        if re.search(r"--flash-attn\s*(?:\[on\|off|on\b)", help_txt):
            cmd.extend(["--flash-attn", "on"])
        else:
            cmd.append("--flash-attn")
    if has_fa and flash_attn and cache_type_k and "--cache-type-k" in help_txt:
        cmd.extend(["--cache-type-k", str(cache_type_k)])
    if has_fa and flash_attn and cache_type_v and "--cache-type-v" in help_txt:
        cmd.extend(["--cache-type-v", str(cache_type_v)])
    if "--jinja" in help_txt:
        cmd.append("--jinja")
    creationflags = 0
    if sys.platform == "win32":
        creationflags = subprocess.CREATE_NO_WINDOW | getattr(
            subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0x00004000
        )
    log_fh = None
    try:
        log_fh = open(_server_log_path(port), "wb")
    except OSError:
        log_fh = None
    try:
        return subprocess.Popen(
            cmd,
            stdout=subprocess.DEVNULL,
            stderr=(log_fh if log_fh is not None else subprocess.DEVNULL),
            creationflags=creationflags,
        )
    finally:
        if log_fh is not None:
            try:
                log_fh.close()
            except OSError:
                pass


def start(model_path: Path, port: int = DEFAULT_PORT,
          host: str = DEFAULT_HOST, ctx: int = 4096,
          n_gpu_layers: int | str | None = None,
          *,
          flavor: str = "auto",
          cache_type_k: str | None = None,
          cache_type_v: str | None = None,
          flash_attn: bool = True,
          mmproj_path: Path | None = None) -> subprocess.Popen:
    """Запустить сервер и подождать здоровья. Raises RuntimeError."""
    global _proc, _running_params
    model_path = Path(model_path)
    want_flavor = str(flavor or "auto").strip().lower()
    if want_flavor == "auto" and _is_bonsai_or_ternary(model_path):
        want_flavor = "prismml"

    b = _find_bin_compat(flavor=want_flavor)
    if b is None:
        raise RuntimeError(
            "llama-server binary не найден. Ной не может запустить локальную "
            "модель без него — либо exe-сборка содержит bundled сервер (bin/), "
            "либо поставьте форк PrismML-Eng/llama.cpp (или llama.cpp), либо "
            "используйте облачные мозги (route_mode).")
    if is_up(port, host):
        log.info("llama-server уже работает на порту %s — не трогают", port)
        return _procs.get(int(port)) or _proc  # type: ignore[return-value]
    if not model_path.exists():
        raise RuntimeError(f"модель не найдена: {model_path}")

    ver = server_version_info(b)
    if _is_bonsai_or_ternary(model_path) and not ver.get("supports_bonsai_q2", True):
        raise RuntimeError(
            f"Текущий llama-server (build {ver.get('build')}) устарел для "
            f"Ternary-Bonsai Q2_0 — нужен форк PrismML-Eng/llama.cpp или "
            f"llama.cpp >= b{MIN_UPSTREAM_Q2_BUILD}."
        )

    ngl = _gpu_layers_arg(n_gpu_layers)
    with _proc_lock:
        old = _procs.get(int(port)) if int(port) in _procs else (_proc if int(port) == DEFAULT_PORT else None)
        if old and old.poll() is None:
            log.info("старый llama-server на порту %s ещё работает — перезапускаю", port)
            stop_port(int(port))
        log.info("запускаю llama-server (%s): %s (порт %s, ctx %s, gpu_layers %s)",
                 want_flavor, model_path.name, port, ctx, ngl)
        _spawn_kw = {
            "n_gpu_layers": n_gpu_layers,
            "bin_path": b,
            "cache_type_k": cache_type_k,
            "cache_type_v": cache_type_v,
            "flash_attn": flash_attn,
            "flavor": want_flavor,
        }
        if mmproj_path is not None:
            _spawn_kw["mmproj_path"] = mmproj_path
        proc = _spawn(model_path, port, host, ctx, **_spawn_kw)
        _procs[int(port)] = proc
        _running_by_port[int(port)] = {
            "model": str(model_path.resolve()),
            "port": int(port),
            "host": str(host),
            "ctx": int(ctx),
            "ngl": ngl,
            "flavor": want_flavor,
        }
        if int(port) == DEFAULT_PORT or _proc is None:
            _proc = proc
            _running_params = (str(model_path.resolve()), int(port), str(host), int(ctx), ngl)
    deadline = time.time() + HEALTH_TIMEOUT_S
    while time.time() < deadline:
        if is_up(port, host):
            log.info("llama-server поднялся на порту %s (PID %s)", port, proc.pid if proc else "?")
            return proc
        if proc and proc.poll() is not None:
            rc = proc.returncode
            tail = _read_server_log_tail(port)
            msg = f"llama-server завершился сразу после запуска (exit={rc}) — проверьте модель и binary"
            if tail:
                msg += f": {tail}"
            log.error(msg)
            raise RuntimeError(msg)
        time.sleep(0.5)
    raise RuntimeError(f"llama-server не поднялся за {HEALTH_TIMEOUT_S:.0f} с")


def stop_port(port: int) -> None:
    """Остановить управляемый сервер на конкретном порту."""
    global _proc, _running_params
    p_int = int(port)
    with _proc_lock:
        proc = _procs.pop(p_int, None)
        if proc is None and _proc is not None and (
            _running_params is None or _running_params[1] == p_int
        ):
            proc = _proc
        if proc and proc.poll() is None:
            try:
                proc.terminate()
                proc.wait(timeout=5)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass
            log.info("llama-server на порту %s остановлен", p_int)
        _running_by_port.pop(p_int, None)
        if proc is _proc or p_int == DEFAULT_PORT:
            _proc = None
            _running_params = None


def _stop() -> None:
    global _proc, _running_params
    with _proc_lock:
        for p_int in list(_procs.keys()):
            stop_port(p_int)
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
        _running_by_port.clear()


def stop() -> None:
    """Остановить все управляемые серверы llama.cpp."""
    _stop()


# ------------------------------------------------------------- автоустановка PrismML fork

def select_prismml_asset(assets: list[dict], *, prof: dict | None = None,
                         platform: str | None = None,
                         machine: str | None = None) -> tuple[dict | None, dict | None]:
    """Подобрать бинарный архив PrismML-Eng/llama.cpp под ОС, архитектуру и GPU.

    Возвращает (основной_архив, опциональный_cudart_архив).
    Для NVIDIA на Windows/Linux берётся именно cuda-12.4 (поддерживает от
    GTX 1080 Ti Pascal до современных RTX).
    """
    from noah.hardware import recommend_prismml_backend
    import platform as _plat

    plat = str(platform or sys.platform).lower()
    arch = str(machine or _plat.machine()).lower()
    is_arm = "arm64" in arch or "aarch64" in arch
    backend = recommend_prismml_backend(prof)

    by_name = {str(a.get("name") or ""): a for a in (assets or []) if a.get("name")}

    def _find(*patterns: str) -> dict | None:
        for pat in patterns:
            rx = re.compile(pat, re.IGNORECASE)
            for name, item in by_name.items():
                if rx.search(name):
                    return item
        return None

    if plat == "win32":
        if is_arm:
            return _find(r"^(?!cudart-).*bin-win-cpu-arm64\.zip$"), None
        if backend == "cuda-12.4":
            main = _find(
                r"^(?!cudart-).*bin-win-cuda-12\.4-x64\.zip$",
                r"^(?!cudart-).*bin-win-vulkan-x64\.zip$",
                r"^(?!cudart-).*bin-win-cpu-x64\.zip$",
            )
            cudart = _find(r"^cudart-llama-bin-win-cuda-12\.4-x64\.zip$")
            return main, cudart
        if backend == "vulkan":
            return _find(r"^(?!cudart-).*bin-win-vulkan-x64\.zip$", r"^(?!cudart-).*bin-win-cpu-x64\.zip$"), None
        return _find(r"^(?!cudart-).*bin-win-cpu-x64\.zip$"), None

    if plat == "darwin":
        if is_arm:
            return _find(r"^(?!cudart-).*bin-macos-arm64\.tar\.gz$"), None
        return _find(r"^(?!cudart-).*bin-macos-x64\.tar\.gz$"), None

    # Linux (x64 / arm64)
    if is_arm:
        if backend == "vulkan":
            return _find(r"^(?!cudart-).*bin-ubuntu-vulkan-arm64\.tar\.gz$", r"^(?!cudart-).*bin-ubuntu-arm64\.tar\.gz$"), None
        return _find(r"^(?!cudart-).*bin-ubuntu-arm64\.tar\.gz$"), None
    if backend == "cuda-12.4":
        return _find(r"^(?!cudart-).*bin-linux-cuda-12\.4-x64\.tar\.gz$", r"^(?!cudart-).*bin-ubuntu-vulkan-x64\.tar\.gz$", r"^(?!cudart-).*bin-ubuntu-x64\.tar\.gz$"), None
    if backend == "vulkan":
        return _find(r"^(?!cudart-).*bin-ubuntu-vulkan-x64\.tar\.gz$", r"^(?!cudart-).*bin-ubuntu-x64\.tar\.gz$"), None
    return _find(r"^(?!cudart-).*bin-ubuntu-x64\.tar\.gz$"), None


def _safe_extract_archive(archive_path: Path, dest_dir: Path) -> list[Path]:
    """Безопасная распаковка zip/tar.gz с защитой от ZipSlip/path traversal."""
    dest_root = dest_dir.resolve()
    dest_root.mkdir(parents=True, exist_ok=True)
    extracted: list[Path] = []
    suffix = archive_path.name.lower()
    if suffix.endswith(".zip"):
        with zipfile.ZipFile(archive_path, "r") as zf:
            for member in zf.infolist():
                if member.is_dir():
                    continue
                fname = Path(member.filename).name
                if not fname:
                    continue
                target = (dest_root / fname).resolve()
                if dest_root != target.parent:
                    continue
                with zf.open(member, "r") as src, open(target, "wb") as dst:
                    dst.write(src.read())
                if sys.platform != "win32" and fname == "llama-server":
                    target.chmod(0o755)
                extracted.append(target)
    elif suffix.endswith(".tar.gz") or suffix.endswith(".tgz"):
        with tarfile.open(archive_path, "r:gz") as tf:
            for member in tf.getmembers():
                if not member.isfile():
                    continue
                fname = Path(member.name).name
                if not fname:
                    continue
                target = (dest_root / fname).resolve()
                if dest_root != target.parent:
                    continue
                fobj = tf.extractfile(member)
                if fobj is None:
                    continue
                with fobj, open(target, "wb") as dst:
                    dst.write(fobj.read())
                if sys.platform != "win32" and (fname == "llama-server" or fname.endswith(".so")):
                    target.chmod(0o755)
                extracted.append(target)
    return extracted


def _prismml_install_dir() -> Path:
    """Write downloaded binaries to user data, not PyInstaller resources."""
    from noah.paths import app_data_dir

    return Path(app_data_dir()) / "bin" / "prismml"


def download_prismml_server(progress=None, on_done=None, force: bool = False) -> Path:
    """Скачать актуальный форк PrismML-Eng/llama.cpp под текущую ОС и GPU в bin/prismml/."""
    import json
    from urllib.request import Request, urlopen
    from noah import dlman

    target_dir = _prismml_install_dir()
    exe = target_dir / _server_exe_name()
    if exe.exists() and not force:
        return exe

    assets: list[dict] = []
    tag = PRISMML_FALLBACK_TAG
    try:
        req = Request(
            f"https://api.github.com/repos/{PRISMML_REPO}/releases/latest",
            headers={"Accept": "application/vnd.github+json", "User-Agent": "Noah/1.0"},
        )
        with urlopen(req, timeout=15) as resp:
            rel = json.loads(resp.read().decode("utf-8", errors="replace"))
        tag = str(rel.get("tag_name") or tag)
        assets = list(rel.get("assets") or [])
    except Exception:
        assets = []

    if not assets:
        # Фолбэк на проверенный релиз PrismML
        from noah.hardware import recommend_prismml_backend
        backend = recommend_prismml_backend()
        if sys.platform == "win32":
            name = (
                f"llama-{tag}-bin-win-cuda-12.4-x64.zip" if backend == "cuda-12.4"
                else f"llama-{tag}-bin-win-vulkan-x64.zip" if backend == "vulkan"
                else f"llama-{tag}-bin-win-cpu-x64.zip"
            )
            assets = [
                {"name": name, "browser_download_url": f"https://github.com/{PRISMML_REPO}/releases/download/{tag}/{name}"},
            ]
            if backend == "cuda-12.4":
                cname = "cudart-llama-bin-win-cuda-12.4-x64.zip"
                assets.append({"name": cname, "browser_download_url": f"https://github.com/{PRISMML_REPO}/releases/download/{tag}/{cname}"})
        else:
            name = (
                f"llama-{tag}-bin-linux-cuda-12.4-x64.tar.gz" if backend == "cuda-12.4"
                else f"llama-{tag}-bin-ubuntu-vulkan-x64.tar.gz" if backend == "vulkan"
                else f"llama-{tag}-bin-ubuntu-x64.tar.gz"
            )
            assets = [{"name": name, "browser_download_url": f"https://github.com/{PRISMML_REPO}/releases/download/{tag}/{name}"}]

    main_asset, cudart_asset = select_prismml_asset(assets)
    if not main_asset or not main_asset.get("browser_download_url"):
        raise RuntimeError("Не удалось подобрать бинарник PrismML llama.cpp под вашу платформу.")

    dl_dir = target_dir / "_archives"
    dl_dir.mkdir(parents=True, exist_ok=True)
    main_arc = dlman.download(
        key=f"prismml:{tag}:{main_asset['name']}",
        url=main_asset["browser_download_url"],
        dst=dl_dir / main_asset["name"],
        min_size=1 << 20,
        progress=progress,
        on_done=on_done,
        force=force,
        note_done=f"PrismML llama.cpp ({main_asset['name']}) готов",
    )
    _safe_extract_archive(main_arc, target_dir)
    if cudart_asset and cudart_asset.get("browser_download_url"):
        cu_arc = dlman.download(
            key=f"prismml:{tag}:{cudart_asset['name']}",
            url=cudart_asset["browser_download_url"],
            dst=dl_dir / cudart_asset["name"],
            min_size=1 << 20,
            progress=progress,
            force=force,
            note_done=f"CUDA Runtime 12.4 ({cudart_asset['name']}) готов",
        )
        _safe_extract_archive(cu_arc, target_dir)

    if not exe.exists():
        raise RuntimeError(f"Бинарник {_server_exe_name()} не найден после распаковки в {target_dir}")
    return exe


# ------------------------------------------------------------- авто-запуск и роли

def _start_compat(model_file: Path, port: int, ctx: int, ngl, plan: dict):
    """Вызов start(), совместимый с monkeypatch из тестов (без лишних kwargs)."""
    sig = inspect.signature(start)
    if "flavor" in sig.parameters:
        return start(
            model_file,
            port=port,
            ctx=ctx,
            n_gpu_layers=ngl,
            flavor=plan["flavor"],
            cache_type_k=plan["cache_type_k"],
            cache_type_v=plan["cache_type_v"],
            flash_attn=plan["flash_attn"],
        )
    return start(model_file, port=port, ctx=ctx, n_gpu_layers=ngl)


def _is_port_bound(port: int, host: str = DEFAULT_HOST) -> bool:
    """Проверить, занят ли локальный TCP-порт любым процессом."""
    import socket
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.settimeout(0.3)
            return s.connect_ex((host, int(port))) == 0
    except OSError:
        return False


def ensure_for_config() -> dict:
    """Запустить сервер по настройкам config.json, если это нужно."""
    from urllib.parse import urlparse
    from noah.config import load as _load_cfg
    from noah.modelstore import model_path_for_selected
    cfg = _load_cfg()
    brains = cfg.get("brains", {}) or {}
    local = brains.get("local", {}) or {}
    if not local.get("enabled") or local.get("provider") != "llamacpp":
        return {"started": False, "reason": "локальные мозги не включены"}
    from noah.brains.local_catalog import find_running_llama_endpoint

    base_url = str(local.get("base_url") or "").strip()
    try:
        found = find_running_llama_endpoint(base_url, str(local.get("model") or ""))
    except ValueError as exc:
        return {"started": False, "reason": str(exc)}
    if found:
        endpoint, models = found
        return {"started": True, "reason": "найден работающий llama-server",
                "port": urlparse(endpoint).port, "base_url": endpoint, "discovered_models": models}
    model_file = model_path_for_selected()
    if model_file is None or not model_file.exists():
        return {"started": False, "reason": "локальная модель ещё не установлена"}
    try:
        port = int(local.get("port") or 0)
    except Exception:
        port = 0
    base_url = str(local.get("base_url") or "").strip()
    if base_url:
        try:
            parsed_port = urlparse(base_url).port
            if parsed_port and (port == 0 or (port == DEFAULT_PORT and parsed_port != DEFAULT_PORT)):
                port = int(parsed_port)
        except Exception:
            pass
    if not port:
        port = DEFAULT_PORT
    try:
        ctx = int(local.get("num_ctx") or 4096)
    except Exception:
        ctx = 4096
    ngl = local.get("num_gpu")
    try:
        vram_cap = float(brains.get("vram_cap_gb") or 8.0)
    except Exception:
        vram_cap = 8.0
    plan = adaptive_launch_plan(
        model_file,
        ctx=ctx,
        n_gpu_layers=ngl,
        vram_cap_gb=vram_cap,
        flavor=str(local.get("flavor") or "auto"),
    )
    eff_ngl = ngl if (ngl is not None and str(ngl).strip().lower() not in ("", "auto", "-1")) else plan["n_gpu_layers"]
    if ngl == 0:
        eff_ngl = 0
    elif ngl is not None and ngl != -1:
        eff_ngl = ngl

    if is_up(port):
        return {"started": True, "reason": "уже работает", "port": port,
                "base_url": f"http://{DEFAULT_HOST}:{port}/v1"}
    if _is_port_bound(port, DEFAULT_HOST):
        for cand_port in range(port + 1, port + 11):
            if is_up(cand_port):
                return {"started": True, "reason": "уже работает", "port": cand_port,
                        "base_url": f"http://{DEFAULT_HOST}:{cand_port}/v1"}
            if not _is_port_bound(cand_port, DEFAULT_HOST):
                log.warning("Порт %s занят посторонним процессом — переключаю llama-server на порт %s", port, cand_port)
                port = cand_port
                break
    global _managed_thread
    if _managed_thread and _managed_thread.is_alive():
        return {"started": True, "reason": "запуск уже идёт", "port": port,
                "base_url": f"http://{DEFAULT_HOST}:{port}/v1"}

    def _runner():
        try:
            proc = _start_compat(model_file, port, plan["ctx"], eff_ngl, plan)
            if proc is not None and should_warmup_on_start(model_file, plan, local):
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
    return {"started": True, "reason": "запуск в фоне", "port": port,
            "base_url": f"http://{DEFAULT_HOST}:{port}/v1"}


def ensure_role_server(role: str, model_ref: str, *, cfg: dict | None = None) -> dict:
    """Адаптивно поднять llama-server для отдельной роли (напр. selfdev + Ternary-Bonsai).

    На машинах с 8 ГБ VRAM (или при лимите vram_cap_gb <= 8.0) и 16–32 ГБ ОЗУ:
      • если main работает на 8080, оценивает остаток бюджета VRAM;
      • запускает модель роли на отдельном порту (8081) с пропорциональной
        выгрузкой лишних слоёв в ОЗУ (и k/v q8_0), не мешая чату main;
      • при экстремально тесной памяти (и selfdev_swap_if_tight=True) может
        освободить/подменить порт main на время фонового цикла.
    Возвращает {'ok': bool, 'base_url': str, 'port': int, 'plan': dict, 'reason': str}.
    """
    from noah.config import load as _load_cfg
    from noah.ipw import estimate_model_vram_gb
    from noah.modelstore import resolve_model_path

    c = cfg or _load_cfg()
    brains = c.get("brains", {}) or {}
    local = brains.get("local", {}) or {}
    model_file = resolve_model_path(model_ref)
    if model_file is None or not model_file.exists():
        return {"ok": False, "base_url": "", "port": 0, "reason": f"GGUF-файл модели не найден: {model_ref}"}

    main_port = int(local.get("port") or DEFAULT_PORT)
    role_port = int(local.get("selfdev_port") or DEFAULT_SELFDEV_PORT) if role == "selfdev" else main_port + 2
    if role_port == main_port:
        role_port = main_port + 1

    try:
        vram_cap = float(brains.get("vram_cap_gb") or 8.0)
    except Exception:
        vram_cap = 8.0
    main_model = str(local.get("model") or "")
    main_vram = estimate_model_vram_gb(main_model) if is_up(main_port) else 0.0
    remaining_cap = max(2.0, round(vram_cap - main_vram, 2))

    # Проверяем, нужно ли учитывать остаток VRAM или отдельный бюджет
    plan = adaptive_launch_plan(
        model_file,
        ctx=int(local.get("num_ctx") or 4096),
        vram_cap_gb=remaining_cap,
        flavor=str(local.get("flavor") or "auto"),
    )
    # Если main работает, а на GPU совсем не осталось места (< 2.5 ГБ) -> чистая ОЗУ (ngl=0)
    if is_up(main_port) and (vram_cap - main_vram) < 2.5:
        plan["n_gpu_layers"] = "0"
        plan["mode"] = "cpu"
        plan["reason"] = f"main занимает ~{main_vram:.1f} ГБ из лимита {vram_cap:.1f} ГБ — {role} идёт в ОЗУ/ЦП"

    if is_up(role_port):
        return {
            "ok": True,
            "base_url": f"http://{DEFAULT_HOST}:{role_port}/v1",
            "port": role_port,
            "plan": plan,
            "reason": "уже работает",
        }
    try:
        start(
            model_file,
            port=role_port,
            host=DEFAULT_HOST,
            ctx=plan["ctx"],
            n_gpu_layers=plan["n_gpu_layers"],
            flavor=plan["flavor"],
            cache_type_k=plan["cache_type_k"],
            cache_type_v=plan["cache_type_v"],
            flash_attn=plan["flash_attn"],
        )
        return {
            "ok": True,
            "base_url": f"http://{DEFAULT_HOST}:{role_port}/v1",
            "port": role_port,
            "plan": plan,
            "reason": f"запущен для {role} ({plan['reason']})",
        }
    except Exception as exc:
        return {"ok": False, "base_url": "", "port": role_port, "plan": plan, "reason": str(exc)}


def ensure_vision_server(model_ref: str = "", *, cfg: dict | None = None) -> dict:
    """Адаптивно поднять llama-server на порту DEFAULT_VISION_PORT (8082) с mmproj для зрения.

    Если задана или установлена локальная VLM-модель (smolvlm-500m-vision /
    qwen25-vl-3b-vision), проверяет свободный остаток VRAM (или уходит на
    CPU если main занимает почти всю VRAM) и запускает локальный VLM-сервер.
    """
    from noah.config import load as _load_cfg
    from noah.ipw import estimate_model_vram_gb
    from noah.modelstore import is_installed, mmproj_path_for_model, resolve_model_path, vision_models

    c = cfg or _load_cfg()
    ss = c.get("screensense", {}) or {}
    brains = c.get("brains", {}) or {}
    local = brains.get("local", {}) or {}

    cand_ref = str(model_ref or ss.get("vision_model") or "").strip()
    model_file: Path | None = None
    mmproj_file: Path | None = None

    if cand_ref:
        mf = resolve_model_path(cand_ref)
        mp = mmproj_path_for_model(cand_ref)
        if mf is not None and mf.is_file() and mp is not None and mp.is_file():
            model_file, mmproj_file = mf, mp

    if model_file is None:
        # Автовыбор лучшей из уже установленных VLM-моделей (сначала более точная)
        for vspec in sorted(vision_models(), key=lambda s: -float(s.size_gb)):
            if is_installed(vspec.id):
                mf = resolve_model_path(vspec.id)
                mp = mmproj_path_for_model(vspec.id)
                if mf is not None and mp is not None:
                    model_file, mmproj_file = mf, mp
                    cand_ref = vspec.id
                    break

    if model_file is None or mmproj_file is None:
        return {
            "ok": False,
            "base_url": "",
            "port": DEFAULT_VISION_PORT,
            "reason": "локальная VLM-модель зрения (GGUF + mmproj) ещё не установлена",
        }

    try:
        v_port = int(ss.get("vision_port") or DEFAULT_VISION_PORT)
    except Exception:
        v_port = DEFAULT_VISION_PORT

    if is_up(v_port, DEFAULT_HOST):
        return {
            "ok": True,
            "base_url": f"http://{DEFAULT_HOST}:{v_port}/v1",
            "port": v_port,
            "model": cand_ref or model_file.stem,
            "reason": "сервер зрения уже работает",
        }

    main_port = int(local.get("port") or DEFAULT_PORT)
    try:
        vram_cap = float(brains.get("vram_cap_gb") or 8.0)
    except Exception:
        vram_cap = 8.0
    main_vram = estimate_model_vram_gb(str(local.get("model") or "")) if is_up(main_port) else 0.0
    rem_cap = max(1.5, round(vram_cap - main_vram, 2))
    plan = adaptive_launch_plan(
        model_file,
        ctx=4096,
        vram_cap_gb=rem_cap,
        flavor="stock",
    )
    if is_up(main_port) and (vram_cap - main_vram) < 2.2:
        plan["n_gpu_layers"] = "0"
        plan["mode"] = "cpu"
        plan["reason"] = "main использует видеопамять — зрение запускается на ЦП"

    try:
        start(
            model_file,
            port=v_port,
            host=DEFAULT_HOST,
            ctx=max(4096, int(plan["ctx"])),
            n_gpu_layers=plan["n_gpu_layers"],
            flavor=plan["flavor"],
            cache_type_k=plan["cache_type_k"],
            cache_type_v=plan["cache_type_v"],
            flash_attn=plan["flash_attn"],
            mmproj_path=mmproj_file,
        )
        return {
            "ok": True,
            "base_url": f"http://{DEFAULT_HOST}:{v_port}/v1",
            "port": v_port,
            "model": cand_ref or model_file.stem,
            "reason": f"сервер зрения запущен ({plan['reason']})",
        }
    except Exception as exc:
        return {
            "ok": False,
            "base_url": "",
            "port": v_port,
            "model": cand_ref or model_file.stem,
            "reason": str(exc),
        }


def reconfigure_for_config() -> dict:
    """Если управляемый нами llama-server уже работает и изменились
    модель/контекст/num_gpu — перезапустить его с новыми параметрами в фоне."""
    with _proc_lock:
        managed_proc = _proc
        managed_alive = managed_proc is not None and managed_proc.poll() is None
        cur_params = _running_params
    if not managed_alive or cur_params is None:
        return {"restarted": False, "reason": "управляемый сервер не активен"}
    from noah.config import load as _load_cfg
    from noah.modelstore import model_path_for_selected
    cfg = _load_cfg()
    brains = cfg.get("brains", {}) or {}
    local = brains.get("local", {}) or {}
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
    try:
        vram_cap = float(brains.get("vram_cap_gb") or 8.0)
    except Exception:
        vram_cap = 8.0
    plan = adaptive_launch_plan(
        model_file, ctx=ctx, n_gpu_layers=ngl,
        vram_cap_gb=vram_cap, flavor=str(local.get("flavor") or "auto"),
    )
    want_ngl = _gpu_layers_arg(ngl) if (ngl is not None and ngl != -1) else plan["n_gpu_layers"]
    want_params = (str(model_file.resolve()), port, DEFAULT_HOST, plan["ctx"], want_ngl)
    if want_params == cur_params:
        return {"restarted": False, "reason": "параметры не изменились"}

    def _restart():
        with _reconf_lock:
            try:
                old_port = cur_params[1]
                with _proc_lock:
                    if _proc is not managed_proc or _running_params != cur_params:
                        log.info("llama-server: прежний процесс уже сменился; перезапуск пропущен")
                        return
                    if port != old_port and _is_port_bound(port):
                        log.warning("llama-server: порт %s занят; оставлен прежний порт %s", port, old_port)
                        return
                    stop_port(old_port)
                proc = _start_compat(model_file, port, plan["ctx"], want_ngl, plan)
                if proc is None:
                    log.error("llama-server перезапуск не удался: процесс не запущен (порт %s)", port)
                    return
                if should_warmup_on_start(model_file, plan, local):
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
    return {"restarted": False, "restart_scheduled": True, "port": port, "n_gpu_layers": want_params[4]}

# Регистрация операций для noah.brains.llamacpp (разрыв цикла llamacpp <-> llama_server).
from noah import llama_ops as _llama_ops  # noqa: E402

_llama_ops.OPS = {"is_up": is_up, "ensure_for_config": ensure_for_config}

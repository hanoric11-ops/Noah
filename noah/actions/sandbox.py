"""Внутренняя песочница («клетка») Ноя.

Используется для отработки файлов, неподтверждённого кода и проверки патчей
саморазвития ДО применения на основном ПК:
  • на Windows процесс помещается в Win32 Job Object (`KILL_ON_JOB_CLOSE`,
    лимит памяти, ограничение числа дочерних процессов и убийство всего дерева);
  • на POSIX применяются `RLIMIT_AS` и новая группа процессов (`killpg`);
  • сетевые подключения в дочернем Python по умолчанию блокируются (через
    `sitecustomize.py`), либо ограничиваются белым списком `socket_guard`;
  • переменные окружения очищаются от API-ключей и секретов;
  • для тяжелых недоверенных файлов на Windows можно сгенерировать конфиг
    Windows Sandbox (`.wsb`).
"""
from __future__ import annotations

import ctypes
import json
import os
import shutil
import signal
import subprocess
import sys
import time
import uuid
from pathlib import Path

from noah.actions.registry import Action, register
from noah.paths import app_data_dir
from noah.selfdev_paths import (
    PROTECTED_SELFDEV_PATHS,
    is_protected_selfdev_path,
    normalise_selfdev_path,
    resolve_selfdev_target,
)

TIMEOUT_S = 20
LIMIT_CHARS = 4000
MEM_LIMIT_MB = 512
MAX_PROCESSES = 8
RUNS_FILE = "runs.jsonl"

_SECRET_ENV_SUFFIXES = ("_API_KEY", "_TOKEN", "_SECRET", "_PASSWORD")
_SECRET_ENV_EXACT = {
    "OLLAMA_HOST",
    "OPENROUTER_API_KEY",
    "GROQ_API_KEY",
    "DEEPSEEK_API_KEY",
    "OPENAI_API_KEY",
    "ANTHROPIC_API_KEY",
    "TELEGRAM_BOT_TOKEN",
    "DISCORD_BOT_TOKEN",
    "GH_TOKEN",
    "GITHUB_TOKEN",
}


class Win32JobObject:
    """Обёртка над Windows Job Object для жёсткого ограничения дерева процессов."""

    JOB_OBJECT_LIMIT_WORKINGSET = 0x00000001
    JOB_OBJECT_LIMIT_PROCESS_TIME = 0x00000002
    JOB_OBJECT_LIMIT_PROCESS_MEMORY = 0x00000100
    JOB_OBJECT_LIMIT_ACTIVE_PROCESS = 0x00000008
    JOB_OBJECT_LIMIT_DIE_ON_UNHANDLED_EXCEPTION = 0x00000400
    JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x00002000
    JOB_OBJECT_EXTENDED_LIMIT_INFO = 9

    def __init__(
        self,
        mem_limit_mb: int = MEM_LIMIT_MB,
        max_processes: int = MAX_PROCESSES,
        cpu_limit_s: int = TIMEOUT_S,
    ) -> None:
        self.mem_limit_mb = int(mem_limit_mb or MEM_LIMIT_MB)
        self.max_processes = int(max_processes or MAX_PROCESSES)
        self.cpu_limit_s = int(cpu_limit_s or TIMEOUT_S)
        self.handle = None
        if os.name == "nt":
            self._create()

    def _create(self) -> None:
        try:
            class _IO_COUNTERS(ctypes.Structure):
                _fields_ = [
                    ("ReadOperationCount", ctypes.c_uint64),
                    ("WriteOperationCount", ctypes.c_uint64),
                    ("OtherOperationCount", ctypes.c_uint64),
                    ("ReadTransferCount", ctypes.c_uint64),
                    ("WriteTransferCount", ctypes.c_uint64),
                    ("OtherTransferCount", ctypes.c_uint64),
                ]

            class _JOBOBJECT_BASIC_LIMIT_INFORMATION(ctypes.Structure):
                _fields_ = [
                    ("PerProcessUserTimeLimit", ctypes.c_int64),
                    ("PerJobUserTimeLimit", ctypes.c_int64),
                    ("LimitFlags", ctypes.c_uint32),
                    ("MinimumWorkingSetSize", ctypes.c_size_t),
                    ("MaximumWorkingSetSize", ctypes.c_size_t),
                    ("ActiveProcessLimit", ctypes.c_uint32),
                    ("Affinity", ctypes.c_size_t),
                    ("PriorityClass", ctypes.c_uint32),
                    ("SchedulingClass", ctypes.c_uint32),
                ]

            class _JOBOBJECT_EXTENDED_LIMIT_INFORMATION(ctypes.Structure):
                _fields_ = [
                    ("BasicLimitInformation", _JOBOBJECT_BASIC_LIMIT_INFORMATION),
                    ("IoInfo", _IO_COUNTERS),
                    ("ProcessMemoryLimit", ctypes.c_size_t),
                    ("JobMemoryLimit", ctypes.c_size_t),
                    ("PeakProcessMemoryUsed", ctypes.c_size_t),
                    ("PeakJobMemoryUsed", ctypes.c_size_t),
                ]

            kernel32 = ctypes.windll.kernel32
            h = kernel32.CreateJobObjectW(None, None)
            if not h:
                return
            info = _JOBOBJECT_EXTENDED_LIMIT_INFORMATION()
            flags = (
                self.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
                | self.JOB_OBJECT_LIMIT_PROCESS_MEMORY
                | self.JOB_OBJECT_LIMIT_PROCESS_TIME
                | self.JOB_OBJECT_LIMIT_ACTIVE_PROCESS
                | self.JOB_OBJECT_LIMIT_DIE_ON_UNHANDLED_EXCEPTION
            )
            info.BasicLimitInformation.LimitFlags = flags
            info.BasicLimitInformation.PerProcessUserTimeLimit = max(1, self.cpu_limit_s) * 10_000_000
            info.BasicLimitInformation.ActiveProcessLimit = max(1, self.max_processes)
            mem_bytes = max(64, self.mem_limit_mb) * 1024 * 1024
            info.ProcessMemoryLimit = mem_bytes
            info.JobMemoryLimit = mem_bytes
            ok = kernel32.SetInformationJobObject(
                h,
                self.JOB_OBJECT_EXTENDED_LIMIT_INFO,
                ctypes.byref(info),
                ctypes.sizeof(info),
            )
            if ok:
                self.handle = h
            else:
                kernel32.CloseHandle(h)
        except Exception:
            self.handle = None

    def assign(self, pid: int) -> bool:
        if os.name != "nt" or not self.handle:
            return False
        try:
            kernel32 = ctypes.windll.kernel32
            PROCESS_SET_QUOTA = 0x0100
            PROCESS_TERMINATE = 0x0001
            p_handle = kernel32.OpenProcess(PROCESS_SET_QUOTA | PROCESS_TERMINATE, False, int(pid))
            if not p_handle:
                return False
            try:
                return bool(kernel32.AssignProcessToJobObject(self.handle, p_handle))
            finally:
                kernel32.CloseHandle(p_handle)
        except Exception:
            return False

    def terminate(self) -> None:
        if os.name != "nt" or not self.handle:
            return
        try:
            ctypes.windll.kernel32.TerminateJobObject(self.handle, 1)
        except Exception:
            pass

    def close(self) -> None:
        if os.name != "nt" or not self.handle:
            return
        try:
            ctypes.windll.kernel32.CloseHandle(self.handle)
        except Exception:
            pass
        self.handle = None


def _sandbox_dir() -> str:
    d = os.path.join(str(app_data_dir()), "sandbox")
    try:
        os.makedirs(d, exist_ok=True)
    except Exception:
        pass
    return d


def _selfdev_project_root() -> Path:
    """Canonical project root used by proposal and patch path checks."""
    return Path(__file__).resolve().parent.parent.parent


def _runs_path() -> str:
    return os.path.join(_sandbox_dir(), RUNS_FILE)


def _record(entry: dict) -> None:
    try:
        with open(_runs_path(), "a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except Exception:
        pass


def _mem_limit():
    """Pre-exec: лимит памяти для процесса песочницы (POSIX)."""
    import resource

    def _limit():
        try:
            limit = MEM_LIMIT_MB * 1024 * 1024
            resource.setrlimit(resource.RLIMIT_AS, (limit, limit))
        except Exception:
            pass
    return _limit


def _new_workdir() -> str:
    tmp = os.path.join(_sandbox_dir(), f"run_{int(time.time() * 1000)}")
    try:
        os.makedirs(tmp, exist_ok=True)
    except Exception as exc:
        raise RuntimeError(f"не удалось создать каталог — {exc}")
    return tmp


def _sanitized_sandbox_env(tmp_dir: str, *, allow_network: bool = False, extra_pythonpath: list[str] | None = None) -> dict[str, str]:
    """Окружение песочницы без секретов и с сетевой защитой sitecustomize."""
    env = dict(os.environ)
    for k in list(env.keys()):
        ku = k.upper()
        if ku in _SECRET_ENV_EXACT or ku.endswith(_SECRET_ENV_SUFFIXES):
            env.pop(k, None)
    env["NOAH_SANDBOX"] = "1"
    env["NOAH_SANDBOX_NET"] = "whitelist" if allow_network else "deny"
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    pp_parts = [tmp_dir] + list(extra_pythonpath or [])
    env["PYTHONPATH"] = os.pathsep.join(pp_parts)
    env["NOAH_SANDBOX_EXTRA_PYTHONPATH"] = os.pathsep.join(list(extra_pythonpath or []))
    return env


def _write_sandbox_boot(
    tmp_dir: str,
    *,
    target_script: str = "",
    target_module: str = "",
) -> str:
    """Создать обёртку запуска, которая загружает sitecustomize даже при Windows ._pth."""
    boot_path = os.path.join(tmp_dir, "_noah_sb_boot.py")
    code = (
        "import importlib.util, os, runpy, sys\n"
        "for _s in (sys.stdout, sys.stderr):\n"
        "    try:\n"
        "        _s.reconfigure(encoding='utf-8', errors='replace')\n"
        "    except Exception:\n"
        "        pass\n"
        "_sb_dir = os.path.dirname(os.path.abspath(__file__))\n"
        "_extra = [p for p in os.environ.get('NOAH_SANDBOX_EXTRA_PYTHONPATH', '').split(os.pathsep) if p]\n"
        "for _p in reversed([_sb_dir] + _extra):\n"
        "    if _p not in sys.path:\n"
        "        sys.path.insert(0, _p)\n"
        "_sc_path = os.path.join(_sb_dir, 'sitecustomize.py')\n"
        "if os.path.isfile(_sc_path):\n"
        "    _spec = importlib.util.spec_from_file_location('sitecustomize', _sc_path)\n"
        "    if _spec is not None and _spec.loader is not None:\n"
        "        _mod = importlib.util.module_from_spec(_spec)\n"
        "        sys.modules.setdefault('sitecustomize', _mod)\n"
        "        _spec.loader.exec_module(_mod)\n"
        f"_script = {target_script!r}\n"
        f"_mod_name = {target_module!r}\n"
        "if _script:\n"
        "    sys.argv = [_script]\n"
        "    runpy.run_path(_script, run_name='__main__')\n"
        "elif _mod_name:\n"
        "    sys.argv = [_mod_name]\n"
        "    runpy.run_module(_mod_name, run_name='__main__', alter_sys=True)\n"
    )
    Path(boot_path).write_text(code, encoding="utf-8")
    return boot_path


def _write_network_guard_sitecustomize(tmp_dir: str) -> None:
    """Инъекция принудительной блокировки сети (или socket_guard) в Python песочницы."""
    code = (
        "import os, socket\n"
        "_mode = os.environ.get('NOAH_SANDBOX_NET', 'deny')\n"
        "if _mode == 'whitelist':\n"
        "    try:\n"
        "        from noah.supervisor import install_socket_guard\n"
        "        install_socket_guard()\n"
        "    except Exception:\n"
        "        _mode = 'deny'\n"
        "if _mode == 'deny':\n"
        "    _orig_connect = socket.socket.connect\n"
        "    _orig_connect_ex = socket.socket.connect_ex\n"
        "    def _is_local(addr):\n"
        "        if not isinstance(addr, tuple) or not addr:\n"
        "            return False\n"
        "        h = str(addr[0] or '').lower()\n"
        "        return h in ('127.0.0.1', '::1', 'localhost')\n"
        "    def _blocked_connect(self, addr):\n"
        "        if not _is_local(addr):\n"
        "            raise OSError(f'Песочница Ноя: исходящее соединение к {addr} запрещено')\n"
        "        return _orig_connect(self, addr)\n"
        "    def _blocked_connect_ex(self, addr):\n"
        "        if not _is_local(addr):\n"
        "            return 1\n"
        "        return _orig_connect_ex(self, addr)\n"
        "    socket.socket.connect = _blocked_connect\n"
        "    socket.socket.connect_ex = _blocked_connect_ex\n"
    )
    Path(tmp_dir, "sitecustomize.py").write_text(code, encoding="utf-8")


def _run_isolated_subprocess(
    argv: list[str],
    cwd: str,
    *,
    timeout: int,
    env: dict[str, str] | None = None,
) -> tuple[int, str]:
    """Кроссплатформенный изолированный запуск с Win32 Job Object / POSIX RLIMIT_AS."""
    job = Win32JobObject() if os.name == "nt" else None
    kw: dict = {
        "cwd": cwd,
        "stdout": subprocess.PIPE,
        "stderr": subprocess.PIPE,
        "text": True,
        "encoding": "utf-8",
        "errors": "replace",
        "shell": False,
    }
    if env is not None:
        kw["env"] = env
    if os.name == "posix":
        kw["preexec_fn"] = _mem_limit()
        kw["start_new_session"] = True

    proc = subprocess.Popen(argv, **kw)
    if job is not None:
        job.assign(proc.pid)
    try:
        stdout, stderr = proc.communicate(timeout=timeout)
        out = (stdout or "") + (("\n[stderr]\n" + stderr) if stderr else "")
        return int(proc.returncode or 0), out[:LIMIT_CHARS]
    except subprocess.TimeoutExpired:
        if job is not None:
            job.terminate()
        if os.name == "posix":
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except Exception:
                proc.kill()
        else:
            proc.kill()
        try:
            proc.communicate(timeout=2)
        except Exception:
            pass
        raise
    finally:
        if job is not None:
            job.close()


def sandbox_capabilities() -> dict:
    """Сведения об изоляции песочницы на текущей платформе."""
    wsb_path = shutil.which("WindowsSandbox.exe")
    return {
        "platform": sys.platform,
        "isolation": "win32_job_object" if os.name == "nt" else "posix_rlimit_pgid",
        "mem_limit_mb": MEM_LIMIT_MB,
        "max_processes": MAX_PROCESSES,
        "network_guard": "socket_deny_by_default",
        "windows_sandbox_available": bool(wsb_path),
    }


def build_wsb_config(
    mapped_folder: str | Path,
    *,
    read_only: bool = True,
    memory_mb: int = 1024,
    enable_networking: bool = False,
) -> str:
    """Сформировать конфиг Windows Sandbox (.wsb) для недоверенных файлов."""
    from xml.sax.saxutils import escape as _xml_escape
    folder = _xml_escape(str(Path(mapped_folder).resolve()))
    ro = "true" if read_only else "false"
    net = "Enable" if enable_networking else "Disable"
    mem = max(512, int(memory_mb or 1024))
    return (
        "<Configuration>\n"
        "  <VGpu>Disable</VGpu>\n"
        f"  <Networking>{net}</Networking>\n"
        f"  <MemoryInMB>{mem}</MemoryInMB>\n"
        "  <MappedFolders>\n"
        "    <MappedFolder>\n"
        f"      <HostFolder>{folder}</HostFolder>\n"
        f"      <ReadOnly>{ro}</ReadOnly>\n"
        "    </MappedFolder>\n"
        "  </MappedFolders>\n"
        "</Configuration>\n"
    )


def sandbox_status() -> str:
    """Доступность и уровень изоляции песочницы."""
    try:
        d = _sandbox_dir()
        caps = sandbox_capabilities()
        return (
            f"Песочница: доступна, каталог {d}. "
            f"Изоляция: {caps['isolation']} (память {MEM_LIMIT_MB} МБ, "
            f"сеть: {caps['network_guard']}, тайм-аут {TIMEOUT_S} с, "
            f"лимит вывода {LIMIT_CHARS} симв.)."
        )
    except Exception as exc:
        return f"Песочница: ошибка — {type(exc).__name__}: {exc}"


def _parse_command(command) -> list[str]:
    if isinstance(command, (list, tuple)):
        return [str(x) for x in command if str(x).strip()]
    return [p for p in str(command or "").split() if p]


def sandbox_run(command, timeout: int = 0) -> str:
    """Запустить команду в песочнице (confirm)."""
    argv = _parse_command(command)
    if not argv:
        return "Песочница: пустая команда — ничего не выполнено."
    to = max(1, min(int(timeout or TIMEOUT_S), 300))
    try:
        tmp = _new_workdir()
    except Exception as exc:
        return f"Песочница: {exc}"
    _write_network_guard_sitecustomize(tmp)
    env = _sanitized_sandbox_env(tmp, allow_network=False)
    started = time.time()
    try:
        rc, out = _run_isolated_subprocess(argv, tmp, timeout=to, env=env)
        elapsed = round(time.time() - started, 2)
        _record({"cmd": argv, "ok": rc == 0, "rc": rc, "elapsed": elapsed, "ts": started})
        verdict = "OK" if rc == 0 else f"код {rc}"
        return (
            f"Песочница: выполнено ({verdict}, {elapsed} с). "
            f"Вывод:\n{out if out.strip() else '(пуст)'}"
        )
    except subprocess.TimeoutExpired:
        elapsed = round(time.time() - started, 2)
        _record({"cmd": argv, "ok": False, "rc": None, "elapsed": elapsed, "ts": started, "error": "timeout"})
        return f"Песочница: команда не завершилась за {to} с — прервано."
    except FileNotFoundError:
        _record({"cmd": argv, "ok": False, "rc": None, "ts": started, "error": "not_found"})
        return f"Песочница: команда не найдена — {argv[0]}."
    except Exception as exc:
        _record({"cmd": argv, "ok": False, "rc": None, "ts": started, "error": type(exc).__name__})
        return f"Песочница: ошибка выполнения — {type(exc).__name__}: {exc}"


def sandbox_python(code: str, timeout: int = 0, allow_network: bool = False) -> str:
    """Запустить Python-код в песочнице с сетевой и ресурсной изоляцией (confirm)."""
    src = str(code or "").strip()
    if not src:
        return "Песочница: пустой код — ничего не выполнено."
    to = max(1, min(int(timeout or TIMEOUT_S), 300))
    try:
        tmp = _new_workdir()
    except Exception as exc:
        return f"Песочница: {exc}"
    _write_network_guard_sitecustomize(tmp)
    py_file = os.path.join(tmp, "run.py")
    try:
        with open(py_file, "w", encoding="utf-8") as f:
            f.write(src)
    except Exception as exc:
        return f"Песочница: не удалось записать код — {exc}"
    repo_root = str(Path(__file__).resolve().parent.parent.parent)
    env = _sanitized_sandbox_env(tmp, allow_network=bool(allow_network), extra_pythonpath=[repo_root])
    boot_file = _write_sandbox_boot(tmp, target_script=py_file)
    argv = [sys.executable, boot_file]
    started = time.time()
    try:
        rc, out = _run_isolated_subprocess(argv, tmp, timeout=to, env=env)
        elapsed = round(time.time() - started, 2)
        _record({"cmd": argv, "ok": rc == 0, "rc": rc, "elapsed": elapsed, "ts": started, "kind": "python"})
        verdict = "OK" if rc == 0 else f"код {rc}"
        return (
            f"Песочница: код выполнен ({verdict}, {elapsed} с). "
            f"Вывод:\n{out if out.strip() else '(пуст)'}"
        )
    except subprocess.TimeoutExpired:
        elapsed = round(time.time() - started, 2)
        _record({"cmd": argv, "ok": False, "rc": None, "elapsed": elapsed, "ts": started, "error": "timeout", "kind": "python"})
        return f"Песочница: код не завершился за {to} с — прервано."
    except Exception as exc:
        _record({"cmd": argv, "ok": False, "rc": None, "ts": started, "error": type(exc).__name__, "kind": "python"})
        return f"Песочница: ошибка выполнения — {type(exc).__name__}: {exc}"


def test_patch_in_sandbox(
    patch_files: dict[str, str] | None = None,
    *,
    run_selftest: bool = True,
    timeout: int = 30,
) -> dict:
    """Испытать патч саморазвития/самообновления в изолированной песочнице ДО применения.

    Запрещает патчи, затрагивающие неприкосновенные файлы Надзирателя
    (`noah/supervisor.py`, `noah/supervisor_worker.py`).
    """
    normalised_patch: dict[str, str] = {}
    seen_paths: set[str] = set()
    try:
        project_root = _selfdev_project_root().resolve()
        patch_items = (patch_files or {}).items()
        for rel_raw, content in patch_items:
            rel = normalise_selfdev_path(rel_raw)
            path_key = rel.casefold()
            if path_key in seen_paths:
                return {"ok": False, "error": f"Повторяющийся путь патча: {rel_raw}"}
            seen_paths.add(path_key)
            if is_protected_selfdev_path(rel):
                return {
                    "ok": False,
                    "error": f"Файл {rel} защищён политикой Надзирателя и не может изменяться патчем саморазвития.",
                }
            try:
                resolve_selfdev_target(project_root, rel)
            except (TypeError, ValueError, PermissionError) as exc:
                return {
                    "ok": False,
                    "stage": "path_policy",
                    "file": rel,
                    "error": str(exc),
                }
            normalised_patch[rel] = str(content)
    except (AttributeError, TypeError, ValueError, OSError) as exc:
        return {"ok": False, "error": f"Недопустимый путь патча: {exc}"}

    try:
        sandbox_root = Path(_sandbox_dir()).resolve()
        staging_parent = sandbox_root / "selfupdate_test"
        staging_parent.mkdir(parents=True, exist_ok=True)
        if staging_parent.resolve(strict=True) != staging_parent:
            return {
                "ok": False,
                "stage": "path_policy",
                "error": "Каталог проверки патча не должен быть symlink.",
            }
    except (OSError, RuntimeError) as exc:
        return {"ok": False, "stage": "error", "output": str(exc)}

    staging: Path | None = None
    for _attempt in range(16):
        candidate = staging_parent / f"stage_{uuid.uuid4().hex}"
        try:
            candidate.mkdir(mode=0o700)
            staging = candidate
            break
        except FileExistsError:
            continue
        except OSError as exc:
            return {"ok": False, "stage": "error", "output": str(exc)}
    if staging is None:
        return {"ok": False, "stage": "error", "output": "Не удалось выделить новый каталог проверки."}
    try:
        staging_root = staging.resolve(strict=True)
        if staging_root.parent != staging_parent:
            shutil.rmtree(staging, ignore_errors=True)
            return {
                "ok": False,
                "stage": "path_policy",
                "error": "Каталог проверки вышел за пределы песочницы.",
            }
    except (OSError, RuntimeError) as exc:
        shutil.rmtree(staging, ignore_errors=True)
        return {"ok": False, "stage": "error", "output": str(exc)}

    written: list[str] = []

    try:
        for rel, content in normalised_patch.items():
            dst, _canonical_rel = resolve_selfdev_target(
                staging_root, rel, protected_root=project_root,
            )
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_text(content, encoding="utf-8")
            written.append(rel)

        # Компилируем все добавленные .py в staging
        for rel in written:
            if rel.endswith(".py"):
                rc_c, out_c = _run_isolated_subprocess(
                    [sys.executable, "-m", "py_compile", str(staging_root / rel)],
                    str(staging_root),
                    timeout=10,
                )
                if rc_c != 0:
                    return {"ok": False, "stage": "py_compile", "file": rel, "output": out_c}

        if not run_selftest:
            return {"ok": True, "stage": "py_compile", "files": written, "output": "Синтаксис проверен в песочнице."}

        _write_network_guard_sitecustomize(str(staging_root))
        env = _sanitized_sandbox_env(
            str(staging_root), allow_network=False, extra_pythonpath=[str(project_root)],
        )
        boot_file = _write_sandbox_boot(str(staging_root), target_module="noah.mind.selftest")
        rc, out = _run_isolated_subprocess(
            [sys.executable, boot_file],
            str(staging_root),
            timeout=max(5, min(int(timeout or 30), 120)),
            env=env,
        )
        return {
            "ok": rc == 0,
            "stage": "selftest",
            "files": written,
            "rc": rc,
            "output": out,
        }
    except subprocess.TimeoutExpired:
        return {"ok": False, "stage": "timeout", "files": written, "output": "Тайм-аут проверки патча в песочнице."}
    except Exception as exc:
        return {"ok": False, "stage": "error", "files": written, "output": f"{type(exc).__name__}: {exc}"}
    finally:
        try:
            shutil.rmtree(staging_root, ignore_errors=True)
        except Exception:
            pass


def sandbox_list(limit: int = 10) -> str:
    """Последние запуски песочницы (safe)."""
    path = _runs_path()
    if not os.path.isfile(path):
        return "Песочница: запусков пока нет."
    limit = max(1, min(int(limit or 10), 100))
    try:
        with open(path, encoding="utf-8") as f:
            lines = [ln for ln in f.readlines() if ln.strip()][-limit:]
    except Exception as exc:
        return f"Песочница: ошибка чтения журнала — {exc}"
    rows = []
    for ln in lines:
        try:
            e = json.loads(ln)
            cmd = " ".join(e.get("cmd", []))
            rows.append(f"• {'OK' if e.get('ok') else 'FAIL'} {e.get('elapsed', '?')} с: {cmd[:80]}")
        except Exception:
            pass
    return f"Песочница: {len(rows)} последних запусков:\n" + "\n".join(rows)


def _sandbox_workdir() -> str:
    """Постоянный каталог файлов песочницы (отделен от запусков)."""
    d = os.path.join(_sandbox_dir(), "files")
    try:
        os.makedirs(d, exist_ok=True)
    except Exception:
        pass
    return d


def sandbox_files(action: str = "list", filename: str = "", content: str = "") -> str:
    """Файлы песочницы (list | write | clean | wsb)."""
    a = str(action or "list").strip().lower()
    workdir = _sandbox_workdir()
    if a == "wsb":
        wsb_path = os.path.join(workdir, "noah_sandbox.wsb")
        cfg_xml = build_wsb_config(workdir, read_only=True, memory_mb=1024, enable_networking=False)
        Path(wsb_path).write_text(cfg_xml, encoding="utf-8")
        return f"Песочница: профиль Windows Sandbox сохранён в {wsb_path}."
    if a == "write":
        name = os.path.basename(str(filename or "").strip())
        if not name or not content:
            return "Песочница: нужны filename и content для записи."
        if os.path.isabs(str(filename or "")) or ".." in str(filename or ""):
            return "Песочница: недопустимое имя файла."
        path = os.path.join(workdir, name)
        try:
            with open(path, "w", encoding="utf-8") as f:
                f.write(str(content)[:100000])
        except Exception as exc:
            return f"Песочница: не удалось записать файл — {exc}"
        return f"Песочница: файл «{name}» записан в клетку ({len(str(content))} симв.)."
    if a == "clean":
        removed = 0
        try:
            for name in os.listdir(workdir):
                p = os.path.join(workdir, name)
                if os.path.isfile(p):
                    os.remove(p)
                    removed += 1
        except Exception as exc:
            return f"Песочница: ошибка очистки — {exc}"
        return f"Песочница: очищено файлов: {removed}."
    try:
        names = sorted(os.listdir(workdir))
    except Exception as exc:
        return f"Песочница: ошибка чтения каталога — {exc}"
    files = [n for n in names if os.path.isfile(os.path.join(workdir, n))]
    if not files:
        return "Песочница: файлов в клетке пока нет."
    rows = []
    for n in files:
        size = os.path.getsize(os.path.join(workdir, n))
        rows.append(f"• {n} ({size} байт)")
    return f"Песочница: файлов в клетке: {len(files)}:\n" + "\n".join(rows)


register(Action(
    name="sandbox_status",
    description="Проверить доступность и изоляцию песочницы (клетки) Ноя.",
    parameters={"type": "object", "properties": {}, "required": []},
    risk="safe",
    func=sandbox_status,
))

register(Action(
    name="sandbox_run",
    description="Выполнить команду в изолированной песочнице (требует подтверждения).",
    parameters={
        "type": "object",
        "properties": {
            "command": {"type": "array", "description": "Команда как список аргументов (без shell)."},
            "timeout": {"type": "integer", "description": "Тайм-аут в секундах (1-300).", "default": TIMEOUT_S},
        },
        "required": ["command"],
    },
    risk="confirm",
    func=sandbox_run,
    details_fn=lambda a: [f"Команда: {' '.join(a.get('command', []))[:200]}"],
))

register(Action(
    name="sandbox_python",
    description="Запустить Python-код в песочнице (клетки) Ноя — для отработки и тестирования (требует подтверждения).",
    parameters={
        "type": "object",
        "properties": {
            "code": {"type": "string", "description": "Python-код для выполнения в песочнице."},
            "timeout": {"type": "integer", "description": "Тайм-аут в секундах (1-300).", "default": TIMEOUT_S},
            "allow_network": {"type": "boolean", "description": "Разрешить ли только белый список сети (по умолчанию сеть закрыта).", "default": False},
        },
        "required": ["code"],
    },
    risk="confirm",
    func=sandbox_python,
    details_fn=lambda a: [f"Код: {str(a.get('code', ''))[:200]}"],
))

register(Action(
    name="sandbox_files",
    description="Файлы песочницы: просмотр, запись в «клетку», генерация .wsb, очистка.",
    parameters={
        "type": "object",
        "properties": {
            "action": {"type": "string", "description": "list/write/clean/wsb.", "default": "list"},
            "filename": {"type": "string", "description": "Имя файла (без пути).", "default": ""},
            "content": {"type": "string", "description": "Содержимое для записи.", "default": ""},
        },
        "required": [],
    },
    risk=lambda a: "confirm" if str(a.get("action", "list")).lower() in ("write", "clean", "wsb") else "safe",
    func=sandbox_files,
    details_fn=lambda a: [f"Действие: {a.get('action', 'list')}", f"Файл: {a.get('filename', '')}"],
))

def sandbox_verify_patch(patch_files: dict[str, str] | None = None, run_selftest: bool = True) -> str:
    """Проверить сборку/патч в изолированной песочнице selfupdate_test."""
    res = test_patch_in_sandbox(patch_files=patch_files, run_selftest=bool(run_selftest))
    if res.get("ok"):
        return f"Проверка в песочнице (selfupdate_test) пройдена ({res.get('stage')}):\n{res.get('output', '')}"
    return f"Проверка в песочнице провалилась ({res.get('stage', 'error')}): {res.get('error') or res.get('output', '')}"


class EvolutionWorktree:
    """Изолированный worktree для безопасной проверки патчей самоэволюции.

    Создаёт отдельную рабочую копию проекта в `data/sandbox/worktrees/<id>`
    (через `git worktree` при явном запросе или мгновенный снимок дерева `noah/`
    + `tests/`), накладывает патч, категорически запрещает трогать файлы
    Надзирателя и полностью очищается при выходе из `with`-блока.
    """

    PROTECTED_PATHS = PROTECTED_SELFDEV_PATHS

    def __init__(self, repo_root: Path | None = None, *, use_git: bool = False) -> None:
        self.repo_root = Path(repo_root or Path(__file__).resolve().parent.parent.parent).resolve()
        self.use_git = bool(use_git)
        self.wt_dir = Path(_sandbox_dir()).resolve() / "worktrees" / f"wt_{uuid.uuid4().hex}"
        self._git_created = False
        self.written_files: list[str] = []

    def create(self, patch_files: dict[str, str] | None = None,
               include_tests: bool = False) -> Path:
        normalised_patch: dict[str, str] = {}
        seen_paths: set[str] = set()
        try:
            patch_items = (patch_files or {}).items()
        except AttributeError as exc:
            raise ValueError("patch_files must be a mapping") from exc
        for rel_raw, content in patch_items:
            rel = normalise_selfdev_path(rel_raw)
            path_key = rel.casefold()
            if path_key in seen_paths:
                raise ValueError(f"Повторяющийся путь патча: {rel_raw}")
            seen_paths.add(path_key)
            if is_protected_selfdev_path(rel):
                raise PermissionError(
                    f"Файл {rel} защищён Надзирателем и не может изменяться самоэволюцией."
                )
            # Check the source tree too: a safe-looking path may be a symlink
            # or hard link to a protected file before the isolated copy exists.
            resolve_selfdev_target(self.repo_root, rel)
            normalised_patch[rel] = str(content)

        self.wt_dir.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        if self.wt_dir.parent.resolve(strict=True) != self.wt_dir.parent:
            raise ValueError("Worktree directory must not traverse symlinks")
        if self.wt_dir.exists() or self.wt_dir.is_symlink():
            raise FileExistsError("Worktree destination already exists")
        if self.use_git and (self.repo_root / ".git").exists():
            try:
                rc, _ = _run_isolated_subprocess(
                    ["git", "worktree", "add", "--detach", str(self.wt_dir), "HEAD"],
                    str(self.repo_root),
                    timeout=20,
                )
                if rc == 0:
                    self._git_created = True
            except Exception:
                self._git_created = False

        if not self._git_created:
            self.wt_dir.mkdir(mode=0o700)
            resolved_wt_dir = self.wt_dir.resolve(strict=True)
            if resolved_wt_dir.parent != self.wt_dir.parent:
                raise ValueError("Worktree directory escaped its trusted root")
            self.wt_dir = resolved_wt_dir
            ign = shutil.ignore_patterns("__pycache__", "*.pyc", "*.pyo")
            src_noah = self.repo_root / "noah"
            if src_noah.is_dir():
                shutil.copytree(src_noah, self.wt_dir / "noah", ignore=ign, dirs_exist_ok=True)
            if include_tests and (self.repo_root / "tests").is_dir():
                shutil.copytree(self.repo_root / "tests", self.wt_dir / "tests", ignore=ign, dirs_exist_ok=True)

        self.written_files = []
        for rel, content in normalised_patch.items():
            dst, _canonical_rel = resolve_selfdev_target(self.wt_dir, rel)
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_text(str(content), encoding="utf-8")
            self.written_files.append(rel)
        return self.wt_dir

    def cleanup(self) -> None:
        if self._git_created:
            try:
                _run_isolated_subprocess(
                    ["git", "worktree", "remove", "--force", str(self.wt_dir)],
                    str(self.repo_root),
                    timeout=15,
                )
            except Exception:
                pass
            self._git_created = False
        shutil.rmtree(self.wt_dir, ignore_errors=True)

    def __enter__(self) -> "EvolutionWorktree":
        return self

    def __exit__(self, *_exc) -> None:
        self.cleanup()


def safe_test_supervisor(
    worktree_dir: str | Path,
    *,
    changed_files: list[str] | None = None,
    test_targets: list[str] | None = None,
    run_selftest: bool = True,
    timeout: int = 60,
) -> dict:
    """Супервизор автотестов для worktree: py_compile + selftest + pytest без сети."""
    wt = Path(worktree_dir).resolve()
    started = time.time()
    steps: list[dict] = []
    sandbox_data = wt / ".sandbox_data"
    sandbox_data.mkdir(parents=True, exist_ok=True)

    _write_network_guard_sitecustomize(str(wt))
    env = _sanitized_sandbox_env(str(wt), allow_network=False, extra_pythonpath=[str(wt)])
    env["NOAH_DATA_DIR"] = str(sandbox_data)

    # Шаг 1: синтаксическая проверка изменённых .py файлов
    for rel in (changed_files or []):
        if not str(rel).endswith(".py"):
            continue
        target = wt / str(rel)
        rc_c, out_c = _run_isolated_subprocess(
            [sys.executable, "-m", "py_compile", str(target)],
            str(wt),
            timeout=15,
            env=env,
        )
        steps.append({"step": f"py_compile:{rel}", "ok": rc_c == 0, "rc": rc_c, "output": out_c[:800]})
        if rc_c != 0:
            return {
                "ok": False,
                "passed": False,
                "stage": "py_compile",
                "steps": steps,
                "output": out_c,
                "elapsed_s": round(time.time() - started, 2),
            }

    # Шаг 2: noah.mind.selftest внутри изолированного worktree
    if run_selftest:
        rc_s, out_s = _run_isolated_subprocess(
            [sys.executable, "-m", "noah.mind.selftest"],
            str(wt),
            timeout=max(10, min(int(timeout or 60), 120)),
            env=env,
        )
        steps.append({"step": "selftest", "ok": rc_s == 0, "rc": rc_s, "output": out_s[:1200]})
        if rc_s != 0:
            return {
                "ok": False,
                "passed": False,
                "stage": "selftest",
                "steps": steps,
                "output": out_s,
                "elapsed_s": round(time.time() - started, 2),
            }

    # Шаг 3: pytest по целевым тестам (если указаны)
    targets = [str(t).strip() for t in (test_targets or []) if str(t).strip()]
    if targets:
        rc_p, out_p = _run_isolated_subprocess(
            [sys.executable, "-m", "pytest", *targets, "-q"],
            str(wt),
            timeout=max(15, min(int(timeout or 60), 180)),
            env=env,
        )
        steps.append({"step": "pytest", "ok": rc_p == 0, "rc": rc_p, "output": out_p[:1500]})
        if rc_p != 0:
            return {
                "ok": False,
                "passed": False,
                "stage": "pytest",
                "steps": steps,
                "output": out_p,
                "elapsed_s": round(time.time() - started, 2),
            }

    return {
        "ok": True,
        "passed": True,
        "stage": "complete",
        "steps": steps,
        "output": steps[-1]["output"] if steps else "Ок",
        "elapsed_s": round(time.time() - started, 2),
    }


register(Action(
    name="sandbox_list",
    description="Список последних запусков песочницы.",
    parameters={
        "type": "object",
        "properties": {"limit": {"type": "integer", "description": "Сколько (1-100).", "default": 10}},
        "required": [],
    },
    risk="safe",
    func=sandbox_list,
))

register(Action(
    name="sandbox_verify_patch",
    description="Проверить патч или текущую сборку Ноя в изолированной копии selfupdate_test (py_compile + selftest).",
    parameters={
        "type": "object",
        "properties": {
            "patch_files": {"type": "object", "description": "Словарь {относительный_путь: содержимое_файла}"},
            "run_selftest": {"type": "boolean", "description": "Запускать ли noah.mind.selftest", "default": True},
        },
    },
    risk=lambda a: "confirm" if (a or {}).get("patch_files") else "safe",
    func=sandbox_verify_patch,
))

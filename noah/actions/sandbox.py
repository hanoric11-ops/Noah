"""Внутренняя песочница («клетка») Ноя.

Используется для отработки файлов, неподтверждённого кода и проверки патчей
саморазвития ДО применения на основном ПК:
  • на Windows процесс помещается в Win32 Job Object (`KILL_ON_JOB_CLOSE`,
    лимит памяти, ограничение числа дочерних процессов и убийство всего дерева);
  • на POSIX применяются `RLIMIT_AS` и новая группа процессов (`killpg`);
  • на Linux при поддержке Landlock ABI 2 + seccomp дочернему процессу
    ограничивается файловая запись выделенным workdir; selfdev-тесты без этого отказаны;
  • сетевые подключения в дочернем Python по умолчанию блокируются (через
    `sitecustomize.py`), либо ограничиваются белым списком `socket_guard`;
  • переменные окружения очищаются от API-ключей и секретов;
  • для тяжелых недоверенных файлов на Windows можно сгенерировать конфиг
    Windows Sandbox (`.wsb`).
"""
from __future__ import annotations

import ctypes
import errno
import json
import os
import shutil
import signal
import stat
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


class FilesystemIsolationError(RuntimeError):
    """Raised when a requested kernel-level filesystem policy cannot be applied."""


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

_LANDLOCK_CREATE_RULESET = 444
_LANDLOCK_ADD_RULE = 445
_LANDLOCK_RESTRICT_SELF = 446
_LANDLOCK_CREATE_RULESET_VERSION = 1
_LANDLOCK_RULE_PATH_BENEATH = 1
_LANDLOCK_PR_SET_NO_NEW_PRIVS = 38
_LANDLOCK_ACCESS_FS_WRITE_FILE = 1 << 1
_LANDLOCK_ACCESS_FS_REMOVE_DIR = 1 << 4
_LANDLOCK_ACCESS_FS_REMOVE_FILE = 1 << 5
_LANDLOCK_ACCESS_FS_MAKE_CHAR = 1 << 6
_LANDLOCK_ACCESS_FS_MAKE_DIR = 1 << 7
_LANDLOCK_ACCESS_FS_MAKE_REG = 1 << 8
_LANDLOCK_ACCESS_FS_MAKE_SOCK = 1 << 9
_LANDLOCK_ACCESS_FS_MAKE_FIFO = 1 << 10
_LANDLOCK_ACCESS_FS_MAKE_BLOCK = 1 << 11
_LANDLOCK_ACCESS_FS_MAKE_SYM = 1 << 12
_LANDLOCK_ACCESS_FS_REFER = 1 << 13
_LANDLOCK_ACCESS_FS_TRUNCATE = 1 << 14


class _LandlockRulesetAttr(ctypes.Structure):
    _fields_ = [
        ("handled_access_fs", ctypes.c_uint64),
        ("handled_access_net", ctypes.c_uint64),
    ]


class _LandlockPathBeneathAttr(ctypes.Structure):
    _fields_ = [
        ("allowed_access", ctypes.c_uint64),
        ("parent_fd", ctypes.c_int32),
    ]


class _SockFilter(ctypes.Structure):
    _fields_ = [
        ("code", ctypes.c_ushort),
        ("jt", ctypes.c_ubyte),
        ("jf", ctypes.c_ubyte),
        ("k", ctypes.c_uint32),
    ]


class _SockFprog(ctypes.Structure):
    _fields_ = [
        ("length", ctypes.c_ushort),
        ("filter", ctypes.POINTER(_SockFilter)),
    ]


_SECCOMP_MODE_FILTER = 2
_PR_SET_SECCOMP = 22
_BPF_LD_W_ABS = 0x20
_BPF_JMP_JEQ_K = 0x15
_BPF_ALU_AND_K = 0x54
_BPF_JMP_JSET_K = 0x45
_BPF_RET_K = 0x06
_SECCOMP_RET_ERRNO = 0x00050000
_SECCOMP_RET_ALLOW = 0x7FFF0000
_FS_METADATA_IOCTL_REQUESTS = (
    0x40086602,  # FS_IOC_SETFLAGS
    0x401C5820,  # FS_IOC_FSSETXATTR
    0x800C6613,  # FS_IOC_SET_ENCRYPTION_POLICY
    0x40806685,  # FS_IOC_ENABLE_VERITY
    0x40087602,  # FS_IOC_SETVERSION
)
_FS_IOCTL_MAGIC_TYPES = (0x66, 0x58, 0x94, 0xF5)  # ext/generic FS, XFS, Btrfs, F2FS


def _landlock_abi_version() -> int:
    """Return the supported Landlock ABI, or zero for an unknown Linux ABI."""
    if not sys.platform.startswith("linux") or not hasattr(os, "uname"):
        return 0
    # syscall numbers 444-446 are shared by these two supported 64-bit ABIs.
    # Fail closed on other architectures rather than probing unrelated syscalls.
    if os.uname().machine.lower() not in {"x86_64", "amd64", "aarch64", "arm64"}:
        return 0
    libc = ctypes.CDLL(None, use_errno=True)
    ctypes.set_errno(0)
    version = int(libc.syscall(
        _LANDLOCK_CREATE_RULESET, ctypes.c_void_p(), ctypes.c_size_t(0),
        ctypes.c_uint(_LANDLOCK_CREATE_RULESET_VERSION),
    ))
    return version if version > 0 else 0


def _filesystem_write_isolation_available() -> bool:
    """Require Landlock ABI 2 so cross-boundary hard links/renames are denied."""
    return (
        _landlock_abi_version() >= 2
        and bool(getattr(os, "O_PATH", 0))
        and hasattr(os, "O_CLOEXEC")
    )


def _landlock_restrict_process_writes(write_roots: tuple[str, ...]) -> None:
    """Deny filesystem writes outside explicit roots in the current process tree."""
    abi = _landlock_abi_version()
    if abi < 2 or not getattr(os, "O_PATH", 0):
        raise RuntimeError("Landlock ABI 2 with hardlink/rename controls is unavailable")

    handled = (
        _LANDLOCK_ACCESS_FS_WRITE_FILE
        | _LANDLOCK_ACCESS_FS_REMOVE_DIR
        | _LANDLOCK_ACCESS_FS_REMOVE_FILE
        | _LANDLOCK_ACCESS_FS_MAKE_CHAR
        | _LANDLOCK_ACCESS_FS_MAKE_DIR
        | _LANDLOCK_ACCESS_FS_MAKE_REG
        | _LANDLOCK_ACCESS_FS_MAKE_SOCK
        | _LANDLOCK_ACCESS_FS_MAKE_FIFO
        | _LANDLOCK_ACCESS_FS_MAKE_BLOCK
        | _LANDLOCK_ACCESS_FS_MAKE_SYM
    )
    if abi >= 2:
        handled |= _LANDLOCK_ACCESS_FS_REFER
    if abi >= 3:
        handled |= _LANDLOCK_ACCESS_FS_TRUNCATE

    libc = ctypes.CDLL(None, use_errno=True)
    attr = _LandlockRulesetAttr(handled, 0)
    attr_size = ctypes.sizeof(attr)
    ctypes.set_errno(0)
    ruleset_fd = int(libc.syscall(
        _LANDLOCK_CREATE_RULESET, ctypes.byref(attr), ctypes.c_size_t(attr_size),
        ctypes.c_uint(0),
    ))
    if ruleset_fd < 0:
        err = ctypes.get_errno()
        raise OSError(err, os.strerror(err), "landlock_create_ruleset")

    try:
        path_flag = getattr(os, "O_PATH", 0)
        if not path_flag:
            raise RuntimeError("O_PATH is unavailable for Landlock rules")
        for root in write_roots:
            root_path = Path(root).resolve(strict=True)
            if not root_path.is_dir():
                raise NotADirectoryError(str(root_path))
            parent_fd = os.open(root_path, path_flag | os.O_CLOEXEC)
            try:
                rule = _LandlockPathBeneathAttr(handled, parent_fd)
                ctypes.set_errno(0)
                result = int(libc.syscall(
                    _LANDLOCK_ADD_RULE, ruleset_fd,
                    ctypes.c_uint(_LANDLOCK_RULE_PATH_BENEATH),
                    ctypes.byref(rule), ctypes.c_uint(0),
                ))
                if result < 0:
                    err = ctypes.get_errno()
                    raise OSError(err, os.strerror(err), f"landlock_add_rule:{root_path}")
            finally:
                os.close(parent_fd)

        ctypes.set_errno(0)
        if int(libc.prctl(_LANDLOCK_PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0)) < 0:
            err = ctypes.get_errno()
            raise OSError(err, os.strerror(err), "prctl(PR_SET_NO_NEW_PRIVS)")
        ctypes.set_errno(0)
        if int(libc.syscall(_LANDLOCK_RESTRICT_SELF, ruleset_fd, ctypes.c_uint(0))) < 0:
            err = ctypes.get_errno()
            raise OSError(err, os.strerror(err), "landlock_restrict_self")
    finally:
        os.close(ruleset_fd)

    _install_seccomp_fs_metadata_deny()


def _filesystem_mutator_syscalls() -> tuple[int, tuple[int, ...]]:
    """Return audit-arch and syscall numbers for mutators Landlock does not cover."""
    machine = os.uname().machine.lower()
    if machine in {"x86_64", "amd64"}:
        return 0xC000003E, (
            90, 91, 92, 93, 94,      # chmod/fchmod/chown/fchown/lchown
            132,                      # utime
            188, 189, 190,            # setxattr/lsetxattr/fsetxattr
            197, 198, 199,            # removexattr/lremovexattr/fremovexattr
            235, 260, 261, 268, 280,  # utimes/fchownat/futimesat/fchmodat/utimensat
            303, 304,                 # name_to_handle_at/open_by_handle_at
            425, 426, 427,            # io_uring_setup/enter/register
            452,                      # fchmodat2
        )
    if machine in {"aarch64", "arm64"}:
        return 0xC00000B7, (
            52, 53, 54, 55,           # fchmod/fchmodat/fchownat/fchown
            5, 6, 7,                  # setxattr/lsetxattr/fsetxattr
            14, 15, 16,               # removexattr/lremovexattr/fremovexattr
            88,                       # utimensat
            265,                      # open_by_handle_at
            425, 426, 427,            # io_uring_setup/enter/register
            452,                      # fchmodat2
        )
    raise RuntimeError("No seccomp filesystem-mutation policy for this Linux ABI")


def _install_seccomp_fs_metadata_deny() -> None:
    """Block metadata mutators and filesystem ioctl families after Landlock."""
    audit_arch, denied_syscalls = _filesystem_mutator_syscalls()
    deny = _SECCOMP_RET_ERRNO | errno.EPERM
    instructions = [
        _SockFilter(_BPF_LD_W_ABS, 0, 0, 4),  # seccomp_data.arch
        _SockFilter(_BPF_JMP_JEQ_K, 1, 0, audit_arch),
        _SockFilter(_BPF_RET_K, 0, 0, deny),
        _SockFilter(_BPF_LD_W_ABS, 0, 0, 0),  # seccomp_data.nr
    ]
    if audit_arch == 0xC000003E:
        # Reject x32 syscall numbers; the filter uses the x86_64 syscall table.
        instructions.extend((
            _SockFilter(_BPF_JMP_JSET_K, 0, 1, 0x40000000),
            _SockFilter(_BPF_RET_K, 0, 0, deny),
        ))

    ioctl_number = 16 if audit_arch == 0xC000003E else 29
    ioctl_block_length = 2 + 2 * (
        len(_FS_METADATA_IOCTL_REQUESTS) + len(_FS_IOCTL_MAGIC_TYPES)
    )
    # Keep harmless terminal/pipe ioctls working, but reject known metadata
    # setters and whole filesystem ioctl families that can mutate external state.
    instructions.extend((
        _SockFilter(_BPF_JMP_JEQ_K, 0, ioctl_block_length, ioctl_number),
        _SockFilter(_BPF_LD_W_ABS, 0, 0, 24),  # seccomp_data.args[1]: request
    ))
    for request in _FS_METADATA_IOCTL_REQUESTS:
        instructions.extend((
            _SockFilter(_BPF_JMP_JEQ_K, 0, 1, request),
            _SockFilter(_BPF_RET_K, 0, 0, deny),
        ))
    instructions.append(_SockFilter(_BPF_ALU_AND_K, 0, 0, 0xFF00))
    for magic in _FS_IOCTL_MAGIC_TYPES:
        instructions.extend((
            _SockFilter(_BPF_JMP_JEQ_K, 0, 1, magic << 8),
            _SockFilter(_BPF_RET_K, 0, 0, deny),
        ))

    for number in denied_syscalls:
        instructions.extend((
            _SockFilter(_BPF_JMP_JEQ_K, 0, 1, number),
            _SockFilter(_BPF_RET_K, 0, 0, deny),
        ))
    instructions.append(_SockFilter(_BPF_RET_K, 0, 0, _SECCOMP_RET_ALLOW))
    filters = (_SockFilter * len(instructions))(*instructions)
    program = _SockFprog(len(instructions), filters)

    libc = ctypes.CDLL(None, use_errno=True)
    ctypes.set_errno(0)
    if int(libc.prctl(
        _PR_SET_SECCOMP, _SECCOMP_MODE_FILTER, ctypes.byref(program), 0, 0,
    )) < 0:
        err = ctypes.get_errno()
        raise OSError(err, os.strerror(err), "prctl(PR_SET_SECCOMP)")


def _isolated_preexec(write_roots: tuple[str, ...] | None = None):
    """Combine resource limits with an optional inherited Landlock policy."""
    limit_memory = _mem_limit()

    def apply_limits() -> None:
        limit_memory()
        if write_roots is not None:
            _landlock_restrict_process_writes(write_roots)

    return apply_limits


def _validate_exclusive_write_tree(root: str | Path) -> Path:
    """Reject symlinks and hardlinked files before parent-side writes or execution."""
    raw_root = Path(root)
    resolved_root = raw_root.resolve(strict=True)
    if raw_root.absolute() != resolved_root or not resolved_root.is_dir():
        raise ValueError("Writable tree must be a canonical directory")

    def fail_walk(exc: OSError) -> None:
        raise exc

    for directory, dirnames, filenames in os.walk(
        resolved_root, topdown=True, followlinks=False, onerror=fail_walk,
    ):
        parent = Path(directory)
        for name in dirnames:
            entry = parent / name
            mode = entry.lstat().st_mode
            if stat.S_ISLNK(mode):
                raise ValueError(f"Writable tree contains a symlink: {entry}")
            if not stat.S_ISDIR(mode):
                raise ValueError(f"Writable tree contains a non-directory: {entry}")
        for name in filenames:
            entry = parent / name
            info = entry.lstat()
            if stat.S_ISLNK(info.st_mode):
                raise ValueError(f"Writable tree contains a symlink: {entry}")
            if not stat.S_ISREG(info.st_mode):
                raise ValueError(f"Writable tree contains a non-regular file: {entry}")
            if info.st_nlink != 1:
                raise ValueError(f"Writable tree contains a hardlinked file: {entry}")
    return resolved_root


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
    base = Path(_sandbox_dir()).resolve(strict=True)
    for _attempt in range(16):
        tmp = base / f"run_{uuid.uuid4().hex}"
        try:
            tmp.mkdir(mode=0o700)
            resolved = tmp.resolve(strict=True)
            if resolved.parent != base:
                raise RuntimeError("sandbox work directory escaped its root")
            return str(resolved)
        except FileExistsError:
            continue
        except Exception as exc:
            raise RuntimeError(f"не удалось создать каталог — {exc}") from exc
    raise RuntimeError("не удалось выделить уникальный каталог песочницы")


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


def _prepare_sandbox_runtime(
    tmp_dir: str | Path,
    *,
    allow_network: bool = False,
    extra_pythonpath: list[str] | None = None,
) -> tuple[Path, dict[str, str]]:
    """Prepare private writable data/tmp folders and the sanitized child env."""
    root = Path(tmp_dir).resolve(strict=True)
    if not root.is_dir():
        raise NotADirectoryError(str(root))
    data_dir = root / ".sandbox_data"
    tmp_path = root / ".sandbox_tmp"
    for directory in (data_dir, tmp_path):
        directory.mkdir(mode=0o700, exist_ok=True)
        if directory.is_symlink() or directory.resolve(strict=True) != directory:
            raise ValueError(f"Sandbox scratch directory is not canonical: {directory}")

    _write_network_guard_sitecustomize(str(root))
    env = _sanitized_sandbox_env(
        str(root), allow_network=allow_network, extra_pythonpath=extra_pythonpath,
    )
    env["NOAH_DATA_DIR"] = str(data_dir)
    env["TMPDIR"] = env["TEMP"] = env["TMP"] = str(tmp_path)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    return root, env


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
    writable_roots: list[str | Path] | tuple[str | Path, ...] | None = None,
) -> tuple[int, str]:
    """Run with resource limits and optional kernel-enforced write roots."""
    roots: tuple[str, ...] | None = None
    if writable_roots is not None:
        if not _filesystem_write_isolation_available():
            raise RuntimeError("Landlock write isolation is unavailable on this host")
        roots = tuple(str(Path(root).resolve(strict=True)) for root in writable_roots)
        if not roots:
            raise ValueError("At least one writable root is required")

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
        kw["preexec_fn"] = _isolated_preexec(roots)
        kw["start_new_session"] = True
    elif roots is not None:
        raise RuntimeError("Landlock write isolation requires Linux")

    try:
        proc = subprocess.Popen(argv, **kw)
    except subprocess.SubprocessError as exc:
        if roots is not None:
            raise FilesystemIsolationError(
                f"Could not install Landlock filesystem policy: {exc}"
            ) from exc
        raise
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
        "filesystem_write_isolation": (
            "landlock_abi2+seccomp" if _filesystem_write_isolation_available() else "unavailable"
        ),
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
            f"Изоляция: {caps['isolation']}, запись FS: {caps['filesystem_write_isolation']} "
            f"(память {MEM_LIMIT_MB} МБ, сеть: {caps['network_guard']}, "
            f"тайм-аут {TIMEOUT_S} с, "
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
        _, env = _prepare_sandbox_runtime(tmp, allow_network=False)
    except Exception as exc:
        return f"Песочница: {exc}"
    started = time.time()
    try:
        rc, out = _run_isolated_subprocess(
            argv,
            tmp,
            timeout=to,
            env=env,
            writable_roots=[tmp] if _filesystem_write_isolation_available() else None,
        )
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
        _, env = _prepare_sandbox_runtime(
            tmp,
            allow_network=bool(allow_network),
            extra_pythonpath=[str(_selfdev_project_root())],
        )
    except Exception as exc:
        return f"Песочница: {exc}"
    py_file = os.path.join(tmp, "run.py")
    try:
        with open(py_file, "x", encoding="utf-8") as f:
            f.write(src)
    except Exception as exc:
        return f"Песочница: не удалось записать код — {exc}"
    boot_file = _write_sandbox_boot(tmp, target_script=py_file)
    argv = [sys.executable, boot_file]
    started = time.time()
    try:
        rc, out = _run_isolated_subprocess(
            argv,
            tmp,
            timeout=to,
            env=env,
            writable_roots=[tmp] if _filesystem_write_isolation_available() else None,
        )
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

    if (
        run_selftest
        and sys.platform.startswith("linux")
        and not _filesystem_write_isolation_available()
    ):
        return {
            "ok": False,
            "stage": "filesystem_isolation",
            "error": "Self-test was not run: kernel write isolation is unavailable.",
        }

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

        try:
            _validate_exclusive_write_tree(staging_root)
        except (OSError, RuntimeError, TypeError, ValueError) as exc:
            return {
                "ok": False,
                "stage": "path_policy",
                "files": written,
                "error": str(exc),
            }

        # Compile added Python files only after validating the writable tree.
        for rel in written:
            if rel.endswith(".py"):
                rc_c, out_c = _run_isolated_subprocess(
                    [sys.executable, "-m", "py_compile", str(staging_root / rel)],
                    str(staging_root),
                    timeout=10,
                    writable_roots=(
                        [staging_root]
                        if _filesystem_write_isolation_available() else None
                    ),
                )
                if rc_c != 0:
                    return {"ok": False, "stage": "py_compile", "file": rel, "output": out_c}

        if not run_selftest:
            return {"ok": True, "stage": "py_compile", "files": written, "output": "Синтаксис проверен в песочнице."}

        try:
            _validate_exclusive_write_tree(staging_root)
            _, env = _prepare_sandbox_runtime(
                staging_root,
                allow_network=False,
                extra_pythonpath=[str(project_root)],
            )
            _validate_exclusive_write_tree(staging_root)
        except (OSError, RuntimeError, TypeError, ValueError) as exc:
            return {
                "ok": False,
                "stage": "path_policy",
                "files": written,
                "error": str(exc),
            }
        boot_file = _write_sandbox_boot(str(staging_root), target_module="noah.mind.selftest")
        rc, out = _run_isolated_subprocess(
            [sys.executable, boot_file],
            str(staging_root),
            timeout=max(5, min(int(timeout or 30), 120)),
            env=env,
            writable_roots=(
                [staging_root] if _filesystem_write_isolation_available() else None
            ),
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
    except FilesystemIsolationError as exc:
        return {
            "ok": False,
            "stage": "filesystem_isolation",
            "files": written,
            "output": str(exc),
        }
    except subprocess.SubprocessError as exc:
        return {
            "ok": False,
            "stage": "error",
            "files": written,
            "output": f"{type(exc).__name__}: {exc}",
        }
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
    details_fn=lambda a: [
        "План: выполнить Python-код в изолированной песочнице.",
        f"Лимит времени: {max(1, min(300, int(a.get('timeout', TIMEOUT_S) or TIMEOUT_S)))} с.",
        f"Доступ к сети: {'разрешён по whitelist' if a.get('allow_network', False) else 'запрещён'}.",
        f"Код: {str(a.get('code', ''))[:200]}",
    ],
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
            try:
                src_noah = self.repo_root / "noah"
                if src_noah.is_symlink():
                    raise ValueError("Source noah directory must not be a symlink")
                if src_noah.is_dir():
                    shutil.copytree(
                        src_noah,
                        self.wt_dir / "noah",
                        ignore=ign,
                        symlinks=True,
                        dirs_exist_ok=False,
                    )
                src_tests = self.repo_root / "tests"
                if include_tests and src_tests.is_symlink():
                    raise ValueError("Source tests directory must not be a symlink")
                if include_tests and src_tests.is_dir():
                    shutil.copytree(
                        src_tests,
                        self.wt_dir / "tests",
                        ignore=ign,
                        symlinks=True,
                        dirs_exist_ok=False,
                    )
            except Exception:
                shutil.rmtree(self.wt_dir, ignore_errors=True)
                raise

        try:
            _validate_exclusive_write_tree(self.wt_dir)
        except Exception:
            self.cleanup()
            raise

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


def _safe_test_targets(
    worktree: Path,
    test_targets: list[str] | None,
    *,
    protected_root: Path,
) -> list[str]:
    """Accept pytest node IDs only when their backing paths stay in the worktree."""
    if test_targets is None:
        return []
    raw_targets = [test_targets] if isinstance(test_targets, str) else list(test_targets)
    safe_targets: list[str] = []
    for raw_target in raw_targets:
        token = str(raw_target).strip()
        if not token:
            continue
        if token.startswith("-"):
            raise ValueError("Pytest options are not allowed in test_targets")
        pieces = token.split("::")
        rel = normalise_selfdev_path(pieces[0])
        target, _ = resolve_selfdev_target(
            worktree, rel, protected_root=protected_root,
        )
        if not target.exists() or not (target.is_file() or target.is_dir()):
            raise ValueError(f"Pytest target does not exist in the worktree: {rel}")
        for node in pieces[1:]:
            if not node or any(char in node for char in ("/", chr(92), "\x00")):
                raise ValueError("Invalid pytest node selector")
        safe_targets.append(rel + "".join(f"::{node}" for node in pieces[1:]))
    return safe_targets


def safe_test_supervisor(
    worktree_dir: str | Path,
    *,
    changed_files: list[str] | None = None,
    test_targets: list[str] | None = None,
    run_selftest: bool = True,
    timeout: int = 60,
) -> dict:
    """Супервизор автотестов для worktree: py_compile + selftest + pytest без сети."""
    started = time.time()
    steps: list[dict] = []
    try:
        sandbox_root = Path(_sandbox_dir()).resolve()
        worktrees_root = sandbox_root / "worktrees"
        if worktrees_root.resolve(strict=True) != worktrees_root:
            raise ValueError("Worktree root must not be a symlink")
        raw_worktree = Path(worktree_dir)
        wt = raw_worktree.resolve(strict=True)
        if wt.parent != worktrees_root or raw_worktree.absolute() != wt:
            raise ValueError("Test directory is not a canonical self-development worktree")
        project_root = _selfdev_project_root().resolve()
    except (OSError, RuntimeError, TypeError, ValueError) as exc:
        return {
            "ok": False,
            "passed": False,
            "stage": "path_policy",
            "steps": steps,
            "output": str(exc),
            "elapsed_s": round(time.time() - started, 2),
        }

    try:
        targets = _safe_test_targets(wt, test_targets, protected_root=project_root)
    except (OSError, RuntimeError, TypeError, ValueError) as exc:
        return {
            "ok": False,
            "passed": False,
            "stage": "path_policy",
            "steps": steps,
            "output": str(exc),
            "elapsed_s": round(time.time() - started, 2),
        }

    if (
        (run_selftest or targets)
        and sys.platform.startswith("linux")
        and not _filesystem_write_isolation_available()
    ):
        return {
            "ok": False,
            "passed": False,
            "stage": "filesystem_isolation",
            "steps": steps,
            "output": "Refusing to execute self-development code without kernel write isolation.",
            "elapsed_s": round(time.time() - started, 2),
        }

    try:
        resolve_selfdev_target(
            wt, ".sandbox_data", protected_root=project_root,
        )
        resolve_selfdev_target(
            wt, ".sandbox_tmp", protected_root=project_root,
        )
        resolve_selfdev_target(
            wt, "sitecustomize.py", protected_root=project_root,
        )
        _validate_exclusive_write_tree(wt)
        _, env = _prepare_sandbox_runtime(
            wt,
            allow_network=False,
            extra_pythonpath=[str(wt)],
        )
        _validate_exclusive_write_tree(wt)
    except (OSError, RuntimeError, TypeError, ValueError) as exc:
        return {
            "ok": False,
            "passed": False,
            "stage": "path_policy",
            "steps": steps,
            "output": str(exc),
            "elapsed_s": round(time.time() - started, 2),
        }

    # Step 1: compile only canonical paths inside the isolated worktree.
    for raw_rel in (changed_files or []):
        try:
            rel = normalise_selfdev_path(raw_rel)
            if not rel.endswith(".py"):
                continue
            target, _ = resolve_selfdev_target(
                wt, rel, protected_root=project_root,
            )
        except (OSError, RuntimeError, TypeError, ValueError) as exc:
            return {
                "ok": False,
                "passed": False,
                "stage": "path_policy",
                "steps": steps,
                "output": str(exc),
                "elapsed_s": round(time.time() - started, 2),
            }
        try:
            rc_c, out_c = _run_isolated_subprocess(
                [sys.executable, "-m", "py_compile", str(target)],
                str(wt),
                timeout=15,
                env=env,
                writable_roots=[wt] if _filesystem_write_isolation_available() else None,
            )
        except FilesystemIsolationError as exc:
            return {
                "ok": False,
                "passed": False,
                "stage": "filesystem_isolation",
                "steps": steps,
                "output": str(exc),
                "elapsed_s": round(time.time() - started, 2),
            }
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
        try:
            rc_s, out_s = _run_isolated_subprocess(
                [sys.executable, "-m", "noah.mind.selftest"],
                str(wt),
                timeout=max(10, min(int(timeout or 60), 120)),
                env=env,
                writable_roots=[wt] if _filesystem_write_isolation_available() else None,
            )
        except FilesystemIsolationError as exc:
            return {
                "ok": False,
                "passed": False,
                "stage": "filesystem_isolation",
                "steps": steps,
                "output": str(exc),
                "elapsed_s": round(time.time() - started, 2),
            }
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
    if targets:
        try:
            rc_p, out_p = _run_isolated_subprocess(
                [sys.executable, "-m", "pytest", *targets, "-q"],
                str(wt),
                timeout=max(15, min(int(timeout or 60), 180)),
                env=env,
                writable_roots=[wt] if _filesystem_write_isolation_available() else None,
            )
        except FilesystemIsolationError as exc:
            return {
                "ok": False,
                "passed": False,
                "stage": "filesystem_isolation",
                "steps": steps,
                "output": str(exc),
                "elapsed_s": round(time.time() - started, 2),
            }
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

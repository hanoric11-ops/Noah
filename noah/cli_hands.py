"""CLI-адаптер для приложений (паттерн hkuds/cli-anything, Этап 3).

Единый управляемый слой запуска CLI-приложений без ``shell=True``:
  • каталог безопасных CLI-профилей приложений (``git``, ``python``, ``ffmpeg``,
    ``ollama``, ``docker``, ``gh``, ``node``, ``npm``, ``pip``, ``code`` и др.);
  • генерация структурных MCP-описаний CLI-обёрток (``describe_app``, ``generate_wrapper``);
  • проверка аргументов на shell-инъекции, запрещённые флаги и превышение таймаута;
  • выполнение через ``subprocess.run(argv, shell=False, timeout=...)`` с ограничением вывода.
"""
from __future__ import annotations

import shutil
import subprocess
import sys
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path

_BAD_TOKENS = (";", "&&", "||", "|", "`", "$(", "\n", "\r")
_DANGEROUS_FLAGS = ("--no-preserve-root", "rm -rf", "format ", "mkfs", "dd if=")
MAX_OUTPUT_CHARS = 4000


@dataclass(frozen=True)
class CLIAppSpec:
    app: str
    executable: str
    description: str
    safe_subcommands: tuple[str, ...] = ()
    default_timeout: int = 20


BUILTIN_CLI_APPS: dict[str, CLIAppSpec] = {
    "python": CLIAppSpec(
        app="python",
        executable=sys.executable,
        description="Локальный интерпретатор Python",
        safe_subcommands=("--version", "-V"),
    ),
    "git": CLIAppSpec(
        app="git",
        executable="git",
        description="Система контроля версий Git",
        safe_subcommands=("status", "log", "diff", "branch", "show", "--version"),
    ),
    "gh": CLIAppSpec(
        app="gh",
        executable="gh",
        description="GitHub CLI (PR, issues, checks)",
        safe_subcommands=("pr", "issue", "repo", "status", "--version"),
    ),
    "ollama": CLIAppSpec(
        app="ollama",
        executable="ollama",
        description="Управление локальными моделями Ollama",
        safe_subcommands=("list", "ps", "show", "--version"),
    ),
    "ffmpeg": CLIAppSpec(
        app="ffmpeg",
        executable="ffmpeg",
        description="Обработка видео и аудио (мультимедиа)",
        safe_subcommands=("-version", "-formats"),
        default_timeout=60,
    ),
    "docker": CLIAppSpec(
        app="docker",
        executable="docker",
        description="Контейнеры Docker",
        safe_subcommands=("ps", "images", "version", "info"),
    ),
    "node": CLIAppSpec(
        app="node",
        executable="node",
        description="Среда выполнения Node.js",
        safe_subcommands=("--version", "-v"),
    ),
    "npm": CLIAppSpec(
        app="npm",
        executable="npm",
        description="Пакетный менеджер npm",
        safe_subcommands=("--version", "list", "outdated"),
    ),
    "code": CLIAppSpec(
        app="code",
        executable="code",
        description="Редактор VS Code (открытие файлов/проектов)",
        safe_subcommands=("--version", "--list-extensions"),
    ),
}


@dataclass
class CLIResult:
    ok: bool
    app: str
    argv: list[str] = field(default_factory=list)
    returncode: int | None = None
    output: str = ""
    error: str = ""
    elapsed_s: float = 0.0

    def to_dict(self) -> dict:
        return asdict(self)


def validate_cli_args(app: str, args: list[str] | tuple[str, ...] | str) -> tuple[bool, list[str], str]:
    """Проверить имя приложения и аргументы без shell."""
    app_key = str(app or "").strip().lower()
    spec = BUILTIN_CLI_APPS.get(app_key)
    if spec is None:
        return False, [], f"Неизвестный CLI-профиль «{app_key}». Доступно: {', '.join(sorted(BUILTIN_CLI_APPS))}."

    if isinstance(args, str):
        parsed = [p for p in args.split() if p]
    elif isinstance(args, (list, tuple)):
        parsed = [str(x) for x in args if str(x).strip()]
    else:
        return False, [], "Аргументы должны быть списком строк или строкой."

    joined = " ".join(parsed).lower()
    for bad in _BAD_TOKENS:
        if bad in joined:
            return False, [], f"Обнаружен запрещённый символ/оператор «{bad}» в аргументах CLI."
    for df in _DANGEROUS_FLAGS:
        if df in joined:
            return False, [], f"Опасная комбинация в аргументах CLI: «{df}»."

    if app_key == "python" and "-c" in parsed:
        return False, [], "Прямой флаг python -c запрещён в cli_hands: используйте code_action / sandbox_python."

    return True, [spec.executable] + parsed, ""


class CLIHands:
    """Унифицированный фасад запуска CLI-приложений в стиле cli-anything."""

    def list_apps(self) -> list[dict]:
        rows: list[dict] = []
        for name, spec in sorted(BUILTIN_CLI_APPS.items()):
            exe = spec.executable if Path(spec.executable).is_file() else shutil.which(spec.executable)
            rows.append({
                "app": name,
                "available": bool(exe),
                "executable": exe or spec.executable,
                "description": spec.description,
                "safe_subcommands": list(spec.safe_subcommands),
            })
        return rows

    def discover_installed_clis(self, extra_candidates: tuple[str, ...] = ()) -> list[dict]:
        """Автообнаружение установленных CLI-инструментов в PATH (паттерн cli-anything)."""
        candidates = (
            "python", "git", "gh", "ollama", "ffmpeg", "docker", "node", "npm", "code",
            "curl", "rg", "jq", "uv", "pip", "cmake", "cargo", "go", "sqlite3", "tesseract",
        ) + tuple(extra_candidates or ())
        seen: set[str] = set()
        found: list[dict] = []
        for cmd in candidates:
            key = str(cmd).strip().lower()
            if not key or key in seen:
                continue
            seen.add(key)
            spec = BUILTIN_CLI_APPS.get(key)
            exe = (
                spec.executable if (spec and Path(spec.executable).is_file())
                else shutil.which(spec.executable if spec else key)
            )
            if exe:
                found.append({
                    "app": key,
                    "executable": exe,
                    "managed": spec is not None,
                    "description": spec.description if spec else f"Обнаруженный системный CLI ({key})",
                })
        return found

    def inspect_cli_help(self, app: str, timeout: int = 8) -> dict:
        """Считать `--help` у управляемой утилиты и выделить подкоманды/флаги для MCP."""
        app_key = str(app or "").strip().lower()
        spec = BUILTIN_CLI_APPS.get(app_key)
        if spec is None:
            return {"ok": False, "app": app_key, "error": f"Неизвестный CLI-профиль «{app_key}»."}
        exe = spec.executable if Path(spec.executable).is_file() else shutil.which(spec.executable)
        if not exe:
            return {"ok": False, "app": app_key, "error": f"Исполняемый файл «{spec.executable}» не найден."}
        help_flag = "-h" if app_key == "ffmpeg" else "--help"
        try:
            proc = subprocess.run(
                [exe, help_flag],
                capture_output=True,
                text=True,
                timeout=max(2, min(15, int(timeout))),
                shell=False,
            )
            txt = ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip()[:MAX_OUTPUT_CHARS]
        except Exception as exc:
            return {"ok": False, "app": app_key, "error": str(exc)}
        import re as _re
        flags = sorted(set(_re.findall(r"(?<!\S)(--?[a-zA-Z0-9][a-zA-Z0-9_-]{0,28})", txt)))[:40]
        subcmds: list[str] = []
        for line in txt.splitlines():
            m = _re.match(r"^\s{2,6}([a-z][a-z0-9_-]{1,20})\s{2,}\S", line)
            if m:
                subcmds.append(m.group(1))
        return {
            "ok": True,
            "app": app_key,
            "flags": flags,
            "subcommands": list(dict.fromkeys(subcmds))[:25],
            "help_preview": txt[:1200],
        }

    def describe_app(self, app: str) -> dict | None:
        spec = BUILTIN_CLI_APPS.get(str(app or "").strip().lower())
        if spec is None:
            return None
        exe = spec.executable if Path(spec.executable).is_file() else shutil.which(spec.executable)
        return {
            "app": spec.app,
            "available": bool(exe),
            "executable": exe or spec.executable,
            "description": spec.description,
            "safe_subcommands": list(spec.safe_subcommands),
            "default_timeout": spec.default_timeout,
            "mcp_schema": {
                "name": f"cli_{spec.app}",
                "description": f"{spec.description} (через CLI без shell)",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "args": {"type": "array", "items": {"type": "string"}},
                        "cwd": {"type": "string"},
                    },
                    "required": ["args"],
                },
            },
        }

    def run(
        self,
        app: str,
        args: list[str] | tuple[str, ...] | str,
        *,
        cwd: str | None = None,
        timeout: int | None = None,
        runner=subprocess.run,
    ) -> CLIResult:
        ok, argv, err = validate_cli_args(app, args)
        app_key = str(app or "").strip().lower()
        if not ok:
            return CLIResult(ok=False, app=app_key, error=err)

        spec = BUILTIN_CLI_APPS[app_key]
        if cwd:
            p = Path(cwd)
            if not p.is_dir():
                return CLIResult(ok=False, app=app_key, argv=argv, error=f"Рабочий каталог не существует: {cwd}")
            work_dir = str(p)
        else:
            work_dir = None

        to = max(1, min(120, int(timeout or spec.default_timeout)))
        t0 = time.monotonic()
        try:
            proc = runner(
                argv,
                cwd=work_dir,
                capture_output=True,
                text=True,
                timeout=to,
                shell=False,
            )
            elapsed = round(time.monotonic() - t0, 3)
            out = (proc.stdout or "") + (("\n[stderr]\n" + proc.stderr) if proc.stderr else "")
            out = out[:MAX_OUTPUT_CHARS]
            return CLIResult(
                ok=(proc.returncode == 0),
                app=app_key,
                argv=argv,
                returncode=proc.returncode,
                output=out.strip(),
                error="" if proc.returncode == 0 else f"Код выхода {proc.returncode}",
                elapsed_s=elapsed,
            )
        except subprocess.TimeoutExpired:
            return CLIResult(
                ok=False,
                app=app_key,
                argv=argv,
                error=f"Превышен таймаут CLI ({to} с).",
                elapsed_s=round(time.monotonic() - t0, 3),
            )
        except FileNotFoundError:
            return CLIResult(
                ok=False,
                app=app_key,
                argv=argv,
                error=f"Утилита «{spec.executable}» не найдена в системе.",
                elapsed_s=round(time.monotonic() - t0, 3),
            )
        except Exception as exc:
            return CLIResult(
                ok=False,
                app=app_key,
                argv=argv,
                error=f"{type(exc).__name__}: {exc}",
                elapsed_s=round(time.monotonic() - t0, 3),
            )


def is_safe_cli_invocation(app: str, args: list[str] | tuple[str, ...] | str) -> bool:
    """Проверить, относится ли вызов строго к read-only подкомандам."""
    ok, argv, _ = validate_cli_args(app, args)
    if not ok or len(argv) < 2:
        return False
    spec = BUILTIN_CLI_APPS.get(str(app or "").strip().lower())
    if spec is None:
        return False
    first = argv[1].lower()
    if first in spec.safe_subcommands:
        if str(app).lower() == "gh":
            # Только read-only подкоманды gh (list/view/status)
            sub = argv[2].lower() if len(argv) > 2 else ""
            return first in ("status", "--version") or sub in ("list", "view", "status")
        if str(app).lower() == "git" and first == "branch":
            return len(argv) == 2 or any(f in argv[2:] for f in ("--list", "-a", "-r", "--show-current"))
        return True
    return False

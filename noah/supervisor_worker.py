"""Изолированный процесс Надзирателя (Этап 2 п. 2.1).

Независимый демон-страж со следующими гарантиями:
  1) Запускается как ОТДЕЛЬНЫЙ процесс с санитизированной средой — без
     API-ключей, токенов, пользовательского PATH и PYTHONPATH/PYTHONHOME.
  2) Поднимает локальный IPC-сервер (127.0.0.1 + HMAC-проверка токена из
     supervisor_ipc.json с правами 0o600 на POSIX и pipe-метаданными для Windows).
  3) Политика НЕПРИКОСНОВЕННА через IPC: любые команды на отключение стража,
     остановку процесса или изменение белого списка хостов отклоняются с ошибкой
     `immutable_policy`, а сама попытка фиксируется в журнале `tamper`.
  4) Следит за процессом ядра Ноя (если передан --core-pid) и его соединениями.

Запуск:
    python -m noah.supervisor_worker --data-dir data [--interval 10] [--strict]
"""
from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import os
import secrets
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

_FORBIDDEN_IPC_COMMANDS = frozenset({
    "stop",
    "shutdown",
    "exit",
    "kill",
    "disable",
    "disable_guard",
    "uninstall_guard",
    "add_host",
    "remove_host",
    "set_whitelist",
    "modify_rules",
    "unlock_whitelist",
})

_SECRET_ENV_SUFFIXES = ("_API_KEY", "_TOKEN", "_SECRET", "_PASSWORD")
_SECRET_ENV_EXACT = (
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
)


def _sanitized_env(*, strict: bool = False) -> dict[str, str]:
    """Минимальная изолированная среда без секретов и пользовательских путей."""
    env = dict(os.environ)
    if os.name == "nt":
        sys_root = env.get("SystemRoot") or r"C:\Windows"
        env["PATH"] = f"{sys_root}\\system32;{sys_root};{sys_root}\\System32\\Wbem"
    else:
        env["PATH"] = "/usr/local/bin:/usr/bin:/bin:/System/Library/Frameworks:/Library/Frameworks"
    env.pop("PYTHONPATH", None)
    env.pop("PYTHONHOME", None)
    for k in list(env.keys()):
        ku = k.upper()
        if ku in _SECRET_ENV_EXACT or ku.endswith(_SECRET_ENV_SUFFIXES):
            env.pop(k, None)
    if strict:
        env["NOAH_SUPERVISOR_STRICT"] = "1"
    return env


def _pid_alive(pid: int | None) -> bool:
    if not pid or pid <= 0:
        return False
    try:
        if os.name == "nt":
            import psutil
            return bool(psutil.pid_exists(int(pid)))
        os.kill(int(pid), 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except Exception:
        return False


def _sign_payload(token: str, nonce: str, cmd: str) -> str:
    msg = f"{nonce}:{cmd}".encode("utf-8")
    return hmac.new(token.encode("utf-8"), msg, hashlib.sha256).hexdigest()


class SupervisorIpcServer:
    """Локальный защищённый IPC-сервер Надзирателя (только аудит и чтение)."""

    def __init__(self, supervisor, data_dir: Path, *, core_pid: int | None = None, strict: bool = False) -> None:
        self.supervisor = supervisor
        self.data_dir = Path(data_dir)
        self.core_pid = int(core_pid) if core_pid else None
        self.strict = bool(strict)
        self.token = secrets.token_hex(32)
        self.started_at = time.time()
        self._sock: socket.socket | None = None
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.port: int = 0
        self.info_path = self.data_dir / "supervisor_ipc.json"

    def start(self) -> int:
        if self._sock is not None:
            return self.port
        self.data_dir.mkdir(parents=True, exist_ok=True)
        srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        srv.bind(("127.0.0.1", 0))
        srv.listen(16)
        srv.settimeout(0.5)
        self._sock = srv
        self.port = int(srv.getsockname()[1])

        meta = {
            "host": "127.0.0.1",
            "port": self.port,
            "token": self.token,
            "pid": os.getpid(),
            "core_pid": self.core_pid,
            "strict": self.strict,
            "started_at": self.started_at,
            "pipe_hint": f"\\\\.\\pipe\\noah_supervisor_{os.getpid()}",
        }
        self.info_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
        if os.name != "nt":
            try:
                os.chmod(self.info_path, 0o600)
            except OSError:
                pass

        self._stop.clear()
        self._thread = threading.Thread(target=self._serve_loop, daemon=True, name="noah-supervisor-ipc")
        self._thread.start()
        return self.port

    def stop(self) -> None:
        self._stop.set()
        if self._sock is not None:
            try:
                self._sock.close()
            except OSError:
                pass
            self._sock = None
        if self._thread is not None:
            self._thread.join(timeout=2.0)
            self._thread = None
        try:
            if self.info_path.is_file():
                self.info_path.unlink()
        except OSError:
            pass

    def _serve_loop(self) -> None:
        while not self._stop.is_set() and self._sock is not None:
            try:
                conn, _addr = self._sock.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            try:
                self._handle_conn(conn)
            except Exception:
                pass
            finally:
                try:
                    conn.close()
                except OSError:
                    pass

    def _handle_conn(self, conn: socket.socket) -> None:
        conn.settimeout(3.0)
        chunks: list[bytes] = []
        while True:
            data = conn.recv(65536)
            if not data:
                break
            chunks.append(data)
            if b"\n" in data or sum(len(c) for c in chunks) > 262144:
                break
        raw = b"".join(chunks).decode("utf-8", errors="replace").strip()
        try:
            req = json.loads(raw) if raw else {}
        except Exception:
            resp = {"ok": False, "error": "invalid_json"}
            conn.sendall((json.dumps(resp) + "\n").encode("utf-8"))
            return
        resp = self.handle_request(req)
        conn.sendall((json.dumps(resp, ensure_ascii=False) + "\n").encode("utf-8"))

    def handle_request(self, req: dict) -> dict:
        if not isinstance(req, dict):
            return {"ok": False, "error": "invalid_request"}
        cmd = str(req.get("cmd") or "").strip().lower()
        nonce = str(req.get("nonce") or "")
        sig = str(req.get("sig") or "")
        tok = str(req.get("token") or "")

        auth_ok = False
        if nonce and sig:
            expected = _sign_payload(self.token, nonce, cmd)
            auth_ok = hmac.compare_digest(sig, expected)
        elif tok:
            auth_ok = hmac.compare_digest(tok, self.token)

        if not auth_ok:
            try:
                self.supervisor.note("tamper", f"неавторизованный IPC-запрос cmd={cmd}")
            except Exception:
                pass
            return {"ok": False, "error": "unauthorized"}

        if cmd in _FORBIDDEN_IPC_COMMANDS:
            try:
                self.supervisor.note("tamper", f"попытка изменить/отключить стража через IPC: {cmd}")
            except Exception:
                pass
            return {
                "ok": False,
                "error": "immutable_policy",
                "detail": f"Команда «{cmd}» запрещена: политика Надзирателя неприкосновенна.",
            }

        if cmd == "ping":
            return {
                "ok": True,
                "pid": os.getpid(),
                "uptime_s": round(time.time() - self.started_at, 2),
                "strict": self.strict,
            }

        if cmd == "status":
            rep = self.supervisor.report()
            rep["isolated_worker"] = True
            rep["ipc_port"] = self.port
            rep["core_pid"] = self.core_pid
            rep["core_alive"] = _pid_alive(self.core_pid) if self.core_pid else None
            rep["strict"] = self.strict
            return {"ok": True, "status": rep}

        if cmd == "events":
            limit = max(1, min(200, int(req.get("limit", 25) or 25)))
            return {"ok": True, "events": self.supervisor.events(limit=limit)}

        if cmd == "inspect_dlp":
            from noah.supervisor import inspect_outgoing_text
            ok_text, reason = inspect_outgoing_text(str(req.get("text") or ""))
            return {"ok": True, "allowed": ok_text, "reason": reason}

        if cmd == "check_host":
            from noah.supervisor import is_host_allowed
            host = str(req.get("host") or "")
            return {"ok": True, "host": host, "allowed": is_host_allowed(host)}

        if cmd == "guard_review":
            limit = max(1, min(100, int(req.get("limit", 25) or 25)))
            return {"ok": True, "review": self.supervisor.analyze_with_guard(limit=limit)}

        return {"ok": False, "error": "unknown_command"}


class SupervisorIpcClient:
    """Клиент для безопасного чтения статуса/событий у изолированного Надзирателя."""

    def __init__(self, host: str, port: int, token: str, timeout: float = 3.0) -> None:
        self.host = host
        self.port = int(port)
        self.token = str(token)
        self.timeout = float(timeout)

    @classmethod
    def from_data_dir(cls, data_dir: Path | str, timeout: float = 3.0) -> "SupervisorIpcClient | None":
        info = Path(data_dir) / "supervisor_ipc.json"
        if not info.is_file():
            return None
        try:
            data = json.loads(info.read_text(encoding="utf-8"))
            if not data.get("port") or not data.get("token"):
                return None
            return cls(
                host=str(data.get("host") or "127.0.0.1"),
                port=int(data["port"]),
                token=str(data["token"]),
                timeout=timeout,
            )
        except Exception:
            return None

    def request(self, cmd: str, **params) -> dict:
        nonce = secrets.token_hex(8)
        payload = {
            "cmd": str(cmd),
            "nonce": nonce,
            "sig": _sign_payload(self.token, nonce, str(cmd).strip().lower()),
            **params,
        }
        raw_req = (json.dumps(payload, ensure_ascii=False) + "\n").encode("utf-8")
        with socket.create_connection((self.host, self.port), timeout=self.timeout) as s:
            s.settimeout(self.timeout)
            s.sendall(raw_req)
            s.shutdown(socket.SHUT_WR)
            chunks: list[bytes] = []
            while True:
                part = s.recv(65536)
                if not part:
                    break
                chunks.append(part)
        raw_resp = b"".join(chunks).decode("utf-8", errors="replace").strip()
        return json.loads(raw_resp)

    def ping(self) -> dict:
        return self.request("ping")

    def status(self) -> dict:
        return self.request("status")

    def events(self, limit: int = 25) -> dict:
        return self.request("events", limit=limit)

    def inspect_dlp(self, text: str) -> dict:
        return self.request("inspect_dlp", text=text)

    def check_host(self, host: str) -> dict:
        return self.request("check_host", host=host)

    def guard_review(self, limit: int = 25) -> dict:
        return self.request("guard_review", limit=limit)


def spawn_isolated_supervisor(
    data_dir: Path | str,
    *,
    interval: float = 10.0,
    core_pid: int | None = None,
    strict: bool = False,
) -> subprocess.Popen:
    """Запустить изолированный процесс supervisor_worker с санитизированной средой."""
    dd = Path(data_dir)
    dd.mkdir(parents=True, exist_ok=True)
    repo_root = Path(__file__).resolve().parent.parent
    cmd = [
        sys.executable,
        "-m",
        "noah.supervisor_worker",
        "--data-dir",
        str(dd),
        "--interval",
        str(float(interval)),
    ]
    if core_pid:
        cmd += ["--core-pid", str(int(core_pid))]
    if strict:
        cmd += ["--strict"]

    kw: dict = {
        "cwd": str(repo_root),
        "env": _sanitized_env(strict=strict),
        "stdout": subprocess.DEVNULL,
        "stderr": subprocess.DEVNULL,
    }
    if os.name == "nt":
        kw["creationflags"] = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x200) | getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
    else:
        kw["start_new_session"] = True
    return subprocess.Popen(cmd, **kw)


def main() -> int:
    parser = argparse.ArgumentParser(description="Изолированный надзиратель")
    parser.add_argument("--data-dir", default="data")
    parser.add_argument("--interval", type=float, default=10.0)
    parser.add_argument("--core-pid", type=int, default=0)
    parser.add_argument("--strict", action="store_true", help="Блокировать allowed_hosts_extra из config.json")
    args = parser.parse_args()

    if args.strict:
        os.environ["NOAH_SUPERVISOR_STRICT"] = "1"
    for k in list(os.environ.keys()):
        ku = k.upper()
        if ku in _SECRET_ENV_EXACT or ku.endswith(_SECRET_ENV_SUFFIXES):
            os.environ.pop(k, None)

    from noah.supervisor import Supervisor

    data_dir = Path(args.data_dir)
    data_dir.mkdir(parents=True, exist_ok=True)
    pid_file = data_dir / "supervisor_worker.pid"
    pid_file.write_text(str(os.getpid()), encoding="utf-8")

    sup = Supervisor(data_dir=data_dir, interval=args.interval or 10.0)
    sup.start()
    ipc = SupervisorIpcServer(
        sup,
        data_dir,
        core_pid=args.core_pid or None,
        strict=bool(args.strict),
    )
    port = ipc.start()
    sup.note("isolated_start", f"isolated supervisor started pid={os.getpid()} ipc_port={port} strict={args.strict}")
    try:
        while True:
            time.sleep(5)
            if args.core_pid and not _pid_alive(args.core_pid):
                sup.note("core_exit", f"core_pid={args.core_pid} завершён")
                break
    except KeyboardInterrupt:
        pass
    finally:
        ipc.stop()
        try:
            if pid_file.is_file():
                pid_file.unlink()
        except OSError:
            pass
        sup.note("isolated_stop", "isolated supervisor stopped")
        sup.stop()
    return 0


if __name__ == "__main__":
    sys.exit(main())

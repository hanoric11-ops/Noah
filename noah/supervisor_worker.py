"""Изолированный процесс Надзирателя.

Независимый демон-страж со следующими гарантиями:
  1) Запускается как ОТДЕЛЬНЫЙ процесс с санитизированной средой — без
     API-ключей, токенов, пользовательского PATH и PYTHONPATH/PYTHONHOME.
  2) Поднимает локальный IPC-сервер только на 127.0.0.1 и публикует
     `noah.supervisor` protocol v1 в supervisor_ipc.json (0600 на POSIX).
  3) Подписывает полный запрос HMAC, запрещает повтор nonce, ограничивает
     размер запросов/ответов и завершает медленные соединения по таймауту.
  4) Политика НЕПРИКОСНОВЕННА через IPC: команды остановки, отключения стража
     и изменения белого списка отклоняются (`immutable_policy`) и журналируются.
  5) Следит за процессом ядра Ноя (если передан --core-pid) и его соединениями.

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

IPC_PROTOCOL = "noah.supervisor"
IPC_PROTOCOL_VERSION = 1
MAX_IPC_REQUEST_BYTES = 262144
MAX_IPC_RESPONSE_BYTES = 262144
MAX_IPC_METADATA_BYTES = 8192
MAX_IPC_SEEN_NONCES = 4096
IPC_NONCE_TTL_S = 300.0
IPC_SOCKET_TIMEOUT_S = 3.0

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
    """Подпись для старых IPC-клиентов без версии протокола."""
    msg = f"{nonce}:{cmd}".encode("utf-8")
    return hmac.new(token.encode("utf-8"), msg, hashlib.sha256).hexdigest()


def _sign_request(token: str, request: dict) -> str:
    """Подписать каноническое JSON-содержимое версии 1, кроме поля sig."""
    unsigned = {key: value for key, value in request.items() if key != "sig"}
    try:
        body = json.dumps(
            unsigned, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
            allow_nan=False,
        ).encode("utf-8")
    except (TypeError, ValueError):
        return ""
    message = b"noah.supervisor:1\0" + body
    return hmac.new(token.encode("utf-8"), message, hashlib.sha256).hexdigest()


def _valid_nonce(value: object) -> bool:
    return (
        isinstance(value, str)
        and 16 <= len(value) <= 128
        and all(char in "0123456789abcdefABCDEF" for char in value)
    )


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
        self._nonce_lock = threading.Lock()
        self._seen_nonces: dict[str, float] = {}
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
            "protocol": IPC_PROTOCOL,
            "protocol_version": IPC_PROTOCOL_VERSION,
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

    def _claim_nonce(self, nonce: str) -> bool:
        now = time.monotonic()
        with self._nonce_lock:
            expired = [
                key for key, seen_at in self._seen_nonces.items()
                if now - seen_at > IPC_NONCE_TTL_S
            ]
            for key in expired:
                self._seen_nonces.pop(key, None)
            if nonce in self._seen_nonces:
                return False
            while len(self._seen_nonces) >= MAX_IPC_SEEN_NONCES:
                self._seen_nonces.pop(next(iter(self._seen_nonces)), None)
            self._seen_nonces[nonce] = now
            return True

    def _send_response(
        self,
        conn: socket.socket,
        response: dict,
        *,
        request_nonce: str = "",
    ) -> None:
        payload = dict(response) if isinstance(response, dict) else {
            "ok": False, "error": "invalid_response",
        }
        payload["protocol"] = IPC_PROTOCOL
        payload["protocol_version"] = IPC_PROTOCOL_VERSION
        if request_nonce:
            payload["request_nonce"] = request_nonce[:128]
        try:
            raw = json.dumps(
                payload, ensure_ascii=False, separators=(",", ":"), allow_nan=False,
            ).encode("utf-8")
        except (TypeError, ValueError):
            payload = {
                "ok": False,
                "error": "internal_error",
                "protocol": IPC_PROTOCOL,
                "protocol_version": IPC_PROTOCOL_VERSION,
            }
            if request_nonce:
                payload["request_nonce"] = request_nonce[:128]
            raw = json.dumps(payload, separators=(",", ":")).encode("utf-8")
        if len(raw) > MAX_IPC_RESPONSE_BYTES:
            payload = {
                "ok": False,
                "error": "response_too_large",
                "protocol": IPC_PROTOCOL,
                "protocol_version": IPC_PROTOCOL_VERSION,
            }
            if request_nonce:
                payload["request_nonce"] = request_nonce[:128]
            raw = json.dumps(payload, separators=(",", ":")).encode("utf-8")
        conn.sendall(raw + b"\n")

    def _handle_conn(self, conn: socket.socket) -> None:
        conn.settimeout(IPC_SOCKET_TIMEOUT_S)
        chunks: list[bytes] = []
        total = 0
        while True:
            remaining = MAX_IPC_REQUEST_BYTES + 1 - total
            if remaining <= 0:
                self._send_response(conn, {"ok": False, "error": "request_too_large"})
                return
            data = conn.recv(min(65536, remaining))
            if not data:
                break
            line, separator, trailing = data.partition(b"\n")
            if separator:
                if trailing.strip():
                    self._send_response(conn, {"ok": False, "error": "invalid_framing"})
                    return
                chunks.append(line)
                total += len(line)
                break
            chunks.append(data)
            total += len(data)
            if total > MAX_IPC_REQUEST_BYTES:
                self._send_response(conn, {"ok": False, "error": "request_too_large"})
                return

        if total > MAX_IPC_REQUEST_BYTES:
            self._send_response(conn, {"ok": False, "error": "request_too_large"})
            return
        raw = b"".join(chunks).strip()
        try:
            req = json.loads(raw.decode("utf-8", errors="strict")) if raw else {}
        except UnicodeDecodeError:
            self._send_response(conn, {"ok": False, "error": "invalid_encoding"})
            return
        except (json.JSONDecodeError, ValueError, RecursionError):
            self._send_response(conn, {"ok": False, "error": "invalid_json"})
            return
        request_nonce = str(req.get("nonce") or "") if isinstance(req, dict) else ""
        response = self.handle_request(req)
        self._send_response(conn, response, request_nonce=request_nonce)

    def handle_request(self, req: dict) -> dict:
        if not isinstance(req, dict):
            return {"ok": False, "error": "invalid_request"}

        protocol = req.get("protocol")
        protocol_version = req.get("protocol_version")
        legacy_request = protocol is None and protocol_version is None
        if not legacy_request:
            if protocol != IPC_PROTOCOL or type(protocol_version) is not int:
                return {"ok": False, "error": "unsupported_protocol"}
            if protocol_version != IPC_PROTOCOL_VERSION:
                return {
                    "ok": False,
                    "error": "unsupported_version",
                    "supported_version": IPC_PROTOCOL_VERSION,
                }

        raw_cmd = req.get("cmd")
        if not isinstance(raw_cmd, str) or len(raw_cmd) > 64:
            return {"ok": False, "error": "invalid_request"}
        cmd = raw_cmd.strip().lower()
        nonce = req.get("nonce")
        sig = req.get("sig")
        tok = req.get("token")
        auth_ok = False
        replayed = False

        if not legacy_request:
            if _valid_nonce(nonce) and isinstance(sig, str) and len(sig) == 64:
                expected = _sign_request(self.token, req)
                auth_ok = bool(expected) and hmac.compare_digest(sig, expected)
                if auth_ok:
                    replayed = not self._claim_nonce(nonce)
        elif _valid_nonce(nonce) and isinstance(sig, str) and len(sig) == 64:
            expected = _sign_payload(self.token, nonce, cmd)
            auth_ok = hmac.compare_digest(sig, expected)
            if auth_ok:
                replayed = not self._claim_nonce(nonce)
        elif isinstance(tok, str) and tok:
            auth_ok = hmac.compare_digest(tok, self.token)

        if replayed:
            try:
                self.supervisor.note("tamper", f"повтор IPC nonce для cmd={cmd}")
            except Exception:
                pass
            return {"ok": False, "error": "replayed_nonce"}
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
            requested_limit = req.get("limit", 25)
            if type(requested_limit) is not int:
                return {"ok": False, "error": "invalid_params"}
            limit = max(1, min(200, requested_limit))
            return {"ok": True, "events": self.supervisor.events(limit=limit)}

        if cmd == "inspect_dlp":
            text = req.get("text", "")
            if not isinstance(text, str):
                return {"ok": False, "error": "invalid_params"}
            try:
                text_size = len(text.encode("utf-8", errors="strict"))
            except UnicodeEncodeError:
                return {"ok": False, "error": "invalid_params"}
            if text_size > MAX_IPC_REQUEST_BYTES:
                return {"ok": False, "error": "invalid_params"}
            from noah.supervisor import inspect_outgoing_text
            ok_text, reason = inspect_outgoing_text(text)
            return {"ok": True, "allowed": ok_text, "reason": reason}

        if cmd == "check_host":
            host = req.get("host", "")
            if not isinstance(host, str) or len(host) > 253:
                return {"ok": False, "error": "invalid_params"}
            from noah.supervisor import is_host_allowed
            return {"ok": True, "host": host, "allowed": is_host_allowed(host)}

        if cmd == "guard_review":
            requested_limit = req.get("limit", 25)
            if type(requested_limit) is not int:
                return {"ok": False, "error": "invalid_params"}
            limit = max(1, min(100, requested_limit))
            return {"ok": True, "review": self.supervisor.analyze_with_guard(limit=limit)}

        return {"ok": False, "error": "unknown_command"}


class SupervisorIpcClient:
    """Клиент для безопасного чтения статуса/событий у изолированного Надзирателя."""

    def __init__(
        self,
        host: str,
        port: int,
        token: str,
        timeout: float = IPC_SOCKET_TIMEOUT_S,
        protocol_version: int = IPC_PROTOCOL_VERSION,
    ) -> None:
        self.host = str(host).strip()
        if self.host != "127.0.0.1":
            raise ValueError("Supervisor IPC accepts loopback IPv4 only")
        self.port = int(port)
        if not 1 <= self.port <= 65535:
            raise ValueError("Supervisor IPC port is invalid")
        self.token = str(token)
        if not self.token or len(self.token) > 512:
            raise ValueError("Supervisor IPC token is invalid")
        timeout_value = float(timeout)
        if not 0.0 < timeout_value < float("inf"):
            raise ValueError("Supervisor IPC timeout must be positive and finite")
        self.timeout = min(10.0, max(0.1, timeout_value))
        if type(protocol_version) is not int or protocol_version not in (0, IPC_PROTOCOL_VERSION):
            raise ValueError("Unsupported Supervisor IPC protocol version")
        self.protocol_version = protocol_version

    @classmethod
    def from_data_dir(
        cls,
        data_dir: Path | str,
        timeout: float = IPC_SOCKET_TIMEOUT_S,
    ) -> "SupervisorIpcClient | None":
        info = Path(data_dir) / "supervisor_ipc.json"
        if not info.is_file():
            return None
        try:
            with info.open("rb") as stream:
                raw = stream.read(MAX_IPC_METADATA_BYTES + 1)
            if len(raw) > MAX_IPC_METADATA_BYTES:
                return None
            data = json.loads(raw.decode("utf-8", errors="strict"))
            if not isinstance(data, dict):
                return None
            host = data.get("host", "127.0.0.1")
            port = data.get("port")
            token = data.get("token")
            if (not isinstance(host, str) or type(port) is not int
                    or not 1 <= port <= 65535
                    or not isinstance(token, str) or not token or len(token) > 512):
                return None

            if "protocol" not in data and "protocol_version" not in data:
                version = 0  # совместимость с работающим worker старой версии
            elif (data.get("protocol") == IPC_PROTOCOL
                  and type(data.get("protocol_version")) is int
                  and data["protocol_version"] == IPC_PROTOCOL_VERSION):
                version = IPC_PROTOCOL_VERSION
            else:
                return None

            return cls(
                host=host,
                port=port,
                token=token,
                timeout=timeout,
                protocol_version=version,
            )
        except Exception:
            return None

    def request(self, cmd: str, **params) -> dict:
        command = str(cmd).strip().lower()
        if not command or len(command) > 64:
            raise ValueError("Supervisor IPC command is invalid")
        reserved = {"protocol", "protocol_version", "cmd", "nonce", "sig", "token"}
        if reserved.intersection(params):
            raise ValueError("Supervisor IPC parameters contain a reserved field")

        nonce = secrets.token_hex(16)
        if self.protocol_version == IPC_PROTOCOL_VERSION:
            payload = {
                "protocol": IPC_PROTOCOL,
                "protocol_version": IPC_PROTOCOL_VERSION,
                "cmd": command,
                "nonce": nonce,
                **params,
            }
            payload["sig"] = _sign_request(self.token, payload)
        else:
            payload = {
                "cmd": command,
                "nonce": nonce,
                **params,
            }
            payload["sig"] = _sign_payload(self.token, nonce, command)

        try:
            raw_req = (json.dumps(
                payload, ensure_ascii=False, separators=(",", ":"), allow_nan=False,
            ) + "\n").encode("utf-8")
        except (TypeError, ValueError) as exc:
            raise ValueError("Supervisor IPC parameters must be JSON-safe") from exc
        if len(raw_req) > MAX_IPC_REQUEST_BYTES:
            raise ValueError("Supervisor IPC request exceeds the size limit")

        with socket.create_connection((self.host, self.port), timeout=self.timeout) as sock:
            sock.settimeout(self.timeout)
            sock.sendall(raw_req)
            sock.shutdown(socket.SHUT_WR)
            chunks: list[bytes] = []
            total = 0
            while True:
                remaining = MAX_IPC_RESPONSE_BYTES + 1 - total
                if remaining <= 0:
                    raise ValueError("Supervisor IPC response exceeds the size limit")
                part = sock.recv(min(65536, remaining))
                if not part:
                    break
                chunks.append(part)
                total += len(part)
                if total > MAX_IPC_RESPONSE_BYTES:
                    raise ValueError("Supervisor IPC response exceeds the size limit")

        raw_resp = b"".join(chunks).decode("utf-8", errors="strict").strip()
        response = json.loads(raw_resp or "{}")
        if not isinstance(response, dict):
            raise ValueError("Supervisor IPC response must be a JSON object")
        if self.protocol_version == IPC_PROTOCOL_VERSION:
            if (response.get("protocol") != IPC_PROTOCOL
                    or response.get("protocol_version") != IPC_PROTOCOL_VERSION
                    or response.get("request_nonce") != nonce):
                raise ValueError("Supervisor IPC response protocol mismatch")
        elif "protocol_version" in response:
            if (response.get("protocol") != IPC_PROTOCOL
                    or response.get("protocol_version") != IPC_PROTOCOL_VERSION
                    or response.get("request_nonce") not in (None, nonce)):
                raise ValueError("Supervisor IPC response protocol mismatch")
        return response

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
    dd = Path(data_dir).expanduser().resolve()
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

    worker_env = _sanitized_env(strict=strict)
    # Scope package-level path resolution to this worker's explicit data root,
    # rather than inheriting the caller's possibly different NOAH_DATA_DIR.
    worker_env["NOAH_DATA_DIR"] = str(dd)
    kw: dict = {
        "cwd": str(repo_root),
        "env": worker_env,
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

"""Локальный IPC-мост активации работающего окна Ной (single-instance raise).

Когда пользователь второй раз кликает по ярлыку или Ной.exe, пока основной
экземпляр свёрнут в трей или скрыт (--hidden), лаунчер через этот лёгкий
loopback-протокол просит живую панель показать и поднять окно наверх, вместо
того чтобы выводить сообщение об ошибке «Ной уже запущен».
"""
from __future__ import annotations

import hmac
import json
import os
import secrets
import socket
import threading
from pathlib import Path
from typing import Callable


def _ipc_file(data_dir: str | Path | None = None) -> Path:
    if data_dir is not None:
        base = Path(data_dir)
    else:
        from noah.paths import app_data_dir
        base = Path(app_data_dir())
    return base / "noah.ipc.json"


def _pid_alive_basic(pid: int) -> bool:
    if pid <= 0:
        return False
    if os.name == "nt":
        try:
            import ctypes
            k32 = ctypes.windll.kernel32
            h = k32.OpenProcess(0x1000, False, int(pid))
            if not h:
                return False
            try:
                code = ctypes.c_ulong()
                if not k32.GetExitCodeProcess(h, ctypes.byref(code)):
                    return True
                return code.value == 259
            finally:
                k32.CloseHandle(h)
        except Exception:
            return True
    try:
        os.kill(int(pid), 0)
        return True
    except ProcessLookupError:
        return False
    except Exception:
        return True


class IpcRaiseServer:
    """Лёгкий TCP loopback-сервер на 127.0.0.1 для поднятия окна из трея."""

    def __init__(
        self,
        on_raise: Callable[[], None],
        data_dir: str | Path | None = None,
    ) -> None:
        self._on_raise = on_raise
        self._data_dir = Path(data_dir) if data_dir is not None else None
        self._token = secrets.token_hex(24)
        self._sock: socket.socket | None = None
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.port: int = 0

    def start(self) -> int:
        if self._sock is not None:
            return self.port
        srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        srv.bind(("127.0.0.1", 0))
        srv.listen(8)
        srv.settimeout(0.5)
        self._sock = srv
        self.port = int(srv.getsockname()[1])
        self._stop.clear()
        self._write_info()
        self._thread = threading.Thread(target=self._serve, daemon=True, name="noah-ipc-raise")
        self._thread.start()
        return self.port

    def _write_info(self) -> None:
        p = _ipc_file(self._data_dir)
        try:
            p.parent.mkdir(parents=True, exist_ok=True)
            payload = {
                "pid": os.getpid(),
                "port": self.port,
                "token": self._token,
            }
            p.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
            if os.name != "nt":
                try:
                    os.chmod(p, 0o600)
                except OSError:
                    pass
        except Exception:
            pass

    def _serve(self) -> None:
        srv = self._sock
        while srv is not None and not self._stop.is_set():
            try:
                conn, _addr = srv.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            try:
                with conn:
                    conn.settimeout(1.0)
                    raw = conn.recv(4096)
                    req = json.loads(raw.decode("utf-8", errors="replace") or "{}")
                    tok = str(req.get("token") or "")
                    cmd = str(req.get("cmd") or "").strip().lower()
                    if not hmac.compare_digest(tok, self._token):
                        conn.sendall(b'{"ok": false, "error": "unauthorized"}\n')
                        continue
                    if cmd == "ping":
                        conn.sendall(b'{"ok": true, "pong": true}\n')
                        continue
                    if cmd == "raise":
                        try:
                            self._on_raise()
                        except Exception:
                            pass
                        conn.sendall(b'{"ok": true, "raised": true}\n')
                        continue
                    conn.sendall(b'{"ok": false, "error": "unknown_cmd"}\n')
            except Exception:
                pass

    def stop(self) -> None:
        self._stop.set()
        srv = self._sock
        self._sock = None
        if srv is not None:
            try:
                srv.close()
            except Exception:
                pass
        p = _ipc_file(self._data_dir)
        try:
            if p.is_file():
                info = json.loads(p.read_text(encoding="utf-8"))
                if int(info.get("pid") or 0) == os.getpid():
                    p.unlink(missing_ok=True)
        except Exception:
            pass


def try_raise_running_instance(
    data_dir: str | Path | None = None,
    timeout: float = 0.8,
) -> bool:
    """Попросить уже запущенный экземпляр Ноя поднять окно из трея.

    Возвращает True, если живой процесс откликнулся и принял команду raise.
    """
    p = _ipc_file(data_dir)
    if not p.is_file():
        return False
    try:
        info = json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return False
    pid = int(info.get("pid") or 0)
    port = int(info.get("port") or 0)
    token = str(info.get("token") or "")
    if port <= 0 or not token:
        return False
    if pid > 0 and pid != os.getpid() and not _pid_alive_basic(pid):
        return False
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=max(0.2, float(timeout))) as sock:
            sock.settimeout(max(0.2, float(timeout)))
            payload = json.dumps({"cmd": "raise", "token": token}).encode("utf-8")
            sock.sendall(payload)
            resp_raw = sock.recv(2048).decode("utf-8", errors="replace").strip()
            resp = json.loads(resp_raw or "{}")
            return bool(resp.get("ok"))
    except Exception:
        return False

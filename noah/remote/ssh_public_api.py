"""Opt-in srv.us transport for the scoped loopback API gateway."""
from __future__ import annotations

import http.client
import json
import os
import queue
import re
import secrets
import shutil
import subprocess
import threading
from pathlib import Path

from .funnel_gateway import FunnelGateway

_HOST = 'srv.us'
_ADDRESS = re.compile(r'https://([a-z2-7]{26}\.srv\.us)/(?=\s|,|$)')


def endpoint_from_line(line: str) -> str:
    """Ignore vanity domains and unrelated URLs in the SSH output."""
    match = _ADDRESS.search(line)
    return match[1] if match else ''



def _ssh_error_reason(line: str) -> str:
    """Map known OpenSSH errors without exposing raw output, paths or keys."""
    message = line.lower()
    for markers, reason in (
        (("host key verification failed", "remote host identification has changed"),
         "Не удалось проверить ключ сервера SSH"),
        (("permission denied", "no supported authentication methods"),
         "Релей не принял ключ устройства"),
        (("remote port forwarding failed", "remote forward failure"),
         "Релей отклонил запрос туннеля SSH"),
        (("could not resolve hostname",), "Не удалось определить адрес srv.us"),
        (("connection timed out", "connection refused", "connection reset"),
         "Соединение SSH не установлено или прервалось"),
    ):
        if any(marker in message for marker in markers):
            return reason
    return ""


def _allow_relay_endpoint(host: str) -> bool:
    """Authorize only the endpoint announced by the opted-in SSH transport."""
    if not re.fullmatch(r'[a-z2-7]{26}\.srv\.us', host):
        return False
    from noah.supervisor import add_allowed_host, is_host_allowed

    if is_host_allowed(host):
        return True
    result = add_allowed_host(host, who='public_api_ssh')
    return bool(result.get('ok')) or is_host_allowed(host)


def _probe(host: str, probe_id: str) -> bool:
    conn = http.client.HTTPSConnection(host, timeout=5)
    try:
        conn.request('GET', '/v1/models')
        response = conn.getresponse()
        return (response.status == 401 and response.getheader("X-Noah-Gateway") == probe_id and
                json.loads(response.read(1024)).get('error', {}).get('code') == 'invalid_api_key')
    except (OSError, http.client.HTTPException, ValueError, AttributeError):
        return False
    finally:
        conn.close()


class PublicApiTunnel:
    def __init__(self, storage: Path, upstream: int, expected_host: str = ''):
        self.storage = storage
        self.upstream = upstream
        self.expected_host = expected_host
        self.base_url = ''
        self.identity_missing = False
        self.status = 'Подключение…'
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True)

    def start(self):
        self._thread.start()

    def stop(self):
        self._stop.set()
        self.base_url = ''

    def close(self):
        self.stop()
        self._thread.join(timeout=6)

    @property
    def running(self):
        return self._thread.is_alive()

    def _run(self):
        ssh, keygen = shutil.which('ssh'), shutil.which('ssh-keygen')
        if not ssh or not keygen:
            self.status = 'Не найден OpenSSH Client (ssh и ssh-keygen).'
            return
        flags = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
        gateway = None
        try:
            self.storage.mkdir(mode=0o700, parents=True, exist_ok=True)
            identity = self.storage / 'device_ed25519'
            if not identity.is_file():
                if self.expected_host:
                    self.identity_missing = True
                    self.status = 'Ключ устройства потерян. Прежний адрес восстановить нельзя.'
                    return
                subprocess.run([keygen, '-q', '-t', 'ed25519', '-N', '', '-f', str(identity)],
                               stdin=subprocess.DEVNULL, capture_output=True, check=True,
                               timeout=15, creationflags=flags)
            # Ignore personal SSH settings; never use the user's SSH agent or keys.
            config = self.storage / 'ssh_config'
            config.write_text('', encoding='ascii')
            gateway = FunnelGateway(self.upstream, port=0)
            gateway.probe_id = secrets.token_hex(16)
            threading.Thread(target=gateway.serve_forever, daemon=True).start()
            args = [ssh, '-F', str(config), '-T', '-i', str(identity),
                    '-o', 'IdentitiesOnly=yes', '-o', 'IdentityAgent=none',
                    '-o', 'BatchMode=yes', '-o', 'StrictHostKeyChecking=accept-new',
                    '-o', f'UserKnownHostsFile="{self.storage / "known_hosts"}"',
                    '-o', 'ConnectTimeout=10', '-o', 'ServerAliveInterval=15',
                    '-o', 'ServerAliveCountMax=2', '-o', 'ExitOnForwardFailure=yes',
                    '-R', f'1:127.0.0.1:{gateway.server_port}', f'noah@{_HOST}']
            retry = 2
            while not self._stop.is_set():
                self.status = 'Подключение к srv.us…'
                with subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                      stderr=subprocess.PIPE, text=True, encoding='utf-8',
                                      errors='replace', creationflags=flags) as proc:
                    messages = queue.SimpleQueue()
                    ssh_errors: list[str] = []

                    def read_output(pipe, *, diagnostics=False):
                        for line in pipe:
                            host = endpoint_from_line(line)
                            if host:
                                messages.put(host)
                            if diagnostics and not ssh_errors:
                                reason = _ssh_error_reason(line)
                                if reason:
                                    ssh_errors.append(reason)

                    output_reader = threading.Thread(target=read_output, args=(proc.stdout,), daemon=True)
                    error_reader = threading.Thread(target=read_output, args=(proc.stderr,),
                                                    kwargs={'diagnostics': True}, daemon=True)
                    output_reader.start()
                    error_reader.start()
                    failure = 'Релей не сообщил публичный адрес'
                    try:
                        host = ''
                        for _ in range(100):
                            if self._stop.is_set():
                                break
                            try:
                                host = messages.get(timeout=0.2)
                                break
                            except queue.Empty:
                                if proc.poll() is not None:
                                    break
                        if host and self.expected_host and self.expected_host != host:
                            self.status = 'Релей вернул другой адрес. Подключение остановлено.'
                            return
                        if host and not self._stop.is_set() and proc.poll() is None:
                            if not _allow_relay_endpoint(host):
                                self.status = 'Адрес получен, но политика Надзирателя не разрешила добавить его в белый список.'
                                return
                            self.status = 'Адрес получен. Проверяю HTTPS…'
                            failure = 'Адрес получен, но проверка HTTPS не прошла'
                            if _probe(host, gateway.probe_id) and not self._stop.is_set() and proc.poll() is None:
                                self.expected_host = host
                                self.base_url = f'https://{host}/v1'
                                self.status = 'Доступен'
                                retry = 2
                                failure = 'Соединение с релеем прервалось'
                                while proc.poll() is None and not self._stop.wait(0.5):
                                    pass
                    finally:
                        self.base_url = ''
                        exit_code = proc.poll()
                        if exit_code is None:
                            proc.kill()
                        output_reader.join(timeout=0.5)
                        error_reader.join(timeout=0.5)
                if self._stop.is_set():
                    break
                if ssh_errors:
                    failure = ssh_errors[0]
                elif not host and exit_code not in (None, 0):
                    failure += f' (код выхода SSH: {exit_code})'
                self.status = failure + '. Повтор подключения…'
                self._stop.wait(retry)
                retry = min(60, retry * 2)
        except (OSError, ValueError, subprocess.SubprocessError):
            self.status = 'Не удалось запустить шлюз или OpenSSH.'
        finally:
            self.base_url = ''
            if gateway is not None:
                gateway.shutdown()
                gateway.server_close()

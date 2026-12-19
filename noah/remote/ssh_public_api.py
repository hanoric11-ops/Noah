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
                                      stderr=subprocess.DEVNULL, text=True, encoding='utf-8',
                                      errors='replace', creationflags=flags) as proc:
                    messages = queue.SimpleQueue()
                    def read_output(pipe=proc.stdout, results=messages):
                        for line in pipe:
                            host = endpoint_from_line(line)
                            if host:
                                results.put(host)
                    threading.Thread(target=read_output, daemon=True).start()
                    try:
                        host = ''
                        for _ in range(100):
                            if proc.poll() is not None or self._stop.wait(0.2):
                                break
                            try:
                                host = messages.get_nowait()
                                break
                            except queue.Empty:
                                pass
                        if host and self.expected_host and self.expected_host != host:
                            self.status = 'Релей вернул другой адрес. Подключение остановлено.'
                            return
                        if host and not self._stop.is_set() and _probe(host, gateway.probe_id) and not self._stop.is_set() and proc.poll() is None:
                            self.expected_host = host
                            self.base_url = f'https://{host}/v1'
                            self.status = 'Доступен'
                            retry = 2
                            while proc.poll() is None and not self._stop.wait(0.5):
                                pass
                    finally:
                        self.base_url = ''
                        if proc.poll() is None:
                            proc.kill()
                self.status = 'Релей недоступен. Повтор подключения…'
                self._stop.wait(retry)
                retry = min(60, retry * 2)
        except (OSError, ValueError, subprocess.SubprocessError):
            self.status = 'Не удалось запустить шлюз или OpenSSH.'
        finally:
            self.base_url = ''
            if gateway is not None:
                gateway.shutdown()
                gateway.server_close()

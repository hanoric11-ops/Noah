import json

from noah.remote import ssh_public_api as transport


def test_only_identity_bound_srv_us_address_is_accepted():
    host = 'qp556ma755ktlag5b2xyt334ae.srv.us'
    assert transport.endpoint_from_line(f'1: https://{host}/, https://user.gh.srv.us/') == host
    assert not transport.endpoint_from_line(f'https://{host}/path')
    assert not transport.endpoint_from_line(f'https://{host}.example.com/')
    assert not transport.endpoint_from_line('https://user.gh.srv.us/')


def test_probe_requires_this_gateway(monkeypatch):
    class Response:
        status = 401

        def read(self, _):
            return json.dumps({'error': {'code': 'invalid_api_key'}}).encode()

        def getheader(self, name):
            assert name == 'X-Noah-Gateway'
            return 'gateway-instance'

    class Connection:
        def __init__(self, host, timeout):
            assert host.endswith('.srv.us') and timeout == 5

        def request(self, method, path):
            assert (method, path) == ('GET', '/v1/models')

        def getresponse(self):
            return Response()

        def close(self):
            pass

    monkeypatch.setattr(transport.http.client, 'HTTPSConnection', Connection)
    assert transport._probe('example.srv.us', 'gateway-instance')
    assert not transport._probe('example.srv.us', 'other-gateway')


def test_missing_identity_preserves_old_address_until_explicit_recovery(tmp_path, monkeypatch):
    host = 'qp556ma755ktlag5b2xyt334ae.srv.us'
    monkeypatch.setattr(transport.shutil, 'which', lambda name: name)
    calls = []

    def fake_run(args, **kwargs):
        calls.append(args)
        raise OSError('stop test before network setup')

    monkeypatch.setattr(transport.subprocess, 'run', fake_run)
    retry = transport.PublicApiTunnel(tmp_path, 8800, host)
    retry._run()
    assert retry.identity_missing and retry.expected_host == host
    assert not retry.base_url and not calls

    fresh = transport.PublicApiTunnel(tmp_path, 8800)
    fresh._run()
    assert not fresh.identity_missing
    assert calls == [['ssh-keygen', '-q', '-t', 'ed25519', '-N', '', '-f',
                      str(tmp_path / 'device_ed25519')]]


def test_ssh_diagnostics_never_return_raw_output():
    cases = {
        'noah@srv.us: Permission denied (publickey).': 'не принял ключ',
        'Host key verification failed.': 'проверить ключ сервера',
        'Error: remote port forwarding failed for listen port 1': 'отклонил запрос туннеля',
    }
    for line, expected in cases.items():
        assert expected in transport._ssh_error_reason(line)
    assert not transport._ssh_error_reason('unknown output with a private path')


def test_tunnel_distinguishes_ssh_failure_from_https_failure(tmp_path, monkeypatch):
    import io

    class Gateway:
        server_port = 43210

        def __init__(self, *args, **kwargs):
            pass

        def serve_forever(self):
            pass

        shutdown = server_close = serve_forever

    monkeypatch.setattr(transport, 'FunnelGateway', Gateway)
    monkeypatch.setattr(transport.shutil, 'which', lambda name: name)
    monkeypatch.setattr(transport, '_probe', lambda *args: False)
    monkeypatch.setattr(transport, '_allow_relay_endpoint', lambda host: True)
    (tmp_path / 'device_ed25519').touch()
    host = 'qp556ma755ktlag5b2xyt334ae.srv.us'
    for address in (False, True):
        class Process:
            stdout = io.StringIO(f'https://{host}/\n' if address else '')
            stderr = io.StringIO('' if address else 'Permission denied (publickey).\n')
            code = None if address else 255

            def __enter__(self):
                return self

            def __exit__(self, *args):
                pass

            def poll(self):
                return self.code

            def kill(self):
                self.code = -1

        monkeypatch.setattr(transport.subprocess, 'Popen', lambda *args, **kwargs: Process())
        tunnel = transport.PublicApiTunnel(tmp_path, 8800)

        def stop_after_attempt(timeout):
            tunnel.stop()
            return True

        monkeypatch.setattr(tunnel._stop, 'wait', stop_after_attempt)
        tunnel._run()
        assert not tunnel.base_url and not tunnel.expected_host
        assert ('проверка HTTPS не прошла' if address else 'не принял ключ') in tunnel.status


def test_allowlist_adds_only_valid_endpoint_and_respects_refusal(monkeypatch):
    from noah import supervisor

    calls = []
    monkeypatch.setattr(supervisor, 'is_host_allowed', lambda host: False)

    def add(host, who):
        calls.append((host, who))
        return {'ok': False, 'error': 'lock_whitelist'}

    monkeypatch.setattr(supervisor, 'add_allowed_host', add)
    for host in ('srv.us', '*.srv.us', 'user.gh.srv.us'):
        assert not transport._allow_relay_endpoint(host)
    assert not calls
    host = 'qp556ma755ktlag5b2xyt334ae.srv.us'
    assert not transport._allow_relay_endpoint(host)
    assert calls == [(host, 'public_api_ssh')]
    monkeypatch.setattr(supervisor, 'is_host_allowed', lambda name: name == host)
    assert transport._allow_relay_endpoint(host)
    assert len(calls) == 1

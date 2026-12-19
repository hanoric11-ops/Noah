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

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

from noah.remote.relay_client import RelayTunnelClient, verify_tunnel_client_auth


def test_empty_device_allowlist_can_explicitly_close_mobile_relay():
    args = dict(path='/api/status', query='', headers={'X-Noah-Token': 'master'}, local_token='master')
    assert verify_tunnel_client_auth(**args, trusted_devices=[])[1] == 200
    assert verify_tunnel_client_auth(**args, trusted_devices=[], require_trusted_device=True)[1] == 403
    client = RelayTunnelClient(local_token='master', trusted_devices=['phone'], require_trusted_device=True)
    client.reconfigure(url='', secret='', trusted_devices=[])
    frame = dict(path='/api/status', headers={'X-Noah-Token': 'master', 'X-Noah-Device-ID': 'phone'})
    assert client.handle_tunnel_http_request(frame)[0]['status'] == 403
    assert client.status()['require_trusted_device'] is True


def test_empty_strict_device_list_does_not_change_scoped_api_keys(tmp_path, monkeypatch):
    from noah import api_keys

    monkeypatch.setattr(api_keys, '_store_path', lambda: tmp_path / 'keys.json')
    key = api_keys.create_key('test', scopes=['models:read'])['key']
    ok, status, _ = verify_tunnel_client_auth(
        path='/v1/models', query='', headers={'Authorization': f'Bearer {key}'},
        local_token='master', trusted_devices=[], require_trusted_device=True, method='GET',
    )
    assert ok and status == 200

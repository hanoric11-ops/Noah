import base64
import hmac

import pytest

from noah.remote.screen_turn import screen_turn_from_env


def test_turn_is_opt_in_and_credential_does_not_expose_secret(monkeypatch):
    monkeypatch.delenv("NOAH_SCREEN_TURN_IP", raising=False)
    assert screen_turn_from_env() is None
    monkeypatch.setenv("NOAH_SCREEN_TURN_IP", "192.168.5.1")
    monkeypatch.setenv("NOAH_SCREEN_TURN_SECRET", "a" * 40)
    assert screen_turn_from_env() is None
    monkeypatch.setenv("NOAH_SCREEN_TURN_IP", "8.8.8.8")
    turn = screen_turn_from_env()
    ice = turn.ice_server((1900000000, "fixture"))
    assert ice["urls"] == "turn:8.8.8.8:3478?transport=udp"
    assert ice["username"] == "1900000000:noah-screen-fixture"
    assert ice["credential"] == base64.b64encode(hmac.digest(b"a" * 40, ice["username"].encode(), "sha1")).decode()
    assert "a" * 40 not in str(ice)


def test_turn_filters_untrusted_candidate_addresses_and_ports(monkeypatch):
    monkeypatch.setenv("NOAH_SCREEN_TURN_IP", "8.8.8.8")
    monkeypatch.setenv("NOAH_SCREEN_TURN_SECRET", "a" * 40)
    turn = screen_turn_from_env()
    media = "m=video 9 UDP/TLS/RTP/SAVPF 96\r\nc=IN IP4 10.8.0.2\r\n"
    invalid = ("a=candidate:1 1 udp 1 192.168.0.6 49160 typ host\r\n"
               "a=candidate:2 1 udp 1 1.1.1.1 49160 typ relay\r\n"
               "a=candidate:3 1 udp 1 8.8.8.8 49159 typ relay\r\n")
    with pytest.raises(ValueError):
        turn.relay_sdp(media + invalid, control=False)
    permitted = "a=candidate:4 1 udp 1 8.8.8.8 49160 typ relay raddr 10.8.0.2 rport 45678\r\n"
    result = turn.relay_sdp(media + invalid + permitted, control=False)
    assert result == media.replace("10.8.0.2", "0.0.0.0") + permitted.split(" raddr")[0] + "\r\n"

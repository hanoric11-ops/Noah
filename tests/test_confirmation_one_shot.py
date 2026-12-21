import threading
import time
from types import SimpleNamespace

import pytest

from noah.core_confirmation_runtime import request_confirm_via_bus, resolve_confirm_response


def _request(callback, *, timeout=1):
    core = SimpleNamespace(_ui_bus_seen=True, _confirm_lock=threading.Lock(), _pending_confirms={},
                           _chat_cancel_event=threading.Event(), _confirm_timeout_s=timeout, _chat_seq=0)
    core._save_action_override = lambda *_: pytest.fail('must not persist a sensitive approval')

    def send(msg):
        if msg['type'] == 'action.confirm_request':
            callback(core, msg['id'])

    core._bus = SimpleNamespace(send=send)
    result = request_confirm_via_bus(core, 'open_software', {'package_id': 'VideoLAN.VLC'},
                                     threading_module=threading, time_module=time)
    assert core._pending_confirms == {}
    return result


def test_confirmation_requires_boolean_and_first_response_wins():
    def callback(core, key):
        assert not resolve_confirm_response(core, {'id': key, 'approved': 'false'})
        assert not resolve_confirm_response(core, {'id': key, 'approved': 1})
        assert resolve_confirm_response(core, {'id': key, 'approved': False})
        assert not resolve_confirm_response(core, {'id': key, 'approved': True, 'remember': True})
    assert _request(callback) is False


def test_expired_ui_response_is_not_accepted():
    def callback(core, key):
        core._pending_confirms[key]['deadline'] = 0
        assert not resolve_confirm_response(core, {'id': key, 'approved': True})
    assert _request(callback, timeout=0.01) is None


def test_cancel_after_confirmation_preempts_dispatch():
    def callback(core, key):
        assert resolve_confirm_response(core, {'id': key, 'approved': True, 'remember': True})
        core._chat_cancel_event.set()
    assert _request(callback) is False

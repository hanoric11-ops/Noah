import threading
from types import SimpleNamespace

from noah import config
from noah.gateway import GatewayDaemon


def test_stop_drains_in_flight_poll_without_starting_other_channels(monkeypatch):
    monkeypatch.setattr(config, 'load', lambda: {})
    entered, release = threading.Event(), threading.Event()
    calls = []

    def telegram(**kwargs):
        calls.append('telegram')
        entered.set()
        assert release.wait(5)
        return {'ok': True}

    def other(**kwargs):
        calls.append('other')
        return {'ok': True}

    daemon = GatewayDaemon(gateway=SimpleNamespace(
        poll_telegram_once=telegram, poll_discord_once=other,
        poll_email_once=other, poll_gmail_once=other))
    daemon._STARTUP_DELAY_S = 0
    try:
        assert daemon.start()
        assert entered.wait(5)
        daemon.stop()
        status = daemon.status()
        assert status['running'] and status['stopping'] and not status['ready']
        assert not daemon.start()
    finally:
        release.set()
        daemon._thread.join(5)
    assert calls == ['telegram']
    assert daemon.last_poll['cancelled']
    assert not daemon.status()['running']
    assert daemon.status()['last_ok_ts'] == 0


def test_only_actual_channel_success_updates_last_success(monkeypatch):
    monkeypatch.setattr(config, 'load', lambda: {})
    result = {'ok': False}

    def poll(**kwargs):
        return dict(result)

    daemon = GatewayDaemon(gateway=SimpleNamespace(
        poll_telegram_once=poll, poll_discord_once=poll,
        poll_email_once=poll, poll_gmail_once=poll))
    daemon.running = True
    daemon.poll_once()
    assert daemon.status()['last_error'] == 'channel_errors=4'
    assert daemon.status()['last_ok_ts'] == 0 and not daemon.status()['ready']
    result.update(ok=True, skipped=True)
    daemon.poll_once()
    assert daemon.status()['last_ok_ts'] == 0 and not daemon.status()['ready']
    result.pop('skipped')
    daemon.poll_once()
    status = daemon.status()
    assert status['ready'] and status['last_ok_ts'] > 0
    assert set(status['channel_last_ok']) == {'telegram', 'discord', 'email', 'gmail'}
    # Simulate a hung poll without sleeping or depending on the wall clock.
    with monkeypatch.context() as clock:
        clock.setattr('noah.gateway.time.monotonic', lambda: daemon._healthy_poll_monotonic + 3 * daemon.interval_s)
        stale = daemon.status()
        assert stale['running'] and stale['poll_stale'] and not stale['ready']
        assert stale['last_ok_ts'] == status['last_ok_ts']
    result.update(ok=False)
    daemon.poll_once()
    assert not daemon.status()['ready']
    assert daemon.status()['last_ok_ts'] == status['last_ok_ts']

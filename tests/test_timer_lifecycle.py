import time

from noah import island_tools
from noah.actions.system import island_timer
from noah.core_home_island import handle_home_island
from noah.ui.island import IslandModel


def test_expired_timer_cannot_be_revived_and_completion_reaches_island(monkeypatch):
    manager = island_tools.TimerManager()
    monkeypatch.setattr(island_tools, 'get_timer_manager', lambda: manager)
    manager.start_timer(seconds=1, label='Tea', now=time.monotonic() - 2, timer_id='tea')
    assert 'Tea' in island_timer('list')  # Read-only chat must not consume the event.
    assert manager.pause_timer('tea') is None
    assert manager.resume_timer('tea') is None
    message = handle_home_island(None, {'id': 'tea'}, 'timer_toggle', None,
                                clip_store_class=None, time_module=time, enumerate_desktop_windows=lambda: [])
    assert not message['ok'] and message['timers'] == []
    assert [entry['id'] for entry in message['finished']] == ['tea']
    model = IslandModel()
    model.set_language('en')
    model.sync_timers(message['timers'], finished=message['finished'])
    assert 'Tea' in model.alert_text
    model.clear_alert()
    model.sync_timers(message['timers'], finished=message['finished'])
    assert not model.alert_title and manager.snapshot() == ([], [])


def test_chat_pause_resume_are_idempotent_and_keep_fractional_time(monkeypatch):
    manager = island_tools.TimerManager()
    monkeypatch.setattr(island_tools, 'get_timer_manager', lambda: manager)
    now = [100.0]
    monkeypatch.setattr(island_tools.time, 'monotonic', lambda: now[0])
    manager.start_timer(seconds=1, timer_id='one')
    now[0] += .75
    assert 'на паузе' in island_timer('pause', timer_id='one')
    assert 'на паузе' in island_timer('pause', timer_id='one')
    assert manager.snapshot()[0][0]['remaining_sec'] == 1
    now[0] = 200.0
    assert 'идёт' in island_timer('resume', timer_id='one')
    assert 'идёт' in island_timer('resume', timer_id='one')
    assert manager.snapshot(now=200.25)[1][0]['id'] == 'one'


def test_authoritative_delete_near_deadline_does_not_raise_finished_alert():
    model = IslandModel()
    model._timer_mgr.start_timer(seconds=2, label='Cancel me', now=100, timer_id='cancel')
    model.sync_timers([], finished=[], now=101.9)
    assert not model.alert_title
    assert not model.timers_snapshot(now=105)


def test_stopwatch_lap_numbers_keep_increasing_after_list_is_capped():
    manager = island_tools.TimerManager()
    manager.start_stopwatch(now=100)
    for tick in range(101, 111):
        snap = manager.lap_stopwatch(now=tick)
    assert [lap['idx'] for lap in snap['laps']] == list(range(10, 2, -1))

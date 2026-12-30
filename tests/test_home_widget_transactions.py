from concurrent.futures import ThreadPoolExecutor
from threading import Barrier, BrokenBarrierError
from types import SimpleNamespace

from noah.core import NoahCore
from noah.home_widgets import HomeWidgetsStore
from noah.remote.pwa import execute_remote_deck_action


def test_desktop_and_mobile_updates_share_one_transaction_lock(tmp_path, monkeypatch):
    # If the two stores use independent locks both read the old document
    # before either writes, reproducing the lost update deterministically.
    rendezvous = Barrier(2)
    load = HomeWidgetsStore._load_unlocked

    def load_before_writing(store):
        state = load(store)
        try:
            rendezvous.wait(timeout=.3)
        except BrokenBarrierError:
            pass
        return state

    monkeypatch.setattr(HomeWidgetsStore, '_load_unlocked', load_before_writing)
    core = SimpleNamespace(_profile='work', _home_widgets_dir=tmp_path, _config={})
    with ThreadPoolExecutor(2) as pool:
        desktop = pool.submit(NoahCore._home_action, core, {'action': 'task_add', 'title': 'desktop'})
        phone = pool.submit(execute_remote_deck_action, '/api/home',
                            {'action': 'note_add', 'text': 'mobile', 'profile': 'work'}, data_dir=tmp_path)
        assert desktop.result(timeout=3)['ok']
        status, payload = phone.result(timeout=3)
    assert status == 200 and payload['notes'] == payload['home']['notes']
    snapshot = HomeWidgetsStore(tmp_path, 'work').snapshot()
    assert [item['title'] for item in snapshot['tasks']] == ['desktop']
    assert [item['text'] for item in snapshot['notes']] == ['mobile']
    assert HomeWidgetsStore(tmp_path, 'other').snapshot()['tasks'] == []


def test_widget_rename_does_not_delete_existing_destination(tmp_path):
    first = HomeWidgetsStore(tmp_path, 'first')
    second = HomeWidgetsStore(tmp_path, 'second')
    assert first.add_task('keep source')['ok']
    assert second.add_note('keep destination')['ok']
    assert not HomeWidgetsStore.rename_profile(tmp_path, 'first', 'second')
    assert first.snapshot()['tasks'][0]['title'] == 'keep source'
    assert second.snapshot()['notes'][0]['text'] == 'keep destination'
    assert HomeWidgetsStore.rename_profile(tmp_path, 'first', 'third')
    assert HomeWidgetsStore(tmp_path, 'third').snapshot()['tasks'][0]['title'] == 'keep source'


def test_resume_without_id_does_not_resume_a_completed_checkpoint_again(tmp_path):
    store = HomeWidgetsStore(tmp_path)
    first = store.park_task('resume once')
    assert first['ok'] and store.resume_task()['ok']
    assert not store.resume_task()['ok']
    assert store.list_parked()[0]['status'] == 'resumed'

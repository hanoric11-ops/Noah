import threading

from noah.screensense import ScreenWatcher


def test_stop_during_full_capture_discards_frame_and_resumes(monkeypatch, tmp_path):
    entered = threading.Event()
    release = threading.Event()
    resumed = threading.Event()
    calls = []
    notices = []
    watcher = ScreenWatcher({}, tmp_path, on_change=lambda *args: notices.append(args))
    watcher.interval = 0.01

    def thumb():
        calls.append(1)
        if len(calls) == 3:
            watcher.stop()
            resumed.set()
        return object()

    def full(path):
        entered.set()
        assert release.wait(5)
        path.write_bytes(b'cancelled frame')
        return path

    monkeypatch.setattr(watcher, '_capture_thumb', thumb)
    monkeypatch.setattr(watcher, '_capture_full', full)
    monkeypatch.setattr('noah.screensense.images_diff', lambda *_: 100)
    watcher.start()
    old = watcher._thread
    try:
        assert entered.wait(5)
        watcher.stop()
        assert watcher.status()['stopping'] and not watcher.status()['ready']
        watcher.start()
        assert watcher._thread is old
        release.set()
        assert resumed.wait(5)
        assert not notices
        assert not list(watcher.screen_dir.iterdir())
    finally:
        watcher.stop()
        release.set()
        old.join(5)
        worker = watcher._thread
        if worker is not None:
            worker.join(5)

"""Exercise the Qt setup flow without requiring a live provider."""
import os
from threading import Event
from types import SimpleNamespace

import pytest


def test_setup_dialog_stays_responsive_and_saves_only_verified_settings(monkeypatch):
    os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
    pytest.importorskip('PySide6')
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication, QDialog, QLabel, QLineEdit, QPushButton, QWidget

    from noah.actions import n8n
    from noah.ui.panel_avatar_persona_mixin import _PanelAvatarPersonaMixin

    app = QApplication.instance() or QApplication([])
    saved, messages, errors = [], [], []
    first_started, release = Event(), Event()

    def probe(url, _key):
        if url.endswith('/bad'):
            first_started.set()
            release.wait(2)
            return False, 'fixture access denied'
        return True, ''

    monkeypatch.setattr(n8n, 'probe_connection', probe)
    monkeypatch.setattr(n8n, 'save_config', lambda **kwargs: saved.append(kwargs))
    monkeypatch.setattr('noah.config.load', lambda: {'n8n': {'base_url': 'http://127.0.0.1/bad'}})

    class Panel(QWidget, _PanelAvatarPersonaMixin):
        bus = SimpleNamespace(send=messages.append)

        def _toast(self, *_args):
            pass

    panel = Panel()
    stage = 0
    timer = QTimer()

    def exercise():
        nonlocal stage
        dlg = app.activeModalWidget()
        if not isinstance(dlg, QDialog):
            return
        test = next(b for b in dlg.findChildren(QPushButton) if b.text() == 'Проверить и сохранить')
        try:
            if stage == 0:
                stage = 1
                test.click()
            elif stage == 1 and first_started.is_set():
                assert not test.isEnabled() and not saved
                stage = 2
                release.set()
            elif stage == 2 and test.isEnabled():
                assert not saved
                assert any('fixture access denied' in label.text() for label in dlg.findChildren(QLabel))
                stage = 3
                dlg.findChildren(QLineEdit)[0].setText('http://127.0.0.1/good')
                test.click()
        except AssertionError as exc:
            errors.append(exc)
            dlg.reject()

    def timeout():
        dlg = app.activeModalWidget()
        if isinstance(dlg, QDialog):
            errors.append(AssertionError('setup dialog did not finish'))
            dlg.reject()

    watchdog = QTimer()
    watchdog.setSingleShot(True)
    watchdog.timeout.connect(timeout)
    timer.timeout.connect(exercise)
    watchdog.start(4000)
    timer.start(10)
    try:
        panel._open_n8n_setup_dialog()
    finally:
        timer.stop()
        watchdog.stop()
        release.set()
    assert not errors
    assert saved == [{'base_url': 'http://127.0.0.1/good', 'api_key': ''}]
    assert [message['type'] for message in messages] == ['config.updated', 'quick.run']

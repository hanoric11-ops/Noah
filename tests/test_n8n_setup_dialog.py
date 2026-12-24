"""Exercise the Qt setup flow without requiring a live provider."""
import os
from threading import Event
from types import SimpleNamespace

import pytest


@pytest.fixture(scope="module")
def qt_app():
    os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
    pytest.importorskip('PySide6')
    from PySide6.QtWidgets import QApplication

    return QApplication.instance() or QApplication([])


@pytest.mark.parametrize('cancel', [False, True], ids=['retry-and-save', 'close-while-pending'])
def test_setup_dialog_stays_responsive_and_saves_only_verified_settings(monkeypatch, qt_app, cancel):
    from PySide6.QtCore import QCoreApplication, QEvent, QTimer
    from PySide6.QtWidgets import QDialog, QLabel, QLineEdit, QPushButton, QWidget

    from noah.actions import n8n
    from noah.ui.panel_avatar_persona_mixin import _PanelAvatarPersonaMixin

    app = qt_app
    saved, messages, errors = [], [], []
    first_started, release, finished = Event(), Event(), Event()

    def probe(url, _key):
        if url.endswith('/bad'):
            first_started.set()
            release.wait(2)
            finished.set()
            return (True, '') if cancel else (False, 'fixture access denied')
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
                if cancel:
                    dlg.reject()
                else:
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
        assert finished.wait(2)
        panel.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        app.processEvents()
    assert not errors
    if cancel:
        assert stage == 2
        assert not saved and not messages
        return
    assert saved == [{'base_url': 'http://127.0.0.1/good', 'api_key': ''}]
    assert [message['type'] for message in messages] == ['config.updated', 'quick.run']


def test_workflow_export_saves_json_without_resetting_canvas(tmp_path, monkeypatch, qt_app):
    import json
    from PySide6.QtWidgets import QFileDialog, QWidget

    import noah
    from noah.core_handlers.automation import handle_automation
    from noah.ui.panel_bus_feature_result_handlers_mixin import _PanelBusFeatureResultHandlersMixin
    from noah.workflow_builder import WorkflowEngine

    monkeypatch.setattr(noah, 'DATA_DIR', tmp_path)
    engine = WorkflowEngine(tmp_path)
    engine.save_workflow({'name': 'Русский сценарий', 'steps': [{'title': 'Шаг'}]})
    outgoing, notices = [], []
    bus = SimpleNamespace(send=outgoing.append)
    handle_automation(None, bus, {'action': 'wf_export_n8n', 'name': 'missing'}, 'automation.action')
    assert not outgoing[-1]['ok'] and 'n8n_template' not in outgoing[-1]
    handle_automation(None, bus, {'action': 'wf_export_n8n', 'name': 'Русский сценарий'}, 'automation.action')
    event = outgoing[-1]
    assert event['ok'] and event['n8n_template']['name'] == 'Русский сценарий'

    class Panel(QWidget, _PanelBusFeatureResultHandlersMixin):
        automation_out = SimpleNamespace(setPlainText=notices.append)
        wf_canvas = SimpleNamespace(set_workflow=lambda *_: pytest.fail('export reset the canvas'))
        _active_wf_name = 'Русский сценарий'

    panel = Panel()
    path = tmp_path / 'template.json'
    try:
        monkeypatch.setattr(QFileDialog, 'getSaveFileName', lambda *_: ('', ''))
        panel._handle_bus_automation_result(event, 'automation.result')
        assert 'отменён' in notices[-1] and not path.exists()
        monkeypatch.setattr(QFileDialog, 'getSaveFileName', lambda *_: (str(path), ''))
        panel._handle_bus_automation_result(event, 'automation.result')
        assert 'Шаблон сохранён' in notices[-1]
        assert json.loads(path.read_text(encoding='utf-8')) == event['n8n_template']
        assert panel._active_wf_name == 'Русский сценарий'
    finally:
        panel.deleteLater()
        qt_app.processEvents()


def test_automatic_run_does_not_replace_selected_workflow_or_paint_other_results():
    pytest.importorskip('PySide6')
    from noah.ui.panel_bus_feature_result_handlers_mixin import _PanelBusFeatureResultHandlersMixin

    graphs, banners = [], []
    panel = SimpleNamespace(_active_wf_name='Selected', wf_canvas=SimpleNamespace(set_workflow=lambda *x: graphs.append(x)),
                            _show_banner=lambda *x: banners.append(x))
    first = {'id': 'other', 'name': 'Other'}
    selected = {'id': 'picked', 'name': 'Selected'}
    details = {'action': 'wf_trigger', 'workflows': [first, selected], 'message': 'Finished'}
    handle = _PanelBusFeatureResultHandlersMixin._handle_bus_automation_result
    handle(panel, {**details, 'last_run': {'wf_id': 'other'}}, 'automation.result')
    assert not graphs and len(banners) == 1 and panel._active_wf_name == 'Selected'
    handle(panel, {**details, 'last_run': {'wf_id': 'picked'}}, 'automation.result')
    assert graphs == [(selected, {'wf_id': 'picked'})] and len(banners) == 2


def test_kanban_response_preserves_selected_canvas(tmp_path, monkeypatch):
    pytest.importorskip('PySide6')
    import noah
    from noah.core_handlers.automation import handle_automation
    from noah.ui.panel_bus_feature_result_handlers_mixin import _PanelBusFeatureResultHandlersMixin
    from noah.workflow_builder import WorkflowEngine

    monkeypatch.setattr(noah, 'DATA_DIR', tmp_path)
    wf = WorkflowEngine(tmp_path).save_workflow({'name': 'Selected'})
    boards, graphs = [], []
    panel = SimpleNamespace(_active_wf_name=wf['name'], _fill_kanban_board=boards.append,
                            wf_canvas=SimpleNamespace(set_workflow=lambda *args: graphs.append(args)))
    replies = []
    bus = SimpleNamespace(send=replies.append)

    def action(command, **payload):
        handle_automation(None, bus, {'action': command, **payload}, 'automation.action')
        reply = replies[-1]
        _PanelBusFeatureResultHandlersMixin._handle_bus_automation_result(panel, reply, reply['type'])
        assert panel._active_wf_name == wf['name'] and not graphs
        return reply

    assert not action('wf_create_template', template_id='missing')['ok']
    assert not action('wf_add_step', name='missing')['ok']
    assert not action('wf_delete', name='missing')['ok']
    assert not action('wf_kanban_add', title='  ')['ok']
    result = action('wf_kanban_add', title='Card')
    assert result['ok'] and boards[-1]['total'] == 1
    card_id = result['kanban']['card']['id']
    assert not action('wf_kanban_move', card_id=card_id, column='bad-column')['ok']
    assert action('wf_kanban_move', card_id=card_id, column='plan')['ok']
    assert action('wf_kanban_delete', card_id=card_id)['ok'] and boards[-1]['total'] == 0
    assert not action('wf_kanban_delete', card_id=card_id)['ok']

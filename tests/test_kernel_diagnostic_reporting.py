from noah.cores import cores_report_text
from noah.cores.adapters import HandleKernelAdapter


def test_failed_status_does_not_erase_liveness_or_error():
    class Service:
        running = True

        def status(self):
            raise RuntimeError('private details')

    info = HandleKernelAdapter('index', Service()).snapshot()
    assert info['running'] is True
    assert info['ready'] is None
    assert info['diagnostic_error'] == 'status_unavailable'
    text = cores_report_text(statuses=[{
        'name': 'index', 'runtime': {'known': True, 'pid_alive': None}, 'live': info,
    }])
    assert 'alive=unknown' in text and 'ready: unknown' in text
    assert 'status_unavailable' in text and 'private details' not in text


def test_supervisor_distinguishes_failed_check_from_last_success(tmp_path, monkeypatch):
    import psutil
    from noah import supervisor

    svc = supervisor.Supervisor(data_dir=tmp_path)
    monkeypatch.setattr(svc, '_refresh_allowed', lambda: set())
    monkeypatch.setattr(psutil, 'net_connections', lambda **kwargs: [])
    monkeypatch.setattr(supervisor, 'scan_self_copies', lambda dirs: [])
    svc.sample_once()
    first = svc.report()['checks']
    assert first['network']['state'] == 'ok' and first['network']['last_ok_ts'] > 0

    def fail(**kwargs):
        raise PermissionError('test')

    monkeypatch.setattr(psutil, 'net_connections', fail)
    svc.sample_once()
    report = svc.report()
    assert report['last_sample_ts'] >= first['network']['last_ok_ts']
    assert report['checks']['network'] == {'state': 'error', 'last_ok_ts': first['network']['last_ok_ts']}
    assert report['checks']['copies']['state'] == 'ok'


def test_active_probe_reports_ipc_independently_of_process(monkeypatch, tmp_path):
    import json
    import os
    from types import SimpleNamespace
    from noah import supervisor_worker
    from noah.core_cores_runtime import cores_status_payload

    (tmp_path / 'supervisor_ipc.json').write_text(json.dumps({'pid': os.getpid()}), encoding='utf-8')
    monkeypatch.setattr(supervisor_worker.SupervisorIpcClient, 'from_data_dir',
                        lambda *args, **kwargs: SimpleNamespace(ping=lambda: {'ok': False}))
    report = cores_status_payload(probe_health=True, data_dir=str(tmp_path))
    status = next(item for item in report['cores'] if item['name'] == 'supervisor')['runtime']
    assert status['pid_alive'] is True and status['ipc_responding'] is False

import json
import sys
from pathlib import Path

import pytest

from noah.brains import llmfit


def payload(**model_updates):
    model = dict(name='Example/Model', best_quant='Q4_K_M', effective_context_length=8192,
                 fit_level='good', runtime='llamacpp', memory_required_gb=6.5, score=82)
    model.update(model_updates)
    return json.dumps({'system': {'ram_gb': 16}, 'models': [model]}).encode()


def test_recommendation_protocol(monkeypatch):
    calls = []

    def run(path, *args):
        calls.append((path, args))
        return b'llmfit 1.1.26\n' if args == ('--version',) else payload()

    monkeypatch.setattr(llmfit, '_run', run)
    assert llmfit.recommend(sys.executable) == (
        llmfit.Recommendation('Example/Model', 'Q4_K_M', 8192, 6.5, 'good', 82),
    )
    assert calls[1] == (Path(sys.executable), ('--no-dashboard', '--json', '--codes', 'recommend',
                        '-n', '10', '--runtime', 'llamacpp', '--min-fit', 'good'))


@pytest.mark.parametrize('data', [b'not-json', b'{"error":{}}', payload(score=float('nan')),
                                  payload(fit_level='marginal'), payload(runtime='mlx'),
                                  payload(effective_context_length=True), b'{"system":{},"models":[]}'])
def test_invalid_response_falls_back(monkeypatch, data):
    monkeypatch.setattr(llmfit, '_run', lambda path, *args:
                        b'llmfit 1.1.26' if args == ('--version',) else data)
    assert llmfit.recommend(sys.executable) is None


def test_no_execution_for_missing_path_and_no_recommendation_for_unknown_version(monkeypatch):
    calls = []

    def run(path, *args):
        calls.append(args)
        return b'llmfit 2.0.0'

    monkeypatch.setattr(llmfit, '_run', run)
    assert llmfit.recommend('llmfit') is None
    assert not calls
    assert llmfit.recommend(sys.executable) is None
    assert calls == [('--version',)]


def test_child_output_bound(monkeypatch):
    monkeypatch.setattr(llmfit, '_MAX_OUTPUT', 64)
    assert llmfit._run(Path(sys.executable), '-c', 'print("ok")').strip() == b'ok'
    with pytest.raises(ValueError, match='limit'):
        llmfit._run(Path(sys.executable), '-c', 'print("a" * 1000000)')


def test_child_timeout(monkeypatch):
    monkeypatch.setattr(llmfit, '_TIMEOUT', 0.1)
    with pytest.raises(ValueError, match='timeout'):
        llmfit._run(Path(sys.executable), '-c', 'import time; time.sleep(30)')

import hashlib
import subprocess

import pytest

from scripts import audit_published_release as audit


TAG = 'v1.0-rc.1'
SHA = 'a' * 40


@pytest.fixture
def published():
    sums = {name: hashlib.sha256(name.encode()).hexdigest() for name in audit.release_names(TAG)}
    raw = ''.join(f'{value}  {name}\n' for name, value in sorted(sums.items())).encode('ascii')
    sums['SHA256SUMS.txt'] = hashlib.sha256(raw).hexdigest()
    release = {'tag_name': TAG, 'target_commitish': SHA, 'prerelease': True, 'draft': False,
               'assets': [{'name': name, 'digest': f'sha256:{digest}', 'state': 'uploaded',
                           'size': len(raw) if name == 'SHA256SUMS.txt' else 1} for name, digest in sums.items()]}
    return release, raw


def test_all_published_assets_match_the_release_checksum_manifest(published):
    release, raw = published
    assert audit.verify(TAG, release, SHA, raw, expected_commit=SHA) == 9


@pytest.mark.parametrize('problem', ['draft', 'stable', 'missing', 'duplicate', 'digest', 'empty', 'pending', 'ref', 'expected', 'checksum'])
def test_audit_rejects_inconsistent_release(published, problem):
    release, raw = published
    resolved = expected = SHA
    if problem == 'draft':
        release['draft'] = True
    elif problem == 'stable':
        release['prerelease'] = False
    elif problem == 'missing':
        release['assets'].pop()
    elif problem == 'duplicate':
        release['assets'].append(release['assets'][0])
    elif problem == 'digest':
        release['assets'][0]['digest'] = 'sha256:' + '0' * 64
    elif problem == 'empty':
        release['assets'][0]['size'] = 0
    elif problem == 'pending':
        release['assets'][0]['state'] = 'starter'
    elif problem == 'ref':
        resolved = 'b' * 40
    elif problem == 'expected':
        expected = 'b' * 40
    else:
        raw += raw.splitlines(keepends=True)[0]
    with pytest.raises(ValueError):
        audit.verify(TAG, release, resolved, raw, expected_commit=expected)


def test_audit_reads_only_metadata_and_the_small_checksum_file(published, monkeypatch):
    from pathlib import Path

    release, raw = published
    calls = []

    def read(path):
        calls.append(path)
        return {'sha': SHA} if '/commits/' in path else release

    def run(command, **kwargs):
        assert command == ['gh', 'release', 'download', TAG, '--repo', 'org/noah', '--pattern',
                           'SHA256SUMS.txt', '--dir', command[-1]]
        (Path(command[-1]) / 'SHA256SUMS.txt').write_bytes(raw)
        return subprocess.CompletedProcess(command, 0)

    monkeypatch.setattr(audit, '_api', read)
    monkeypatch.setattr(audit.subprocess, 'run', run)
    assert audit.audit('org/noah', TAG) == 9
    assert calls == [f'repos/org/noah/releases/tags/{TAG}', f'repos/org/noah/commits/{TAG}']


def test_publish_audit_compares_hosted_metadata_to_local_staged_checksums(published, tmp_path, monkeypatch):
    release, raw = published
    sums = tmp_path / 'SHA256SUMS.txt'
    sums.write_bytes(raw)
    monkeypatch.setattr(audit, '_api', lambda path: {'sha': SHA} if '/commits/' in path else release)
    monkeypatch.setattr(audit.subprocess, 'run', lambda *a, **kw: pytest.fail('must not redownload local input'))
    assert audit.audit('org/noah', TAG, sums=sums, expected_commit=SHA) == 9
    release['assets'][0]['digest'] = None
    with pytest.raises(ValueError, match='digest'):
        audit.audit('org/noah', TAG, sums=sums, expected_commit=SHA)

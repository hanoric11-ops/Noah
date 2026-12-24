
import pytest

from scripts import release_candidate_manifest as manifest
from scripts import verify_windows_candidate_bundle as bundle


@pytest.fixture
def download(tmp_path, monkeypatch):
    monkeypatch.setattr(manifest, '_identity', lambda root, platform: ('a' * 40, '1.0'))
    paths = [tmp_path / name for name in (
        'dist/Noah-Setup-v1.0.exe', 'dist/Noah-win64.zip', 'build/Noah_Setup.iss',
        'build/release-inventory.json', 'data/release/Noah-v1.0-portable.zip',
    )]
    for path in paths:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b'original')
    manifest.create('windows', tmp_path / 'build/windows-candidate.json', paths, tmp_path)
    return tmp_path


def test_downloaded_candidate_accepts_exact_layout(download):
    assert bundle.verify(download, download)['revision'] == 'a' * 40


@pytest.mark.parametrize('change', ['missing', 'extra', 'misplaced', 'mutated', 'linked_dir', 'linked_file', 'wrong_revision'])
def test_downloaded_candidate_rejects_changed_layout_or_payload(download, change, monkeypatch):
    path = download / 'dist/Noah-win64.zip'
    if change == 'missing':
        path.unlink()
    elif change == 'extra':
        (download / 'build/unexpected.tmp').write_text('unexpected')
    elif change == 'misplaced':
        path.rename(download / path.name)
    elif change == 'mutated':
        path.write_bytes(b'modified')
    elif change in ('linked_dir', 'linked_file'):
        target = path.parent if change == 'linked_dir' else path
        old = target.rename(download.parent / f'old-{target.name}')
        try:
            target.symlink_to(old, target_is_directory=old.is_dir())
        except (OSError, NotImplementedError):
            pytest.skip('symlinks unavailable')
    else:
        monkeypatch.setattr(manifest, '_identity', lambda root, platform: ('b' * 40, '1.0'))
    with pytest.raises(ValueError):
        bundle.verify(download, download)


def test_cli_does_not_report_unexpected_names_or_host_paths(download, monkeypatch, capsys):
    (download / 'private-name.txt').touch()
    monkeypatch.setattr(bundle.sys, 'argv', ['verify_windows_candidate_bundle.py', str(download)])
    with pytest.raises(SystemExit, match='1'):
        bundle.main()
    message = capsys.readouterr().err
    assert 'failed layout or manifest verification' in message
    assert 'private-name' not in message and str(download) not in message

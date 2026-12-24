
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


def test_stage_payload_has_only_verified_files_and_a_complete_checksum_list(download, tmp_path):
    from scripts.release_inventory import _file_digest
    from scripts.stage_release_candidate import stage

    mobile = tmp_path.parent / 'android-artifact'
    mobile.mkdir()
    apk = mobile / 'NoahMobile.apk'
    apk.write_bytes(b'fixture apk')
    manifest.create('android', mobile / 'android-candidate.json', [apk], tmp_path)
    for with_mobile in (False, True):
        destination = tmp_path.parent / ('preview-with-apk' if with_mobile else 'preview-windows')
        names = stage(download, destination, android=mobile if with_mobile else None, root=tmp_path)
        assert set(names) == {file.name for file in destination.iterdir()}
        assert ('NoahMobile.apk' in names) == with_mobile
        checksums = (destination / 'SHA256SUMS.txt').read_text(encoding='ascii').splitlines()
        assert checksums == [f'{_file_digest(destination / name)}  {name}' for name in sorted(set(names) - {'SHA256SUMS.txt'})]
        with pytest.raises(ValueError, match='already exists'):
            stage(download, destination, root=tmp_path)


def test_staging_rejects_invalid_android_without_leaving_a_partial_payload(download, tmp_path):
    from scripts.stage_release_candidate import stage

    mobile = tmp_path.parent / 'broken-android'
    mobile.mkdir()
    apk = mobile / 'NoahMobile.apk'
    apk.write_bytes(b'fixture apk')
    manifest.create('android', mobile / 'android-candidate.json', [apk], tmp_path)
    apk.write_bytes(b'altered apk')
    destination = tmp_path.parent / 'preview'
    with pytest.raises(ValueError, match='artifact content'):
        stage(download, destination, android=mobile, root=tmp_path)
    assert not destination.exists()


def test_staging_refuses_destination_inside_download(download, tmp_path):
    from scripts.stage_release_candidate import stage

    with pytest.raises(ValueError, match='inside a downloaded bundle'):
        stage(download, download / 'staged', root=tmp_path)
    assert not (download / 'staged').exists()

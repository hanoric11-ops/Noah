import hashlib
import zipfile

import pytest

from scripts.release_inventory import inventory


def test_release_inventory_records_hash_and_notice_without_reading_archive_payload(tmp_path):
    archive = tmp_path / 'candidate.zip'
    with zipfile.ZipFile(archive, 'w') as zf:
        zf.writestr('Noah/LICENSES/MIT.txt', 'test notice')
        zf.writestr('Noah/config.json', 'PRIVATE_FIXTURE')
        zf.writestr('Noah/.env', 'PRIVATE_FIXTURE')
        zf.writestr('Noah/_internal/Qt6Core.dll', 'fixture')
    result = inventory(archive)
    assert result['sha256'] == hashlib.sha256(archive.read_bytes()).hexdigest()
    entries = {r['path']: r for r in result['entries']}
    assert entries['Noah/LICENSES/MIT.txt']['kind'] == 'notice'
    assert entries['Noah/.env']['review'] == 'possible_private_or_runtime_file'
    assert entries['Noah/config.json']['review'] == 'verify_factory_defaults'
    assert entries['Noah/_internal/Qt6Core.dll']['kind'] == 'binary_or_resource'
    assert 'PRIVATE_FIXTURE' not in str(result)


@pytest.mark.parametrize('name', ['../outside', '/absolute', 'C:/absolute', 'bad\\name', 'A.dll'])
def test_release_inventory_rejects_unsafe_or_case_duplicate_zip_paths(tmp_path, name):
    path = tmp_path / 'unsafe.apk'
    with zipfile.ZipFile(path, 'w') as zf:
        zf.writestr('a.dll', 'test')
        # ZipInfo normalizes backslashes on Windows before writing. Preserve the
        # malformed member name verbatim so every platform tests the same bytes.
        member = zipfile.ZipInfo(name)
        member.filename = name
        zf.writestr(member, 'test')
    with pytest.raises(ValueError, match='archive member'):
        inventory(path)


def test_release_inventory_hashes_directory_members_and_rejects_symlinks(tmp_path):
    d = tmp_path / 'dist'
    d.mkdir()
    (d / 'Qt6Core.dll').write_bytes(b'fixture')
    assert inventory(d)['entries'][0]['sha256'] == hashlib.sha256(b'fixture').hexdigest()
    try:
        (d / 'linked').symlink_to(d / 'Qt6Core.dll')
    except OSError:
        pytest.skip('symlinks not supported')
    with pytest.raises(ValueError, match='linked artifact member'):
        inventory(d)


def test_readiness_flags_missing_notices_and_private_filenames(tmp_path, monkeypatch):
    from noah import __version__
    from scripts import prepare_release

    (tmp_path / 'VERSION.txt').write_text(__version__, encoding='utf-8')
    monkeypatch.setattr(prepare_release, 'ROOT', tmp_path)
    monkeypatch.setattr(prepare_release, '_tracked_paths', lambda: {'relay/.env.production', '.env.example'})
    issues = prepare_release._check_tree()
    assert any('THIRD_PARTY_NOTICES.md' in line for line in issues)
    assert any('relay/.env.production' in line for line in issues)
    assert not any('.env.example' in line for line in issues)


def test_bundled_speaker_fixture_is_reproducible_without_third_party_recordings(tmp_path):
    from pathlib import Path
    from scripts.generate_audio_sample import generate

    path = tmp_path / 'tone.wav'
    generate(path)
    tracked = Path(__file__).resolve().parents[1] / 'assets' / 'sound_samples' / 'tone_440hz.wav'
    assert path.read_bytes() == tracked.read_bytes()


def test_config_privacy_check_reports_categories_without_echoing_values():
    from scripts.prepare_release import _config_privacy_fields

    data = {'gmail': {'user_email': 'me', 'refresh_token': ''},
            'profiles': [{'user_city': 'PRIVATE_FIXTURE'}],
            'paths': ['C:/PRIVATE_FIXTURE', 'relative/data'],
            'some': {'client_secret': 'SECRET_FIXTURE'}}
    assert _config_privacy_fields(data) == {'user_city', 'machine_path', 'client_secret'}


@pytest.mark.parametrize('paths', [('Noah/data', 'Noah/data/file'),
                                   ('Noah/data/file', 'Noah/data'),
                                   ('Noah/data/a', 'Noah/Data/b')])
def test_release_inventory_rejects_conflicting_file_and_directory_names(tmp_path, paths):
    path = tmp_path / 'candidate.zip'
    with zipfile.ZipFile(path, 'w') as zf:
        for name in paths:
            zf.writestr(name, 'fixture')
    with pytest.raises(ValueError, match='conflicts'):
        inventory(path)

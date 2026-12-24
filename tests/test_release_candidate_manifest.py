import json

import pytest

from scripts import release_candidate_manifest as manifest


@pytest.fixture
def source(tmp_path, monkeypatch):
    monkeypatch.setattr(manifest, '_identity', lambda _root, _platform: ('a' * 40, '1.0'))
    return tmp_path


def test_manifest_binds_file_hashes_version_platform_and_revision(source, monkeypatch):
    apk = source / 'NoahMobile.apk'
    apk.write_bytes(b'fixture data')
    path = source / 'android-candidate.json'
    result = manifest.create('android', path, [apk], source)
    assert result['revision'] == 'a' * 40
    assert result['version'] == '1.0' and result['platform'] == 'android'
    manifest.verify('android', path, [apk], source)
    apk.write_bytes(b'changed data')  # Same length, different digest.
    with pytest.raises(ValueError, match='artifact content'):
        manifest.verify('android', path, [apk], source)
    apk.write_bytes(b'fixture data')
    monkeypatch.setattr(manifest, '_identity', lambda _root, _platform: ('b' * 40, '1.0'))
    with pytest.raises(ValueError, match='checkout'):
        manifest.verify('android', path, [apk], source)


def test_windows_manifest_requires_exact_set_and_rejects_duplicates(source):
    files = []
    for name in ('Noah-Setup-v1.0.exe', 'Noah-v1.0-portable.zip', 'Noah-win64.zip',
                 'Noah_Setup.iss', 'release-inventory.json'):
        path = source / name
        path.write_bytes(b'fixture')
        files.append(path)
    output = source / 'windows-candidate.json'
    manifest.create('windows', output, files, source)
    manifest.verify('windows', output, list(reversed(files)), source)
    for invalid in (files[1:], files + files[:1], files + [output]):
        with pytest.raises(ValueError, match='filenames'):
            manifest.verify('windows', output, invalid, source)


def test_bad_json_fields_and_manifest_overwrite_are_refused(source):
    apk = source / 'NoahMobile.apk'
    apk.write_bytes(b'fixture')
    with pytest.raises(ValueError, match='overwrite'):
        manifest.create('android', apk, [apk], source)
    path = source / 'android-candidate.json'
    payload = manifest.create('android', path, [apk], source)
    payload['schema'] = True
    path.write_text(json.dumps(payload), encoding='utf-8')
    with pytest.raises(ValueError, match='checkout or artifact'):
        manifest.verify('android', path, [apk], source)
    path.write_text('{"revision":"first","revision":"second"}', encoding='utf-8')
    with pytest.raises(ValueError, match='duplicate'):
        manifest.verify('android', path, [apk], source)


def test_android_and_windows_use_separate_version_sources(tmp_path, monkeypatch):
    from types import SimpleNamespace

    (tmp_path / 'android').mkdir()
    (tmp_path / 'VERSION.txt').write_text('1.0\n')
    (tmp_path / 'android' / 'VERSION.txt').write_text('1.0.1\n')
    monkeypatch.setattr(manifest.subprocess, 'run', lambda *a, **kw: SimpleNamespace(stdout='a' * 40))
    assert manifest._identity(tmp_path, 'windows')[1] == '1.0'
    assert manifest._identity(tmp_path, 'android')[1] == '1.0.1'


def test_cli_summary_only_appends_verified_artifacts(source, monkeypatch, capsys):
    apk = source / 'NoahMobile.apk'
    apk.write_bytes(b'fixture data')
    path = source / 'android-candidate.json'
    expected = manifest.create('android', path, [apk], source)
    summary = source / 'summary.md'
    summary.write_text('Existing check\n', encoding='utf-8')

    def run(output):
        monkeypatch.setattr(manifest.sys, 'argv', ['manifest', 'verify', 'android', str(path),
                                                   str(apk), '--summary', str(output)])
        return manifest.main()

    assert run(summary) == 0
    text = summary.read_text(encoding='utf-8')
    assert text.startswith('Existing check\n## Android candidate 1.0\n')
    assert expected['revision'] in text and expected['artifacts'][apk.name]['sha256'] in text
    assert str(source) not in text
    with pytest.raises(SystemExit, match='1'):
        run(path)
    assert 'summary must not modify' in capsys.readouterr().err
    apk.write_bytes(b'modified payload')
    with pytest.raises(SystemExit, match='1'):
        run(summary)
    assert summary.read_text(encoding='utf-8') == text

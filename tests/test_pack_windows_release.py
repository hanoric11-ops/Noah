import json
import struct
import zipfile

import pytest

from noah.config import DEFAULTS
from scripts.pack_windows_release import pack, verify
from scripts.prepare_release import sanitize_commercial_config


def _pe_fixture(machine=0x8664):
    data = bytearray(256)
    data[:2] = b'MZ'
    struct.pack_into('<I', data, 60, 64)
    data[64:68] = b'PE\0\0'
    struct.pack_into('<HH', data, 68, machine, 1)
    struct.pack_into('<HHH', data, 84, 2, 0x0002, 0x20b)
    return bytes(data)


@pytest.fixture
def candidate(tmp_path):
    bundle = tmp_path / 'dist' / 'Noah'
    internal = bundle / '_internal'
    internal.mkdir(parents=True)
    (bundle / 'Noah.exe').write_bytes(_pe_fixture())
    (internal / 'VERSION.txt').write_text('1.0\n', encoding='utf-8')
    (tmp_path / 'VERSION.txt').write_text('1.0\n', encoding='utf-8')
    (internal / 'config.default.json').write_text(json.dumps(sanitize_commercial_config(DEFAULTS)), encoding='utf-8')
    for name in ('LICENSE', 'THIRD_PARTY_NOTICES.md', 'LICENSES/CC0-1.0.txt',
                 'LICENSES/LGPL-3.0.txt', 'LICENSES/VRM-Public-License-1.0-Notice.txt', 'LICENSES/extra.txt'):
        path = tmp_path / name
        path.parent.mkdir(exist_ok=True)
        path.write_text(name, encoding='utf-8')
    return tmp_path, bundle, tmp_path / 'dist' / 'Noah-win64.zip'


def test_windows_bundle_preserves_licenses_and_public_cacert(candidate):
    root, bundle, output = candidate
    cacert = bundle / '_internal' / 'certifi' / 'cacert.pem'
    cacert.parent.mkdir()
    cacert.write_text('-----BEGIN CERTIFICATE-----\nfixture\n-----END CERTIFICATE-----\n', encoding='utf-8')
    (bundle / 'LICENSE').write_bytes((root / 'LICENSE').read_bytes())
    report = pack(bundle, output, root)
    assert verify(output, root) == report
    with zipfile.ZipFile(output) as zf:
        assert zf.namelist().count('Noah/LICENSE') == 1
        assert 'Noah/LICENSES/extra.txt' in zf.namelist()
        assert 'Noah/_internal/certifi/cacert.pem' in zf.namelist()


@pytest.mark.parametrize('filename,payload,error', [
    ('Noah.exe', _pe_fixture(0x014c), 'Windows x64 executable'),
    ('Noah.exe', b'not executable', 'not a Windows PE'),
    ('data/prefs.json', b'PRIVATE_FIXTURE', 'personal configuration'),
    ('config.json', b'PRIVATE_FIXTURE', 'personal configuration'),
    ('_internal/relay/.https-relay.env', b'PRIVATE_FIXTURE', 'personal configuration'),
    ('noah-api-device-local.json', b'PRIVATE_FIXTURE', 'personal configuration'),
    ('_internal/av/__init__.pyc', b'fixture', 'excluded media library'),
    ('_internal/av.libs/a.dll', b'fixture', 'excluded media library'),
    ('_internal/avcodec-61.dll', b'fixture', 'excluded media library'),
    ('_internal/aux.txt', b'fixture', 'not supported by Windows'),
    ('_internal/config.default.json', b'{"user_name":"PRIVATE_FIXTURE"}', 'factory config differs'),
    ('_internal/certifi/cacert.pem', b'-----BEGIN PRIVATE KEY-----\nPRIVATE_FIXTURE', 'not public certificate'),
    ('LICENSE', b'tampered', 'conflicts with release license'),
    ('_internal/VERSION.txt', b'9.9', 'VERSION.txt does not match'),
])
def test_bad_candidate_does_not_replace_previous_archive(candidate, filename, payload, error):
    root, bundle, output = candidate
    path = bundle / filename
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(payload)
    output.write_bytes(b'prior artifact')
    with pytest.raises(ValueError, match=error) as exc:
        pack(bundle, output, root)
    assert 'PRIVATE_FIXTURE' not in str(exc.value)
    assert output.read_bytes() == b'prior artifact'


def test_verifier_rejects_duplicate_case_insensitive_entries(candidate):
    root, _, output = candidate
    with zipfile.ZipFile(output, 'w') as zf:
        zf.writestr('Noah/Noah.exe', b'fixture')
        zf.writestr('Noah/NOAH.EXE', b'duplicate')
    with pytest.raises(ValueError, match='duplicate'):
        verify(output, root)


def test_cli_keeps_rejected_member_only_in_opt_in_diagnostics(candidate, monkeypatch, capsys):
    import sys
    from scripts.pack_windows_release import main

    _, bundle, output = candidate
    private_name = 'PRIVATE_FIXTURE.env'
    (bundle / private_name).write_text('PRIVATE_VALUE', encoding='utf-8')
    report = output.with_suffix('.json')
    monkeypatch.setattr(sys, 'argv', ['pack_windows_release.py', str(output), '--bundle', str(bundle),
                                     '--diagnostics', str(report)])
    with pytest.raises(SystemExit) as exc:
        main()
    assert exc.value.code == 1
    err = capsys.readouterr().err
    assert 'possible personal configuration' in err
    assert private_name not in err and 'PRIVATE_VALUE' not in err
    assert json.loads(report.read_text(encoding='utf-8'))['member'] == 'Noah/' + private_name
    assert 'PRIVATE_VALUE' not in report.read_text(encoding='utf-8')
    assert not output.exists()

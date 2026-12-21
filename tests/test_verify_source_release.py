import json
import zipfile

import pytest

from noah.config import DEFAULTS
from scripts.prepare_release import sanitize_commercial_config
from scripts.verify_source_release import REQUIRED, verify


def _candidate(tmp_path, changes=(), extra=()):
    expected = {'VERSION.txt': b'1.0\n'}
    for name in REQUIRED:
        expected.setdefault(name, name.encode())
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(expected[name])
    files = dict(expected, **{'config.json': json.dumps(sanitize_commercial_config(DEFAULTS)).encode()})
    files.update(changes)
    files.update(extra)
    archive = tmp_path / 'candidate.zip'
    with zipfile.ZipFile(archive, 'w') as zf:
        for name, data in files.items():
            if data is not None:
                zf.writestr('Noah-v1.0/' + name, data)
    return archive


def test_verifies_actual_archive_with_neutral_config_and_notices(tmp_path):
    result = verify(_candidate(tmp_path), tmp_path)
    assert result['version'] == '1.0' and result['files'] == len(REQUIRED) + 1
    assert len(result['sha256']) == 64


@pytest.mark.parametrize('changes,extra,error', [
    ({'LICENSE': None}, {}, 'release document'),
    ({'LICENSE': b'XXXXXXX'}, {}, 'release document'),
    ({'config.json': b'{"user_name":"PRIVATE_FIXTURE"}'}, {}, 'factory distribution config'),
    ({'config.json': b'{"user_name":"PRIVATE_FIXTURE","user_name":""}'}, {}, 'duplicate keys'),
    ({}, {'extra/config.json': b'{}'}, 'exactly one root config'),
    ({}, {'data/journal.log': b'PRIVATE_FIXTURE'}, 'private/runtime file'),
    ({}, {'docs/REPOSITORY_SECURITY.md': b'PRIVATE_FIXTURE'}, 'internal repository audit'),
])
def test_rejects_invalid_source_artifact_without_disclosing_payload(tmp_path, changes, extra, error):
    with pytest.raises(ValueError, match=error) as exc:
        verify(_candidate(tmp_path, changes, extra), tmp_path)
    assert 'PRIVATE_FIXTURE' not in str(exc.value)

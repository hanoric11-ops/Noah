"""Verify the contents of an already built Noah source ZIP without extracting it."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import sys
import zipfile

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from noah.config import DEFAULTS
from scripts.prepare_release import sanitize_commercial_config
from scripts.release_inventory import inventory

REQUIRED = ('VERSION.txt', 'README.md', 'README.en.md', 'LICENSE',
            'THIRD_PARTY_NOTICES.md', 'LICENSES/CC0-1.0.txt', 'LICENSES/LGPL-3.0.txt',
            'LICENSES/VRM-Public-License-1.0-Notice.txt', 'noah/ui/web3d/vendor/LICENSES.txt')


def _unique_json_object(pairs: list[tuple[str, object]]) -> dict:
    result: dict = {}
    for name, value in pairs:
        if name in result:
            raise ValueError('archive config.json contains duplicate keys')
        result[name] = value
    return result


def verify(archive: Path, root: Path = ROOT) -> dict:
    data = inventory(archive)
    entries = data.get('entries', [])
    version = (root / 'VERSION.txt').read_text(encoding='utf-8').strip()
    prefix = f'Noah-v{version}/'
    paths = {entry['path']: entry for entry in entries}
    if any(not path.startswith(prefix) for path in paths):
        raise ValueError('unexpected archive directory or version')
    for entry in entries:
        if entry.get('review') == 'possible_private_or_runtime_file':
            raise ValueError('archive has a possible private/runtime file; review its inventory locally')
    if prefix + 'docs/REPOSITORY_SECURITY.md' in paths:
        raise ValueError('internal repository audit must not be in the source archive')
    configs = [name for name in paths if name.rsplit('/', 1)[-1].casefold() == 'config.json']
    config_name = prefix + 'config.json'
    if configs != [config_name]:
        raise ValueError('archive must contain exactly one root config.json')

    with zipfile.ZipFile(archive) as zf:
        for relative in REQUIRED:
            name = prefix + relative
            expected = (root / relative).read_bytes()
            if name not in paths or paths[name]['size'] != len(expected):
                raise ValueError(f'missing or mismatched release document: {relative}')
            if hashlib.sha256(zf.read(name)).digest() != hashlib.sha256(expected).digest():
                raise ValueError(f'missing or mismatched release document: {relative}')
        if paths[config_name]['size'] > 1024 * 1024:
            raise ValueError('archive config.json is too large')
        actual = json.loads(zf.read(config_name), object_pairs_hook=_unique_json_object)
        # Compare canonical JSON, including booleans vs numbers, without logging values.
        canonical_options = {"sort_keys": True, "ensure_ascii": True, "allow_nan": False}
        expected_config = sanitize_commercial_config(DEFAULTS)
        if json.dumps(actual, **canonical_options) != json.dumps(expected_config, **canonical_options):
            raise ValueError('archive config.json is not the factory distribution config')
    return {'version': version, 'files': len(paths), 'sha256': data['sha256']}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('archive', type=Path)
    args = parser.parse_args()
    try:
        result = verify(args.archive)
    except (UnicodeError, zipfile.BadZipFile, OSError, json.JSONDecodeError, RuntimeError):
        parser.exit(1, 'Source archive could not be read or decoded.\n')
    except ValueError as exc:
        parser.exit(1, f'Source archive rejected: {exc}\n')
    print(json.dumps(result, ensure_ascii=True))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())

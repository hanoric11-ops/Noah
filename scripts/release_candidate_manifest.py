"""Bind a candidate artifact set to the checked-out revision and version.

The resulting manifest is an integrity cross-check within the build workflow,
not a signature or proof of provenance outside that workflow.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.release_inventory import _file_digest
from scripts.verify_source_release import _unique_json_object

MAX_MANIFEST = 64 * 1024


def _identity(root: Path, platform: str) -> tuple[str, str]:
    revision = subprocess.run(['git', 'rev-parse', 'HEAD'], cwd=root, check=True, text=True,
                              timeout=10, capture_output=True).stdout.strip()
    version_file = 'android/VERSION.txt' if platform == 'android' else 'VERSION.txt'
    version = (root / version_file).read_text(encoding='utf-8').strip()
    if not re.fullmatch(r'[a-f0-9]{40}', revision) or not re.fullmatch(r'\d+\.\d+(?:\.\d+)?', version):
        raise ValueError('invalid checkout revision or release version')
    return revision, version


def _expected_names(platform: str, version: str) -> set[str]:
    if platform == 'windows':
        return {f'Noah-Setup-v{version}.exe', f'Noah-v{version}-portable.zip', 'Noah-win64.zip',
                'Noah_Setup.iss', 'release-inventory.json'}
    if platform == 'android':
        return {'NoahMobile.apk'}
    raise ValueError('unsupported candidate platform')


def _manifest(platform: str, files: list[Path], root: Path) -> dict:
    revision, version = _identity(root, platform)
    names = {file.name for file in files}
    if len(names) != len(files) or names != _expected_names(platform, version):
        raise ValueError('candidate filenames do not match the platform and version')
    artifacts = {}
    for file in files:
        if file.is_symlink() or not file.is_file() or not file.stat().st_size:
            raise ValueError('candidate contains a missing, empty or linked file')
        artifacts[file.name] = {'sha256': _file_digest(file), 'size': file.stat().st_size}
    return {'schema': 1, 'revision': revision, 'version': version, 'platform': platform, 'artifacts': artifacts}


def create(platform: str, manifest: Path, files: list[Path], root: Path = ROOT) -> dict:
    if manifest.is_symlink() or manifest.resolve() in {file.resolve() for file in files}:
        raise ValueError('manifest must not overwrite a candidate input')
    data = _manifest(platform, files, root)
    manifest.parent.mkdir(parents=True, exist_ok=True)
    manifest.write_text(json.dumps(data, indent=2, sort_keys=True) + '\n', encoding='utf-8')
    return data


def verify(platform: str, manifest: Path, files: list[Path], root: Path = ROOT) -> dict:
    if manifest.is_symlink() or not manifest.is_file() or manifest.stat().st_size > MAX_MANIFEST:
        raise ValueError('candidate manifest is missing, linked or too large')
    original = json.loads(manifest.read_text(encoding='utf-8'), object_pairs_hook=_unique_json_object)
    actual = _manifest(platform, files, root)
    if json.dumps(original, sort_keys=True) != json.dumps(actual, sort_keys=True):
        raise ValueError('candidate manifest does not match checkout or artifact content')
    return actual


def format_summary(data: dict) -> str:
    """Render only validated candidate metadata, never build logs or local paths."""
    rows = [f"## {data['platform'].title()} candidate {data['version']}", '',
            f"Checkout: `{data['revision']}`", '',
            '| File | Bytes | SHA-256 |', '| --- | ---: | --- |']
    for name, info in sorted(data['artifacts'].items()):
        rows.append(f"| `{name}` | {info['size']} | `{info['sha256']}` |")
    return '\n'.join(rows) + '\n\n'


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode', choices=('create', 'verify'))
    parser.add_argument('platform', choices=('windows', 'android'))
    parser.add_argument('manifest', type=Path)
    parser.add_argument('files', nargs='+', type=Path)
    parser.add_argument('--summary', type=Path, help='append verified metadata to a CI step summary')
    args = parser.parse_args()
    if args.summary and args.mode != 'verify':
        parser.error('--summary requires verify mode')
    try:
        handler = create if args.mode == 'create' else verify
        data = handler(args.platform, args.manifest, args.files)
        if args.summary:
            if args.summary.resolve() in {p.resolve() for p in [args.manifest, *args.files]}:
                raise ValueError('summary must not modify a candidate input')
            with args.summary.open('a', encoding='utf-8') as output:
                output.write(format_summary(data))
    except (OSError, UnicodeError, json.JSONDecodeError, subprocess.SubprocessError):
        parser.exit(1, 'Could not read candidate, manifest or Git revision.\n')
    except ValueError as exc:
        parser.exit(1, f'Candidate rejected: {exc}\n')
    print(f'{args.platform} candidate manifest: {args.mode} OK')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())

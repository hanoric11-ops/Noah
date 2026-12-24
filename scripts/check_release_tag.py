"""Check draft tag syntax, checkout version and GitHub collisions without writing."""
from __future__ import annotations

import argparse
from pathlib import Path
import re
import subprocess


ROOT = Path(__file__).resolve().parents[1]
VERSION_PATTERN = r'[0-9]+\.[0-9]+(?:\.[0-9]+)?'


def validate(platform: str, tag: str, root: Path = ROOT) -> None:
    if platform not in ('windows', 'android'):
        raise ValueError('Unsupported release platform.')
    prefix, source = ('android-v', 'android/VERSION.txt') if platform == 'android' else ('v', 'VERSION.txt')
    if len(tag) > 128 or not re.fullmatch(prefix + VERSION_PATTERN + r'(?:-[A-Za-z0-9][A-Za-z0-9.-]*)?', tag):
        raise ValueError('Invalid release tag syntax for this platform.')
    version = (root / source).read_text(encoding='utf-8').strip()
    if tag[len(prefix):].split('-', 1)[0] != version:
        raise ValueError('Release tag does not match the checkout version.')
    # Git disallows sequences that are valid under the character allowlist (e.g. '..').
    result = subprocess.run(['git', 'check-ref-format', f'refs/tags/{tag}'], cwd=root,
                            capture_output=True, timeout=10, check=False)
    if result.returncode:
        raise ValueError('Invalid Git tag name.')


def _read_api(endpoint: str, query: str, *, paginate: bool = False) -> set[str]:
    command = ['gh', 'api', '--method', 'GET', endpoint, '--jq', query]
    if paginate:
        command.append('--paginate')
    result = subprocess.run(command, check=True, capture_output=True, text=True, encoding='utf-8', timeout=45)
    return set(result.stdout.splitlines())


def check(platform: str, tag: str, root: Path = ROOT, *, repository: str) -> None:
    validate(platform, tag, root)
    if not re.fullmatch(r'[A-Za-z0-9-]+/[A-Za-z0-9_.-]+', repository) or repository.split('/')[-1] in {'.', '..'}:
        raise ValueError('Invalid GitHub repository name.')
    base = f'repos/{repository}'
    refs = _read_api(f'{base}/git/matching-refs/tags/{tag}', '.[].ref')
    if f'refs/tags/{tag}' in refs:
        raise ValueError('Release tag already exists in Git.')
    releases = _read_api(f'{base}/releases?per_page=100', '.[].tag_name', paginate=True)
    if tag in releases:
        raise ValueError('A draft or release visible to this account already uses this tag.')


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('platform', choices=('windows', 'android'))
    parser.add_argument('tag')
    parser.add_argument('--repo', required=True)
    args = parser.parse_args()
    try:
        check(args.platform, args.tag, repository=args.repo)
    except ValueError as exc:
        parser.exit(1, f'{exc}\n')
    except (OSError, subprocess.SubprocessError):
        parser.exit(1, 'Could not check checkout or GitHub tag availability; no release was prepared.\n')
    print('Release tag checks passed for refs and releases visible to this account.')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())

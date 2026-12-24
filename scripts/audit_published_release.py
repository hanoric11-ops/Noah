"""Read-only integrity audit for a published, installable Noah prerelease."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess
import tempfile


MAX_CHECKSUMS = 8192


def release_names(tag: str) -> set[str]:
    match = re.fullmatch(r'v([0-9]+\.[0-9]+(?:\.[0-9]+)?)-rc\.[1-9][0-9]*', tag)
    if not match or len(tag) > 128:
        raise ValueError('Expected a prerelease tag of the form vVERSION-rc.N.')
    version = match[1]
    return {
        f'Noah-Setup-v{version}.exe', f'Noah-v{version}-portable.zip', 'Noah-win64.zip',
        'Noah_Setup.iss', 'release-inventory.json', 'windows-candidate.json',
        'NoahMobile.apk', 'android-candidate.json',
    }


def parse_checksums(raw: bytes, required: set[str]) -> dict[str, str]:
    if len(raw) > MAX_CHECKSUMS:
        raise ValueError('Checksum manifest exceeds size limit.')
    checksums = {}
    for line in raw.decode('ascii').splitlines():
        match = re.fullmatch(r'([a-f0-9]{64})  ([A-Za-z0-9_.-]+)', line)
        if not match or match[2] not in required or match[2] in checksums:
            raise ValueError('Unexpected or duplicate checksum entry.')
        checksums[match[2]] = match[1]
    if checksums.keys() != required:
        raise ValueError('Checksum manifest does not cover every release asset.')
    return checksums


def verify(tag: str, release: dict, resolved_commit: str, raw: bytes, *, expected_commit: str | None = None) -> int:
    required = release_names(tag)
    checksums = parse_checksums(raw, required)
    checksums['SHA256SUMS.txt'] = hashlib.sha256(raw).hexdigest()
    if (release.get('tag_name') != tag or release.get('draft') is not False
            or release.get('prerelease') is not True):
        raise ValueError('Release is not the requested published prerelease.')
    if (not re.fullmatch(r'[a-f0-9]{40}', resolved_commit)
            or resolved_commit != release.get('target_commitish')
            or (expected_commit is not None and resolved_commit != expected_commit)):
        raise ValueError('Published tag does not resolve to the expected release commit.')
    seen = set()
    for asset in release['assets']:
        name = asset['name']
        if name in seen or name not in checksums:
            raise ValueError('Unexpected or duplicate published asset.')
        seen.add(name)
        if asset.get('state') != 'uploaded' or type(asset.get('size')) is not int or asset['size'] <= 0:
            raise ValueError('Published asset is missing data or not uploaded.')
        if asset.get('digest') != 'sha256:' + checksums[name]:
            raise ValueError('Published asset digest does not match SHA256SUMS.txt.')
    if seen != checksums.keys():
        raise ValueError('Published prerelease is missing a required asset.')
    return len(seen)


def _api(path: str) -> dict:
    result = subprocess.run(['gh', 'api', '--method', 'GET', path], check=True,
                            capture_output=True, timeout=30)
    return json.loads(result.stdout)


def audit(repo: str, tag: str, *, sums: Path | None = None, expected_commit: str | None = None) -> int:
    release_names(tag)
    if not re.fullmatch(r'[A-Za-z0-9-]+/[A-Za-z0-9_.-]+', repo) or repo.split('/')[-1] in {'.', '..'}:
        raise ValueError('Invalid repository name.')
    release = _api(f'repos/{repo}/releases/tags/{tag}')
    sha = _api(f'repos/{repo}/commits/{tag}')['sha']
    if sums is None:
        asset = [entry for entry in release['assets'] if entry['name'] == 'SHA256SUMS.txt']
        if len(asset) != 1 or not 0 < asset[0]['size'] <= MAX_CHECKSUMS:
            raise ValueError('Missing or oversized checksum asset.')
        with tempfile.TemporaryDirectory(prefix='noah-audit-') as temp:
            subprocess.run(['gh', 'release', 'download', tag, '--repo', repo, '--pattern', 'SHA256SUMS.txt',
                            '--dir', temp], check=True, capture_output=True, timeout=60)
            with (Path(temp) / 'SHA256SUMS.txt').open('rb') as stream:
                raw = stream.read(MAX_CHECKSUMS + 1)
    else:
        with sums.open('rb') as stream:
            raw = stream.read(MAX_CHECKSUMS + 1)
    return verify(tag, release, sha, raw, expected_commit=expected_commit)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('tag')
    parser.add_argument('--repo', required=True)
    parser.add_argument('--sums', type=Path, help='use the checksums from local release staging')
    parser.add_argument('--expected-commit')
    args = parser.parse_args()
    try:
        count = audit(args.repo, args.tag, sums=args.sums, expected_commit=args.expected_commit)
    except (OSError, subprocess.SubprocessError, KeyError, TypeError, UnicodeError, json.JSONDecodeError):
        parser.exit(1, 'Could not read published release metadata or checksums.\n')
    except ValueError as error:
        parser.exit(1, f'{error}\n')
    print(f'Published prerelease audited: tag, checkout and {count} hosted asset digests verified.')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())

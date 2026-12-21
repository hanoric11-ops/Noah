"""Generate a release review inventory, without opening or extracting executables.

Usage: python scripts/release_inventory.py --output build/release-inventory.json PATH ...
PATH can be a build directory, artifact, ZIP or APK. Build-environment package
metadata is optional and is not asserted to be the set of shipped packages.
"""
from __future__ import annotations

import argparse
import hashlib
from importlib import metadata
import json
from pathlib import Path, PurePosixPath
import re
import stat
import subprocess
import zipfile


_NOTICE = re.compile(r"^(license[sd]?|copying|copyright|notice[s]?|third[ _-]party.*)(?:[._-].*)?$", re.I)
_RUNTIME_NAMES = {'id_rsa', 'id_ed25519', 'noah.lock', 'noah.token', 'journal.log',
                  'downloads.json', 'hwprobe.json', 'secrets.json', 'managed_api.json'}
_DISTRIBUTABLE_SUFFIXES = {'.exe', '.dll', '.pyd', '.so', '.dylib', '.apk', '.node',
                           '.glb', '.vrm', '.gguf', '.safetensors', '.woff', '.woff2', '.ttf', '.otf'}


def _digest(stream) -> str:
    digest = hashlib.sha256()
    for chunk in iter(lambda: stream.read(1024 * 1024), b''):
        digest.update(chunk)
    return digest.hexdigest()


def _file_digest(path: Path) -> str:
    with path.open('rb') as stream:
        return _digest(stream)


def _entry(name: str, size: int) -> dict:
    p = PurePosixPath(name)
    basename = p.name.lower()
    row = {'path': name, 'size': size}
    if _NOTICE.fullmatch(basename) or any(part.lower() == 'licenses' for part in p.parts[:-1]):
        row['kind'] = 'notice'
    elif p.suffix.lower() in _DISTRIBUTABLE_SUFFIXES:
        row['kind'] = 'binary_or_resource'
    if (basename in _RUNTIME_NAMES or basename.endswith('.env')
            or basename.startswith(('noah-api-device', 'noah-api-nodes.json', 'managed_api.json.'))
            or (basename.startswith('.env.') and basename not in {'.env.example', '.env.sample'})
            or basename.endswith(('.pem', '.pfx', '.p12', '.key', '.log', '.sqlite', '.sqlite3', '.db'))):
        row['review'] = 'possible_private_or_runtime_file'
    elif basename == 'config.json':
        row['review'] = 'verify_factory_defaults'
    return row


def _zip_entries(path: Path) -> list[dict]:
    result = []
    seen: set[str] = set()
    files: set[str] = set()
    directories: dict[str, str] = {}
    with zipfile.ZipFile(path) as archive:
        for member in archive.infolist():
            name = member.filename
            normalized = name.rstrip('/').casefold()
            p = PurePosixPath(name)
            if (not normalized or not p.parts or p.is_absolute() or '\\' in name
                    or any(x in {'', '.', '..'} for x in name.rstrip('/').split('/'))
                    or name != member.orig_filename or member.flag_bits & 0x1
                    or ':' in name or not name.isprintable() or normalized in seen
                    or stat.S_ISLNK(member.external_attr >> 16)):
                raise ValueError('unsafe, linked, encrypted or duplicate archive member')
            seen.add(normalized)
            segments = name.rstrip('/').split('/')
            parents = len(segments) if member.is_dir() else len(segments) - 1
            for end in range(1, parents + 1):
                dirname = '/'.join(segments[:end])
                key = dirname.casefold()
                if key in files or directories.setdefault(key, dirname) != dirname:
                    raise ValueError('archive member conflicts with another file or directory')
            if not member.is_dir():
                if normalized in directories:
                    raise ValueError('archive member conflicts with another file or directory')
                files.add(normalized)
                result.append(_entry(name, member.file_size))
    return sorted(result, key=lambda item: item['path'])


def inventory(path: Path) -> dict:
    if path.is_symlink():
        raise ValueError('linked artifact root')
    result: dict = {'name': path.name}
    if path.is_dir():
        entries = []
        for member in sorted(path.rglob('*')):
            if member.is_symlink():
                raise ValueError('linked artifact member')
            if not member.is_file():
                continue
            row = _entry(member.relative_to(path).as_posix(), member.stat().st_size)
            row['sha256'] = _file_digest(member)
            entries.append(row)
        return {**result, 'kind': 'directory', 'entries': entries}
    result.update(kind='file', sha256=_file_digest(path), size=path.stat().st_size)
    if path.suffix.lower() in {'.zip', '.apk'}:
        result.update(kind='archive', entries=_zip_entries(path))
    if path.suffix.lower() in {'.exe', '.msi'}:
        result['limitations'] = ['Opaque executable/installer; inspect the installed tree separately.']
    return result


def build_environment() -> list[dict]:
    result = []
    for dist in metadata.distributions():
        name = dist.metadata.get('Name')
        if not name:
            continue
        result.append({'name': name, 'version': dist.version,
                       'license_expression': dist.metadata.get('License-Expression') or None,
                       'license_files': sorted(dist.metadata.get_all('License-File') or [])})
    return sorted(result, key=lambda item: (item['name'].casefold(), item['version']))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', required=True, type=Path)
    parser.add_argument('--build-environment', action='store_true')
    parser.add_argument('artifacts', nargs='+', type=Path)
    args = parser.parse_args()
    try:
        if any(args.output.resolve() == item.resolve() or
               (item.is_dir() and args.output.resolve().is_relative_to(item.resolve()))
               for item in args.artifacts):
            raise ValueError('report must be outside audited targets')
        revision = subprocess.run(['git', 'rev-parse', 'HEAD'], check=True, capture_output=True,
                                  text=True, timeout=10).stdout.strip()
        report = {'schema': 1, 'checkout': revision, 'artifacts': [inventory(p) for p in args.artifacts],
                  'limitations': ['Not a license conclusion or complete SBOM.',
                                  'Name-based privacy markers are only an aid to manual review.',
                                  'The checkout SHA alone does not prove artifact provenance.']}
        if args.build_environment:
            report['build_environment_not_bundled_inventory'] = build_environment()
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(report, ensure_ascii=True, indent=2) + '\n', encoding='utf-8')
    except (OSError, ValueError, subprocess.SubprocessError, zipfile.BadZipFile):
        # Do not print potentially sensitive names or payloads from an archive.
        parser.exit(1, 'release inventory failed: unsafe ZIP, unreadable input, or unavailable Git checkout\n')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())

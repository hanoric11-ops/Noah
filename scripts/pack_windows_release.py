"""Create or verify the Windows --onedir ZIP without running its executables."""
from __future__ import annotations

import argparse
import json
from pathlib import Path, PurePosixPath
import re
import struct
import sys
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from noah.config import DEFAULTS
from scripts.prepare_release import sanitize_commercial_config
from scripts.release_inventory import _file_digest, _zip_entries
from scripts.verify_source_release import _unique_json_object

PREFIX = 'Noah/'
CONFIG = {'config.default.json', '_internal/config.default.json'}
CERT_BUNDLES = {'certifi/cacert.pem', '_internal/certifi/cacert.pem'}
CODEC_MARKERS = ('libx264', 'libx265', 'postproc', 'avcodec', 'av.libs', 'av-libs')
LIMIT = 2 * 1024 * 1024


class _RejectedMember(ValueError):
    def __init__(self, reason: str, member: str):
        super().__init__(reason)
        self.member = member


# Fixed strings only: GitHub's public annotation must not expose filenames or
# private input. The opted-in failure artifact can retain member details.
_PUBLIC_REJECTIONS = frozenset({
    'archive has an unexpected root folder',
    'archive contains a name not supported by Windows',
    'archive contains an excluded media library',
    'archive contains a possible personal configuration or runtime file',
    'archive is missing Noah.exe',
    'archive must contain exactly one expected factory config',
    'metadata or license file exceeds size limit',
    'Noah.exe is not a Windows PE executable',
    'invalid Windows PE header offset',
    'invalid Windows PE signature',
    'Noah.exe must be a Windows x64 executable, not a DLL',
    'archive VERSION.txt does not match checkout',
    'archive factory config differs from distribution defaults',
    'certificate bundle is not public certificate data',
    'unsafe, linked, encrypted or duplicate archive member',
    'archive member conflicts with another file or directory',
    'linked file or directory in bundle',
})


def _linked(path: Path) -> bool:
    return path.is_symlink() or getattr(path, "is_junction", lambda: False)()


def _docs(root: Path) -> dict[str, Path]:
    if _linked(root / "LICENSES"):
        raise ValueError("linked release license directory")
    names = ('LICENSE', 'THIRD_PARTY_NOTICES.md', 'LICENSES/CC0-1.0.txt',
             'LICENSES/LGPL-3.0.txt', 'LICENSES/VRM-Public-License-1.0-Notice.txt')
    for name in names:
        file = root / name
        if _linked(file) or not file.is_file():
            raise ValueError(f'missing or linked license document: {name}')
    docs = {name: root / name for name in names}
    for file in (root / 'LICENSES').rglob('*'):
        if _linked(file):
            raise ValueError('linked license document')
        if file.is_file():
            docs[file.relative_to(root).as_posix()] = file
    return docs


def is_excluded_media_member(relative: str) -> bool:
    canonical = relative.casefold()
    parts = PurePosixPath(canonical).parts
    return (any(marker in canonical for marker in CODEC_MARKERS)
            or any(part == 'av' or (part.startswith('av-') and part.endswith('.dist-info')) for part in parts))


def _entry_rules(entries: list[dict]) -> dict[str, dict]:
    files: dict[str, dict] = {}
    for entry in entries:
        name = entry['path']
        if not name.startswith(PREFIX):
            raise ValueError('archive has an unexpected root folder')
        relative = name[len(PREFIX):]
        canonical = relative.casefold()
        parts = PurePosixPath(canonical).parts
        if any(re.search(r'[<>"|?*]', part) or part.endswith(('.', ' ')) or
               re.fullmatch(r'(con|prn|aux|nul|com[1-9¹²³]|lpt[1-9¹²³])(?:\..*)?', part)
               for part in parts):
            raise _RejectedMember('archive contains a name not supported by Windows', name)
        if is_excluded_media_member(relative):
            raise _RejectedMember('archive contains an excluded media library', name)
        if (canonical.endswith('/config.json') or canonical == 'config.json'
                or parts[0] in {'data', 'logs', 'profiles', 'runtime'}
                or parts[-1] == 'installer_prefs.json'
                or (entry.get('review') == 'possible_private_or_runtime_file' and relative not in CERT_BUNDLES)):
            raise _RejectedMember('archive contains a possible personal configuration or runtime file', name)
        files[relative] = entry
    if not files.get('Noah.exe', {}).get('size'):
        raise ValueError('archive is missing Noah.exe')
    defaults = [name for name in files if PurePosixPath(name).name.casefold() == 'config.default.json']
    if len(defaults) != 1 or defaults[0] not in CONFIG:
        raise ValueError('archive must contain exactly one expected factory config')
    return files


def _read_small(zf: zipfile.ZipFile, entry: dict) -> bytes:
    if entry['size'] > LIMIT:
        raise ValueError('metadata or license file exceeds size limit')
    return zf.read(entry['path'])


def _verify_x64_pe(zf: zipfile.ZipFile, entry: dict) -> None:
    # Read only headers, with an offset cap. This identifies the format, not trust.
    with zf.open(entry['path']) as exe:
        dos = exe.read(64)
        if len(dos) != 64 or dos[:2] != b'MZ':
            raise ValueError('Noah.exe is not a Windows PE executable')
        offset = struct.unpack_from('<I', dos, 60)[0]
        if not 64 <= offset <= min(65536, entry['size'] - 26):
            raise ValueError('invalid Windows PE header offset')
        exe.seek(offset)
        header = exe.read(26)
        if len(header) != 26 or header[:4] != b'PE\0\0':
            raise ValueError('invalid Windows PE signature')
        machine, sections = struct.unpack_from('<HH', header, 4)
        optional_size, flags, magic = struct.unpack_from('<HHH', header, 20)
        if (machine != 0x8664 or not sections or optional_size < 2 or magic != 0x20b
                or offset + 24 + optional_size + 40 * sections > entry['size']
                or not flags & 0x0002 or flags & 0x2000):
            raise ValueError('Noah.exe must be a Windows x64 executable, not a DLL')


def verify(archive: Path, root: Path = ROOT) -> dict:
    docs = _docs(root)
    files = _entry_rules(_zip_entries(archive))
    with zipfile.ZipFile(archive) as zf:
        _verify_x64_pe(zf, files["Noah.exe"])
        for name, expected in docs.items():
            if name not in files or _read_small(zf, files[name]) != expected.read_bytes():
                raise ValueError(f'missing or mismatched license document: {name}')
        version_files = [name for name in ('VERSION.txt', '_internal/VERSION.txt') if name in files]
        if not version_files or any(_read_small(zf, files[name]) != (root / 'VERSION.txt').read_bytes()
                                    for name in version_files):
            raise ValueError('archive VERSION.txt does not match checkout')
        config_name = next(name for name in CONFIG if name in files)
        config = json.loads(_read_small(zf, files[config_name]), object_pairs_hook=_unique_json_object)
        if json.dumps(config, sort_keys=True, allow_nan=False) != json.dumps(
                sanitize_commercial_config(DEFAULTS), sort_keys=True, allow_nan=False):
            raise ValueError('archive factory config differs from distribution defaults')
        for name in CERT_BUNDLES & files.keys():
            pem = _read_small(zf, files[name])
            blocks = re.findall(rb'-----BEGIN ([A-Z0-9 ]+)-----', pem)
            if not blocks or set(blocks) != {b'CERTIFICATE'} or b'PRIVATE KEY' in pem:
                raise ValueError('certificate bundle is not public certificate data')
    return {'files': len(files), 'sha256': _file_digest(archive)}


def pack(bundle: Path, output: Path, root: Path = ROOT) -> dict:
    if _linked(bundle) or not bundle.is_dir() or output.suffix.lower() != '.zip':
        raise ValueError('expected a real bundle directory and .zip output')
    if output.resolve().is_relative_to(bundle.resolve()):
        raise ValueError('output must be outside the bundle directory')
    files: dict[str, Path] = {}
    for file in sorted(bundle.rglob('*')):
        if _linked(file):
            raise ValueError('linked file or directory in bundle')
        if file.is_file():
            files[file.relative_to(bundle).as_posix()] = file
    for name, doc in _docs(root).items():
        if name in files and files[name].read_bytes() != doc.read_bytes():
            raise ValueError(f'bundle conflicts with release license document: {name}')
        files[name] = doc
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as temporary:
        staging = Path(temporary) / output.name
        with zipfile.ZipFile(staging, 'w', compression=zipfile.ZIP_DEFLATED) as archive:
            for name, file in sorted(files.items()):
                archive.write(file, PREFIX + name)
        result = verify(staging, root)
        staging.replace(output)
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('archive', type=Path)
    parser.add_argument('--bundle', type=Path, help='pack this directory before verification')
    parser.add_argument('--diagnostics', type=Path, help='write detailed failure information to this local file')
    args = parser.parse_args()
    try:
        result = pack(args.bundle, args.archive) if args.bundle else verify(args.archive)
    except (OSError, zipfile.BadZipFile, UnicodeError, json.JSONDecodeError, RuntimeError):
        parser.exit(1, 'Windows archive could not be read or decoded.\n')
    except ValueError as exc:
        if args.diagnostics is not None:
            detail = {'reason': str(exc)}
            if isinstance(exc, _RejectedMember):
                detail['member'] = exc.member
            args.diagnostics.write_text(json.dumps(detail, ensure_ascii=True) + '\n', encoding='utf-8')
        reason = str(exc)
        if reason not in _PUBLIC_REJECTIONS:
            reason = 'bundle metadata or file validation failed'
        parser.exit(1, f'Windows archive rejected: {reason}\n')
    print(json.dumps(result))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())

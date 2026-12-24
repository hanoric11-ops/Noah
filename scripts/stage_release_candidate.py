"""Assemble a verified Windows or Windows+Android draft payload without publishing."""
from __future__ import annotations

import argparse
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import release_candidate_manifest as manifest
from scripts.release_inventory import _file_digest
from scripts.verify_windows_candidate_bundle import WINDOWS_MANIFEST, artifact_locations, verify as verify_windows_bundle


def stage(windows: Path, output: Path, *, android: Path | None = None, root: Path = ROOT) -> list[str]:
    if output.exists() or output.is_symlink():
        raise ValueError('staging destination already exists')
    if any(output.resolve().is_relative_to(bundle.resolve()) for bundle in (windows, android) if bundle is not None):
        raise ValueError('staging destination must not be inside a downloaded bundle')
    win = verify_windows_bundle(windows, root)
    win_manifest = windows / WINDOWS_MANIFEST
    inputs = {Path(name).name: windows / name for name in artifact_locations(win['version']) | {WINDOWS_MANIFEST}}
    android_manifest = None
    if android is not None:
        android_manifest = android / 'android-candidate.json'
        if android.is_symlink() or not android.is_dir() or {p.name for p in android.iterdir()} != {
            'NoahMobile.apk', 'android-candidate.json',
        }:
            raise ValueError('Android artifact has an unexpected layout')
        apk = android / 'NoahMobile.apk'
        mobile = manifest.verify('android', android_manifest, [apk], root)
        if win['revision'] != mobile['revision']:
            raise ValueError('Windows and Android revisions differ')
        inputs.update({apk.name: apk, android_manifest.name: android_manifest})

    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='noah-stage-', dir=output.parent) as tmp:
        staging = Path(tmp) / 'payload'
        staging.mkdir()
        for name, source in sorted(inputs.items()):
            shutil.copyfile(source, staging / name)
        # Recheck staged bytes against the exact manifests validated for this checkout.
        manifest.verify('windows', staging / win_manifest.name, [staging / name for name in win['artifacts']], root)
        if android_manifest is not None:
            manifest.verify('android', staging / android_manifest.name, [staging / 'NoahMobile.apk'], root)
        names = sorted(inputs)
        sums = ''.join(f'{_file_digest(staging / name)}  {name}\n' for name in names)
        (staging / 'SHA256SUMS.txt').write_bytes(sums.encode('ascii'))
        staging.rename(output)
    return [*names, 'SHA256SUMS.txt']


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--windows', required=True, type=Path)
    parser.add_argument('--android', type=Path)
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    try:
        names = stage(args.windows, args.output, android=args.android)
    except (OSError, UnicodeError, ValueError, subprocess.SubprocessError):
        parser.exit(1, 'Release staging failed: invalid candidate, checkout, or destination.\n')
    print(f'Release payload staged: {len(names)} files including SHA256SUMS.txt.')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())

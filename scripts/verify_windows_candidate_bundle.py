"""Validate the downloaded Actions artifact layout and Windows candidate manifest."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import release_candidate_manifest as manifest


WINDOWS_MANIFEST = 'build/windows-candidate.json'


def artifact_locations(version: str) -> set[str]:
    return {
        f'dist/Noah-Setup-v{version}.exe', 'dist/Noah-win64.zip',
        'build/Noah_Setup.iss', 'build/release-inventory.json',
        f'data/release/Noah-v{version}-portable.zip',
    }


def verify(bundle: Path, root: Path = ROOT) -> dict:
    _, version = manifest._identity(root, 'windows')
    locations = artifact_locations(version)
    manifest_path = WINDOWS_MANIFEST
    expected = locations | {manifest_path}
    directories = {parent.as_posix() for name in expected for parent in Path(name).parents} - {'.'}

    def linked(path: Path) -> bool:
        return path.is_symlink() or getattr(path, 'is_junction', lambda: False)()

    if linked(bundle) or not bundle.is_dir():
        raise ValueError('downloaded bundle is missing or linked')
    files = set()
    # Walk only the expected directories; fail on extra entries without inspecting their contents.
    pending = [bundle]
    while pending:
        for entry in pending.pop().iterdir():
            relative = entry.relative_to(bundle).as_posix()
            if linked(entry):
                raise ValueError('downloaded bundle contains a link')
            if relative in directories and entry.is_dir():
                pending.append(entry)
            elif relative in expected and entry.is_file():
                files.add(relative)
            else:
                raise ValueError('downloaded bundle has an unexpected entry')
    if files != expected:
        raise ValueError('downloaded bundle is missing a required file')
    return manifest.verify('windows', bundle / manifest_path, [bundle / name for name in sorted(locations)], root)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('bundle', type=Path)
    args = parser.parse_args()
    try:
        verify(args.bundle)
    except (OSError, UnicodeError, json.JSONDecodeError, ValueError, subprocess.SubprocessError):
        # Do not expose unexpected filenames, build paths, or manifest contents in CI.
        parser.exit(1, 'Downloaded Windows artifact failed layout or manifest verification.\n')
    print('Downloaded Windows artifact: exact layout and checkout manifest verified.')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())

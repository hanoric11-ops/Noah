import hashlib
import os
from pathlib import Path
import shutil
import subprocess

import pytest


ROOT = Path(__file__).resolve().parents[1]
pytestmark = pytest.mark.skipif(os.name != 'posix' or shutil.which('bash') is None, reason='Linux shell harness')


@pytest.fixture
def harness(tmp_path):
    installer = tmp_path / 'Noah-Setup-v1.0.exe'
    installer.write_bytes(b'fixture installer')
    checksum = tmp_path / 'SHA256SUMS.txt'
    digest = hashlib.sha256(installer.read_bytes()).hexdigest()
    checksum.write_text(f'{digest}  {installer.name}\n', encoding='ascii')
    tools = tmp_path / 'tools'
    tools.mkdir()
    scripts = {
        'wineserver': '#!/bin/bash\nexit 0\n',
        'wine': '''#!/bin/bash
set -eu
drive="$WINEPREFIX/drive_c"
base=$(printf '%s' "$1" | sed 's#.*[/\\]##')
printf '%s\n' "$base" >> "$WINE_FIXTURE_TRACE"
case "$base" in
  wineboot.exe) mkdir -p "$drive";;
  Noah-Setup-v1.0.exe)
    mkdir -p "$drive/NoahWineApp"
    printf 'installed' > "$drive/NoahWineApp/Noah.exe"
    printf 'uninstaller' > "$drive/NoahWineApp/unins000.exe";;
  Noah.exe)
    test "$2" = --smoke-check
    printf '%s\r\n' "$WINE_FIXTURE_REPORT" > "$drive/noah-runtime.txt";;
  unins000.exe) rm -f "$drive/NoahWineApp/Noah.exe";;
  *) exit 99;;
esac
''',
    }
    for key, script in scripts.items():
        path = tools / key
        path.write_text(script, encoding='utf-8')
        path.chmod(0o755)
    trace = tmp_path / 'trace.txt'
    env = dict(os.environ, PATH=f'{tools}{os.pathsep}{os.environ["PATH"]}', TMPDIR=str(tmp_path),
               WINE_FIXTURE_TRACE=str(trace), WINE_FIXTURE_REPORT='SMOKE OK: Noah v1.0')

    def run():
        return subprocess.run(['bash', str(ROOT / 'scripts/smoke_windows_wine.sh'), str(installer), str(checksum)],
                              env=env, capture_output=True, text=True, timeout=20)

    return installer, checksum, trace, env, run


def test_harness_runs_install_runtime_and_uninstall_in_order(harness, tmp_path):
    _, _, trace, _, run = harness
    result = run()
    assert result.returncode == 0, result.stderr
    assert trace.read_text().splitlines() == ['wineboot.exe', 'Noah-Setup-v1.0.exe', 'Noah.exe', 'unins000.exe']
    assert not list(tmp_path.glob('noah-wine.*'))


def test_harness_never_runs_mismatched_installer(harness):
    installer, _, trace, _, run = harness
    installer.write_bytes(b'mismatched')
    result = run()
    assert result.returncode != 0
    assert not trace.exists()


def test_runtime_failure_is_not_reported_as_wine_success(harness):
    _, _, trace, env, run = harness
    env['WINE_FIXTURE_REPORT'] = 'SMOKE FAIL'
    result = run()
    assert result.returncode != 0
    assert trace.read_text().splitlines() == ['wineboot.exe', 'Noah-Setup-v1.0.exe', 'Noah.exe']
    assert 'uninstall removed' not in result.stdout

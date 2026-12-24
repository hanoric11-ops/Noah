#!/usr/bin/env bash
# Run on Linux with Wine (32- and 64-bit support) and a display such as Xvfb.
set -euo pipefail

if [[ $# -ne 2 || ! -f "$1" || ! -f "$2" || -L "$1" || -L "$2" ]]; then
  echo 'Usage: smoke_windows_wine.sh Noah-Setup-vVERSION.exe SHA256SUMS.txt' >&2
  exit 2
fi
installer=$(realpath -- "$1")
name=${installer##*/}
if [[ ! "$name" =~ ^Noah-Setup-v([0-9]+\.[0-9]+(\.[0-9]+)?)\.exe$ ]]; then
  echo 'Unexpected Noah installer filename.' >&2
  exit 2
fi
version=${BASH_REMATCH[1]}
# Never run a file before it matches the single expected release checksum.
expected=$(awk -v name="$name" '$2 == name {print $1}' "$2")
if [[ ! "$expected" =~ ^[a-f0-9]{64}$ ]]; then
  echo 'Installer checksum is missing, invalid, or duplicated.' >&2
  exit 1
fi
actual=$(sha256sum -- "$installer")
if [[ "${actual%% *}" != "$expected" ]]; then
  echo 'Installer does not match the release checksum.' >&2
  exit 1
fi
command -v wine >/dev/null
command -v wineserver >/dev/null

work=$(mktemp -d "${TMPDIR:-/tmp}/noah-wine.XXXXXXXX")
export WINEPREFIX="$work/prefix" WINEARCH=win64 WINEDEBUG=-all
export WINEDLLOVERRIDES='mscoree,mshtml=' QT_QPA_PLATFORM=offscreen
export NOAH_DATA_DIR='C:\NoahWineData' NOAH_CONFIG_PATH='C:\NoahWineData\config.json'
cleanup() {
  timeout 10s wineserver -k >/dev/null 2>&1 || true
  rm -rf -- "$work"
}
trap cleanup EXIT
phase=initialization
wine_exec() {
  local rc=0 started=$SECONDS windows
  printf 'Wine phase started: %s\n' "$phase"
  timeout --kill-after=10s "$@" || rc=$?
  if (( rc != 0 )); then
    printf '::error title=Wine installer smoke::Phase %s failed (exit %s, elapsed %ss).\n' \
      "$phase" "$rc" "$((SECONDS - started))" >&2
    if [[ "${NOAH_WINE_DIAGNOSTICS:-}" == 1 ]] && command -v xwininfo >/dev/null; then
      windows=$(xwininfo -root -tree 2>/dev/null || true)
      printf '%s\n' "$windows" | head -n 30 | sed 's/^/Wine window: /' || true
    fi
    return "$rc"
  fi
  printf 'Wine phase passed: %s (%ss)\n' "$phase" "$((SECONDS - started))"
}

wine_exec 90s wine wineboot.exe -u
phase=install
wine_exec 180s wine "$installer" /VERYSILENT /SUPPRESSMSGBOXES /NORESTART /CURRENTUSER /NOICONS \
  '/DIR=C:\NoahWineApp' '/LOG=C:\noah-install.log'
app="$WINEPREFIX/drive_c/NoahWineApp"
test -s "$app/Noah.exe"
test -s "$app/unins000.exe"
echo 'Wine: installer created Noah.exe and the uninstaller.'

phase=runtime
if [[ "${NOAH_WINE_DIAGNOSTICS:-}" == 1 ]]; then
  export WINEDEBUG=fixme-all,err+all
fi
if ! wine_exec 90s wine 'C:\NoahWineApp\Noah.exe' --smoke-check --smoke-report 'C:\noah-runtime.txt'; then
  if [[ -s "$WINEPREFIX/drive_c/noah-runtime.txt" ]]; then
    echo '::notice title=Wine runtime::Noah wrote a smoke report but did not exit successfully.'
  else
    echo '::notice title=Wine runtime::Noah did not write a smoke report.'
  fi
  exit 1
fi
report="$WINEPREFIX/drive_c/noah-runtime.txt"
test -s "$report"
# Do not pass arbitrary runtime paths or diagnostics into a CI annotation.
head_line=$(head -n 1 "$report" | tr -d '\r')
if [[ "$head_line" != "SMOKE OK: Noah v$version" ]]; then
  echo 'Installed Noah.exe did not pass its expected-version runtime smoke under Wine.' >&2
  exit 1
fi
echo "Wine: $head_line (imports, resources, skill catalog and QR PNG rendering)."

phase=uninstall
wine_exec 120s wine "$app/unins000.exe" /VERYSILENT /SUPPRESSMSGBOXES /NORESTART '/LOG=C:\noah-uninstall.log'
test ! -e "$app/Noah.exe"
echo 'Wine: uninstall removed Noah.exe.'

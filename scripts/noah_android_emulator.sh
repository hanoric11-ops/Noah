#!/usr/bin/env bash
# Local, disposable Android VM. Does not download or accept SDK licenses.
set -euo pipefail
usage() { echo 'Usage: noah_android_emulator.sh probe | boot [NoahMobile.apk]'; }
mode=${1:-probe}
[[ $mode == probe || $mode == boot ]] && [[ $# -le 2 ]] || { usage >&2; exit 2; }
sdk=${ANDROID_SDK_ROOT:-${ANDROID_HOME:-$HOME/Android/Sdk}}
image='system-images;android-34;default;x86_64'
emulator="$sdk/emulator/emulator"
adb="$sdk/platform-tools/adb"
avdmanager="$sdk/cmdline-tools/latest/bin/avdmanager"
missing=0
if [[ $(uname -m) != x86_64 ]]; then echo 'The API 34 x86_64 image requires an x86_64 host.' >&2; exit 2; fi
for file in "$emulator" "$adb" "$avdmanager"; do
    if [[ ! -x $file ]]; then printf 'Missing executable: %s\n' "$file" >&2; missing=1; fi
done
if [[ ! -f $sdk/system-images/android-34/default/x86_64/system.img ]]; then
    printf 'Missing SDK package: %s\n' "$image" >&2; missing=1
fi
accel=( -accel on )
if [[ ! -r /dev/kvm || ! -w /dev/kvm ]]; then
    echo 'KVM unavailable; using software emulation (slow).'
    export ANDROID_I_WANT_MY_TCG=yes
    accel=( -accel off )
fi
if (( missing )); then
    echo 'Use an official Android SDK with cmdline-tools, emulator, platform-tools and the image above.' >&2
    exit 2
fi
[[ $mode != probe ]] || { echo 'SDK prerequisites found (boot not tested).'; exit 0; }
apk=${2:-}
[[ -z $apk || -f $apk ]] || { echo "APK not found: $apk" >&2; exit 2; }
port=${NOAH_EMULATOR_PORT:-5580}
wait_s=${NOAH_EMULATOR_BOOT_TIMEOUT:-1200}
[[ $port =~ ^[0-9]{4}$ && $wait_s =~ ^[1-9][0-9]{0,4}$ ]] || { echo 'Invalid port or boot timeout.' >&2; exit 2; }
(( port >= 5554 && port <= 5680 && port % 2 == 0 )) || { echo 'Use an even emulator port from 5554 through 5680.' >&2; exit 2; }
serial="emulator-$port"
# Fail before starting if another instance already owns this serial.
if "$adb" devices | awk -v serial="$serial" '$1 == serial {present=1} END {exit !present}'; then
    echo "$serial is already in use; choose another NOAH_EMULATOR_PORT." >&2; exit 2
fi
work=$(mktemp -d "${TMPDIR:-/tmp}/noah-avd.XXXXXXXX")
pid=
cleanup() {
    if [[ -n $pid ]]; then kill "$pid" 2>/dev/null || true; wait "$pid" 2>/dev/null || true; fi
    echo "Local emulator diagnostics: $work"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
export ANDROID_AVD_HOME="$work/avd"
mkdir -p "$ANDROID_AVD_HOME"
printf 'no\n' | "$avdmanager" create avd -n noah_local -k "$image" -p "$ANDROID_AVD_HOME/noah_local.avd" > "$work/avd.log" 2>&1
"$emulator" -avd noah_local -port "$port" -no-window -no-audio -no-boot-anim -no-snapshot -gpu swiftshader_indirect "${accel[@]}" > "$work/emulator.log" 2>&1 &
pid=$!
deadline=$((SECONDS + wait_s))
while :; do
    kill -0 "$pid" 2>/dev/null || { tail -50 "$work/emulator.log" >&2; exit 1; }
    boot=$(timeout 8 "$adb" -s "$serial" shell getprop sys.boot_completed 2>/dev/null | tr -d '\r\n' || true)
    [[ $boot != 1 ]] || break
    (( SECONDS < deadline )) || { echo 'Android boot timed out.' >&2; tail -50 "$work/emulator.log" >&2; exit 1; }
    sleep 2
done
sdk_api=$(timeout 15 "$adb" -s "$serial" shell getprop ro.build.version.sdk | tr -d '\r\n')
[[ $sdk_api == 34 ]] || { echo "Unexpected Android API: $sdk_api" >&2; exit 1; }
echo "Android API $sdk_api booted: $serial"
if [[ -n $apk ]]; then
    timeout 180 "$adb" -s "$serial" install "$apk"
    timeout 60 "$adb" -s "$serial" shell am start -W -n ru.noah.mobile/.MainActivity | tee "$work/activity.log"
    grep -q '^Status: ok' "$work/activity.log"
    timeout 30 "$adb" -s "$serial" exec-out screencap -p > "$work/noah-mobile.png"
    timeout 20 "$adb" -s "$serial" logcat -d -s AndroidRuntime > "$work/android-runtime.log"
    if grep -q 'FATAL EXCEPTION' "$work/android-runtime.log"; then
        cat "$work/android-runtime.log" >&2; exit 1
    fi
    echo 'NoahMobile installed and started; this does not test transport or WebView pairing.'
fi

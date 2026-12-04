#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")"
mkdir -p data

unset PYTHONHOME || true
unset PYTHONPATH || true

PY_BIN=""
for cand in ".venv/bin/python3" ".venv/bin/python" "venv/bin/python3" "python3"; do
    if [ -x "$cand" ] || command -v "$cand" >/dev/null 2>&1; then
        PY_BIN="$cand"
        break
    fi
done

if [ -z "$PY_BIN" ]; then
    echo "ERROR: Python not found. Run ./noah_setup_linux.sh first."
    exit 1
fi

exec "$PY_BIN" run_noah.py "$@"

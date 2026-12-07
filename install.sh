#!/usr/bin/env bash
# Install or update the dependencies of Deviation Engine (first time, and after updates).
set -e
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

if command -v python3 &>/dev/null; then
    exec python3 start.py install "$@"
elif python --version 2>&1 | grep -q "^Python 3"; then
    exec python start.py install "$@"
else
    echo "Python 3 not found. Install from https://python.org"
    exit 1
fi

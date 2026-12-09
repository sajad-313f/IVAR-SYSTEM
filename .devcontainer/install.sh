#!/usr/bin/env bash
# Create an isolated environment and install app dependencies with resilient PyPI retries.
set -euo pipefail
cd "$(dirname "$0")/.." || exit 1
VENV="$PWD/.venv"
if [ ! -x "$VENV/bin/python" ]; then
  python3 -m venv "$VENV"
fi

# A broken/incomplete Flask install can still pass "import flask" as a namespace
# package, then crash the app with: cannot import name 'Flask' from 'flask'.
# Validate the actual symbol and repair Flask itself when it is missing.
if ! "$VENV/bin/python" -c "from flask import Flask" >/dev/null 2>&1; then
  echo "Repairing Flask installation..."
  "$VENV/bin/python" -m pip install --disable-pip-version-check --no-cache-dir --force-reinstall --retries 10 --timeout 120 'Flask>=3.0,<4'
fi

if ! "$VENV/bin/python" -c "import openpyxl, PIL, gunicorn" >/dev/null 2>&1; then
  echo "Installing IVAR dependencies (automatic retries enabled)..."
  "$VENV/bin/python" -m pip install --disable-pip-version-check --retries 10 --timeout 120 -r requirements.txt
fi

"$VENV/bin/python" -c "from flask import Flask; import openpyxl, PIL, gunicorn; print('IVAR dependencies are ready.')"

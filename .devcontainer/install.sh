#!/usr/bin/env bash
# Create an isolated environment and install app dependencies with resilient PyPI retries.
set -euo pipefail
cd "$(dirname "$0")/.." || exit 1
VENV="$PWD/.venv"
if [ ! -x "$VENV/bin/python" ]; then
  python3 -m venv "$VENV"
fi
if ! "$VENV/bin/python" -c "import flask, openpyxl, PIL, gunicorn" >/dev/null 2>&1; then
  echo "Installing IVAR dependencies (automatic retries enabled)..."
  "$VENV/bin/python" -m pip install --disable-pip-version-check --retries 10 --timeout 120 -r requirements.txt
fi
"$VENV/bin/python" -c "import flask, openpyxl, PIL, gunicorn; print('IVAR dependencies are ready.')"

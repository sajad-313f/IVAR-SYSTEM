#!/usr/bin/env bash
# Starts IVAR GAMING inside a GitHub Codespace. The setup token is generated locally
# and stored in instance/SETUP_TOKEN.txt (git-ignored); it is never committed.
cd "$(dirname "$0")/.." || exit 1
mkdir -p instance
[ -s instance/SETUP_TOKEN.txt ] || python3 -c "import secrets; print(secrets.token_urlsafe(24))" > instance/SETUP_TOKEN.txt
chmod 600 instance/SETUP_TOKEN.txt
export IVAR_SETUP_TOKEN="$(cat instance/SETUP_TOKEN.txt)"
export IVAR_TRUST_PROXY=1
PORT="${IVAR_PORT:-8000}"
pkill -f "wsgi:app" 2>/dev/null || true
if command -v gunicorn >/dev/null 2>&1; then
  nohup gunicorn wsgi:app --bind 0.0.0.0:"$PORT" --workers 1 --threads 8 --timeout 60 > instance/server.log 2>&1 &
else
  nohup python3 -c "from wsgi import app; app.run(host='0.0.0.0', port=$PORT, threaded=True)" > instance/server.log 2>&1 &
fi
echo "IVAR GAMING started on port $PORT. Setup token: instance/SETUP_TOKEN.txt"

#!/usr/bin/env bash
# Starts IVAR GAMING inside a GitHub Codespace (idempotent). The setup token is generated
# locally into instance/SETUP_TOKEN.txt (git-ignored) and is never committed.
cd "$(dirname "$0")/.." || exit 1
mkdir -p instance
[ -s instance/SETUP_TOKEN.txt ] || python3 -c "import secrets; print(secrets.token_urlsafe(24))" > instance/SETUP_TOKEN.txt
chmod 600 instance/SETUP_TOKEN.txt
PORT="${IVAR_PORT:-8000}"
if curl -fs "localhost:$PORT/healthz" >/dev/null 2>&1; then
  if [ "${IVAR_RESTART:-0}" = "1" ]; then
    if ! command -v pkill >/dev/null 2>&1 || ! command -v pgrep >/dev/null 2>&1; then
      echo "ERROR: pgrep/pkill are required for a safe restart."
      exit 1
    fi
    if pgrep -f '[g]unicorn wsgi:app' >/dev/null 2>&1; then
      pkill -TERM -f '[g]unicorn wsgi:app' || true
      for _ in $(seq 1 15); do
        if ! pgrep -f '[g]unicorn wsgi:app' >/dev/null 2>&1; then break; fi
        sleep 1
      done
      if pgrep -f '[g]unicorn wsgi:app' >/dev/null 2>&1; then
        echo "ERROR: IVAR did not stop gracefully; refusing to force-kill it."
        exit 1
      fi
    else
      echo "ERROR: Port $PORT is healthy, but the running process is not the expected Gunicorn command. No process was killed."
      exit 1
    fi
  else
    echo "IVAR GAMING already running on port $PORT"
    exit 0
  fi
fi
export IVAR_SETUP_TOKEN="$(cat instance/SETUP_TOKEN.txt)"
export IVAR_TRUST_PROXY=1
if command -v gunicorn >/dev/null 2>&1; then
  CMD=(gunicorn wsgi:app --bind 0.0.0.0:"$PORT" --workers 1 --threads 8 --timeout 60 --access-logfile -)
else
  CMD=(python3 -c "from wsgi import app; app.run(host='0.0.0.0', port=$PORT, threaded=True)")
fi
# setsid: detach from the caller's session so the server survives after this script/lifecycle step ends
setsid nohup "${CMD[@]}" > instance/server.log 2>&1 < /dev/null &
for _ in $(seq 1 20); do
  sleep 1
  if curl -fs "localhost:$PORT/healthz" >/dev/null 2>&1; then echo "IVAR GAMING started on port $PORT. Setup token: instance/SETUP_TOKEN.txt"; exit 0; fi
done
echo "IVAR GAMING failed to start. Last log lines:"; tail -20 instance/server.log
exit 1

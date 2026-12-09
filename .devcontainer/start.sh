#!/usr/bin/env bash
# Starts both IVAR GAMING and its separate activation-code console in Codespaces.
# Persistent business data and vendor signing material stay in ignored local folders.
set -euo pipefail
cd "$(dirname "$0")/.." || exit 1
bash .devcontainer/install.sh
mkdir -p instance
[ -s instance/SETUP_TOKEN.txt ] || python3 -c "import secrets; print(secrets.token_urlsafe(24))" > instance/SETUP_TOKEN.txt
chmod 600 instance/SETUP_TOKEN.txt

# Start the independent activation-code console without ever resetting its data.
VENDOR_PORT="${VENDOR_PORT:-8800}"
if curl -fs "http://localhost:$VENDOR_PORT/" >/dev/null 2>&1; then
  echo "IVAR activation-code console already running on port $VENDOR_PORT"
else
  if pgrep -f '[.]venv/bin/python -m vendor' >/dev/null 2>&1; then
    echo "ERROR: A vendor process exists but port $VENDOR_PORT is not healthy; refusing to start a duplicate."
    exit 1
  fi
  VENDOR_HOST=0.0.0.0 VENDOR_PORT="$VENDOR_PORT" setsid nohup .venv/bin/python -m vendor --host 0.0.0.0 --port "$VENDOR_PORT" > instance/vendor.log 2>&1 < /dev/null &
  vendor_ok=0
  for _ in $(seq 1 20); do
    sleep 1
    if curl -fs "http://localhost:$VENDOR_PORT/" >/dev/null 2>&1; then
      vendor_ok=1
      break
    fi
  done
  if [ "$vendor_ok" -ne 1 ]; then
    echo "ERROR: Activation-code console failed to start. Last log lines:"
    tail -30 instance/vendor.log || true
    exit 1
  fi
  echo "IVAR activation-code console started on port $VENDOR_PORT."
fi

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
CMD=(.venv/bin/gunicorn wsgi:app --bind 0.0.0.0:"$PORT" --workers 1 --threads 8 --timeout 60 --access-logfile -)
setsid nohup "${CMD[@]}" > instance/server.log 2>&1 < /dev/null &
for _ in $(seq 1 25); do
  sleep 1
  if curl -fs "localhost:$PORT/healthz" >/dev/null 2>&1; then
    echo "IVAR GAMING started on port $PORT."
    exit 0
  fi
done
echo "IVAR GAMING failed to start. Last log lines:"
tail -30 instance/server.log
exit 1

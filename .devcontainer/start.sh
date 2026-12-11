#!/usr/bin/env bash
# Starts IVAR GAMING and, after it, its activation-code console.
#  * The main system ALWAYS comes first. A problem with the code console is only reported; it can never keep the system from starting.
#  * Only one copy of each program runs. The Codespace calls this twice (on start and on attach); a lock makes the second call wait.
#  * IVAR_RESTART=1 restarts both on the code that is checked out now (that is what update.sh uses), so no old version stays alive.
# (The servers are started with the lock closed (9>&-), otherwise they would keep holding it while they run.)
# Persistent business data (instance/) and the vendor signing material (vendor_data/) are never touched here.
set -uo pipefail
cd "$(dirname "$0")/.." || exit 1
mkdir -p instance

if command -v flock >/dev/null 2>&1; then
  exec 9>instance/.start.lock
  flock -w 120 9 || echo "تنبيه: انتظرت قفل التشغيل ولم يتحرر، سأتابع."
fi

if ! bash .devcontainer/install.sh; then
  echo "ERROR: dependencies could not be installed. Run this again when the connection is stable."
  exit 1
fi
[ -s instance/SETUP_TOKEN.txt ] || python3 -c "import secrets; print(secrets.token_urlsafe(24))" > instance/SETUP_TOKEN.txt
chmod 600 instance/SETUP_TOKEN.txt

PORT="${IVAR_PORT:-8000}"
VENDOR_PORT="${VENDOR_PORT:-8800}"
RESTART="${IVAR_RESTART:-0}"

stop_gracefully() {          # $1 = pgrep pattern, $2 = label
  pgrep -f "$1" >/dev/null 2>&1 || return 0
  pkill -TERM -f "$1" 2>/dev/null || true
  for _ in $(seq 1 15); do pgrep -f "$1" >/dev/null 2>&1 || return 0; sleep 1; done
  echo "ERROR: $2 did not stop gracefully; refusing to force-kill it."
  return 1
}

start_main() {
  if curl -fs --max-time 5 "localhost:$PORT/healthz" >/dev/null 2>&1; then
    if [ "$RESTART" != "1" ]; then
      echo "IVAR GAMING already running on port $PORT"
      return 0
    fi
    if ! pgrep -f '[g]unicorn wsgi:app' >/dev/null 2>&1; then
      echo "ERROR: Port $PORT is healthy, but the running process is not the expected Gunicorn command. No process was killed."
      return 1
    fi
    stop_gracefully '[g]unicorn wsgi:app' "IVAR" || return 1
  elif pgrep -f '[g]unicorn wsgi:app' >/dev/null 2>&1; then
    stop_gracefully '[g]unicorn wsgi:app' "IVAR" || return 1        # running but not answering: replace it, never keep two
  fi
  export IVAR_SETUP_TOKEN="$(cat instance/SETUP_TOKEN.txt)"
  # The Codespaces test copy must expose the activation flow; do not inherit a stale off override.
  export IVAR_LICENSE=on
  export IVAR_TRUST_PROXY=1
  local cmd=(.venv/bin/gunicorn wsgi:app --bind 0.0.0.0:"$PORT" --workers 1 --threads 8 --timeout 60 --access-logfile -)
  setsid nohup "${cmd[@]}" > instance/server.log 2>&1 < /dev/null 9>&- &
  for _ in $(seq 1 25); do
    sleep 1
    if curl -fs --max-time 5 "localhost:$PORT/healthz" >/dev/null 2>&1; then
      echo "IVAR GAMING started on port $PORT."
      return 0
    fi
  done
  echo "IVAR GAMING failed to start. Last log lines:"
  tail -30 instance/server.log
  return 1
}

start_vendor() {
  local pat='[.]venv/bin/python -m vendor'
  if curl -fs --max-time 5 "http://localhost:$VENDOR_PORT/" >/dev/null 2>&1; then
    if [ "$RESTART" != "1" ]; then
      echo "IVAR activation-code console already running on port $VENDOR_PORT"
      return 0
    fi
    stop_gracefully "$pat" "the activation-code console" || return 1
  elif pgrep -f "$pat" >/dev/null 2>&1; then
    stop_gracefully "$pat" "the activation-code console" || return 1        # running but not answering: replace it, never keep two
  fi
  VENDOR_HOST=0.0.0.0 VENDOR_PORT="$VENDOR_PORT" setsid nohup .venv/bin/python -m vendor --host 0.0.0.0 --port "$VENDOR_PORT" > instance/vendor.log 2>&1 < /dev/null 9>&- &
  for _ in $(seq 1 20); do
    sleep 1
    if curl -fs --max-time 5 "http://localhost:$VENDOR_PORT/" >/dev/null 2>&1; then
      echo "IVAR activation-code console started on port $VENDOR_PORT."
      return 0
    fi
  done
  echo "Activation-code console failed to start. Last log lines:"
  tail -30 instance/vendor.log
  return 1
}

start_watchdog() {           # the guard that brings either program back if it ever stops (see watchdog.sh); one copy only
  [ "${IVAR_NO_WATCHDOG:-0}" = "1" ] && return 0
  if [ "$RESTART" = "1" ] && pgrep -f '[w]atchdog[.]sh' >/dev/null 2>&1; then
    pkill -f '[w]atchdog[.]sh' 2>/dev/null || true               # an update replaces the guard too, so no old code stays alive
    for _ in $(seq 1 10); do pgrep -f '[w]atchdog[.]sh' >/dev/null 2>&1 || break; sleep 1; done
  fi
  setsid nohup bash .devcontainer/watchdog.sh >> instance/watchdog.log 2>&1 < /dev/null 9>&- &
}

start_main
main_rc=$?
if ! start_vendor; then
  echo "تنبيه: موقع الأكواد ما اشتغل، لكن النظام الرئيسي لا يتأثر. شغّله لاحقاً بـ: bash .devcontainer/start.sh"
fi
start_watchdog
exit "$main_rc"

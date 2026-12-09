#!/usr/bin/env bash
# The guard of IVAR GAMING. While the Codespace is running it checks every 20 seconds that BOTH programs answer
# (the system on port 8000, the activation-code console on port 8800). If one does not, it starts it again through start.sh.
#  * start.sh launches it (once; a lock stops a second copy).
#  * It never touches the database; it only calls start.sh, which never deletes data.
#  * If a restart does not work it waits longer before the next try (up to 5 minutes) instead of hammering.
# Everything is inside a function that is read completely before it runs, because an update replaces this very file.
# Every program it launches gets the lock closed (8>&-): otherwise a leftover `sleep` would keep the lock after the guard
# is stopped, and the new guard started by an update could not take it.
watch_ivar() {
  cd "$(dirname "$0")/.." || return 1
  mkdir -p instance
  exec 8>instance/.watchdog.lock
  flock -n 8 || return 0                         # another guard is already running
  local PORT="${IVAR_PORT:-8000}" VPORT="${VENDOR_PORT:-8800}" EVERY="${IVAR_WATCHDOG_EVERY:-20}" fails=0 wait_s
  both_up() {
    curl -fs --max-time 5 "localhost:$PORT/healthz" >/dev/null 2>&1 8>&- && curl -fs --max-time 5 "http://localhost:$VPORT/" >/dev/null 2>&1 8>&-
  }
  echo "$(date '+%F %T') المراقب بدأ (كل ${EVERY} ثانية)"
  while true; do
    sleep "$EVERY" 8>&-
    if both_up; then
      fails=0
      continue
    fi
    echo "$(date '+%F %T') أحد البرنامجين لا يردّ، أعيد تشغيله..."
    [ "$(stat -c %s instance/watchdog.log 2>/dev/null || echo 0)" -gt 300000 ] && : > instance/watchdog.log
    IVAR_NO_WATCHDOG=1 bash .devcontainer/start.sh 2>&1 8>&- | tail -5 8>&-
    if both_up; then
      echo "$(date '+%F %T') عاد الاثنان للعمل"
      fails=0
    else
      fails=$((fails + 1))
      wait_s=$((EVERY * (1 << (fails > 4 ? 4 : fails))))
      [ "$wait_s" -gt 300 ] && wait_s=300
      echo "$(date '+%F %T') لم ينجح (المحاولة $fails)، المحاولة التالية بعد ${wait_s} ثانية"
      sleep $((wait_s - EVERY)) 8>&-
    fi
  done
}
watch_ivar "$@"
exit $?

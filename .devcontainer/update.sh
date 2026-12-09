#!/usr/bin/env bash
# One-command update for a Codespace: fetch the latest code of `main` (the only version there is), restart BOTH programs on it, show the build.
# Only code is replaced. The database (instance/) and the vendor signing material (vendor_data/) are git-ignored and never touched.
# Everything is inside one function that is read completely before it runs, because this very file is replaced by the update.
update_ivar() {
  cd "$(dirname "$0")/.." || return 1
  local PORT="${IVAR_PORT:-8000}"
  echo "1/4 تنزيل آخر نسخة من GitHub..."
  git fetch origin '+refs/heads/main:refs/remotes/origin/main' || { echo "فشل تنزيل التحديث (تحقق من الاتصال)"; return 1; }
  git checkout -q -f -B main origin/main || { echo "تعذّر التحويل إلى النسخة الرئيسية main"; return 1; }
  echo "2/4 تحديث المكتبات..."
  local PY=python3; [ -x .venv/bin/python ] && PY=.venv/bin/python
  "$PY" -m pip install -q --disable-pip-version-check --retries 10 -r requirements.txt 2>&1 | tail -2
  echo "3/4 إعادة تشغيل النظام وموقع الأكواد على النسخة الجديدة..."
  IVAR_RESTART=1 bash .devcontainer/start.sh
  echo "4/4 النسخة الشغّالة الآن:"
  echo -n "النظام: "; curl -s --max-time 5 "localhost:$PORT/healthz" || echo "غير شغّال"; echo
  echo -n "موقع الأكواد: "; curl -fs --max-time 5 -o /dev/null "http://localhost:${VENDOR_PORT:-8800}/" && echo "شغّال" || echo "غير شغّال (لا يؤثر على النظام)"
  echo -n "المراقب (يعيد تشغيلهما تلقائياً إذا توقفا): "; pgrep -f '[w]atchdog[.]sh' >/dev/null 2>&1 && echo "شغّال" || echo "غير شغّال"
  echo "بالمتصفح: أغلق تبويب الموقع وافتحه من جديد، ويجب أن ترى نفس الرقم أسفل شاشة الدخول أو بقائمة «المزيد»."
}
update_ivar "$@"
exit $?

#!/usr/bin/env bash
# One-command update for a Codespace: fetch the latest code, restart the server, show which build is running.
# Only code is replaced. The database lives in instance/ (git-ignored) and is never touched.
cd "$(dirname "$0")/.." || exit 1
PORT="${IVAR_PORT:-8000}"
echo "1/4 تنزيل آخر نسخة من GitHub..."
git fetch origin main || { echo "فشل تنزيل التحديث (تحقق من الاتصال)"; exit 1; }
git reset --hard origin/main
echo "2/4 تحديث المكتبات..."
pip install -q -r requirements.txt 2>&1 | tail -2
echo "3/4 إيقاف النسخة القديمة وتشغيل الجديدة..."
pkill -f gunicorn 2>/dev/null
pkill -f "from wsgi import app" 2>/dev/null
for _ in $(seq 1 15); do curl -fs "localhost:$PORT/healthz" >/dev/null 2>&1 || break; sleep 1; done
if curl -fs "localhost:$PORT/healthz" >/dev/null 2>&1; then echo "تعذّر إيقاف النسخة القديمة"; exit 1; fi
bash .devcontainer/start.sh
echo "4/4 النسخة الشغّالة الآن:"
curl -s "localhost:$PORT/healthz"; echo
echo "بالمتصفح: أغلق تبويب الموقع وافتحه من جديد، ويجب أن ترى نفس الرقم أسفل شاشة الدخول أو بقائمة «المزيد»."

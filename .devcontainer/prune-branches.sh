#!/usr/bin/env bash
# One-time cleanup: delete every branch on GitHub except `main`, so there is a single line of the system.
# Run it from the Codespace (it uses your own GitHub sign-in). Nothing is deleted until you type yes.
# The database and uploads live in instance/ (git-ignored) and are not touched.
cd "$(dirname "$0")/.." || exit 1

git fetch --prune origin >/dev/null 2>&1 || { echo "فشل الاتصال بـ GitHub. تأكد من الاتصال وأعد المحاولة."; exit 1; }
git rev-parse --verify -q refs/remotes/origin/main >/dev/null || { echo "الفرع main غير موجود على GitHub. توقفت ولم أحذف شيئاً."; exit 1; }

mapfile -t OLD < <(git for-each-ref --format='%(refname:strip=3)' refs/remotes/origin | grep -v -x -e HEAD -e main)
if [ "${#OLD[@]}" -eq 0 ]; then
  echo "لا توجد فروع قديمة. main هو النسخة الوحيدة."
  exit 0
fi

echo "main (النسخة التي ستبقى): $(git rev-parse --short origin/main) — $(git log -1 --format=%s origin/main)"
echo "الفروع التي ستُحذف من GitHub: ${#OLD[@]}"
printf '  %s\n' "${OLD[@]}"
echo
echo "تنبيه: أي عمل موجود فقط داخل هذه الفروع سيختفي من GitHub."
read -r -p "للتأكيد اكتب yes ثم Enter: " ans
[ "$ans" = "yes" ] || { echo "لم يُحذف شيء."; exit 0; }

fail=0
for b in "${OLD[@]}"; do
  if git push -q origin --delete "$b" 2>/dev/null; then echo "حُذف: $b"; else echo "تعذّر حذف: $b"; fail=$((fail+1)); fi
done
git fetch --prune origin >/dev/null 2>&1
left=$(git for-each-ref --format='%(refname:strip=3)' refs/remotes/origin | grep -v -x -e HEAD -e main | wc -l)
echo
if [ "$left" -eq 0 ]; then echo "تم: main هو الفرع الوحيد على GitHub."; else echo "بقي $left فرع (تعذّر حذفها: $fail). أرسل لي صورة الشاشة."; fi

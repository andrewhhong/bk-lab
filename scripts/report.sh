#!/bin/bash
# Nightly CLV/results report -> data/reports/YYYY-MM-DD.{md,json} and data/reports/dashboard.html
set -uo pipefail
source "$(dirname "$0")/_lib.sh"
cd "$BK_ROOT"
mkdir -p data/logs
exec >>"data/logs/report.log" 2>&1
echo "=== $(date -u +%FT%TZ) report"
with_lock "$UV" run --quiet bk report
with_lock "$UV" run --quiet bk dashboard
with_lock "$UV" run --quiet bk feed
"$BK_ROOT/scripts/push_feed.sh" || true

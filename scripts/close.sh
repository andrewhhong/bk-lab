#!/bin/bash
# Close-capture + grading job (every 5 min). Snapshots only leagues with a game starting in <=15 min.
# Run by launchd (scripts/launchd/io.bk-lab.close.plist) or by hand. Never touches any sportsbook account.
set -uo pipefail
source "$(dirname "$0")/_lib.sh"
cd "$BK_ROOT"
mkdir -p data/logs
exec >>"data/logs/close.log" 2>&1
echo "=== $(date -u +%FT%TZ) close"
with_lock "$UV" run --quiet bk close "$@"
"$BK_ROOT/scripts/push_feed.sh" || true  # feed -> your feed endpoint (dry run until live; no-op until configured)

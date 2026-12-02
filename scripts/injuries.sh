#!/bin/bash
# NBA injury poll (every 15 min): official report PDF + operator notes -> changes -> teammate prop alerts, latency log.
# Run by launchd (scripts/launchd/io.bk-lab.injuries.plist) or by hand. Never touches any sportsbook account.
set -uo pipefail
source "$(dirname "$0")/_lib.sh"
cd "$BK_ROOT"
mkdir -p data/logs
exec >>"data/logs/injuries.log" 2>&1
echo "=== $(date -u +%FT%TZ) injuries"
with_lock "$UV" run --quiet bk injuries "$@"
with_lock "$UV" run --quiet bk x-ingest   # X news study: research data only, no alerting
"$BK_ROOT/scripts/push_feed.sh" || true  # feed -> your feed endpoint (dry run until live; no-op until configured)

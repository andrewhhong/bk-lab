#!/bin/bash
# Odds snapshot + scan job: Pinnacle, Kalshi, Polymarket, ESPN (schedule + retail display lines), then bk scan.
# Public read-only endpoints.
# Run by launchd (scripts/launchd/io.bk-lab.snapshot.plist) or by hand. Never touches any sportsbook account.
set -uo pipefail
source "$(dirname "$0")/_lib.sh"
cd "$BK_ROOT"
mkdir -p data/logs
exec >>"data/logs/snapshot.log" 2>&1
echo "=== $(date -u +%FT%TZ) snapshot"
with_lock "$UV" run --quiet bk snapshot "$@"
# Scan after every snapshot so the feed stays current with no one calling `bk scan`. Imports the
# book inbox (data/inbox/retail/), paper-logs edges + watchlist, refreshes the feed. --scheduled: no operator alerts
# (they stay for the operator's own `bk scan`, so the 5/day cap isn't spent unread) and no push (pushed just below).
with_lock "$UV" run --quiet bk scan --scheduled
"$BK_ROOT/scripts/push_feed.sh" || true  # feed -> your feed endpoint (dry run until live; no-op until configured)

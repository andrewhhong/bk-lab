# Scheduled jobs

Optional user-level macOS LaunchAgents (`~/Library/LaunchAgents/io.bk-lab.*.plist`, templates in `scripts/launchd/`; replace `__REPO__` with your checkout path). Nothing is installed automatically.
All jobs serialize on `data/.job.lock` (DuckDB allows one writer); a lock older than 15 min is treated as stale.

| Job | Script | Cadence | Status |
|---|---|---|---|
| Odds snapshots (Pinnacle, Kalshi, Polymarket, ESPN/retail display lines), then `bk scan --scheduled` (book inbox import, edges + watchlist paper-logged, feed refreshed; no operator alerts) | `snapshot.sh` | every 10 min | optional |
| Close capture + grade + settle | `close.sh` (`bk close`) | every 5 min; snapshots only leagues with a start in ≤15 min | optional |
| NBA injury report poll | `injuries.sh` (`bk injuries`) | every 15 min | optional |
| Nightly CLV report | `report.sh` (`bk report`) | 09:00 local | optional |

One snapshot run is about 40 HTTP requests across 4 hosts (requests to each host are spaced ≥0.4–1 s apart, with backoff on 429/5xx)
and takes about 45 s. At a 10-minute cadence that's ~6k requests/day, all to public unauthenticated endpoints.

## Install a job (user-level launchd)

```bash
for job in snapshot close injuries report; do
  sed "s#__REPO__#$HOME/Projects/bk-lab#g" scripts/launchd/io.bk-lab.$job.plist > ~/Library/LaunchAgents/io.bk-lab.$job.plist
  launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/io.bk-lab.$job.plist
done
# run one now:  launchctl kickstart gui/$(id -u) io.bk-lab.<job>
# remove one:   launchctl bootout gui/$(id -u)/io.bk-lab.<job> && rm ~/Library/LaunchAgents/io.bk-lab.<job>.plist
```

The close capture is only as good as the last snapshot before tip-off. With `snapshot` every 10 min plus `close`
re-snapshotting leagues with games in ≤15 min (at most every 4 min), the close inputs are typically ≤5 min old.

Logs go to `data/logs/snapshot.log`. Check health with `uv run bk stats`, which shows recent failures.

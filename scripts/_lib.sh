#!/bin/bash
# Shared helpers for bk-lab jobs. DuckDB allows one writer per file, so jobs serialize on a lock directory.
# mkdir is atomic; a lock older than 15 min is treated as stale (crashed job) and removed.
BK_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
UV="$HOME/.local/bin/uv"
LOCK="$BK_ROOT/data/.job.lock"

with_lock() {
  mkdir -p "$BK_ROOT/data"
  local waited=0
  until mkdir "$LOCK" 2>/dev/null; do
    if [ -n "$(find "$LOCK" -maxdepth 0 -mmin +15 2>/dev/null)" ]; then
      echo "removing stale lock"; rmdir "$LOCK" 2>/dev/null; continue
    fi
    if [ "$waited" -ge 300 ]; then echo "lock busy for 5 min; skipping this run"; return 0; fi
    sleep 5; waited=$((waited + 5))
  done
  trap 'rmdir "$LOCK" 2>/dev/null' EXIT
  "$@"
  local rc=$?
  rmdir "$LOCK" 2>/dev/null
  trap - EXIT
  return $rc
}

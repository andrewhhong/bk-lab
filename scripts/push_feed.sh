#!/bin/bash
# POST data/feed/lab.json to your feed endpoint (full snapshot; replaces the previous one).
# Config: [feed] endpoint, token_file, dry_run in config/lab.toml. Success = HTTP 200 only. Exit codes:
#   0 ok (HTTP 200)   2 feed missing / too big / fails schemas/lab-feed.v1.json (not sent)
#   3 not configured / token file missing or unsafe   4 401 bad token   5 422 rejected (error list printed)
#   6 any other HTTP status or network error
# Every failure prints a loud "!!! LAB FEED PUSH FAILED" banner (job logs) and every attempt is recorded in
# data/feed/push_status.json (shown by `bk stats`).
# The token is never printed, logged, passed on the command line, created or overwritten by this script.
set -uo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
FEED="${BK_FEED:-$ROOT/data/feed/lab.json}"
STATUS="${BK_PUSH_STATUS:-$(dirname "$FEED")/push_status.json}"
record() {  # record <ok:true|false> <code> <message>
  mkdir -p "$(dirname "$STATUS")"
  printf '{"at":"%s","ok":%s,"code":"%s","message":"%s"}\n' "$(date -u +%FT%TZ)" "$1" "$2" \
    "$(printf '%s' "$3" | tr -d '"\\' | tr '\n' ' ' | cut -c1-300)" >"$STATUS"
}
fail() {  # fail <exit> <code> <message>
  echo "!!! LAB FEED PUSH FAILED ($2): $3 !!!"
  record false "$2" "$3"
  exit "$1"
}
CONFIG="${BK_CONFIG:-$ROOT/config/lab.toml}"
cfg=$("$HOME/.local/bin/uv" run --quiet --project "$ROOT" python - "$CONFIG" <<'PY'
import sys, tomllib, os
f = tomllib.load(open(sys.argv[1], "rb")).get("feed", {})
print(f.get("endpoint", "")); print(os.path.expanduser(f.get("token_file", ""))); print("1" if f.get("dry_run", True) else "0")
PY
) || { echo "push_feed: can't read config"; exit 3; }
ENDPOINT=$(sed -n 1p <<<"$cfg"); TOKEN_FILE=$(sed -n 2p <<<"$cfg"); DRY=$(sed -n 3p <<<"$cfg")

[ -n "$ENDPOINT" ] || fail 3 config "feed.endpoint not configured"
[ -n "$TOKEN_FILE" ] || fail 3 config "feed.token_file not configured (see config/lab.toml); not pushing"
[ -f "$TOKEN_FILE" ] || fail 3 config "not configured: token file missing: $TOKEN_FILE (the feed consumer's side places it; the lab does not create it); not pushing"
mode=$(stat -f %Lp "$TOKEN_FILE" 2>/dev/null || stat -c %a "$TOKEN_FILE")
[ "$mode" = "600" ] || fail 3 config "token file mode is $mode, expected 600; refusing"
[ -s "$FEED" ] || fail 2 feed "$FEED missing; run 'bk feed'"
size=$(wc -c <"$FEED" | tr -d ' ')
[ "$size" -le 524288 ] || fail 2 feed "feed is $size bytes (> 512KB); not sent"
# Never send anything off-schema: the endpoint 422s unknown fields.
check=$("$HOME/.local/bin/uv" run --quiet --project "$ROOT" bk feed --check "$FEED" 2>&1) \
  || fail 2 schema "feed fails schemas/lab-feed.v1.json; not sent: $check"

URL="$ENDPOINT"; [ "$DRY" = "1" ] && URL="$ENDPOINT?dry=1"
resp=$(mktemp); trap 'rm -f "$resp"' EXIT
# Header comes from a process-substitution fd, so the token never appears in argv or on disk.
code=$(curl -sS -m 30 -o "$resp" -w '%{http_code}' -X POST "$URL" \
  -H 'Content-Type: application/json' \
  -H @<(printf 'Authorization: Bearer %s\n' "$(tr -d ' \r\n' <"$TOKEN_FILE")") \
  --data-binary @"$FEED") || fail 6 network "network error posting to $ENDPOINT"
case "$code" in
  200) msg="ok (HTTP 200, ${size} bytes$([ "$DRY" = "1" ] && echo ', dry run: validated only'))"
       echo "push_feed: $msg"; record true 200 "$msg"; exit 0;;
  401) fail 4 401 "bad token";;
  422) fail 5 422 "rejected by the endpoint: $(head -c 2000 "$resp")";;
  *)   fail 6 "$code" "unexpected HTTP $code: $(head -c 500 "$resp")";;
esac

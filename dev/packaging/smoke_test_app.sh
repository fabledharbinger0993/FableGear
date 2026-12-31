#!/bin/bash
# Smoke test for a built FableGear.app: on a Mac with no FableGear config, the bundled server
# must come up and serve its pages and assets, and the bundled CLI must run.
#
# Usage: bash dev/packaging/smoke_test_app.sh [path/to/FableGear.app]

set -uo pipefail

APP="${1:-dist/FableGear.app}"
BIN="$APP/Contents/MacOS/FableGear"
URL="http://127.0.0.1:5001"

[ -x "$BIN" ] || { echo "FAIL: no executable at $BIN" >&2; exit 1; }
if curl -s -o /dev/null --max-time 2 "$URL/"; then
  echo "FAIL: something is already listening on port 5001; the test would talk to it instead." >&2
  exit 1
fi

FAKE_HOME="$(mktemp -d)"
LOG="$FAKE_HOME/app.log"
PID=""
cleanup() {
  [ -n "$PID" ] && kill "$PID" 2>/dev/null && wait "$PID" 2>/dev/null
  rm -rf "$FAKE_HOME"
}
trap cleanup EXIT
fail() { echo "FAIL: $1" >&2; echo "--- app output ---" >&2; cat "$LOG" >&2; exit 1; }

HOME="$FAKE_HOME" "$BIN" > "$LOG" 2>&1 &
PID=$!

up=""
for _ in $(seq 1 90); do
  kill -0 "$PID" 2>/dev/null || fail "the app exited before its server answered"
  if curl -s -o /dev/null --max-time 2 "$URL/"; then up=1; break; fi
  sleep 1
done
[ -n "$up" ] || fail "the server did not answer within 90 seconds"

# The answer must come from this app, not from some other server that took the port meanwhile.
listener="$(lsof -nP -iTCP:5001 -sTCP:LISTEN -t 2>/dev/null | head -n 1)"
[ "$listener" = "$PID" ] || fail "port 5001 is held by PID ${listener:-none}, not the app under test ($PID)"

# -L: an unconfigured Mac is redirected to onboarding, and that page must load too.
status() { curl -s -L -o /dev/null --max-time 10 -w '%{http_code}' "$URL$1"; }
code="$(status /)"
[ "$code" = "200" ] || fail "GET / (following redirects) returned HTTP $code"
code="$(status /static/fablegear.css)"
[ "$code" = "200" ] || fail "GET /static/fablegear.css returned HTTP $code (static files not bundled?)"
echo "ok: server answers and serves static files"

# main.py falls back to the browser when the native window cannot open (for example when
# pywebview's macOS backend was left out of the bundle) and says so on stderr.
sleep 5
if grep -q "native window failed to open" "$LOG"; then fail "the native window did not open"; fi
echo "ok: native window opened"

# Tool runs re-enter the app binary with a cli.py argument; main.py routes them to cli.main().
if ! out="$(HOME="$FAKE_HOME" "$BIN" cli.py --help 2>&1)"; then
  echo "$out" >> "$LOG"; fail "bundled CLI exited non-zero"
fi
echo "$out" | grep -qi "usage" || { echo "$out" >> "$LOG"; fail "bundled CLI printed no usage text"; }
echo "ok: bundled CLI runs"
echo "PASS"

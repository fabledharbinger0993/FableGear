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

# A bare PATH, as Finder gives a double-clicked app, and with no Homebrew on it: every tool the
# app finds must be one it carries.
export PATH=/usr/bin:/bin:/usr/sbin:/sbin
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

# The app must find everything it needs (ffmpeg, fpcalc, its Python packages) inside itself.
deps="$(curl -s --max-time 30 "$URL/api/onboarding/dep-check")"
case "$deps" in *'"all_ok":true'*|*'"all_ok": true'*) ;; *) false ;; esac || fail "the app reports missing dependencies: $deps"
echo "ok: the app finds all its dependencies inside the bundle"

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

# The bundled tools, on real audio: decode, encode MP3, measure loudness, fingerprint.
TOOLS="$(dirname "$(find "$APP/Contents" -type f -name ffmpeg | head -n 1)")"
[ -x "$TOOLS/ffmpeg" ] && [ -x "$TOOLS/ffprobe" ] && [ -x "$TOOLS/fpcalc" ] || fail "bundled tools are missing"
for tool in ffmpeg ffprobe fpcalc; do
  foreign="$(otool -L "$TOOLS/$tool" | tail -n +2 | awk '{print $1}' | grep -Ev '^(/usr/lib/|/System/Library/)' || true)"
  [ -z "$foreign" ] || fail "$tool links outside the system: $foreign"
done
# Five seconds of noise as raw 16-bit stereo: no fixture file and no other tool needed.
head -c 882000 /dev/urandom > "$FAKE_HOME/noise.raw"
"$TOOLS/ffmpeg" -hide_banner -loglevel error -y -f s16le -ar 44100 -ac 2 -i "$FAKE_HOME/noise.raw" -codec:a libmp3lame -b:a 320k "$FAKE_HOME/tone.mp3" 2>>"$LOG" \
  || fail "bundled ffmpeg could not encode MP3"
bytes="$("$TOOLS/ffmpeg" -hide_banner -loglevel error -i "$FAKE_HOME/tone.mp3" -ac 1 -ar 22050 -f f32le - 2>>"$LOG" | wc -c)"
[ "$bytes" -gt 400000 ] || fail "bundled ffmpeg decoded only $bytes bytes of a 5 second MP3"
# Capture, then match: `tool | grep -q` under pipefail fails when grep exits before the tool does.
out="$("$TOOLS/ffmpeg" -hide_banner -i "$FAKE_HOME/tone.mp3" -af loudnorm=print_format=json -f null - 2>&1)"
case "$out" in *input_i*) ;; *) fail "bundled ffmpeg could not measure loudness" ;; esac
out="$("$TOOLS/ffprobe" -v error -show_entries format=duration -of csv=p=0 "$FAKE_HOME/tone.mp3" 2>>"$LOG")"
case "$out" in 5.*) ;; *) fail "bundled ffprobe reported duration '$out', not 5 seconds" ;; esac
out="$("$TOOLS/fpcalc" "$FAKE_HOME/tone.mp3" 2>>"$LOG")"
case "$out" in *FINGERPRINT=*) ;; *) fail "bundled fpcalc produced no fingerprint" ;; esac
echo "ok: bundled ffmpeg, ffprobe and fpcalc work"
echo "PASS"

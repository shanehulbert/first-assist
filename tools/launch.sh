#!/bin/bash
# First Assist launcher: becomes Contents/MacOS/launch inside First Assist.app.
# Built into the app by tools/make_app.sh (your own copy, running this git folder)
# and by tools/make_release.sh (the self-contained download).
#
# Self-contained app:  Contents/Resources/app/     the code (sorter/, bin/ffmpeg, bin/ffprobe)
#                      Contents/Resources/python/  its own Python, with NumPy and OpenCV
#   The library is wherever the person chose on first run; the log goes to ~/Library/Logs/First Assist.
# Git-folder app:      Contents/Resources/dev.conf names the code folder (and test port/library).
#   Uses the Mac's /usr/bin/python3 and the library beside the code folder, as before.
#
# Double-clicking: if First Assist already answers on the port, just opens the page; otherwise starts the
# server in the background (no Terminal window), waits until it answers, then opens the page.

RES="$(cd "$(dirname "$0")/../Resources" && pwd)"
PORT=8765
ARGS=()
if [ -f "$RES/app/sorter/server.py" ]; then
  CODE="$RES/app"
  PY="$RES/python/bin/python3"
  PORT="${FA_TEST_PORT:-8765}"           # only for testing a built app from Terminal
  LOGDIR="$HOME/Library/Logs/First Assist"
  export PYTHONDONTWRITEBYTECODE=1        # never write into the signed app
  export PYTHONNOUSERSITE=1               # ignore packages installed for the Mac's own Python
else
  CODE="" LIB=""
  [ -f "$RES/dev.conf" ] && . "$RES/dev.conf"   # sets CODE, and PORT / LIB for test copies
  PY="/usr/bin/python3"
  [ -n "$LIB" ] || LIB="$(cd "$CODE/.." 2>/dev/null && pwd)/library"
  LOGDIR="$LIB"
  ARGS=(--library "$LIB")
fi
URL="http://localhost:$PORT"
OPEN="${FA_TEST_OPEN:-/usr/bin/open}"   # tests replace this so no browser tab opens
LOG="$LOGDIR/first-assist.log"

alert() { /usr/bin/osascript -e "display alert \"First Assist\" message \"$1\" as warning" >/dev/null 2>&1; }
ours() { /usr/bin/curl -s -m 2 "http://127.0.0.1:$PORT/api/version" 2>/dev/null | /usr/bin/grep -qE '"app": ?"(first-assist|footage-sorter)"'; }

if ours; then $OPEN "$URL"; exit 0; fi
if [ ! -f "$CODE/sorter/server.py" ]; then
  alert "Can't find the app's code at $CODE. If you moved the first-assist folder, build the app again with tools/make_app.sh."
  exit 1
fi
if [ ! -x "$PY" ]; then
  alert "This copy of First Assist is incomplete (its Python is missing). Download it again."
  exit 1
fi
if /usr/sbin/lsof -nP -iTCP:$PORT -sTCP:LISTEN >/dev/null 2>&1; then
  alert "Another program is using port $PORT, which First Assist needs. If it's an older First Assist in a Terminal window, close that window. Then try again."
  exit 1
fi
mkdir -p "$LOGDIR"
{ echo; echo "---- started $(date '+%Y-%m-%d %H:%M:%S') ----"; } >> "$LOG"
cd "$CODE"
# On Apple silicon always run Python natively: OpenCV and NumPy are arm64, and a launcher
# started under Rosetta would otherwise start Python as Intel and they would fail to load.
ARCH=()
[ "$(/usr/sbin/sysctl -n hw.optional.arm64 2>/dev/null)" = "1" ] && ARCH=(/usr/bin/arch -arm64)
/usr/bin/nohup "${ARCH[@]}" "$PY" sorter/server.py --port $PORT --no-browser "${ARGS[@]}" >> "$LOG" 2>&1 < /dev/null &
for i in $(seq 1 60); do
  if ours; then $OPEN "$URL"; exit 0; fi
  sleep 0.25
done
alert "First Assist didn't start within 15 seconds. The details are in $LOG"
exit 1

#!/bin/bash
# Builds "First Assist.app", a small Mac launcher for this folder.
#
#   tools/make_app.sh                 builds it into /Applications
#   tools/make_app.sh ~/Desktop       builds it somewhere else
#
# Double-clicking the app:
#   1. if First Assist is already running on port 8765, just opens a browser tab;
#   2. otherwise starts it in the background (no Terminal window), logging to library/first-assist.log (the launcher is tools/launch.sh);
#   3. waits until it answers, then opens http://localhost:8765 in the default browser.
# It always uses port 8765, so the address (and your browser's bookmarks and saved settings) never change.
# Uses only tools built into macOS (sips, iconutil, codesign). Build it again if you move this folder.
set -euo pipefail

HERE="$(cd "$(dirname "$0")/.." && pwd)"
DEST="${1:-/Applications}"
PORT="${FA_APP_PORT:-8765}"     # only testing changes these two; the real app is always 8765
TESTLIB="${FA_APP_LIBRARY:-}"   # and uses the library folder beside the code
NAME="First Assist"
APP="$DEST/$NAME.app"
ICON_SRC="$HERE/branding/first-assist-app-icon-1024.png"

[ -f "$HERE/sorter/server.py" ] || { echo "Can't find sorter/server.py beside this script."; exit 1; }
[ -f "$ICON_SRC" ] || { echo "Can't find $ICON_SRC"; exit 1; }
VERSION="$(sed -n 's/^RELEASE = "\([^"]*\)".*/\1/p' "$HERE/sorter/server.py")"

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
mkdir -p "$WORK/$NAME.app/Contents/MacOS" "$WORK/$NAME.app/Contents/Resources"

# ---- icon ----
SET="$WORK/AppIcon.iconset"
mkdir -p "$SET"
for s in 16 32 128 256 512; do
  sips -z $s $s "$ICON_SRC" --out "$SET/icon_${s}x${s}.png" >/dev/null
  d=$((s * 2))
  sips -z $d $d "$ICON_SRC" --out "$SET/icon_${s}x${s}@2x.png" >/dev/null
done
iconutil -c icns "$SET" -o "$WORK/$NAME.app/Contents/Resources/AppIcon.icns"

# ---- Info.plist ----
cat > "$WORK/$NAME.app/Contents/Info.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleName</key><string>$NAME</string>
  <key>CFBundleDisplayName</key><string>$NAME</string>
  <key>CFBundleIdentifier</key><string>local.first-assist.launcher</string>
  <key>CFBundleExecutable</key><string>launch</string>
  <key>CFBundleIconFile</key><string>AppIcon</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleShortVersionString</key><string>$VERSION</string>
  <key>CFBundleVersion</key><string>$VERSION</string>
  <key>LSMinimumSystemVersion</key><string>11.0</string>
  <key>NSHighResolutionCapable</key><true/>
  <key>LSArchitecturePriority</key><array><string>arm64</string><string>x86_64</string></array>
  <key>LSRequiresNativeExecution</key><true/>
</dict>
</plist>
PLIST

# ---- the launcher (tools/launch.sh), pointed at this folder ----
cp "$HERE/tools/launch.sh" "$WORK/$NAME.app/Contents/MacOS/launch"
{ echo "# written by tools/make_app.sh"
  printf 'CODE=%q\n' "$HERE"
  printf 'PORT=%q\n' "$PORT"
  printf 'LIB=%q\n' "$TESTLIB"
} > "$WORK/$NAME.app/Contents/Resources/dev.conf"
chmod 755 "$WORK/$NAME.app/Contents/MacOS/launch"

# ad-hoc signature so macOS treats the bundle as one unit
codesign --force --deep -s - "$WORK/$NAME.app" >/dev/null 2>&1 || true

mkdir -p "$DEST"
rm -rf "$APP"
mv "$WORK/$NAME.app" "$APP"
touch "$APP"   # so Finder and the Dock pick up the icon
echo "Built $APP (port $PORT, code in $HERE)"

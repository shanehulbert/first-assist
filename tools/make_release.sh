#!/bin/bash
# Builds the free download: dist/First-Assist-<version>.dmg, a self-contained First Assist.app for Apple silicon.
#
#   tools/make_release.sh v1.19              build from a tag (the normal way)
#   FA_RELEASE_TEST=1 tools/make_release.sh HEAD   test build from any commit (named "...-test")
#
# The app holds everything it needs, so nobody has to install Python, Homebrew or ffmpeg:
#   Contents/MacOS/launch          tools/launch.sh
#   Contents/Resources/app/        the code from the tag (sorter/, LICENSE) + bin/ffmpeg, bin/ffprobe
#   Contents/Resources/python/     python-build-standalone, with NumPy and OpenCV (headless)
#
# Everything downloaded is pinned and checked against the SHA-256 below; a mismatch stops the build.
# ffmpeg is built here from its source, as LGPL (no --enable-gpl, no non-free parts), with VideoToolbox,
# and only Apple's own libraries. Downloads and the ffmpeg build are kept in ~/Library/Caches/First Assist Release.
# The app is signed ad hoc (no paid Apple Developer account), so the .dmg includes a "How to open" note.
# Needs: git, Xcode command line tools (clang, make), curl, hdiutil, codesign. About 10 minutes the first time.
set -euo pipefail

# ---- pins ----
PY_VER="3.12.16"; PBS_TAG="20261208"
PY_URL="https://github.com/astral-sh/python-build-standalone/releases/download/$PBS_TAG/cpython-$PY_VER+$PBS_TAG-aarch64-apple-darwin-install_only.tar.gz"
PY_SHA="2489be68bae32f9537f3eea1942f975db9dde5d7b75da35e94adca97657e3c90"
NUMPY_URL="https://files.pythonhosted.org/packages/5c/f4/06db317e93dd6d618786004c1761214b113832bb77294c8513776956702a/numpy-2.5.5-cp312-cp312-macosx_11_0_arm64.whl"
NUMPY_SHA="b96e9ee49ccbdb5676359f852a4497f7a9c5df6c377d8877f5330d6fd3ff42e4"
CV_URL="https://files.pythonhosted.org/packages/53/7c/8c8097891c509d98cd128493835c95631c80be6a8f37ed9d25716c2e16f1/opencv_python_headless-5.0.0.93-cp37-abi3-macosx_13_0_arm64.whl"
CV_SHA="030ca5e0837a2963ab36ef896baa9767eb8d2b83353fb28af5a521e40dd8756f"
FF_VER="9.1"
FF_URL="https://ffmpeg.org/releases/ffmpeg-$FF_VER.tar.xz"
FF_SHA="1a4d394ae63d190a526cd052eb4415c156b5c5e2df37efab41a7de0b8fde2433"   # taken over HTTPS from ffmpeg.org, 10 Dec 2026
MIN_MACOS="13.0"    # OpenCV's wheel needs macOS 13 (Ventura) or later
FF_CONFIG=(--disable-autodetect --enable-videotoolbox --enable-audiotoolbox --enable-zlib --enable-bzlib
           --enable-static --disable-shared --disable-ffplay --disable-doc --disable-debug --disable-network
           --arch=arm64 --cc=clang
           "--extra-cflags=-mmacosx-version-min=$MIN_MACOS" "--extra-ldflags=-mmacosx-version-min=$MIN_MACOS")

REPO="$(cd "$(dirname "$0")/.." && pwd)"
REF="${1:-}"
[ -n "$REF" ] || { echo "Usage: tools/make_release.sh <tag>   (e.g. v1.19)"; exit 1; }
CACHE="${FA_RELEASE_CACHE:-$HOME/Library/Caches/First Assist Release}"
OUT="${FA_RELEASE_OUT:-$REPO/dist}"
NAME="First Assist"
[ "$(uname -m)" = "arm64" ] || { echo "Build this on an Apple silicon Mac."; exit 1; }
mkdir -p "$CACHE" "$OUT"

say() { printf '\n== %s\n' "$*"; }
fetch() {  # url sha256 -> path of the checked file in the cache
  local url="$1" sha="$2" f="$CACHE/$(basename "${1%%\?*}")"
  if [ ! -f "$f" ]; then
    echo "Downloading $(basename "$f")" >&2
    curl -fsSL --retry 3 -o "$f.part" "$url" >&2
    mv "$f.part" "$f"
  fi
  if [ "$(shasum -a 256 "$f" | cut -d' ' -f1)" != "$sha" ]; then
    rm -f "$f"; echo "Checksum mismatch for $(basename "$f"): not what was pinned. Stopped." >&2; exit 1
  fi
  echo "$f"
}

# ---- 1. the code, exactly as committed at the tag ----
SUFFIX=""
if ! git -C "$REPO" rev-parse -q --verify "refs/tags/$REF" >/dev/null; then
  [ "${FA_RELEASE_TEST:-}" = "1" ] || { echo "$REF isn't a tag. For a test build from it, set FA_RELEASE_TEST=1."; exit 1; }
  SUFFIX="-test-$(git -C "$REPO" rev-parse --short "$REF")"
fi
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
say "Code from $REF"
mkdir -p "$WORK/src"
git -C "$REPO" archive "$REF" | tar -x -C "$WORK/src"
[ -f "$WORK/src/tools/launch.sh" ] || { echo "$REF is older than the self-contained launcher (v1.19)."; exit 1; }
VERSION="$(sed -n 's/^RELEASE = "\([^"]*\)".*/\1/p' "$WORK/src/sorter/server.py")"
[ -n "$VERSION" ] || { echo "Can't read RELEASE from sorter/server.py"; exit 1; }
VERSION="$VERSION$SUFFIX"

# ---- 2. the app shell: icon, Info.plist and launcher, from the tag's own make_app.sh ----
say "App shell"
mkdir -p "$WORK/shell"
FA_APP_PORT=8765 FA_APP_LIBRARY="" bash "$WORK/src/tools/make_app.sh" "$WORK/shell" >/dev/null
APP="$WORK/shell/$NAME.app"
C="$APP/Contents"
rm -f "$C/Resources/dev.conf"
plutil -replace CFBundleIdentifier -string "io.github.shanehulbert.first-assist" "$C/Info.plist"
plutil -replace LSMinimumSystemVersion -string "$MIN_MACOS" "$C/Info.plist"
plutil -replace CFBundleShortVersionString -string "$VERSION" "$C/Info.plist"
plutil -remove LSArchitecturePriority "$C/Info.plist" 2>/dev/null || true
mkdir -p "$C/Resources/app/bin"
cp -R "$WORK/src/sorter" "$WORK/src/LICENSE" "$C/Resources/app/"
cp "$WORK/src/README.md" "$C/Resources/app/README.md"

# ---- 3. Python, NumPy, OpenCV ----
say "Python $PY_VER"
tar -xzf "$(fetch "$PY_URL" "$PY_SHA")" -C "$C/Resources"     # makes Resources/python
PYDIR="$C/Resources/python"
PY="$PYDIR/bin/python3"
STD="$PYDIR/lib/python${PY_VER%.*}"
rm -rf "$STD/test" "$STD/idlelib" "$STD/tkinter" "$STD/turtledemo" "$STD/lib2to3" "$STD/ensurepip" \
       "$PYDIR"/lib/tcl* "$PYDIR"/lib/tk* "$PYDIR"/lib/itcl* "$PYDIR"/lib/thread* "$PYDIR/include" "$PYDIR/share"
rm -f "$STD"/lib-dynload/_tkinter*.so "$PYDIR"/bin/idle* "$PYDIR"/bin/pydoc*
"$PY" -m pip install -q --no-index --no-deps --disable-pip-version-check --no-compile \
  "$(fetch "$NUMPY_URL" "$NUMPY_SHA")" "$(fetch "$CV_URL" "$CV_SHA")"
"$PY" -m pip uninstall -q -y pip
rm -f "$PYDIR"/bin/pip*
"$PY" -I -c "import cv2, numpy; assert hasattr(cv2, 'FaceDetectorYN'); print('OpenCV', cv2.__version__, '/ NumPy', numpy.__version__)"

# ---- 4. ffmpeg and ffprobe, LGPL, built from source (cached by version and settings) ----
FF_KEY="$(printf '%s ' "$FF_VER" "${FF_CONFIG[@]}" | shasum -a 256 | cut -c1-10)"
FF_OUT="$CACHE/ffmpeg-$FF_VER-$FF_KEY"
if [ ! -x "$FF_OUT/ffprobe" ]; then
  say "Building ffmpeg $FF_VER (a few minutes, once)"
  FF_SRC="$(fetch "$FF_URL" "$FF_SHA")"
  mkdir -p "$WORK/ff"
  tar -xJf "$FF_SRC" -C "$WORK/ff"
  ( cd "$WORK/ff/ffmpeg-$FF_VER"
    ./configure "${FF_CONFIG[@]}" >"$WORK/ff/configure.log" 2>&1 || { tail -30 "$WORK/ff/configure.log"; exit 1; }
    make -j"$(sysctl -n hw.ncpu)" ffmpeg ffprobe >"$WORK/ff/make.log" 2>&1 || { tail -30 "$WORK/ff/make.log"; exit 1; }
    mkdir -p "$FF_OUT.part"
    cp ffmpeg ffprobe COPYING.LGPLv2.1 "$FF_OUT.part/" )
  rm -rf "$FF_OUT"; mv "$FF_OUT.part" "$FF_OUT"
fi
say "Checking ffmpeg"
FF="$FF_OUT/ffmpeg"
"$FF" -hide_banner -buildconf | grep -q -- "--enable-gpl" && { echo "ffmpeg was built as GPL. Stopped."; exit 1; }
"$FF" -hide_banner -encoders | grep -q h264_videotoolbox || { echo "ffmpeg has no VideoToolbox encoder. Stopped."; exit 1; }
if otool -L "$FF" "$FF_OUT/ffprobe" | grep -E '/opt/homebrew|/usr/local' ; then
  echo "ffmpeg links to libraries outside macOS (above). Stopped."; exit 1
fi
cp "$FF_OUT/ffmpeg" "$FF_OUT/ffprobe" "$C/Resources/app/bin/"
cp "$FF_OUT/COPYING.LGPLv2.1" "$C/Resources/app/bin/FFMPEG-LICENSE.txt"
cat > "$C/Resources/app/bin/FFMPEG-SOURCE.txt" <<TXT
ffmpeg and ffprobe in this folder are FFmpeg $FF_VER (https://ffmpeg.org), licensed under the
GNU Lesser General Public License version 2.1 or later (FFMPEG-LICENSE.txt). They are unmodified.

Source:     $FF_URL
SHA-256:    $FF_SHA
Configured: ./configure ${FF_CONFIG[*]}
Built with Apple clang (Xcode command line tools) by tools/make_release.sh in
https://github.com/shanehulbert/first-assist. A copy of the source is attached to each release there.
TXT

# ---- 5. compile Python files now, checked by content not date (copying the app changes dates), then sign ----
say "Signing"
"$PY" -I -m compileall -q -f -j 0 --invalidation-mode unchecked-hash "$PYDIR/lib" "$C/Resources/app/sorter" >/dev/null || true
xattr -cr "$APP"
find "$C/Resources" -type f \( -perm -u+x -o -name '*.so' -o -name '*.dylib' \) -print0 |
  while IFS= read -r -d '' f; do
    if file -b "$f" | grep -q Mach-O; then codesign --force -s - "$f" 2>/dev/null; fi
  done
codesign --force -s - "$APP"
codesign --verify --deep --strict "$APP"

# ---- 6. the disk image ----
say "Disk image"
DMG_DIR="$WORK/dmg"
mkdir -p "$DMG_DIR"
mv "$APP" "$DMG_DIR/"
ln -s /Applications "$DMG_DIR/Applications"
cat > "$DMG_DIR/How to open First Assist.txt" <<'TXT'
How to open First Assist
========================

1. Drag First Assist onto the Applications folder in this window.

2. Open your Applications folder and double-click First Assist.

   First Assist is free and isn't registered with Apple, so the first time
   macOS stops it with a message like "Apple could not verify First Assist".
   That's expected. Click Done (not Move to Bin).

3. Let it open, once:

   macOS 15 (Sequoia) or later:
     Open System Settings > Privacy & Security, scroll down to
     "First Assist was blocked", click Open Anyway, enter your Mac's
     password, then click Open Anyway again.

   macOS 13 or 14:
     In Applications, Control-click (or right-click) First Assist,
     choose Open, then click Open.

   After that it opens with a normal double-click.

4. First Assist opens in your web browser at http://localhost:8765 and
   walks you through choosing where to keep its library.

To stop it, use Quit at the foot of the left-hand bar (or in Settings > App).

Needs a Mac with Apple silicon (M1 or later) and macOS 13 or later.
Help and source code: https://github.com/shanehulbert/first-assist
TXT
DMG="$OUT/First-Assist-$VERSION.dmg"
rm -f "$DMG"
hdiutil create -quiet -volname "$NAME $VERSION" -srcfolder "$DMG_DIR" -fs HFS+ -format UDZO -ov "$DMG"
say "Done"
echo "$DMG  ($(du -h "$DMG" | cut -f1 | tr -d ' '))"
echo "SHA-256 $(shasum -a 256 "$DMG" | cut -d' ' -f1)"

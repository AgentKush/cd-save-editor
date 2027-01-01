#!/usr/bin/env bash
# Builds the Mac app and a .dmg of it into dist/. Needs a Mac with an Apple
# chip (the game runs on no other) and Python 3.12 or later in a venv:
#   python3 -m venv .venv && source .venv/bin/activate
#   ./scripts/build-macos.sh
set -euo pipefail
cd "$(dirname "$0")/.."
[[ "$(uname -s)/$(uname -m)" == "Darwin/arm64" ]] || {
    echo "This needs a Mac with an Apple chip." >&2; exit 1; }
PYTHON="${PYTHON:-python3}"
NAME="Crimson Desert Save Editor"

"$PYTHON" -m pip install --quiet -e ".[dev]"
VERSION="$("$PYTHON" -c 'import cdse; print(cdse.__version__)')"
"$PYTHON" -m PyInstaller save-editor.spec --clean --noconfirm
APP="dist/$NAME.app"

# A Python made for a newer macOS makes the whole app ask for it. The game
# asks for macOS 15, so every file is set to that.
while IFS= read -r -d '' f; do
    min="$(otool -l "$f" 2>/dev/null | awk '/minos/ {print $2; exit}')"
    [[ -n "$min" && "${min%%.*}" -gt 15 ]] || continue
    sdk="$(otool -l "$f" | awk '$1 == "sdk" {print $2; exit}')"
    vtool -set-build-version macos 15.0 "${sdk:-15.0}" -replace \
        -output "$f" "$f" 2>/dev/null
done < <(find "$APP" -type f \( -name "*.so" -o -name "*.dylib" \
    -o -perm -u+x \) -print0)

# Signed without an Apple account: macOS blocks the first start, until the
# player allows it in System Settings > Privacy & Security.
codesign --force --deep --sign - "$APP"
codesign --verify "$APP"

DMG="dist/$NAME $VERSION.dmg"
rm -f "$DMG"
# macOS may still be looking at the new app, and then it is "busy"
for try in 1 2 3 4 5; do
    hdiutil create -volname "$NAME" -srcfolder "$APP" -ov -format UDZO "$DMG" \
        && break
    [ "$try" -lt 5 ] || exit 1
    sleep 10
done
echo "Made $DMG"

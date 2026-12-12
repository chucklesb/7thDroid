#!/bin/sh
# Build the working tree as a test AppImage and put it in the device's "7thDroid Canary" tile.
#
#   build_tile.sh [--serial SERIAL] LABEL
#
# LABEL names the build (e.g. keyboard.1): the version becomes <VERSION>-<LABEL>, and a "-" in it
# makes the build a "7thDroid Canary" tile, so it sits beside the release. The repo's own VERSION is
# not touched: the build runs in a staged copy of what git sees (tracked plus untracked, so
# uncommitted work is included). Stops any running DroidDeck session first, because the tile's files
# are swapped in place. Needs nix (it builds the mod loader DLL), squashfs-tools, 7z and root adb.
#
# Afterwards open the tile from Desktop (`droiddeckctl ui click --match "Open 7thDroid Canary"`);
# the version in the window's header confirms the build.
set -eu

SERIAL=${ANDROID_SERIAL:-}
if [ "${1:-}" = "--serial" ]; then SERIAL=$2; shift 2; fi
LABEL=${1:?usage: build_tile.sh [--serial SERIAL] LABEL}

here=$(cd "$(dirname "$0")" && pwd)
repo=$(cd "$here/../../.." && pwd)
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
CTL=${DROIDDECKCTL:-$HOME/dev/refs/DroidDeck/tools/droiddeckctl}

# The staging folder must be called 7thDroid-dev (stage.py only empties a folder with that name).
python3 "$here/stage.py" "$repo" "$work/7thDroid-dev"
cd "$work/7thDroid-dev"
echo "$(cat VERSION)-$LABEL" > VERSION
unset SOURCE_DATE_EPOCH
sh packaging/build-appimage.sh
image=$(ls dist/*.AppImage)

python3 "$CTL" ${SERIAL:+--serial "$SERIAL"} stop >/dev/null 2>&1 || true
python3 "$here/replace_tile.py" ${SERIAL:+--serial "$SERIAL"} "7thDroid Canary" "$image"
echo "tile now holds $(basename "$image")"

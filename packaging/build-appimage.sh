#!/bin/sh
# Builds dist/7thDroid-<version>-aarch64.AppImage: 7thDroid's scripts in a SquashFS image behind the
# AppImage type2 runtime for aarch64. Nothing else is bundled; the window runs on DroidDeck's own
# python3 and GTK 3 (lib/ui_gtk.py), so the AppImage unpacks and runs with and without proot.
# A pre-release VERSION (X.Y.Z-beta.1) builds 7thDroid-Canary-<version>-aarch64.AppImage instead.
#
# Runs on any Linux, x86_64 included. Needs curl, sha256sum, mksquashfs and unsquashfs
# (squashfs-tools), python3, and 7z (p7zip) for the second unpacking check. The mod loader comes from
# $LOADER_DLL or `nix build` (see below).
set -eu

ARCH=aarch64
# The AppImage project's static runtime. DroidDeck never runs it (it unpacks AppImages), but reads its
# ELF header to tell an ARM64 AppImage from an x86_64 one.
RUNTIME_TAG=20251108
RUNTIME_SHA256=00cbdfcf917cc6c0ff6d3347d59e0ca1f7f45a6df1a428a0d6d8a78664d87444
RUNTIME_URL=https://github.com/AppImage/type2-runtime/releases/download/$RUNTIME_TAG/runtime-$ARCH
VERSION=$(cat VERSION)

# DroidDeck installs a pre-release as a tile beside the GitHub release, so it is named "7thDroid
# Canary" and gets a red icon. DroidDeck takes a tile's icon from the largest <Icon>.png anywhere in
# the AppImage, and assets/7thdroid.png is in there too, so the red one needs a name of its own.
case $VERSION in
  *-*)
    APP_TITLE="7thDroid Canary" ICON_NAME=7thdroid-canary
    OUTNAME="7thDroid-Canary-$VERSION-$ARCH.AppImage"
    ICON="packaging/$ICON_NAME.png" ;;
  *)
    APP_TITLE=7thDroid ICON_NAME=7thdroid
    OUTNAME="7thDroid-$VERSION-$ARCH.AppImage"
    ICON="assets/$ICON_NAME.png" ;;
esac

rm -rf build
mkdir -p build/AppDir/share/7thdroid dist
APPDIR=build/AppDir

# FFNx: 7thDroid's patched build (packaging/ffnx/), made by the ffnx workflow. FFNX_BUILD_DIR is that
# build's output folder (the two zips and build.json); the fetch leaves out FFNx.pdb and writes
# version.json/NOTICE.txt beside the two variants. FFNX_DIR points at an already prepared tree instead,
# and FFNX_OFFLINE=1 reuses assets/ffnx as it is. Nothing is downloaded from upstream.
FFNX_DIR=${FFNX_DIR:-}
if [ -z "$FFNX_DIR" ]; then
  FFNX_DIR=assets/ffnx
  command -v python3 >/dev/null 2>&1 || { echo "python3 is needed to prepare FFNx." >&2; exit 1; }
  if [ "${FFNX_OFFLINE:-0}" = 1 ]; then
    python3 packaging/fetch-ffnx.py --dest "$FFNX_DIR" --offline
  elif [ -n "${FFNX_BUILD_DIR:-}" ]; then
    python3 packaging/fetch-ffnx.py --dest "$FFNX_DIR" --from-build "$FFNX_BUILD_DIR"
  else
    echo "FFNx is not available: set FFNX_BUILD_DIR to the ffnx workflow's output, FFNX_DIR to a prepared tree, or FFNX_OFFLINE=1 (docs/BUILDING.md)." >&2
    exit 1
  fi
fi
for file in "$FFNX_DIR/version.json" "$FFNX_DIR/FFNx-FF7_1998/FFNx.dll" \
            "$FFNX_DIR/FFNx-FF7_1998/FFNx_steam_api.dll" "$FFNX_DIR/FFNx-FF7_1998/FFNx.toml" \
            "$FFNX_DIR/FFNx-Steam/AF3DN.P" "$FFNX_DIR/FFNx-Steam/FFNx_steam_api.dll" \
            "$FFNX_DIR/FFNx-Steam/FFNx.toml"; do
  [ -f "$file" ] || { echo "The FFNx bundle is incomplete: $file is missing." >&2; exit 1; }
done
if find "$FFNX_DIR" -iname 'FFNx.pdb' -print -quit | grep -q .; then
  echo "FFNx.pdb must not be bundled." >&2
  exit 1
fi
ffnx_tag=$(python3 -c 'import json, sys; print(json.load(open(sys.argv[1]))["tag"])' "$FFNX_DIR/version.json") \
  || { echo "The FFNx version.json is unreadable." >&2; exit 1; }
python3 -c 'import json, sys; sys.exit(0 if json.load(open(sys.argv[1])).get("patched") is True else 1)' "$FFNX_DIR/version.json" \
  || { echo "The FFNx bundle is not 7thDroid's patched build (version.json lacks patched: true)." >&2; exit 1; }
ffnx_1998=$(sha256sum "$FFNX_DIR/FFNx-FF7_1998/FFNx.dll" | cut -d' ' -f1)
ffnx_steam=$(sha256sum "$FFNX_DIR/FFNx-Steam/AF3DN.P" | cut -d' ' -f1)
echo "FFNx: $ffnx_tag ($(du -sh "$FFNX_DIR" | cut -f1) of bundle)"
if [ "$ffnx_1998" != "$ffnx_steam" ]; then
  echo "Note: the FFNx drivers differ between variants; the image will be about 17 MB larger." >&2
fi

# The AppDir: AppRun, the tile's .desktop and icon, the scripts and FFNx.
cp -r 7thdroid.sh lib assets LICENSE README.md VERSION "$APPDIR/share/7thdroid/"
# The header shows the short commit for test builds. An explicit BUILD_COMMIT wins; a checkout's
# HEAD is marked dirty when it differs from the index.
commit=${BUILD_COMMIT:-}
if [ -z "$commit" ] && command -v git >/dev/null 2>&1 \
   && git -C "$(dirname "$0")/.." rev-parse --is-inside-work-tree >/dev/null 2>&1; then
  commit=$(git -C "$(dirname "$0")/.." rev-parse --short=7 HEAD)
  [ -z "$(git -C "$(dirname "$0")/.." status --porcelain)" ] || commit="$commit-dirty"
fi
[ -z "$commit" ] || printf '%s\n' "$commit" > "$APPDIR/share/7thdroid/BUILD_COMMIT"
case $FFNX_DIR in
  assets/ffnx|./assets/ffnx) ;;
  *)
    rm -rf "$APPDIR/share/7thdroid/assets/ffnx"
    cp -a "$FFNX_DIR" "$APPDIR/share/7thdroid/assets/ffnx" ;;
esac

# The native mod loader is a 32-bit dinput.dll that Nix builds (flake.nix); it is not in git. It is
# built from loader/ for every AppImage, so the image cannot carry a DLL older than the source. $LOADER_DLL
# is the only override. A copy left in assets/loader/ by a source checkout is not used.
if [ -n "${LOADER_DLL:-}" ]; then
  [ -f "$LOADER_DLL" ] || { echo "LOADER_DLL ($LOADER_DLL) is not a file." >&2; exit 1; }
else
  command -v nix >/dev/null 2>&1 \
    || { echo "The mod loader (dinput.dll) has to be built with Nix. Install Nix, or set LOADER_DLL to a DLL built from this source (docs/BUILDING.md)." >&2; exit 1; }
  LOADER_DLL=$(nix build path:.#dinput --no-link --print-out-paths)/dinput.dll
fi
[ "$(head -c 2 "$LOADER_DLL")" = MZ ] || { echo "$LOADER_DLL is not a Windows DLL." >&2; exit 1; }
mkdir -p "$APPDIR/share/7thdroid/assets/loader"
# assets/loader/dinput.dll may already have been copied from a source checkout, read-only.
rm -f "$APPDIR/share/7thdroid/assets/loader/dinput.dll"
cp "$LOADER_DLL" "$APPDIR/share/7thdroid/assets/loader/dinput.dll"
find "$APPDIR" -name __pycache__ -type d -prune -exec rm -rf {} +
cp packaging/AppRun "$APPDIR/AppRun"
sed -e "s/^Name=.*/Name=$APP_TITLE/" -e "s/^Icon=.*/Icon=$ICON_NAME/" packaging/7thDroid.desktop > "$APPDIR/7thDroid.desktop"
case $VERSION in
  *-*) sed -i 's/^Comment=.*/Comment=Testing build of 7thDroid, a FINAL FANTASY VII mod manager for DroidDeck/' "$APPDIR/7thDroid.desktop" ;;
esac
cp "$ICON" "$APPDIR/$ICON_NAME.png"
cp "$ICON" "$APPDIR/.DirIcon"
find "$APPDIR" -type d -exec chmod 755 {} +
find "$APPDIR" -type f -exec chmod 644 {} +
chmod 755 "$APPDIR/AppRun" "$APPDIR/share/7thdroid/7thdroid.sh"

# What DroidDeck can't unpack or run without proot must never come back: hard links (Android refuses
# them to apps) and programs of our own (the bundled zenity's glibc was killed by Android's seccomp).
links=$(find "$APPDIR" -type f -links +1)
[ -z "$links" ] || { printf 'Hard links in the AppDir:\n%s\n' "$links" >&2; exit 1; }
# One Python process reads every file's first bytes; a shell per file took seconds on WSL.
elves=$(python3 -c 'import os, sys
for folder, _, names in os.walk(sys.argv[1]):
    for name in names:
        path = os.path.join(folder, name)
        if os.path.islink(path):
            continue
        with open(path, "rb") as f:
            if f.read(4) == b"\x7fELF":
                print(path)' "$APPDIR")
[ -z "$elves" ] || { printf 'Programs in the AppDir:\n%s\n' "$elves" >&2; exit 1; }

# The image: fixed owner and times, so the same sources give the same bytes.
epoch=${SOURCE_DATE_EPOCH:-$(git log -1 --format=%ct 2>/dev/null || echo 0)}
# mksquashfs refuses its time options while the variable is set, as it is inside `nix develop`.
unset SOURCE_DATE_EPOCH
mksquashfs "$APPDIR" build/image.sqfs -root-owned -noappend -no-xattrs -comp gzip \
  -all-time "$epoch" -mkfs-time "$epoch" -quiet
curl -fsSL --retry 4 -o build/runtime "$RUNTIME_URL"
echo "$RUNTIME_SHA256  build/runtime" | sha256sum -c - >/dev/null \
  || { echo "The runtime from $RUNTIME_URL doesn't have the pinned SHA-256." >&2; exit 1; }
cat build/runtime build/image.sqfs > "dist/$OUTNAME"
chmod 755 "dist/$OUTNAME"
cp "$FFNX_DIR/version.json" dist/FFNx-version.json

# Smoke test: unpack it as DroidDeck does when its own runtime can't (always, without proot):
# unsquashfs at the end of the ELF runtime, and 7-Zip.
offset=$(python3 - "dist/$OUTNAME" <<'EOF'
import struct, sys
with open(sys.argv[1], "rb") as f:
    head = f.read(64)
shoff = struct.unpack_from("<Q", head, 0x28)[0]
shentsize, shnum = struct.unpack_from("<HH", head, 0x3A)
print(shoff + shentsize * shnum)
EOF
)
unsquashfs -q -n -no-xattrs -o "$offset" -d build/check "dist/$OUTNAME" >/dev/null
root=build/check
head -n 1 "$root/AppRun" | grep -qx '#!/bin/bash' || { echo "AppRun isn't a bash script" >&2; exit 1; }
[ -x "$root/AppRun" ] || { echo "AppRun isn't executable" >&2; exit 1; }
# The tile's name and icon, found the way DroidDeck finds them.
grep -qx "Name=$APP_TITLE" "$root"/*.desktop || { echo "the AppImage is not named $APP_TITLE" >&2; exit 1; }
find "$root" -maxdepth 8 -name "$ICON_NAME.png" | grep -q . || { echo "no $ICON_NAME.png in the AppImage" >&2; exit 1; }
[ -z "$(find "$root" -type f -links +1)" ] || { echo "the image has hard links" >&2; exit 1; }
[ -s "$root/share/7thdroid/assets/loader/dinput.dll" ] || { echo "the mod loader is not in the AppImage" >&2; exit 1; }
[ -s "$root/share/7thdroid/assets/ffnx/FFNx-FF7_1998/FFNx.dll" ] \
  || { echo "the 1998 FFNx bundle is not in the AppImage" >&2; exit 1; }
[ -s "$root/share/7thdroid/assets/ffnx/FFNx-Steam/AF3DN.P" ] \
  || { echo "the Steam FFNx bundle is not in the AppImage" >&2; exit 1; }
[ -s "$root/share/7thdroid/assets/ffnx/NOTICE.txt" ] \
  || { echo "the FFNx notice is not in the AppImage" >&2; exit 1; }
[ -z "$(find "$root/share/7thdroid/assets/ffnx" -iname 'FFNx.pdb' -print -quit)" ] \
  || { echo "FFNx.pdb is in the AppImage" >&2; exit 1; }
bash "$root/share/7thdroid/7thdroid.sh" --help >/dev/null
python3 -c 'import ast, sys
for path in sys.argv[1:]:
    ast.parse(open(path, encoding="utf-8").read(), path)' "$root"/share/7thdroid/lib/*.py
if command -v 7z >/dev/null 2>&1; then
  if 7z x -tSquashFS -y -obuild/check-7z "dist/$OUTNAME" >/dev/null 2>&1 && [ -f build/check-7z/AppRun ]; then
    echo "7-Zip unpacks it too."
  else
    echo "Note: 7-Zip can't unpack it (DroidDeck tries unsquashfs first, which can)." >&2
  fi
fi
size=$(wc -c < "dist/$OUTNAME" | tr -d ' ')
echo "Built dist/$OUTNAME ($size bytes)"
if [ "$size" -gt 41943040 ]; then
  echo "Note: the AppImage is larger than 40 MB; check whether the FFNx debug symbols slipped in." >&2
fi

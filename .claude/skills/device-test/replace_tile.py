#!/usr/bin/env python3
"""Replace an installed DroidDeck AppImage tile with a new build, over adb and root, without the UI.

    replace_tile.py --serial SERIAL "7thDroid Canary" dist/7thDroid-Canary-X-aarch64.AppImage

DroidDeck keeps each AppImage tile as plain files in its rootfs, `opt/appimages/user/<id>/`: the
unpacked image in `app/` next to the tile's `name`, `icon.png` and `comment`. Its own update does the
same as this script (AppImageManager.replace): unpack the image, then swap `app/`. The tile keeps its
id, name and icon, so the Desktop page needs no clicks. Stop the session first (`droiddeckctl stop`).

The AppImage is unpacked here with unsquashfs (the squashfs starts after the ELF runtime), copied to
the device as a tar, put in place with the owner and SELinux label of the tile's own folder, and swapped
in. A failure before the swap leaves the old `app/` alone. Needs root (su) on the device.
"""

import argparse
import os
import shlex
import struct
import subprocess
import sys
import tempfile

ROOTFS = "/data/data/com.droiddeck.launcher/files/linuxfs"
TILES = ROOTFS + "/opt/appimages/user"


def adb(serial, *args, check=True):
    command = ["adb"] + (["-s", serial] if serial else []) + list(args)
    done = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    if check and done.returncode:
        sys.exit("%s failed:\n%s" % (" ".join(command), done.stdout))
    return done.stdout


def root(serial, script):
    return adb(serial, "shell", "su -c %s" % shlex.quote(script))


def squashfs_offset(path):
    """Where the squashfs starts: just past the ELF runtime's section headers."""
    with open(path, "rb") as f:
        head = f.read(64)
    if head[:4] != b"\x7fELF" or head[4] != 2:
        sys.exit("%s is not a 64-bit ELF AppImage" % path)
    shoff, shentsize, shnum = struct.unpack_from("<Q", head, 40)[0], *struct.unpack_from("<HH", head, 58)
    return shoff + shentsize * shnum


def find_tile(serial, name):
    """The folder under TILES whose `name` file says NAME."""
    names = root(serial, "for d in %s/*/; do echo \"$d|$(cat $d/name)\"; done" % TILES)
    found = [line.split("|", 1)[0].rstrip("/") for line in names.splitlines()
             if line.endswith("|" + name)]
    if len(found) != 1:
        sys.exit("expected one tile named %r, found %d:\n%s" % (name, len(found), names))
    return found[0]


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--serial")
    parser.add_argument("name", help="the tile's name, e.g. '7thDroid Canary'")
    parser.add_argument("appimage")
    args = parser.parse_args()

    tile = find_tile(args.serial, args.name)
    print("tile:", tile)
    with tempfile.TemporaryDirectory() as work:
        tree = os.path.join(work, "app")
        subprocess.run(["unsquashfs", "-q", "-o", str(squashfs_offset(args.appimage)), "-d", tree,
                        args.appimage], check=True, stdout=subprocess.DEVNULL)
        archive = os.path.join(work, "app.tar")
        subprocess.run(["tar", "-cf", archive, "-C", tree, "."], check=True)
        adb(args.serial, "push", archive, "/data/local/tmp/tile-app.tar")
    # The label looks like "u:object_r:app_data_file:s0:c225,c256,c512,c768": copy the folder's own.
    root(args.serial, "set -e; T=%(t)s; rm -rf $T/app.new; mkdir $T/app.new; "
         "tar -xf /data/local/tmp/tile-app.tar -C $T/app.new; rm /data/local/tmp/tile-app.tar; "
         "OWNER=$(stat -c %%u:%%g $T); LABEL=$(ls -dZ $T | awk '{print $1}'); "
         "chown -R $OWNER $T/app.new; chcon -R $LABEL $T/app.new; test -x $T/app.new/AppRun; "
         "mv $T/app $T/app.old; mv $T/app.new $T/app; rm -rf $T/app.old" % {"t": shlex.quote(tile)})
    print(root(args.serial, "ls -la %s/app | head -8" % shlex.quote(tile)))
    print("replaced:", args.name)


if __name__ == "__main__":
    main()

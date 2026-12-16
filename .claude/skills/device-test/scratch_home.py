#!/usr/bin/env python3
"""Build the scratch home for driving the app window on the device: no real install is touched.

    python scratch_home.py <repo> <dest> [preview-file]

DEST must be a folder named 7thdroid-g1; it is emptied first. Push it with
`adb push DEST /sdcard/Download/`. It holds a fake prefix with twelve mods (every third inactive,
Mod 01 with a preview picture), install.env pointing at it, prefs that skip first-run setup, and a
cached catalog with one mod. A PREVIEW-FILE (an animated GIF, say) replaces Mod 01's picture. The
window tests build the same profile (tests/test_ui_nav.py), so the two give the same pages.

Needs GTK 3 for Python only because it imports the window tests' fixture.
"""

import json
import os
import shutil
import sys

GUEST = "/root/Storage/Download/7thdroid-g1"


def main():
    if len(sys.argv) not in (3, 4):
        sys.exit(__doc__)
    repo, dest = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2])
    preview = (os.path.abspath(sys.argv[3]) if len(sys.argv) == 4
               else os.path.join(repo, "assets", "7thdroid.png"))
    preview_name = "preview" + os.path.splitext(preview)[1]
    if os.path.basename(dest) != "7thdroid-g1":
        sys.exit(f"refusing: {dest} is not a folder named 7thdroid-g1")
    shutil.rmtree(dest, ignore_errors=True)
    sys.path[:0] = [os.path.join(repo, "tests"), os.path.join(repo, "lib")]
    import test_ui_nav as fixture
    from manager import catalog_store, paths, prefs
    if not fixture.GTK:
        sys.exit("needs GTK 3 for Python and a display (run it under xvfb-run)")
    # Only after GTK started, so its font cache stays in the build host's own cache folder.
    for name in ("data", "config", "cache", "state"):
        os.environ["XDG_%s_HOME" % name.upper()] = os.path.join(dest, name)

    compatdata = fixture.build_prefix(dest)
    folder = os.path.join(compatdata, "pfx", "drive_c", "mods", "m01")
    with open(os.path.join(folder, "mod.xml"), encoding="utf-8") as f:
        text = f.read()
    with open(os.path.join(folder, "mod.xml"), "w", encoding="utf-8") as f:
        f.write(text.replace("</ModInfo>", "<PreviewFile>%s</PreviewFile></ModInfo>" % preview_name))
    shutil.copy(preview, os.path.join(folder, preview_name))

    os.makedirs(os.path.join(dest, "data", "7thdroid"))
    with open(os.path.join(dest, "data", "7thdroid", "install.env"), "w", encoding="utf-8") as f:
        f.write("COMPATDATA=%s/compatdata/123\nFF7_VERSION=1998\nSOURCE_KIND=folder\n" % GUEST)
    prefs.Prefs().set("setup_later", True)

    cache = os.path.join(paths.cache_dir(), "catalogs")
    os.makedirs(cache)
    with open(os.path.join(cache, "a.xml"), "w", encoding="utf-8") as f:
        f.write(fixture.CATALOG.replace(
            "<PreviewImage>https://example.com/preview.png</PreviewImage>", ""))
    with open(os.path.join(cache, "index.json"), "w", encoding="utf-8") as f:
        json.dump({"version": catalog_store.INDEX_VERSION,
                   "sources": [{"file": "a.xml", "name": "Example"}]}, f)
    print(dest)


if __name__ == "__main__":
    main()

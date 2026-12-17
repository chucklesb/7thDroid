#!/usr/bin/env python3
"""Build the scratch home for driving the app window on the device: no real install is touched.

    python scratch_home.py [--history] <repo> <dest> [preview-file]

DEST must be a folder named 7thdroid-g1; it is emptied first. Push it with
`adb push DEST /sdcard/Download/`. It holds a fake prefix with twelve mods (every third inactive,
Mod 01 with a preview picture), install.env pointing at it, prefs that skip first-run setup, and a
cached catalog with one mod, dated so the app does not refresh it (rebuild a home older than a few
hours). There is no FFNx, so Play shows the Finish setup row the scenarios pass. --history adds what nav-history.json walks through: Mod 01 in the
catalog too, and a paused download of the catalog's example mod. A PREVIEW-FILE (an animated GIF, say) replaces Mod 01's picture. The
window tests build the same profile (tests/test_ui_nav.py), so the two give the same pages.

Needs GTK 3 for Python only because it imports the window tests' fixture.
"""

import json
import os
import shutil
import sys
import time

GUEST = "/root/Storage/Download/7thdroid-g1"
EXAMPLE_ID = "8db9ba1a-99ec-4d07-9341-8f87e4ab07e7"


def main():
    argv = [arg for arg in sys.argv if arg != "--history"]
    history = len(argv) != len(sys.argv)
    if len(argv) not in (3, 4):
        sys.exit(__doc__)
    repo, dest = os.path.abspath(argv[1]), os.path.abspath(argv[2])
    preview = (os.path.abspath(argv[3]) if len(argv) == 4
               else os.path.join(repo, "assets", "7thdroid.png"))
    preview_name = "preview" + os.path.splitext(preview)[1]
    if os.path.basename(dest) != "7thdroid-g1":
        sys.exit(f"refusing: {dest} is not a folder named 7thdroid-g1")
    shutil.rmtree(dest, ignore_errors=True)
    sys.path[:0] = [os.path.join(repo, "tests"), os.path.join(repo, "lib")]
    import test_ui_nav as fixture
    from manager import catalog_store, dlqueue, paths, prefs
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
        catalog = fixture.CATALOG.replace(
            "<PreviewImage>https://example.com/preview.png</PreviewImage>", "")
        if history:
            first, last = catalog.index("    <Mod>"), catalog.index("  </Mods>")
            mod = (catalog[first:last].replace(EXAMPLE_ID, "m01")
                   .replace("<Name>Example Mod</Name>", "<Name>Mod 01</Name>"))
            catalog = catalog[:last] + mod + catalog[last:]
        f.write(catalog)
    if history:
        queue = dlqueue.Queue(os.path.join(compatdata, "pfx", "drive_c", "mods"))
        item, _added = queue.add(EXAMPLE_ID, "Example Mod", "1", "full", "example.iro")
        queue.pause(item.id)
    with open(os.path.join(cache, "index.json"), "w", encoding="utf-8") as f:
        json.dump({"version": catalog_store.INDEX_VERSION,
                   "sources": [{"file": "a.xml", "name": "Example",
                                "url": "iros://Url/https$example.com/a.xml",
                                # half a day back: fresh whichever time zone the device is in
                                "last_success": time.strftime(
                                    catalog_store.TIME_FORMAT,
                                    time.localtime(time.time() - 12 * 3600))}]}, f)
    print(dest)


if __name__ == "__main__":
    main()

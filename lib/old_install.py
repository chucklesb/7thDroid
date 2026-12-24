#!/usr/bin/env python3
"""Move what a 7thDroid 0.2.0 install keeps in `C:\\7th Heaven` to `C:\\7thDroid`.

    old_install.py COMPATDATA

0.2.0 ran 7th Heaven itself, so the mods, profiles and settings are in 7th Heaven's folder. 7thDroid
reads the same files, from a folder of its own.

- Without a `C:\\7thDroid`, the folder is renamed.
- With one that has no mod library yet (the new version was installed over the old one before this
  existed), the mods, library and profiles are moved into it. What it already has is kept.
- Otherwise nothing changes: the player has mods in the new folder.

An interruption at any point is finished by the next run. Prints a line for each thing done.
"""
import os
import re
import sys

# `python3 -I` leaves the script's folder out of sys.path.
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from manager import paths  # noqa: E402

OLD = "7th Heaven"
NEW = paths.WORKSHOP_FOLDER
# "C:\7th Heaven" (any drive letter, either slash) at the start of a path.
_OLD_PATH = re.compile(rb"(?i)([a-z]:[\\/])" + re.escape(OLD.encode()) + rb"(?=[\\/<])")


def rewrite_settings(path):
    """Name the new folder in settings.xml, byte for byte otherwise (.NET writes a BOM and CRLF)."""
    with open(path, "rb") as f:
        raw = f.read()
    changed = _OLD_PATH.sub(lambda match: match.group(1) + NEW.encode(), raw)
    if changed != raw:
        with open(path + ".7thdroid", "wb") as f:
            f.write(changed)
        os.replace(path + ".7thdroid", path)


def move_missing(old, new):
    """Move into NEW what it lacks, folder by folder."""
    if not os.path.lexists(new):
        os.makedirs(os.path.dirname(new), exist_ok=True)
        os.rename(old, new)
    elif os.path.isdir(old) and os.path.isdir(new):
        for name in sorted(os.listdir(old)):
            move_missing(os.path.join(old, name), os.path.join(new, name))


def convert(compatdata):
    """Returns the lines describing what was done; none when there was nothing to do."""
    drive = paths.drive_c(compatdata)
    old, new = os.path.join(drive, OLD), os.path.join(drive, NEW)
    old_workshop, new_workshop = os.path.join(old, "7thWorkshop"), os.path.join(new, "7thWorkshop")
    settings = os.path.join(old_workshop, "settings.xml")
    if not os.path.isfile(settings):
        return []
    if not os.path.lexists(new):
        # The settings first: once the folder has its new name, nothing would look at them again.
        rewrite_settings(settings)
        os.rename(old, new)
        return ["Moved the mods, profiles and settings from C:\\%s to C:\\%s." % (OLD, NEW)]
    library = os.path.join(old_workshop, "library.xml")
    if not os.path.isfile(library) or os.path.exists(os.path.join(new_workshop, "library.xml")):
        return []
    rewrite_settings(settings)
    # The library last: it is what says the move is complete.
    for name in ("mods", os.path.join("7thWorkshop", "profiles"),
                 os.path.join("7thWorkshop", "settings.xml"), os.path.join("7thWorkshop", "library.xml")):
        if os.path.lexists(os.path.join(old, name)):
            move_missing(os.path.join(old, name), os.path.join(new, name))
    return ["Moved the mods and profiles from C:\\%s to C:\\%s." % (OLD, NEW)]


def main(argv):
    if len(argv) != 1:
        print(__doc__, file=sys.stderr)
        return 2
    for line in convert(argv[0]):
        print(line)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

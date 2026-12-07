#!/usr/bin/env python3
"""The registry values FINAL FANTASY VII's 1998 release needs, written without running Wine.

7th Heaven applies these to the prefix before a 1998 launch (`GameLauncher.SetRegistryValues`):
the game paths and full-install flag, FFNx as the graphics driver, and the default sound, MIDI and
volume settings. On a 64-bit prefix the 32-bit game's keys live under `Wow6432Node`, and the same
values are mirrored into the VirtualStore because an unprivileged game may read them from there.

    game_registry.py check COMPATDATA     exit 0 when this is a 1998 install
    game_registry.py values COMPATDATA    print the planned writes as JSON
    game_registry.py apply COMPATDATA     write them into pfx/user.reg and pfx/system.reg

`apply` expects the prefix to be idle: Wine rewrites the registry files when its last process exits.
"""
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import regedit  # noqa: E402
from manager import paths, workshop  # noqa: E402

GAME_KEY = r"Software\Wow6432Node\Square Soft, Inc.\Final Fantasy VII"
VIRTUAL_KEY = (r"Software\Classes\VirtualStore\MACHINE\SOFTWARE\Wow6432Node"
               r"\Square Soft, Inc.\Final Fantasy VII")
APP_PATHS_KEY = (r"Software\Wow6432Node\Microsoft\Windows\CurrentVersion"
                 r"\App Paths\FF7app.exe")
GRAPHICS = "1.00\\Graphics"
MIDI = "1.00\\MIDI"
SOUND = "1.00\\Sound"
EMPTY_GUID = "hex:" + ("00" * 16)
SOUND_GUID = EMPTY_GUID


def _shop(compatdata):
    try:
        return workshop.Workshop(compatdata).load()
    except workshop.WorkshopError:
        return None


def is_1998(shop):
    return shop is not None and shop.settings.ff7_version == "Original98"


def game_folder(shop):
    settings = shop.settings
    exe = paths.windows_to_linux(settings.ff7_exe, shop.drive_c)
    return os.path.dirname(exe) if exe else None


def cd_drives(compatdata):
    """The CD drives in the prefix's `Software\\\\Wine\\\\Drives` key, e.g. `e:`."""
    path = os.path.join(compatdata, "pfx", "system.reg")
    try:
        with open(path, encoding="utf-8", errors="surrogateescape") as f:
            text = f.read()
    except OSError:
        return []
    drives = []
    inside = False
    for line in text.split("\n"):
        header = regedit.HEADER.match(line)
        if header:
            inside = regedit.unescape(header.group(1)).lower() == r"software\wine\drives"
            continue
        if inside:
            match = re.match(r'^"([a-z]:)"="cdrom"\s*$', line, re.IGNORECASE)
            if match:
                drives.append(match.group(1).lower())
    return drives


def plan(shop, drives=()):
    """The (file kind, key, name, value) writes for this 1998 install, or None."""
    if not is_1998(shop):
        return None
    folder = game_folder(shop)
    if not folder:
        raise SystemExit("game_registry.py: FF7Exe is not on a drive of this prefix")
    install = paths.linux_to_windows(folder, shop.drive_c)
    if not install.endswith("\\"):
        install += "\\"
    data = install + "data\\"
    movies = install + "data\\movies\\"
    app_path = install.rstrip("\\")

    system = [
        (GAME_KEY, "AppPath", "str:" + install),
        (GAME_KEY, "DataPath", "str:" + data),
        (GAME_KEY, "MoviePath", "str:" + movies),
        (GAME_KEY, "DiskNo", "dword:0"),
        (GAME_KEY, "FullInstall", "dword:1"),
        (GAME_KEY + "\\" + GRAPHICS, "Driver", "dword:3"),
        (GAME_KEY + "\\" + GRAPHICS, "DriverPath", "str:FFNx.dll"),
        (GAME_KEY + "\\" + GRAPHICS, "Mode", "dword:2"),
        (GAME_KEY + "\\" + GRAPHICS, "Options", "dword:0"),
        (GAME_KEY + "\\" + GRAPHICS, "DD_GUID", EMPTY_GUID),
        (GAME_KEY + "\\" + MIDI, "MIDI_DeviceID", "dword:0"),
        (GAME_KEY + "\\" + MIDI, "MIDI_data", "str:GENERAL_MIDI"),
        (GAME_KEY + "\\" + MIDI, "Options", "dword:1"),
        (GAME_KEY + "\\" + MIDI, "MusicVolume", "dword:100"),
        (GAME_KEY + "\\" + SOUND, "Sound_GUID", SOUND_GUID),
        (GAME_KEY + "\\" + SOUND, "Options", "dword:0"),
        (GAME_KEY + "\\" + SOUND, "SFXVolume", "dword:100"),
        (APP_PATHS_KEY, "Path", "str:" + app_path),
    ]
    if drives:
        system.insert(3, (GAME_KEY, "DataDrive", "str:%s" % drives[0]))

    user = []
    for key, name, value in system:
        if key == APP_PATHS_KEY:
            continue
        user.append((VIRTUAL_KEY + key[len(GAME_KEY):], name, value))
    return {"system": system, "user": user}


def apply_plan(compatdata, writes):
    """Write each file's values, using regedit's section and value handling."""
    prefix = os.path.join(compatdata, "pfx")
    for kind, path in (("user", os.path.join(prefix, "user.reg")),
                       ("system", os.path.join(prefix, "system.reg"))):
        operations = writes.get(kind) or []
        if not operations or not os.path.isfile(path):
            continue
        with open(path, encoding="utf-8", errors="surrogateescape") as f:
            text = f.read()
        if not text.startswith("WINE REGISTRY"):
            raise SystemExit("game_registry.py: %s is not a Wine registry file" % path)
        lines = text.split("\n")
        if lines and lines[-1] == "":
            lines.pop()
        for key, name, value in operations:
            regedit.set_value(lines, key, name, value)
        temporary = path + ".%s.tmp" % os.getpid()
        with open(temporary, "w", encoding="utf-8", errors="surrogateescape") as f:
            f.write("\n".join(lines) + "\n")
        os.replace(temporary, path)
    return {kind: len(values) for kind, values in writes.items() if values}


def main(argv):
    if len(argv) != 2 or argv[0] not in ("check", "values", "apply"):
        print(__doc__, file=sys.stderr)
        return 2
    command, compatdata = argv
    shop = _shop(compatdata)
    if command == "check":
        return 0 if is_1998(shop) else 1
    writes = plan(shop, cd_drives(compatdata)) if is_1998(shop) else None
    if writes is None:
        print("not-1998")
        return 0
    if command == "values":
        print(json.dumps(writes, sort_keys=True))
        return 0
    counts = apply_plan(compatdata, writes)
    print("applied %d system and %d user values" % (counts.get("system", 0),
                                                    counts.get("user", 0)))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

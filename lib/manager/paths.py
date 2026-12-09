"""Where 7thDroid's manager finds things: XDG folders, its workshop, and drive paths.

Paths in the settings XML are Windows paths in the prefix (`C:\\7thDroid\\mods`, the game's
`ff7_en.exe` on `Z:`); the manager reads and writes the same files from Linux, so it needs both
translations. Earlier versions used `C:\\7th Heaven`; `lib/migrate.py` moves such an install.
"""

import os
import re

APP_ID = "7thdroid"

# The folder inside the prefix that holds the workshop, mods and resources. Earlier versions called
# it "7th Heaven"; lib/migrate.py moves the folder and rewrites its stored paths.
WORKSHOP_FOLDER = "7thDroid"
LEGACY_WORKSHOP_FOLDER = "7th Heaven"


def _xdg(variable, default):
    return os.environ.get(variable) or os.path.expanduser(default)


def state_dir():
    return os.path.join(_xdg("XDG_STATE_HOME", "~/.local/state"), APP_ID)


def data_dir():
    return os.path.join(_xdg("XDG_DATA_HOME", "~/.local/share"), APP_ID)


def cache_dir():
    return os.path.join(_xdg("XDG_CACHE_HOME", "~/.cache"), APP_ID)


def drive_c(compatdata):
    return os.path.join(compatdata, "pfx", "drive_c")


def workshop_folder(compatdata):
    """The prefix folder holding the workshop, mods and resources (`C:\\7thDroid`)."""
    return os.path.join(drive_c(compatdata), WORKSHOP_FOLDER)


def workshop_dir(compatdata):
    return os.path.join(workshop_folder(compatdata), "7thWorkshop")


def settings_path(compatdata):
    return os.path.join(workshop_dir(compatdata), "settings.xml")


def library_path(compatdata):
    return os.path.join(workshop_dir(compatdata), "library.xml")


def profiles_dir(compatdata):
    return os.path.join(workshop_dir(compatdata), "profiles")


def profile_path(compatdata, name):
    return os.path.join(profiles_dir(compatdata), name + ".xml")


_WINDOWS_PATH = re.compile(r"^([A-Za-z]):[\\/](.*)$")


def windows_to_linux(path, drive_c_path):
    """`C:\\7thDroid\\mods` -> the prefix's Linux folder; `Z:\\home\\...` -> `/home/...`.

    Other drive letters go through the prefix's dosdevices links, like Wine resolves them.
    """
    if not path:
        return None
    match = _WINDOWS_PATH.match(path.strip())
    if not match:
        return None
    letter, rest = match.group(1).lower(), match.group(2)
    if letter == "c":
        root = drive_c_path
    elif letter == "z":
        root = "/"
    else:
        link = os.path.join(os.path.dirname(drive_c_path), "dosdevices", letter + ":")
        root = os.path.realpath(link) if os.path.exists(link) else None
    if root is None:
        return None
    return os.path.join(root, *[part for part in rest.replace("\\", "/").split("/") if part])


def linux_to_windows(path, drive_c_path):
    """A Linux path as the prefix sees it: C: inside drive_c, Z: everywhere else."""
    path = os.path.abspath(path)
    drive_c_path = os.path.abspath(drive_c_path)
    if path == drive_c_path:
        return "C:\\"
    prefix = drive_c_path.rstrip("/") + "/"
    if path.startswith(prefix):
        return "C:\\" + path[len(prefix):].replace("/", "\\")
    return "Z:" + path.replace("/", "\\")


def game_folder(ff7_exe, drive_c_path):
    """The folder 7th Heaven runs FF7 from: FF7Exe's, or ff7/workingdir in it.

    The 2026 and GOG releases' FFVII.exe is a launcher; 7th Heaven points FF7Exe at
    ff7/workingdir/ff7_en.exe after the first Play. Before that, FFNx and 7th Heaven write
    into ff7/workingdir when it exists.
    """
    exe = windows_to_linux(ff7_exe, drive_c_path) if ff7_exe else None
    if not exe:
        return None
    folder = os.path.dirname(exe)
    working = os.path.join(folder, "ff7", "workingdir")
    return working if os.path.isdir(working) else folder

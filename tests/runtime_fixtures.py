"""Shared inputs for the runtime-profile and launch tests."""

import os
import shutil
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIB = os.path.join(REPO, "lib")
sys.path.insert(0, LIB)

from manager import nrbf, paths, runtime  # noqa: E402

FIXTURES = os.path.join(REPO, "tests", "fixtures", "runtime-profile")
GOLDEN = os.path.join(FIXTURES, "golden-folder-iro.bin")


def load_golden():
    with open(GOLDEN, "rb") as f:
        return f.read()


def golden_profile():
    return runtime.decode_profile(nrbf.loads(load_golden()))


def make_prefix(root, golden):
    """Recreate the capture's scratch prefix and return its compatdata path."""
    compatdata = os.path.join(root, "compatdata")
    drive_c = os.path.join(compatdata, "pfx", "drive_c")
    workshop_dir = os.path.join(drive_c, "7th Heaven", "7thWorkshop")
    profiles = os.path.join(workshop_dir, "profiles")
    os.makedirs(profiles)
    shutil.copy2(os.path.join(FIXTURES, "settings.xml"),
                 os.path.join(workshop_dir, "settings.xml"))
    shutil.copy2(os.path.join(FIXTURES, "library.xml"),
                 os.path.join(workshop_dir, "library.xml"))
    shutil.copy2(os.path.join(FIXTURES, "profile.xml"),
                 os.path.join(profiles, "Default.xml"))

    mods = os.path.join(drive_c, "7thdroid-m2-mods")
    shutil.copytree(os.path.join(FIXTURES, "mods", "M2 Golden Folder"),
                    os.path.join(mods, "M2 Golden Folder"))
    shutil.copy2(os.path.join(FIXTURES, "mods", "M2 Golden IRO.iro"),
                 os.path.join(mods, "M2 Golden IRO.iro"))

    for windows_path in golden.game_files:
        linux_path = paths.windows_to_linux(windows_path, drive_c)
        os.makedirs(os.path.dirname(linux_path), exist_ok=True)
        with open(linux_path, "wb"):
            pass

    seventh = os.path.join(drive_c, "7th Heaven")
    for name in ("AppProxy.runtimeconfig.json", "AppProxy.dll", "SharpCompress.dll",
                 "AppWrapper.dll", "AppLoader.dll", "AppLoader.pdb", "nethost.dll",
                 "System.Runtime.Serialization.Formatters.dll"):
        with open(os.path.join(seventh, name), "wb"):
            pass
    return compatdata

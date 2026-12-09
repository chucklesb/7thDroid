"""Shared inputs for the runtime-profile and launch tests."""

import ast
import os
import shutil
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIB = os.path.join(REPO, "lib")
sys.path.insert(0, LIB)

from manager import paths, runtime  # noqa: E402

FIXTURES = os.path.join(REPO, "tests", "fixtures", "runtime-profile")
GOLDEN = os.path.join(FIXTURES, "golden-folder-iro.txt")


def golden_text():
    """`runtime.canonical_text` of the profile 7th Heaven wrote for the capture's inputs."""
    with open(GOLDEN, encoding="utf-8") as f:
        return f.read()


def golden_header():
    """The golden's paths and game files, which are what the fake prefix is made from."""
    profile = runtime.RuntimeProfile()
    section = None
    for line in golden_text().splitlines():
        stripped = line.strip()
        if stripped.endswith(":") and not line.startswith("    "):
            section = stripped[:-1]
        elif line.startswith("  ") and not line.startswith("    "):
            section = None
            name, _, value = stripped.partition(": ")
            if name in ("mod_path", "ff7_path"):
                setattr(profile, name, ast.literal_eval(value))
        elif section == "game_files" and line.startswith("    "):
            profile.game_files.append(ast.literal_eval(stripped))
    return profile


def golden_profile():
    """The profile the builder makes for the capture's inputs (a fresh object on every call)."""
    import tempfile

    from manager import workshop
    with tempfile.TemporaryDirectory(prefix="7thdroid-golden-") as root:
        compatdata = make_prefix(root, golden_header())
        return runtime.build_runtime_profile(workshop.Workshop(compatdata).load())


def make_prefix(root, golden):
    """Recreate the capture's scratch prefix and return its compatdata path.

    GOLDEN is a profile whose `game_files` the fake game folder holds (`golden_header()`)."""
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
    return compatdata

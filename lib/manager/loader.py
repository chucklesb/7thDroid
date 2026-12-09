"""Which mod loader 7thDroid starts the game with.

The native loader is a single `dinput.dll` of our own that reads a text profile
(`loader_profile`). The legacy loader is 7th Heaven's AppWrapper chain with its
BinaryFormatter profile. The native loader is the default; `SEVENTHDROID_LOADER=legacy` picks the
legacy one, which stays until the native loader has been in use for a release.
"""

import os

NATIVE = "native"
LEGACY = "legacy"
DEFAULT = NATIVE


def mode():
    value = os.environ.get("SEVENTHDROID_LOADER", "").strip().lower()
    if value in (NATIVE, LEGACY):
        return value
    return DEFAULT


def is_native():
    return mode() == NATIVE


def assemblies_message(name, files):
    """Why a mod that declares `LoadAssembly` cannot run."""
    return ("%s needs .NET code (%s), which 7thDroid's mod loader does not support, so it "
            "cannot be used." % (name, ", ".join(files)))


def programs_message(name):
    """What a mod's `LoadPrograms` means for the user."""
    return ("%s asks for helper programs to be started with the game. 7thDroid does not start "
            "them, so the mod may not work fully." % name)

"""What 7thDroid's own mod loader cannot do, in words for the user.

The loader is a single `dinput.dll` that reads a text profile (`loader_profile`). It runs native
code mods (`LoadLibrary`) but not managed .NET ones (`LoadAssembly`), and it does not start the
helper programs a mod may declare (`LoadPrograms`).
"""


def assemblies_message(name, files):
    """Why a mod that declares `LoadAssembly` cannot run."""
    return ("%s needs .NET code (%s), which 7thDroid's mod loader does not support, so it "
            "cannot be used." % (name, ", ".join(files)))


def programs_message(name):
    """What a mod's `LoadPrograms` means for the user."""
    return ("%s asks for helper programs to be started with the game. 7thDroid does not start "
            "them, so the mod may not work fully." % name)

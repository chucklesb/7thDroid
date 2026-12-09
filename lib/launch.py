#!/usr/bin/env python3
"""Prepare a headless FINAL FANTASY VII launch with a mod loader.

The shell task `7thdroid.sh --play` uses this to copy the loader, write its profile and work out
the mod FFNx flags; it cleans up after the game exits. `SEVENTHDROID_LOADER` picks the loader:
`native`, the default (our own `dinput.dll` and `.7thdroid-profile`), or `legacy` (7th Heaven's
AppWrapper and `.7thWrapperProfile`).

    python3 lib/launch.py prepare COMPATDATA
    python3 lib/launch.py game-prepare COMPATDATA
    python3 lib/launch.py flags COMPATDATA
    python3 lib/launch.py exe COMPATDATA
    python3 lib/launch.py warnings COMPATDATA
    python3 lib/launch.py check-log GAME_FOLDER
    python3 lib/launch.py cleanup GAME_FOLDER

`prepare` prints `mods N` when N active mods were written, or `vanilla` when the game should
start without a loader. `warnings` prints one line per problem the active mods will have.
`check-log` runs after the game exits and says on stderr (exit 1) when the native loader's log does
not show a clean start. `game-prepare` is 7th Heaven's first-Play preparation: the 2026/GOG
workingdir executables, `direct` folders, the 4 GB patch, the control file and Steam app ids.
"""

import argparse
import filecmp
import json
import os
import shutil
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import regedit  # noqa: E402

from manager import loader, loader_profile, movies, nrbf, paths, runtime, workshop  # noqa: E402


class LaunchError(Exception):
    pass


WRAPPER_FILES = [
    ("AppProxy.runtimeconfig.json", "AppProxy.runtimeconfig.json", True),
    ("AppProxy.dll", "AppProxy.dll", True),
    ("SharpCompress.dll", "SharpCompress.dll", True),
    ("AppWrapper.dll", "AppWrapper.dll", True),
    ("AppLoader.dll", "dinput.dll", True),
    ("AppLoader.pdb", "AppLoader.pdb", False),
    ("nethost.dll", "nethost.dll", True),
    ("System.Runtime.Serialization.Formatters.dll",
     "System.Runtime.Serialization.Formatters.dll", True),
]


def _shop(compatdata):
    return workshop.Workshop(compatdata).load()


def launch_executable(shop):
    """The language executable 7th Heaven starts (`GetLaunchExecutablePath`)."""
    settings = shop.settings
    folder = paths.game_folder(settings.ff7_exe, shop.drive_c)
    if not folder:
        raise LaunchError("FF7Exe in 7th Heaven's settings is not on a drive of this prefix")
    exe = settings.ff7_exe
    if settings.ff7_version in ("SteamReRelease", "WindowsStore", "GOG"):
        # 7th Heaven runs the language executable inside ff7/workingdir, including before its own
        # first Play has moved FF7Exe there.
        selected = runtime.normalize_language(
            settings.game_launch_settings.get("SelectedGameLanguage", "en"))
        name = "ff7_ja.exe" if selected == "ja" else "ff7_en.exe"
        candidate = os.path.join(folder, name)
        if os.path.isfile(candidate):
            exe = paths.linux_to_windows(candidate, shop.drive_c)
    linux = paths.windows_to_linux(exe, shop.drive_c)
    if not linux:
        raise LaunchError("FF7Exe in 7th Heaven's settings is not on a drive of this prefix")
    if not os.path.isfile(linux):
        raise LaunchError("FINAL FANTASY VII's executable is missing: %s" % linux)
    return linux


def game_folder(shop):
    return os.path.dirname(launch_executable(shop))


DIRECT_FOLDERS = [
    "battle", "char", "chocobo", "coaster", "condor", "cr", "disc", "flevel", "high",
    "magic", "menu", "midi", "moviecam", "snowboard", "sub", "world",
]
DIRECT_PATHS = ["direct"] + ["direct/" + part for part in DIRECT_FOLDERS] + ["mods/Textures"]
LARGE_ADDRESS_AWARE = 0x0020


def create_missing_directories(folder, dry_run=False):
    """7th Heaven's `CreateMissingDirectories`: `direct/*` and `mods/Textures`."""
    created = []
    for name in DIRECT_PATHS:
        path = os.path.join(folder, *name.split("/"))
        if not os.path.isdir(path):
            created.append(name)
            if not dry_run:
                os.makedirs(path, exist_ok=True)
    return created


def remove_hext(folder, dry_run=False):
    """Delete FFNx's `hext` folder from the game folder, as 7th Heaven does at every launch.

    FFNx ships hext patches for the stock game code. A mod that moves that code (Enhanced Stock
    UI's battle view does) is overwritten by them and the game halts at the end of the first
    battle. 7th Heaven removes the folder before each launch for this reason.
    Returns "removed", "would-remove" or "none".
    """
    path = os.path.join(folder, "hext")
    if os.path.islink(path):
        if not dry_run:
            os.remove(path)
        return "would-remove" if dry_run else "removed"
    if not os.path.isdir(path):
        return "none"
    if not dry_run:
        shutil.rmtree(path)
    return "would-remove" if dry_run else "removed"


def english_installed(folder):
    """7th Heaven's `IsEnglishGameInstalled`: mods only work with the English field archive."""
    return os.path.isfile(os.path.join(folder, "data", "field", "flevel.lgp"))


def patch_4gb(path, dry_run=False):
    """Set IMAGE_FILE_LARGE_ADDRESS_AWARE, 7th Heaven's 4 GB patch.

    Returns "patched", "already" or "dry-run". The original executable is kept once as
    `<name>.7thdroid-bak` before it is first changed.
    """
    with open(path, "rb") as f:
        data = bytearray(f.read())
    if len(data) < 0x40 or data[:2] != b"MZ":
        return "not-pe"
    offset = int.from_bytes(data[0x3C:0x40], "little")
    if data[offset:offset + 4] != b"PE\0\0" or len(data) < offset + 24:
        return "not-pe"
    characteristics = offset + 4 + 18
    value = int.from_bytes(data[characteristics:characteristics + 2], "little")
    if value & LARGE_ADDRESS_AWARE:
        return "already"
    if dry_run:
        return "dry-run"
    backup = path + ".7thdroid-bak"
    if not os.path.exists(backup):
        shutil.copy2(path, backup)
    data[characteristics:characteristics + 2] = (value | LARGE_ADDRESS_AWARE).to_bytes(2, "little")
    temporary = path + ".7thdroid"
    with open(temporary, "wb") as f:
        f.write(data)
    shutil.copystat(path, temporary)
    os.replace(temporary, path)
    return "patched"


def input_config_target(shop, folder):
    """Where 7th Heaven puts `ff7input.cfg`: the 2013 Steam user folder, else the game folder."""
    settings = shop.settings
    if settings.ff7_version == "Steam":
        return os.path.join(shop.drive_c, "users", "steamuser", "Documents", "Square Enix",
                            "FINAL FANTASY VII Steam", "ff7input.cfg")
    return os.path.join(folder, "ff7input.cfg")


def copy_input_config(shop, folder, dry_run=False):
    """Copy the selected controls preset over `ff7input.cfg`, as 7th Heaven does at every launch.

    A different file found there the first time is kept beside it.
    """
    name = shop.settings.game_launch_settings.get("InGameConfigOption", "").strip()
    if not name:
        return "none"
    source = os.path.join(shop.drive_c, "7th Heaven", "Resources", "Controls", name)
    if not os.path.isfile(source):
        return "missing"
    target = input_config_target(shop, folder)
    if not target:
        return "no-user-folder"
    exists = os.path.exists(target)
    if exists and filecmp.cmp(source, target, shallow=False):
        return "current"
    if dry_run:
        return "dry-run"
    os.makedirs(os.path.dirname(target), exist_ok=True)
    backup = target + ".7thdroid-bak"
    if exists and not os.path.exists(backup):
        shutil.copy2(target, backup)
    shutil.copy2(source, target)
    return "copied"


def write_steam_appid(folder, appid="39140", dry_run=False):
    """The 2013 Steam release looks for `steam_appid.txt` beside the game."""
    path = os.path.join(folder, "steam_appid.txt")
    if os.path.isfile(path):
        return "kept"
    if dry_run:
        return "dry-run"
    with open(path, "w", encoding="ascii") as f:
        f.write(appid)
    return "written"


def rerelease_game_folder(shop):
    """`ff7/workingdir` for the 2026 Steam, GOG and Windows Store releases.

    7th Heaven's settings can name the top `FFVII.exe` launcher before the first Play moves
    FF7Exe inside; this is the folder those releases run the game and its data from.
    """
    folder = paths.game_folder(shop.settings.ff7_exe, shop.drive_c)
    if not folder:
        raise LaunchError("FF7Exe in 7th Heaven's settings is not on a drive of this prefix")
    if os.path.basename(folder) == "workingdir":
        return folder
    nested = os.path.join(folder, "ff7", "workingdir")
    if os.path.isdir(nested):
        return nested
    raise LaunchError(
        "The 2026/GOG layout is missing ff7/workingdir under %s. Start the game's launcher once, "
        "then play again." % folder)


def ensure_rerelease_game(folder, version, dry_run=False):
    """7th Heaven's `EnsureRereleaseGameDirectoryIsReady`.

    The 2026 Steam, GOG and Windows Store releases ship the game's executables under
    `resources/ff7_1.02` rather than in `ff7/workingdir`; the first Play copies them in and, for
    the Steam re-release, writes its app id. The Japanese kernel window fills in a missing one.
    """
    resources = os.path.normpath(os.path.join(folder, "..", "resources", "ff7_1.02"))
    report = []
    for source_name, target_name in (("ff7_en", "ff7_en.exe"), ("ff7_ja", "ff7_ja.exe")):
        target = os.path.join(folder, target_name)
        if os.path.isfile(target):
            continue
        source = os.path.join(resources, source_name)
        if not os.path.isfile(source):
            raise LaunchError(
                "The game is missing %s and %s has no %s to copy." % (target_name, resources,
                                                                      source_name))
        report.append("copied " + target_name)
        if not dry_run:
            shutil.copy2(source, target)
    window = os.path.join(folder, "data", "kernel", "window.bin")
    japanese = os.path.join(folder, "data", "lang-ja", "kernel", "window.bin")
    if not os.path.isfile(window) and os.path.isfile(japanese):
        report.append("copied data/kernel/window.bin")
        if not dry_run:
            os.makedirs(os.path.dirname(window), exist_ok=True)
            shutil.copy2(japanese, window)
    if version == "SteamReRelease":
        written = write_steam_appid(folder, "3837340", dry_run)
        if written != "kept":
            report.append("steam_appid.txt %s" % written)
    return report


def game_folder_for(shop):
    """The game folder whose data/ and movies/ Play uses for this release."""
    if shop.settings.ff7_version in ("SteamReRelease", "WindowsStore", "GOG"):
        return rerelease_game_folder(shop)
    return game_folder(shop)


def map_play_disc(shop, state_dir=None, dry_run=False):
    """Give a 1998 launch a CD-ROM drive labelled FF7DISC1.

    7th Heaven and FF7's 1998 release look for a CD-ROM drive with that label even when every
    movie and data file is on the hard disk. Android has no CD drive, so a small labelled folder
    is exposed as D: (or the first free letter) and marked as a cdrom in Wine's drives key.
    Returns the drive letter, for example `d:`.
    """
    if shop.settings.ff7_version != "Original98":
        return ""
    prefix = os.path.join(shop.compatdata, "pfx")
    devices = os.path.join(prefix, "dosdevices")
    state = os.fspath(state_dir or os.path.join(paths.state_dir(), "ff7disc1"))
    if not dry_run:
        os.makedirs(os.path.join(state, "ff7"), exist_ok=True)
    label = os.path.join(state, ".windows-label")
    serial = os.path.join(state, ".windows-serial")
    if dry_run:
        pass
    else:
        for path, value in ((label, "FF7DISC1"), (serial, "44000000")):
            current = ""
            if os.path.isfile(path):
                with open(path, encoding="ascii") as f:
                    current = f.read().strip()
            if current != value:
                with open(path, "w", encoding="ascii") as f:
                    f.write(value + "\n")
    wanted = os.path.realpath(state)
    chosen = ""
    for letter in "defgh":
        link = os.path.join(devices, letter + ":")
        if not os.path.lexists(link):
            chosen = letter
            break
        if os.path.realpath(link) == wanted:
            chosen = letter
            break
    if not chosen:
        raise LaunchError("There is no free drive letter for FF7's game disc.")
    if not dry_run:
        os.makedirs(devices, exist_ok=True)
        link = os.path.join(devices, chosen + ":")
        if not os.path.lexists(link):
            os.symlink(state, link)
        registry = os.path.join(prefix, "system.reg")
        if os.path.isfile(registry):
            with open(registry, encoding="utf-8", errors="surrogateescape") as f:
                lines = f.read().split("\n")
            key = r"Software\Wine\Drives"
            bounds = regedit.section_bounds(lines, key)
            line = '"%s:"="cdrom"' % chosen
            if bounds is None:
                if lines and lines[-1].strip():
                    lines.append("")
                lines += ["[%s] %d" % (regedit.escape(key), int(time.time())),
                          "#time=0", line, ""]
            else:
                start, end = bounds
                replaced = False
                for index in range(start + 1, end):
                    if regedit.value_name(lines[index]) == chosen + ":":
                        lines[index] = line
                        replaced = True
                        break
                if not replaced:
                    insert = end
                    while insert > start + 1 and not lines[insert - 1].strip():
                        insert -= 1
                    lines.insert(insert, line)
            temporary = registry + ".7thdroid-disc"
            with open(temporary, "w", encoding="utf-8", errors="surrogateescape") as f:
                f.write("\n".join(lines))
            os.replace(temporary, registry)
    return chosen + ":"


def copy_movies(folder, dry_run=False):
    """Put the movies the 2026 release keeps under data/lang-*/movies where the game reads them.

    Returns (names, error). A movie that can't be copied doesn't stop a launch.
    """
    try:
        if dry_run:
            return sorted(movies.language_movies(folder)), None
        return movies.copy_language_movies(folder), None
    except OSError as e:
        return [], str(e)


def game_prepare(shop, dry_run=False, vanilla=False):
    """Make the game folder ready for mods, as 7th Heaven does before its first Play.

    Returns a report dict. A non-English install is fatal when the current profile has active
    mods, because the mods only work with the English game files; a vanilla launch is left alone.
    """
    settings = shop.settings
    version = settings.ff7_version
    rerelease = []
    repo_folder = game_folder_for(shop)
    folder = repo_folder
    if version in ("SteamReRelease", "WindowsStore", "GOG"):
        rerelease = ensure_rerelease_game(folder, version, dry_run)
    mods = [] if vanilla else [item for item in shop.load_profile().items if item.active]
    try:
        patch = patch_4gb(launch_executable(shop), dry_run)
    except LaunchError:
        if not dry_run or version not in ("SteamReRelease", "WindowsStore", "GOG"):
            raise
        # A dry run hasn't copied the 2026/GOG executable yet. Read the source it would copy,
        # so the report still says whether the 4 GB flag is already there.
        language = runtime.normalize_language(
            settings.game_launch_settings.get("SelectedGameLanguage", "en"))
        name = "ff7_ja" if language == "ja" else "ff7_en"
        source = os.path.normpath(os.path.join(folder, "..", "resources", "ff7_1.02", name))
        patch = patch_4gb(source, True) if os.path.isfile(source) else "dry-run"
    report = {
        "folder": folder,
        "rerelease": rerelease,
        "english": "ok" if english_installed(folder) else "missing",
        "directories": create_missing_directories(folder, dry_run),
        "4gb": patch,
        "input": copy_input_config(shop, folder, dry_run),
        "hext": remove_hext(folder, dry_run),
    }
    report["movies"], report["movies_error"] = copy_movies(folder, dry_run)
    if report["english"] == "missing" and mods:
        raise LaunchError(
            "FINAL FANTASY VII is not an English install: data/field/flevel.lgp is missing. "
            "7th Heaven's mods only support the English game files.")
    if version == "Steam":
        report["steam_appid"] = write_steam_appid(folder, dry_run=dry_run)
    return report


def native_loader_dll():
    """The native loader: `$SEVENTHDROID_LOADER_DLL`, else `assets/loader/dinput.dll`."""
    path = os.environ.get("SEVENTHDROID_LOADER_DLL") or os.path.join(
        HERE, "..", "assets", "loader", "dinput.dll")
    path = os.path.normpath(path)
    if not os.path.isfile(path):
        raise LaunchError(
            "7thDroid's mod loader (dinput.dll) is missing: %s. Build it with Nix, see "
            "docs/BUILDING.md." % path)
    return path


def copy_native_loader(destination):
    os.makedirs(destination, exist_ok=True)
    target = os.path.join(destination, "dinput.dll")
    shutil.copy2(native_loader_dll(), target)
    return target


def wrapper_source(shop):
    return os.path.join(shop.drive_c, "7th Heaven")


def copy_wrapper_dlls(source, destination):
    copied = []
    for name, target, required in WRAPPER_FILES:
        origin = os.path.join(source, name)
        if not os.path.isfile(origin):
            if required:
                raise LaunchError(
                    "7th Heaven's %s is missing; run Update or repair before playing." % name)
            continue
        os.makedirs(destination, exist_ok=True)
        shutil.copy2(origin, os.path.join(destination, target))
        copied.append(target)
    return copied


def delete_wrapper_dlls(destination):
    for _, target, _ in WRAPPER_FILES:
        try:
            os.unlink(os.path.join(destination, target))
        except FileNotFoundError:
            pass
    workshop = os.path.join(destination, "7thWorkshop")
    if os.path.isdir(workshop):
        shutil.rmtree(workshop, ignore_errors=True)


def delete_profile(destination):
    try:
        os.unlink(os.path.join(destination, ".7thWrapperProfile"))
    except FileNotFoundError:
        pass
    loader_profile.delete(destination)


def write_profile(profile, destination):
    path = os.path.join(destination, ".7thWrapperProfile")
    delete_profile(destination)
    if not profile.mods:
        return None
    data = nrbf.dumps(runtime.encode_profile(profile))
    temporary = path + ".7thdroid"
    with open(temporary, "wb") as f:
        f.write(data)
    os.replace(temporary, path)
    return path


def prepare(shop, dry_run=False, log_file=None, vanilla=False):
    """Copy the loader and write the profile; return (profile, game folder).

    VANILLA starts the game without mods, as 7th Heaven's "Play without mods": nothing is built
    from the profile, and the loader's files are removed. The profile is None then.
    """
    native = loader.is_native()
    if native and log_file and log_file.startswith("/"):
        # The loader runs inside Wine and opens the log with a Windows path.
        log_file = paths.linux_to_windows(log_file, shop.drive_c)
    profile = None if vanilla else runtime.build_runtime_profile(
        shop, log_file=log_file, resolve_aliases=native)
    folder = game_folder(shop)
    if native and profile is not None:
        try:
            loader_profile.check_supported(profile)
        except runtime.ProfileError as e:
            raise LaunchError(str(e)) from e
    if profile is not None and profile.mods:
        if not dry_run and native:
            native_loader_dll()
            delete_wrapper_dlls(folder)
            delete_profile(folder)
            copy_native_loader(folder)
            loader_profile.write(profile, folder)
        elif not dry_run:
            copy_wrapper_dlls(wrapper_source(shop), folder)
            write_profile(profile, folder)
    elif not dry_run:
        delete_wrapper_dlls(folder)
        delete_profile(folder)
    return profile, folder


def program_warnings(profile):
    """One line for each active mod that declares helper programs 7thDroid does not start."""
    if profile is None:
        return []
    return [loader.programs_message(mod.name or mod.base_folder)
            for mod in profile.mods if mod.load_programs]


def mod_ffnx_flags(shop, profile=None):
    """The FFNx keys and values the active mods add, after 7th Heaven's attribute rules."""
    profile = profile if profile is not None else shop.load_profile()
    runtime_profile = runtime.build_runtime_profile(shop, profile)
    active = [item for item in profile.items if item.active]
    flags = {}
    for mod in runtime_profile.mods:
        for flag in mod.ffnx_config:
            add = True
            if flag.attributes:
                for name, expected in flag.attributes.items():
                    for item in active:
                        for setting in item.settings:
                            if setting.id == name and setting.value != expected:
                                add = False
            if add:
                flags[flag.key] = list(flag.values) if flag.values else flag.value
    return flags


LOADER_LOG = "AppLoader.log"
STARTUP_DONE = "startup complete"


def loader_log_problem(folder):
    """Why the native loader's log shows no clean start, or None when it does.

    The loader writes `startup complete: N mods` once its hooks are in, and appends what went
    wrong (skipped mods, failed libraries or patches) to that line. A log without the line means the
    loader refused the game's executable or stopped early; the game still ran, without the mods.
    """
    path = os.path.join(folder, LOADER_LOG)
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            lines = [line.strip() for line in f if line.strip()]
    except OSError:
        return ("The mod loader left no %s in the game folder, so it probably did not start and the "
                "mods were not loaded." % LOADER_LOG)
    for line in reversed(lines):
        if STARTUP_DONE in line:
            text = line[line.index(STARTUP_DONE):]
            if text.count(",") or " skipped" in text or " failed" in text:
                return "The mod loader reports problems: %s. See %s in the game folder." % (
                    text, LOADER_LOG)
            return None
    last = lines[-1] if lines else "it is empty"
    return ("The mod loader did not finish starting, so the mods were probably not loaded (%s: %s)."
            % (LOADER_LOG, last))


def cleanup(folder):
    delete_wrapper_dlls(folder)
    delete_profile(folder)


def main(argv=None):
    parser = argparse.ArgumentParser(prog="launch.py")
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("flags", "exe", "folder", "has-mods", "map-disc"):
        command = sub.add_parser(name)
        command.add_argument("compatdata")
    prepare_parser = sub.add_parser("prepare")
    prepare_parser.add_argument("compatdata")
    prepare_parser.add_argument("--dry-run", action="store_true")
    prepare_parser.add_argument("--vanilla", action="store_true")
    prepare_parser.add_argument("--log", help="write the loader's detailed startup log here")
    game_parser = sub.add_parser("game-prepare")
    game_parser.add_argument("compatdata")
    game_parser.add_argument("--dry-run", action="store_true")
    game_parser.add_argument("--vanilla", action="store_true")
    warnings_parser = sub.add_parser("warnings")
    warnings_parser.add_argument("compatdata")
    clean = sub.add_parser("cleanup")
    clean.add_argument("folder")
    check = sub.add_parser("check-log")
    check.add_argument("folder")
    args = parser.parse_args(argv)

    if args.command == "cleanup":
        cleanup(args.folder)
        return 0
    if args.command == "check-log":
        problem = loader_log_problem(args.folder)
        if problem:
            print(problem, file=sys.stderr)
            return 1
        return 0
    try:
        shop = _shop(args.compatdata)
        if args.command == "game-prepare":
            report = game_prepare(shop, dry_run=args.dry_run, vanilla=args.vanilla)
            print("Game folder: %s" % report["folder"])
            if report.get("rerelease"):
                print("2026/GOG game files: %s" % ", ".join(report["rerelease"]))
            if report["directories"]:
                print("Game directories: %s %s" % (
                    "would create" if args.dry_run else "created",
                    ", ".join(report["directories"])))
            else:
                print("Game directories: all present")
            print("4 GB patch: %s" % {"patched": "applied", "already": "already applied",
                                      "dry-run": "would apply",
                                      "not-pe": "not a Windows executable"}[report["4gb"]])
            if report["hext"] != "none":
                print("FFNx hext patches: %s" % {"removed": "removed",
                                                 "would-remove": "would remove"}[report["hext"]])
            print("Input configuration: %s" % {
                "copied": "copied", "current": "already the selected preset",
                "dry-run": "would copy", "none": "no selection in 7th Heaven's settings",
                "missing": "7th Heaven's selected control file is missing",
                "no-user-folder": "no Steam user folder for the 2013 release"}[report["input"]])
            if "steam_appid" in report:
                print("steam_appid.txt: %s" % report["steam_appid"])
            if report["movies"]:
                print("Movies: %s %s from the game's language folder" % (
                    "would copy" if args.dry_run else "copied", ", ".join(report["movies"])))
            if report["movies_error"]:
                print("Movies: could not copy from the game's language folder: %s"
                      % report["movies_error"])
            return 0
        if args.command == "map-disc":
            print(map_play_disc(shop))
            return 0
        if args.command == "prepare":
            profile, _ = prepare(shop, dry_run=args.dry_run, log_file=args.log,
                                 vanilla=args.vanilla)
            print("mods %d" % len(profile.mods) if profile and profile.mods else "vanilla")
            return 0
        if args.command == "warnings":
            for line in program_warnings(runtime.build_runtime_profile(shop)):
                print(line)
            return 0
        if args.command == "flags":
            print(json.dumps(mod_ffnx_flags(shop), sort_keys=True))
            return 0
        if args.command == "exe":
            print(launch_executable(shop))
            return 0
        if args.command == "folder":
            print(game_folder(shop))
            return 0
        if args.command == "has-mods":
            return 0 if runtime.build_runtime_profile(shop).mods else 1
    except (LaunchError, workshop.WorkshopError, runtime.ProfileError) as e:
        print(str(e), file=sys.stderr)
        return 1
    return 2


if __name__ == "__main__":
    sys.exit(main())

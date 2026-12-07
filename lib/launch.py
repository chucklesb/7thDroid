#!/usr/bin/env python3
"""Prepare a headless FINAL FANTASY VII launch through AppWrapper.

The shell task `7thdroid.sh --play` uses this to copy AppWrapper's DLLs, write
`.7thWrapperProfile` and work out the mod FFNx flags; it cleans up after the game exits.

    python3 lib/launch.py prepare COMPATDATA
    python3 lib/launch.py flags COMPATDATA
    python3 lib/launch.py exe COMPATDATA
    python3 lib/launch.py cleanup GAME_FOLDER

`prepare` prints `mods N` when N active mods were written, or `vanilla` when the game should
start without the wrapper.
"""

import argparse
import json
import os
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from manager import nrbf, paths, runtime, workshop  # noqa: E402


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
    exe = settings.ff7_exe
    if settings.ff7_version in ("SteamReRelease", "WindowsStore", "GOG"):
        selected = runtime.normalize_language(
            settings.game_launch_settings.get("SelectedGameLanguage", "en"))
        name = "ff7_ja.exe" if selected == "ja" else "ff7_en.exe"
        candidate = runtime.windows_join(runtime.windows_dirname(exe), name)
        candidate_linux = paths.windows_to_linux(candidate, shop.drive_c)
        if candidate_linux and os.path.isfile(candidate_linux):
            exe = candidate
    linux = paths.windows_to_linux(exe, shop.drive_c)
    if not linux:
        raise LaunchError("FF7Exe in 7th Heaven's settings is not on a drive of this prefix")
    if not os.path.isfile(linux):
        raise LaunchError("FINAL FANTASY VII's executable is missing: %s" % linux)
    return linux


def game_folder(shop):
    return os.path.dirname(launch_executable(shop))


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


def prepare(shop, dry_run=False, log_file=None):
    """Copy the wrapper and write the profile; return (profile, game folder)."""
    profile = runtime.build_runtime_profile(shop, log_file=log_file)
    folder = game_folder(shop)
    if profile.mods:
        if not dry_run:
            copy_wrapper_dlls(wrapper_source(shop), folder)
            write_profile(profile, folder)
    elif not dry_run:
        delete_wrapper_dlls(folder)
        delete_profile(folder)
    return profile, folder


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


def cleanup(folder):
    delete_wrapper_dlls(folder)
    delete_profile(folder)


def main(argv=None):
    parser = argparse.ArgumentParser(prog="launch.py")
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("flags", "exe", "folder", "has-mods"):
        command = sub.add_parser(name)
        command.add_argument("compatdata")
    prepare_parser = sub.add_parser("prepare")
    prepare_parser.add_argument("compatdata")
    prepare_parser.add_argument("--dry-run", action="store_true")
    prepare_parser.add_argument("--log", help="write AppWrapper's detailed startup log here")
    clean = sub.add_parser("cleanup")
    clean.add_argument("folder")
    args = parser.parse_args(argv)

    if args.command == "cleanup":
        cleanup(args.folder)
        return 0
    try:
        shop = _shop(args.compatdata)
        if args.command == "prepare":
            profile, _ = prepare(shop, dry_run=args.dry_run, log_file=args.log)
            print("mods %d" % len(profile.mods) if profile.mods else "vanilla")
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

#!/usr/bin/env python3
"""Move an install from the old `C:\\7th Heaven` folder to `C:\\7thDroid`.

    migrate.py COMPATDATA [STATE_FILE] [--dry-run]

The folder holds the workshop, the mod library and 7th Heaven's controls and language files. It is
renamed, not copied, so an interruption leaves either the old folder or the new one. The paths in
`settings.xml` and the install state (`install.env`) are rewritten to the new name. Running it
again after it finished changes nothing.

When both folders exist (an interrupted merge, or one made by a newer install), entries the new
folder lacks are moved into it and conflicting ones are left in the old folder, which is reported.
"""
import codecs
import os
import re
import shlex
import sys

# `python3 -I` (the app's launcher) leaves the script's folder out of sys.path.
HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from manager import paths  # noqa: E402

OLD = paths.LEGACY_WORKSHOP_FOLDER
NEW = paths.WORKSHOP_FOLDER
# "C:\7th Heaven" (any drive letter, either slash) as a path component.
_WINDOWS_PATH = re.compile(r"(?i)([a-z]:[\\/])" + re.escape(OLD) + r"(?=[\\/]|$)")


def rewrite_paths(text):
    """Every Windows path that names the old folder, with the new one."""
    return _WINDOWS_PATH.sub(lambda match: match.group(1) + NEW, text)


def rewrite_state(text, compatdata):
    """The old workshop folder in install.env, which printf %q may write with escaped spaces.

    Only the workshop folder's own path is changed: a prefix that happens to live under a folder
    called "7th Heaven" stays where it is.
    """
    drive = paths.drive_c(os.fspath(compatdata))
    old_linux = os.path.join(drive, OLD)
    new_linux = os.path.join(drive, NEW)
    old_windows = paths.linux_to_windows(old_linux, drive)
    new_windows = paths.linux_to_windows(new_linux, drive)

    def quoted(path):
        return path.replace("\\", "\\\\").replace(" ", "\\ ")

    for old, new in ((old_windows, new_windows), (old_linux, new_linux)):
        text = text.replace(old, new).replace(quoted(old), quoted(new))
    return text


def _remove_empty(folder):
    try:
        if not os.listdir(folder):
            os.rmdir(folder)
    except OSError:
        pass


def _state_belongs(path, compatdata):
    """Whether install.env describes COMPATDATA, so another prefix's state is left alone."""
    try:
        with open(path, encoding="utf-8") as f:
            lines = f.read().splitlines()
    except OSError:
        return False
    for line in lines:
        if line.startswith("COMPATDATA="):
            try:
                value = shlex.split(line)[0].split("=", 1)[1]
            except (IndexError, ValueError):
                return False
            return os.path.abspath(value) == os.path.abspath(compatdata)
    return False


def _merge(old, new, dry_run):
    """Move entries NEW lacks; return (moved, kept) names relative to OLD."""
    moved, kept = [], []
    for name in sorted(os.listdir(old)):
        source = os.path.join(old, name)
        target = os.path.join(new, name)
        if os.path.isdir(source) and os.path.isdir(target):
            more_moved, more_kept = _merge(source, target, dry_run)
            moved += [os.path.join(name, item) for item in more_moved]
            kept += [os.path.join(name, item) for item in more_kept]
            if not dry_run:
                _remove_empty(source)
        elif not os.path.lexists(target):
            moved.append(name)
            if not dry_run:
                os.replace(source, target)
        else:
            kept.append(name)
    if not dry_run:
        _remove_empty(old)
    return moved, kept


def _rewrite_file(path, rewrite, dry_run):
    """Rewrite a UTF-8 file, keeping its BOM and line endings. True when it changed."""
    with open(path, "rb") as f:
        raw = f.read()
    bom = raw.startswith(codecs.BOM_UTF8)
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return False
    changed = rewrite(text)
    if changed == text:
        return False
    if not dry_run:
        with open(path, "wb") as f:
            if bom:
                f.write(codecs.BOM_UTF8)
            f.write(changed.encode("utf-8"))
    return True


def migrate(compatdata, state_file=None, dry_run=False):
    """Move the folder and rewrite its stored paths. Returns what was (or would be) done."""
    report = {"moved": False, "merged": [], "kept": [], "settings": False, "state": False}
    if not compatdata:
        return report
    drive = paths.drive_c(os.fspath(compatdata))
    old = os.path.join(drive, OLD)
    new = os.path.join(drive, NEW)
    if os.path.isdir(old):
        if not os.path.exists(new):
            report["moved"] = True
            if not dry_run:
                os.rename(old, new)
        else:
            report["merged"], report["kept"] = _merge(old, new, dry_run)
    # After a dry run of the move, the settings are still in the old folder.
    base = old if os.path.isdir(old) and not os.path.isdir(new) else new
    settings = os.path.join(base, "7thWorkshop", "settings.xml")
    if os.path.isfile(settings):
        report["settings"] = _rewrite_file(settings, rewrite_paths, dry_run)
    if state_file and os.path.isfile(state_file) and _state_belongs(state_file, compatdata):
        report["state"] = _rewrite_file(
            state_file, lambda text: rewrite_state(text, compatdata), dry_run)
    return report


def describe(report, dry_run=False):
    """The lines to show a person; none when there is nothing to do."""
    lines = []
    if report["moved"]:
        lines.append("%s the install folder from C:\\%s to C:\\%s."
                     % ("Would move" if dry_run else "Moved", OLD, NEW))
    for name in report["merged"]:
        lines.append("%s %s from the old folder into the new one."
                     % ("Would move" if dry_run else "Moved", name))
    if report["settings"]:
        lines.append("%s the library path in settings.xml."
                     % ("Would rewrite" if dry_run else "Rewrote"))
    if report["state"]:
        lines.append("%s the install state."
                     % ("Would rewrite" if dry_run else "Rewrote"))
    if report["kept"]:
        lines.append("Left in C:\\%s, which the new folder also has: %s."
                     % (OLD, ", ".join(report["kept"])))
    return lines


def main(argv):
    dry_run = "--dry-run" in argv[1:]
    args = [arg for arg in argv[1:] if arg != "--dry-run"]
    if len(args) not in (1, 2):
        print(__doc__, file=sys.stderr)
        return 2
    report = migrate(args[0], args[1] if len(args) == 2 else None, dry_run)
    for line in describe(report, dry_run):
        print(line)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))

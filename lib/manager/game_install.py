"""Install a 1998 PC FINAL FANTASY VII from its four CD images or extracted folders.

The Install Disc holds the game files and core data; the three play discs hold the movies.
This is the deterministic part of 7th Heaven's Game Converter: assemble a clean install in a
moddable folder, keep the stock executables in `7H2.0-BACKUP`, and put 7th Heaven's patched
1.02 English executable and config in place.
"""

import glob
import os
import shutil
import time

from . import disc, movies


class GameInstallError(Exception):
    pass


ROOT_FILES = (
    "ff7.exe",
    "ff7dll.dll",
    "FF7Config.exe",
    "pre.wav",
    "pre2.wav",
)
ROOT_SUFFIXES = (".bmp",)
REQUIRED_FILES = (
    "data/wm/world_us.lgp",
    "data/field/char.lgp",
    "data/field/flevel.lgp",
    "data/minigame/chocobo.lgp",
    "data/minigame/coaster.lgp",
    "data/minigame/condor.lgp",
    "data/minigame/high-us.lgp",
    "data/minigame/snowboard-us.lgp",
    "data/minigame/sub.lgp",
    "data/battle/camdat0.bin",
    "data/battle/camdat1.bin",
    "data/battle/camdat2.bin",
    "data/battle/co.bin",
    "data/battle/scene.bin",
    "data/kernel/KERNEL.BIN",
    "data/kernel/kernel2.bin",
    "data/kernel/WINDOW.BIN",
)
DIRECT_FOLDERS = (
    "battle", "char", "chocobo", "coaster", "condor", "cr", "disc", "flevel", "high",
    "magic", "menu", "midi", "moviecam", "snowboard", "sub", "world",
)
LANGUAGE_MARKERS = ("data/field/fflevel.lgp", "data/field/gflevel.lgp",
                    "data/field/sflevel.lgp")
INSTALL_LABEL = "FF7INSTALL"
PLAY_LABELS = ("FF7DISC1", "FF7DISC2", "FF7DISC3")


def _ci_file(folder, name):
    direct = os.path.join(folder, name)
    if os.path.isfile(direct):
        return direct
    try:
        entries = os.listdir(folder)
    except OSError:
        return None
    wanted = name.casefold()
    for entry in entries:
        if entry.casefold() == wanted and os.path.isfile(os.path.join(folder, entry)):
            return os.path.join(folder, entry)
    return None


def _ci_dir(folder, name):
    direct = os.path.join(folder, name)
    if os.path.isdir(direct):
        return direct
    try:
        entries = os.listdir(folder)
    except OSError:
        return None
    wanted = name.casefold()
    for entry in entries:
        if entry.casefold() == wanted and os.path.isdir(os.path.join(folder, entry)):
            return os.path.join(folder, entry)
    return None


def _image_tree(image, folder=""):
    """Every file below FOLDER on IMAGE as (relative path, entry)."""
    found = []
    for entry in image.list_dir(folder):
        if not entry["name"]:
            continue
        path = entry["name"] if not folder else folder + "/" + entry["name"]
        if entry["flags"] & 0x02:
            found.extend(_image_tree(image, path))
        else:
            found.append((path, entry))
    return found


def _image_files(image):
    return dict((path.casefold(), (path, entry)) for path, entry in _image_tree(image))


def _folder_files(folder):
    found = {}
    for root, _dirs, files in os.walk(folder):
        for name in files:
            full = os.path.join(root, name)
            relative = os.path.relpath(full, folder).replace(os.sep, "/")
            found[relative.casefold()] = relative
    return found


def _source_objects(source):
    """(image, files) for an image or extracted folder, or (None, files) for a folder."""
    if os.path.isdir(source):
        return None, _folder_files(source)
    try:
        image = disc.DiscImage(source)
    except disc.DiscError as e:
        raise GameInstallError("Could not read %s: %s" % (os.path.basename(source), e)) from e
    try:
        files = _image_files(image)
    except disc.DiscError as e:
        image.close()
        raise GameInstallError("Could not read %s: %s" % (os.path.basename(source), e)) from e
    return image, files


def _source_label(source):
    if os.path.isdir(source):
        if _ci_file(source, "setup.exe") or _ci_dir(source, "data"):
            return INSTALL_LABEL
        if _ci_dir(_ci_dir(source, "ff7") or "", "movies"):
            return "FF7DISC?"
        return ""
    try:
        with disc.DiscImage(source) as image:
            return image.volume_label
    except disc.DiscError:
        return ""


def find_discs(path):
    """The install disc and play discs in a folder or list of files, by volume label."""
    paths = [os.fspath(path)] if isinstance(path, (str, bytes, os.PathLike)) else list(path)
    candidates = []
    for entry in paths:
        if os.path.isdir(entry):
            try:
                names = sorted(os.listdir(entry), key=str.casefold)
            except OSError:
                continue
            for name in names:
                full = os.path.join(entry, name)
                if name.lower().endswith((".cue", ".bin", ".iso")):
                    candidates.append(full)
                elif os.path.isdir(full) and _source_label(full):
                    candidates.append(full)
            if _source_label(entry):
                candidates.append(entry)
        else:
            candidates.append(entry)
    seen = set()
    install = None
    play = []
    unknown = []
    for candidate in candidates:
        if candidate in seen:
            continue
        seen.add(candidate)
        label = _source_label(candidate)
        if label.upper() == INSTALL_LABEL:
            install = candidate
        elif label.upper() in PLAY_LABELS:
            play.append((label.upper(), candidate))
        elif label:
            unknown.append((label, candidate))
    # A CUE and its BIN are the same disc; keep the CUE.
    referenced = set()
    for _label, candidate in play:
        if candidate.lower().endswith(".cue"):
            try:
                with open(candidate, "r", encoding="latin-1") as f:
                    for line in f:
                        if line.strip().upper().startswith("FILE "):
                            name = line.split('"')[1] if '"' in line else line.split()[1]
                            referenced.add(os.path.join(os.path.dirname(candidate),
                                                        os.path.basename(name)).casefold())
            except OSError:
                pass
    play = [(label, candidate) for label, candidate in play
            if not (candidate.lower().endswith(".bin")
                    and os.path.abspath(candidate).casefold() in referenced)]
    play.sort(key=lambda item: item[0])
    return {
        "install": install,
        "play": [item[1] for item in play],
        "unknown": unknown,
    }


def _check_language(files):
    for marker in LANGUAGE_MARKERS:
        if marker in files:
            raise GameInstallError(
                "Non-English 1998 installs are not supported yet. This disc has %s; the "
                "English 1.02 executable needs 7th Heaven's ulgp conversion, which is not "
                "implemented." % marker)


def _copy_from_source(source, destination, files, wanted, progress=None):
    """Copy WANTED (case-insensitive paths) from SOURCE into DESTINATION."""
    image, listing = _source_objects(source)
    base = os.path.abspath(source)
    copied = 0
    total_bytes = 0
    try:
        for index, relative in enumerate(wanted):
            key = relative.casefold()
            found = listing.get(key)
            if found is None:
                continue
            original = found if image is None else found[0]
            target = os.path.join(destination, original.replace("/", os.sep))
            os.makedirs(os.path.dirname(target), exist_ok=True)
            if image is None:
                shutil.copy2(os.path.join(base, found), target)
                size = os.path.getsize(target)
            else:
                _entry_path, entry = found
                size = image.extract(entry, target)
            copied += 1
            total_bytes += size
            if progress:
                progress(index + 1, len(wanted), relative)
    finally:
        if image is not None:
            image.close()
    return copied, total_bytes


def _required_source_paths(files, install):
    wanted = []
    for relative in REQUIRED_FILES:
        if relative.casefold() in files:
            wanted.append(relative)
    return wanted


def _copy_movies(target, play_sources, progress=None):
    copied = []
    for source in play_sources:
        added, _missing = movies.import_movies(source, target)
        copied.extend(added)
        if progress:
            progress(len(copied), 0, os.path.basename(source))
    return copied, movies.missing(movies.movie_folder(target))


def install_from_discs(target, install_source, play_sources, patched_dir=None, progress=None):
    """Assemble a 1998 English install in TARGET from the Install Disc and play discs."""
    target = os.path.abspath(os.fspath(target))
    if os.path.exists(target) and (not os.path.isdir(target) or os.listdir(target)):
        raise GameInstallError("The install folder must be new or empty: %s" % target)
    if install_source is None:
        raise GameInstallError("The 1998 Install Disc was not found.")
    image, files = _source_objects(install_source)
    try:
        _check_language(set(files))
    finally:
        if image is not None:
            image.close()
    existed = os.path.exists(target)
    empty = existed and os.path.isdir(target) and not os.listdir(target)
    created_target = not existed or empty
    os.makedirs(target, exist_ok=True)
    try:
        wanted = [name for name in ROOT_FILES if name.casefold() in files]
        wanted += [path for path in files
                   if "/" not in path and os.path.splitext(path)[1].casefold() in ROOT_SUFFIXES]
        data_files = [path for path in files
                      if path.casefold() == "data" or path.casefold().startswith("data/")]
        copied, total = _copy_from_source(install_source, target, files, wanted, progress)
        data_copied, data_bytes = _copy_from_source(install_source, target, files, data_files,
                                                    progress)
        if not os.path.isdir(os.path.join(target, "data", "movies")):
            os.makedirs(os.path.join(target, "data", "movies"), exist_ok=True)
        backup = os.path.join(target, "7H2.0-BACKUP", time.strftime("%Y%m%d%H%M%S"))
        os.makedirs(backup, exist_ok=True)
        for name in ("ff7.exe", "FF7Config.exe"):
            source = _ci_file(target, name)
            if source:
                shutil.copy2(source, os.path.join(backup, name))
        patched = []
        if patched_dir:
            for name in ("ff7.exe", "FF7Config.exe"):
                source = _ci_file(patched_dir, name)
                if source:
                    shutil.copy2(source, os.path.join(target, name))
                    patched.append(name)
        copied_movies, missing_movies = _copy_movies(target, play_sources, progress)
        cache = []
        for pattern in ("S*D.P", "T*D.P"):
            for path in glob.glob(os.path.join(target, pattern)):
                os.unlink(path)
                cache.append(os.path.basename(path))
        os.makedirs(os.path.join(target, "mods", "Textures"), exist_ok=True)
        for name in DIRECT_FOLDERS:
            os.makedirs(os.path.join(target, "direct", name), exist_ok=True)
        os.makedirs(os.path.join(target, "music", "vgmstream"), exist_ok=True)
        missing_required = [name for name in REQUIRED_FILES
                            if not os.path.isfile(os.path.join(target, *name.split("/")))]
        if missing_required:
            raise GameInstallError(
                "The install is missing required game data: %s" % ", ".join(missing_required))
        return {
            "target": target,
            "backup": backup,
            "patched": patched,
            "files": copied + data_copied,
            "bytes": total + data_bytes,
            "movies": copied_movies,
            "missing_movies": missing_movies,
            "cache": cache,
            "required": len(REQUIRED_FILES),
        }
    except Exception:
        if created_target:
            shutil.rmtree(target, ignore_errors=True)
        raise

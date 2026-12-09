"""Install a 1998 PC FINAL FANTASY VII from its four CD images or extracted folders.

The Install Disc holds the game files and core data; the three play discs hold the movies.
This is the deterministic part of 7th Heaven's Game Converter: assemble a clean install in a
moddable folder, keep the stock executables in `7H2.0-BACKUP`, and put 7th Heaven's patched
1.02 English executable and config in place.
"""

import argparse
import glob
import json
import os
import shutil
import sys
import time

if __package__:
    from . import disc, lgp, movies
else:
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    from manager import disc, lgp, movies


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
LANGUAGE_MARKERS = {"fr": "data/field/fflevel.lgp", "de": "data/field/gflevel.lgp",
                    "es": "data/field/sflevel.lgp"}
LANGUAGE_PARTS = {
    "fr": ("f", "fr", "fr"),
    "de": ("g", "gm", "ge"),
    "es": ("s", "sp", "sp"),
}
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
        label_file = os.path.join(source, ".windows-label")
        if os.path.isfile(label_file):
            try:
                with open(label_file, encoding="ascii", errors="replace") as f:
                    label = f.read().strip()
                if label:
                    return label
            except OSError:
                pass
        if _ci_file(source, "setup.exe") or _ci_file(source, "install.exe"):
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
        elif label.upper() in PLAY_LABELS or label.upper().startswith("FF7DISC"):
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


def detect_language(folder):
    """fr, de or es from the language field archives, or an empty string."""
    for language, marker in LANGUAGE_MARKERS.items():
        if os.path.isfile(os.path.join(folder, *marker.split("/"))):
            return language
    return ""


DISC_NAMES = tuple("disk%d_%s.tex" % (number, part)
                   for number in (1, 2, 3) for part in ("a", "b", "x"))
DISC_OVER_NAMES = tuple("_over_%s.tex" % part
                        for part in ("a", "b", "c", "d", "e", "f", "la", "lb"))
CONDOR_NAMES = ("help.tim", "help_1.tim", "mes00.tex", "mes00a.tex", "mes00b.tex",
                "mes00c.tex", "mes00d.tex", "mes01.tex", "mes01a.tex", "mes01b.tex",
                "mes08.tex", "unit00.tex", "unit00a.tex", "unit00b.tex", "unit00c.tex",
                "unit00d.tex", "unit01.tex", "unit01a.tex", "unit01b.tex", "unit01c.tex")
SUB_NAMES = ("hud.tex", "huda.tex", "hudb.tex", "hudc.tex", "hudd.tex",
             "text.tex", "texta.tex", "textb.tex", "textc.tex", "textd.tex")


def _prefixed(name, prefix):
    """(rest, True) when NAME starts with PREFIX, else (name, False)."""
    if name.casefold().startswith(prefix.casefold()):
        return name[len(prefix):].casefold(), True
    return name, False


def _rename_disc(name, prefix):
    rest, prefixed = _prefixed(name, prefix)
    if not prefixed:
        return name
    if rest in DISC_NAMES:
        return rest
    if rest in DISC_OVER_NAMES:
        return "e" + rest
    return name


def _rename_condor(name, prefix):
    rest, prefixed = _prefixed(name, prefix)
    return "e" + rest if prefixed and rest in CONDOR_NAMES else name


def _rename_sub(name, prefix):
    rest, prefixed = _prefixed(name, prefix)
    return rest if prefixed and rest in SUB_NAMES else name


def _rename_snowboard(name, prefix):
    table = {
        prefix + "a.tex": "ea_k.tex",
        prefix + "b.tex": "eb_k.tex",
        prefix + "c.tex": "ec_k.tex",
        prefix + "g.tex": "eg_k.tex",
        prefix + "eita_k.tex": "eita_k.tex",
        prefix + "stamp0.tex": "estamp0.tex",
        prefix + "stamp1.tex": "estamp1.tex",
        prefix + "time1.tex": "time1.tex",
        prefix + "time2.tex": "time2.tex",
    }
    return table.get(name.casefold(), name)


def _convert_lgp(source, target, rename, progress=None, overlay=None):
    if not os.path.isfile(source):
        return False
    files = {entry.name.casefold(): entry for entry in lgp.read(source)}
    for entry in overlay or ():
        files[entry.name.casefold()] = entry
    entries = []
    for entry in files.values():
        renamed = rename(entry.toc_name)
        full = (entry.path + "\\" if entry.path else "") + renamed
        entries.append(lgp.Entry(full, entry.data))
    lgp.write(target, entries)
    if progress:
        progress(1, 1, os.path.basename(target))
    return True


def convert_to_english(target, language=None, backup=None, progress=None, resources_dir=None):
    """Convert a French, German or Spanish 1998 install to English file names.

    Returns the list of files created. The language originals are kept. If BACKUP is given,
    files that would be overwritten are copied there first.
    """
    target = os.path.abspath(os.fspath(target))
    language = language or detect_language(target)
    if not language:
        return []
    if language not in LANGUAGE_PARTS:
        raise GameInstallError("Unknown 1998 language: %s" % language)
    prefix, suffix, suffix2 = LANGUAGE_PARTS[language]
    backup = backup or os.path.join(target, "7H2.0-BACKUP", time.strftime("%Y%m%d%H%M%S"),
                                    "pre-english")
    os.makedirs(backup, exist_ok=True)
    data = os.path.join(target, "data")
    copies = [
        ("cd", "cr_%s.lgp" % suffix, "cr_us.lgp"),
        ("menu", "menu_%s.lgp" % suffix, "menu_us.lgp"),
        ("wm", "world_%s.lgp" % suffix, "world_us.lgp"),
        ("field", prefix + "flevel.lgp", "flevel.lgp"),
        ("minigame", prefix + "chocobo.lgp", "chocobo.lgp"),
        ("minigame", "high-%s.lgp" % suffix2, "high-us.lgp"),
    ]
    converted = []
    for folder, source_name, target_name in copies:
        source = os.path.join(data, folder, source_name)
        destination = os.path.join(data, folder, target_name)
        if not os.path.isfile(source):
            continue
        if os.path.isfile(destination):
            shutil.copy2(destination, os.path.join(backup, target_name))
        shutil.copy2(source, destination)
        converted.append(destination)
    repacks = [
        ("cd", "disc_%s.lgp" % suffix, "disc_us.lgp",
         lambda name: _rename_disc(name, prefix)),
        ("minigame", prefix + "condor.lgp", "condor.lgp",
         lambda name: _rename_condor(name, prefix)),
        ("minigame", "snowboard-%s.lgp" % suffix2, "snowboard-us.lgp",
         lambda name: _rename_snowboard(name, prefix)),
        ("minigame", prefix + "sub.lgp", "sub.lgp",
         lambda name: _rename_sub(name, prefix)),
    ]
    condor_trans = os.path.join(resources_dir, "Condor_Tran") if resources_dir else ""
    for folder, source_name, target_name, rename in repacks:
        source = os.path.join(data, folder, source_name)
        destination = os.path.join(data, folder, target_name)
        if not os.path.isfile(source):
            continue
        if os.path.isfile(destination):
            shutil.copy2(destination, os.path.join(backup, target_name))
        overlay = None
        if target_name == "condor.lgp" and os.path.isdir(condor_trans):
            overlay = lgp.entries_from_folder(condor_trans)
        if _convert_lgp(source, destination, rename, progress, overlay=overlay):
            converted.append(destination)
    return converted


def translate_condor(target, resources_dir):
    """Add the English Fort Condor graphics to a converted French, German or Spanish install.

    convert_to_english() does this itself when RESOURCES_DIR already exists; on a first install
    7th Heaven's resources arrive after the discs have been assembled.
    """
    language = detect_language(target)
    textures = os.path.join(resources_dir, "Condor_Tran")
    if not language or not os.path.isdir(textures):
        return False
    prefix = LANGUAGE_PARTS[language][0]
    folder = os.path.join(target, "data", "minigame")
    return _convert_lgp(os.path.join(folder, prefix + "condor.lgp"),
                        os.path.join(folder, "condor.lgp"),
                        lambda name: _rename_condor(name, prefix),
                        overlay=lgp.entries_from_folder(textures))


def apply_english_patch(target, patched_dir):
    """Copy 7th Heaven's patched 1.02 English executables into TARGET, keeping the old ones."""
    if not patched_dir or not os.path.isdir(patched_dir):
        return []
    target = os.path.abspath(os.fspath(target))
    backup = os.path.join(target, "7H2.0-BACKUP", time.strftime("%Y%m%d%H%M%S"), "patch")
    os.makedirs(backup, exist_ok=True)
    patched = []
    for name in ("ff7.exe", "FF7Config.exe"):
        source = _ci_file(patched_dir, name)
        if source is None:
            continue
        destination = os.path.join(target, name)
        if os.path.isfile(destination):
            shutil.copy2(destination, os.path.join(backup, name))
        shutil.copy2(source, destination)
        patched.append(name)
    return patched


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


def _language_folders(target):
    data = os.path.join(target, "data")
    try:
        names = [name for name in os.listdir(data) if name.casefold().startswith("lang-")]
    except OSError:
        return []
    names.sort(key=lambda name: (name.casefold() != "lang-en", name.casefold()))
    return [os.path.join(data, name) for name in names]


def _fill_language_files(target):
    """Copy battle and kernel files that an install keeps under data/lang-*/ into place."""
    copied = []
    for relative in REQUIRED_FILES:
        parts = relative.split("/")
        if parts[1] not in ("battle", "kernel"):
            continue
        destination = os.path.join(target, *parts)
        if os.path.isfile(destination):
            continue
        for language in _language_folders(target):
            candidate = os.path.join(language, *parts[1:])
            if os.path.isfile(candidate):
                os.makedirs(os.path.dirname(destination), exist_ok=True)
                shutil.copy2(candidate, destination)
                copied.append(relative)
                break
    return copied


def _copy_movies(target, play_sources, progress=None):
    # A language disc can carry its own copies under data/lang-*/movies, as 7th Heaven expects.
    copied = movies.copy_language_movies(target)
    for source in play_sources:
        added, _missing = movies.import_movies(source, target)
        copied.extend(added)
        if progress:
            progress(len(copied), 0, os.path.basename(source))
    return copied, movies.missing(movies.movie_folder(target))


def install_from_discs(target, install_source, play_sources, patched_dir=None, progress=None,
                       resources_dir=None):
    """Assemble a 1998 English install in TARGET from the Install Disc and play discs."""
    target = os.path.abspath(os.fspath(target))
    if os.path.exists(target) and (not os.path.isdir(target) or os.listdir(target)):
        raise GameInstallError("The install folder must be new or empty: %s" % target)
    if install_source is None:
        raise GameInstallError("The 1998 Install Disc was not found.")
    image, files = _source_objects(install_source)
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
        _fill_language_files(target)
        language = detect_language(target)
        converted = convert_to_english(target, language, progress=progress,
                                       resources_dir=resources_dir) if language else []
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
            "language": language,
            "converted": len(converted),
        }
    except Exception:
        if created_target:
            shutil.rmtree(target, ignore_errors=True)
        raise


def main(argv=None):
    parser = argparse.ArgumentParser(prog="game_install.py")
    sub = parser.add_subparsers(dest="command", required=True)
    find = sub.add_parser("find")
    find.add_argument("paths", nargs="+")
    install = sub.add_parser("install")
    install.add_argument("--target", required=True)
    install.add_argument("--install", required=True)
    install.add_argument("--play", action="append", default=[])
    install.add_argument("--patched")
    install.add_argument("--resources")
    patch = sub.add_parser("patch")
    patch.add_argument("--target", required=True)
    patch.add_argument("--patched", required=True)
    condor = sub.add_parser("condor")
    condor.add_argument("--target", required=True)
    condor.add_argument("--resources", required=True)
    args = parser.parse_args(argv)
    if args.command == "find":
        found = find_discs(args.paths)
        print(json.dumps(found, indent=2))
        return 0
    if args.command == "install":
        report = install_from_discs(
            args.target, args.install, args.play, patched_dir=args.patched,
            resources_dir=args.resources)
        print(json.dumps(report, indent=2))
        return 0
    if args.command == "patch":
        print(json.dumps(apply_english_patch(args.target, args.patched), indent=2))
        return 0
    if args.command == "condor":
        print(json.dumps(translate_condor(args.target, args.resources)))
        return 0
    return 2


if __name__ == "__main__":
    sys.exit(main())

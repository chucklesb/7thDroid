"""Install a 1998 PC FINAL FANTASY VII from its four CD images or extracted folders.

The Install Disc holds the game files and core data; the three play discs hold the movies.
This is the deterministic part of 7th Heaven's Game Converter: assemble a clean install in a
moddable folder, keep the stock executables in `7H2.0-BACKUP`, and turn them into the 1.02
English executable and config with the binary diffs in `assets/patches` (see `binpatch`).
"""

import argparse
import glob
import hashlib
import json
import os
import shutil
import sys
import time

if __package__:
    from . import binpatch, disc, lgp, movies
else:
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    from manager import binpatch, disc, lgp, movies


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


def _ci_relative(root, relative):
    """The file at RELATIVE (a path with `/`) under ROOT, matching every part without regard to case."""
    folder = root
    parts = relative.split("/")
    for part in parts[:-1]:
        folder = _ci_dir(folder, part)
        if folder is None:
            return None
    return _ci_file(folder, parts[-1])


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


def _candidate_key(candidate):
    if os.path.isdir(candidate):
        return "folder:" + os.path.realpath(candidate).casefold()
    try:
        return "image:" + disc.data_path(candidate).casefold()
    except disc.DiscError:
        return "path:" + os.path.realpath(candidate).casefold()


def find_discs(path):
    """The install disc and play discs in a folder or list of files, by volume label.

    An image file brings the other images in its folder along: picking one disc finds the rest of
    the set without making the person find all eight files. `missing` names the volume labels of
    the FF7 discs that are not there (FF7INSTALL, FF7DISC1-3).
    """
    paths = [os.fspath(path)] if isinstance(path, (str, bytes, os.PathLike)) else list(path)
    candidates = []
    folders = set()
    for entry in paths:
        if os.path.isdir(entry):
            folders.add(entry)
            if _source_label(entry):
                candidates.append(entry)
        else:
            candidates.append(entry)
            if disc.is_image(entry):
                folders.add(os.path.dirname(os.path.abspath(entry)))
    for folder in folders:
        try:
            names = sorted(os.listdir(folder), key=str.casefold)
        except OSError:
            continue
        for name in names:
            full = os.path.join(folder, name)
            if disc.is_image(full):
                candidates.append(full)
            elif os.path.isdir(full) and _source_label(full):
                candidates.append(full)
    # A sheet and its data file are the same disc. Keep the sheet, which knows the track layout.
    chosen = {}
    for candidate in candidates:
        label = _source_label(candidate)
        if not label:
            continue
        key = _candidate_key(candidate)
        previous = chosen.get(key)
        if previous is None or (disc.is_sheet(candidate) and not disc.is_sheet(previous[1])):
            chosen[key] = (label.upper(), candidate)
    install = None
    play = []
    unknown = []
    for label, candidate in chosen.values():
        if label == INSTALL_LABEL:
            install = candidate
        elif label in PLAY_LABELS or label.startswith("FF7DISC"):
            play.append((label, candidate))
        else:
            unknown.append((label, candidate))
    play.sort(key=lambda item: item[0])
    found = set()
    unnamed = 0
    for label, _candidate in play:
        if label in PLAY_LABELS:
            found.add(label)
        else:
            unnamed += 1
    missing = []
    if install is None:
        missing.append(INSTALL_LABEL)
    for label in PLAY_LABELS:
        if label in found:
            continue
        if unnamed:
            # A copied disc folder carries no volume label; it fills the next gap.
            unnamed -= 1
            continue
        missing.append(label)
    return {
        "install": install,
        "play": [item[1] for item in play],
        "unknown": unknown,
        "missing": missing,
    }


def detect_language(folder):
    """fr, de or es from the language field archives, or an empty string."""
    for language, marker in LANGUAGE_MARKERS.items():
        found = _ci_relative(folder, marker)
        if found and os.path.isfile(found):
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
        # the discs spell names in mixed case (`GCHOCOBO.lgp`); the files are found without regard to it
        source = _ci_file(os.path.join(data, folder), source_name)
        if source is None:
            continue
        destination = _ci_file(os.path.join(data, folder), target_name) \
            or os.path.join(data, folder, target_name)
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
    if resources_dir and not os.path.isdir(condor_trans):
        _warn_no_condor_textures(condor_trans)
    for folder, source_name, target_name, rename in repacks:
        source = _ci_file(os.path.join(data, folder), source_name)
        if source is None:
            continue
        destination = _ci_file(os.path.join(data, folder), target_name) \
            or os.path.join(data, folder, target_name)
        if os.path.isfile(destination):
            shutil.copy2(destination, os.path.join(backup, target_name))
        overlay = None
        if target_name == "condor.lgp" and os.path.isdir(condor_trans):
            overlay = lgp.entries_from_folder(condor_trans)
        if _convert_lgp(source, destination, rename, progress, overlay=overlay):
            converted.append(destination)
    return converted


def _warn_no_condor_textures(folder):
    """The English Fort Condor textures are bundled; a missing folder means a broken install."""
    print("warning: the English Fort Condor textures are missing (%s); "
          "the minigame keeps its original-language graphics" % folder, file=sys.stderr)


def translate_condor(target, resources_dir):
    """Add the English Fort Condor graphics to a converted French, German or Spanish install.

    convert_to_english() does this itself when it is given RESOURCES_DIR; this is for a game
    that was assembled without it.
    """
    language = detect_language(target)
    textures = os.path.join(resources_dir, "Condor_Tran")
    if not language:
        return False
    if not os.path.isdir(textures):
        _warn_no_condor_textures(textures)
        return False
    prefix = LANGUAGE_PARTS[language][0]
    folder = os.path.join(target, "data", "minigame")
    source = _ci_file(folder, prefix + "condor.lgp")
    if source is None:
        return False
    return _convert_lgp(source,
                        _ci_file(folder, "condor.lgp") or os.path.join(folder, "condor.lgp"),
                        lambda name: _rename_condor(name, prefix),
                        overlay=lgp.entries_from_folder(textures))


# SEVENTHDROID_PATCH_DIR lets tests use their own table; the real one is in assets/patches.
PATCH_DIR = os.environ.get("SEVENTHDROID_PATCH_DIR") or os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "assets", "patches")
PATCHED_FILES = ("ff7.exe", "FF7Config.exe")

# The 1998 game asks for a CD even when every file is installed. The known 1.02 builds all start
# their disc-check function with a load of the result and a return; replacing that five-byte load
# with `mov eax, 1` makes the check pass without a drive. The source hashes identify each build,
# and the result hashes keep the patch idempotent. This is the patch from PCGamingWiki for 1.02.
DISC_CHECK = {
    "141822081b3f24ea70be35d59449e0ca098881e3": bytes.fromhex("a138059a00"),  # English
    "684a0e87840138b4e02fc8edb9ae2e2591ce4982": bytes.fromhex("a138059a00"),  # official 1.02
    "d50c4ee34c33f08ebe7462a6c71b18b256831373": bytes.fromhex("a128239a00"),  # French
    "ac9d2e6dd5dc276c9590df6f61829bad72a31dff": bytes.fromhex("a1f8129a00"),  # German
    "8350c071d3ef7652a51cdfd76c28e40de5e4c6ff": bytes.fromhex("a1882d9a00"),  # Spanish
}
DISC_CHECK_RESULT = {
    "141822081b3f24ea70be35d59449e0ca098881e3": "2d79b75e24cf9795d852c9c0a9646b4c797fd6ab",
    "684a0e87840138b4e02fc8edb9ae2e2591ce4982": "8e3bd5d5398fc788df24e68c6978f124fe3b79e8",
    "d50c4ee34c33f08ebe7462a6c71b18b256831373": "4b5358e5f4901f141b6924c34ac7021f5e6e338e",
    "ac9d2e6dd5dc276c9590df6f61829bad72a31dff": "b346e16968483d964be878f817503961ce82d3e8",
    "8350c071d3ef7652a51cdfd76c28e40de5e4c6ff": "8f694c3b3391f55c7284d0fd32ef756189ee2c5a",
}
DISC_CHECK_PATCHED = bytes.fromhex("b801000000")


def load_patches(patch_dir=None):
    """The patch table: dicts with `file`, `from` and `to` (SHA-1 hex), `patch` (a path) and `note`."""
    patch_dir = patch_dir or PATCH_DIR
    try:
        with open(os.path.join(patch_dir, "manifest.json"), encoding="utf-8") as f:
            entries = json.load(f)["patches"]
    except (OSError, ValueError, KeyError) as e:
        raise GameInstallError("The 1.02 patch table is missing or damaged (%s)." % e) from e
    for entry in entries:
        entry["patch"] = os.path.join(patch_dir, entry["patch"])
    return entries


def _file_sha1(path):
    digest = hashlib.sha1()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def apply_english_patch(target, patch_dir=None, backup=None):
    """Turn TARGET's original `ff7.exe` and `FF7Config.exe` into the 1.02 English files.

    Each file is matched by its SHA-1 against the patch table, patched in memory and written only
    when the result has the expected SHA-1. A file already at 1.02 is left alone, and so is one
    that no patch knows (another language, or a file that was modified); both are reported. BACKUP,
    a folder, receives the originals that were replaced.

    Returns {"patched": [...], "current": [...], "unknown": [...]} of file names.
    """
    target = os.path.abspath(os.fspath(target))
    entries = load_patches(patch_dir)
    report = {"patched": [], "current": [], "unknown": []}
    for name in PATCHED_FILES:
        path = _ci_file(target, name)
        if path is None:
            continue
        sha = _file_sha1(path)
        if any(entry["file"] == name and (
                entry["to"] == sha
                or (name == "ff7.exe" and sha in DISC_CHECK_RESULT.values()))
               for entry in entries):
            report["current"].append(name)
            continue
        entry = next((e for e in entries if e["file"] == name and e["from"] == sha), None)
        if entry is None:
            report["unknown"].append(name)
            continue
        with open(path, "rb") as f:
            original = f.read()
        with open(entry["patch"], "rb") as f:
            diff = f.read()
        try:
            result = binpatch.apply(original, diff)
        except binpatch.PatchError as e:
            raise GameInstallError("Could not patch %s: %s." % (name, e)) from e
        if hashlib.sha1(result).hexdigest() != entry["to"]:
            raise GameInstallError("Could not patch %s: the result is not the 1.02 file." % name)
        if backup:
            os.makedirs(backup, exist_ok=True)
            shutil.copy2(path, os.path.join(backup, os.path.basename(path)))
        temporary = path + ".7thdroid"
        with open(temporary, "wb") as f:
            f.write(result)
        os.replace(temporary, path)
        report["patched"].append(name)
    return report


def apply_disc_check_patch(target, backup=None):
    """Make the known 1.02 executable pass FF7's CD check without a disc drive.

    Only a file whose SHA-1 is one of the known 1.02 builds is touched; an unknown or already
    patched file is left alone. Returns "patched", "current", "unknown" or "missing".
    """
    path = _ci_file(os.fspath(target), "ff7.exe")
    if path is None:
        return "missing"
    with open(path, "rb") as f:
        original = f.read()
    sha = hashlib.sha1(original).hexdigest()
    if sha in DISC_CHECK_RESULT.values():
        return "current"
    old = DISC_CHECK.get(sha)
    if old is None or original.count(old) != 1:
        return "unknown"
    result = original.replace(old, DISC_CHECK_PATCHED)
    expected = DISC_CHECK_RESULT.get(sha)
    if expected is not None and hashlib.sha1(result).hexdigest() != expected:
        raise GameInstallError("Could not patch the FF7 disc check: the result has an unexpected hash.")
    if backup and not os.path.exists(os.path.join(backup, "ff7.exe")):
        os.makedirs(backup, exist_ok=True)
        shutil.copy2(path, os.path.join(backup, "ff7.exe"))
    temporary = path + ".7thdroid"
    with open(temporary, "wb") as f:
        f.write(result)
    os.replace(temporary, path)
    return "patched"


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
        if _ci_relative(target, relative):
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


def install_from_discs(target, install_source, play_sources, patch_dir=None, progress=None,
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
        patch_report = apply_english_patch(target, patch_dir)
        disc_check = apply_disc_check_patch(target)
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
                            if _ci_relative(target, name) is None]
        if missing_required:
            raise GameInstallError(
                "The install is missing required game data: %s" % ", ".join(missing_required))
        return {
            "target": target,
            "backup": backup,
            "patched": patch_report["patched"],
            "unpatched": patch_report["unknown"],
            "disc_check": disc_check,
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
    install.add_argument("--patches", help="the folder with the patch table (default assets/patches)")
    install.add_argument("--resources")
    patch = sub.add_parser("patch")
    patch.add_argument("--target", required=True)
    patch.add_argument("--patches")
    condor = sub.add_parser("condor")
    condor.add_argument("--target", required=True)
    condor.add_argument("--resources", required=True)
    check = sub.add_parser("check")
    check.add_argument("--target", required=True)
    args = parser.parse_args(argv)
    if args.command == "find":
        found = find_discs(args.paths)
        print(json.dumps(found, indent=2))
        return 0
    if args.command == "install":
        report = install_from_discs(
            args.target, args.install, args.play, patch_dir=args.patches,
            resources_dir=args.resources)
        print(json.dumps(report, indent=2))
        return 0
    if args.command == "check":
        missing = [name for name in ("ff7.exe",) + REQUIRED_FILES
                   if _ci_relative(args.target, name) is None]
        print(json.dumps({"complete": not missing, "missing": missing}, indent=2))
        return 0 if not missing else 1
    if args.command == "patch":
        backup = os.path.join(os.path.abspath(args.target), "7H2.0-BACKUP",
                              time.strftime("%Y%m%d%H%M%S"), "patch")
        report = apply_english_patch(args.target, args.patches, backup)
        report["disc_check"] = apply_disc_check_patch(args.target, backup)
        print(json.dumps(report, indent=2))
        return 0
    if args.command == "condor":
        print(json.dumps(translate_condor(args.target, args.resources)))
        return 0
    return 2


if __name__ == "__main__":
    sys.exit(main())

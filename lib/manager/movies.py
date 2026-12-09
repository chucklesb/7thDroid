"""FINAL FANTASY VII's pre-rendered movies and importing the ones a game copy lacks.

7th Heaven's movie importer copies `.avi` files from the three 1998 PC discs into the game's
`data/movies` folder. The re-releases keep the same names, and some of them ship a few language
movies under `data/lang-*/movies` instead of `data/movies`. This module reads both places and
can copy missing files from a folder the user picks.
"""

import os
import shutil

from . import disc


class MovieError(Exception):
    pass


# From 7th Heaven's FF7FileLister.GetMovieFiles, in the order it lists them.
MOVIES = (
    "biglight.avi",
    "bike.avi",
    "biskdead.avi",
    "boogdemo.avi",
    "boogdown.avi",
    "boogstar.avi",
    "boogup.avi",
    "brgnvl.avi",
    "c_scene1.avi",
    "c_scene2.avi",
    "c_scene3.avi",
    "canon.avi",
    "canonh1p.avi",
    "canonh3f.avi",
    "canonht0.avi",
    "canonht1.avi",
    "canonht2.avi",
    "canonon.avi",
    "car_1209.avi",
    "d_ropego.avi",
    "d_ropein.avi",
    "dumcrush.avi",
    "earithdd.avi",
    "eidoslogo.avi",
    "ending1.avi",
    "ending2.avi",
    "ending3.avi",
    "Explode.avi",
    "fallpl.avi",
    "fcar.avi",
    "feelwin0.avi",
    "feelwin1.avi",
    "fship2.avi",
    "funeral.avi",
    "gelnica.avi",
    "gold1.avi",
    "gold2.avi",
    "gold3.avi",
    "gold4.avi",
    "gold5.avi",
    "gold6.avi",
    "gold7.avi",
    "gold7_2.avi",
    "greatpit.avi",
    "hiwind0.avi",
    "hwindfly.avi",
    "hwindjet.avi",
    "jairofal.avi",
    "jairofly.avi",
    "jenova_e.avi",
    "junair_d.avi",
    "junair_u.avi",
    "junelego.avi",
    "junelein.avi",
    "junin_go.avi",
    "junin_in.avi",
    "junon.avi",
    "junsea.avi",
    "last4_2.avi",
    "last4_3.avi",
    "last4_4.avi",
    "lastflor.avi",
    "lastmap.avi",
    "loslake1.avi",
    "lslmv.avi",
    "mainplr.avi",
    "meteofix.avi",
    "meteosky.avi",
    "mk8.avi",
    "mkup.avi",
    "monitor.avi",
    "mtcrl.avi",
    "mtnvl.avi",
    "mtnvl2.avi",
    "nivlsfs.avi",
    "northmk.avi",
    "nrcrl.avi",
    "nrcrl_b.avi",
    "nvlmk.avi",
    "ontrain.avi",
    "opening.avi",
    "parashot.avi",
    "phoenix.avi",
    "plrexp.avi",
    "rckethit0.avi",
    "rckethit1.avi",
    "rcketoff.avi",
    "rcktfail.avi",
    "setogake.avi",
    "smk.avi",
    "southmk.avi",
    "sqlogo.avi",
    "u_ropego.avi",
    "u_ropein.avi",
    "weapon0.avi",
    "weapon1.avi",
    "weapon2.avi",
    "weapon3.avi",
    "weapon4.avi",
    "weapon5.avi",
    "wh2e2.avi",
    "white2.avi",
    "zmind01.avi",
    "zmind02.avi",
    "zmind03.avi",
)

def movie_folder(game_folder):
    return os.path.join(os.fspath(game_folder), "data", "movies")


def missing(movies_folder):
    """The required movie names that MOVIES_FOLDER does not have, sorted."""
    folder = os.fspath(movies_folder)
    return sorted(name for name in MOVIES
                  if not os.path.isfile(os.path.join(folder, name)))


def status(game_folder):
    folder = movie_folder(game_folder)
    miss = missing(folder)
    return {
        "folder": folder,
        "required": len(MOVIES),
        "present": len(MOVIES) - len(miss),
        "missing": miss,
    }


def _lookup(folder, name):
    """A file called NAME in FOLDER, matching the name case-insensitively."""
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


def _subfolder(folder, name):
    direct = os.path.join(folder, name)
    if os.path.isdir(direct):
        return direct
    try:
        entries = os.listdir(folder)
    except OSError:
        return None
    wanted = name.casefold()
    for entry in entries:
        full = os.path.join(folder, entry)
        if entry.casefold() == wanted and os.path.isdir(full):
            return full
    return None


def source_file(source, name):
    """Where NAME lives under a picked folder: itself, movies/, or ff7/movies/."""
    source = os.fspath(source)
    folders = [source]
    for child in ("movies",):
        folder = _subfolder(source, child)
        if folder:
            folders.append(folder)
    ff7 = _subfolder(source, "ff7")
    if ff7:
        folder = _subfolder(ff7, "movies")
        if folder:
            folders.append(folder)
    for folder in folders:
        found = _lookup(folder, name)
        if found:
            return found
    return None


def _language_folders(game_folder):
    data = os.path.join(os.fspath(game_folder), "data")
    try:
        names = [name for name in os.listdir(data) if name.casefold().startswith("lang-")]
    except OSError:
        return []
    # Prefer English, then the rest in a stable order.
    names.sort(key=lambda name: (name.casefold() != "lang-en", name.casefold()))
    return [os.path.join(data, name, "movies") for name in names]


def language_movies(game_folder):
    """Missing movies that the game already ships under data/lang-*/movies, by name."""
    folder = movie_folder(game_folder)
    found = {}
    for name in missing(folder):
        for language_folder in _language_folders(game_folder):
            candidate = os.path.join(language_folder, name)
            if os.path.isfile(candidate):
                found[name] = candidate
                break
    return found


def copy_language_movies(game_folder):
    """Copy language copies of missing movies into data/movies; returns the names copied."""
    folder = movie_folder(game_folder)
    found = language_movies(game_folder)
    if not found:
        return []
    os.makedirs(folder, exist_ok=True)
    copied = []
    for name, source in sorted(found.items()):
        # Copied aside first: a half-written movie would count as present from then on.
        partial = os.path.join(folder, name + ".part")
        try:
            shutil.copy2(source, partial)
            os.replace(partial, os.path.join(folder, name))
        finally:
            if os.path.exists(partial):
                os.unlink(partial)
        copied.append(name)
    return copied


IMAGE_SUFFIXES = (".cue", ".bin", ".iso")


def image_files(source):
    """CUE/BIN/ISO files to try: SOURCE itself or the images directly inside a folder."""
    source = os.fspath(source)
    if os.path.isfile(source):
        return [source] if source.lower().endswith(IMAGE_SUFFIXES) else []
    try:
        names = sorted(os.listdir(source), key=str.casefold)
    except OSError:
        return []
    images = []
    referenced = set()
    for name in names:
        if name.lower().endswith(".cue"):
            path = os.path.join(source, name)
            images.append(path)
            try:
                with open(path, "r", encoding="latin-1") as f:
                    for line in f:
                        if line.strip().upper().startswith("FILE "):
                            referenced.add(line.split('"')[1].casefold()
                                            if '"' in line else line.split()[1].casefold())
            except OSError:
                pass
    for name in names:
        if name.lower().endswith((".bin", ".iso")) and name.casefold() not in referenced:
            images.append(os.path.join(source, name))
    return images


def _import_from_disc(path, folder, todo, direct):
    copied = []
    with disc.DiscImage(path) as image:
        if image.volume_label.upper() not in ("FF7DISC1", "FF7DISC2", "FF7DISC3"):
            if direct:
                raise MovieError("Not a Final Fantasy VII play disc: %s" % image.volume_label)
            return copied
        for name in todo:
            if os.path.isfile(os.path.join(folder, name)):
                continue
            entry = image.find_file("ff7/movies/" + name)
            if entry is not None:
                image.extract(entry, os.path.join(folder, name))
                copied.append(name)
    return copied


def import_movies(source, game_folder, progress=None):
    """Copy required movies that are missing from GAME_FOLDER out of SOURCE.

    SOURCE can be a CUE/BIN/ISO image, a folder with those images, the movie folder itself, a
    folder named movies, or a disc layout with `ff7/movies`. Existing files are never overwritten.
    Returns (copied, still_missing).
    """
    source = os.fspath(source)
    if not os.path.isdir(source) and not os.path.isfile(source):
        raise MovieError("The movie source is not a folder or an image: %s" % source)
    folder = movie_folder(game_folder)
    todo = missing(folder)
    if todo and not os.path.isdir(folder):
        raise MovieError("The game has no data/movies folder: %s" % folder)
    copied = []
    if os.path.isdir(source):
        for name in todo:
            found = source_file(source, name)
            if found:
                shutil.copy2(found, os.path.join(folder, name))
                copied.append(name)
    direct = os.path.isfile(source)
    for index, image_path in enumerate(image_files(source)):
        still = [name for name in todo if not os.path.isfile(os.path.join(folder, name))]
        if not still:
            break
        try:
            copied.extend(_import_from_disc(image_path, folder, still, direct))
        except disc.DiscError as e:
            if direct:
                raise MovieError("Could not read %s: %s" % (os.path.basename(image_path), e)) from e
        if progress:
            done = len(todo) - len([name for name in todo
                                    if not os.path.isfile(os.path.join(folder, name))])
            progress(done, len(todo), os.path.basename(image_path))
    return copied, missing(folder)

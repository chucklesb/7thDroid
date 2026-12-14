#!/usr/bin/env python3
"""FFNx, the game driver in the FF7 folder.

    ffnx.py generate FOLDER STEAM VERSION [FLAGS_JSON]
    ffnx.py exists SETTINGS_XML DRIVE_C
    ffnx.py driver SETTINGS_XML DRIVE_C
    ffnx.py install SOURCE FOLDER
    ffnx.py path SETTINGS_XML DRIVE_C TAG

SETTINGS_XML is 7thDroid's settings.xml; its FF7Exe names the game folder, which holds FFNx and
FFNx.toml. DRIVE_C is the prefix's drive_c; other drive letters go through the prefix's dosdevices.

generate - writes FOLDER's FFNx.toml from scratch, just before a launch. The old file is never read:
  a value left in it (by a mod's flags, an interrupted launch, a hand edit) cannot carry over. It is
  built from FFNx's shipped FFNx.toml (FFNx.toml.7thdroid-default, saved by install, or the bundled
  copy), then every FFNx setting 7thDroid shows (lib/manager/prefs.py) and the window size for the
  game's screen (lib/screen.py), the Auto renderer as Vulkan,
  enable_steam_achievements (on only when STEAM is 1, that is, 7thDroid runs under Steam), the music
  folder of a 1998 install (VERSION Original98), and last the JSON object of the active mods' FFNx
  keys. Only keys the template has are changed. Exits 3 when no template is available.
exists - only checks for that FFNx.toml (exit 0, or 3).
driver - prints FOLDER, STATE and ASSET_PREFIX, tab-separated. STATE is none (no FFNx yet),
  old (no FFNx_steam_api.dll: FFNx 1.24 or older, which the mod loader cannot work with),
  stale (the installed driver is not the bundled one: another build of FFNx, such as upstream's,
  whose version string is the same) or current. A folder with no bundled copy to compare with is
  never stale. ASSET_PREFIX names the bundled variant that fits.
install - unpacks an FFNx release zip, or copies an extracted release folder, into FOLDER. FFNx.pdb
  (debug symbols) is left out. FFNx.toml is the release's own, and a copy of it is kept as the
  template for generate. The driver and FFNx_steam_api.dll are copied last, so an interrupted install
  never looks current.
path - prints the Linux path of a path setting in settings.xml, such as LibraryLocation.
"""
import hashlib
import json
import os
import re
import sys
import zipfile
import xml.etree.ElementTree as ET

LINE = re.compile(r"^(\s*)([A-Za-z0-9_]+)(\s*=\s*)([^#\r\n]*?)(\s*(?:#[^\r\n]*)?)(\r?\n?)$")
KEY = re.compile(r"^(\s*)([A-Za-z0-9_]+)(\s*=\s*)(.*?)(\r?\n?)$", re.S)
STEAM_API = "FFNx_steam_api.dll"
DEFAULT_TOML = "FFNx.toml.7thdroid-default"
# Files earlier versions left beside FFNx.toml.
LEFTOVERS = ("FFNx.toml.7thdroid-backup", "FFNx.toml.7thdroid-bak", "FFNx.toml.7thdroid-restore")


def read_settings(settings, tags=("FF7Exe", "FF7InstalledVersion")):
    root = ET.parse(settings).getroot()
    return {tag: (root.findtext(tag) or "").strip() for tag in tags}


def windows_to_linux(path, drive_c):
    match = re.match(r"^([A-Za-z]):\\(.*)$", path)
    if not match:
        return None
    letter = match.group(1).lower()
    link = os.path.join(os.path.dirname(drive_c), "dosdevices", letter + ":")
    if os.path.exists(link):
        root = os.path.realpath(link)
    else:
        root = {"c": drive_c, "z": "/"}.get(letter)
    if root is None:
        return None
    return os.path.join(root, *[p for p in match.group(2).split("\\") if p])


def game_folder(settings, drive_c):
    """FF7Exe's folder, or ff7/workingdir in it: the 2026 and GOG releases' FFVII.exe is a launcher, and
    7th Heaven moves FF7Exe to ff7/workingdir only on the next Play (after a fresh install or an update)."""
    exe = windows_to_linux(read_settings(settings)["FF7Exe"], drive_c)
    if not exe:
        return None
    folder = os.path.dirname(exe)
    working = os.path.join(folder, "ff7", "workingdir")
    return working if os.path.isdir(working) else folder


def update(text, steam, wanted=None):
    """TEXT (an FFNx.toml) with WANTED applied and the launch's Steam setting."""
    values = dict(wanted or {})
    values["enable_steam_achievements"] = "true" if steam else "false"
    text, _applied = set_values(text, values)
    out = []
    for line in text.splitlines(keepends=True):
        match = LINE.match(line)
        # Auto picks Direct3D 12, which crashes on this stack; Vulkan works.
        if match and match.group(2) == "renderer_backend" and match.group(4) == "0":
            indent, key, eq, _value, comment, end = match.groups()
            line = indent + key + eq + "5" + comment + end
        out.append(line)
    return "".join(out)


def split_value(rest):
    """VALUE and the trailing comment of what follows a key's '=': a # inside quotes is not a comment."""
    quote, i = None, 0
    while i < len(rest):
        c = rest[i]
        if quote:
            if c == "\\" and quote == '"':
                i += 2
                continue
            if c == quote:
                quote = None
        elif c in "\"'":
            quote = c
        elif c == "#":
            value = rest[:i].rstrip()
            return value, rest[len(value):]
        i += 1
    value = rest.rstrip()
    return value, rest[len(value):]


def _toml_value(current, value):
    """Render VALUE the way the existing setting is written (quoted, bool, number or raw)."""
    if isinstance(value, list):
        if all(_is_number(item) for item in value):
            return "[" + ", ".join(str(item) for item in value) + "]"
        return "[" + ", ".join(
            '"%s"' % str(item).replace("\\", "\\\\").replace('"', '\\"')
            for item in value) + "]"
    text = str(value)
    stripped = current.strip()
    if stripped[:1] in ('"', "'"):
        quote = stripped[0]
        return quote + text.replace("\\", "\\\\").replace(quote, "\\" + quote) + quote
    if stripped.lower() in ("true", "false"):
        return "true" if text.strip().lower() in ("true", "1", "yes") else "false"
    if _is_number(stripped) and text.strip().lower() in ("true", "false"):
        return "1" if text.strip().lower() == "true" else "0"
    return text


def _is_number(text):
    try:
        float(text)
    except (TypeError, ValueError):
        return False
    return True


def set_values(text, updates):
    """Apply UPDATES to the settings already in TEXT; return (text, applied keys)."""
    out = []
    applied = []
    for line in text.splitlines(keepends=True):
        match = KEY.match(line)
        if match and not line.lstrip().startswith("#") and match.group(2) in updates:
            indent, key, eq, rest, end = match.groups()
            current, comment = split_value(rest)
            line = indent + key + eq + _toml_value(current, updates[key]) + comment + end
            applied.append(key)
        out.append(line)
    return "".join(out), applied


def write(path, text):
    with open(path + ".7thdroid", "w", encoding="utf-8", newline="") as f:
        f.write(text)
    os.replace(path + ".7thdroid", path)


def _read(path):
    with open(path, encoding="utf-8", errors="replace", newline="") as f:
        return f.read()


def bundle_dir():
    """The FFNx 7thDroid bundles (SEVENTHDROID_FFNX_DIR is the tests' and an offline build's override)."""
    return os.environ.get("SEVENTHDROID_FFNX_DIR") or os.path.join(
        os.path.dirname(os.path.abspath(__file__)), os.pardir, "assets", "ffnx")


def same_file(a, b):
    """True when both files have the same bytes (sizes first, then SHA-256)."""
    if os.path.getsize(a) != os.path.getsize(b):
        return False
    digests = []
    for path in (a, b):
        digest = hashlib.sha256()
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                digest.update(chunk)
        digests.append(digest.digest())
    return digests[0] == digests[1]


def template(folder, original98):
    """FFNx's shipped FFNx.toml: the copy install saved, else the one bundled with 7thDroid."""
    bundled = bundle_dir()
    name = "FFNx-FF7_1998" if original98 else "FFNx-Steam"
    for path in (os.path.join(folder, DEFAULT_TOML), os.path.join(bundled, name, "FFNx.toml")):
        if os.path.isfile(path):
            return _read(path)
    return None


def music_values(folder):
    """A 1998 install's music is the vgmstream pack, used when it holds .ogg files; the Steam releases
    are found by FFNx itself."""
    values = {"external_music_path": "music/vgmstream"}
    pack = os.path.join(folder, "music", "vgmstream")
    if os.path.isdir(pack) and any(n.lower().endswith(".ogg") for n in os.listdir(pack)):
        values["use_external_music"] = "true"
    return values


def generate(folder, steam, version, flags_file=None, screen=None):
    """Write FOLDER's FFNx.toml from the template, 7thDroid's settings and the mods' flags.

    SCREEN is the game's (width, height) when known; it sizes the window (prefs.window_size)."""
    original98 = version == "Original98"
    text = template(folder, original98)
    if text is None:
        print("%s: no FFNx.toml to start from" % folder, file=sys.stderr)
        return 3
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from manager import prefs
    wanted = music_values(folder) if original98 else {}
    wanted.update(prefs.Prefs().ffnx_values(screen))
    text = update(text, steam, wanted)
    if flags_file:
        with open(flags_file, encoding="utf-8") as f:
            text, _applied = set_values(text, json.load(f))
    write(os.path.join(folder, "FFNx.toml"), text)
    for name in LEFTOVERS:
        try:
            os.remove(os.path.join(folder, name))
        except FileNotFoundError:
            pass
    return 0


def _skip(relative):
    """FFNx.pdb is 160 MB of debug symbols; nothing at runtime reads it."""
    return os.path.basename(relative).casefold() == "ffnx.pdb"


def _order(relative):
    """Common files first, the driver next and FFNx_steam_api.dll last.

    `driver` calls a folder current only when both the driver and FFNx_steam_api.dll exist, so a
    cancelled install that got as far as the driver still looks old and is retried."""
    name = os.path.basename(relative).casefold()
    if name == "ffnx_steam_api.dll":
        return (2, relative)
    if name in ("ffnx.dll", "af3dn.p"):
        return (1, relative)
    return (0, relative)


def _copy(source, target):
    os.makedirs(os.path.dirname(target), exist_ok=True)
    with source as src, open(target + ".7thdroid", "wb") as dst:
        while True:
            chunk = src.read(1 << 20)
            if not chunk:
                break
            dst.write(chunk)
    os.replace(target + ".7thdroid", target)


def _install_zip(archive, top):
    with zipfile.ZipFile(archive) as z:
        entries = [entry for entry in z.infolist() if not entry.is_dir()]
        dirs = [entry for entry in z.infolist() if entry.is_dir()]
        for entry in entries + dirs:
            target = os.path.realpath(os.path.join(top, entry.filename))
            if os.path.isabs(entry.filename) or not (target == top or target.startswith(top + os.sep)):
                print("%s: %s is outside the game folder" % (archive, entry.filename), file=sys.stderr)
                return 1
        for entry in sorted(dirs, key=lambda entry: entry.filename):
            os.makedirs(os.path.join(top, entry.filename), exist_ok=True)
        for entry in sorted(entries, key=lambda entry: _order(entry.filename)):
            if _skip(entry.filename):
                continue
            with z.open(entry) as source:
                _copy(source, os.path.join(top, entry.filename))
    return 0


def _install_folder(source, top):
    files = []
    for root, folders, names in os.walk(source, followlinks=False):
        for name in list(folders):
            path = os.path.join(root, name)
            if os.path.islink(path):
                print("%s: %s is a symbolic link" % (source, path), file=sys.stderr)
                return 1
        for name in names:
            path = os.path.join(root, name)
            relative = os.path.relpath(path, source)
            if os.path.islink(path):
                print("%s: %s is a symbolic link" % (source, path), file=sys.stderr)
                return 1
            if not os.path.isfile(path):
                print("%s: %s is not a regular file" % (source, path), file=sys.stderr)
                return 1
            files.append(relative)
    for relative in files:
        target = os.path.realpath(os.path.join(top, relative))
        if os.path.isabs(relative) or not (target == top or target.startswith(top + os.sep)):
            print("%s: %s is outside the game folder" % (source, relative), file=sys.stderr)
            return 1
    for relative in sorted(files, key=_order):
        if _skip(relative):
            continue
        path = os.path.join(source, relative)
        with open(path, "rb") as handle:
            _copy(handle, os.path.join(top, relative))
    return 0


def install(source, folder):
    top = os.path.realpath(folder)
    os.makedirs(top, exist_ok=True)
    if os.path.isdir(source):
        status = _install_folder(source, top)
    elif os.path.isfile(source):
        status = _install_zip(source, top)
    else:
        print("%s: no such FFNx release" % source, file=sys.stderr)
        return 1
    if status != 0:
        return status
    toml = os.path.join(top, "FFNx.toml")
    if os.path.isfile(toml):
        write(os.path.join(top, DEFAULT_TOML), _read(toml))
    return 0


def main(argv):
    command, args = (argv[1:2] or [""])[0], argv[2:]
    if command == "install":
        return install(*args[:2])
    if command == "generate":
        folder, steam, version = args[:3]
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import screen
        return generate(folder, steam == "1", version, args[3] if len(args) > 3 else None,
                        screen.game_screen())
    if command == "path":
        settings, drive_c, tag = args[:3]
        path = windows_to_linux(read_settings(settings, (tag,))[tag], drive_c)
        if not path:
            return 1
        print(path)
        return 0
    if command not in ("exists", "driver"):
        print(__doc__, file=sys.stderr)
        return 2
    settings, drive_c = args[:2]
    folder = game_folder(settings, drive_c)
    if folder is None:
        print("FF7Exe in %s is not on a drive of this prefix" % settings, file=sys.stderr)
        return 1
    if command == "driver":
        info = read_settings(settings)
        original98 = info["FF7InstalledVersion"] == "Original98"
        driver = "FFNx.dll" if original98 else "AF3DN.P"
        prefix = "FFNx-FF7_1998" if original98 else "FFNx-Steam"
        installed = os.path.join(folder, driver)
        bundled = os.path.join(bundle_dir(), prefix, driver)
        if not os.path.isfile(installed):
            state = "none"
        elif not os.path.isfile(os.path.join(folder, STEAM_API)):
            state = "old"
        elif os.path.isfile(bundled) and not same_file(installed, bundled):
            state = "stale"
        else:
            state = "current"
        print("\t".join((folder, state, prefix)))
        return 0
    return 0 if os.path.isfile(os.path.join(folder, "FFNx.toml")) else 3


if __name__ == "__main__":
    sys.exit(main(sys.argv))

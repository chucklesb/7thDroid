"""Mod packages: reading `mod.xml` from a folder, a `.iro` or an archive.

A package is either a folder with mod.xml at its root, a plain `.iro`, or an archive (`.7z`/`.zip`)
that holds one or more `.iro` files or the mod's files directly. 7th Heaven installs a plain
`.iro` by moving it into the mod library and keeps archives' contents; the manager only needs to
read the manifest and a preview to show the mod.
"""

import os
import shutil
import subprocess
import tempfile
import zipfile
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field

from . import xmlutil
from .iro import IroArchive, IroError
from .model import ConfigOption, Mod, OptionValue, number


class PackageError(Exception):
    pass


@dataclass
class ModFolderInfo:
    folder: str = ""
    active_when: ET.Element = None
    active_when_attribute: str = ""


@dataclass
class ConditionalInfo:
    folder: str = ""
    active_when: ET.Element = None
    active_when_attribute: str = ""
    conditions: list = field(default_factory=list)


@dataclass
class ModInfo:
    mod: Mod = field(default_factory=Mod)
    source: str = ""
    preview_file: str = ""
    mod_folders: list = field(default_factory=list)
    mod_folder_infos: list = field(default_factory=list)
    conditionals: list = field(default_factory=list)
    config_options: list = field(default_factory=list)
    load_libraries: list = field(default_factory=list)
    load_assemblies: list = field(default_factory=list)
    load_plugins: list = field(default_factory=list)
    load_programs: list = field(default_factory=list)
    ffnx_config: ET.Element = None
    variables: list = field(default_factory=list)
    order_before: list = field(default_factory=list)
    order_after: list = field(default_factory=list)
    compatibility: ET.Element = None
    raw: bytes = b""

    def option(self, option_id):
        for option in self.config_options:
            if option.id.lower() == str(option_id).lower():
                return option
        return None


def _int(value, default=0):
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return default


def _read_mod_xml_from_iro(path):
    with IroArchive(path) as archive:
        if not archive.has("mod.xml"):
            raise PackageError("%s has no mod.xml" % path)
        return archive.read("mod.xml")


def _read_mod_xml_from_zip(path):
    try:
        with zipfile.ZipFile(path) as archive:
            names = archive.namelist()
            for name in names:
                if name.lower() == "mod.xml":
                    return archive.read(name)
            for name in names:
                if name.lower().endswith(".iro") and not name.endswith("/"):
                    with tempfile.NamedTemporaryFile(suffix=".iro", delete=False) as tmp:
                        tmp.write(archive.read(name))
                        temporary = tmp.name
                    try:
                        return _read_mod_xml_from_iro(temporary)
                    finally:
                        os.unlink(temporary)
    except zipfile.BadZipFile as e:
        raise PackageError("%s is not a zip file" % path) from e
    raise PackageError("%s has no mod.xml or .iro" % path)


def sevenzip():
    """DroidDeck's bundled 7z, or a system one. None when neither exists."""
    candidates = []
    tools = os.environ.get("DROIDDECK_MSITOOLS")
    if tools:
        candidates.append(os.path.join(tools, "7z"))
    candidates += [shutil.which(name) for name in ("7z", "7zz", "7za")]
    for candidate in candidates:
        if candidate and os.access(candidate, os.X_OK):
            return candidate
    return None


def _sevenzip_list(path):
    tool = sevenzip()
    if tool is None:
        raise PackageError("7z is needed to read %s" % path)
    result = subprocess.run([tool, "l", "-slt", "-ba", os.fspath(path)],
                            capture_output=True, text=True)
    if result.returncode != 0:
        raise PackageError("7z could not list %s: %s" % (path, result.stderr.strip()))
    return [line.split(" = ", 1)[1] for line in result.stdout.splitlines()
            if line.startswith("Path = ")]


def _sevenzip_read(path, member):
    tool = sevenzip()
    if tool is None:
        raise PackageError("7z is needed to read %s" % path)
    result = subprocess.run([tool, "e", "-so", "-bd", os.fspath(path), member],
                            capture_output=True)
    if result.returncode != 0:
        raise PackageError("7z could not read %s from %s" % (member, path))
    return result.stdout


def _sevenzip_extract(path, member):
    tool = sevenzip()
    if tool is None:
        raise PackageError("7z is needed to read %s" % path)
    directory = tempfile.mkdtemp(prefix="7thdroid-7z-")
    result = subprocess.run([tool, "e", "-y", "-bd", "-o" + directory, os.fspath(path), member],
                            capture_output=True)
    if result.returncode != 0:
        shutil.rmtree(directory, ignore_errors=True)
        raise PackageError("7z could not extract %s from %s" % (member, path))
    return os.path.join(directory, os.path.basename(member)), directory


def _read_mod_xml_from_7z(path):
    names = _sevenzip_list(path)
    for name in names:
        if os.path.basename(name).lower() == "mod.xml":
            return _sevenzip_read(path, name)
    for name in names:
        if name.lower().endswith(".iro"):
            temporary, directory = _sevenzip_extract(path, name)
            try:
                return _read_mod_xml_from_iro(temporary)
            finally:
                shutil.rmtree(directory, ignore_errors=True)
    raise PackageError("%s has no mod.xml or .iro" % path)


def read_mod_xml(source):
    """The bytes of a package's mod.xml, without unpacking the whole package."""
    source = os.fspath(source)
    if os.path.isdir(source):
        manifest = os.path.join(source, "mod.xml")
        if not os.path.isfile(manifest):
            raise PackageError("%s has no mod.xml" % source)
        with open(manifest, "rb") as f:
            return f.read()
    lowered = source.lower()
    if lowered.endswith(".iro"):
        try:
            return _read_mod_xml_from_iro(source)
        except IroError as e:
            raise PackageError(str(e)) from e
    if lowered.endswith(".zip"):
        return _read_mod_xml_from_zip(source)
    if lowered.endswith((".7z", ".rar")):
        return _read_mod_xml_from_7z(source)
    raise PackageError("%s is not a mod package" % source)


def _option(element):
    option = ConfigOption()
    option.name = xmlutil.text(element, "Name")
    option.id = xmlutil.text(element, "ID")
    option.type = xmlutil.text(element, "Type", "Bool")
    option.default = _int(xmlutil.text(element, "Default"))
    option.description = xmlutil.text(element, "Description")
    for value in element.findall("Option"):
        option.values.append(OptionValue(value=_int(value.get("Value")),
                                         name=(value.get("Name") or "").strip(),
                                         preview_file=(value.get("PreviewFile") or "").strip(),
                                         preview_audio=(value.get("PreviewAudio") or "").strip()))
    return option


def parse_mod_info(data, source="", name=None):
    data = bytes(data)
    try:
        root = ET.fromstring(data)
    except ET.ParseError as e:
        raise PackageError("mod.xml: %s" % e) from e
    if root.tag.lower() not in ("modinfo", "mod"):
        raise PackageError("mod.xml has an unexpected root <%s>" % root.tag)
    info = ModInfo(source=os.fspath(source) if source else "", raw=data)
    mod = info.mod
    mod.id = xmlutil.text(root, "ID")
    mod.name = name or xmlutil.text(root, "Name")
    mod.author = xmlutil.text(root, "Author")
    mod.description = xmlutil.text(root, "Description")
    mod.category = xmlutil.text(root, "Category")
    mod.link = xmlutil.text(root, "Link")
    mod.donation_link = xmlutil.text(root, "DonationLink")
    mod.latest.version = number(xmlutil.text(root, "Version", "1.00"))
    mod.latest.release_notes = xmlutil.text(root, "ReleaseNotes")
    mod.latest.release_date = xmlutil.text(root, "ReleaseDate")
    mod.game_languages = [item.text.strip() for item in root.findall("GameLanguage")
                          if item.text and item.text.strip()]
    info.preview_file = xmlutil.text(root, "PreviewFile")
    mod.latest.preview_image = info.preview_file
    info.mod_folders = [folder.get("Folder", "").strip() for folder in root.findall("ModFolder")]
    info.mod_folder_infos = [ModFolderInfo(
        folder=(folder.get("Folder") or "").strip(),
        active_when=folder.find("ActiveWhen"),
        active_when_attribute=(folder.get("ActiveWhen") or "").strip())
        for folder in root.findall("ModFolder")]
    for conditional in root.findall("Conditional"):
        info.conditionals.append(ConditionalInfo(
            folder=(conditional.get("Folder") or "").strip(),
            active_when=conditional.find("ActiveWhen"),
            active_when_attribute=(conditional.get("ActiveWhen") or "").strip(),
            conditions=[child for child in conditional if child.tag != "ActiveWhen"]))
    info.config_options = [_option(element) for element in root.findall("ConfigOption")]
    info.load_libraries = [(element.text or "").strip() for element in root.findall("LoadLibrary")]
    info.load_assemblies = [(element.text or "").strip() for element in root.findall("LoadAssembly")]
    info.load_plugins = [(element.text or "").strip() for element in root.findall("LoadPlugin")]
    programs = root.find("LoadPrograms")
    if programs is not None:
        for program in programs:
            info.load_programs.append({
                "path": xmlutil.text(program, "PathToProgram"),
                "args": xmlutil.text(program, "ProgramArgs"),
                "close_all": xmlutil.text(program, "CloseAllInstances").lower() == "true",
                "window_title": xmlutil.text(program, "WindowTitle"),
                "wait_for_window": xmlutil.text(program, "WaitForWindowToShow").lower() == "true",
                "timeout": _int(xmlutil.text(program, "WaitTimeOutInSeconds")),
            })
    info.ffnx_config = root.find("FFNxConfig")
    info.variables = [{"name": (item.get("Name") or "").strip(), "value": (item.text or "").strip()}
                      for item in root.findall("Variable")]
    constraints = root.find("OrderConstraints")
    if constraints is not None:
        info.order_before = [(item.text or "").strip() for item in constraints.findall("Before")]
        info.order_after = [(item.text or "").strip() for item in constraints.findall("After")]
    info.compatibility = root.find("Compatibility")
    return info


def read_mod_info(source, name=None):
    return parse_mod_info(read_mod_xml(source), source=source, name=name)

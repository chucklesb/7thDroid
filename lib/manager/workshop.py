"""7th Heaven's workshop: settings.xml, library.xml and the profiles.

These are the files 7th Heaven's manager writes and AppWrapper reads at launch. The manager
owns the same files, so every change is made in the existing tree: unknown elements and their
order survive a save.
"""

import os
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field

from . import catalog, paths, xmlutil
from .model import (InstalledItem, InstalledVersion, Library, Mod, Profile, ProfileItem,
                    ProfileSetting, Subscription, number)
from .package import PackageError, read_mod_info


class WorkshopError(Exception):
    pass


_PROFILE_NAME_INVALID = set('<>:"/\\|?*')
_WINDOWS_DEVICES = {"CON", "PRN", "AUX", "NUL"} \
    | {"COM%d" % number for number in range(1, 10)} \
    | {"LPT%d" % number for number in range(1, 10)}


def profile_name(name):
    """A profile name as a safe file name in 7th Heaven's profiles folder.

    7th Heaven uses the name for `<name>.xml`, so the Windows rules apply: no separators, no
    reserved device names, no trailing dot or space. The name is returned without surrounding
    whitespace; anything else is refused rather than rewritten.
    """
    if not isinstance(name, str):
        raise WorkshopError("A profile needs a name.")
    name = name.strip()
    if not name:
        raise WorkshopError("A profile needs a name.")
    if len(name) > 80:
        raise WorkshopError("A profile name can't be longer than 80 characters.")
    if any(ch in _PROFILE_NAME_INVALID or ord(ch) < 32 for ch in name):
        raise WorkshopError("A profile name can't contain < > : \" / \\ | ? * or control characters.")
    if name.endswith("."):
        raise WorkshopError("A profile name can't end with a dot.")
    if name.casefold().endswith(".xml"):
        raise WorkshopError("A profile name doesn't need the .xml extension.")
    if name.split(".")[0].upper() in _WINDOWS_DEVICES:
        raise WorkshopError("A profile can't have a reserved Windows device name.")
    return name


def _profile_stem(folder, name):
    """The existing profile whose file name matches NAME, ignoring case, or None."""
    try:
        entries = os.listdir(folder)
    except OSError:
        return None
    if name + ".xml" in entries:
        return name
    for entry in entries:
        stem, extension = os.path.splitext(entry)
        if extension.lower() == ".xml" and stem.casefold() == name.casefold():
            return stem
    return None


def _bool(value):
    return str(value).strip().lower() in ("true", "1", "yes")


class Settings:
    """7th Heaven's settings.xml."""

    def __init__(self, path, tree):
        self.path = os.fspath(path)
        self.tree = tree
        self.root = tree.getroot()

    @classmethod
    def load(cls, path):
        try:
            tree = xmlutil.parse(path)
        except (OSError, xmlutil.XmlError) as e:
            raise WorkshopError(str(e)) from e
        return cls(path, tree)

    @property
    def app_language(self):
        return xmlutil.text(self.root, "AppLanguage", "en")

    @property
    def library_location(self):
        return xmlutil.text(self.root, "LibraryLocation")

    @property
    def ff7_exe(self):
        return xmlutil.text(self.root, "FF7Exe")

    @property
    def ff7_version(self):
        return xmlutil.text(self.root, "FF7InstalledVersion", "Unknown")

    @property
    def ffnx_channel(self):
        return xmlutil.text(self.root, "FFNxUpdateChannel", "Stable")

    @property
    def current_profile(self):
        return xmlutil.text(self.root, "CurrentProfile", "Default")

    @property
    def extra_folders(self):
        return xmlutil.strings(self.root, "ExtraFolders")

    @property
    def options(self):
        return xmlutil.strings(self.root, "Options", "GeneralOptions")

    @property
    def subscriptions(self):
        found = []
        wrapper = self.root.find("Subscriptions")
        if wrapper is None:
            return found
        for item in wrapper.findall("Subscription"):
            found.append(Subscription(
                name=xmlutil.text(item, "Name"),
                url=xmlutil.text(item, "Url"),
                last_check=xmlutil.text(item, "LastSuccessfulCheck"),
                failures=int(number(xmlutil.text(item, "FailureCount"), 0)),
            ))
        return found

    @property
    def game_launch_settings(self):
        values = {}
        wrapper = self.root.find("GameLaunchSettings")
        if wrapper is not None:
            for child in wrapper:
                values[child.tag] = (child.text or "").strip()
        return values

    def set_library_location(self, value):
        xmlutil.set_text(self.root, "LibraryLocation", value)

    def set_current_profile(self, value):
        xmlutil.set_text(self.root, "CurrentProfile", value)

    def set_ff7_exe(self, value):
        xmlutil.set_text(self.root, "FF7Exe", value)

    def set_subscriptions(self, subscriptions):
        old = self.root.find("Subscriptions")
        wrapper = ET.Element("Subscriptions")
        for item in subscriptions:
            node = ET.SubElement(wrapper, "Subscription")
            if item.last_check:
                ET.SubElement(node, "LastSuccessfulCheck").text = item.last_check
            ET.SubElement(node, "FailureCount").text = str(item.failures)
            ET.SubElement(node, "Url").text = item.url
            ET.SubElement(node, "Name").text = item.name
        if old is not None:
            children = list(self.root)
            position = children.index(old)
            wrapper.tail = old.tail
            self.root.remove(old)
            self.root.insert(position, wrapper)
        else:
            self.root.append(wrapper)

    def save(self):
        xmlutil.write(self.tree, self.path)


def parse_profile(path, name=""):
    try:
        tree = xmlutil.parse(path)
    except (OSError, xmlutil.XmlError) as e:
        raise WorkshopError(str(e)) from e
    root = tree.getroot()
    profile = Profile(name=name or os.path.splitext(os.path.basename(os.fspath(path)))[0])
    items = root.find("Items")
    if items is not None:
        for node in items.findall("ProfileItem"):
            item = ProfileItem(
                mod_id=xmlutil.text(node, "ModID"),
                name=xmlutil.text(node, "Name"),
                category=xmlutil.text(node, "Category"),
                active=_bool(xmlutil.text(node, "IsModActive", "false")),
            )
            settings = node.find("Settings")
            if settings is not None:
                for setting in settings.findall("ProfileSetting"):
                    item.settings.append(ProfileSetting(
                        id=xmlutil.text(setting, "ID"),
                        value=int(number(xmlutil.text(setting, "Value"), 0)),
                    ))
            profile.items.append(item)
    return profile


def write_profile(profile, path):
    tree = ET.ElementTree(xmlutil.root("Profile"))
    items = ET.SubElement(tree.getroot(), "Items")
    for item in profile.items:
        node = ET.SubElement(items, "ProfileItem")
        ET.SubElement(node, "ModID").text = item.mod_id
        settings = ET.SubElement(node, "Settings")
        for setting in item.settings:
            entry = ET.SubElement(settings, "ProfileSetting")
            ET.SubElement(entry, "ID").text = setting.id
            ET.SubElement(entry, "Value").text = str(setting.value)
        ET.SubElement(node, "Name").text = item.name
        ET.SubElement(node, "Category").text = item.category
        ET.SubElement(node, "IsModActive").text = "true" if item.active else "false"
    xmlutil.write(tree, path)


def parse_library(path):
    try:
        tree = xmlutil.parse(path)
    except (OSError, xmlutil.XmlError) as e:
        raise WorkshopError(str(e)) from e
    root = tree.getroot()
    library = Library(default_update=xmlutil.text(root, "DefaultUpdate", "Notify"))
    items = root.find("Items")
    if items is not None:
        for node in items.findall("InstalledItem"):
            inst = InstalledItem(
                mod_id=xmlutil.text(node, "ModID"),
                cache_preview=xmlutil.text(node, "CachePreview"),
                update_type=xmlutil.text(node, "UpdateType"),
            )
            details = node.find("CachedDetails")
            if details is not None:
                inst.mod = catalog.mod_from_element(details)
            versions = node.find("Versions")
            if versions is not None:
                for version_node in versions.findall("InstalledVersion"):
                    details_node = version_node.find("VersionDetails")
                    version = InstalledVersion(
                        details=catalog.version_from_element(details_node),
                        location=xmlutil.text(version_node, "InstalledLocation"),
                    )
                    version.version = version.details.version
                    inst.versions.append(version)
            library.items.append(inst)
    pending = root.find("PendingDelete")
    if pending is not None:
        library.pending_delete = [item.text.strip() for item in pending.findall("string")
                                  if item.text and item.text.strip()]
    return library


@dataclass
class InstalledMod:
    id: str = ""
    name: str = ""
    version: str = "0"
    author: str = ""
    description: str = ""
    category: str = ""
    active: bool = False
    order: int = 0
    location: str = ""
    found: bool = True
    missing_reason: str = ""
    preview: str = ""


@dataclass
class InstalledView:
    profile_name: str = ""
    profile_exists: bool = False
    settings_exists: bool = False
    library_exists: bool = False
    mods: list = field(default_factory=list)

    @property
    def active(self):
        return [mod for mod in self.mods if mod.active and mod.found]

    @property
    def disabled(self):
        return [mod for mod in self.mods if not mod.active and mod.found]

    @property
    def missing(self):
        return [mod for mod in self.mods if not mod.found]


_RELEASE_LABELS = {
    "Steam": "Steam (2013 release)",
    "SteamReRelease": "Steam (2026 release)",
    "GOG": "GOG",
    "Original98": "1998 CD-ROM release",
    "WindowsStore": "Windows Store",
}


def release_label(version):
    return _RELEASE_LABELS.get(version, "FINAL FANTASY VII")


class Workshop:
    """The workshop of one 7th Heaven prefix."""

    def __init__(self, compatdata):
        self.compatdata = os.fspath(compatdata)
        self.drive_c = paths.drive_c(self.compatdata)
        self.workshop = paths.workshop_dir(self.compatdata)
        self.settings = None
        self.library = None

    def settings_path(self):
        return paths.settings_path(self.compatdata)

    def library_path(self):
        return paths.library_path(self.compatdata)

    def load(self):
        if not os.path.isfile(self.settings_path()):
            raise WorkshopError("7th Heaven's settings.xml is missing: %s" % self.settings_path())
        self.settings = Settings.load(self.settings_path())
        return self

    def profile_names(self):
        folder = paths.profiles_dir(self.compatdata)
        try:
            return sorted(os.path.splitext(name)[0] for name in os.listdir(folder)
                          if name.lower().endswith(".xml"))
        except OSError:
            return []

    def select_profile(self, name):
        """Make an existing profile current: `CurrentProfile` in settings.xml, nothing else."""
        name = profile_name(name)
        if self.settings is None:
            self.load()
        found = _profile_stem(paths.profiles_dir(self.compatdata), name)
        if found is None:
            raise WorkshopError("The profile %s does not exist." % name)
        if self.settings.current_profile != found:
            self.settings.set_current_profile(found)
            self.settings.save()
        return found

    def create_profile(self, name):
        """Create an empty profile; the caller selects it when it should be used."""
        name = profile_name(name)
        folder = paths.profiles_dir(self.compatdata)
        if _profile_stem(folder, name) is not None:
            raise WorkshopError("The profile %s already exists." % name)
        os.makedirs(folder, exist_ok=True)
        path = paths.profile_path(self.compatdata, name)
        write_profile(Profile(name=name), path)
        return name

    def delete_profile(self, name):
        """Delete a profile file. The current profile can't be deleted."""
        name = profile_name(name)
        if self.settings is None:
            self.load()
        folder = paths.profiles_dir(self.compatdata)
        found = _profile_stem(folder, name)
        if found is None:
            raise WorkshopError("The profile %s does not exist." % name)
        if found.casefold() == self.settings.current_profile.casefold():
            raise WorkshopError("The current profile can't be deleted. Select another profile first.")
        os.unlink(paths.profile_path(self.compatdata, found))
        return found

    def load_profile(self, name=None):
        if name is None:
            name = self.settings.current_profile if self.settings else "Default"
        path = paths.profile_path(self.compatdata, name)
        if not os.path.isfile(path):
            return Profile(name=name)
        return parse_profile(path, name)

    def load_library(self):
        if self.library is None:
            if not os.path.isfile(self.library_path()):
                self.library = Library()
            else:
                self.library = parse_library(self.library_path())
        return self.library

    def library_folder(self):
        if self.settings is None:
            return None
        return paths.windows_to_linux(self.settings.library_location, self.drive_c)

    def _location(self, installed):
        folder = self.library_folder()
        if not folder or not installed.location:
            return ""
        return os.path.join(folder, installed.location)

    def _details(self, installed):
        if installed.mod.name:
            return installed.mod
        location = self._location(installed)
        if not location or not os.path.exists(location):
            return installed.mod
        try:
            return read_mod_info(location, name=installed.mod.name or None).mod
        except (PackageError, OSError):
            return installed.mod

    def installed_view(self):
        view = InstalledView(
            settings_exists=self.settings is not None,
            profile_exists=False,
            library_exists=os.path.isfile(self.library_path()),
        )
        if self.settings is None:
            return view
        profile = self.load_profile()
        view.profile_name = profile.name
        view.profile_exists = os.path.isfile(paths.profile_path(self.compatdata, profile.name))
        library = self.load_library()
        installed = library.by_id()
        seen = set()
        for index, item in enumerate(profile.items, start=1):
            seen.add(item.mod_id)
            record = installed.get(item.mod_id)
            if record is None:
                view.mods.append(InstalledMod(id=item.mod_id, name=item.name or item.mod_id,
                                              active=item.active, order=index, found=False,
                                              missing_reason="not installed in the mod library"))
                continue
            details = self._details(record)
            location = self._location(record)
            found = bool(location) and os.path.exists(location)
            view.mods.append(InstalledMod(
                id=item.mod_id,
                name=details.name or item.name or item.mod_id,
                version=str(record.version) if record.version else "0",
                author=details.author,
                description=details.description,
                category=details.category or item.category,
                active=item.active,
                order=index,
                location=location,
                found=found,
                missing_reason="" if found else "the mod's files are missing from the mod library",
                preview=details.latest.preview_image,
            ))
        extras = [record for mod_id, record in installed.items() if mod_id not in seen]
        for record in sorted(extras, key=lambda r: (r.mod.name or r.mod_id).casefold()):
            details = self._details(record)
            location = self._location(record)
            found = bool(location) and os.path.exists(location)
            view.mods.append(InstalledMod(
                id=record.mod_id,
                name=details.name or record.mod_id,
                version=str(record.version) if record.version else "0",
                author=details.author,
                description=details.description,
                category=details.category,
                active=False,
                order=0,
                location=location,
                found=found,
                missing_reason="" if found else "the mod's files are missing from the mod library",
                preview=details.latest.preview_image,
            ))
        return view

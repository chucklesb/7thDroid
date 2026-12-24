"""7th Heaven's workshop: settings.xml, library.xml and the profiles.

These are the files 7th Heaven's manager writes and reads. The manager
owns the same files, so every change is made in the existing tree: unknown elements and their
order survive a save.
"""

import html
import os
import re
import shutil
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field

from . import catalog, controls, library, loader, paths, xmlutil
from .iro import IroArchive, IroError
from .model import (ConfigOption, Library, Profile, ProfileItem, ProfileSetting, Subscription,
                    number)
from .package import PackageError, read_mod_info


class WorkshopError(Exception):
    pass


class OrderConstraintError(WorkshopError):
    pass


# The general options the app shows, as a fresh install has them (assets/settings.xml.in).
OPTION_DEFAULTS = {
    "AutoActiveNewMods": True,
    "AutoImportMods": True,
    "AutoSortMods": True,
    "AutoUpdateMods": False,
    "BypassCompatibility": False,
}

MOD_CATEGORY_ORDER = {
    "miscellaneous": 0,
    "animations": 1,
    "battle models": 2,
    "battle textures": 3,
    "field models": 4,
    "field textures": 5,
    "gameplay": 6,
    "media": 7,
    "minigames": 8,
    "spell textures": 9,
    "user interface": 10,
    "world models": 11,
    "world textures": 12,
    "shaders": 13,
    "unknown": 14,
}


def category_order(category):
    """7th Heaven's ModLoadOrder.Get: unknown categories load after every known one."""
    name = (category or "").strip().casefold()
    if not name:
        return MOD_CATEGORY_ORDER["unknown"]
    return MOD_CATEGORY_ORDER.get(name, MOD_CATEGORY_ORDER["unknown"])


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

    def set_game_launch_value(self, tag, value):
        """Set a GameLaunchSettings value, keeping the rest of the element in place."""
        wrapper = self.root.find("GameLaunchSettings")
        if wrapper is None:
            wrapper = ET.SubElement(self.root, "GameLaunchSettings")
        return xmlutil.set_text(wrapper, tag, value)

    def set_library_location(self, value):
        xmlutil.set_text(self.root, "LibraryLocation", value)

    def set_current_profile(self, value):
        xmlutil.set_text(self.root, "CurrentProfile", value)

    def set_ff7_exe(self, value):
        xmlutil.set_text(self.root, "FF7Exe", value)

    @property
    def subscribed_urls(self):
        return xmlutil.strings(self.root, "SubscribedUrls")

    def set_subscribed_urls(self, urls):
        self._replace_strings("SubscribedUrls", urls)

    def set_option(self, name, enabled):
        """Turn one of 7th Heaven's general options on or off."""
        wrapper = self.root.find("Options")
        if wrapper is None:
            wrapper = ET.SubElement(self.root, "Options")
        found = [entry for entry in wrapper.findall("GeneralOptions")
                 if (entry.text or "").strip() == name]
        if enabled and not found:
            ET.SubElement(wrapper, "GeneralOptions").text = name
        elif not enabled:
            for entry in found:
                wrapper.remove(entry)

    def _replace_strings(self, tag, values):
        old = self.root.find(tag)
        wrapper = ET.Element(tag)
        for value in values:
            ET.SubElement(wrapper, "string").text = value
        if old is not None:
            children = list(self.root)
            position = children.index(old)
            wrapper.tail = old.tail
            self.root.remove(old)
            self.root.insert(position, wrapper)
        else:
            self.root.append(wrapper)

    def add_subscription(self, name, url):
        """Add a subscription, updating the URL list the way 7th Heaven serializes it."""
        url = (url or "").strip()
        if url and not url.lower().startswith("iros://") and "://" in url:
            url = catalog.iros_url(url)
        subs = self.subscriptions
        for subscription in subs:
            if subscription.url.strip().casefold() == url.strip().casefold():
                subscription.name = name or subscription.name
                self.set_subscriptions(subs)
                return subscription
        subs.append(Subscription(name=name, url=url))
        self.set_subscriptions(subs)
        return subs[-1]

    def remove_subscription(self, url_or_name):
        key = str(url_or_name or "").strip().casefold()
        kept = [subscription for subscription in self.subscriptions
                if subscription.url.strip().casefold() != key
                and subscription.name.strip().casefold() != key]
        if len(kept) == len(self.subscriptions):
            raise WorkshopError("No subscription matches %s." % url_or_name)
        self.set_subscriptions(kept)

    def set_subscriptions(self, subscriptions):
        wrapper = self.root.find("Subscriptions")
        nodes = {}
        if wrapper is not None:
            for node in wrapper.findall("Subscription"):
                nodes[xmlutil.text(node, "Url").strip().casefold()] = node
        else:
            wrapper = ET.Element("Subscriptions")
            self.root.append(wrapper)
        wanted = set()
        for item in subscriptions:
            key = (item.url or "").strip().casefold()
            if not key:
                continue
            wanted.add(key)
            node = nodes.get(key)
            if node is None:
                node = ET.SubElement(wrapper, "Subscription")
            if item.last_check:
                xmlutil.set_text(node, "LastSuccessfulCheck", item.last_check, before="FailureCount")
            else:
                xmlutil.remove(node, "LastSuccessfulCheck")
            xmlutil.set_text(node, "FailureCount", str(item.failures))
            xmlutil.set_text(node, "Url", item.url)
            xmlutil.set_text(node, "Name", item.name)
        for key, node in nodes.items():
            if key not in wanted:
                wrapper.remove(node)
        self.set_subscribed_urls([item.url for item in subscriptions if item.url])

    def save(self):
        xmlutil.write(self.tree, self.path)


def _profile_from_root(root, name=""):
    profile = Profile(name=name)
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


def parse_profile(path, name=""):
    try:
        tree = xmlutil.parse(path)
    except (OSError, xmlutil.XmlError) as e:
        raise WorkshopError(str(e)) from e
    root = tree.getroot()
    return _profile_from_root(root, name or os.path.splitext(os.path.basename(os.fspath(path)))[0])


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
    os.makedirs(os.path.dirname(os.fspath(path)), exist_ok=True)
    xmlutil.write(tree, path)


class ProfileFile:
    """A profile file's XML tree, edited in place so unknown elements survive."""

    def __init__(self, path, name, tree=None):
        self.path = os.fspath(path) if path else None
        self.name = name
        if tree is None:
            tree = ET.ElementTree(xmlutil.root("Profile"))
            ET.SubElement(tree.getroot(), "Items")
        self.tree = tree
        self.root = tree.getroot()
        self.profile = _profile_from_root(self.root, name)

    @classmethod
    def load(cls, path, name=""):
        try:
            tree = xmlutil.parse(path)
        except (OSError, xmlutil.XmlError) as e:
            raise WorkshopError(str(e)) from e
        return cls(path, name or os.path.splitext(os.path.basename(os.fspath(path)))[0], tree)

    # -- tree helpers ---------------------------------------------------------------------

    def _items(self, create=False):
        node = self.root.find("Items")
        if node is None and create:
            node = ET.Element("Items")
            self.root.insert(0, node)
        return node

    @staticmethod
    def _settings(item_node, create=False):
        node = item_node.find("Settings")
        if node is None and create:
            node = ET.Element("Settings")
            children = list(item_node)
            item_node.insert(1 if children else 0, node)
        return node

    def _node(self, mod_id):
        items = self._items()
        if items is None:
            return None
        key = str(mod_id).strip().casefold()
        for node in items.findall("ProfileItem"):
            if xmlutil.text(node, "ModID").casefold() == key:
                return node
        return None

    def _refresh(self):
        self.profile = _profile_from_root(self.root, self.name)
        return self.profile

    # -- reading --------------------------------------------------------------------------

    def get(self, mod_id):
        return self.profile.get(mod_id)

    def index(self, mod_id):
        key = str(mod_id).strip().casefold()
        for position, item in enumerate(self.profile.items):
            if item.mod_id.strip().casefold() == key:
                return position
        return None

    def has(self, mod_id):
        return self._node(mod_id) is not None

    # -- writing --------------------------------------------------------------------------

    def add(self, item):
        """Append ITEM; a profile item for an already-listed mod is left alone."""
        if self.has(item.mod_id):
            return self._node(item.mod_id)
        items = self._items(create=True)
        node = ET.SubElement(items, "ProfileItem")
        ET.SubElement(node, "ModID").text = item.mod_id
        self._settings(node, create=True)
        ET.SubElement(node, "Name").text = item.name
        ET.SubElement(node, "Category").text = item.category
        ET.SubElement(node, "IsModActive").text = "true" if item.active else "false"
        self._refresh()
        return node

    def set_active(self, mod_id, active):
        node = self._node(mod_id)
        if node is None:
            raise WorkshopError("The profile %s does not list %s." % (self.name, mod_id))
        xmlutil.set_text(node, "IsModActive", "true" if active else "false")
        self._refresh()

    def set_name_category(self, mod_id, name=None, category=None):
        node = self._node(mod_id)
        if node is None:
            return
        if name is not None:
            xmlutil.set_text(node, "Name", name)
        if category is not None:
            xmlutil.set_text(node, "Category", category)
        self._refresh()

    def set_settings(self, mod_id, settings):
        node = self._node(mod_id)
        if node is None:
            raise WorkshopError("The profile %s does not list %s." % (self.name, mod_id))
        wrapper = self._settings(node, create=True)
        existing = {}
        for entry in wrapper.findall("ProfileSetting"):
            existing.setdefault(xmlutil.text(entry, "ID").casefold(), []).append(entry)
        keep = set()
        for setting in settings:
            key = str(setting.id).casefold()
            entries = existing.get(key)
            if entries:
                entry = entries[0]
                xmlutil.set_text(entry, "ID", setting.id)
                xmlutil.set_text(entry, "Value", str(setting.value))
                for duplicate in entries[1:]:
                    wrapper.remove(duplicate)
            else:
                entry = ET.SubElement(wrapper, "ProfileSetting")
                ET.SubElement(entry, "ID").text = setting.id
                ET.SubElement(entry, "Value").text = str(setting.value)
            keep.add(key)
        for key, entries in existing.items():
            if key not in keep:
                for entry in entries:
                    wrapper.remove(entry)
        self._refresh()

    def move(self, mod_id, offset):
        """Move the item OFFSET places; None when it would leave the list."""
        items = self._items()
        if items is None:
            return None
        nodes = list(items.findall("ProfileItem"))
        node = self._node(mod_id)
        if node is None:
            raise WorkshopError("The profile %s does not list %s." % (self.name, mod_id))
        index = nodes.index(node)
        target = index + offset
        if target < 0 or target >= len(nodes) or offset == 0:
            return None
        nodes.remove(node)
        nodes.insert(target, node)
        for other in list(items):
            if other.tag == "ProfileItem":
                items.remove(other)
        for other in nodes:
            items.append(other)
        self._refresh()
        return target

    def set_order(self, mod_ids):
        items = self._items()
        if items is None:
            return
        nodes = {}
        for node in items.findall("ProfileItem"):
            nodes.setdefault(xmlutil.text(node, "ModID").casefold(), node)
        ordered = []
        for mod_id in mod_ids:
            node = nodes.pop(str(mod_id).strip().casefold(), None)
            if node is not None:
                ordered.append(node)
        ordered += list(nodes.values())
        for node in list(items):
            if node.tag == "ProfileItem":
                items.remove(node)
        for node in ordered:
            items.append(node)
        self._refresh()

    def remove(self, mod_id):
        """Remove every profile entry for MOD_ID; returns how many were removed."""
        items = self._items()
        if items is None:
            return 0
        key = str(mod_id).strip().casefold()
        removed = [node for node in items.findall("ProfileItem")
                   if xmlutil.text(node, "ModID").casefold() == key]
        for node in removed:
            items.remove(node)
        if removed:
            self._refresh()
        return len(removed)

    def save(self):
        if not self.path:
            raise WorkshopError("The profile has no file to save.")
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        xmlutil.write(self.tree, self.path)


def parse_library(path):
    try:
        return library.parse(path)
    except library.LibraryError as e:
        raise WorkshopError(str(e)) from e


_HEADING = re.compile(r"^\s*[=\-~*#_]{2,}\s*(.*?)\s*[=\-~*#_]{2,}\s*$")


def option_heading(option):
    """The title when OPTION only heads the options below it, as in "=====Main Options=====".

    Mods mark sections with an option that has nothing to choose. None for a real option.
    """
    if len(option.values) > 1:
        return None
    name = (option.name or option.id).strip()
    match = _HEADING.match(name)
    if match:
        return match.group(1)
    return name if option.type.strip().lower() == "list" else None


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
    in_profile: bool = False
    settings: list = field(default_factory=list)
    options: list = field(default_factory=list)


@dataclass
class ModOption:
    option: ConfigOption = field(default_factory=ConfigOption)
    value: int = 0


@dataclass
class ModRemoval:
    mod_id: str = ""
    profile_removed: int = 0
    files_deleted: list = field(default_factory=list)
    pending_delete: list = field(default_factory=list)
    skipped: list = field(default_factory=list)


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


def _version_allowed(installed_version, require):
    """CompatEntry.AppliesTo: Versions or a MinVersion/MaxVersion range."""
    versions = (require.get("Versions") or "").strip()
    minimum = (require.get("MinVersion") or "").strip()
    maximum = (require.get("MaxVersion") or "").strip()
    if not versions and not minimum and not maximum:
        return True
    listed = [number(entry) for entry in versions.replace(",", " ").split() if entry.strip()]
    if listed and installed_version in listed:
        return True
    if minimum and installed_version >= number(minimum):
        return True if not maximum else installed_version <= number(maximum)
    if maximum and installed_version <= number(maximum):
        return True
    return False


GAME_LANGUAGES = (("en", "English"), ("fr", "French"), ("de", "German"),
                  ("es", "Spanish"), ("ja", "Japanese"))

# 7th Heaven shows the language selector for these editions (GameLauncher.cs).
LANGUAGE_EDITIONS = ("SteamReRelease", "WindowsStore", "GOG")


def normalize_game_language(value):
    """A mod.xml/ff7 language code; unknown values fall back to English."""
    code = (value or "").strip().casefold()
    if code in ("fr", "de", "es", "ja"):
        return code
    if code == "ff7_ja":
        return "ja"
    return "en"


def _dedupe_messages(messages):
    found = []
    for message in messages:
        if message not in found:
            found.append(message)
    return found


def _version_range(require):
    parts = []
    if (require.get("Versions") or "").strip():
        parts.append(require.get("Versions").strip())
    if (require.get("MinVersion") or "").strip() or (require.get("MaxVersion") or "").strip():
        parts.append("%s-%s" % (require.get("MinVersion") or "any",
                                require.get("MaxVersion") or "any"))
    return " or ".join(parts) or "any"


class Workshop:
    """The workshop of one 7thDroid prefix."""

    def __init__(self, compatdata):
        self.compatdata = os.fspath(compatdata)
        self.drive_c = paths.drive_c(self.compatdata)
        self.workshop = paths.workshop_dir(self.compatdata)
        self.settings = None
        self.library = None
        self.library_file = None
        self._modinfo_cache = {}

    def settings_path(self):
        return paths.settings_path(self.compatdata)

    def library_path(self):
        return paths.library_path(self.compatdata)

    def load(self):
        if not os.path.isfile(self.settings_path()):
            raise WorkshopError("settings.xml is missing: %s" % self.settings_path())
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

    def library_file_object(self):
        """The editable library tree; the model stays the same object as load_library()."""
        if self.library_file is None:
            try:
                self.library_file = library.LibraryFile.load_or_create(self.library_path())
            except library.LibraryError as e:
                raise WorkshopError(str(e)) from e
            self.library = self.library_file.library
        return self.library_file

    def library_folder(self):
        if self.settings is None:
            return None
        return paths.windows_to_linux(self.settings.library_location, self.drive_c)

    def game_language(self):
        """The selected game language, English for editions without a selector."""
        if self.settings is None:
            self.load()
        if self.settings.ff7_version not in LANGUAGE_EDITIONS:
            return "en"
        return normalize_game_language(
            self.settings.game_launch_settings.get("SelectedGameLanguage", "en"))

    def set_game_language(self, language):
        if self.settings is None:
            self.load()
        code = normalize_game_language(language)
        self.settings.set_game_launch_value("SelectedGameLanguage", code)
        self.settings.save()
        return code

    def set_option(self, name, enabled):
        """Save a general option; AutoUpdateMods also moves every installed mod's policy."""
        if self.settings is None:
            self.load()
        self.settings.set_option(name, enabled)
        self.settings.save()
        if name == "AutoUpdateMods":
            library_file = self.library_file_object()
            library_file.set_default_update("Install" if enabled else "Notify")
            library_file.save()
            self.library = library_file.library

    def reset_settings(self):
        """The general options and the controls preset as a fresh install has them.

        Only new mods take the default update policy: the installed ones keep the player's choice. The
        game language stays, because changing it can deactivate mods."""
        if self.settings is None:
            self.load()
        for name, enabled in OPTION_DEFAULTS.items():
            self.settings.set_option(name, enabled)
        self.settings.save()
        library_file = self.library_file_object()
        library_file.set_default_update("Install" if OPTION_DEFAULTS["AutoUpdateMods"] else "Notify",
                                        installed=False)
        library_file.save()
        self.library = library_file.library
        self._select_default_preset()

    def _select_default_preset(self):
        names = [file for _display, file in self.control_presets()]
        if names:
            self.set_input_config(controls.DEFAULT_PRESET if controls.DEFAULT_PRESET in names else names[0])

    def control_presets(self):
        """(display name, file name) for 7th Heaven's ff7input.cfg presets."""
        folder = os.path.join(os.path.dirname(self.workshop), "Resources", "Controls")
        try:
            names = sorted((name for name in os.listdir(folder)
                            if name.lower().endswith(".cfg")), key=str.casefold)
        except OSError:
            return []
        return [(os.path.splitext(name)[0], name) for name in names]

    def set_input_config(self, name):
        """Choose one of the presets the launcher copies as ff7input.cfg."""
        if self.settings is None:
            self.load()
        name = str(name or "").strip()
        if name not in {file for _display, file in self.control_presets()}:
            raise WorkshopError(
                "The controls preset %s is not in the Controls folder." % name)
        self.settings.set_game_launch_value("InGameConfigOption", name)
        self.settings.save()
        return name

    def control_preset_path(self, name=None):
        """The file of the selected preset, or of NAME when given."""
        if self.settings is None:
            self.load()
        name = str(name if name is not None
                   else self.settings.game_launch_settings.get("InGameConfigOption", "")).strip()
        if not name:
            raise WorkshopError("Choose a controls preset first.")
        if os.path.basename(name) != name:
            raise WorkshopError("The controls preset name is not a plain file name.")
        path = os.path.join(os.path.dirname(self.workshop), "Resources", "Controls", name)
        if not os.path.isfile(path):
            raise WorkshopError("The controls preset is missing: %s" % name)
        return path

    def read_control_config(self, name=None):
        """Every action's keyboard and gamepad binding in the selected preset."""
        try:
            return controls.read(self.control_preset_path(name))
        except controls.ControlError as e:
            raise WorkshopError(str(e)) from e

    def save_control_config(self, bindings, name=None):
        """Write bindings back to the selected preset, keeping the file's other bytes."""
        path = self.control_preset_path(name)
        try:
            controls.write(path, bindings)
        except controls.ControlError as e:
            raise WorkshopError(str(e)) from e
        return os.path.basename(path)

    def change_control(self, action, values):
        """Bind {"keyboard": value, "gamepad": value} (either or both) to ACTION and save at once.

        A built-in preset is copied to a "Custom" one first, which becomes the selected preset.
        Returns (preset file name, actions that lost one of the inputs).
        """
        if self.settings is None:
            self.load()
        name = self.settings.game_launch_settings.get("InGameConfigOption", "").strip()
        bindings = self.read_control_config(name)
        before = {key: dict(entry) for key, entry in bindings.items()}
        cleared = []
        try:
            for kind, value in values.items():
                cleared += [other for other in controls.assign(bindings, action, kind, value)
                            if other not in cleared]
        except controls.ControlError as e:
            raise WorkshopError(str(e)) from e
        if bindings == before:
            return name, []
        if name in controls.BUILT_IN_PRESETS:
            name = self._copy_control_preset(name)
        self.save_control_config(bindings, name)
        return name, cleared

    def _copy_control_preset(self, source):
        """A copy of preset SOURCE under the first free "Custom" name, selected."""
        path = self.control_preset_path(source)
        folder = os.path.dirname(path)
        taken = {entry.casefold() for entry in os.listdir(folder)}
        name, number = "Custom.cfg", 1
        while name.casefold() in taken:
            number += 1
            name = "Custom %d.cfg" % number
        try:
            shutil.copyfile(path, os.path.join(folder, name))
        except OSError as e:
            raise WorkshopError("Could not copy the controls preset: %s" % e) from e
        return self.set_input_config(name)

    def delete_control_preset(self, name):
        """Delete a custom preset; the default preset is selected if it was the current one."""
        if name in controls.BUILT_IN_PRESETS:
            raise WorkshopError("The built-in presets can't be deleted.")
        path = self.control_preset_path(name)
        try:
            os.remove(path)
        except OSError as e:
            raise WorkshopError("Could not delete the controls preset: %s" % e) from e
        if self.settings.game_launch_settings.get("InGameConfigOption", "").strip() == name:
            self._select_default_preset()

    def deactivate_unsupported_language_mods(self):
        """Turn off active mods that don't run in the selected game language."""
        if self.settings is None:
            self.load()
        if self.settings.ff7_version not in LANGUAGE_EDITIONS:
            return []
        profile_file = self.profile_file()
        removed = []
        for item in profile_file.profile.active_items:
            if not self._language_supported(self.mod_info(item.mod_id)):
                profile_file.set_active(item.mod_id, False)
                removed.append(item.name or item.mod_id)
        if removed:
            profile_file.save()
        return removed

    def profile_file(self, name=None):
        if self.settings is None:
            self.load()
        if name is None:
            name = self.settings.current_profile
        folder = paths.profiles_dir(self.compatdata)
        found = _profile_stem(folder, name)
        name = found or name
        path = paths.profile_path(self.compatdata, name)
        if os.path.isfile(path):
            return ProfileFile.load(path, name)
        return ProfileFile(path, name)

    def _location(self, installed):
        folder = self.library_folder()
        if not folder or not installed.location:
            return ""
        return os.path.join(folder, installed.location)

    def mod_info(self, mod_id):
        """The installed mod's mod.xml, or None when its files are gone."""
        record = self.load_library().get(mod_id)
        if record is None:
            return None
        location = self._location(record)
        if not location or not os.path.exists(location):
            return None
        key = location.casefold()
        if key in self._modinfo_cache:
            return self._modinfo_cache[key]
        try:
            info = read_mod_info(location)
        except (PackageError, OSError):
            info = None
        self._modinfo_cache[key] = info
        return info

    def _details(self, installed):
        info = self.mod_info(installed.mod_id)
        if info is not None and info.mod.name:
            return info.mod
        return installed.mod

    def installed_mod(self, mod_id):
        """An installed mod's library record, or None."""
        return self.load_library().get(mod_id)

    # -- mod lookup ---------------------------------------------------------------------------

    def resolve_mod(self, ref):
        """(MOD_ID, InstalledItem or None) for an installed mod's ID or name."""
        ref = str(ref or "").strip()
        if not ref:
            raise WorkshopError("A mod is needed.")
        library = self.load_library()
        profile = self.load_profile()
        record = library.get(ref)
        if record is not None:
            return record.mod_id, record
        item = profile.get(ref)
        if item is not None:
            return item.mod_id, library.get(item.mod_id)
        matches = []
        for entry in library.items:
            details = self._details(entry)
            if (details.name or entry.mod_id).strip().casefold() == ref.casefold():
                matches.append((entry.mod_id, entry))
        if not matches:
            for entry in profile.items:
                if (entry.name or entry.mod_id).strip().casefold() == ref.casefold():
                    matches.append((entry.mod_id, library.get(entry.mod_id)))
        if len(matches) == 1:
            return matches[0]
        if len(matches) > 1:
            raise WorkshopError("More than one installed mod is called %s." % ref)
        raise WorkshopError("No installed mod is called %s." % ref)

    def _name_of(self, profile, mod_id):
        item = profile.get(mod_id)
        if item is not None and item.name:
            return item.name
        record = self.load_library().get(mod_id)
        if record is not None:
            details = self._details(record)
            return details.name or mod_id
        return mod_id

    def read_readme(self, ref):
        """(file name, text) for an installed mod's readme.md/txt/html, or None."""
        mod_id, record = self.resolve_mod(ref)
        if record is None:
            return None
        location = self._location(record)
        if not location or not os.path.exists(location):
            return None
        names = ("readme.md", "readme.txt", "readme.html")
        data = None
        name = ""
        try:
            if os.path.isdir(location):
                found = {entry.casefold(): entry for entry in os.listdir(location)}
                for candidate in names:
                    if candidate in found:
                        name = found[candidate]
                        with open(os.path.join(location, name), "rb") as f:
                            data = f.read()
                        break
            elif location.lower().endswith(".iro"):
                with IroArchive(location) as archive:
                    found = {entry.casefold(): entry for entry in archive.names()}
                    for candidate in names:
                        if candidate in found:
                            name = found[candidate]
                            data = archive.read(name)
                            break
        except (OSError, IroError):
            return None
        if data is None:
            return None
        text = data.decode("utf-8", "replace")
        if name.lower().endswith(".html"):
            text = re.sub(r"(?is)<(script|style).*?</\1>", "", text)
            text = re.sub(r"(?i)<br\s*/?>|</p>|</div>|</li>|</h[1-6]>", "\n", text)
            text = html.unescape(re.sub(r"<[^>]+>", "", text))
        return name, text.strip()

    def read_preview(self, ref):
        """The bytes of an installed mod's own preview picture (mod.xml's PreviewFile, in its
        folder or .iro), or None. A preview that is a web address is the caller's to fetch."""
        mod_id, record = self.resolve_mod(ref)
        if record is None:
            return None
        info = self.mod_info(mod_id)
        name = (info.preview_file if info is not None else "") or ""
        name = name.replace("\\", "/").strip().lstrip("/")
        if not name or name.lower().startswith(("http://", "https://")):
            return None
        location = self._location(record)
        if not location or not os.path.exists(location):
            return None
        try:
            if os.path.isdir(location):
                path = os.path.join(location, *name.split("/"))
                if not os.path.realpath(path).startswith(os.path.realpath(location) + os.sep):
                    return None
                with open(path, "rb") as f:
                    return f.read()
            if location.lower().endswith(".iro"):
                with IroArchive(location) as archive:
                    found = {entry.replace("\\", "/").casefold(): entry for entry in archive.names()}
                    entry = found.get(name.casefold())
                    return archive.read(entry) if entry is not None else None
        except (OSError, IroError):
            return None
        return None

    def mod_code_files(self, ref):
        """The DLLs, assemblies, plugins and programs a mod can run."""
        mod_id, record = self.resolve_mod(ref)
        info = self.mod_info(mod_id) if record is not None else None
        if info is None:
            return []
        found = list(info.load_libraries) + list(info.load_assemblies) + list(info.load_plugins)
        found += [program.get("path", "") for program in info.load_programs
                  if program.get("path")]
        return [entry for entry in found if entry]

    def mod_assemblies(self, ref):
        """The .NET assemblies (`LoadAssembly`) a mod declares."""
        mod_id, record = self.resolve_mod(ref)
        info = self.mod_info(mod_id) if record is not None else None
        if info is None:
            return []
        return [entry for entry in info.load_assemblies if entry]

    def mod_programs(self, ref):
        """The helper programs (`LoadPrograms`) a mod asks to have started."""
        mod_id, record = self.resolve_mod(ref)
        info = self.mod_info(mod_id) if record is not None else None
        if info is None:
            return []
        return [program["path"] for program in info.load_programs if program.get("path")]

    def mod_unsupported(self, ref):
        """Why the loader cannot run a mod, or "" when it can."""
        files = self.mod_assemblies(ref)
        if not files:
            return ""
        mod_id, record = self.resolve_mod(ref)
        return loader.assemblies_message(self._name_of(self.profile_file().profile, mod_id), files)

    # -- profile edits ------------------------------------------------------------------------

    def _language_supported(self, info):
        """Whether the mod runs in the selected game language, as 7th Heaven decides it."""
        languages = list(getattr(info.mod, "game_languages", []) or []) if info is not None else []
        selected = self.settings.game_launch_settings.get("SelectedGameLanguage", "en") or "en"
        wanted = selected.strip().casefold()
        if wanted.startswith("ff7_"):
            wanted = wanted[4:]
        if not languages:
            return wanted == "en"
        for entry in languages:
            for token in str(entry).replace(",", " ").replace(";", " ").split():
                token = token.strip().casefold()
                if token in ("any", "*", "all") or token[:2] == wanted[:2]:
                    return True
        return False

    def _compat_entries(self, info, tag):
        compatibility = getattr(info, "compatibility", None) if info is not None else None
        return compatibility.findall(tag) if compatibility is not None else []

    def _ensure_active(self, profile_file, record):
        if not profile_file.has(record.mod_id):
            details = self._details(record)
            profile_file.add(ProfileItem(mod_id=record.mod_id, name=details.name or record.mod_id,
                                         category=details.category or "", active=False))
        profile_file.set_active(record.mod_id, True)

    def set_mod_active(self, ref, active):
        """Enable or disable a mod in the current profile.

        Enabling follows 7th Heaven's activation checks: installed requirements are pulled in,
        version rules are reported, active mods forbidden by this mod are disabled, and activation
        is refused when an active mod forbids this mod or one of its requirements.
        """
        mod_id, record = self.resolve_mod(ref)
        profile_file = self.profile_file()
        item = profile_file.get(mod_id)
        if not active:
            if item is None or not item.active:
                return []
            profile_file.set_active(mod_id, False)
            profile_file.save()
            return []
        if record is None:
            raise WorkshopError("The mod %s is not installed." % self._name_of(
                profile_file.profile, mod_id))
        if item is not None and item.active:
            return []

        # "Ignore mod compatibility restrictions": nothing is refused or switched off.
        bypass = "BypassCompatibility" in self.settings.options
        examined = set()
        pulled = []
        removed = set()
        missing = []
        bad_version = []
        to_examine = [record]
        while to_examine:
            installed = to_examine.pop()
            key = installed.mod_id.strip().casefold()
            if key in examined:
                continue
            examined.add(key)
            info = self.mod_info(installed.mod_id)
            if info is None:
                continue
            if not self._language_supported(info):
                raise WorkshopError("%s does not support the selected game language." % (
                    self._name_of(profile_file.profile, installed.mod_id)))
            for required in self._compat_entries(info, "Require"):
                required_id = (required.get("ModID") or "").strip()
                if not required_id:
                    continue
                description = (required.text or "").strip() or self._name_of(
                    profile_file.profile, required_id)
                found = self.load_library().get(required_id)
                if found is None:
                    missing.append("Needs %s, which is not installed." % description)
                elif not _version_allowed(found.version, required) and not bypass:
                    bad_version.append("Needs %s version %s; %s is installed." % (
                        description, _version_range(required), found.version))
                else:
                    current = profile_file.get(required_id)
                    if current is None or not current.active:
                        if all(entry.mod_id != required_id for entry in pulled):
                            pulled.append(found)
                    to_examine.append(found)
            for forbidden in ([] if bypass else self._compat_entries(info, "Forbid")):
                forbidden_id = (forbidden.get("ModID") or "").strip()
                if not forbidden_id:
                    continue
                current = profile_file.get(forbidden_id)
                if current is None or not current.active:
                    continue
                target = self.load_library().get(forbidden_id)
                if target is not None and _version_allowed(target.version, forbidden):
                    removed.add(forbidden_id)

        candidates = [(record.mod_id, record)] + [(entry.mod_id, entry) for entry in pulled]
        for active_item in ([] if bypass else profile_file.profile.active_items):
            if active_item.mod_id in removed:
                continue
            info = self.mod_info(active_item.mod_id)
            if info is None:
                continue
            for forbidden in self._compat_entries(info, "Forbid"):
                forbidden_id = (forbidden.get("ModID") or "").strip()
                if not forbidden_id:
                    continue
                for candidate_id, candidate in candidates:
                    if candidate_id.casefold() != forbidden_id.casefold():
                        continue
                    if _version_allowed(candidate.version, forbidden):
                        raise WorkshopError(
                            "Cannot enable %s: %s conflicts with it." % (
                                self._name_of(profile_file.profile, candidate_id),
                                self._name_of(profile_file.profile, active_item.mod_id)))

        for _candidate_id, candidate in candidates:
            refusal = self.mod_unsupported(candidate.mod_id)
            if refusal:
                raise WorkshopError(refusal)

        self._ensure_active(profile_file, record)
        for required in pulled:
            self._ensure_active(profile_file, required)
        for forbidden_id in removed:
            if profile_file.has(forbidden_id):
                profile_file.set_active(forbidden_id, False)
        profile_file.save()

        warnings = list(missing) + list(bad_version)
        warnings += ["Enabled required mod %s." % self._name_of(profile_file.profile, entry.mod_id)
                     for entry in pulled]
        warnings += ["Disabled %s because it conflicts." % self._name_of(
            profile_file.profile, mod_id_) for mod_id_ in removed]
        warnings += self.requirement_warnings(mod_id)
        for _candidate_id, candidate in candidates:
            if self.mod_programs(candidate.mod_id):
                warnings.append(loader.programs_message(
                    self._name_of(profile_file.profile, candidate.mod_id)))
        warnings = _dedupe_messages(warnings)
        if "AutoSortMods" in self.settings.options:
            try:
                self.auto_sort()
            except WorkshopError as e:
                warnings.append("Could not sort the profile: %s" % e)
        warnings.extend(self.order_violations())
        return _dedupe_messages(warnings)

    def move_mod(self, ref, offset):
        """Move a profile item OFFSET places; returns its new 1-based position."""
        try:
            offset = int(offset)
        except (TypeError, ValueError):
            raise WorkshopError("The move needs a whole number of places.")
        if offset == 0:
            raise WorkshopError("The mod did not move.")
        mod_id, _record = self.resolve_mod(ref)
        profile_file = self.profile_file()
        index = profile_file.index(mod_id)
        if index is None:
            raise WorkshopError("The mod %s is not in the current profile." % self._name_of(
                profile_file.profile, mod_id))
        target = profile_file.move(mod_id, offset)
        if target is None:
            where = "top" if offset < 0 else "bottom"
            raise WorkshopError("The mod is already at the %s of the load order." % where)
        violations = self.order_violations(profile_file.profile)
        if violations:
            raise OrderConstraintError("\n".join(violations))
        profile_file.save()
        return target + 1

    def move_active(self, ref, direction):
        """Move an active mod past the previous (DIRECTION -1) or next (+1) active mod, skipping
        inactive ones between them, which don't load and aren't shown in the load order. Returns
        its new 1-based place among the active mods."""
        if direction not in (-1, 1):
            raise WorkshopError("The move needs a direction of -1 or 1.")
        mod_id, _record = self.resolve_mod(ref)
        items = self.load_profile().items
        index = next((i for i, item in enumerate(items)
                      if item.mod_id.strip().casefold() == mod_id.strip().casefold()), None)
        if index is None:
            raise WorkshopError("The mod %s is not in the current profile." % mod_id)
        if not items[index].active:
            raise WorkshopError("Only active mods have a place in the load order.")
        others = [i for i, item in enumerate(items) if item.active and i != index]
        neighbours = [i for i in others if (i < index if direction < 0 else i > index)]
        if not neighbours:
            where = "top" if direction < 0 else "bottom"
            raise WorkshopError("The mod is already at the %s of the load order." % where)
        target = max(neighbours) if direction < 0 else min(neighbours)
        self.move_mod(mod_id, target - index)
        return self.active_rank(mod_id)

    def active_rank(self, ref):
        """REF's 1-based place among the profile's active mods, or None when it isn't active."""
        mod_id, _record = self.resolve_mod(ref)
        rank = 0
        for item in self.load_profile().items:
            if item.active:
                rank += 1
                if item.mod_id.strip().casefold() == mod_id.strip().casefold():
                    return rank
        return None

    def order_violations(self, profile=None):
        """Load-order constraints a profile breaks, as human-readable sentences."""
        profile = profile or self.load_profile()
        positions = {item.mod_id.strip().casefold(): index
                     for index, item in enumerate(profile.items)}
        messages = []
        for item in profile.items:
            position = positions.get(item.mod_id.strip().casefold())
            info = self.mod_info(item.mod_id)
            if info is None or position is None:
                continue
            name = self._name_of(profile, item.mod_id)
            for target_id in info.order_before:
                target = positions.get(target_id.strip().casefold())
                if target is not None and position > target:
                    messages.append("%s must load before %s (its mod.xml OrderConstraints)."
                                    % (name, self._name_of(profile, target_id)))
            for target_id in info.order_after:
                target = positions.get(target_id.strip().casefold())
                if target is not None and position < target:
                    messages.append("%s must load after %s (its mod.xml OrderConstraints)."
                                    % (name, self._name_of(profile, target_id)))
        return messages

    def auto_sort(self):
        """Sort by 7th Heaven's category order, then honour mod.xml OrderConstraints."""
        profile_file = self.profile_file()
        profile = profile_file.profile
        entries = []
        for item in profile.items:
            details = None
            record = self.load_library().get(item.mod_id)
            if record is not None:
                details = self._details(record)
            category = item.category or (details.category if details else "")
            name = (details.name if details and details.name else item.name or item.mod_id)
            entries.append((category_order(category), name.casefold(), item.mod_id))
        ordered = [entry[2] for entry in sorted(entries)]
        for mod_id in list(ordered):
            info = self.mod_info(mod_id)
            if info is None:
                continue
            for target_id in info.order_after:
                key = target_id.strip().casefold()
                if key not in [entry.casefold() for entry in ordered]:
                    continue
                target = next(i for i, entry in enumerate(ordered) if entry.casefold() == key)
                position = next(i for i, entry in enumerate(ordered) if entry.casefold() == mod_id.casefold())
                if target > position:
                    ordered.pop(position)
                    target = next(i for i, entry in enumerate(ordered) if entry.casefold() == key)
                    ordered.insert(target + 1, mod_id)
            for target_id in info.order_before:
                key = target_id.strip().casefold()
                if key not in [entry.casefold() for entry in ordered]:
                    continue
                target = next(i for i, entry in enumerate(ordered) if entry.casefold() == key)
                position = next(i for i, entry in enumerate(ordered) if entry.casefold() == mod_id.casefold())
                if target < position:
                    ordered.pop(position)
                    target = next(i for i, entry in enumerate(ordered) if entry.casefold() == key)
                    ordered.insert(target, mod_id)
        profile_file.set_order(ordered)
        violations = self.order_violations(profile_file.profile)
        if violations:
            raise OrderConstraintError("\n".join(violations))
        profile_file.save()
        return ordered

    def mod_options(self, ref):
        """The mod's ConfigOptions with the value in effect (stored, or the mod.xml default)."""
        mod_id, record = self.resolve_mod(ref)
        info = self.mod_info(mod_id)
        if info is None:
            raise WorkshopError("Could not read %s's mod.xml." % self._name_of(
                self.load_profile(), mod_id))
        item = self.load_profile().get(mod_id)
        stored = {}
        if item is not None:
            stored = {setting.id.strip().casefold(): setting.value for setting in item.settings}
        options = []
        for option in info.config_options:
            value = stored.get(option.id.strip().casefold(), option.default)
            options.append(ModOption(option=option, value=value))
        return options

    def set_mod_settings(self, ref, settings):
        """Write per-mod ProfileSettings. SETTINGS is a mapping or ProfileSetting/tuple list."""
        mod_id, _record = self.resolve_mod(ref)
        info = self.mod_info(mod_id)
        if info is None:
            raise WorkshopError("Could not read %s's mod.xml." % self._name_of(
                self.load_profile(), mod_id))
        if isinstance(settings, dict):
            pairs = list(settings.items())
        else:
            pairs = []
            for setting in settings:
                if isinstance(setting, ProfileSetting):
                    pairs.append((setting.id, setting.value))
                else:
                    pairs.append((setting[0], setting[1]))
        values = {}
        for option_id, value in pairs:
            option = info.option(option_id)
            if option is None:
                raise WorkshopError("%s has no option called %s." % (
                    info.mod.name or mod_id, option_id))
            try:
                value = int(value)
            except (TypeError, ValueError):
                raise WorkshopError("%s needs a whole number." % option.name)
            allowed = [entry.value for entry in option.values]
            if allowed and value not in allowed:
                raise WorkshopError("%s can only be %s." % (
                    option.name, ", ".join(str(entry) for entry in allowed)))
            if option.type.strip().lower() == "bool" and value not in (0, 1):
                raise WorkshopError("%s is a yes/no option." % option.name)
            values[option.id.strip().casefold()] = ProfileSetting(id=option.id, value=value)
        ordered, seen = [], set()
        for option in info.config_options:
            key = option.id.strip().casefold()
            if key in values and key not in seen:
                ordered.append(values[key])
                seen.add(key)
        profile_file = self.profile_file()
        if not profile_file.has(mod_id):
            raise WorkshopError("The mod %s is not in the current profile." % (
                info.mod.name or mod_id))
        profile_file.set_settings(mod_id, ordered)
        profile_file.save()
        return ordered

    def requirement_warnings(self, mod_id):
        """Missing mods required by the mod's catalog entry or its mod.xml compatibility."""
        record = self.load_library().get(mod_id)
        if record is None:
            return []
        warnings = []
        seen = set()
        for requirement in record.mod.requirements:
            key = requirement.mod_id.strip().casefold()
            if not key or key in seen:
                continue
            seen.add(key)
            if self.load_library().get(requirement.mod_id) is None:
                warnings.append("Needs %s, which is not installed." % (
                    requirement.description or requirement.mod_id))
        info = self.mod_info(mod_id)
        if info is not None and info.compatibility is not None:
            for require in info.compatibility.findall("Require"):
                required_id = (require.get("ModID") or "").strip()
                key = required_id.casefold()
                if not key or key in seen:
                    continue
                seen.add(key)
                description = (require.text or "").strip() or required_id
                installed = self.load_library().get(required_id)
                if installed is None:
                    warnings.append("Needs %s, which is not installed." % description)
                elif not _version_allowed(installed.version, require):
                    warnings.append("Needs %s version %s; %s is installed." % (
                        description, _version_range(require), installed.version))
        return warnings

    def launch_problem_entries(self):
        """What is wrong with the active mods of the current profile, as dictionaries with `text` (a
        plain sentence), `kind` ("missing", "inactive", "version" or "conflict"), `mod_id` and `name`
        (the mod with the problem) and `other_id` and `needed` (the mod it needs or clashes with, and
        what it calls it).

        Requirements come from the mod's catalog entry and its mod.xml. "Ignore mod compatibility
        restrictions" skips the version and conflict checks, as it does when enabling a mod.
        """
        if self.settings is None:
            self.load()
        profile = self.profile_file().profile
        library = self.load_library()
        bypass = "BypassCompatibility" in self.settings.options
        problems = []

        def add(kind, mod_id, other_id, text, name, needed):
            problems.append({"kind": kind, "mod_id": mod_id, "other_id": other_id, "text": text,
                             "name": name, "needed": needed})

        for item in profile.active_items:
            record = library.get(item.mod_id)
            name = self._name_of(profile, item.mod_id)
            seen = set()

            def needs(required_id, description, require=None):
                key = required_id.strip().casefold()
                if not key or key in seen:
                    return
                seen.add(key)
                found = library.get(required_id)
                if found is None:
                    add("missing", item.mod_id, required_id,
                        "%s needs %s, which is not installed." % (name, description), name, description)
                    return
                if require is not None and not bypass and not _version_allowed(found.version, require):
                    add("version", item.mod_id, required_id,
                        "%s needs %s version %s; %s is installed." % (
                            name, description, _version_range(require), found.version),
                        name, description)
                    return
                active = profile.get(required_id)
                if active is None or not active.active:
                    add("inactive", item.mod_id, required_id,
                        "%s needs %s, which is installed but not active in this profile." % (
                            name, description), name, description)

            if record is not None:
                for requirement in record.mod.requirements:
                    needs(requirement.mod_id, requirement.description or requirement.mod_id)
            info = self.mod_info(item.mod_id)
            for require in self._compat_entries(info, "Require"):
                required_id = (require.get("ModID") or "").strip()
                needs(required_id, (require.text or "").strip() or self._name_of(profile, required_id),
                      require)
            if bypass:
                continue
            for forbid in self._compat_entries(info, "Forbid"):
                forbidden_id = (forbid.get("ModID") or "").strip()
                other = profile.get(forbidden_id)
                target = library.get(forbidden_id)
                if (forbidden_id.casefold() == item.mod_id.casefold() or other is None
                        or not other.active or target is None
                        or not _version_allowed(target.version, forbid)):
                    continue
                other_name = self._name_of(profile, forbidden_id)
                add("conflict", item.mod_id, forbidden_id,
                    "%s conflicts with %s, which is also active." % (name, other_name),
                    name, other_name)
        return problems

    def launch_problems(self):
        """The sentences of launch_problem_entries."""
        return _dedupe_messages([entry["text"] for entry in self.launch_problem_entries()])

    def set_update_type(self, ref, update_type):
        """Set an installed mod's update policy: Notify, Install or Ignore."""
        update_type = str(update_type or "").strip()
        if update_type not in ("Notify", "Install", "Ignore"):
            raise WorkshopError("The update setting must be Notify, Install or Ignore.")
        mod_id, record = self.resolve_mod(ref)
        if record is None:
            raise WorkshopError("The mod %s is not installed." % mod_id)
        record.update_type = update_type
        library_file = self.library_file_object()
        library_file.put(record, details=False)
        library_file.save()
        self.library = library_file.library
        return update_type

    def update_type(self, ref):
        mod_id, record = self.resolve_mod(ref)
        if record is None:
            raise WorkshopError("The mod %s is not installed." % mod_id)
        return record.update_type or self.load_library().default_update

    # -- removal ------------------------------------------------------------------------------

    def remove_mod(self, ref):
        """Remove a mod from the current profile, the library and the library folder.

        Files that can't be deleted yet (the game may hold them) stay in PendingDelete and are
        retried on the next change. A profile entry whose library item is gone is only removed
        from the profile.
        """
        mod_id, record = self.resolve_mod(ref)
        profile_file = self.profile_file()
        profile_removed = profile_file.remove(mod_id)
        library_file = self.library_file_object()
        locations = []
        if record is not None:
            locations = [version.location for version in record.versions if version.location]
        for location in locations:
            if library.safe_library_path(self.library_folder(), location) is None:
                raise WorkshopError("Refusing to delete %s: it is outside the mod library."
                                    % location)
        removed = ModRemoval(mod_id=mod_id, profile_removed=profile_removed)
        if record is not None:
            library_file.remove(mod_id)
            library_file.queue_pending_delete(locations)
            deleted = library_file.attempt_deletions(self.library_folder())
            removed.files_deleted = deleted.deleted
            removed.pending_delete = deleted.pending
            removed.skipped = deleted.skipped
            library_file.save()
            self.library = library_file.library
        if profile_removed:
            profile_file.save()
        return removed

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
            record = library.get(item.mod_id)
            if record is None:
                view.mods.append(InstalledMod(id=item.mod_id, name=item.name or item.mod_id,
                                              category=item.category, active=item.active,
                                              order=index, found=False, in_profile=True,
                                              settings=list(item.settings),
                                              missing_reason="not installed in the mod library"))
                continue
            details = self._details(record)
            location = self._location(record)
            found = bool(location) and os.path.exists(location)
            info = self.mod_info(record.mod_id) if found else None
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
                in_profile=True,
                settings=list(item.settings),
                options=list(info.config_options) if info else [],
                missing_reason="" if found else "the mod's files are missing from the mod library",
                preview=details.latest.preview_image,
            ))
        extras = [record for record in library.items
                  if record.mod_id.strip().casefold() not in {mid.strip().casefold() for mid in seen}]
        for record in sorted(extras, key=lambda r: (r.mod.name or r.mod_id).casefold()):
            details = self._details(record)
            location = self._location(record)
            found = bool(location) and os.path.exists(location)
            info = self.mod_info(record.mod_id) if found else None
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
                in_profile=False,
                options=list(info.config_options) if info else [],
                missing_reason="" if found else "the mod's files are missing from the mod library",
                preview=details.latest.preview_image,
            ))
        return view

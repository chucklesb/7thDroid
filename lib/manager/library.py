"""7th Heaven's library.xml, edited in place so unknown elements and their order survive.

The installed mods, their cached catalog details and the installed versions live here. 7th Heaven
reads the same file on every launch; changing a profile never touches it. Deletions are queued in
`PendingDelete` and retried, because the game may still hold the files.
"""

import os
import shutil
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field

from . import xmlutil
from .model import (InstalledItem, InstalledVersion, Library, Mod, ModPatch, ModVersion,
                    Requirement, number)

PENDING = "PendingDelete"


class LibraryError(Exception):
    pass


@dataclass
class DeleteResult:
    deleted: list = field(default_factory=list)
    pending: list = field(default_factory=list)
    skipped: list = field(default_factory=list)


def _text(value, none=""):
    return none if value is None else str(value)


def _bool(value):
    return str(value).strip().lower() == "true"


def version_element(version, tag="ModVersion"):
    """A ModVersion or VersionDetails element, in 7th Heaven's property order."""
    node = ET.Element(tag)
    if version.download_size:
        ET.SubElement(node, "DownloadSize").text = str(version.download_size)
    for link in version.links:
        ET.SubElement(node, "Link").text = link
    for patch in version.patches:
        ET.SubElement(node, "ApplyPatch").text = patch
    if version.extract_sub_folder:
        ET.SubElement(node, "ExtractSubFolder").text = version.extract_sub_folder
    if version.extract_into:
        ET.SubElement(node, "ExtractInto").text = version.extract_into
    ET.SubElement(node, "Version").text = str(version.version)
    if version.release_date:
        ET.SubElement(node, "ReleaseDate").text = version.release_date
    if version.compatible_versions and version.compatible_versions != "All":
        ET.SubElement(node, "CompatibleGameVersions").text = version.compatible_versions
    if version.preview_image:
        ET.SubElement(node, "PreviewImage").text = version.preview_image
    if version.release_notes:
        ET.SubElement(node, "ReleaseNotes").text = version.release_notes
    return node


def mod_element(mod, tag="CachedDetails"):
    """A Mod (catalog entry or CachedDetails), in 7th Heaven's property order."""
    node = ET.Element(tag)
    ET.SubElement(node, "ID").text = mod.id
    if mod.author:
        ET.SubElement(node, "Author").text = mod.author
    if mod.link:
        ET.SubElement(node, "Link").text = mod.link
    if mod.donation_link:
        ET.SubElement(node, "DonationLink").text = mod.donation_link
    node.append(version_element(mod.latest, "LatestVersion"))
    if mod.meta_version:
        ET.SubElement(node, "MetaVersion").text = str(mod.meta_version)
    ET.SubElement(node, "Name").text = mod.name
    if mod.description:
        ET.SubElement(node, "Description").text = mod.description
    if mod.category:
        ET.SubElement(node, "Category").text = mod.category
    if mod.source_catalog_name:
        ET.SubElement(node, "SourceCatalogName").text = mod.source_catalog_name
    if mod.source_catalog_url:
        ET.SubElement(node, "SourceCatalogUrl").text = mod.source_catalog_url
    if mod.tags:
        tags = ET.SubElement(node, "Tags")
        for tag_value in mod.tags:
            ET.SubElement(tags, "string").text = tag_value
    for language in mod.game_languages:
        ET.SubElement(node, "GameLanguage").text = language
    for patch in mod.patches:
        entry = ET.SubElement(node, "Patch", {"VerFrom": patch.ver_from,
                                              "VerTo": str(patch.ver_to)})
        if patch.download_size:
            entry.set("DownloadSize", str(patch.download_size))
        entry.text = patch.link
    for requirement in mod.requirements:
        entry = ET.SubElement(node, "Requirement")
        if requirement.description:
            ET.SubElement(entry, "Description").text = requirement.description
        ET.SubElement(entry, "ModID").text = requirement.mod_id
    return node


def installed_item_element(item):
    node = ET.Element("InstalledItem")
    ET.SubElement(node, "ModID").text = item.mod_id
    node.append(mod_element(item.mod))
    ET.SubElement(node, "CachePreview").text = item.cache_preview
    ET.SubElement(node, "UpdateType").text = item.update_type
    versions = ET.SubElement(node, "Versions")
    for version in item.versions:
        entry = ET.SubElement(versions, "InstalledVersion")
        entry.append(version_element(version.details, "VersionDetails"))
        ET.SubElement(entry, "InstalledLocation").text = version.location
    return node


def _parse_version(element):
    version = ModVersion()
    if element is None:
        return version
    version.download_size = _int(xmlutil.text(element, "DownloadSize"))
    version.links = [(link.text or "").strip() for link in element.findall("Link")
                     if link.text and link.text.strip()]
    version.patches = [(link.text or "").strip() for link in element.findall("ApplyPatch")
                       if link.text and link.text.strip()]
    version.extract_sub_folder = xmlutil.text(element, "ExtractSubFolder")
    version.extract_into = xmlutil.text(element, "ExtractInto")
    version.version = number(xmlutil.text(element, "Version", "1.00"), ModVersion().version)
    version.release_date = xmlutil.text(element, "ReleaseDate")
    version.compatible_versions = xmlutil.text(element, "CompatibleGameVersions", "All")
    version.preview_image = xmlutil.text(element, "PreviewImage")
    version.release_notes = xmlutil.text(element, "ReleaseNotes")
    return version


def _int(value, default=0):
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return default


def _parse_mod(element):
    # The catalog reader owns the field list; reuse it so both stay in step.
    from . import catalog
    return catalog.mod_from_element(element)


def _parse_tree(tree):
    root = tree.getroot()
    library = Library(default_update=xmlutil.text(root, "DefaultUpdate", "Notify"))
    items = root.find("Items")
    if items is not None:
        for node in items.findall("InstalledItem"):
            installed = InstalledItem(
                mod_id=xmlutil.text(node, "ModID"),
                cache_preview=xmlutil.text(node, "CachePreview"),
                update_type=xmlutil.text(node, "UpdateType"),
            )
            details = node.find("CachedDetails")
            if details is not None:
                installed.mod = _parse_mod(details)
            versions = node.find("Versions")
            if versions is not None:
                for version_node in versions.findall("InstalledVersion"):
                    version = InstalledVersion(
                        details=_parse_version(version_node.find("VersionDetails")),
                        location=xmlutil.text(version_node, "InstalledLocation"),
                    )
                    version.version = version.details.version
                    installed.versions.append(version)
            library.items.append(installed)
    pending = root.find(PENDING)
    if pending is not None:
        library.pending_delete = [(item.text or "").strip() for item in pending.findall("string")
                                  if item.text and item.text.strip()]
    return library


def parse(path):
    """The library.xml model, without keeping the tree."""
    try:
        tree = xmlutil.parse(path)
    except (OSError, xmlutil.XmlError) as e:
        raise LibraryError(str(e)) from e
    return _parse_tree(tree)


def safe_library_path(library_folder, location):
    """LOCATION as a path under LIBRARY_FOLDER, or None when it would escape the library."""
    if not library_folder or not location:
        return None
    root = os.path.realpath(os.path.abspath(os.fspath(library_folder)))
    relative = str(location).replace("\\", "/")
    target = os.path.realpath(os.path.abspath(os.path.join(root, relative)))
    if target == root:
        return None
    try:
        if os.path.commonpath([root, target]) != root:
            return None
    except ValueError:
        return None
    return os.path.abspath(os.path.join(root, relative))


def remove_path(path):
    """Delete a file or a folder. Separate for tests that make a file look locked."""
    if os.path.isdir(path) and not os.path.islink(path):
        shutil.rmtree(path)
    else:
        os.unlink(path)


class LibraryFile:
    """A library.xml tree, edited in place and saved with unknown elements intact."""

    def __init__(self, path, tree):
        self.path = os.fspath(path)
        self.tree = tree
        self.root = tree.getroot()
        self.library = _parse_tree(tree)

    @classmethod
    def load(cls, path):
        try:
            tree = xmlutil.parse(path)
        except (OSError, xmlutil.XmlError) as e:
            raise LibraryError(str(e)) from e
        return cls(path, tree)

    @classmethod
    def create(cls, path):
        tree = ET.ElementTree(xmlutil.root("Library"))
        root = tree.getroot()
        ET.SubElement(root, "DefaultUpdate").text = "Notify"
        ET.SubElement(root, "Items")
        ET.SubElement(root, PENDING)
        return cls(path, tree)

    @classmethod
    def load_or_create(cls, path):
        if os.path.isfile(path):
            return cls.load(path)
        return cls.create(path)

    # -- tree helpers ---------------------------------------------------------------------

    def _items(self, create=False):
        node = self.root.find("Items")
        if node is None and create:
            node = ET.Element("Items")
            pending = self.root.find(PENDING)
            if pending is not None:
                self.root.insert(list(self.root).index(pending), node)
            else:
                self.root.append(node)
        return node

    def _pending(self, create=False):
        node = self.root.find(PENDING)
        if node is None and create:
            node = ET.SubElement(self.root, PENDING)
        return node

    def _node(self, mod_id):
        items = self._items()
        if items is None:
            return None
        key = str(mod_id).strip().casefold()
        for node in items.findall("InstalledItem"):
            if xmlutil.text(node, "ModID").casefold() == key:
                return node
        return None

    def _refresh(self):
        self.library = _parse_tree(self.tree)
        return self.library

    # -- reading --------------------------------------------------------------------------

    def get(self, mod_id):
        return self.library.get(mod_id)

    def by_id(self):
        return self.library.by_id()

    # -- writing --------------------------------------------------------------------------

    def put(self, installed, details=True):
        """Add or replace INSTALLED. DETAILS replaces CachedDetails and the versions too."""
        node = self._node(installed.mod_id)
        if node is None:
            node = ET.SubElement(self._items(create=True), "InstalledItem")
            ET.SubElement(node, "ModID").text = installed.mod_id
            ET.SubElement(node, "CachePreview").text = installed.cache_preview
            ET.SubElement(node, "UpdateType").text = installed.update_type
            ET.SubElement(node, "Versions")
        xmlutil.set_text(node, "ModID", installed.mod_id)
        if details:
            for name in ("CachedDetails",):
                for child in node.findall(name):
                    node.remove(child)
            cached = ET.Element("CachedDetails")
            node.insert(1, mod_element(installed.mod))
            versions = node.find("Versions")
            if versions is None:
                versions = ET.SubElement(node, "Versions")
            for child in list(versions):
                versions.remove(child)
            for version in installed.versions:
                entry = ET.SubElement(versions, "InstalledVersion")
                entry.append(version_element(version.details, "VersionDetails"))
                ET.SubElement(entry, "InstalledLocation").text = version.location
        xmlutil.set_text(node, "CachePreview", installed.cache_preview)
        xmlutil.set_text(node, "UpdateType", installed.update_type)
        self._refresh()
        return installed

    def remove(self, mod_id):
        node = self._node(mod_id)
        if node is None:
            return None
        removed = self.library.get(mod_id)
        self._items().remove(node)
        self._refresh()
        return removed

    def remove_pending_delete(self, location):
        pending = self._pending()
        if pending is None:
            return False
        key = (location or "").strip().casefold()
        removed = False
        for entry in list(pending.findall("string")):
            if (entry.text or "").strip().casefold() == key:
                pending.remove(entry)
                removed = True
        if removed:
            self._refresh()
        return removed

    def queue_pending_delete(self, locations):
        pending = self._pending(create=True)
        known = {(entry.text or "").strip().casefold() for entry in pending.findall("string")}
        added = []
        for location in locations:
            location = (location or "").strip()
            if not location or location.casefold() in known:
                continue
            ET.SubElement(pending, "string").text = location
            known.add(location.casefold())
            added.append(location)
        if added:
            self._refresh()
        return added

    def attempt_deletions(self, library_folder):
        """Delete queued locations; files still in use stay on the list for the next try."""
        result = DeleteResult()
        pending = self._pending(create=True)
        for entry in list(pending.findall("string")):
            location = (entry.text or "").strip()
            target = safe_library_path(library_folder, location)
            if target is None:
                result.skipped.append(location)
                pending.remove(entry)
                continue
            if not os.path.exists(target) and not os.path.islink(target):
                pending.remove(entry)
                result.deleted.append(location)
                continue
            try:
                remove_path(target)
            except OSError:
                result.pending.append(location)
                continue
            pending.remove(entry)
            result.deleted.append(location)
        self._refresh()
        return result

    def set_default_update(self, value, installed=True):
        """The policy for new mods; with INSTALLED also for the installed ones, as 7th Heaven does."""
        xmlutil.set_text(self.root, "DefaultUpdate", value)
        self.library.default_update = value
        for item in list(self.library.items) if installed else ():
            item.update_type = value
            self.put(item, details=False)

    def save(self):
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        xmlutil.write(self.tree, self.path)

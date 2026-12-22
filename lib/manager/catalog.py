"""7th Heaven catalogs: the XML files a subscription points at, and their mod entries."""

import os
import string
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from urllib.parse import quote

from . import xmlutil
from .model import Mod, ModPatch, ModVersion, Requirement, number


class CatalogError(Exception):
    pass


@dataclass
class Catalog:
    name: str = ""
    mods: list = field(default_factory=list)
    source: str = ""

    def by_id(self):
        return {mod.id: mod for mod in self.mods if mod.id}


def _int(value, default=0):
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return default


def version_from_element(element):
    version = ModVersion()
    if element is None:
        return version
    version.download_size = _int(xmlutil.text(element, "DownloadSize"))
    version.links = [link.text.strip() for link in element.findall("Link") if link.text and link.text.strip()]
    version.patches = [link.text.strip() for link in element.findall("ApplyPatch") if link.text and link.text.strip()]
    version.extract_sub_folder = xmlutil.text(element, "ExtractSubFolder")
    version.extract_into = xmlutil.text(element, "ExtractInto")
    version.version = number(xmlutil.text(element, "Version", "1.00"), ModVersion().version)
    version.release_date = xmlutil.text(element, "ReleaseDate")
    version.compatible_versions = xmlutil.text(element, "CompatibleGameVersions", "All")
    version.preview_image = xmlutil.text(element, "PreviewImage")
    version.release_notes = xmlutil.text(element, "ReleaseNotes")
    return version


def mod_from_element(element):
    """A `<Mod>` from a catalog, or a `<CachedDetails>` from 7th Heaven's library.xml."""
    mod = Mod()
    mod.id = xmlutil.text(element, "ID")
    mod.name = xmlutil.text(element, "Name")
    mod.author = xmlutil.text(element, "Author")
    mod.description = xmlutil.text(element, "Description")
    mod.category = xmlutil.text(element, "Category")
    mod.link = xmlutil.text(element, "Link")
    mod.donation_link = xmlutil.text(element, "DonationLink")
    mod.meta_version = number(xmlutil.text(element, "MetaVersion"))
    mod.source_catalog_name = xmlutil.text(element, "SourceCatalogName")
    mod.source_catalog_url = xmlutil.text(element, "SourceCatalogUrl")
    mod.latest = version_from_element(element.find("LatestVersion"))
    mod.tags = xmlutil.strings(element, "Tags")
    mod.game_languages = [entry.text.strip() for entry in element.findall("GameLanguage")
                          if entry.text and entry.text.strip()]
    mod.patches = []
    for patch in element.findall("Patch"):
        mod.patches.append(ModPatch(ver_from=(patch.get("VerFrom") or "").strip(),
                                    ver_to=number(patch.get("VerTo")),
                                    link=(patch.text or "").strip(),
                                    download_size=_int(patch.get("DownloadSize"))))
    mod.requirements = []
    for requirement in element.findall("Requirement"):
        mod.requirements.append(Requirement(mod_id=xmlutil.text(requirement, "ModID"),
                                            description=xmlutil.text(requirement, "Description")))
    return mod


def parse_bytes(data, source="", name=None):
    try:
        root = ET.fromstring(data)
    except ET.ParseError as e:
        raise CatalogError("catalog XML: %s" % e) from e
    return Catalog(name=name if name is not None else (root.get("Name") or ""),
                   mods=[mod_from_element(node) for node in root.findall("./Mods/Mod")],
                   source=source)


def parse_file(path):
    try:
        with open(os.fspath(path), "rb") as f:
            return parse_bytes(f.read(), source=os.fspath(path))
    except OSError as e:
        raise CatalogError(str(e)) from e


def merge(catalogs):
    """Merge catalogs by mod ID, keeping the first catalog's place and the last details."""
    order, seen = [], {}
    for catalog in catalogs:
        for mod in catalog.mods:
            if not mod.id:
                continue
            if mod.id not in seen:
                order.append(mod.id)
            seen[mod.id] = mod
    name = ", ".join(catalog.name for catalog in catalogs if catalog.name)
    return Catalog(name=name, mods=[seen[mod_id] for mod_id in order])


def encode_url(url):
    """URL with spaces and non-ASCII characters percent-encoded, as urllib needs it.

    Catalog links are written unencoded. ASCII punctuation is left alone, so an already encoded
    link is not encoded twice and a query string stays a query string.
    """
    return quote(url, safe=string.punctuation)


def http_url(link):
    """A 7th Heaven link (`iros://Url/https$host/path`) as an HTTP URL, or "" when unsupported."""
    link = (link or "").strip()
    if not link:
        return ""
    lowered = link.lower()
    if not lowered.startswith("iros://"):
        return link if "://" in link else ""
    kind, _, rest = link[7:].partition("/")
    kind = kind.lower()
    if kind not in ("url", "externalurl"):
        return ""
    if "$" in rest:
        scheme, _, path = rest.partition("$")
        return scheme + "://" + path
    return rest if "://" in rest else ""


def http_links(links):
    """Every HTTP mirror, expanding an empty `iros://ExternalUrl/` with the previous link."""
    found = []
    for link in links:
        if link.lower().rstrip("/") == "iros://externalurl":
            if found:
                found.append(found[-1])
            continue
        url = http_url(link)
        if url:
            found.append(url)
    return found


def gdrive_url(link):
    """A 7th Heaven GDrive link (`iros://GDrive/<file id>`) as Google's download URL."""
    link = (link or "").strip()
    if not link.lower().startswith("iros://gdrive/"):
        return ""
    file_id = link[len("iros://GDrive/"):].strip().strip("/")
    if not file_id:
        return ""
    return "https://docs.google.com/uc?id=%s&export=download" % quote(file_id, safe="")


def download_links(links):
    """Every mod download URL this app can fetch: HTTP mirrors and Google Drive."""
    found = []
    for link in links:
        if link.lower().rstrip("/") == "iros://externalurl":
            if found:
                found.append(found[-1])
            continue
        url = gdrive_url(link) or http_url(link)
        if url:
            found.append(url)
    return found


def iros_url(url):
    return "iros://Url/" + url.replace("://", "$", 1)

"""The data 7th Heaven stores, without the XML or the files it comes from."""

from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation


def number(value, default=Decimal("0")):
    """`1.00`, `1,00` or `1` -> Decimal; anything else -> DEFAULT."""
    if value is None:
        return default
    value = str(value).strip().replace(",", ".")
    if not value:
        return default
    try:
        return Decimal(value)
    except InvalidOperation:
        return default


@dataclass
class Subscription:
    name: str = ""
    url: str = ""
    last_check: str = ""
    failures: int = 0


class Sized:
    """7th Heaven's DownloadSize counts kilobytes, and the files keep it that way."""

    @property
    def size_bytes(self):
        return self.download_size * 1024


@dataclass
class ModVersion(Sized):
    version: Decimal = Decimal("1.00")
    links: list = field(default_factory=list)
    patches: list = field(default_factory=list)
    download_size: int = 0
    release_date: str = ""
    preview_image: str = ""
    release_notes: str = ""
    compatible_versions: str = "All"
    extract_into: str = ""
    extract_sub_folder: str = ""


@dataclass
class ModPatch(Sized):
    ver_from: str = ""
    ver_to: Decimal = Decimal("0")
    link: str = ""
    download_size: int = 0


@dataclass
class Requirement:
    mod_id: str = ""
    description: str = ""


@dataclass
class OptionValue:
    value: int = 0
    name: str = ""
    preview_file: str = ""
    preview_audio: str = ""


@dataclass
class ConfigOption:
    id: str = ""
    name: str = ""
    type: str = "Bool"
    default: int = 0
    description: str = ""
    values: list = field(default_factory=list)


@dataclass
class Mod:
    """A catalog entry, or the `CachedDetails` of an installed one."""

    id: str = ""
    name: str = ""
    author: str = ""
    description: str = ""
    category: str = ""
    link: str = ""
    donation_link: str = ""
    meta_version: Decimal = Decimal("0")
    latest: ModVersion = field(default_factory=ModVersion)
    tags: list = field(default_factory=list)
    game_languages: list = field(default_factory=list)
    patches: list = field(default_factory=list)
    requirements: list = field(default_factory=list)
    source_catalog_name: str = ""
    source_catalog_url: str = ""


@dataclass
class InstalledVersion:
    version: Decimal = Decimal("0")
    details: ModVersion = field(default_factory=ModVersion)
    location: str = ""


@dataclass
class InstalledItem:
    mod_id: str = ""
    mod: Mod = field(default_factory=Mod)
    cache_preview: str = ""
    update_type: str = ""
    versions: list = field(default_factory=list)

    @property
    def latest(self):
        if not self.versions:
            return None
        return max(self.versions, key=lambda v: v.version)

    @property
    def version(self):
        latest = self.latest
        return latest.version if latest else Decimal("0")

    @property
    def location(self):
        latest = self.latest
        return latest.location if latest else ""


@dataclass
class ProfileSetting:
    id: str = ""
    value: int = 0


@dataclass
class ProfileItem:
    mod_id: str = ""
    name: str = ""
    category: str = ""
    active: bool = False
    settings: list = field(default_factory=list)


@dataclass
class Profile:
    name: str = ""
    items: list = field(default_factory=list)

    @property
    def active_items(self):
        return [item for item in self.items if item.active]

    def get(self, mod_id):
        key = str(mod_id).strip().casefold()
        for item in self.items:
            if item.mod_id.strip().casefold() == key:
                return item
        return None


@dataclass
class Library:
    default_update: str = "Notify"
    items: list = field(default_factory=list)
    pending_delete: list = field(default_factory=list)

    def by_id(self):
        return {item.mod_id: item for item in self.items if item.mod_id}

    def get(self, mod_id):
        """The installed item with MOD_ID, ignoring the GUID's case."""
        key = str(mod_id).strip().casefold()
        for item in self.items:
            if item.mod_id.strip().casefold() == key:
                return item
        return None

"""Install downloaded and local mod packages into 7th Heaven's library.

The rules mirror `AppCore/Install.cs` and `AppCore/ModImporter.cs`: a downloaded mod is
`<ModID>_<SafeName>_<Version>.iro`, a plain `.iro` is moved into place, an archive with a root
`.iro` installs that archive, and any other archive extracts to a folder. A local import is
`<ModID>_<name>.iro` or `<ModID>_<name>/`. The library and profile are written only after the
files are in place; older versions are queued in `PendingDelete`.
"""

import os
import re
import shutil
import subprocess
import tempfile
import zipfile
from dataclasses import dataclass, field

from . import iro, library, package, prefs, workshop
from .iro import IroArchive, IroError
from .model import InstalledItem, InstalledVersion, Mod, ProfileItem, number

IRO_SIG = b"IRO\x00"
_SIG = 0x534F5249
_SEVENZIP = b"7z\xbc\xaf\x27\x1c"
_RAR = b"Rar!\x1a\x07"
_GUID = re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")


class InstallError(Exception):
    pass


class DuplicateModError(InstallError):
    pass


@dataclass
class InstallResult:
    mod: object = None
    version: object = number("0")
    location: str = ""
    updated: bool = False
    active: bool = False
    warnings: list = field(default_factory=list)
    deleted: list = field(default_factory=list)
    pending_delete: list = field(default_factory=list)


def safe_str(text):
    """7th Heaven's Install.SafeStr: every non-alphanumeric becomes an underscore."""
    return "".join(ch if ch.isalnum() else "_" for ch in str(text))


def downloaded_name(mod, version):
    return "%s_%s_%s.iro" % (mod.id, safe_str(mod.name), version)


def imported_name(mod, name, iro):
    return "%s_%s%s" % (mod.id, name, ".iro" if iro else "")


def find_update_patch(mod, from_version):
    """The catalog patch whose VerFrom includes FROM and whose VerTo is the latest version."""
    target = number(mod.latest.version)
    for patch in getattr(mod, "patches", []) or []:
        if not patch.link or number(patch.ver_to) != target:
            continue
        versions = [number(part) for part in str(patch.ver_from).replace(",", " ").split()]
        if from_version in versions:
            return patch
    return None


def is_iro(path):
    try:
        with open(path, "rb") as f:
            header = f.read(16)
    except OSError:
        return False
    return len(header) == 16 and int.from_bytes(header[:4], "little") == _SIG


def is_7z(path):
    try:
        with open(path, "rb") as f:
            header = f.read(8)
    except OSError:
        return False
    return header.startswith(_SEVENZIP) or header.startswith(_RAR)


def has_iro(path):
    """True when a local package is an .iro or an archive that holds one."""
    if is_iro(path):
        return True
    if zipfile.is_zipfile(path):
        with zipfile.ZipFile(path) as archive:
            return any(not info.is_dir() and info.filename.lower().endswith(".iro")
                       for info in archive.infolist())
    if is_7z(path) or os.fspath(path).lower().endswith((".7z", ".rar")):
        tool = package.sevenzip()
        if tool is None:
            return False
        result = subprocess.run([tool, "l", "-slt", "-ba", os.fspath(path)],
                                capture_output=True, text=True)
        if result.returncode != 0:
            return False
        return any(line.startswith("Path = ") and line.lower().endswith(".iro")
                   for line in result.stdout.splitlines())
    return False


def safe_file_name(text):
    """A display name that is also a safe leaf name; spaces and most punctuation stay."""
    cleaned = "".join("_" if ch in '<>:"/\\|?*' or ord(ch) < 32 else ch for ch in str(text))
    cleaned = cleaned.strip().rstrip(".")
    return cleaned or "Mod" 


def name_from_path(path):
    """7th Heaven's ParseNameFromFileOrFolder: drop a GUID prefix, underscores become spaces."""
    name = os.path.basename(os.fspath(path).rstrip("/\\"))
    if "." in name:
        name = name.rsplit(".", 1)[0]
    match = _GUID.search(name)
    if match:
        name = name[match.end():].replace("_", " ").strip()
    return name


def id_from_path(path):
    match = _GUID.search(os.path.basename(os.fspath(path)))
    if match:
        return match.group(0)
    import uuid
    return str(uuid.uuid4())


def _check_name(component, what):
    if not component or component.strip() in (".", "..") or "/" in component or "\\" in component:
        raise InstallError("The %s is not a safe file name: %r" % (what, component))
    return component


class Installer:
    """Installs packages for one workshop; call it from a worker thread for big packages."""

    def __init__(self, shop):
        if shop.settings is None:
            shop.load()
        self.shop = shop

    # -- public -----------------------------------------------------------------------------

    def install_download(self, mod, source_path, version=None):
        """Install a downloaded package from the library temp folder."""
        if not mod.id:
            raise InstallError("The catalog entry has no mod ID.")
        _check_name(mod.id, "mod ID")
        version = number(version if version is not None else mod.latest.version)
        existing = self.shop.load_library().get(mod.id)
        if existing is not None and existing.version >= version:
            raise DuplicateModError(
                "%s v%s is already installed; the catalog offers v%s."
                % (existing.mod.name or mod.id, existing.version, version))
        dest_name = downloaded_name(mod, version)
        folder = self.shop.library_folder()
        if not folder:
            raise InstallError("The library folder (LibraryLocation) is not set in settings.xml.")
        os.makedirs(folder, exist_ok=True)
        final = self._prepare(source_path, folder, dest_name,
                             extract_into=mod.latest.extract_into,
                             extract_sub_folder=mod.latest.extract_sub_folder,
                             keep_source=False)
        details = self._details_from_package(final, mod, version)
        result = self._register(details, os.path.basename(final), existing)
        result.warnings = _dedupe(result.warnings + self._catalog_warnings(mod))
        try:
            if os.path.exists(source_path) and os.path.abspath(source_path) != os.path.abspath(final):
                os.unlink(source_path)
        except OSError:
            pass
        return result

    def import_local(self, path, name=None):
        """Import a local folder, `.iro`, `.zip` or `.7z` package into the library."""
        path = os.fspath(path)
        if not os.path.exists(path):
            raise InstallError("No such file or folder: %s" % path)
        try:
            info = package.read_mod_info(path)
        except (package.PackageError, OSError) as e:
            raise InstallError(str(e)) from e
        mod = info.mod
        if not mod.id:
            mod.id = id_from_path(path)
        _check_name(mod.id, "mod ID")
        display = name or mod.name or name_from_path(path) or "Imported mod"
        mod.name = mod.name or display
        display = safe_file_name(display)
        existing = self.shop.load_library().get(mod.id)
        if existing is not None and existing.version >= mod.latest.version:
            raise DuplicateModError(
                "%s v%s is already installed; this package is v%s."
                % (existing.mod.name or mod.id, existing.version, mod.latest.version))
        iro_mode = os.path.isfile(path) and has_iro(path)
        dest_name = imported_name(mod, display, iro_mode)
        folder = self.shop.library_folder()
        if not folder:
            raise InstallError("The library folder (LibraryLocation) is not set in settings.xml.")
        os.makedirs(folder, exist_ok=True)
        replace = (existing is not None
                   and existing.location.strip().casefold() == dest_name.strip().casefold())
        final = self._prepare(path, folder, dest_name, keep_source=True, replace=replace)
        details = self._details_from_package(final, mod, mod.latest.version)
        return self._register(details, os.path.basename(final), existing)

    def auto_import(self):
        """Register mods put straight into the library folder, as 7th Heaven does at start.

        Returns (names imported, "name: reason" for the ones that failed).
        """
        folder = self.shop.library_folder()
        if not folder or not os.path.isdir(folder):
            return [], []
        current = self.shop.load_library()
        known = {version.location.casefold() for item in current.items for version in item.versions}
        known |= {name.casefold() for name in current.pending_delete}
        imported, failed = [], []
        for name in sorted(os.listdir(folder), key=str.casefold):
            path = os.path.join(folder, name)
            lowered = name.casefold()
            if not (os.path.isdir(path) or lowered.endswith(".iro")):
                continue
            if lowered.endswith(("temp", ".part", ".7thdroid-old")) or lowered in known:
                continue
            try:
                title = name_from_path(path) or name
                fallback = Mod(id=id_from_path(path), name=title)
                details = self._details_from_package(path, fallback, number("1.00"))
                _check_name(details.id, "mod ID")
                if self.shop.load_library().get(details.id) is not None:
                    continue  # another copy of an installed mod; leave both where they are
                self._register(details, name, None)
                imported.append(details.name)
            except (InstallError, workshop.WorkshopError, OSError, ValueError) as e:
                failed.append("%s: %s" % (name, e))
        return imported, failed

    def apply_patch_update(self, mod, patch_path, version=None):
        """Apply a downloaded `.irop` to the installed `.iro`, then update its library entry."""
        existing = self.shop.load_library().get(mod.id)
        if existing is None:
            raise InstallError("The mod %s is not installed." % (mod.name or mod.id))
        location = existing.location
        if not location.lower().endswith(".iro"):
            raise InstallError("Patches can only update .iro mods; this is %s." % location)
        folder = self.shop.library_folder()
        if not folder:
            raise InstallError("The library folder (LibraryLocation) is not set in settings.xml.")
        target = library.safe_library_path(folder, location)
        if target is None or not os.path.isfile(target):
            raise InstallError("The installed .iro is missing: %s" % location)
        try:
            iro.apply_patch(target, patch_path)
        except (IroError, OSError) as e:
            raise InstallError("Could not apply the update patch: %s" % e) from e
        version = number(version if version is not None else mod.latest.version)
        details = self._details_from_package(target, mod, version)
        return self._register(details, location, existing)

    # -- preparing the files ----------------------------------------------------------------

    def _part(self, folder, dest_name):
        return os.path.join(folder, dest_name + ".part")

    def _finish_part(self, part, destination, replace=False):
        if os.path.exists(destination):
            if not replace:
                raise InstallError("%s already exists in the mod library." % destination)
            _remove_any(destination)
        os.replace(part, destination)
        return destination

    def _prepare(self, source, folder, dest_name, extract_into="", extract_sub_folder="",
                 keep_source=False, replace=False):
        _check_name(dest_name, "installed mod name")
        destination = os.path.join(folder, dest_name)
        part = self._part(folder, dest_name)
        _remove_any(part)
        try:
            if os.path.isdir(source):
                shutil.copytree(source, part, symlinks=True)
                if not keep_source:
                    shutil.rmtree(source)
                return self._finish_part(part, destination, replace)
            if is_iro(source):
                try:
                    with IroArchive(source) as archive:
                        if not archive.valid():
                            raise InstallError("%s is not a valid .iro archive." % source)
                except IroError as e:
                    raise InstallError(str(e)) from e
                if keep_source:
                    shutil.copy2(source, part)
                else:
                    os.replace(source, part)
                return self._finish_part(part, destination, replace)
            if zipfile.is_zipfile(source):
                destination = self._prepare_zip(source, folder, part, destination, dest_name,
                                                extract_into, extract_sub_folder, replace)
            elif is_7z(source) or os.fspath(source).lower().endswith((".7z", ".rar")):
                destination = self._prepare_7z(source, folder, part, destination, dest_name,
                                               extract_into, extract_sub_folder, replace)
            else:
                raise InstallError("%s is not a mod package." % source)
            if not keep_source and os.path.exists(source):
                os.unlink(source)
            return destination
        except Exception:
            _remove_any(part)
            raise

    def _prepare_zip(self, source, folder, part, destination, dest_name,
                     extract_into, extract_sub_folder, replace=False):
        with zipfile.ZipFile(source) as archive:
            names = [info.filename for info in archive.infolist() if not info.is_dir()]
            iro = _pick_iro(names, extract_sub_folder)
            if iro is not None:
                with archive.open(iro) as src, open(part, "wb") as out:
                    shutil.copyfileobj(src, out)
                _validate_iro(part)
                return self._finish_part(part, destination, replace)
            folder_name = _folder_name(dest_name)
            destination = os.path.join(folder, folder_name)
            part = self._part(folder, folder_name)
            _remove_any(part)
            target = os.path.join(part, extract_into) if extract_into else part
            os.makedirs(target, exist_ok=True)
            _extract_zip(archive, target, extract_sub_folder)
            return self._finish_part(part, destination, replace)

    def _prepare_7z(self, source, folder, part, destination, dest_name,
                    extract_into, extract_sub_folder, replace=False):
        tool = package.sevenzip()
        if tool is None:
            raise InstallError("7z is needed to install %s." % source)
        work = tempfile.mkdtemp(prefix="7thdroid-install-", dir=folder)
        try:
            result = subprocess.run([tool, "x", "-y", "-bd", "-o" + work, os.fspath(source)],
                                    capture_output=True, text=True)
            if result.returncode != 0:
                raise InstallError("7z could not extract %s: %s" % (source, result.stderr.strip()))
            names = [os.path.relpath(os.path.join(root, name), work)
                     for root, _dirs, files in os.walk(work) for name in files]
            iro = _pick_iro(names, extract_sub_folder)
            if iro is not None:
                shutil.move(os.path.join(work, iro), part)
                _validate_iro(part)
                return self._finish_part(part, destination, replace)
            folder_name = _folder_name(dest_name)
            destination = os.path.join(folder, folder_name)
            part = self._part(folder, folder_name)
            _remove_any(part)
            target = os.path.join(part, extract_into) if extract_into else part
            os.makedirs(target, exist_ok=True)
            for root, _dirs, files in os.walk(work):
                for name in files:
                    source_file = os.path.join(root, name)
                    relative = os.path.relpath(source_file, work)
                    if extract_sub_folder:
                        prefix = extract_sub_folder.replace("\\", "/").strip("/").casefold()
                        normalized = relative.replace("\\", "/")
                        if not normalized.casefold().startswith(prefix + "/"):
                            continue
                        relative = normalized[len(prefix) + 1:]
                    to = os.path.join(target, relative)
                    os.makedirs(os.path.dirname(to), exist_ok=True)
                    shutil.move(source_file, to)
            return self._finish_part(part, destination, replace)
        finally:
            shutil.rmtree(work, ignore_errors=True)

    def _details_from_package(self, final, fallback, version):
        try:
            info = package.read_mod_info(final)
        except (package.PackageError, OSError):
            info = None
        if info is None:
            # ExtractInto can put mod.xml below the installed folder; look once there.
            try:
                extract_into = fallback.latest.extract_into
                if extract_into:
                    info = package.read_mod_info(os.path.join(final, extract_into))
            except (package.PackageError, OSError):
                info = None
        mod = info.mod if info is not None else fallback
        if info is None:
            # A copy, so the cached entry doesn't share the caller's catalog object.
            import copy
            mod = copy.deepcopy(fallback)
        mod.id = mod.id or fallback.id
        mod.name = mod.name or fallback.name
        if mod.latest.version < version:
            mod.latest.version = version
        if not mod.latest.release_date:
            mod.latest.release_date = fallback.latest.release_date
        if not mod.category:
            mod.category = fallback.category
        if not mod.author:
            mod.author = fallback.author
        return mod

    def _catalog_warnings(self, mod):
        warnings = []
        for requirement in getattr(mod, "requirements", []) or []:
            if self.shop.load_library().get(requirement.mod_id) is None:
                warnings.append("Needs %s, which is not installed." % (
                    requirement.description or requirement.mod_id))
        return warnings

    # -- registering --------------------------------------------------------------------------

    def _register(self, mod, dest_name, existing):
        folder = self.shop.library_folder()
        library_file = self.shop.library_file_object()
        old_locations = []
        if existing is not None:
            old_locations = [version.location for version in existing.versions if version.location]
        installed = InstalledItem(
            mod_id=mod.id,
            mod=mod,
            cache_preview="",
            update_type=(existing.update_type if existing is not None and existing.update_type
                         else library_file.library.default_update),
            versions=[InstalledVersion(details=mod.latest, location=dest_name)],
        )
        library_file.put(installed, details=True)
        library_file.remove_pending_delete(dest_name)
        library_file.queue_pending_delete(
            [location for location in old_locations
             if location.strip().casefold() != dest_name.strip().casefold()])
        deleted = library_file.attempt_deletions(folder)
        library_file.save()
        self.shop.library = library_file.library
        self.shop._modinfo_cache.clear()

        held_back = False
        profile_file = self.shop.profile_file()
        unsupported = ""
        if not profile_file.has(mod.id):
            active = "AutoActiveNewMods" in self.shop.settings.options
            held_back = (active and prefs.Prefs().get("warn_mod_code")
                         and bool(self.shop.mod_code_files(mod.id)))
            active = active and not held_back
            unsupported = self.shop.mod_unsupported(mod.id) if active else ""
            if unsupported:
                active = False
            profile_file.add(ProfileItem(mod_id=mod.id, name=mod.name,
                                         category=mod.category, active=active))
            profile_file.save()
        else:
            active = bool(profile_file.get(mod.id).active)
        sort_warning = ""
        if "AutoSortMods" in self.shop.settings.options:
            # 7th Heaven re-sorts the list after an install, so a new mod's OrderConstraints
            # still hold (and it lands in its category's place).
            try:
                self.shop.auto_sort()
            except workshop.WorkshopError as e:
                sort_warning = "Could not sort the profile: %s" % e
        warnings = self.shop.requirement_warnings(mod.id)
        if unsupported:
            warnings.append(unsupported)
        if held_back:
            warnings.append("%s contains code, so it was not enabled. Enable it from "
                            "Installed mods if you trust it." % mod.name)
        if sort_warning:
            warnings.append(sort_warning)
        result = InstallResult(
            mod=mod, version=mod.latest.version, location=dest_name,
            updated=existing is not None, active=active,
            warnings=warnings,
            deleted=deleted.deleted, pending_delete=deleted.pending,
        )
        return result


def _dedupe(messages):
    found = []
    for message in messages:
        if message not in found:
            found.append(message)
    return found


def _folder_name(dest_name):
    if dest_name.lower().endswith(".iro"):
        return dest_name[:-4]
    return dest_name


def _pick_iro(names, extract_sub_folder=""):
    candidates = [name for name in names
                  if name.replace("\\", "/").lower().endswith(".iro")]
    if extract_sub_folder:
        prefix = extract_sub_folder.replace("\\", "/").strip("/").casefold() + "/"
        narrowed = [name for name in candidates
                    if name.replace("\\", "/").casefold().startswith(prefix)]
        if narrowed:
            candidates = narrowed
    root = [name for name in candidates if "/" not in name.replace("\\", "/")]
    if root:
        return sorted(root)[0]
    return sorted(candidates)[0] if candidates else None


def _extract_zip(archive, destination, sub_folder=""):
    root = os.path.abspath(os.fspath(destination))
    prefix = ""
    if sub_folder:
        prefix = sub_folder.replace("\\", "/").strip("/").casefold()
    for info in archive.infolist():
        name = info.filename.replace("\\", "/")
        if prefix:
            if name.casefold() == prefix or not name.casefold().startswith(prefix + "/"):
                continue
            name = name[len(prefix) + 1:]
        if not name or name.endswith("/") or info.is_dir():
            continue
        target = os.path.abspath(os.path.join(root, name))
        if os.path.commonpath([root, target]) != root:
            raise InstallError("%s escapes the destination" % info.filename)
        os.makedirs(os.path.dirname(target), exist_ok=True)
        with archive.open(info) as src, open(target, "wb") as out:
            shutil.copyfileobj(src, out)


def _validate_iro(path):
    try:
        with IroArchive(path) as archive:
            if not archive.valid():
                raise InstallError("%s is not a valid .iro archive." % path)
    except IroError as e:
        raise InstallError(str(e)) from e


def _remove_any(path):
    if os.path.isdir(path) and not os.path.islink(path):
        shutil.rmtree(path, ignore_errors=True)
    else:
        try:
            os.unlink(path)
        except OSError:
            pass

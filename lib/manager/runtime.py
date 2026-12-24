"""The runtime profile: what the active mods ask of the loader, built from 7th Heaven's files.

7th Heaven's manager decides, just before it starts FF7, which mods are active and which of their
folders, conditions and native libraries apply. This module mirrors that decision in Python and
returns a `RuntimeProfile`; `loader_profile` writes it for the loader. The model keeps the fields
the loader does not use (`.NET` assemblies, side programs, FFNx flags and variables) so that
7thDroid can refuse or warn about them and apply the FFNx flags itself.

The CLI is for debugging:

    python -m manager.runtime build COMPATDATA [--profile NAME]
"""

import argparse
import json
import os
import re
import sys
import tomllib
from dataclasses import dataclass, field

from . import package, paths, workshop
from .model import ProfileSetting

_OPERATOR = re.compile(r"(!=|<=|>=|=|<|>)")


# An option of this name in a mod's conditions means FFNx's setting, not one of the mod's own.
FFNX_PREFIX = "ffnx_"


# ---- the profile's data ----------------------------------------------------------------


class Conditional:
    pass


@dataclass
class And(Conditional):
    children: list = field(default_factory=list)


@dataclass
class Or(Conditional):
    children: list = field(default_factory=list)


@dataclass
class Not(Conditional):
    child: Conditional = None


@dataclass
class RuntimeVar(Conditional):
    var: str = ""
    values: str = ""


@dataclass
class ConditionalFolder:
    folder: str = ""
    conditions: dict = field(default_factory=dict)


@dataclass
class ProgramInfo:
    path_to_program: str = ""
    program_args: str = ""
    close_all_instances: bool = False
    wait_for_window_to_show: bool = False
    window_title: str = ""
    wait_timeout_in_seconds: int = 0


@dataclass
class FFNxFlag:
    key: str = ""
    value: str = ""
    values: list = field(default_factory=list)
    attributes: dict = field(default_factory=dict)


@dataclass
class Variable:
    name: str = ""
    value: str = ""


@dataclass
class RuntimeMod:
    name: str = ""  # for messages; the loader never sees it
    base_folder: str = ""
    extra_folders: list = field(default_factory=list)
    conditionals: list = field(default_factory=list)
    load_libraries: list = field(default_factory=list)
    load_assemblies: list = field(default_factory=list)
    load_plugins: list = field(default_factory=list)
    load_programs: list = field(default_factory=list)
    ffnx_config: list = field(default_factory=list)
    variables: list = field(default_factory=list)


@dataclass
class RuntimeProfile:
    log_file: str = None
    options: int = 0
    mod_path: str = ""
    ff7_path: str = ""
    game_files: list = field(default_factory=list)
    monitor_paths: list = field(default_factory=list)
    mods: list = field(default_factory=list)


class ProfileError(Exception):
    """The profile cannot be built from these files."""


# ---- Windows paths ---------------------------------------------------------------------


def windows_join(base, name):
    if not base:
        return name
    return base.rstrip("\\") + "\\" + name.lstrip("\\")


def windows_dirname(path):
    path = path.rstrip("\\")
    if "\\" not in path:
        return ""
    return path.rsplit("\\", 1)[0]


# ---- condition checks ------------------------------------------------------------------


def _config_setting(spec, lookup):
    """Evaluate `<Option>`'s `ID op value` against LOOKUP(ID) -> ProfileSetting|None."""
    if spec is None:
        return True
    spec = spec.strip()
    if not spec:
        return True
    parts = _OPERATOR.split(spec)
    if len(parts) != 3:
        return False
    name, operator, raw = parts[0].strip(), parts[1], parts[2].strip()
    setting = lookup(name)
    if setting is None:
        return False
    try:
        value = int(raw)
    except ValueError:
        return False
    current = setting.value
    if operator == "=":
        return value == current
    if operator == "!=":
        return value != current
    if operator == "<":
        return value < current
    if operator == ">":
        return value > current
    if operator == "<=":
        return value <= current
    if operator == ">=":
        return value >= current
    return False


def read_ffnx_settings(folder):
    """FOLDER's FFNx.toml as a dict; empty when it is missing or unreadable."""
    try:
        with open(os.path.join(folder, "FFNx.toml"), encoding="utf-8-sig") as f:
            return tomllib.loads(f.read())
    except (OSError, ValueError):
        return {}


def normalize_language(language):
    value = (language or "").strip().lower()
    return {"fr": "fr", "de": "de", "es": "es", "ja": "ja", "ff7_ja": "ja",
            "en": "en", "ff7_en": "en"}.get(value, "en")


def matches_language(language, selected):
    selected_code = normalize_language(selected).upper()
    value = (language or "").strip()
    return value.upper() in ("ANY", "*") or value.upper() == selected_code


def _normalize_mod_path(path):
    value = (path or "").strip().replace("/", "\\")
    while value.startswith(".\\"):
        value = value[2:]
    return value.strip("\\")


def _is_in_folder(path, folder):
    folder = _normalize_mod_path(folder)
    return bool(folder) and path.lower().startswith((folder + "\\").lower())


def keep_dlls_of_active_folders(dlls, declared_folders, active_folders):
    """Mirror `RuntimeMod.KeepDllsOfActiveFolders`."""
    result = []
    for dll in dlls:
        normalized = _normalize_mod_path(dll)
        if (not any(_is_in_folder(normalized, folder) for folder in declared_folders)
                or any(_is_in_folder(normalized, folder) for folder in active_folders)):
            result.append(normalized)
    return result


def base_variables_path():
    """The table of friendly runtime-variable names, shipped with 7thDroid."""
    here = os.path.dirname(os.path.abspath(__file__))
    return os.path.join(here, "..", "..", "assets", "variables", "variables.json")


def read_base_variables(path=None):
    """The `variables` of variables.json as a case-insensitive lookup (lower-cased names)."""
    with open(path or base_variables_path(), encoding="utf-8") as f:
        variables = json.load(f)["variables"]
    return {name.lower(): spec for name, spec in variables.items()}


class _Builder:
    def __init__(self, shop, profile=None, log_file=None):
        self.aliases = {}
        self.shop = shop
        self.settings = shop.settings
        self.library = shop.load_library()
        self.profile = profile if profile is not None else shop.load_profile()
        self.log_file = log_file
        self._modinfo = {}
        self._ffnx = None

    # -- settings -----------------------------------------------------------------------

    def _installed(self, item):
        return self.library.by_id().get(item.mod_id)

    def _location_linux(self, installed):
        if installed is None or not installed.location:
            return None
        folder = self.shop.library_folder()
        if not folder:
            return None
        return os.path.join(folder, installed.location.replace("\\", "/"))

    def _location_windows(self, installed):
        if installed is None or not installed.location:
            return None
        return windows_join(self.settings.library_location,
                            installed.location.replace("/", "\\"))

    def _modinfo_for(self, item):
        installed = self._installed(item)
        if installed is None:
            return None
        if item.mod_id in self._modinfo:
            return self._modinfo[item.mod_id]
        location = self._location_linux(installed)
        info = None
        if location and os.path.exists(location):
            try:
                info = package.read_mod_info(location)
            except (package.PackageError, OSError):
                info = None
        if info is None:
            info = package.parse_mod_info(b"<ModInfo />")
        self._modinfo[item.mod_id] = info
        return info

    def _option_default(self, item, option_id):
        info = self._modinfo_for(item)
        if info is None:
            return None
        option = info.option(option_id)
        if option is None:
            return None
        return ProfileSetting(id=option.id, value=option.default)

    def _setting_lookup(self, item):
        info = self._modinfo_for(item)

        def lookup(option_id):
            for setting in item.settings:
                if setting.id.lower() == option_id.lower():
                    return setting
            if info is not None:
                option = info.option(option_id)
                if option is not None:
                    return ProfileSetting(id=option.id, value=option.default)
            return None

        return lookup

    def _own_option_lookup(self, item):
        """The lookup for a mod's own conditions: its settings, and FFNx's as `ffnx_<key>`.

        As in 7th Heaven, true and false are 1 and 0, and a key FFNx.toml does not have is 0."""
        own = self._setting_lookup(item)

        def lookup(option_id):
            if not option_id.lower().startswith(FFNX_PREFIX):
                return own(option_id)
            if self._ffnx is None:
                folder = paths.game_folder(self.settings.ff7_exe, self.shop.drive_c)
                self._ffnx = read_ffnx_settings(folder) if folder else {}
            value = self._ffnx.get(option_id[len(FFNX_PREFIX):], 0)
            return ProfileSetting(id=option_id, value=int(value)) if isinstance(value, int) else None

        return lookup

    def _other_option_lookup(self, mod_id):
        other = next((item for item in self.profile.items
                      if item.active and item.mod_id.lower() == mod_id.lower()), None)
        if other is None:
            return None
        return self._setting_lookup(other)

    # -- ActiveWhen ---------------------------------------------------------------------

    def _is_other_mod_active(self, mod_id):
        return any(item.active and item.mod_id.lower() == mod_id.strip().lower()
                   for item in self.profile.items)

    def _is_game_language_active(self, language):
        release = self.settings.ff7_version
        supports = release in ("SteamReRelease", "WindowsStore", "GOG")
        selected = self.settings.game_launch_settings.get("SelectedGameLanguage", "en")
        if not supports:
            selected = "en"
        return matches_language(language, selected)

    def _condition_active(self, element):
        if element is None:
            return True
        tag = element.tag.lower()
        if tag == "and":
            return all(self._condition_active(child) for child in element if child.tag)
        if tag == "or":
            return any(self._condition_active(child) for child in element if child.tag)
        if tag == "not":
            child = next((child for child in element if child.tag), None)
            if child is None:
                raise ProfileError("a <Not> has no child condition")
            return not self._condition_active(child)
        if tag == "option":
            spec = (element.text or "").strip()
            mod_id = (element.get("Mod") or "").strip()
            if mod_id:
                lookup = self._other_option_lookup(mod_id)
                return lookup is not None and _config_setting(spec, lookup)
            return _config_setting(spec, self._own_option_lookup(self._current_item))
        if tag == "gamelanguage":
            return self._is_game_language_active((element.text or "").strip())
        if tag == "mod":
            return self._is_other_mod_active((element.text or "").strip())
        raise ProfileError("<ActiveWhen> has an unknown condition <%s>" % element.tag)

    def _active_when(self, active_when, attribute):
        """`ActiveWhen.Parse`: the <ActiveWhen> child, or the legacy attribute."""
        if active_when is not None:
            child = next((child for child in active_when if child.tag), None)
            if child is None:
                raise ProfileError("<ActiveWhen> is empty")
            return self._condition_active(child)
        if attribute:
            return _config_setting(attribute,
                                   self._own_option_lookup(self._current_item))
        return True

    # -- profile ------------------------------------------------------------------------

    def _alias_table(self):
        """7th Heaven's `rebuildVars`: the base table, then every installed mod's `<Variable>`s.

        A later entry replaces an earlier one, and an alias is looked up once (no recursion).
        """
        table = read_base_variables()
        for installed in self.library.items:
            info = self.shop.mod_info(installed.mod_id)
            if info is None:
                continue
            for variable in info.variables:
                if variable["name"]:
                    table[variable["name"].lower()] = variable["value"]
        return table

    def build(self):
        self.aliases = self._alias_table()
        game_linux = paths.game_folder(self.settings.ff7_exe, self.shop.drive_c)
        if not game_linux:
            raise ProfileError(
                "FF7Exe in settings.xml is not on a drive of this prefix")
        install_path = paths.linux_to_windows(game_linux, self.shop.drive_c)
        game_files = []
        if os.path.isdir(game_linux):
            for root, _, names in os.walk(game_linux):
                for name in names:
                    full = os.path.join(root, name)
                    game_files.append(paths.linux_to_windows(full, self.shop.drive_c))
        game_files.sort(key=str.lower)

        monitor_paths = [
            windows_join(install_path, "data"),
            windows_join(install_path, "mods\\Textures"),
        ]
        for extra in self.settings.extra_folders:
            if extra:
                monitor_paths.append(windows_join(install_path, extra))

        mods = []
        for item in self.profile.items:
            if not item.active:
                continue
            self._current_item = item
            runtime = self._runtime_mod(item)
            if runtime is not None:
                mods.append(runtime)

        return RuntimeProfile(
            log_file=self.log_file,
            options=1 if self.log_file else 0,
            mod_path=self.settings.library_location,
            ff7_path=install_path,
            game_files=game_files,
            monitor_paths=monitor_paths,
            mods=mods,
        )

    def _runtime_mod(self, item):
        installed = self._installed(item)
        if installed is None:
            return None
        location = self._location_windows(installed)
        info = self._modinfo_for(item)
        if info is None:
            info = package.parse_mod_info(b"<ModInfo />")

        # GetRuntime adds a default ProfileSetting for every mod.xml option.
        for option in info.config_options:
            if not any(setting.id.lower() == option.id.lower() for setting in item.settings):
                item.settings.append(ProfileSetting(id=option.id, value=option.default))

        extra_folders = [mf.folder for mf in info.mod_folder_infos
                         if self._active_when_from(mf, item)]
        conditionals = []
        for conditional in info.conditionals:
            if not self._active_when_from(conditional, item):
                continue
            conditions = {}
            for child in conditional.conditions:
                # An old-style <Conditional> has no ApplyTo: 7th Heaven stores it as "" and
                # the loader treats it as applying to every file in the folder.
                key = child.get("ApplyTo") or ""
                conditions[key] = self._conditional(child)
            conditionals.append(ConditionalFolder(folder=conditional.folder,
                                                  conditions=conditions))

        declared = [mf.folder for mf in info.mod_folder_infos]
        declared += [c.folder for c in info.conditionals]
        active = list(extra_folders)
        active += [c.folder for c in conditionals]

        load_programs = [ProgramInfo(
            path_to_program=program["path"],
            program_args=program["args"],
            close_all_instances=program["close_all"],
            wait_for_window_to_show=program["wait_for_window"],
            window_title=program["window_title"],
            wait_timeout_in_seconds=program["timeout"],
        ) for program in info.load_programs]

        return RuntimeMod(
            name=item.name or installed.mod.name or installed.mod_id,
            base_folder=location or "",
            extra_folders=extra_folders,
            conditionals=conditionals,
            load_libraries=keep_dlls_of_active_folders(
                info.load_libraries, declared, active),
            load_assemblies=keep_dlls_of_active_folders(
                info.load_assemblies, declared, active),
            load_plugins=keep_dlls_of_active_folders(
                info.load_plugins, declared, active),
            load_programs=load_programs,
            ffnx_config=_ffnx_flags(info.ffnx_config),
            variables=[Variable(name=variable["name"], value=variable["value"])
                       for variable in info.variables],
        )

    def _active_when_from(self, container, item):
        self._current_item = item
        return self._active_when(getattr(container, "active_when", None),
                                 getattr(container, "active_when_attribute", None))

    def _conditional(self, element):
        tag = element.tag.lower()
        if tag == "and":
            return And([self._conditional(child) for child in element if child.tag])
        if tag == "or":
            return Or([self._conditional(child) for child in element if child.tag])
        if tag == "not":
            child = next((child for child in element if child.tag), None)
            if child is None:
                raise ProfileError("a <Not> has no child condition")
            return Not(self._conditional(child))
        if tag == "runtimevar":
            var = (element.get("Var") or "").strip()
            var = self.aliases.get(var.lower(), var)
            return RuntimeVar(var=var, values=(element.get("Values") or "").strip())
        raise ProfileError("a <Conditional> has an unknown condition <%s>" % element.tag)


def _ffnx_flags(element):
    if element is None:
        return []
    flags = []
    for child in element:
        flag = FFNxFlag(key=child.tag)
        if len(child):
            flag.values = [(item.text or "").strip() for item in child]
        else:
            flag.value = (child.text or "").strip()
        try:
            flag.attributes = {name: int(value) for name, value in child.attrib.items()}
        except ValueError as e:
            raise ProfileError("%s has a non-numeric attribute" % child.tag) from e
        flags.append(flag)
    return flags


def build_runtime_profile(shop, profile=None, log_file=None):
    """Build the profile for SHOP's current profile.

    With LOG_FILE, the loader writes its detailed startup log there. Friendly variable names in
    conditions such as `Time` become their `Byte:0x...` specs, as 7th Heaven does before it
    starts the game, so the loader only ever sees concrete specs."""
    return _Builder(shop, profile, log_file).build()


# ---- canonical text --------------------------------------------------------------------


def _conditional_text(value):
    if isinstance(value, And):
        return "And(" + ", ".join(_conditional_text(child) for child in value.children) + ")"
    if isinstance(value, Or):
        return "Or(" + ", ".join(_conditional_text(child) for child in value.children) + ")"
    if isinstance(value, Not):
        return "Not(" + _conditional_text(value.child) + ")"
    if isinstance(value, RuntimeVar):
        return "RuntimeVar(%r, %r)" % (value.var, value.values)
    return repr(value)


def canonical_text(profile):
    lines = ["RuntimeProfile:"]
    lines.append("  log_file: %r" % profile.log_file)
    lines.append("  options: %d" % profile.options)
    lines.append("  mod_path: %r" % profile.mod_path)
    lines.append("  ff7_path: %r" % profile.ff7_path)
    lines.append("  game_files:")
    for path in sorted(profile.game_files, key=str.lower):
        lines.append("    %r" % path)
    lines.append("  monitor_paths:")
    for path in profile.monitor_paths:
        lines.append("    %r" % path)
    lines.append("  mods:")
    for mod in profile.mods:
        lines.append("    RuntimeMod:")
        lines.append("      base_folder: %r" % mod.base_folder)
        lines.append("      extra_folders: %r" % mod.extra_folders)
        lines.append("      conditionals:")
        for folder in mod.conditionals:
            lines.append("        folder: %r" % folder.folder)
            for key in sorted(folder.conditions):
                lines.append("          %r: %s" % (key, _conditional_text(folder.conditions[key])))
        lines.append("      load_libraries: %r" % mod.load_libraries)
        lines.append("      load_assemblies: %r" % mod.load_assemblies)
        lines.append("      load_plugins: %r" % mod.load_plugins)
        lines.append("      load_programs:")
        for program in mod.load_programs:
            lines.append("        %r" % (program,))
        lines.append("      ffnx_config:")
        for flag in mod.ffnx_config:
            lines.append("        key: %r" % flag.key)
            lines.append("          value: %r" % flag.value)
            lines.append("          values: %r" % flag.values)
            lines.append("          attributes: %r" % sorted(flag.attributes.items()))
        lines.append("      variables:")
        for variable in mod.variables:
            lines.append("        %r: %r" % (variable.name, variable.value))
    return "\n".join(lines) + "\n"


# ---- CLI -------------------------------------------------------------------------------


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python -m manager.runtime",
                                     description="Print the runtime profile of a 7th Heaven prefix")
    sub = parser.add_subparsers(dest="command", required=True)
    build = sub.add_parser("build", help="print the profile built from a 7th Heaven prefix")
    build.add_argument("compatdata")
    build.add_argument("--profile")
    args = parser.parse_args(argv)
    try:
        shop = workshop.Workshop(args.compatdata).load()
        profile = shop.load_profile(args.profile) if args.profile else None
        sys.stdout.write(canonical_text(build_runtime_profile(shop, profile)))
    except (OSError, workshop.WorkshopError, ProfileError) as e:
        print(e, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

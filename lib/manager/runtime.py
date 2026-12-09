"""AppWrapper's runtime profile: build `.7thWrapperProfile` from 7th Heaven's files.

7th Heaven writes a BinaryFormatter stream of `AppWrapper.RuntimeProfile` just before it starts
FF7 (`GameLauncher.CreateRuntimeProfile`, `ProfileItem.GetRuntime`). This module mirrors that
build in Python, reads the stream back for tests and debugging, and writes it with `nrbf`.

The CLI is for debugging:

    python -m manager.runtime dump FILE
    python -m manager.runtime compare A B
    python -m manager.runtime build COMPATDATA OUTPUT [--profile NAME]
"""

import argparse
import os
import re
import sys
from dataclasses import dataclass, field

from . import nrbf, package, paths, workshop
from .model import ProfileSetting

# Type names the installed 7th Heaven 4.6.1 / AppWrapper build writes. AppWrapper's assembly
# version is part of the name; re-read it from the installed AppWrapper.dll if the build changes.
MSCORLIB = "mscorlib, Version=4.0.0.0, Culture=neutral, PublicKeyToken=b77a5c561934e089"
APPWRAPPER = "AppWrapper, Version=4.6.1.0, Culture=neutral, PublicKeyToken=null"
SYSTEM_CORE = "System.Core, Version=4.0.0.0, Culture=neutral, PublicKeyToken=b77a5c561934e089"

STRING_FULL = "System.String, " + MSCORLIB
INT32_FULL = "System.Int32, " + MSCORLIB
STRING_ARRAY_FULL = "System.String[], " + MSCORLIB
TUPLE_FULL = ("System.Tuple`2[[System.String, %s],[System.String, %s]], %s"
              % (MSCORLIB, MSCORLIB, MSCORLIB))
CONDITIONAL_FULL = "AppWrapper.Conditional, " + APPWRAPPER

LIST_NAME = "System.Collections.Generic.List`1[[%s]]"
HASH_SET_NAME = "System.Collections.Generic.HashSet`1[[%s]]"
DICTIONARY_NAME = "System.Collections.Generic.Dictionary`2[[%s],[%s]]"
SERIALIZABLE_DICTIONARY_NAME = "AppWrapper.SerializableDictionary`2[[%s],[%s]]"
KEY_VALUE_PAIR_NAME = "System.Collections.Generic.KeyValuePair`2[[%s],[%s]]"
GENERIC_COMPARER_NAME = "System.Collections.Generic.GenericEqualityComparer`1[[%s]]"

DICTIONARY_CONDITIONAL = DICTIONARY_NAME % (STRING_FULL, CONDITIONAL_FULL)
DICTIONARY_STRING_ARRAY = DICTIONARY_NAME % (STRING_FULL, "System.String[], " + MSCORLIB)
LIST_STRING = LIST_NAME % STRING_FULL
LIST_RUNTIME_MOD = LIST_NAME % ("AppWrapper.RuntimeMod, " + APPWRAPPER)
LIST_CONDITIONAL_FOLDER = LIST_NAME % ("AppWrapper.ConditionalFolder, " + APPWRAPPER)
LIST_PROGRAM_INFO = LIST_NAME % ("AppWrapper.ProgramInfo, " + APPWRAPPER)
LIST_FFNX_FLAG = LIST_NAME % ("AppWrapper.FFNxFlag, " + APPWRAPPER)
LIST_VARIABLE = LIST_NAME % ("AppWrapper.Variable, " + APPWRAPPER)
LIST_CONDITIONAL = LIST_NAME % CONDITIONAL_FULL
LIST_TUPLE = LIST_NAME % TUPLE_FULL
HASH_SET_STRING = HASH_SET_NAME % STRING_FULL
KEY_VALUE_PAIR_CONDITIONAL = KEY_VALUE_PAIR_NAME % (STRING_FULL, CONDITIONAL_FULL)
KEY_VALUE_PAIR_INT = KEY_VALUE_PAIR_NAME % (STRING_FULL, INT32_FULL)

_OPERATOR = re.compile(r"(!=|<=|>=|=|<|>)")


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
    name: str = ""  # for messages; not part of either profile format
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
    monitor_vars: list = None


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
    """7th Heaven's table of friendly runtime-variable names, shipped with 7thDroid."""
    here = os.path.dirname(os.path.abspath(__file__))
    return os.path.join(here, "..", "..", "assets", "7th-heaven", "Resources", "7thHeaven.var")


def read_base_variables(path=None):
    """`Name=spec` lines of 7thHeaven.var as a case-insensitive lookup (lower-cased names)."""
    table = {}
    with open(path or base_variables_path(), encoding="utf-8") as f:
        for line in f:
            name, separator, value = line.strip().partition("=")
            if separator and name:
                table[name.strip().lower()] = value.strip()
    return table


class _Builder:
    def __init__(self, shop, profile=None, log_file=None, resolve_aliases=False):
        self.resolve_aliases = resolve_aliases
        self.aliases = {}
        self.shop = shop
        self.settings = shop.settings
        self.library = shop.load_library()
        self.profile = profile if profile is not None else shop.load_profile()
        self.log_file = log_file
        self._modinfo = {}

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
            return _config_setting(spec, self._setting_lookup(self._current_item))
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
                                   self._setting_lookup(self._current_item))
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
        if self.resolve_aliases:
            self.aliases = self._alias_table()
        game_linux = paths.game_folder(self.settings.ff7_exe, self.shop.drive_c)
        if not game_linux:
            raise ProfileError(
                "FF7Exe in 7th Heaven's settings is not on a drive of this prefix")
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
            monitor_vars=None,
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
                # AppWrapper falls back to it for every file in the folder.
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


def build_runtime_profile(shop, profile=None, log_file=None, resolve_aliases=False):
    """Build the profile 7th Heaven would write for SHOP's current profile.

    With LOG_FILE, AppWrapper writes its detailed startup log there (the debug profile
    7th Heaven writes when its debug option is on). With RESOLVE_ALIASES, friendly variable
    names such as `Time` become their `Byte:0x...` specs, as 7th Heaven does before it writes the
    profile; the native loader needs that, and AppWrapper does it itself while loading."""
    return _Builder(shop, profile, log_file, resolve_aliases).build()


# ---- graph encoding --------------------------------------------------------------------


def _enum(name, library, value):
    return nrbf.NrbfObject(
        name, library=library, value_type=True, system=library is None,
        members=[("value__", value)],
        member_types=[nrbf.primitive_type(nrbf.INT32)])


def _string_list(values):
    return nrbf.NrbfObject(
        LIST_STRING, system=True,
        members=[("_items", nrbf.NrbfArray(values, element_type=nrbf.string_type(),
                                           kind="single")),
                 ("_size", len(values)),
                 ("_version", len(values))],
        member_types=[nrbf.string_array_type(), nrbf.primitive_type(nrbf.INT32),
                      nrbf.primitive_type(nrbf.INT32)])


def _object_list(type_name, item_name, item_library, values):
    item_type = nrbf.class_type(item_name + "[]", item_library)
    element_type = nrbf.class_type(item_name, item_library)
    return nrbf.NrbfObject(
        LIST_NAME % type_name, system=True,
        members=[("_items", nrbf.NrbfArray(values, element_type=element_type,
                                           kind="binary")),
                 ("_size", len(values)),
                 ("_version", len(values))],
        member_types=[item_type, nrbf.primitive_type(nrbf.INT32),
                      nrbf.primitive_type(nrbf.INT32)])


def _comparer():
    compare_info = nrbf.NrbfObject(
        "System.Globalization.CompareInfo", system=True,
        members=[("m_name", ""), ("m_SortVersion", None), ("culture", 127)],
        member_types=[nrbf.string_type(),
                      nrbf.system_class_type("System.Globalization.SortVersion"),
                      nrbf.primitive_type(nrbf.INT32)])
    options = _enum("System.Globalization.CompareOptions", None, 1)
    return nrbf.NrbfObject(
        "System.CultureAwareComparer", system=True,
        members=[("_compareInfo", compare_info), ("_options", options),
                 ("_ignoreCase", True)],
        member_types=[nrbf.system_class_type("System.Globalization.CompareInfo"),
                      nrbf.system_class_type("System.Globalization.CompareOptions"),
                      nrbf.primitive_type(nrbf.BOOLEAN)])


def _generic_comparer():
    return nrbf.NrbfObject(GENERIC_COMPARER_NAME % STRING_FULL, system=True,
                           members=[], member_types=[])


def _hash_size(count):
    if count <= 0:
        return 0
    prime = 3
    for candidate in (3, 7, 11, 17, 23, 29, 37, 47, 59, 71, 89, 107, 131, 163, 197,
                      239, 293, 353, 431, 521, 631, 761, 919, 1103, 1327):
        prime = candidate
        if candidate >= count:
            break
    return prime


def _dictionary(name, library, key_full, value_full, entries, comparer):
    """A Dictionary's serialization shape: Version, Comparer, HashSize, KeyValuePairs.

    ENTRIES are `(key, graph_value, value_member_type)` triples.
    """
    members = [("Version", len(entries)), ("Comparer", comparer),
               ("HashSize", _hash_size(len(entries)))]
    member_types = [nrbf.primitive_type(nrbf.INT32),
                    nrbf.system_class_type("System.CultureAwareComparer"
                                           if comparer.name == "System.CultureAwareComparer"
                                           else GENERIC_COMPARER_NAME % STRING_FULL),
                    nrbf.primitive_type(nrbf.INT32)]
    if entries:
        pairs = []
        for key, value, value_type in entries:
            pairs.append(nrbf.NrbfObject(
                KEY_VALUE_PAIR_NAME % (STRING_FULL, value_full),
                system=True, value_type=True,
                members=[("key", key), ("value", value)],
                member_types=[nrbf.string_type(), value_type]))
        member = "System.Collections.Generic.KeyValuePair`2[[%s],[%s]][]" % (
            STRING_FULL, value_full)
        members.append(("KeyValuePairs", nrbf.NrbfArray(
            pairs, element_type=nrbf.system_class_type(
                "System.Collections.Generic.KeyValuePair`2[[%s],[%s]]" % (
                    STRING_FULL, value_full)), kind="binary")))
        member_types.append(nrbf.system_class_type(member))
    return nrbf.NrbfObject(name, library=library, system=library is None,
                           members=members, member_types=member_types)


def _conditional_type(conditional):
    if isinstance(conditional, And):
        return "AppWrapper.CAnd"
    if isinstance(conditional, Or):
        return "AppWrapper.COr"
    if isinstance(conditional, Not):
        return "AppWrapper.CNot"
    if isinstance(conditional, RuntimeVar):
        return "AppWrapper.CRuntimeVar"
    raise ProfileError("unknown conditional %r" % (conditional,))


def _conditional_graph(conditional):
    name = _conditional_type(conditional)
    if isinstance(conditional, (And, Or)):
        children = [_conditional_graph(child) for child in conditional.children]
        return nrbf.NrbfObject(
            name, library=APPWRAPPER,
            members=[("_children", _object_list(
                CONDITIONAL_FULL, "AppWrapper.Conditional", APPWRAPPER, children))],
            member_types=[nrbf.system_class_type(LIST_CONDITIONAL)])
    if isinstance(conditional, Not):
        child = _conditional_graph(conditional.child)
        return nrbf.NrbfObject(
            name, library=APPWRAPPER,
            members=[("_child", child)],
            member_types=[nrbf.class_type("AppWrapper.Conditional", APPWRAPPER)])
    return nrbf.NrbfObject(
        name, library=APPWRAPPER,
        members=[("_var", conditional.var), ("_values", conditional.values)],
        member_types=[nrbf.string_type(), nrbf.string_type()])


def _conditional_folder(folder):
    entries = [(key, _conditional_graph(value),
                nrbf.class_type(_conditional_type(value), APPWRAPPER))
               for key, value in folder.conditions.items()]
    conditions = _dictionary(
        DICTIONARY_CONDITIONAL, None, STRING_FULL, CONDITIONAL_FULL,
        entries, _comparer())
    return nrbf.NrbfObject(
        "AppWrapper.ConditionalFolder", library=APPWRAPPER,
        members=[("<Folder>k__BackingField", folder.folder),
                 ("_conditions", conditions)],
        member_types=[nrbf.string_type(), nrbf.system_class_type(DICTIONARY_CONDITIONAL)])


def _ffnx_flag(flag):
    entries = [(key, value, nrbf.primitive_type(nrbf.INT32))
               for key, value in sorted(flag.attributes.items())]
    attributes = _dictionary(
        SERIALIZABLE_DICTIONARY_NAME % (STRING_FULL, INT32_FULL), APPWRAPPER,
        STRING_FULL, INT32_FULL, entries, _generic_comparer())
    return nrbf.NrbfObject(
        "AppWrapper.FFNxFlag", library=APPWRAPPER,
        members=[("Key", flag.key), ("Value", flag.value),
                 ("Values", _string_list(flag.values)), ("Attributes", attributes)],
        member_types=[nrbf.string_type(), nrbf.string_type(),
                      nrbf.system_class_type(LIST_STRING),
                      nrbf.class_type(SERIALIZABLE_DICTIONARY_NAME % (STRING_FULL, INT32_FULL),
                                      APPWRAPPER)])


def _program_info(program):
    return nrbf.NrbfObject(
        "AppWrapper.ProgramInfo", library=APPWRAPPER,
        members=[("<PathToProgram>k__BackingField", program.path_to_program),
                 ("<ProgramArgs>k__BackingField", program.program_args),
                 ("<CloseAllInstances>k__BackingField", program.close_all_instances),
                 ("<WaitForWindowToShow>k__BackingField", program.wait_for_window_to_show),
                 ("<WindowTitle>k__BackingField", program.window_title),
                 ("<WaitTimeOutInSeconds>k__BackingField", program.wait_timeout_in_seconds)],
        member_types=[nrbf.string_type(), nrbf.string_type(),
                      nrbf.primitive_type(nrbf.BOOLEAN),
                      nrbf.primitive_type(nrbf.BOOLEAN),
                      nrbf.string_type(), nrbf.primitive_type(nrbf.INT32)])


def _variable(variable):
    return nrbf.NrbfObject(
        "AppWrapper.Variable", library=APPWRAPPER,
        members=[("Name", variable.name), ("Value", variable.value)],
        member_types=[nrbf.string_type(), nrbf.string_type()])


def _empty_hash_set():
    return nrbf.NrbfObject(
        HASH_SET_STRING, library=SYSTEM_CORE, system=False,
        members=[("Version", 0), ("Comparer", _comparer()), ("Capacity", 0)],
        member_types=[nrbf.primitive_type(nrbf.INT32),
                      nrbf.system_class_type("System.CultureAwareComparer"),
                      nrbf.primitive_type(nrbf.INT32)])


def _path_override_names():
    return nrbf.NrbfObject(
        DICTIONARY_STRING_ARRAY, system=True,
        members=[("Version", 0), ("Comparer", _comparer()), ("HashSize", 0)],
        member_types=[nrbf.primitive_type(nrbf.INT32),
                      nrbf.system_class_type("System.CultureAwareComparer"),
                      nrbf.primitive_type(nrbf.INT32)])


def encode_profile(profile):
    """Turn a RuntimeProfile into the NRBF graph AppWrapper reads."""
    mods = []
    for mod in profile.mods:
        mods.append(nrbf.NrbfObject(
            "AppWrapper.RuntimeMod", library=APPWRAPPER,
            members=[
                ("<BaseFolder>k__BackingField", mod.base_folder),
                ("<ExtraFolders>k__BackingField", _string_list(mod.extra_folders)),
                ("<Conditionals>k__BackingField", _object_list(
                    "AppWrapper.ConditionalFolder, " + APPWRAPPER,
                    "AppWrapper.ConditionalFolder", APPWRAPPER,
                    [_conditional_folder(folder) for folder in mod.conditionals])),
                ("<LoadLibraries>k__BackingField", _string_list(mod.load_libraries)),
                ("<LoadAssemblies>k__BackingField", _string_list(mod.load_assemblies)),
                ("<LoadPlugins>k__BackingField", _string_list(mod.load_plugins)),
                ("<LoadPrograms>k__BackingField", _object_list(
                    "AppWrapper.ProgramInfo, " + APPWRAPPER, "AppWrapper.ProgramInfo",
                    APPWRAPPER, [_program_info(program) for program in mod.load_programs])),
                ("<FFNxConfig>k__BackingField", _object_list(
                    "AppWrapper.FFNxFlag, " + APPWRAPPER, "AppWrapper.FFNxFlag",
                    APPWRAPPER, [_ffnx_flag(flag) for flag in mod.ffnx_config])),
                ("<Variables>k__BackingField", _object_list(
                    "AppWrapper.Variable, " + APPWRAPPER, "AppWrapper.Variable",
                    APPWRAPPER, [_variable(variable) for variable in mod.variables])),
                ("_activated", _empty_hash_set()),
                ("_pathOverrideNames", _path_override_names()),
            ],
            member_types=[
                nrbf.string_type(),
                nrbf.system_class_type(LIST_STRING),
                nrbf.system_class_type(LIST_CONDITIONAL_FOLDER),
                nrbf.system_class_type(LIST_STRING),
                nrbf.system_class_type(LIST_STRING),
                nrbf.system_class_type(LIST_STRING),
                nrbf.system_class_type(LIST_PROGRAM_INFO),
                nrbf.system_class_type(LIST_FFNX_FLAG),
                nrbf.system_class_type(LIST_VARIABLE),
                nrbf.class_type(HASH_SET_STRING, SYSTEM_CORE),
                nrbf.system_class_type(DICTIONARY_STRING_ARRAY),
            ]))

    return nrbf.NrbfObject(
        "AppWrapper.RuntimeProfile", library=APPWRAPPER,
        members=[
            ("<LogFile>k__BackingField", profile.log_file),
            ("<Options>k__BackingField", _enum("AppWrapper.RuntimeOptions", APPWRAPPER,
                                               profile.options)),
            ("<ModPath>k__BackingField", profile.mod_path),
            ("<FF7Path>k__BackingField", profile.ff7_path),
            ("<gameFiles>k__BackingField", nrbf.NrbfArray(
                profile.game_files, element_type=nrbf.string_type(), kind="single")),
            ("<MonitorPaths>k__BackingField", _string_list(profile.monitor_paths)),
            ("<Mods>k__BackingField", _object_list(
                "AppWrapper.RuntimeMod, " + APPWRAPPER, "AppWrapper.RuntimeMod",
                APPWRAPPER, mods)),
            ("<MonitorVars>k__BackingField", None),
        ],
        member_types=[
            nrbf.string_type(),
            nrbf.class_type("AppWrapper.RuntimeOptions", APPWRAPPER),
            nrbf.string_type(),
            nrbf.string_type(),
            nrbf.string_array_type(),
            nrbf.system_class_type(LIST_STRING),
            nrbf.system_class_type(LIST_RUNTIME_MOD),
            nrbf.system_class_type(LIST_TUPLE),
        ])


# `_object_list` takes the item's fully qualified type name; the LIST_* constants above are
# the List<T> names used in member type info.


# ---- graph decoding --------------------------------------------------------------------


def _list_values(obj):
    if obj is None:
        return []
    items = obj.get("_items")
    size = obj.get("_size", 0)
    if items is None:
        return []
    return list(items.values[:size])


def _enum_value(obj):
    return obj.get("value__", 0)


def _decode_dictionary(obj):
    if obj is None:
        return {}
    pairs = obj.get("KeyValuePairs")
    if pairs is None:
        return {}
    result = {}
    for pair in pairs.values:
        result[pair.get("key")] = pair.get("value")
    return result


def _decode_conditional(obj):
    name = obj.name
    if name.endswith(".CAnd"):
        return And([_decode_conditional(child)
                    for child in _list_values(obj.get("_children"))])
    if name.endswith(".COr"):
        return Or([_decode_conditional(child)
                   for child in _list_values(obj.get("_children"))])
    if name.endswith(".CNot"):
        return Not(_decode_conditional(obj.get("_child")))
    if name.endswith(".CRuntimeVar"):
        return RuntimeVar(var=obj.get("_var", ""), values=obj.get("_values", ""))
    raise ProfileError("unknown conditional type %s" % name)


def _decode_conditional_folder(obj):
    conditions = {key: _decode_conditional(value)
                  for key, value in _decode_dictionary(obj.get("_conditions")).items()}
    return ConditionalFolder(folder=obj.get("<Folder>k__BackingField", ""),
                             conditions=conditions)


def _decode_program(obj):
    return ProgramInfo(
        path_to_program=obj.get("<PathToProgram>k__BackingField", ""),
        program_args=obj.get("<ProgramArgs>k__BackingField", ""),
        close_all_instances=obj.get("<CloseAllInstances>k__BackingField", False),
        wait_for_window_to_show=obj.get("<WaitForWindowToShow>k__BackingField", False),
        window_title=obj.get("<WindowTitle>k__BackingField", ""),
        wait_timeout_in_seconds=obj.get("<WaitTimeOutInSeconds>k__BackingField", 0),
    )


def _decode_flag(obj):
    attributes = _decode_dictionary(obj.get("Attributes"))
    return FFNxFlag(
        key=obj.get("Key", ""),
        value=obj.get("Value", ""),
        values=_list_values(obj.get("Values")),
        attributes={key: int(value) for key, value in attributes.items()},
    )


def _decode_variable(obj):
    return Variable(name=obj.get("Name", ""), value=obj.get("Value", ""))


def _decode_runtime_mod(obj):
    return RuntimeMod(
        base_folder=obj.get("<BaseFolder>k__BackingField", ""),
        extra_folders=_list_values(obj.get("<ExtraFolders>k__BackingField")),
        conditionals=[_decode_conditional_folder(folder)
                      for folder in _list_values(obj.get("<Conditionals>k__BackingField"))],
        load_libraries=_list_values(obj.get("<LoadLibraries>k__BackingField")),
        load_assemblies=_list_values(obj.get("<LoadAssemblies>k__BackingField")),
        load_plugins=_list_values(obj.get("<LoadPlugins>k__BackingField")),
        load_programs=[_decode_program(program)
                       for program in _list_values(obj.get("<LoadPrograms>k__BackingField"))],
        ffnx_config=[_decode_flag(flag)
                     for flag in _list_values(obj.get("<FFNxConfig>k__BackingField"))],
        variables=[_decode_variable(variable)
                   for variable in _list_values(obj.get("<Variables>k__BackingField"))],
    )


def decode_profile(obj):
    """Turn an NRBF graph back into a RuntimeProfile."""
    if not isinstance(obj, nrbf.NrbfObject) or not obj.name.endswith(".RuntimeProfile"):
        raise ProfileError("not a RuntimeProfile stream")
    return RuntimeProfile(
        log_file=obj.get("<LogFile>k__BackingField"),
        options=_enum_value(obj.get("<Options>k__BackingField")),
        mod_path=obj.get("<ModPath>k__BackingField", ""),
        ff7_path=obj.get("<FF7Path>k__BackingField", ""),
        game_files=list(obj.get("<gameFiles>k__BackingField").values)
        if obj.get("<gameFiles>k__BackingField") is not None else [],
        monitor_paths=_list_values(obj.get("<MonitorPaths>k__BackingField")),
        mods=[_decode_runtime_mod(mod) for mod in _list_values(obj.get("<Mods>k__BackingField"))],
        monitor_vars=None,
    )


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
    lines.append("  monitor_vars: %r" % (profile.monitor_vars,))
    return "\n".join(lines) + "\n"


# ---- CLI -------------------------------------------------------------------------------


def _load_file(path):
    with open(path, "rb") as f:
        return decode_profile(nrbf.loads(f.read()))


def _build(compatdata, profile_name=None):
    shop = workshop.Workshop(compatdata).load()
    profile = shop.load_profile(profile_name) if profile_name else None
    return build_runtime_profile(shop, profile)


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python -m manager.runtime",
                                     description="Build, dump and compare AppWrapper runtime profiles")
    sub = parser.add_subparsers(dest="command", required=True)
    dump = sub.add_parser("dump", help="print a canonical profile")
    dump.add_argument("file")
    compare = sub.add_parser("compare", help="compare two profiles")
    compare.add_argument("left")
    compare.add_argument("right")
    build = sub.add_parser("build", help="build a profile from a 7th Heaven prefix")
    build.add_argument("compatdata")
    build.add_argument("output")
    build.add_argument("--profile")
    args = parser.parse_args(argv)

    if args.command == "dump":
        sys.stdout.write(canonical_text(_load_file(args.file)))
        return 0
    if args.command == "compare":
        import difflib
        left = canonical_text(_load_file(args.left)).splitlines(keepends=True)
        right = canonical_text(_load_file(args.right)).splitlines(keepends=True)
        if left == right:
            print("identical")
            return 0
        sys.stdout.writelines(difflib.unified_diff(left, right, args.left, args.right))
        return 1
    profile = _build(args.compatdata, args.profile)
    with open(args.output, "wb") as f:
        f.write(nrbf.dumps(encode_profile(profile)))
    print("%s: %d mods, %d game files" % (args.output, len(profile.mods),
                                        len(profile.game_files)))
    return 0


if __name__ == "__main__":
    sys.exit(main())

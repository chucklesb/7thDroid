"""The native loader's profile: the text file `dinput.dll` reads when the game starts.

7thDroid writes `.7thdroid-profile` into the game folder before it starts FF7, and the loader
reads and deletes it. The file is UTF-8 with LF line ends. The first line is
`7thdroid-profile 1`; every other line is one record: a keyword, then fields separated by single
tabs. In a field, `\\t`, `\\n`, `\\r` and `\\\\` stand for tab, line feed, carriage return and
backslash; any other backslash sequence is an error. A keyword or version the reader does not know
is an error as well, so a profile from a newer 7thDroid is never half understood.

    log <path> <0|1>                   optional: debug log file, detailed flag
    game <windows path>                the game folder (FF7Path)
    library <windows path>             the mod library (log line only)
    game-file <relative path>          repeated: a file in the game folder
    monitor <windows path>             repeated: a game sub-folder searched first
    mod <folder or .iro path>          repeated, in load order; the records below belong to it
      extra-folder <folder>            repeated
      conditional-folder <folder>      repeated; its `condition` records follow
        condition <apply-to|*> <expr>  repeated; `*` is the folder's old-style condition
      load-library <path>              repeated, already filtered to active folders

A condition expression is `and(e,...)`, `or(e,...)`, `not(e)` or `var(spec;values)`. Inside
`var(...)` a backslash makes the next character literal, which is how `( ) , ; \\` appear in a
spec or in values. `and()` is true and `or()` is false.

The loader does not use FFNx flags, side programs, variables or `LoadPlugin`, so they are not
written. A mod that declares `LoadAssembly` cannot be written at all.
"""

import argparse
import os
import sys

from . import loader
from .runtime import (And, ConditionalFolder, Not, Or, ProfileError, RuntimeMod,
                      RuntimeProfile, RuntimeVar)

VERSION = 1
HEADER = "7thdroid-profile %d" % VERSION
PROFILE_NAME = ".7thdroid-profile"

_ESCAPES = {"\\": "\\\\", "\t": "\\t", "\n": "\\n", "\r": "\\r"}
_UNESCAPES = {"\\": "\\", "t": "\t", "n": "\n", "r": "\r"}
_EXPRESSION_SPECIAL = "\\(),;"


# ---- fields ----------------------------------------------------------------------------


def escape_field(value):
    return "".join(_ESCAPES.get(char, char) for char in value)


def unescape_field(value):
    if "\\" not in value:
        return value
    out = []
    index = 0
    while index < len(value):
        char = value[index]
        if char != "\\":
            out.append(char)
            index += 1
            continue
        if index + 1 >= len(value) or value[index + 1] not in _UNESCAPES:
            raise ProfileError("a profile field has a bad backslash sequence")
        out.append(_UNESCAPES[value[index + 1]])
        index += 2
    return "".join(out)


# ---- condition expressions -------------------------------------------------------------


def _quote(value):
    return "".join("\\" + char if char in _EXPRESSION_SPECIAL else char for char in value)


def expression_text(condition):
    if isinstance(condition, And):
        return "and(" + ",".join(expression_text(child) for child in condition.children) + ")"
    if isinstance(condition, Or):
        return "or(" + ",".join(expression_text(child) for child in condition.children) + ")"
    if isinstance(condition, Not):
        return "not(" + expression_text(condition.child) + ")"
    if isinstance(condition, RuntimeVar):
        return "var(%s;%s)" % (_quote(condition.var), _quote(condition.values))
    raise ProfileError("unknown condition %r" % (condition,))


class _Expression:
    def __init__(self, text):
        self.text = text
        self.at = 0

    def fail(self, why):
        raise ProfileError("bad condition %r at %d: %s" % (self.text, self.at, why))

    def peek(self):
        return self.text[self.at] if self.at < len(self.text) else ""

    def expect(self, char):
        if self.peek() != char:
            self.fail("expected %r" % char)
        self.at += 1

    def parse(self):
        node = self.node()
        if self.at != len(self.text):
            self.fail("trailing text")
        return node

    def node(self):
        for name in ("and", "or", "not", "var"):
            if self.text.startswith(name + "(", self.at):
                self.at += len(name) + 1
                if name == "var":
                    return self.variable()
                children = self.children()
                if name == "not":
                    if len(children) != 1:
                        self.fail("not() takes one condition")
                    return Not(children[0])
                return And(children) if name == "and" else Or(children)
        self.fail("expected and, or, not or var")

    def children(self):
        children = []
        if self.peek() == ")":
            self.at += 1
            return children
        while True:
            children.append(self.node())
            if self.peek() == ",":
                self.at += 1
                continue
            self.expect(")")
            return children

    def string(self, stops):
        out = []
        while self.at < len(self.text):
            char = self.text[self.at]
            if char == "\\":
                if self.at + 1 >= len(self.text):
                    self.fail("a backslash ends the text")
                out.append(self.text[self.at + 1])
                self.at += 2
            elif char in stops:
                break
            elif char in "(),;":
                self.fail("unescaped %r" % char)
            else:
                out.append(char)
                self.at += 1
        return "".join(out)

    def variable(self):
        spec = self.string(";")
        self.expect(";")
        values = self.string(")")
        self.expect(")")
        return RuntimeVar(var=spec, values=values)


def parse_expression(text):
    return _Expression(text).parse()


# ---- support check ---------------------------------------------------------------------


def unsupported_mods(profile):
    """Messages for the mods in PROFILE that the native loader cannot run."""
    return [loader.assemblies_message(mod.name or mod.base_folder, mod.load_assemblies)
            for mod in profile.mods if mod.load_assemblies]


def check_supported(profile):
    messages = unsupported_mods(profile)
    if messages:
        raise ProfileError("\n".join(messages))


# ---- writer ----------------------------------------------------------------------------


def _record(*fields):
    return "\t".join(escape_field(field) for field in fields)


def _relative(game_path, full):
    prefix = game_path.rstrip("\\") + "\\"
    if full.lower().startswith(prefix.lower()):
        return full[len(prefix):]
    return None


def dumps(profile):
    """The profile text for a RuntimeProfile. Raises ProfileError for `LoadAssembly` mods."""
    check_supported(profile)
    lines = [HEADER]
    if profile.log_file:
        lines.append(_record("log", profile.log_file, "1" if profile.options & 1 else "0"))
    lines.append(_record("game", profile.ff7_path))
    lines.append(_record("library", profile.mod_path))
    for full in profile.game_files:
        relative = _relative(profile.ff7_path, full)
        if relative:
            lines.append(_record("game-file", relative))
    for path in profile.monitor_paths:
        lines.append(_record("monitor", path))
    for mod in profile.mods:
        lines.append(_record("mod", mod.base_folder))
        for folder in mod.extra_folders:
            lines.append(_record("extra-folder", folder))
        for conditional in mod.conditionals:
            lines.append(_record("conditional-folder", conditional.folder))
            for apply_to, condition in conditional.conditions.items():
                lines.append(_record("condition", apply_to or "*", expression_text(condition)))
        for path in mod.load_libraries:
            lines.append(_record("load-library", path))
    return "\n".join(lines) + "\n"


def write(profile, directory):
    """Write the profile into DIRECTORY and return its path."""
    path = os.path.join(directory, PROFILE_NAME)
    data = dumps(profile).encode("utf-8")
    temporary = path + ".tmp"
    with open(temporary, "wb") as f:
        f.write(data)
    os.replace(temporary, path)
    return path


def delete(directory):
    try:
        os.unlink(os.path.join(directory, PROFILE_NAME))
    except FileNotFoundError:
        pass


# ---- reader ----------------------------------------------------------------------------


def loads(text):
    """Parse profile text back into a RuntimeProfile (for tests and `dump`)."""
    if "\r" in text:
        raise ProfileError("a profile uses LF line ends")
    if not text.endswith("\n"):
        raise ProfileError("a profile ends with a line feed")
    lines = text[:-1].split("\n")
    if lines[0] != HEADER:
        raise ProfileError("not a version %d profile: %r" % (VERSION, lines[0]))

    profile = RuntimeProfile()
    seen = set()
    relative_files = []
    mod = None
    folder = None

    def need(fields, count, keyword):
        if len(fields) != count + 1:
            raise ProfileError("%s takes %d field(s)" % (keyword, count))

    for number, line in enumerate(lines[1:], 2):
        try:
            fields = [unescape_field(part) for part in line.split("\t")]
            keyword = fields[0]
            if keyword == "log":
                need(fields, 2, keyword)
                if fields[2] not in ("0", "1"):
                    raise ProfileError("log's detailed flag is 0 or 1")
                if "log" in seen:
                    raise ProfileError("log appears twice")
                profile.log_file = fields[1]
                profile.options = int(fields[2])
            elif keyword in ("game", "library"):
                need(fields, 1, keyword)
                if keyword in seen:
                    raise ProfileError("%s appears twice" % keyword)
                if keyword == "game":
                    profile.ff7_path = fields[1]
                else:
                    profile.mod_path = fields[1]
            elif keyword == "game-file":
                need(fields, 1, keyword)
                relative_files.append(fields[1])
            elif keyword == "monitor":
                need(fields, 1, keyword)
                profile.monitor_paths.append(fields[1])
            elif keyword == "mod":
                need(fields, 1, keyword)
                mod = RuntimeMod(base_folder=fields[1])
                profile.mods.append(mod)
                folder = None
            elif keyword in ("extra-folder", "conditional-folder", "load-library"):
                need(fields, 1, keyword)
                if mod is None:
                    raise ProfileError("%s comes before any mod" % keyword)
                if keyword == "extra-folder":
                    mod.extra_folders.append(fields[1])
                elif keyword == "load-library":
                    mod.load_libraries.append(fields[1])
                else:
                    folder = ConditionalFolder(folder=fields[1])
                    mod.conditionals.append(folder)
            elif keyword == "condition":
                need(fields, 2, keyword)
                if folder is None:
                    raise ProfileError("condition comes before any conditional-folder")
                key = "" if fields[1] == "*" else fields[1]
                if key in folder.conditions:
                    raise ProfileError("%s has two conditions for %r" % (folder.folder, key))
                folder.conditions[key] = parse_expression(fields[2])
            else:
                raise ProfileError("unknown record %r" % keyword)
        except ProfileError as e:
            raise ProfileError("line %d: %s" % (number, e)) from e
        seen.add(keyword)

    if "game" not in seen or "library" not in seen:
        raise ProfileError("a profile needs game and library records")
    base = profile.ff7_path.rstrip("\\")
    profile.game_files = [base + "\\" + name for name in relative_files]
    return profile


def read(path):
    with open(path, "rb") as f:
        data = f.read()
    try:
        return loads(data.decode("utf-8"))
    except UnicodeDecodeError as e:
        raise ProfileError("a profile is UTF-8 text") from e


# ---- CLI -------------------------------------------------------------------------------


def main(argv=None):
    from . import runtime
    parser = argparse.ArgumentParser(prog="python -m manager.loader_profile",
                                     description="Print a native loader profile")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("dump", help="print the canonical form").add_argument("file")
    args = parser.parse_args(argv)
    try:
        sys.stdout.write(runtime.canonical_text(read(args.file)))
    except (OSError, ProfileError) as e:
        print(e, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

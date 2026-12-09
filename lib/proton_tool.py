#!/usr/bin/env python3
"""DroidDeck-Proton and the tool droiddeck-proton-run picks, answered by DroidDeck's own code.

    proton_tool.py check BIN                    the DroidDeck helpers 7thDroid uses are all there
    proton_tool.py find BIN STEAM_ROOT          newest ARM64 DroidDeck-Proton build: "name<TAB>dir"
    proton_tool.py x86-64 BIN STEAM_ROOT        the x86-64 DroidDeck-Proton builds, one dir per line
    proton_tool.py chosen BIN STEAM_ROOT APPID  the tool droiddeck-proton-run uses for APPID
    proton_tool.py request BIN APPID DIR        ask DroidDeck to run APPID with the build in DIR
    proton_tool.py forget BIN APPID             drop that request again

BIN is the folder holding steam-compatibility and droiddeck-proton-run (normally /usr/local/bin).
request adds the same per-game entry the DroidDeck app writes when a game's Proton is picked in it
(~/.local/share/droiddeck-compat/games.json); DroidDeck applies it to Steam's CompatToolMapping.
"""
import os
import runpy
import sys

OWN_PROTON = "DroidDeck-Proton"


# What 7thDroid calls in DroidDeck's helpers. DroidDeck 0.6.7 is the first release with all of them
# (its DroidDeck-Proton support); an older DroidDeck has to be updated.
NEEDS = {
    "steam-compatibility": ("tool_catalog", "build_key", "read_game_requests", "write_game_requests"),
    "droiddeck-proton-run": ("choose_tool", "mapping", "tools"),
}


def check(bin_dir):
    """The names 7thDroid needs that this DroidDeck's helpers lack, as "helper: name" lines."""
    missing = []
    for helper, names in NEEDS.items():
        try:
            module = runpy.run_path(os.path.join(bin_dir, helper))
        except Exception as error:
            missing.append("%s: cannot be loaded (%s)" % (helper, error))
            continue
        missing += ["%s: %s" % (helper, name) for name in names if not callable(module.get(name))]
    return missing


def compat(bin_dir):
    return runpy.run_path(os.path.join(bin_dir, "steam-compatibility"))


def own_builds(bin_dir, steam_root):
    """DroidDeck-Proton builds DroidDeck knows, split into the ones 7thDroid can run and x86-64 ones.

    DroidDeck marks a build x86_64 when it has the x86-64 Wine tree and no ARM64 one. 7thDroid only
    runs 32-bit FF7 under the ARM64 build: the x86-64 one has no 32-bit Vulkan guest thunk in FEX.
    DroidDeck before 0.8.0 never marked one, and only shipped ARM64 builds.
    """
    c = compat(bin_dir)
    arm64, x86_64 = [], []
    for tool in c["tool_catalog"](steam_root):
        if tool["valve"] or not tool["dir"].startswith(c.get("OWN_PROTON", OWN_PROTON)):
            continue
        (x86_64 if tool.get("x86_64") else arm64).append(tool)
    return c, arm64, x86_64


def find(bin_dir, steam_root):
    c, builds, _ = own_builds(bin_dir, steam_root)
    if not builds:
        return None
    best = max(builds, key=lambda t: (c["build_key"](t["dir"]), t["dir"]))
    return best["name"], best["dir"]


def x86_64(bin_dir, steam_root):
    return [tool["dir"] for tool in own_builds(bin_dir, steam_root)[2]]


def chosen(bin_dir, steam_root, appid):
    run = runpy.run_path(os.path.join(bin_dir, "droiddeck-proton-run"))
    name, _ = run["choose_tool"](str(appid), run["mapping"](steam_root), run["tools"](steam_root))
    return name or ""


def request(bin_dir, appid, directory):
    return change_request(bin_dir, appid, {"valve": False, "dir": directory})


def change_request(bin_dir, appid, value):
    """Sets (or with None removes) APPID's entry, keeping every other game's."""
    c = compat(bin_dir)
    for _ in range(3):
        games, original = c["read_game_requests"]()
        games = dict(games)
        if value is None:
            if str(appid) not in games:
                return True
            del games[str(appid)]
        else:
            games[str(appid)] = value
        if c["write_game_requests"](games, original):
            return True
    return False


def main(argv):
    if len(argv) == 2 and argv[0] == "check":
        missing = check(argv[1])
        for line in missing:
            print(line)
        return 1 if missing else 0
    if len(argv) == 3 and argv[0] == "find":
        found = find(argv[1], argv[2])
        if not found:
            return 1
        print("\t".join(found))
        return 0
    if len(argv) == 3 and argv[0] == "x86-64":
        for directory in x86_64(argv[1], argv[2]):
            print(directory)
        return 0
    if len(argv) == 4 and argv[0] == "chosen":
        print(chosen(argv[1], argv[2], argv[3]))
        return 0
    if len(argv) == 4 and argv[0] == "request":
        return 0 if request(argv[1], argv[2], argv[3]) else 1
    if len(argv) == 3 and argv[0] == "forget":
        return 0 if change_request(argv[1], argv[2], None) else 1
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

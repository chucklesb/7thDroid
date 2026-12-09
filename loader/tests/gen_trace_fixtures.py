#!/usr/bin/env python3
"""Turn the reference traces of the old loader into inputs for the core's differential test.

    python3 gen_trace_fixtures.py TRACES_DIR OUTDIR

For each trace folder (it holds `profile-canonical.txt` and `redirections.tsv`) this writes
OUTDIR/<name>/profile.txt in the new profile format, OUTDIR/<name>/tree/ with one placeholder
file for every file the old loader redirected to, and OUTDIR/<name>/expected.tsv with one row per
game-file open: path, R or P, key, and the mod file (absolute) it must resolve to.

Archive mods become folder mods in the synthetic tree (the key and the winner do not depend on
the container), and conditional folders become plain folders (conditions are tested on their own).
"""

import ast
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, os.path.join(REPO, "lib"))

from manager import loader_profile  # noqa: E402
from manager.runtime import RuntimeMod, RuntimeProfile  # noqa: E402


def parse_canonical(text):
    """The few fields of the canonical dump that the test needs."""
    profile = RuntimeProfile()
    lines = text.splitlines()
    section = None
    mod = None
    for line in lines:
        if line.startswith("  ") and not line.startswith("    "):
            section = line.strip().rstrip(":").split(":")[0]
            if section in ("mod_path", "ff7_path"):
                setattr(profile, section, ast.literal_eval(line.split(":", 1)[1].strip()))
            continue
        stripped = line.strip()
        if section == "game_files" and stripped.startswith("'"):
            profile.game_files.append(ast.literal_eval(stripped))
        elif section == "monitor_paths" and stripped.startswith("'"):
            profile.monitor_paths.append(ast.literal_eval(stripped))
        elif section == "mods":
            if stripped == "RuntimeMod:":
                mod = RuntimeMod()
                profile.mods.append(mod)
            elif stripped.startswith("base_folder:"):
                mod.base_folder = ast.literal_eval(stripped.split(":", 1)[1].strip())
            elif stripped.startswith("extra_folders:"):
                mod.extra_folders = list(ast.literal_eval(stripped.split(":", 1)[1].strip()))
            elif stripped.startswith("folder:") and len(line) - len(line.lstrip()) == 8:
                mod.extra_folders.append(ast.literal_eval(stripped.split(":", 1)[1].strip()))
    return profile


def main():
    traces, out = sys.argv[1], sys.argv[2]
    for name in sorted(os.listdir(traces)):
        folder = os.path.join(traces, name)
        canon = os.path.join(folder, "profile-canonical.txt")
        tsv = os.path.join(folder, "redirections.tsv")
        if not (os.path.isfile(canon) and os.path.isfile(tsv)):
            continue
        with open(canon, encoding="utf-8") as f:
            profile = parse_canonical(f.read())
        # archives become folders
        for mod in profile.mods:
            if mod.base_folder.lower().endswith(".iro"):
                mod.base_folder += "-dir"
        rows = []
        with open(tsv, encoding="utf-8") as f:
            for line in f:
                parts = line.rstrip("\n").split("\t")
                if len(parts) < 3:
                    continue
                rows.append(parts + [""] * (5 - len(parts)))
        target = os.path.join(out, name)
        tree = os.path.join(target, "tree")
        os.makedirs(tree, exist_ok=True)

        expected = []
        for _, path, kind, mod_file, key in rows:
            if kind != "R":
                expected.append((path, "P", "", ""))
                continue
            absolute = None
            for mod in profile.mods:
                base = mod.base_folder
                if base.lower().endswith("-dir"):
                    old = base[:-4]
                else:
                    old = base
                if mod_file.lower().startswith(old.lower() + "\\"):
                    absolute = base + mod_file[len(old):]
                    break
                for folder_name in mod.extra_folders:
                    if mod_file.lower().startswith(folder_name.lower() + "\\"):
                        absolute = base + "\\" + mod_file
                        break
                if absolute:
                    break
            if absolute is None:
                raise SystemExit(f"{name}: no mod for {mod_file}")
            expected.append((path, "R", key, absolute))
            # C:\a\b -> tree/a/b
            target_file = os.path.join(tree, *absolute[3:].split("\\"))
            os.makedirs(os.path.dirname(target_file), exist_ok=True)
            with open(target_file, "wb") as f:
                f.write(b"x")
        # every mod folder exists, even when no redirected file came from it
        for mod in profile.mods:
            os.makedirs(os.path.join(tree, *mod.base_folder[3:].split("\\")), exist_ok=True)

        with open(os.path.join(target, "profile.txt"), "w", encoding="utf-8", newline="\n") as f:
            f.write(loader_profile.dumps(profile))
        with open(os.path.join(target, "expected.tsv"), "w", encoding="utf-8", newline="\n") as f:
            for row in expected:
                f.write("\t".join(row) + "\n")
        print(f"{name}: {len(expected)} opens, {sum(1 for r in expected if r[1] == 'R')} redirected")


if __name__ == "__main__":
    main()

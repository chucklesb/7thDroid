#!/usr/bin/env python3
"""Add a binary diff to assets/patches and record it in the patch table.

    python3 tools/make_patch.py ORIGINAL TARGET ID NOTE

ORIGINAL is the file as the disc has it and TARGET is the file it should become; both are the
developer's own copies and neither is stored. The diff is written to
`assets/patches/ID-<file name>.bd` and the SHA-1 of both files go into `manifest.json`, which
`lib/manager/game_install.py` reads. Running it again for the same original replaces its entry.
"""

import hashlib
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "lib"))

from manager import binpatch  # noqa: E402

OUT = os.path.join(HERE, "..", "assets", "patches")


def main(argv):
    if len(argv) != 5:
        print(__doc__, file=sys.stderr)
        return 2
    original, target, patch_id, note = argv[1:]
    name = os.path.basename(target)
    with open(original, "rb") as f:
        old = f.read()
    with open(target, "rb") as f:
        new = f.read()
    diff = binpatch.make(old, new)
    if binpatch.apply(old, diff) != new:
        print("the diff does not reproduce the target", file=sys.stderr)
        return 1
    os.makedirs(OUT, exist_ok=True)
    patch_name = "%s-%s.bd" % (patch_id, name)
    with open(os.path.join(OUT, patch_name), "wb") as f:
        f.write(diff)
    manifest_path = os.path.join(OUT, "manifest.json")
    entries = []
    if os.path.exists(manifest_path):
        with open(manifest_path, encoding="utf-8") as f:
            entries = json.load(f)["patches"]
    from_sha = hashlib.sha1(old).hexdigest()
    entries = [e for e in entries if not (e["file"] == name and e["from"] == from_sha)]
    entries.append({"file": name, "from": from_sha, "to": hashlib.sha1(new).hexdigest(),
                    "patch": patch_name, "note": note})
    entries.sort(key=lambda e: (e["file"], e["note"]))
    with open(manifest_path, "w", encoding="utf-8") as f:
        json.dump({"patches": entries}, f, indent=2)
        f.write("\n")
    print("%s: %d bytes" % (patch_name, len(diff)))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))

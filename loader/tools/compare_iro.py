#!/usr/bin/env python3
"""Check the core's `.iro` reader against lib/manager/iro.py.

    python3 compare_iro.py IRO_DUMP ARCHIVE_OR_FOLDER...

Every archive must list the same names, sizes and SHA-256 of contents in both readers. A folder
is searched for `*.iro`. An archive that the Python reader refuses must be refused by the C++
reader too. Prints one line per archive and exits 1 on any difference.
"""

import hashlib
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(HERE)), "lib"))

from manager import iro  # noqa: E402


def archives(paths):
    for p in paths:
        if os.path.isdir(p):
            for root, _, files in os.walk(p):
                for f in sorted(files):
                    if f.lower().endswith(".iro"):
                        yield os.path.join(root, f)
        else:
            yield p


def python_listing(path):
    """Rows for every entry; an entry that does not decode is listed as DAMAGED (the native
    reader keeps the archive and fails that entry only). Archives with an entry whose flags carry
    the reserved bits are refused by the native reader (the Python reader does not check them)."""
    with iro.IroArchive(path) as arc:
        if any(arc.entry(name).flags & 0xFF0000 for name in arc.names()):
            raise iro.IroError("reserved entry flags")
        rows = []
        for name in arc.names():
            try:
                data = arc.read(name)
            except iro.IroError:
                rows.append((name, 0, "DAMAGED"))
                continue
            rows.append((name, len(data), hashlib.sha256(data).hexdigest()))
        return rows


def native_listing(tool, path):
    out = subprocess.run([tool, path], capture_output=True, text=True)
    if out.returncode != 0:
        return None
    rows = []
    for line in out.stdout.splitlines():
        name, size, digest = line.split("\t")
        rows.append((name, int(size), digest))
    return rows


def main():
    tool = sys.argv[1]
    bad = 0
    count = 0
    for path in archives(sys.argv[2:]):
        count += 1
        try:
            want = python_listing(path)
        except Exception as error:  # noqa: BLE001
            got = native_listing(tool, path)
            if got is not None:
                print(f"DIFF {path}: python refuses ({error}), native reads it")
                bad += 1
            else:
                print(f"ok   {path}: both refuse")
            continue
        got = native_listing(tool, path)
        if got is None:
            print(f"DIFF {path}: native refuses")
            bad += 1
        elif sorted(want) != sorted(got):
            print(f"DIFF {path}: {len(want)} entries vs {len(got)}")
            for a, b in zip(sorted(want), sorted(got)):
                if a != b:
                    print("   ", a, b)
                    break
            bad += 1
        else:
            print(f"ok   {path}: {len(want)} entries")
    print(f"{count} archives, {bad} different")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())

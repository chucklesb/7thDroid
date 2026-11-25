#!/usr/bin/env python3
"""Stage the 7thDroid working tree for the phone, with LF line endings.

The Windows checkout has CRLF endings (core.autocrlf), which bash on the device can't run. This
copies every file git sees (tracked, plus untracked files not ignored) into DEST, turning CRLF into
LF in text files (no NUL byte), and writes DEST/.deployed with the version, commit and time.

    python stage.py <repo> <dest>

DEST is emptied first; it must be a folder named 7thDroid-dev, so a wrong argument can't wipe
anything else.
"""

import datetime
import os
import shutil
import subprocess
import sys


def git(repo, *args):
    return subprocess.run(["git", "-C", repo, *args], check=True, capture_output=True).stdout


def main():
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    repo, dest = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2])
    if os.path.basename(dest) != "7thDroid-dev":
        sys.exit(f"refusing: {dest} is not a folder named 7thDroid-dev")
    if os.path.exists(dest):
        shutil.rmtree(dest)

    files = [f for f in git(repo, "ls-files", "-co", "--exclude-standard", "-z").decode().split("\0")
             if f and not f.startswith(".claude/")]  # Claude's own files stay on Windows
    converted = 0
    for rel in files:
        src = os.path.join(repo, rel)
        if not os.path.isfile(src):  # deleted in the working tree but still in the index
            continue
        out = os.path.join(dest, rel)
        os.makedirs(os.path.dirname(out), exist_ok=True)
        with open(src, "rb") as fh:
            data = fh.read()
        if b"\0" not in data and b"\r\n" in data:
            data = data.replace(b"\r\n", b"\n")
            converted += 1
        with open(out, "wb") as fh:
            fh.write(data)

    version = open(os.path.join(repo, "VERSION"), encoding="utf-8").read().strip()
    commit = git(repo, "rev-parse", "--short", "HEAD").decode().strip()
    dirty = subprocess.run(["git", "-C", repo, "diff", "--quiet", "HEAD"]).returncode != 0
    branch = git(repo, "rev-parse", "--abbrev-ref", "HEAD").decode().strip()
    stamp = datetime.datetime.now().astimezone().isoformat(timespec="seconds")
    with open(os.path.join(dest, ".deployed"), "w", newline="\n", encoding="utf-8") as fh:
        fh.write(f"version={version}\nbranch={branch}\ncommit={commit}{'-dirty' if dirty else ''}\nsynced={stamp}\n")
    print(f"staged {len(files)} files ({converted} converted to LF) into {dest}")


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""Which logs exist, grouped by the run they belong to. No GTK, so the window and Save logs share it.

A run is one execution of a task. Each task keeps its last three logs (NAME.log, NAME.log.1,
NAME.log.2), so those are the runs. The newest launch also owns the files the game and DroidDeck
leave behind (they are overwritten by the next start); the newest run of all owns the window's log.

    log_index.py items STATE_DIR [GAME_DIR...]   NAME=PATH lines for Save logs
"""
import os
import re
import sys
import time

# State-folder log name -> what the run was. install.log also holds the other setup tasks
# (FFNx install, uninstall, backup, restore, Steam shortcut), which have no log of their own.
TASKS = (
    ("launch.log", "Launch"),
    ("install.log", "Install or maintenance"),
    ("save-logs.log", "Save logs"),
)
KEPT = 3  # NAME.log, NAME.log.1, NAME.log.2
GAME_LOGS = ("FFNx.log", "AppLoader.log", "log.txt")
SESSION_NAME = re.compile(r"^(\d{4}-\d{2}-\d{2}-\d{2,}-.|session-\d{8}-\d{6})")
DEFAULT_DROIDDECK_LOGS = "/data/user/0/com.droiddeck.launcher/files/logs"


def droiddeck_log_dir(env=None):
    """DroidDeck's session log folder, which the guest sees at the same path (lib/logs.sh does the same)."""
    env = os.environ if env is None else env
    if env.get("DROIDDECK_LOG_DIR"):
        return env["DROIDDECK_LOG_DIR"]
    debug = env.get("BL_DEBUG_DIR", "")
    if debug and os.path.isdir(os.path.dirname(debug)):
        return os.path.dirname(debug)
    return DEFAULT_DROIDDECK_LOGS


class Entry:
    def __init__(self, label, path, size):
        self.label = label
        self.path = path
        self.size = size


class Run:
    def __init__(self, kind, when, entries):
        self.kind = kind
        self.when = when
        self.entries = entries

    def title(self):
        return "%s · %s" % (time.strftime("%b %d %H:%M", time.localtime(self.when)), self.kind)


def stat_file(path):
    """(size, mtime) of a non-empty regular file, else None."""
    try:
        if os.path.islink(path) or not os.path.isfile(path):
            return None
        st = os.stat(path)
    except OSError:
        return None
    return (st.st_size, st.st_mtime) if st.st_size > 0 else None


def is_text(path):
    try:
        with open(path, "rb") as f:
            return b"\0" not in f.read(4096)
    except OSError:
        return False


def rotated(name):
    return [name] + ["%s.%d" % (name, n) for n in range(1, KEPT)]


def session_start(folder):
    """When a DroidDeck session began: its first event, else the folder's own time."""
    try:
        with open(os.path.join(folder, "events.jsonl"), "rb") as f:
            first = f.readline()
        match = re.search(rb'"t":(\d{10,})', first)
        if match:
            return int(match.group(1)) / 1000.0
    except OSError:
        pass
    try:
        return os.stat(folder).st_mtime
    except OSError:
        return 0.0


def sessions(droiddeck_dir):
    """DroidDeck's session folders, oldest first: (start time, path)."""
    found = []
    try:
        names = os.listdir(droiddeck_dir)
    except OSError:
        return found
    for name in names:
        full = os.path.join(droiddeck_dir, name)
        if SESSION_NAME.match(name) and os.path.isdir(full) and not os.path.islink(full):
            found.append((session_start(full), full))
    return sorted(found)


def session_entries(droiddeck_dir, when):
    """The files of the newest DroidDeck session that began before WHEN (a launch's end)."""
    chosen = None
    for start, folder in sessions(droiddeck_dir):
        if start <= when:
            chosen = folder
    if chosen is None:
        return []
    out = []
    for name in sorted(os.listdir(chosen)):
        path = os.path.join(chosen, name)
        info = stat_file(path)
        if not name.startswith(".") and info and is_text(path):
            out.append(Entry("DroidDeck · " + name, path, info[0]))
    return out


def runs(state_dir, game_dirs=(), droiddeck_dir=None, window_log=None):
    """The runs, newest first. Empty and missing logs are left out."""
    found = []
    for name, kind in TASKS:
        for file in rotated(name):
            path = os.path.join(state_dir, file)
            info = stat_file(path)
            if info:
                found.append(Run(kind, info[1], [Entry(kind + " log", path, info[0])]))
    found.sort(key=lambda run: run.when, reverse=True)
    newest_launch = next((run for run in found if run.kind == "Launch"), None)
    if newest_launch is not None:
        for folder in game_dirs:
            for name in GAME_LOGS:
                path = os.path.join(folder, name)
                info = stat_file(path)
                if info and is_text(path):
                    newest_launch.entries.append(Entry("Game · " + name, path, info[0]))
        if droiddeck_dir:
            newest_launch.entries += session_entries(droiddeck_dir, newest_launch.when)
    window = window_log or os.path.join(state_dir, "ui.log")
    info = stat_file(window)
    if found and info:
        found[0].entries.append(Entry("Window log", window, info[0]))
    return found


def bundle_items(state_dir, game_dirs=()):
    """NAME=PATH for Save logs: every kept task log, the window's log and the game's own logs."""
    items = []
    for name, _ in TASKS:
        for file in rotated(name):
            if stat_file(os.path.join(state_dir, file)):
                items.append(("7thdroid/" + file, os.path.join(state_dir, file)))
    if stat_file(os.path.join(state_dir, "ui.log")):
        items.append(("7thdroid/ui.log", os.path.join(state_dir, "ui.log")))
    for folder in game_dirs:
        for name in GAME_LOGS:
            path = os.path.join(folder, name)
            if stat_file(path):
                items.append(("game/" + name, path))
    return items


def main(argv):
    if len(argv) >= 3 and argv[1] == "items":
        for name, path in bundle_items(argv[2], argv[3:]):
            print("%s=%s" % (name, path))
        return 0
    sys.stderr.write(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))

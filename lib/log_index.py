#!/usr/bin/env python3
"""Which logs exist, grouped by the run they belong to. No GTK, so the window and Save logs share it.

A run is one execution of a task. Each task keeps its last three logs (NAME.log, NAME.log.1,
NAME.log.2), so those are the runs. The newest launch also owns the files the game and DroidDeck
leave behind (they are overwritten by the next start); the newest run of all owns the window's log.

    log_index.py items STATE_DIR [GAME_DIR...]   NAME=PATH lines for Save logs
"""
import os
import json
import re
import sys
import time

# State-folder log name -> what the run was. Every task keeps its own log and its own last three runs
# (7thdroid.sh picks the file; lib/task_header.py names the same tasks in a log's header).
TASKS = (
    ("launch.log", "Launch"),
    ("install.log", "Install or update"),
    ("install-ffnx.log", "FFNx install"),
    ("uninstall.log", "Uninstall"),
    ("backup.log", "Backup"),
    ("restore.log", "Restore"),
    ("steam-shortcut.log", "Steam shortcut"),
    ("save-logs.log", "Save logs"),
)
KEPT = 3  # NAME.log, NAME.log.1, NAME.log.2
GAME_LOGS = ("FFNx.log", "AppLoader.log", "log.txt")
ARCHIVE_DIR = "game-logs"  # lib/log_archive.py keeps a launch's game and DroidDeck logs here
INFO_FILE = "launch-info.json"  # a launch's details (lib/launch_info.py), rotated with launch.log; for tools, so
# the viewer does not list it (the same facts are in readable form at the top of the launch log), Save logs does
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
    def __init__(self, kind, when, entries, number=0):
        self.kind = kind
        self.when = when
        self.entries = entries
        self.number = number  # 0 for the newest log of its kind, 1 and 2 for the older ones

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


def archives(state_dir):
    """The kept game and DroidDeck logs, newest first: (key, folder, meta)."""
    root = os.path.join(state_dir, ARCHIVE_DIR)
    out = []
    try:
        names = [n for n in os.listdir(root) if n.isdigit()]
    except OSError:
        return out
    for name in sorted(names, key=int, reverse=True):
        folder = os.path.join(root, name)
        try:
            with open(os.path.join(folder, "meta.json"), encoding="utf-8") as f:
                meta = json.load(f)
        except (OSError, ValueError):
            continue
        out.append((int(name), folder, meta))
    return out


def archived_entries(state_dir, number):
    """The files kept for the launch whose log is NUMBER runs old: found through its launch-info.json."""
    name = INFO_FILE if number == 0 else "%s.%d" % (INFO_FILE, number)
    try:
        with open(os.path.join(state_dir, name), encoding="utf-8") as f:
            epoch = int(json.load(f).get("epoch"))
    except (OSError, ValueError, TypeError):
        return []
    for _key, folder, meta in archives(state_dir):
        if meta.get("launch_epoch") != epoch:
            continue
        out = []
        for group, label in (("game", "Game"), ("droiddeck", "DroidDeck")):
            try:
                names = sorted(os.listdir(os.path.join(folder, group)))
            except OSError:
                continue
            for file in names:
                path = os.path.join(folder, group, file)
                info = stat_file(path)
                if info:
                    out.append(Entry("%s · %s" % (label, file), path, info[0]))
        return out
    return []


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
        for number, file in enumerate(rotated(name)):
            path = os.path.join(state_dir, file)
            info = stat_file(path)
            if info:
                entries = [Entry(kind + " log", path, info[0])]
                found.append(Run(kind, info[1], entries, number))
    found.sort(key=lambda run: run.when, reverse=True)
    launches = [run for run in found if run.kind == "Launch"]
    for run in launches:
        run.entries += archived_entries(state_dir, run.number)
    if launches:
        newest = launches[0]
        live = []
        for folder in game_dirs:
            for name in GAME_LOGS:
                path = os.path.join(folder, name)
                info = stat_file(path)
                if info and is_text(path):
                    live.append(Entry("Game · " + name, path, info[0]))
        if droiddeck_dir:
            live += session_entries(droiddeck_dir, newest.when)
        # What the game and DroidDeck have now is fresher than the copy kept of it.
        names = {entry.label for entry in live}
        newest.entries = [e for e in newest.entries if e.label not in names] + live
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
    for file in rotated(INFO_FILE):
        if stat_file(os.path.join(state_dir, file)):
            items.append(("7thdroid/" + file, os.path.join(state_dir, file)))
    if stat_file(os.path.join(state_dir, "ui.log")):
        items.append(("7thdroid/ui.log", os.path.join(state_dir, "ui.log")))
    for folder in game_dirs:
        for name in GAME_LOGS:
            path = os.path.join(folder, name)
            if stat_file(path):
                items.append(("game/" + name, path))
    for key, folder, _meta in archives(state_dir):
        items.append(("7thdroid/game-logs/%d" % key, folder))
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

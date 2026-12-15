#!/usr/bin/env python3
"""Keeps the logs a launch leaves behind, which the next game start or DroidDeck would overwrite or bury.

    log_archive.py run STATE_DIR [GAME_DIR...]    prints the archive's folder when it made or updated one

FFNx.log, AppLoader.log and the loader's log.txt are single files that the game truncates at every start.
DroidDeck keeps a folder per session, but they are large (the steam/ folder alone is tens of MB) and it
is DroidDeck's to delete. So a launch's game logs and the small, useful files of the DroidDeck session
it ran in are copied to STATE_DIR/game-logs/<time>/, three launches' worth, like the launch logs.

It is safe to run at any time and as often as wanted: an archive is keyed by the newest modification time
of the game's logs, and is only rewritten when a source changed (Wine can still be writing after the game
exits). Running it before the next launch, and when the app opens, recovers the logs of a launch whose
7thDroid or DroidDeck was killed, because the game's files stay where they are until the next start.
"""
import json
import os
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import log_index  # noqa: E402

KEPT = 3
MAX_BYTES = 8 * 1024 * 1024  # a game log longer than this keeps its end, as Save logs does
APP_LOG_HEAD = 128 * 1024  # DroidDeck's app.log keeps its start (the session's setup) and its end
APP_LOG_TAIL = 128 * 1024
# DroidDeck's session files worth keeping (a few KB each, graphics-report.txt 136 KB).
SESSION_FILES = ("device.txt", "events.jsonl", "session.log", "graphics-report.txt", "crash.log",
                 "network.txt", "pad.log", "audio.log")
SESSION_LONG_FILES = ("app.log",)


def copy_tail(source, target, limit):
    """Copy SOURCE to TARGET, or only its last LIMIT bytes from a line start, after a note line."""
    size = os.path.getsize(source)
    with open(source, "rb") as f:
        if size > limit:
            f.seek(size - limit)
            data = f.read()
            cut = data.find(b"\n")
            data = data[cut + 1:] if cut >= 0 else data
            data = ("[7thDroid kept the last %d of %d bytes]\n" % (len(data), size)).encode() + data
        else:
            data = f.read()
    with open(target, "wb") as out:
        out.write(data)


def copy_head_tail(source, target, head, tail):
    """Copy SOURCE to TARGET, or only its first HEAD and last TAIL bytes (cut at line ends) with a note between."""
    size = os.path.getsize(source)
    with open(source, "rb") as f:
        if size <= head + tail:
            data = f.read()
        else:
            first = f.read(head)
            cut = first.rfind(b"\n")
            first = first[:cut + 1] if cut >= 0 else first
            f.seek(size - tail)
            last = f.read()
            cut = last.find(b"\n")
            last = last[cut + 1:] if cut >= 0 else last
            omitted = size - len(first) - len(last)
            data = first + ("[... 7thDroid left out %d bytes of %d here ...]\n" % (omitted, size)).encode() + last
    with open(target, "wb") as out:
        out.write(data)


def game_sources(game_dirs):
    """name -> (path, size, mtime) for the game's logs that exist and are text."""
    found = {}
    for folder in game_dirs:
        for name in log_index.GAME_LOGS:
            path = os.path.join(folder, name)
            info = log_index.stat_file(path)
            if info and name not in found and log_index.is_text(path):
                found[name] = (path, info[0], info[1])
    return found


def launch_epoch(state_dir, key):
    """The start time of the launch these logs belong to: the newest launch-info.json written before KEY."""
    best = None
    for name in log_index.rotated(log_index.INFO_FILE):
        try:
            with open(os.path.join(state_dir, name), encoding="utf-8") as f:
                epoch = int(json.load(f).get("epoch"))
        except (OSError, ValueError, TypeError):
            continue
        if epoch <= key and (best is None or epoch > best):
            best = epoch
    return best


def prune(root):
    folders = sorted((n for n in os.listdir(root) if n.isdigit()), key=int, reverse=True)
    for name in folders[KEPT:]:
        shutil.rmtree(os.path.join(root, name), ignore_errors=True)
    for name in os.listdir(root):
        if name.endswith(".part"):
            shutil.rmtree(os.path.join(root, name), ignore_errors=True)


def archive(state_dir, game_dirs, droiddeck_dir=None):
    """Archive the current game logs (and the matching DroidDeck session files). The folder, or None."""
    sources = game_sources(game_dirs)
    if not sources:
        return None
    key = int(max(mtime for _p, _s, mtime in sources.values()))
    root = os.path.join(state_dir, log_index.ARCHIVE_DIR)
    target = os.path.join(root, str(key))
    wanted = {name: [size, int(mtime)] for name, (_p, size, mtime) in sources.items()}
    try:
        with open(os.path.join(target, "meta.json"), encoding="utf-8") as f:
            if json.load(f).get("sources") == wanted:
                return None
    except (OSError, ValueError):
        pass
    os.makedirs(root, exist_ok=True)
    part = target + ".part"
    shutil.rmtree(part, ignore_errors=True)
    os.makedirs(os.path.join(part, "game"))
    for name, (path, _size, _mtime) in sources.items():
        copy_tail(path, os.path.join(part, "game", name), MAX_BYTES)
    session = None
    if droiddeck_dir:
        chosen = None
        for start, folder in log_index.sessions(droiddeck_dir):
            if start <= key:
                chosen = folder
        if chosen:
            session = os.path.basename(chosen)
            os.makedirs(os.path.join(part, "droiddeck"))
            for name in SESSION_FILES + SESSION_LONG_FILES:
                source = os.path.join(chosen, name)
                if not log_index.stat_file(source):
                    continue
                target_file = os.path.join(part, "droiddeck", name)
                if name in SESSION_LONG_FILES:
                    copy_head_tail(source, target_file, APP_LOG_HEAD, APP_LOG_TAIL)
                else:
                    copy_tail(source, target_file, MAX_BYTES)
    with open(os.path.join(part, "meta.json"), "w", encoding="utf-8") as f:
        json.dump({"key": key, "launch_epoch": launch_epoch(state_dir, key), "session": session,
                   "sources": wanted}, f, indent=1, sort_keys=True)
        f.write("\n")
    shutil.rmtree(target, ignore_errors=True)
    os.replace(part, target)
    prune(root)
    return target


def main(argv):
    if len(argv) >= 3 and argv[1] == "run":
        try:
            done = archive(argv[2], argv[3:], log_index.droiddeck_log_dir())
        except OSError as e:
            print("Could not keep the game logs: %s" % e, file=sys.stderr)
            return 1
        if done:
            print("Kept the game's logs in %s" % done)
        return 0
    sys.stderr.write(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))

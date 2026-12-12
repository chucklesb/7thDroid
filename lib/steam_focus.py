"""Brings FINAL FANTASY VII's window to the front in a DroidDeck Steam session.

gamescope shows the first app in Steam's base layer that has a window, and Steam only lists apps it
started: the 7thDroid entry. DroidDeck tags FF7's window with the app id the game runs under
(`SteamAppId`, FF7's own, which the Steam API and FFNx need), so the window is focusable but never
chosen and the 7thDroid window stays on top. Tagging the game's window with the 7thDroid entry's id
makes it a window of the app Steam is showing, and gamescope puts it in front of the 7thDroid window.

The tag is the window's `STEAM_GAME` property. DroidDeck's agent only tags windows that have none, so
this and the agent don't fight over a window.

Only `xwininfo` and `xprop` are used; the DroidDeck session has both.
"""

import argparse
import os
import re
import signal
import subprocess
import sys
import time

WINDOW_LINE = re.compile(r'^\s+(0x[0-9a-fA-F]+) .*?: \((.*?)\)\s+\d+x\d+')
PROPERTY_VALUE = re.compile(r'=\s*(\d+)\s*$')


class ToolError(Exception):
    """xwininfo or xprop is missing or the X server does not answer."""


def run(argv):
    try:
        done = subprocess.run(argv, capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise ToolError("%s: %s" % (argv[0], e)) from e
    return done


def parse_windows(text):
    """`xwininfo -root -children` output -> [(window id, [class names])] for the root's children."""
    found = []
    for line in text.splitlines():
        match = WINDOW_LINE.match(line)
        if match:
            classes = re.findall(r'"([^"]*)"', match.group(2))
            found.append((match.group(1), classes))
    return found


def game_windows(display, game_app):
    """The ids of the top-level windows Wine created for the Steam app GAME_APP."""
    done = run(["xwininfo", "-display", display, "-root", "-children"])
    if done.returncode != 0:
        raise ToolError("xwininfo: %s" % (done.stderr.strip() or "exit %d" % done.returncode))
    wanted = "steam_app_%s" % game_app
    return [window for window, classes in parse_windows(done.stdout) if wanted in classes]


def window_tag(display, window):
    """The window's STEAM_GAME value, or None when it has none."""
    done = run(["xprop", "-display", display, "-id", window, "STEAM_GAME"])
    match = PROPERTY_VALUE.search(done.stdout)
    return int(match.group(1)) if match else None


def retag(display, window, focus_app):
    """Give WINDOW the STEAM_GAME tag FOCUS_APP. True when the window carries it afterwards."""
    if window_tag(display, window) == int(focus_app):
        return True
    done = run(["xprop", "-display", display, "-id", window, "-f", "STEAM_GAME", "32c",
                "-set", "STEAM_GAME", str(focus_app)])
    return done.returncode == 0


def pid_alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def watch(display, game_app, focus_app, parent, interval=0.5, say=print):
    """Tag the game's windows until stopped or until process PARENT is gone."""
    tagged = set()
    stopping = []
    signal.signal(signal.SIGTERM, lambda *_: stopping.append(True))
    signal.signal(signal.SIGINT, lambda *_: stopping.append(True))
    while not stopping and pid_alive(parent):
        try:
            windows = game_windows(display, game_app)
            for window in windows:
                if window not in tagged and retag(display, window, focus_app):
                    tagged.add(window)
                    say("Steam focus: window %s of app %s tagged as app %s" % (window, game_app, focus_app))
            # A window that is gone may come back under the same id (X reuses ids); tag it again then.
            tagged &= set(windows)
        except ToolError as e:
            say("Steam focus: %s; the game window may stay behind 7thDroid." % e)
            return 0
        time.sleep(interval)
    say("Steam focus: stopped")
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(prog="steam_focus.py")
    sub = parser.add_subparsers(dest="command", required=True)
    watcher = sub.add_parser("watch")
    watcher.add_argument("--display", required=True)
    watcher.add_argument("--game-app", required=True, type=int)
    watcher.add_argument("--focus-app", required=True, type=int)
    watcher.add_argument("--parent", required=True, type=int)
    watcher.add_argument("--interval", type=float, default=0.5)
    args = parser.parse_args(argv)
    return watch(args.display, args.game_app, args.focus_app, args.parent, args.interval,
                 say=lambda text: print(text, flush=True))


if __name__ == "__main__":
    sys.exit(main())

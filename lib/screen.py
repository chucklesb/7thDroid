"""Reads the size of the screen FINAL FANTASY VII gets: it sizes the game's window and goes in the launch log.

    screen.py describe

FF7 always runs in a window, sized from the game's screen and the aspect ratio setting
(manager/prefs.py window_size). `describe` prints the window that size gets and the size itself, for the log.

Under DroidDeck the game's screen is a gamescope X server sized from the session resolution. Which display
is the game's depends on how 7thDroid was started:

- a tile, or the desktop entry that DroidDeck runs inside its own gamescope: `DISPLAY` is the game's;
- a Steam session: the game runs on `STEAM_GAME_DISPLAY_0`, a second X server next to Steam's own;
- the desktop's "run in a desktop window" action: 7thDroid is on the desktop's X server, and the game still
  gets a gamescope of its own at the session size, which 7thDroid cannot see.

So the display's size is logged next to the session's (`DD_WIDTH` x `DD_HEIGHT`, `DD_REFRESH`), and a line
says when the two differ. Only `xwininfo` is used; the DroidDeck session has it.
"""

import os
import re
import subprocess
import sys

WIDTH = re.compile(r"^\s*Width:\s*(\d+)\s*$", re.M)
HEIGHT = re.compile(r"^\s*Height:\s*(\d+)\s*$", re.M)


def run(argv):
    """The finished process, or None when the tool is missing or does not answer."""
    try:
        return subprocess.run(argv, capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        return None


def parse_root(text):
    """`xwininfo -root` output -> (width, height), or None."""
    width, height = WIDTH.search(text), HEIGHT.search(text)
    if not (width and height):
        return None
    size = int(width.group(1)), int(height.group(1))
    return size if min(size) > 0 else None


def root_size(display, runner=run):
    """The size of DISPLAY's root window, or None when it cannot be read."""
    if not display:
        return None
    done = runner(["xwininfo", "-display", display, "-root"])
    if done is None or done.returncode != 0:
        return None
    return parse_root(done.stdout)


def number(value):
    """A positive whole number from an environment value, or None."""
    return int(value) if value and value.isdigit() and int(value) > 0 else None


def session_size(env):
    """DroidDeck's session resolution and refresh rate: ((width, height) or None, rate or None)."""
    width, height = number(env.get("DD_WIDTH")), number(env.get("DD_HEIGHT"))
    return (width, height) if width and height else None, number(env.get("DD_REFRESH"))


def game_display(env):
    """The X display FF7 is expected to use, or an empty string."""
    return env.get("STEAM_GAME_DISPLAY_0") or env.get("DISPLAY") or ""


def game_screen(env=None, runner=run):
    """The game's screen as (width, height), or None: its display's size, else DroidDeck's session size."""
    env = os.environ if env is None else env
    return root_size(game_display(env), runner) or session_size(env)[0]


def window_line(size):
    """The log line for the window FFNx gets on a screen of SIZE."""
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from manager import prefs
    return "Window: %dx%d" % prefs.window_size(size, prefs.Prefs().get("aspect_ratio"))


def describe(env=None, runner=run):
    """One log line: the game's screen size, DroidDeck's session size, and a note when they differ."""
    env = os.environ if env is None else env
    display = game_display(env)
    screen = root_size(display, runner)
    session, rate = session_size(env)
    parts = []
    if screen:
        parts.append("%dx%d (X display %s)" % (screen[0], screen[1], display))
    else:
        parts.append("not detected (%s)" % ("X display %s did not answer" % display if display
                                            else "no X display"))
    if session:
        text = "DroidDeck session %dx%d" % session
        parts.append(text + (" at %d Hz" % rate if rate else ""))
    if screen and session and screen != session:
        parts.append("the game's screen differs from the session size (a per-game resolution, "
                     "or the desktop's own display)")
    return "Screen: " + "; ".join(parts)


def main(argv):
    if argv[:1] != ["describe"]:
        print(__doc__.strip().splitlines()[0], file=sys.stderr)
        print("usage: screen.py describe", file=sys.stderr)
        return 2
    print(window_line(game_screen()))
    print(describe())
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

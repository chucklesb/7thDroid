"""Tests for lib/steam_focus.py: tagging FF7's window in a DroidDeck Steam session."""

import os
import stat
import subprocess
import sys
import tempfile
import time
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIB = os.path.join(REPO, "lib")
sys.path.insert(0, LIB)

import steam_focus  # noqa: E402

# `xwininfo -root -children` on the game display of a Steam session while FF7 runs.
XWININFO = """
xwininfo: Window id: 0x1ef (the root window) (has no name)

  Root window id: 0x1ef (the root window) (has no name)
  Parent window id: 0x0 (none)
     3 children:
     0x1e00001 "Final Fantasy VII": ("steam_app_3837340" "steam_app_3837340")  1280x720+0+0  +0+0
     0x600003 "7thDroid — FINAL FANTASY VII": ("app.py" "App.py")  1280x720+0+0  +0+0
     0x600005 (has no name): ()  1x1+-1+-1  +-1+-1
"""

# A stand-in for both tools. State lives in files: the window list, one STEAM_GAME file per window,
# and a log of every `-set`.
FAKE_X = """#!/bin/sh
dir="$FAKE_X_DIR"
tool=$(basename "$0")
if [ "$tool" = xwininfo ]; then
  cat "$dir/windows"
  exit 0
fi
window= set=
while [ $# -gt 0 ]; do
  case $1 in
    -id) window=$2; shift 2 ;;
    -set) set=$3; shift 3 ;;
    *) shift ;;
  esac
done
if [ -n "$set" ]; then
  printf '%s' "$set" > "$dir/tag-$window"
  echo "$window $set" >> "$dir/sets"
else
  if [ -f "$dir/tag-$window" ]; then echo "STEAM_GAME(CARDINAL) = $(cat "$dir/tag-$window")"
  else echo "STEAM_GAME:  not found."; fi
fi
"""


class SteamFocusTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="7thdroid-focus-")
        self.addCleanup(self.temporary.cleanup)
        self.dir = self.temporary.name
        self.bin = os.path.join(self.dir, "bin")
        os.mkdir(self.bin)
        for tool in ("xwininfo", "xprop"):
            path = os.path.join(self.bin, tool)
            with open(path, "w") as f:
                f.write(FAKE_X)
            os.chmod(path, os.stat(path).st_mode | stat.S_IXUSR)
        self.set_windows(XWININFO)
        self.old_environ = dict(os.environ)
        os.environ["PATH"] = self.bin + os.pathsep + os.environ["PATH"]
        os.environ["FAKE_X_DIR"] = self.dir
        self.addCleanup(self.restore_environ)

    def restore_environ(self):
        os.environ.clear()
        os.environ.update(self.old_environ)

    def set_windows(self, text):
        with open(os.path.join(self.dir, "windows"), "w") as f:
            f.write(text)

    def sets(self):
        try:
            with open(os.path.join(self.dir, "sets")) as f:
                return f.read().splitlines()
        except FileNotFoundError:
            return []

    def test_parse_windows(self):
        self.assertEqual(steam_focus.parse_windows(XWININFO), [
            ("0x1e00001", ["steam_app_3837340", "steam_app_3837340"]),
            ("0x600003", ["app.py", "App.py"]),
            ("0x600005", []),
        ])

    def test_game_windows_picks_the_apps_class_only(self):
        self.assertEqual(steam_focus.game_windows(":1", 3837340), ["0x1e00001"])
        self.assertEqual(steam_focus.game_windows(":1", 39140), [])

    def test_retag_sets_the_focus_app_once(self):
        self.assertTrue(steam_focus.retag(":1", "0x1e00001", 2816626776))
        self.assertEqual(self.sets(), ["0x1e00001 2816626776"])
        self.assertTrue(steam_focus.retag(":1", "0x1e00001", 2816626776))
        self.assertEqual(len(self.sets()), 1)

    def test_retag_replaces_the_agents_tag(self):
        with open(os.path.join(self.dir, "tag-0x1e00001"), "w") as f:
            f.write("3837340")
        steam_focus.retag(":1", "0x1e00001", 2816626776)
        self.assertEqual(self.sets(), ["0x1e00001 2816626776"])

    def run_watcher(self, parent):
        command = [sys.executable, "-I", os.path.join(LIB, "steam_focus.py"), "watch", "--display", ":1",
                   "--game-app", "3837340", "--focus-app", "2816626776", "--parent", str(parent),
                   "--interval", "0.05"]
        return subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)

    def test_watcher_tags_the_game_window_and_stops_on_sigterm(self):
        watcher = self.run_watcher(os.getpid())
        deadline = time.time() + 5
        while not self.sets() and time.time() < deadline:
            time.sleep(0.05)
        self.assertEqual(self.sets(), ["0x1e00001 2816626776"])
        # A second window of the game, and the first one re-created under a new id.
        self.set_windows(XWININFO.replace("0x1e00001", "0x1e00009"))
        deadline = time.time() + 5
        while len(self.sets()) < 2 and time.time() < deadline:
            time.sleep(0.05)
        self.assertEqual(self.sets(), ["0x1e00001 2816626776", "0x1e00009 2816626776"])
        watcher.terminate()
        output, _ = watcher.communicate(timeout=5)
        self.assertEqual(watcher.returncode, 0)
        self.assertIn("tagged as app 2816626776", output)
        self.assertIn("Steam focus: stopped", output)

    def test_watcher_ends_when_the_parent_is_gone(self):
        parent = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
        watcher = self.run_watcher(parent.pid)
        time.sleep(0.3)
        parent.kill()
        parent.wait()
        output, _ = watcher.communicate(timeout=5)
        self.assertEqual(watcher.returncode, 0)
        self.assertIn("Steam focus: stopped", output)

    def test_missing_tools_do_not_fail(self):
        os.environ["PATH"] = os.path.join(self.dir, "nothing")
        watcher = self.run_watcher(os.getpid())
        output, _ = watcher.communicate(timeout=5)
        self.assertEqual(watcher.returncode, 0)
        self.assertIn("xwininfo", output)


if __name__ == "__main__":
    unittest.main()

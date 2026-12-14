"""Tests for lib/screen.py: the screen size written to the launch log."""

import os
import subprocess
import sys
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, "lib"))

import screen  # noqa: E402

# `xwininfo -root` on a gamescope X server.
XWININFO = """
xwininfo: Window id: 0x1ef (the root window) (has no name)

  Absolute upper-left X:  0
  Absolute upper-left Y:  0
  Relative upper-left X:  0
  Relative upper-left Y:  0
  Width: {w}
  Height: {h}
  Depth: 24
"""


def answering(sizes):
    """A runner that answers `xwininfo -display D -root` from a {display: (w, h)} table."""
    calls = []

    def runner(argv):
        calls.append(argv)
        size = sizes.get(argv[2])
        if size is None:
            return subprocess.CompletedProcess(argv, 1, "", "unable to open display")
        return subprocess.CompletedProcess(argv, 0, XWININFO.format(w=size[0], h=size[1]), "")
    runner.calls = calls
    return runner


class ParseTest(unittest.TestCase):
    def test_the_root_size_is_read(self):
        self.assertEqual(screen.parse_root(XWININFO.format(w=1280, h=720)), (1280, 720))

    def test_a_portrait_screen_keeps_its_orientation(self):
        self.assertEqual(screen.parse_root(XWININFO.format(w=1080, h=1920)), (1080, 1920))

    def test_text_without_a_size_or_with_a_zero_size_is_nothing(self):
        self.assertIsNone(screen.parse_root(""))
        self.assertIsNone(screen.parse_root("xwininfo: error: unable to open display"))
        self.assertIsNone(screen.parse_root(XWININFO.format(w=0, h=0)))

    def test_a_display_that_does_not_answer_has_no_size(self):
        self.assertIsNone(screen.root_size(":9", answering({})))
        self.assertIsNone(screen.root_size("", answering({":0": (1, 1)})))
        self.assertIsNone(screen.root_size(":0", lambda argv: None))  # xwininfo is missing


class DisplayTest(unittest.TestCase):
    def test_the_steam_game_display_comes_before_the_apps_own(self):
        self.assertEqual(screen.game_display({"STEAM_GAME_DISPLAY_0": ":1", "DISPLAY": ":0"}), ":1")
        self.assertEqual(screen.game_display({"DISPLAY": ":0"}), ":0")
        self.assertEqual(screen.game_display({}), "")

    def test_the_session_size_needs_both_numbers(self):
        self.assertEqual(screen.session_size({"DD_WIDTH": "1280", "DD_HEIGHT": "720", "DD_REFRESH": "60"}),
                         ((1280, 720), 60))
        self.assertEqual(screen.session_size({"DD_WIDTH": "1280"}), (None, None))
        self.assertEqual(screen.session_size({"DD_WIDTH": "x", "DD_HEIGHT": "0"}), (None, None))


class DescribeTest(unittest.TestCase):
    def test_a_tile_reports_the_screen_and_the_session(self):
        env = {"DISPLAY": ":0", "DD_WIDTH": "1280", "DD_HEIGHT": "720", "DD_REFRESH": "60"}
        self.assertEqual(screen.describe(env, answering({":0": (1280, 720)})),
                         "Screen: 1280x720 (X display :0); DroidDeck session 1280x720 at 60 Hz")

    def test_steam_reads_the_game_display_not_the_ui_display(self):
        env = {"DISPLAY": ":0", "STEAM_GAME_DISPLAY_0": ":1", "DD_WIDTH": "1280", "DD_HEIGHT": "720"}
        runner = answering({":0": (1280, 720), ":1": (960, 540)})
        line = screen.describe(env, runner)
        self.assertIn("960x540 (X display :1)", line)
        self.assertIn("differs from the session size", line)
        self.assertEqual([call[2] for call in runner.calls], [":1"])

    def test_a_portrait_session_is_reported_as_it_is(self):
        env = {"DISPLAY": ":0", "DD_WIDTH": "1080", "DD_HEIGHT": "1920"}
        line = screen.describe(env, answering({":0": (1080, 1920)}))
        self.assertTrue(line.startswith("Screen: 1080x1920 (X display :0); DroidDeck session 1080x1920"))
        self.assertNotIn("differs", line)

    def test_a_display_that_does_not_answer_still_reports_the_session(self):
        env = {"DISPLAY": ":0", "DD_WIDTH": "1920", "DD_HEIGHT": "1080"}
        self.assertEqual(screen.describe(env, answering({})),
                         "Screen: not detected (X display :0 did not answer); DroidDeck session 1920x1080")

    def test_nothing_to_read_is_not_an_error(self):
        self.assertEqual(screen.describe({}, answering({})), "Screen: not detected (no X display)")

    def test_outside_droiddeck_there_is_only_the_display_size(self):
        self.assertEqual(screen.describe({"DISPLAY": ":0"}, answering({":0": (1920, 1080)})),
                         "Screen: 1920x1080 (X display :0)")


if __name__ == "__main__":
    unittest.main()


class GameScreenTest(unittest.TestCase):
    def test_the_display_wins_over_the_session_size(self):
        env = {"DISPLAY": ":0", "DD_WIDTH": "1080", "DD_HEIGHT": "1920"}
        self.assertEqual(screen.game_screen(env, answering({":0": (1280, 720)})), (1280, 720))

    def test_the_session_size_is_the_fallback(self):
        env = {"DISPLAY": ":0", "DD_WIDTH": "1080", "DD_HEIGHT": "1920"}
        self.assertEqual(screen.game_screen(env, answering({})), (1080, 1920))
        self.assertIsNone(screen.game_screen({}, answering({})))

    def test_the_window_line_gives_the_window_size(self):
        self.assertEqual(screen.window_line((1280, 720)), "Window: 960x720")
        self.assertEqual(screen.window_line((1080, 1920)), "Window: 1080x810")
        self.assertEqual(screen.window_line(None), "Window: 1280x720")

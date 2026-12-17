"""The page history behind the app's Back (lib/ui_history.py)."""

import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "lib"))

from ui_history import History  # noqa: E402


def nothing():
    pass


class HistoryTest(unittest.TestCase):
    def setUp(self):
        self.history = History()
        self.gone = set()

    def visit(self, *keys):
        for key in keys:
            self.history.visit(key, nothing, lambda key=key: key not in self.gone)

    def keys(self):
        return [entry.key for entry in self.history.entries]

    def test_pages_are_pushed_in_order(self):
        self.visit("play", "installed", "mod/a")
        self.assertEqual(self.keys(), ["play", "installed", "mod/a"])
        self.assertEqual(self.history.depth, 3)
        self.assertEqual(self.history.top().key, "mod/a")

    def test_showing_the_top_again_replaces_it(self):
        self.visit("play", "installed")

        def again():
            pass

        self.history.visit("installed", again)
        self.assertEqual(self.keys(), ["play", "installed"])
        self.assertIs(self.history.top().reopen, again)

    def test_a_key_further_down_is_unwound_to(self):
        self.visit("play", "installed", "mod/a", "catalog-mod/a", "installed")
        self.assertEqual(self.keys(), ["play", "installed"])

    def test_depth_of_a_key_before_and_after_it_is_visited(self):
        self.visit("play", "catalogs")
        self.assertEqual(self.history.depth_of("downloads"), 3)
        self.assertEqual(self.history.depth_of("play"), 1)

    def test_back_from_an_entry_leaves_it(self):
        self.visit("play", "installed", "mod/a")
        self.assertEqual(self.history.back(on_entry=True).key, "installed")
        self.assertEqual(self.keys(), ["play", "installed"])

    def test_back_from_a_page_that_is_not_an_entry_returns_to_the_top(self):
        self.visit("play", "installed", "mod/a")
        self.assertEqual(self.history.back(on_entry=False).key, "mod/a")
        self.assertEqual(self.keys(), ["play", "installed", "mod/a"])

    def test_dead_entries_are_skipped_and_removed(self):
        self.visit("play", "installed", "mod/a", "readme/a")
        self.gone.add("mod/a")
        self.assertEqual(self.history.back(on_entry=True).key, "installed")
        self.assertEqual(self.keys(), ["play", "installed"])

    def test_a_dead_top_is_skipped_under_a_page_that_is_not_an_entry(self):
        self.visit("play", "profile/x")
        self.gone.add("profile/x")
        self.assertEqual(self.history.back(on_entry=False).key, "play")

    def test_nothing_is_left(self):
        self.assertIsNone(self.history.back(on_entry=True))
        self.assertIsNone(self.history.back(on_entry=False))
        self.visit("play")
        self.assertIsNone(self.history.back(on_entry=True))
        self.visit("play", "installed")
        self.gone.update(["play", "installed"])
        self.assertIsNone(self.history.back(on_entry=False))
        self.assertEqual(self.history.depth, 0)

    def test_drop(self):
        self.visit("play", "installed", "import/a", "import/a/b")
        self.history.drop(lambda key: key.startswith("import/"))
        self.assertEqual(self.keys(), ["play", "installed"])

    def test_reset(self):
        self.visit("play", "installed")
        self.history.reset()
        self.assertIsNone(self.history.top())


if __name__ == "__main__":
    unittest.main()

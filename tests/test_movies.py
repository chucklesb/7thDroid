"""Tests for the movie list, language copies and importing movies from a folder."""

import os
import sys
import tempfile
import unittest
from unittest import mock

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIB = os.path.join(REPO, "lib")
sys.path.insert(0, LIB)

from manager import movies  # noqa: E402


def write(path, data=b"movie"):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(data)
    return path


class MoviesTest(unittest.TestCase):
    def test_the_list_matches_7th_heaven(self):
        self.assertEqual(len(movies.MOVIES), 105)
        self.assertEqual(len(set(movies.MOVIES)), 105)
        self.assertIn("eidoslogo.avi", movies.MOVIES)
        self.assertIn("ending2.avi", movies.MOVIES)
        self.assertNotIn("ff7disc1", movies.MOVIES)

    def test_status_and_language_copies(self):
        with tempfile.TemporaryDirectory() as d:
            game = os.path.join(d, "game")
            write(os.path.join(game, "data", "movies", "bike.avi"))
            write(os.path.join(game, "data", "lang-en", "movies", "ending2.avi"), b"ending")
            write(os.path.join(game, "data", "lang-fr", "movies", "jenova_e.avi"), b"jenova")
            state = movies.status(game)
            self.assertEqual(state["required"], 105)
            self.assertEqual(state["present"], 1)
            self.assertEqual(state["missing"], [name for name in sorted(movies.MOVIES)
                                                if name != "bike.avi"])
            found = movies.language_movies(game)
            self.assertEqual(sorted(found), ["ending2.avi", "jenova_e.avi"])
            self.assertEqual(movies.copy_language_movies(game),
                             ["ending2.avi", "jenova_e.avi"])
            self.assertTrue(os.path.isfile(os.path.join(game, "data", "movies", "ending2.avi")))
            self.assertTrue(os.path.isfile(os.path.join(game, "data", "movies", "jenova_e.avi")))
            self.assertEqual(movies.copy_language_movies(game), [])

    def test_a_failed_language_copy_leaves_no_partial_movie(self):
        with tempfile.TemporaryDirectory() as tmp:
            game = os.path.join(tmp, "game")
            write(os.path.join(game, "data", "lang-en", "movies", "ending2.avi"))

            def full_disk(source, target):
                write(target, b"mov")
                raise OSError("No space left on device")

            with mock.patch.object(movies.shutil, "copy2", full_disk):
                with self.assertRaises(OSError):
                    movies.copy_language_movies(game)
            self.assertEqual(os.listdir(os.path.join(game, "data", "movies")), [])

    def test_imports_from_direct_movies_and_ff7_movies_folders(self):
        with tempfile.TemporaryDirectory() as d:
            game = os.path.join(d, "game")
            os.makedirs(os.path.join(game, "data", "movies"))
            source = os.path.join(d, "disc")
            write(os.path.join(source, "BIKE.AVI"), b"new bike")
            write(os.path.join(source, "ff7", "MOVIES", "ending1.avi"), b"ending")
            write(os.path.join(source, "movies", "unrelated.avi"))
            copied, missing = movies.import_movies(source, game)
            self.assertEqual(copied, ["bike.avi", "ending1.avi"])
            self.assertNotIn("bike.avi", missing)
            self.assertNotIn("ending1.avi", missing)
            with open(os.path.join(game, "data", "movies", "bike.avi"), "rb") as f:
                self.assertEqual(f.read(), b"new bike")

    def test_existing_movies_are_never_overwritten(self):
        with tempfile.TemporaryDirectory() as d:
            game = os.path.join(d, "game")
            write(os.path.join(game, "data", "movies", "bike.avi"), b"keep")
            source = os.path.join(d, "disc")
            write(os.path.join(source, "bike.avi"), b"replace")
            copied, missing = movies.import_movies(source, game)
            self.assertEqual(copied, [])
            self.assertNotIn("bike.avi", missing)
            with open(os.path.join(game, "data", "movies", "bike.avi"), "rb") as f:
                self.assertEqual(f.read(), b"keep")

    def test_missing_source_folder_is_refused(self):
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(movies.MovieError):
                movies.import_movies(os.path.join(d, "nope"), os.path.join(d, "game"))


if __name__ == "__main__":
    unittest.main()

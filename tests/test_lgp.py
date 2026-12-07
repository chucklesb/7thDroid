"""Tests for the LGP archive reader/writer."""

import os
import sys
import tempfile
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIB = os.path.join(REPO, "lib")
sys.path.insert(0, LIB)

from manager import lgp  # noqa: E402


class LGPTest(unittest.TestCase):
    def test_round_trip_entries_and_paths(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "test.lgp")
            lgp.write(path, [
                ("dir1\\same.tex", b"one"),
                ("dir2\\same.tex", b"two"),
                ("other.tex", b"three"),
            ])
            entries = {entry.name: entry.data for entry in lgp.read(path)}
            self.assertEqual(entries["dir1\\same.tex"], b"one")
            self.assertEqual(entries["dir2\\same.tex"], b"two")
            self.assertEqual(entries["other.tex"], b"three")

    def test_extract_and_pack(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "test.lgp")
            folder = os.path.join(d, "files")
            out = os.path.join(d, "again.lgp")
            lgp.write(path, [("a.tex", b"a"), ("b.tex", b"b")])
            self.assertEqual(lgp.extract(path, folder), 2)
            self.assertEqual(open(os.path.join(folder, "a.tex"), "rb").read(), b"a")
            packed = lgp.entries_from_folder(folder)
            lgp.write(out, packed)
            self.assertEqual({entry.name: entry.data for entry in lgp.read(out)},
                             {"a.tex": b"a", "b.tex": b"b"})

    def test_bad_archive_is_refused(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "bad.lgp")
            with open(path, "wb") as f:
                f.write(b"not an lgp")
            with self.assertRaises(lgp.LGPError):
                lgp.read(path)


if __name__ == "__main__":
    unittest.main()

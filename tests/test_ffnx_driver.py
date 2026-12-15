"""Tests for `ffnx.py driver`: none, old, stale and current."""
import contextlib
import io
import os
import sys
import tempfile
import unittest
from unittest import mock

LIB = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "lib")
sys.path.insert(0, LIB)

import ffnx  # noqa: E402

SETTINGS = ("<Settings><FF7Exe>C:\\FF7\\FFVII.exe</FF7Exe>"
            "<FF7InstalledVersion>%s</FF7InstalledVersion></Settings>")


class DriverStateTest(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.TemporaryDirectory()
        self.drive_c = os.path.join(self.root.name, "pfx", "drive_c")
        self.game = os.path.join(self.drive_c, "FF7")
        self.bundle = os.path.join(self.root.name, "bundle")
        os.makedirs(self.game)
        patcher = mock.patch.dict(os.environ, {"SEVENTHDROID_FFNX_DIR": self.bundle})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(self.root.cleanup)

    def settings(self, version):
        path = os.path.join(self.root.name, "settings.xml")
        with open(path, "w", encoding="utf-8") as f:
            f.write(SETTINGS % version)
        return path

    def write(self, folder, name, data):
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, name), "wb") as f:
            f.write(data)

    def state(self, version="Steam"):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            status = ffnx.main(["ffnx.py", "driver", self.settings(version), self.drive_c])
        self.assertEqual(status, 0)
        folder, state, prefix = out.getvalue().rstrip("\n").split("\t")
        self.assertEqual(folder, self.game)
        return state, prefix

    def test_no_driver_is_none(self):
        self.assertEqual(self.state(), ("none", "FFNx-Steam"))

    def test_a_driver_without_the_steam_api_is_old(self):
        self.write(self.game, "AF3DN.P", b"driver")
        self.assertEqual(self.state()[0], "old")

    def test_the_bundled_driver_is_current(self):
        self.write(os.path.join(self.bundle, "FFNx-Steam"), "AF3DN.P", b"driver")
        self.write(self.game, "AF3DN.P", b"driver")
        self.write(self.game, "FFNx_steam_api.dll", b"api")
        self.assertEqual(self.state()[0], "current")

    def test_another_build_of_the_driver_is_stale(self):
        self.write(os.path.join(self.bundle, "FFNx-Steam"), "AF3DN.P", b"patched driver")
        self.write(self.game, "AF3DN.P", b"upstream driver")
        self.write(self.game, "FFNx_steam_api.dll", b"api")
        self.assertEqual(self.state()[0], "stale")

    def test_a_driver_of_the_same_size_but_other_bytes_is_stale(self):
        self.write(os.path.join(self.bundle, "FFNx-Steam"), "AF3DN.P", b"driver A")
        self.write(self.game, "AF3DN.P", b"driver B")
        self.write(self.game, "FFNx_steam_api.dll", b"api")
        self.assertEqual(self.state()[0], "stale")

    def test_without_a_bundle_nothing_is_stale(self):
        self.write(self.game, "AF3DN.P", b"upstream driver")
        self.write(self.game, "FFNx_steam_api.dll", b"api")
        self.assertEqual(self.state()[0], "current")

    def test_the_1998_release_compares_ffnx_dll(self):
        self.write(os.path.join(self.bundle, "FFNx-FF7_1998"), "FFNx.dll", b"patched")
        self.write(self.game, "FFNx.dll", b"upstream")
        self.write(self.game, "FFNx_steam_api.dll", b"api")
        self.assertEqual(self.state("Original98"), ("stale", "FFNx-FF7_1998"))
        self.write(self.game, "FFNx.dll", b"patched")
        self.assertEqual(self.state("Original98")[0], "current")

    def test_old_wins_over_stale(self):
        self.write(os.path.join(self.bundle, "FFNx-Steam"), "AF3DN.P", b"patched driver")
        self.write(self.game, "AF3DN.P", b"upstream driver")
        self.assertEqual(self.state()[0], "old")


if __name__ == "__main__":
    unittest.main()

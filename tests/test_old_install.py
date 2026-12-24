"""Tests for lib/old_install.py: moving a 0.2.0 install from C:\\7th Heaven to C:\\7thDroid."""
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, "lib"))

import old_install  # noqa: E402

SETTINGS = (b"\xef\xbb\xbf<Settings>\r\n  <LibraryLocation>C:\\7th Heaven\\mods</LibraryLocation>\r\n"
            b"  <FF7Exe>Z:\\games\\7th Heaven\\ff7.exe</FF7Exe>\r\n</Settings>\r\n")


class OldInstallTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.prefix = tmp.name
        self.write("7th Heaven/7thWorkshop/settings.xml", SETTINGS)
        self.write("7th Heaven/7thWorkshop/library.xml", b"old library")
        self.write("7th Heaven/7thWorkshop/profiles/Mine.xml", b"mine")
        self.write("7th Heaven/mods/A/mod.xml", b"A")

    def path(self, name):
        return os.path.join(self.prefix, "pfx", "drive_c", *name.split("/"))

    def write(self, name, data):
        os.makedirs(os.path.dirname(self.path(name)), exist_ok=True)
        with open(self.path(name), "wb") as f:
            f.write(data)

    def read(self, name):
        with open(self.path(name), "rb") as f:
            return f.read()

    def assert_moved(self):
        self.assertEqual(self.read("7thDroid/7thWorkshop/library.xml"), b"old library")
        self.assertEqual(self.read("7thDroid/7thWorkshop/profiles/Mine.xml"), b"mine")
        self.assertEqual(self.read("7thDroid/mods/A/mod.xml"), b"A")

    def test_the_folder_is_renamed_and_the_library_path_follows(self):
        self.assertEqual(len(old_install.convert(self.prefix)), 1)
        self.assert_moved()
        self.assertFalse(os.path.exists(self.path("7th Heaven")))
        self.assertEqual(self.read("7thDroid/7thWorkshop/settings.xml"),
                         SETTINGS.replace(b"C:\\7th Heaven", b"C:\\7thDroid"))
        self.assertEqual(old_install.convert(self.prefix), [])

    def test_an_interrupted_rename_is_finished_by_the_next_run(self):
        with mock.patch("old_install.os.rename", side_effect=OSError), self.assertRaises(OSError):
            old_install.convert(self.prefix)
        old_install.convert(self.prefix)
        self.assert_moved()
        self.assertIn(b"C:\\7thDroid\\mods", self.read("7thDroid/7thWorkshop/settings.xml"))

    def test_mods_join_a_new_install_that_has_none(self):
        self.write("7thDroid/7thWorkshop/settings.xml", b"new settings")
        self.write("7thDroid/mods/temp/queue.json", b"queue")
        self.write("7th Heaven/mods/temp/part", b"part")
        self.assertEqual(len(old_install.convert(self.prefix)), 1)
        self.assert_moved()
        self.assertEqual(self.read("7thDroid/7thWorkshop/settings.xml"), b"new settings")
        self.assertEqual(self.read("7thDroid/mods/temp/queue.json"), b"queue")
        self.assertEqual(old_install.convert(self.prefix), [])

    def test_an_interrupted_join_is_finished_by_the_next_run(self):
        self.write("7thDroid/7thWorkshop/settings.xml", b"new settings")
        real, calls = os.rename, []

        def rename(source, target):
            calls.append(target)
            if len(calls) == 2:
                raise OSError("stopped")
            real(source, target)
        with mock.patch("old_install.os.rename", rename), self.assertRaises(OSError):
            old_install.convert(self.prefix)
        old_install.convert(self.prefix)
        self.assert_moved()

    def test_mods_in_the_new_install_are_left_alone(self):
        self.write("7thDroid/7thWorkshop/settings.xml", b"new settings")
        self.write("7thDroid/7thWorkshop/library.xml", b"new library")
        self.assertEqual(old_install.convert(self.prefix), [])
        self.assertEqual(self.read("7thDroid/7thWorkshop/library.xml"), b"new library")
        self.assertTrue(os.path.exists(self.path("7th Heaven/mods/A/mod.xml")))

    def test_it_runs_under_isolated_python(self):
        result = subprocess.run([sys.executable, "-I", os.path.join(REPO, "lib", "old_install.py"),
                                 self.prefix], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Moved the mods", result.stdout)


if __name__ == "__main__":
    unittest.main()

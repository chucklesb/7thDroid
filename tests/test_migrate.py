"""Tests for lib/migrate.py: moving an install from C:\\7th Heaven to C:\\7thDroid."""
import os
import subprocess
import sys
import tempfile
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, "lib"))

import migrate  # noqa: E402

SETTINGS = ('<?xml version="1.0" encoding="utf-8"?>\n'
            '<Settings>\n'
            '  <AppLanguage>de</AppLanguage>\n'
            '  <LibraryLocation>C:\\7th Heaven\\mods</LibraryLocation>\n'
            '  <FF7Exe>C:\\7th Heaven\\FF7\\ff7.exe</FF7Exe>\n'
            '</Settings>\n')


class MigrateTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.prefix = os.path.join(self.dir.name, "prefix")
        self.drive = os.path.join(self.prefix, "pfx", "drive_c")
        self.old = os.path.join(self.drive, "7th Heaven")
        self.new = os.path.join(self.drive, "7thDroid")
        self.settings = os.path.join(self.old, "7thWorkshop", "settings.xml")
        self.state = os.path.join(self.dir.name, "install.env")

    def tearDown(self):
        self.dir.cleanup()

    def write(self, path, data, mode="w"):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, mode, **({} if "b" in mode else {"encoding": "utf-8", "newline": ""})) as f:
            f.write(data)

    def read(self, path, mode="r"):
        with open(path, mode, **({} if "b" in mode else {"encoding": "utf-8"})) as f:
            return f.read()

    def build_old(self):
        # The BOM and CRLF .NET writes, to check they survive.
        self.write(self.settings, b"\xef\xbb\xbf" + SETTINGS.replace("\n", "\r\n").encode(), "wb")
        self.write(os.path.join(self.old, "mods", "Mod A", "mod.xml"), "<ModInfo/>")
        self.write(os.path.join(self.old, "Resources", "Controls", "Stock.cfg"), "bindings")

    def test_moves_the_folder_and_rewrites_stored_paths(self):
        self.build_old()
        self.write(self.state, 'COMPATDATA=%s\nGAME_DIR=C:\\\\7th\\ Heaven\\\\mods\n'
                   % self.prefix)
        report = migrate.migrate(self.prefix, self.state)
        self.assertTrue(report["moved"])
        self.assertTrue(report["settings"])
        self.assertTrue(report["state"])
        self.assertFalse(os.path.exists(self.old))
        self.assertTrue(os.path.isfile(os.path.join(self.new, "mods", "Mod A", "mod.xml")))
        raw = self.read(os.path.join(self.new, "7thWorkshop", "settings.xml"), "rb")
        self.assertTrue(raw.startswith(b"\xef\xbb\xbf"))
        text = raw.decode("utf-8-sig")
        self.assertIn(r"<LibraryLocation>C:\7thDroid\mods</LibraryLocation>", text)
        self.assertIn(r"<FF7Exe>C:\7thDroid\FF7\ff7.exe</FF7Exe>", text)
        self.assertIn("\r\n", text)
        self.assertIn("<AppLanguage>de</AppLanguage>", text)
        self.assertIn("GAME_DIR=C:\\\\7thDroid", self.read(self.state))

    def test_second_run_changes_nothing(self):
        self.build_old()
        migrate.migrate(self.prefix, self.state)
        report = migrate.migrate(self.prefix, self.state)
        self.assertEqual(report, {"moved": False, "merged": [], "kept": [],
                                  "settings": False, "state": False})

    def test_dry_run_reports_without_changing_anything(self):
        self.build_old()
        report = migrate.migrate(self.prefix, self.state, dry_run=True)
        self.assertTrue(report["moved"])
        self.assertTrue(report["settings"])
        self.assertTrue(os.path.isdir(self.old))
        self.assertFalse(os.path.exists(self.new))
        self.assertIn(r"C:\7th Heaven\mods", self.read(self.settings))

    def test_both_folders_merge_what_is_missing(self):
        self.build_old()
        self.write(os.path.join(self.new, "7thWorkshop", "settings.xml"), "<Settings/>")
        self.write(os.path.join(self.new, "Resources", "Controls", "New.cfg"), "new")
        report = migrate.migrate(self.prefix, self.state)
        self.assertIn("mods", report["merged"])
        self.assertIn(os.path.join("Resources", "Controls", "Stock.cfg"), report["merged"])
        self.assertEqual(report["kept"], [os.path.join("7thWorkshop", "settings.xml")])
        self.assertTrue(os.path.isfile(os.path.join(self.new, "mods", "Mod A", "mod.xml")))
        self.assertTrue(os.path.isfile(os.path.join(self.new, "Resources", "Controls", "New.cfg")))
        self.assertTrue(os.path.isfile(os.path.join(self.old, "7thWorkshop", "settings.xml")))

    def test_library_location_outside_the_folder_is_kept(self):
        self.build_old()
        self.write(self.settings, SETTINGS.replace(r"C:\7th Heaven\mods", r"Z:\mods"))
        migrate.migrate(self.prefix, self.state)
        text = self.read(os.path.join(self.new, "7thWorkshop", "settings.xml"))
        self.assertIn(r"<LibraryLocation>Z:\mods</LibraryLocation>", text)

    def test_another_prefix_state_is_left_alone(self):
        self.build_old()
        original = 'COMPATDATA=/elsewhere\nGAME_DIR=C:\\\\7th\\ Heaven\\\\mods\n'
        self.write(self.state, original)
        report = migrate.migrate(self.prefix, self.state)
        self.assertTrue(report["moved"])
        self.assertFalse(report["state"])
        self.assertEqual(self.read(self.state), original)

    def test_state_in_a_prefix_under_the_old_name_keeps_compatdata(self):
        compat = os.path.join(self.dir.name, "7th Heaven", "compat")
        game = os.path.join(compat, "pfx", "drive_c", "7th Heaven", "game")
        text = "COMPATDATA=%s\nGAME_DIR=%s\n" % (compat, game)
        changed = migrate.rewrite_state(text, compat)
        self.assertIn("COMPATDATA=%s" % compat, changed)
        self.assertIn(os.path.join(compat, "pfx", "drive_c", "7thDroid", "game"), changed)

    def test_cli_runs_under_isolated_python(self):
        self.build_old()
        result = subprocess.run([sys.executable, "-I", os.path.join(REPO, "lib", "migrate.py"),
                                 self.prefix, "--dry-run"], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Would move the install folder", result.stdout)
        self.assertTrue(os.path.isdir(self.old))


if __name__ == "__main__":
    unittest.main()

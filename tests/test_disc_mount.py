"""Tests for the virtual FF7 game-disc drive used by a 1998 launch."""

import os
import sys
import tempfile
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIB = os.path.join(REPO, "lib")
sys.path.insert(0, LIB)

import launch  # noqa: E402
import game_registry  # noqa: E402
from manager import workshop  # noqa: E402

SETTINGS = """<?xml version="1.0" encoding="utf-8"?>
<Settings xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" xmlns:xsd="http://www.w3.org/2001/XMLSchema">
  <LibraryLocation>C:\\mods</LibraryLocation>
  <FF7Exe>C:\\Games\\FINAL FANTASY VII\\ff7.exe</FF7Exe>
  <FF7InstalledVersion>{version}</FF7InstalledVersion>
  <CurrentProfile>Default</CurrentProfile>
</Settings>
"""


class DiscDriveTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.cd = os.path.join(self.dir.name, "compatdata", "123")
        self.prefix = os.path.join(self.cd, "pfx")
        self.shop_dir = os.path.join(self.prefix, "drive_c", "7th Heaven", "7thWorkshop")
        os.makedirs(os.path.join(self.prefix, "dosdevices"))
        os.makedirs(self.shop_dir)
        with open(os.path.join(self.prefix, "system.reg"), "w", encoding="utf-8") as f:
            f.write("WINE REGISTRY Version 2\n\n")
        self.write_settings("Original98")

    def tearDown(self):
        self.dir.cleanup()

    def write_settings(self, version):
        with open(os.path.join(self.shop_dir, "settings.xml"), "w", encoding="utf-8") as f:
            f.write(SETTINGS.format(version=version))

    def shop(self):
        return workshop.Workshop(self.cd).load()

    def state(self):
        return os.path.join(self.dir.name, "state", "disc1")

    def test_maps_a_labelled_cdrom_drive(self):
        letter = launch.map_play_disc(self.shop(), state_dir=self.state())
        self.assertEqual(letter, "d:")
        link = os.path.join(self.prefix, "dosdevices", "d:")
        self.assertTrue(os.path.islink(link))
        self.assertEqual(os.path.realpath(link), os.path.realpath(self.state()))
        with open(os.path.join(self.state(), ".windows-label"), encoding="ascii") as f:
            self.assertEqual(f.read().strip(), "FF7DISC1")
        with open(os.path.join(self.state(), ".windows-serial"), encoding="ascii") as f:
            self.assertEqual(f.read().strip(), "44000000")
        self.assertTrue(os.path.isdir(os.path.join(self.state(), "ff7")))
        self.assertEqual(game_registry.cd_drives(self.cd), ["d:"])
        again = launch.map_play_disc(self.shop(), state_dir=self.state())
        self.assertEqual(again, "d:")
        with open(os.path.join(self.prefix, "system.reg"), encoding="utf-8") as f:
            self.assertEqual(f.read().count('"d:"="cdrom"'), 1)

    def test_uses_the_next_letter_when_d_is_taken(self):
        other = os.path.join(self.dir.name, "other")
        os.makedirs(other)
        os.symlink(other, os.path.join(self.prefix, "dosdevices", "d:"))
        letter = launch.map_play_disc(self.shop(), state_dir=self.state())
        self.assertEqual(letter, "e:")
        self.assertEqual(game_registry.cd_drives(self.cd), ["e:"])

    def test_other_versions_do_not_get_a_disc_drive(self):
        self.write_settings("SteamReRelease")
        self.assertEqual(launch.map_play_disc(self.shop(), state_dir=self.state()), "")
        self.assertFalse(os.path.exists(os.path.join(self.prefix, "dosdevices", "d:")))


if __name__ == "__main__":
    unittest.main()

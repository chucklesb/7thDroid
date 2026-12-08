"""Tests for the ff7input.cfg preset reader/writer and Game settings integration."""

import os
import sys
import tempfile
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIB = os.path.join(REPO, "lib")
sys.path.insert(0, LIB)

from manager import controls, workshop  # noqa: E402

SETTINGS = """<?xml version="1.0" encoding="utf-8"?>
<Settings xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" xmlns:xsd="http://www.w3.org/2001/XMLSchema">
  <LibraryLocation>C:\\mods</LibraryLocation>
  <CurrentProfile>Default</CurrentProfile>
  <FF7InstalledVersion>SteamReRelease</FF7InstalledVersion>
  <GameLaunchSettings>
    <SelectedGameLanguage>en</SelectedGameLanguage>
    <InGameConfigOption>Test.cfg</InGameConfigOption>
  </GameLaunchSettings>
</Settings>
"""


def make_preset(path, keyboard=None, gamepad=None):
    """A 301-byte preset with FF7's slots filled in; other bytes are 0xAA markers."""
    data = bytearray([0xAA]) * 301
    for action in controls.ACTIONS:
        data[controls.KEYBOARD_OFFSETS[action]] = (keyboard or {}).get(action, 0)
        data[controls.GAMEPAD_OFFSETS[action]] = (gamepad or {}).get(action, 0)
    with open(path, "wb") as f:
        f.write(data)
    return data


class ControlsFileTest(unittest.TestCase):
    def test_tables_cover_every_action_and_input(self):
        self.assertEqual(set(controls.ACTIONS), set(controls.KEYBOARD_OFFSETS))
        self.assertEqual(set(controls.ACTIONS), set(controls.GAMEPAD_OFFSETS))
        values = [(kind, value) for value, kind, _name, _group in controls.INPUTS]
        self.assertEqual(len(values), len(set(values)))
        self.assertEqual(controls.label(45, "keyboard"), "X")
        self.assertEqual(controls.label(238, "gamepad"), "Button 4")
        self.assertEqual(controls.label(0, "keyboard"), "Unbound")
        self.assertEqual(controls.label(250, "gamepad"), "Unknown (250)")
        self.assertIn("Letters", controls.KEYBOARD_GROUPS)
        self.assertEqual(len(controls.keyboard_inputs("Letters")), 26)

    def test_read_and_write_keep_every_other_byte(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "Test.cfg")
            keyboard = {action: 45 + index for index, action in enumerate(controls.ACTIONS)}
            gamepad = {action: 235 + index for index, action in enumerate(controls.ACTIONS)}
            before = make_preset(path, keyboard=keyboard, gamepad=gamepad)
            bindings = controls.read(path)
            self.assertEqual(bindings["Ok"]["keyboard"], 45)
            self.assertEqual(bindings["Left"]["gamepad"], gamepad["Left"])
            controls.write(path, bindings)
            after = bytearray(open(path, "rb").read())
            self.assertEqual(before, after)
            self.assertEqual(os.path.getsize(path), 301)

    def test_write_changes_only_the_two_slots(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "Test.cfg")
            before = make_preset(path)
            bindings = controls.read(path)
            controls.assign(bindings, "Ok", "keyboard", 45)
            controls.assign(bindings, "Ok", "gamepad", 238)
            controls.write(path, bindings)
            after = open(path, "rb").read()
            changed = {index for index, (old, new) in enumerate(zip(before, after)) if old != new}
            self.assertEqual(changed, {controls.KEYBOARD_OFFSETS["Ok"],
                                       controls.GAMEPAD_OFFSETS["Ok"]})
            self.assertEqual(after[controls.KEYBOARD_OFFSETS["Ok"]], 45)
            self.assertEqual(after[controls.GAMEPAD_OFFSETS["Ok"]], 238)

    def test_assign_clears_the_other_action(self):
        bindings = {action: {"keyboard": 0, "gamepad": 0} for action in controls.ACTIONS}
        bindings["Ok"]["keyboard"] = 45
        bindings["Cancel"]["keyboard"] = 46
        self.assertEqual(controls.assign(bindings, "Cancel", "keyboard", 45), ["Ok"])
        self.assertEqual(bindings["Ok"]["keyboard"], 0)
        self.assertEqual(bindings["Cancel"]["keyboard"], 45)
        self.assertEqual(controls.assign(bindings, "Cancel", "keyboard", 0), [])
        self.assertEqual(bindings["Cancel"]["keyboard"], 0)

    def test_short_and_invalid_files_are_refused(self):
        with tempfile.TemporaryDirectory() as d:
            short = os.path.join(d, "Short.cfg")
            with open(short, "wb") as f:
                f.write(b"\x00" * 10)
            with self.assertRaises(controls.ControlError):
                controls.read(short)
            path = os.path.join(d, "Test.cfg")
            make_preset(path)
            bindings = controls.read(path)
            bindings["Ok"]["keyboard"] = 300
            with self.assertRaises(controls.ControlError):
                controls.write(path, bindings)
            self.assertEqual(controls.read(path)["Ok"]["keyboard"], 0)


class GameSettingsControlsTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.cd = os.path.join(self.dir.name, "compatdata", "123")
        self.workshop_dir = os.path.join(self.cd, "pfx", "drive_c", "7th Heaven", "7thWorkshop")
        self.controls_dir = os.path.join(self.cd, "pfx", "drive_c", "7th Heaven", "Resources",
                                         "Controls")
        os.makedirs(self.workshop_dir)
        os.makedirs(self.controls_dir)
        with open(os.path.join(self.workshop_dir, "settings.xml"), "w", encoding="utf-8") as f:
            f.write(SETTINGS)
        self.path = os.path.join(self.controls_dir, "Test.cfg")
        make_preset(self.path, keyboard={"Ok": 45})

    def tearDown(self):
        self.dir.cleanup()

    def shop(self):
        return workshop.Workshop(self.cd).load()

    def test_reads_and_saves_the_selected_preset(self):
        w = self.shop()
        bindings = w.read_control_config()
        self.assertEqual(bindings["Ok"]["keyboard"], 45)
        controls.assign(bindings, "Ok", "keyboard", 46)
        self.assertEqual(w.save_control_config(bindings), "Test.cfg")
        self.assertEqual(self.shop().read_control_config()["Ok"]["keyboard"], 46)

    def test_missing_and_traversal_names_are_refused(self):
        w = self.shop()
        with self.assertRaises(workshop.WorkshopError):
            w.control_preset_path("../Test.cfg")
        with self.assertRaises(workshop.WorkshopError):
            w.control_preset_path("Missing.cfg")


if __name__ == "__main__":
    unittest.main()

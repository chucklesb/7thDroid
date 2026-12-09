"""Tests for 7thDroid's own game preparation (lib/launch.py's game_prepare).

These cover what 7th Heaven's GameConverter and GameLauncher do before the first Play: the 2026/GOG
`ff7/workingdir` executables, `direct/*` and `mods/Textures`, the English install check, the 4 GB
patch, `ff7input.cfg`, and the Steam app id files.

    python3 -m unittest discover -s tests
"""
import os
import sys
import tempfile
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIB = os.path.join(REPO, "lib")
sys.path.insert(0, LIB)

from manager import workshop  # noqa: E402
from manager.model import Profile, ProfileItem  # noqa: E402

import game_registry  # noqa: E402
import launch  # noqa: E402

SETTINGS = """<?xml version="1.0" encoding="utf-8"?>
<Settings xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" xmlns:xsd="http://www.w3.org/2001/XMLSchema">
  <AppLanguage>en</AppLanguage>
  <LibraryLocation>C:\\7th Heaven\\mods</LibraryLocation>
  <FF7Exe>{exe}</FF7Exe>
  <FF7InstalledVersion>{version}</FF7InstalledVersion>
  <GameLaunchSettings>
    <SelectedGameLanguage>{language}</SelectedGameLanguage>
  </GameLaunchSettings>
</Settings>
"""

LARGE_ADDRESS_AWARE = 0x0020


def windows_path(*parts):
    return "C:\\" + "\\".join(parts)


def pe(characteristics=0x0102):
    """The smallest PE header `patch_4gb` reads: MZ, e_lfanew, PE signature and the COFF header."""
    data = bytearray(0x100)
    data[0:2] = b"MZ"
    data[0x3C:0x40] = (0x80).to_bytes(4, "little")
    data[0x80:0x84] = b"PE\0\0"
    at = 0x80 + 4 + 18
    data[at:at + 2] = characteristics.to_bytes(2, "little")
    return bytes(data)


def characteristics(path):
    with open(path, "rb") as f:
        data = f.read()
    offset = int.from_bytes(data[0x3C:0x40], "little")
    at = offset + 4 + 18
    return int.from_bytes(data[at:at + 2], "little")


class Prefix:
    """A scratch prefix with a 7th Heaven workshop and a fake FINAL FANTASY VII install."""

    def __init__(self, root, version, launcher=False, language="en"):
        self.compatdata = os.path.join(root, "compatdata")
        self.drive_c = os.path.join(self.compatdata, "pfx", "drive_c")
        self.top = os.path.join(self.drive_c, "FINAL FANTASY VII")
        self.game = os.path.join(self.top, "ff7", "workingdir")
        os.makedirs(self.game)
        self.version = version
        exe = windows_path("FINAL FANTASY VII", "FFVII.exe") if launcher else \
            windows_path("FINAL FANTASY VII", "ff7", "workingdir", "ff7_en.exe")
        self.write_settings(exe, language)
        profiles = os.path.join(self.drive_c, "7th Heaven", "7thWorkshop", "profiles")
        os.makedirs(profiles)
        workshop.write_profile(Profile(name="Default"), os.path.join(profiles, "Default.xml"))

    def write_settings(self, exe, language="en", input_config=None):
        settings = SETTINGS.format(exe=exe, version=self.version, language=language)
        if input_config:
            settings = settings.replace(
                "<GameLaunchSettings>",
                "<GameLaunchSettings>\n    <InGameConfigOption>%s</InGameConfigOption>"
                % input_config)
        workshop_dir = os.path.join(self.drive_c, "7th Heaven", "7thWorkshop")
        os.makedirs(workshop_dir, exist_ok=True)
        with open(os.path.join(workshop_dir, "settings.xml"), "w", encoding="utf-8") as f:
            f.write(settings)

    @property
    def shop(self):
        return workshop.Workshop(self.compatdata).load()

    def touch(self, *parts, data=b""):
        path = os.path.join(*parts)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as f:
            f.write(data)
        return path

    def add_profile_mod(self):
        workshop.write_profile(Profile(name="Default", items=[
            ProfileItem("id-a", "A", "", True, []),
        ]), os.path.join(self.drive_c, "7th Heaven", "7thWorkshop", "profiles", "Default.xml"))


class DirectoryTest(unittest.TestCase):
    def test_creates_direct_folders_and_textures(self):
        with tempfile.TemporaryDirectory() as folder:
            created = launch.create_missing_directories(folder)
            self.assertIn("direct", created)
            self.assertIn("direct/world", created)
            self.assertIn("mods/Textures", created)
            for name in launch.DIRECT_PATHS:
                self.assertTrue(os.path.isdir(os.path.join(folder, *name.split("/"))), name)
            self.assertEqual(launch.create_missing_directories(folder), [])

    def test_dry_run_reports_without_creating(self):
        with tempfile.TemporaryDirectory() as folder:
            created = launch.create_missing_directories(folder, dry_run=True)
            self.assertIn("direct/battle", created)
            self.assertFalse(os.path.exists(os.path.join(folder, "direct")))


class Patch4GBTest(unittest.TestCase):
    def test_sets_the_flag_once_and_keeps_the_original(self):
        with tempfile.TemporaryDirectory() as folder:
            exe = os.path.join(folder, "ff7_en.exe")
            with open(exe, "wb") as f:
                f.write(pe())
            self.assertFalse(characteristics(exe) & LARGE_ADDRESS_AWARE)
            self.assertEqual(launch.patch_4gb(exe), "patched")
            self.assertTrue(characteristics(exe) & LARGE_ADDRESS_AWARE)
            self.assertTrue(os.path.isfile(exe + ".7thdroid-bak"))
            self.assertEqual(launch.patch_4gb(exe), "already")

    def test_dry_run_changes_nothing(self):
        with tempfile.TemporaryDirectory() as folder:
            exe = os.path.join(folder, "ff7_en.exe")
            with open(exe, "wb") as f:
                f.write(pe())
            self.assertEqual(launch.patch_4gb(exe, dry_run=True), "dry-run")
            self.assertFalse(characteristics(exe) & LARGE_ADDRESS_AWARE)
            self.assertFalse(os.path.exists(exe + ".7thdroid-bak"))

    def test_reports_a_file_that_is_not_a_pe(self):
        with tempfile.TemporaryDirectory() as folder:
            exe = os.path.join(folder, "ff7_en.exe")
            with open(exe, "wb") as f:
                f.write(b"not an executable")
            self.assertEqual(launch.patch_4gb(exe), "not-pe")


class SteamAppIdTest(unittest.TestCase):
    def test_writes_once_and_keeps_the_value(self):
        with tempfile.TemporaryDirectory() as folder:
            self.assertEqual(launch.write_steam_appid(folder), "written")
            with open(os.path.join(folder, "steam_appid.txt"), encoding="ascii") as f:
                self.assertEqual(f.read(), "39140")
            self.assertEqual(launch.write_steam_appid(folder, "999"), "kept")
            self.assertEqual(launch.write_steam_appid(folder, "999", dry_run=True), "kept")

    def test_dry_run_does_not_write(self):
        with tempfile.TemporaryDirectory() as folder:
            self.assertEqual(launch.write_steam_appid(folder, dry_run=True), "dry-run")
            self.assertFalse(os.path.exists(os.path.join(folder, "steam_appid.txt")))


class InputConfigTest(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.prefix = Prefix(self.temporary.name, "SteamReRelease")
        self.source = self.prefix.touch(
            self.prefix.drive_c, "7th Heaven", "Resources", "Controls", "stock.cfg",
            data=b"controls")
        workshop_dir = os.path.join(self.prefix.drive_c, "7th Heaven", "7thWorkshop")
        path = os.path.join(workshop_dir, "settings.xml")
        with open(path, encoding="utf-8") as f:
            text = f.read()
        text = text.replace("<GameLaunchSettings>",
                            "<GameLaunchSettings>\n    <InGameConfigOption>stock.cfg</InGameConfigOption>")
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)

    def tearDown(self):
        self.temporary.cleanup()

    def test_the_selected_preset_is_applied_at_every_launch(self):
        shop = self.prefix.shop
        self.assertEqual(launch.copy_input_config(shop, self.prefix.game), "copied")
        target = os.path.join(self.prefix.game, "ff7input.cfg")
        with open(target, "rb") as f:
            self.assertEqual(f.read(), b"controls")
        self.assertEqual(launch.copy_input_config(shop, self.prefix.game), "current")
        with open(target, "wb") as f:
            f.write(b"remapped in game")
        self.assertEqual(launch.copy_input_config(shop, self.prefix.game), "copied")
        with open(target + ".7thdroid-bak", "rb") as f:
            self.assertEqual(f.read(), b"remapped in game")
        with open(target, "rb") as f:
            self.assertEqual(f.read(), b"controls")

    def test_2013_steam_uses_the_documents_folder_not_the_user_save_folder(self):
        self.prefix.version = "Steam"
        self.prefix.write_settings(windows_path("FINAL FANTASY VII", "ff7_en.exe"),
                                   input_config="stock.cfg")
        shop = self.prefix.shop
        self.assertEqual(launch.copy_input_config(shop, self.prefix.game), "copied")
        target = os.path.join(self.prefix.drive_c, "users", "steamuser", "Documents", "Square Enix",
                              "FINAL FANTASY VII Steam", "ff7input.cfg")
        self.assertTrue(os.path.isfile(target))
        self.assertFalse(os.path.exists(os.path.join(
            os.path.dirname(target), "user_12345678", "ff7input.cfg")))

    def test_missing_selection_or_file_is_not_fatal(self):
        shop = self.prefix.shop
        os.unlink(self.source)
        self.assertEqual(launch.copy_input_config(shop, self.prefix.game), "missing")


class GamePrepareTest(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.prefix = Prefix(self.temporary.name, "SteamReRelease", launcher=True)
        self.prefix.touch(self.prefix.game, "data", "field", "flevel.lgp")
        self.prefix.touch(self.prefix.top, "ff7", "resources", "ff7_1.02", "ff7_en", data=pe())
        self.prefix.touch(self.prefix.top, "ff7", "resources", "ff7_1.02", "ff7_ja", data=pe())

    def tearDown(self):
        self.temporary.cleanup()

    def test_game_folder_for_picks_the_workingdir(self):
        self.assertEqual(launch.game_folder_for(self.prefix.shop), self.prefix.game)

    def test_2026_rerelease_workingdir_is_prepared(self):
        report = launch.game_prepare(self.prefix.shop)
        self.assertEqual(report["rerelease"], [
            "copied ff7_en.exe", "copied ff7_ja.exe", "steam_appid.txt written"])
        exe = os.path.join(self.prefix.game, "ff7_en.exe")
        self.assertTrue(os.path.isfile(exe))
        self.assertTrue(characteristics(exe) & LARGE_ADDRESS_AWARE)
        with open(os.path.join(self.prefix.game, "steam_appid.txt"), encoding="ascii") as f:
            self.assertEqual(f.read(), "3837340")
        self.assertTrue(os.path.isdir(os.path.join(self.prefix.game, "mods", "Textures")))
        self.assertTrue(os.path.isdir(os.path.join(self.prefix.game, "direct", "world")))

    def test_dry_run_does_not_copy_or_patch(self):
        report = launch.game_prepare(self.prefix.shop, dry_run=True)
        self.assertIn("copied ff7_en.exe", report["rerelease"])
        self.assertFalse(os.path.exists(os.path.join(self.prefix.game, "ff7_en.exe")))
        self.assertFalse(os.path.exists(os.path.join(self.prefix.game, "steam_appid.txt")))
        self.assertFalse(os.path.exists(os.path.join(self.prefix.game, "direct")))

    def test_language_movies_are_copied_before_a_start(self):
        self.prefix.touch(self.prefix.game, "data", "lang-en", "movies", "ending2.avi", data=b"end")
        movie = os.path.join(self.prefix.game, "data", "movies", "ending2.avi")
        report = launch.game_prepare(self.prefix.shop, dry_run=True)
        self.assertEqual(report["movies"], ["ending2.avi"])
        self.assertFalse(os.path.exists(movie))
        report = launch.game_prepare(self.prefix.shop)
        self.assertEqual((report["movies"], report["movies_error"]), (["ending2.avi"], None))
        with open(movie, "rb") as f:
            self.assertEqual(f.read(), b"end")
        self.assertEqual(launch.game_prepare(self.prefix.shop)["movies"], [])

    def test_ffnx_hext_folder_is_removed_before_a_start(self):
        hext = os.path.join(self.prefix.game, "hext")
        self.prefix.touch(hext, "ff7", "en", "FFNx.BATTLE.fullscreen.txt", data=b"6CF6CB = F4")
        report = launch.game_prepare(self.prefix.shop, dry_run=True)
        self.assertEqual(report["hext"], "would-remove")
        self.assertTrue(os.path.isdir(hext))
        report = launch.game_prepare(self.prefix.shop)
        self.assertEqual(report["hext"], "removed")
        self.assertFalse(os.path.exists(hext))
        self.assertEqual(launch.game_prepare(self.prefix.shop)["hext"], "none")

    def test_ffnx_hext_folder_is_removed_for_a_vanilla_start_too(self):
        hext = os.path.join(self.prefix.game, "hext")
        self.prefix.touch(hext, "ff7", "en", "FFNx._GLOBALS.txt", data=b"")
        self.assertEqual(launch.game_prepare(self.prefix.shop, vanilla=True)["hext"], "removed")
        self.assertFalse(os.path.exists(hext))

    def test_hext_files_in_mods_are_left_alone(self):
        mod = os.path.join(self.prefix.game, "mods", "Textures", "hext")
        self.prefix.touch(mod, "ff7", "en", "x.txt", data=b"")
        launch.game_prepare(self.prefix.shop)
        self.assertTrue(os.path.isdir(mod))

    def test_missing_workingdir_has_a_clear_error(self):
        import shutil
        shutil.rmtree(os.path.join(self.prefix.top, "ff7"))
        with self.assertRaises(launch.LaunchError) as caught:
            launch.game_prepare(self.prefix.shop)
        self.assertIn("ff7/workingdir", str(caught.exception))

    def test_non_english_install_with_mods_is_refused(self):
        os.unlink(os.path.join(self.prefix.game, "data", "field", "flevel.lgp"))
        self.prefix.add_profile_mod()
        with self.assertRaises(launch.LaunchError) as caught:
            launch.game_prepare(self.prefix.shop)
        self.assertIn("English", str(caught.exception))

    def test_non_english_install_is_left_alone_for_a_vanilla_start(self):
        os.unlink(os.path.join(self.prefix.game, "data", "field", "flevel.lgp"))
        report = launch.game_prepare(self.prefix.shop)
        self.assertEqual(report["english"], "missing")
        self.assertEqual(report["4gb"], "patched")

    def test_2013_steam_writes_its_own_appid(self):
        self.prefix.version = "Steam"
        self.prefix.write_settings(windows_path("FINAL FANTASY VII", "ff7_en.exe"))
        self.prefix.touch(self.prefix.top, "ff7_en.exe", data=pe())
        report = launch.game_prepare(self.prefix.shop)
        self.assertEqual(report["steam_appid"], "written")
        with open(os.path.join(self.prefix.top, "steam_appid.txt"), encoding="ascii") as f:
            self.assertEqual(f.read(), "39140")


class LanguageTest(unittest.TestCase):
    def test_japanese_selects_ff7_ja_from_workingdir(self):
        with tempfile.TemporaryDirectory() as root:
            prefix = Prefix(root, "SteamReRelease", launcher=True, language="ja")
            prefix.touch(prefix.game, "data", "field", "flevel.lgp")
            prefix.touch(prefix.game, "ff7_en.exe", data=pe())
            prefix.touch(prefix.game, "ff7_ja.exe", data=pe())
            self.assertEqual(launch.launch_executable(prefix.shop),
                             os.path.join(prefix.game, "ff7_ja.exe"))


class RegistryTest(unittest.TestCase):
    """The 1998 release's registry values, without running Wine."""

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.cd = os.path.join(self.temporary.name, "compatdata")
        self.drive_c = os.path.join(self.cd, "pfx", "drive_c")
        self.game = os.path.join(self.drive_c, "FINAL FANTASY VII")
        os.makedirs(os.path.join(self.cd, "pfx"))
        os.makedirs(self.game)
        with open(os.path.join(self.game, "FF7.exe"), "wb"):
            pass
        workshop_dir = os.path.join(self.drive_c, "7th Heaven", "7thWorkshop")
        os.makedirs(workshop_dir)
        with open(os.path.join(workshop_dir, "settings.xml"), "w", encoding="utf-8") as f:
            f.write(SETTINGS.format(exe=windows_path("FINAL FANTASY VII", "FF7.exe"),
                                    version="Original98", language="en"))
        for name in ("user.reg", "system.reg"):
            with open(os.path.join(self.cd, "pfx", name), "w", encoding="utf-8") as f:
                f.write("WINE REGISTRY Version 2\n\n#arch=win64\n")
        with open(os.path.join(self.cd, "pfx", "system.reg"), "a", encoding="utf-8") as f:
            f.write('\n[Software\\\\Wine\\\\Drives] 1\n#time=1\n"c:"="hd"\n"e:"="cdrom"\n')

    def tearDown(self):
        self.temporary.cleanup()

    def read(self, name):
        with open(os.path.join(self.cd, "pfx", name), encoding="utf-8") as f:
            return f.read()

    def test_plan_has_the_1998_paths_graphics_and_cd_drive(self):
        shop = workshop.Workshop(self.cd).load()
        self.assertTrue(game_registry.is_1998(shop))
        self.assertEqual(game_registry.cd_drives(self.cd), ["e:"])
        writes = game_registry.plan(shop, ["e:"])
        system = {(key, name): value for key, name, value in writes["system"]}
        game = game_registry.GAME_KEY
        self.assertEqual(system[(game, "AppPath")], "str:C:\\FINAL FANTASY VII\\")
        self.assertEqual(system[(game, "DataPath")], "str:C:\\FINAL FANTASY VII\\data\\")
        self.assertEqual(system[(game, "MoviePath")],
                         "str:C:\\FINAL FANTASY VII\\data\\movies\\")
        self.assertEqual(system[(game, "DataDrive")], "str:e:")
        self.assertEqual(system[(game, "FullInstall")], "dword:1")
        self.assertEqual(system[(game + "\\1.00\\Graphics", "Driver")], "dword:3")
        self.assertEqual(system[(game + "\\1.00\\Graphics", "DriverPath")], "str:FFNx.dll")
        self.assertEqual(system[(game + "\\1.00\\Sound", "SFXVolume")], "dword:100")
        self.assertEqual(system[(game_registry.APP_PATHS_KEY, "Path")],
                         "str:C:\\FINAL FANTASY VII")

    def test_apply_writes_both_registry_files(self):
        shop = workshop.Workshop(self.cd).load()
        writes = game_registry.plan(shop, ["e:"])
        game_registry.apply_plan(self.cd, writes)
        system = self.read("system.reg")
        user = self.read("user.reg")
        self.assertIn("[Software\\\\Wow6432Node\\\\Square Soft, Inc.\\\\Final Fantasy VII]", system)
        self.assertIn('"FullInstall"=dword:00000001', system)
        self.assertIn('"Driver"=dword:00000003', system)
        self.assertIn('"DD_GUID"=hex:00,00,00,00,00,00,00,00,00,00,00,00,00,00,00,00', system)
        self.assertIn('"Path"="C:\\\\FINAL FANTASY VII"', system)
        self.assertIn("[Software\\\\Classes\\\\VirtualStore\\\\MACHINE\\\\SOFTWARE\\\\Wow6432Node"
                      "\\\\Square Soft, Inc.\\\\Final Fantasy VII]", user)
        self.assertIn('"MusicVolume"=dword:00000064', user)

    def test_non_1998_install_has_no_values(self):
        with open(os.path.join(self.drive_c, "7th Heaven", "7thWorkshop", "settings.xml"),
                  "w", encoding="utf-8") as f:
            f.write(SETTINGS.format(exe=windows_path("FINAL FANTASY VII", "ff7_en.exe"),
                                    version="Steam", language="en"))
        shop = workshop.Workshop(self.cd).load()
        self.assertFalse(game_registry.is_1998(shop))
        self.assertIsNone(game_registry.plan(shop))


if __name__ == "__main__":
    unittest.main()

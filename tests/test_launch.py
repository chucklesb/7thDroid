"""Tests for the headless launch preparation: loader copy, profile write and FFNx flags."""

import os
import sys
import tempfile
import unittest
from unittest import mock

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIB = os.path.join(REPO, "lib")
sys.path.insert(0, LIB)

import launch  # noqa: E402
from manager import loader_profile, runtime, workshop  # noqa: E402
from manager.model import ProfileSetting  # noqa: E402
from runtime_fixtures import golden_header, make_prefix  # noqa: E402


class LaunchTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="7thdroid-launch-")
        self.addCleanup(self.temporary.cleanup)
        self.golden = golden_header()
        self.compatdata = make_prefix(self.temporary.name, self.golden)
        self.shop = workshop.Workshop(self.compatdata).load()
        self.game = os.path.join(self.compatdata, "pfx", "drive_c", "7thdroid-m2-game")
        # The golden's game folder holds the files an older 7thDroid copied; start from a clean one.
        for name in launch.LOADER_FILES:
            path = os.path.join(self.game, name)
            if os.path.exists(path):
                os.unlink(path)
        self.dll = os.path.join(self.temporary.name, "dinput.dll")
        with open(self.dll, "wb") as f:
            f.write(b"MZ")
        patcher = mock.patch.dict(os.environ, {"SEVENTHDROID_LOADER_DLL": self.dll})
        patcher.start()
        self.addCleanup(patcher.stop)

    def exists(self, name):
        return os.path.exists(os.path.join(self.game, name))

    def test_prepare_copies_the_loader_and_writes_the_profile(self):
        profile, folder = launch.prepare(self.shop)
        self.assertEqual(folder, self.game)
        self.assertEqual(len(profile.mods), 2)
        with open(os.path.join(folder, "dinput.dll"), "rb") as f:
            self.assertEqual(f.read(), b"MZ")
        self.assertTrue(self.exists(".7thdroid-profile"))
        for name in launch.LEGACY_LOADER_FILES:
            self.assertFalse(self.exists(name), name)
        reread = loader_profile.read(os.path.join(folder, ".7thdroid-profile"))
        self.assertEqual([mod.base_folder for mod in reread.mods],
                         [mod.base_folder for mod in profile.mods])

    def test_the_debug_log_gets_a_windows_path(self):
        profile, _ = launch.prepare(self.shop, log_file=os.path.join(self.game, "log.txt"))
        self.assertEqual(profile.log_file, "C:\\7thdroid-m2-game\\log.txt")
        self.assertEqual(profile.options, 1)

    def test_a_missing_loader_is_an_error_and_changes_nothing(self):
        os.unlink(self.dll)
        with self.assertRaises(launch.LaunchError) as caught:
            launch.prepare(self.shop)
        self.assertIn("docs/BUILDING.md", str(caught.exception))
        self.assertFalse(self.exists("dinput.dll"))
        self.assertFalse(self.exists(".7thdroid-profile"))

    def test_a_mod_with_dotnet_code_is_refused_before_anything_is_copied(self):
        original = runtime.build_runtime_profile

        def with_assembly(*args, **kwargs):
            profile = original(*args, **kwargs)
            profile.mods[0].name = "Needs Dotnet"
            profile.mods[0].load_assemblies = ["Code.dll"]
            return profile

        with mock.patch.object(runtime, "build_runtime_profile", with_assembly):
            with self.assertRaises(launch.LaunchError) as caught:
                launch.prepare(self.shop)
        self.assertIn("Needs Dotnet", str(caught.exception))
        self.assertIn("Code.dll", str(caught.exception))
        self.assertFalse(self.exists("dinput.dll"))
        self.assertFalse(self.exists(".7thdroid-profile"))

    def test_cleanup_removes_the_loader_profile_and_old_loader_files(self):
        launch.prepare(self.shop)
        for name in launch.LEGACY_LOADER_FILES:
            with open(os.path.join(self.game, name), "wb"):
                pass
        os.makedirs(os.path.join(self.game, "7thWorkshop", "LoadLibTemp"))
        launch.cleanup(self.game)
        for name in launch.LOADER_FILES + [".7thdroid-profile"]:
            self.assertFalse(self.exists(name), name)
        self.assertFalse(self.exists("7thWorkshop"))
        self.assertTrue(self.exists("ff7_en.exe"))

    def test_dry_run_writes_nothing(self):
        launch.prepare(self.shop, dry_run=True)
        self.assertFalse(self.exists("dinput.dll"))
        self.assertFalse(self.exists(".7thdroid-profile"))

    def test_without_mods_the_loader_is_removed(self):
        launch.prepare(self.shop)
        profile, _ = launch.prepare(self.shop, vanilla=True)
        self.assertIsNone(profile)
        self.assertFalse(self.exists("dinput.dll"))
        self.assertFalse(self.exists(".7thdroid-profile"))

    def test_launch_executable_and_folder(self):
        self.assertEqual(launch.launch_executable(self.shop),
                         os.path.join(self.game, "ff7_en.exe"))
        self.assertEqual(launch.game_folder(self.shop), self.game)

    def test_mod_ffnx_flags_follow_option_attributes(self):
        self.assertEqual(launch.mod_ffnx_flags(self.shop), {
            "renderer_backend": "3",
            "modes": ["one", "two"],
        })
        profile = self.shop.load_profile()
        profile.items[0].settings.append(ProfileSetting(id="HighRes", value=0))
        self.assertEqual(launch.mod_ffnx_flags(self.shop, profile), {
            "modes": ["one", "two"],
        })


class LoaderLogTests(unittest.TestCase):
    """What the post-exit check makes of the native loader's AppLoader.log."""

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="7thdroid-log-")
        self.addCleanup(self.temporary.cleanup)
        self.folder = self.temporary.name

    def log(self, *lines):
        with open(os.path.join(self.folder, "AppLoader.log"), "w", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")

    def test_a_clean_start_has_no_problem(self):
        self.log("2026-12-09 01:12:11.100 INFO  AppLoader init log",
                 "2026-12-09 01:12:11.175 INFO  startup complete: 4 mods")
        self.assertIsNone(launch.loader_log_problem(self.folder))
        self.assertEqual(launch.main(["check-log", self.folder]), 0)

    def test_one_mod_is_singular(self):
        self.log("2026-12-09 01:12:11.175 INFO  startup complete: 1 mod")
        self.assertIsNone(launch.loader_log_problem(self.folder))

    def test_no_log_means_the_loader_did_not_start(self):
        problem = launch.loader_log_problem(self.folder)
        self.assertIn("left no AppLoader.log", problem)
        self.assertEqual(launch.main(["check-log", self.folder]), 1)

    def test_a_refused_executable_shows_the_last_line(self):
        self.log("2026-12-09 01:12:11.100 INFO  AppLoader init log",
                 "2026-12-09 01:12:11.101 ERROR entry hook refused: the word at 0x401004 is 0x98e4b805")
        problem = launch.loader_log_problem(self.folder)
        self.assertIn("did not finish starting", problem)
        self.assertIn("entry hook refused", problem)

    def test_an_empty_log(self):
        self.log()
        self.assertIn("did not finish starting", launch.loader_log_problem(self.folder))

    def test_skipped_mods_and_failures_are_reported(self):
        for tail in (", 1 skipped", ", 2 libraries failed", ", 1 patches failed"):
            self.log("2026-12-09 01:12:11.175 INFO  startup complete: 3 mods" + tail)
            problem = launch.loader_log_problem(self.folder)
            self.assertIn("reports problems", problem)
            self.assertIn("3 mods" + tail, problem)

    def test_the_last_startup_line_counts(self):
        self.log("2026-12-09 01:12:11.175 INFO  startup complete: 3 mods, 1 skipped",
                 "2026-12-09 01:12:12.000 INFO  startup complete: 3 mods")
        self.assertIsNone(launch.loader_log_problem(self.folder))


if __name__ == "__main__":
    unittest.main()

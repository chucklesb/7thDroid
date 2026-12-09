"""Tests for the headless launch preparation: wrapper copies, profile write and FFNx flags."""

import os
import sys
import tempfile
import unittest
from unittest import mock

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIB = os.path.join(REPO, "lib")
sys.path.insert(0, LIB)

import launch  # noqa: E402
from manager import nrbf, runtime, workshop  # noqa: E402
from manager.model import ProfileSetting  # noqa: E402
from runtime_fixtures import golden_profile, make_prefix  # noqa: E402


class LaunchTests(unittest.TestCase):
    def setUp(self):
        # These tests cover the legacy AppWrapper path; the native loader is the default.
        patcher = mock.patch.dict(os.environ, {"SEVENTHDROID_LOADER": "legacy"})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.temporary = tempfile.TemporaryDirectory(prefix="7thdroid-launch-")
        self.golden = golden_profile()
        self.compatdata = make_prefix(self.temporary.name, self.golden)
        self.shop = workshop.Workshop(self.compatdata).load()
        self.game = os.path.join(self.compatdata, "pfx", "drive_c", "7thdroid-m2-game")

    def tearDown(self):
        self.temporary.cleanup()

    def test_prepare_writes_the_wrapper_and_profile(self):
        profile, folder = launch.prepare(self.shop)
        self.assertEqual(folder, self.game)
        self.assertEqual(len(profile.mods), 2)
        for name in ("dinput.dll", "AppLoader.pdb", "AppWrapper.dll", "nethost.dll",
                     "System.Runtime.Serialization.Formatters.dll"):
            self.assertTrue(os.path.isfile(os.path.join(folder, name)), name)
        path = os.path.join(folder, ".7thWrapperProfile")
        self.assertTrue(os.path.isfile(path))
        with open(path, "rb") as f:
            decoded = runtime.decode_profile(nrbf.loads(f.read()))
        self.assertEqual(runtime.canonical_text(decoded),
                         runtime.canonical_text(self.golden))

    def test_debug_log_sets_the_appwrapper_log(self):
        profile, folder = launch.prepare(self.shop, log_file="C:\\game\\log.txt")
        self.assertEqual(profile.log_file, "C:\\game\\log.txt")
        self.assertEqual(profile.options, 1)
        with open(os.path.join(folder, ".7thWrapperProfile"), "rb") as f:
            decoded = runtime.decode_profile(nrbf.loads(f.read()))
        self.assertEqual(decoded.log_file, "C:\\game\\log.txt")

    def test_native_loader_gets_a_windows_path_for_the_debug_log(self):
        dll = os.path.join(self.temporary.name, "dinput.dll")
        with open(dll, "wb") as f:
            f.write(b"MZ")
        old = {k: os.environ.get(k) for k in ("SEVENTHDROID_LOADER", "SEVENTHDROID_LOADER_DLL")}
        os.environ["SEVENTHDROID_LOADER"] = "native"
        os.environ["SEVENTHDROID_LOADER_DLL"] = dll
        try:
            profile, folder = launch.prepare(self.shop, log_file=os.path.join(self.game, "log.txt"))
        finally:
            for key, value in old.items():
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value
        self.assertEqual(profile.log_file, "C:\\7thdroid-m2-game\\log.txt")
        self.assertTrue(os.path.isfile(os.path.join(folder, "dinput.dll")))
        self.assertTrue(os.path.isfile(os.path.join(folder, ".7thdroid-profile")))
        self.assertFalse(os.path.exists(os.path.join(folder, "AppWrapper.dll")))

    def test_native_loader_refuses_a_mod_with_dotnet_code(self):
        dll = os.path.join(self.temporary.name, "dinput.dll")
        with open(dll, "wb") as f:
            f.write(b"MZ")
        for name in ("dinput.dll", ".7thdroid-profile"):
            path = os.path.join(self.game, name)
            if os.path.exists(path):
                os.unlink(path)
        original = runtime.build_runtime_profile

        def with_assembly(*args, **kwargs):
            profile = original(*args, **kwargs)
            profile.mods[0].name = "Needs Dotnet"
            profile.mods[0].load_assemblies = ["Code.dll"]
            return profile

        old = {k: os.environ.get(k) for k in ("SEVENTHDROID_LOADER", "SEVENTHDROID_LOADER_DLL")}
        os.environ["SEVENTHDROID_LOADER"] = "native"
        os.environ["SEVENTHDROID_LOADER_DLL"] = dll
        runtime.build_runtime_profile = with_assembly
        try:
            with self.assertRaises(launch.LaunchError) as caught:
                launch.prepare(self.shop)
        finally:
            runtime.build_runtime_profile = original
            for key, value in old.items():
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value
        self.assertIn("Needs Dotnet", str(caught.exception))
        self.assertIn("Code.dll", str(caught.exception))
        self.assertFalse(os.path.exists(os.path.join(self.game, "dinput.dll")))
        self.assertFalse(os.path.exists(os.path.join(self.game, ".7thdroid-profile")))

    def test_cleanup_removes_the_wrapper_and_profile(self):
        launch.prepare(self.shop)
        os.makedirs(os.path.join(self.game, "7thWorkshop", "LoadLibTemp"))
        launch.cleanup(self.game)
        for name in ("dinput.dll", "AppLoader.pdb", "AppWrapper.dll", ".7thWrapperProfile"):
            self.assertFalse(os.path.exists(os.path.join(self.game, name)), name)
        self.assertFalse(os.path.exists(os.path.join(self.game, "7thWorkshop")))

    def test_dry_run_writes_nothing(self):
        for name in ("dinput.dll", "AppWrapper.dll", "AppLoader.pdb", "nethost.dll",
                     "AppProxy.dll", "AppProxy.runtimeconfig.json", "SharpCompress.dll",
                     "System.Runtime.Serialization.Formatters.dll"):
            path = os.path.join(self.game, name)
            if os.path.exists(path):
                os.unlink(path)
        launch.prepare(self.shop, dry_run=True)
        self.assertFalse(os.path.exists(os.path.join(self.game, "dinput.dll")))
        self.assertFalse(os.path.exists(os.path.join(self.game, ".7thWrapperProfile")))

    def test_missing_required_wrapper_is_an_error(self):
        os.unlink(os.path.join(self.compatdata, "pfx", "drive_c", "7th Heaven", "AppLoader.dll"))
        with self.assertRaises(launch.LaunchError):
            launch.prepare(self.shop)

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

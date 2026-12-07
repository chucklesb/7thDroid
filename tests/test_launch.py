"""Tests for the headless launch preparation: wrapper copies, profile write and FFNx flags."""

import os
import sys
import tempfile
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIB = os.path.join(REPO, "lib")
sys.path.insert(0, LIB)

import launch  # noqa: E402
from manager import nrbf, runtime, workshop  # noqa: E402
from manager.model import ProfileSetting  # noqa: E402
from runtime_fixtures import golden_profile, make_prefix  # noqa: E402


class LaunchTests(unittest.TestCase):
    def setUp(self):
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


if __name__ == "__main__":
    unittest.main()

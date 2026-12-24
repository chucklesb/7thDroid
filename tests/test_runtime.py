"""Tests for the runtime profile builder, checked against the profile 7th Heaven wrote.

    python3 -m unittest discover -s tests
"""
import os
import sys
import tempfile
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIB = os.path.join(REPO, "lib")
sys.path.insert(0, LIB)

from manager import library, package, paths, runtime, workshop  # noqa: E402
from manager.model import InstalledItem, InstalledVersion, ProfileItem, ProfileSetting  # noqa: E402
from runtime_fixtures import golden_header, golden_text, make_prefix  # noqa: E402


class BuilderTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="7thdroid-runtime-")
        self.golden = golden_header()
        self.compatdata = make_prefix(self.temporary.name, self.golden)
        self.shop = workshop.Workshop(self.compatdata).load()

    def tearDown(self):
        self.temporary.cleanup()

    def built(self, profile=None):
        return runtime.build_runtime_profile(self.shop, profile or self.shop.load_profile())

    def test_built_profile_matches_the_real_golden(self):
        # golden-folder-iro.txt is the profile 7th Heaven 4.6.1 wrote for these inputs.
        self.assertEqual(runtime.canonical_text(self.built()), golden_text())

    def test_built_fields(self):
        profile = self.built()
        self.assertEqual(profile.mod_path, "C:\\7thdroid-m2-mods")
        self.assertEqual(profile.ff7_path, "C:\\7thdroid-m2-game")
        self.assertIsNone(profile.log_file)
        self.assertEqual(profile.options, 0)
        self.assertEqual(len(profile.game_files), 15)
        self.assertEqual(len(profile.monitor_paths), 12)
        self.assertEqual(profile.monitor_paths[:2], [
            "C:\\7thdroid-m2-game\\data", "C:\\7thdroid-m2-game\\mods\\Textures"])

        self.assertEqual([mod.base_folder for mod in profile.mods], [
            "C:\\7thdroid-m2-mods\\M2 Golden Folder",
            "C:\\7thdroid-m2-mods\\M2 Golden IRO.iro",
        ])
        folder, iro = profile.mods
        self.assertEqual(folder.extra_folders, ["always"])
        self.assertEqual(len(folder.conditionals), 1)
        conditional = folder.conditionals[0]
        self.assertEqual(conditional.folder, "conditional")
        self.assertEqual(sorted(conditional.conditions), ["", "field\\bar.tex", "field\\foo.tex"])
        self.assertIsInstance(conditional.conditions["field\\foo.tex"], runtime.And)
        self.assertIsInstance(conditional.conditions["field\\bar.tex"], runtime.Or)
        self.assertIsInstance(conditional.conditions[""], runtime.Or)

        self.assertEqual([(flag.key, flag.value, flag.values, flag.attributes)
                          for flag in folder.ffnx_config], [
            ("renderer_backend", "3", [], {"HighRes": 1}),
            ("modes", "", ["one", "two"], {}),
        ])
        self.assertEqual([(v.name, v.value) for v in folder.variables],
                         [("Time", "byte:0xDC08EB")])
        self.assertEqual(folder.load_libraries, [])
        self.assertEqual(folder.load_assemblies, [])
        self.assertEqual(folder.load_plugins, [])
        self.assertEqual(folder.load_programs, [])

        self.assertEqual(iro.extra_folders, [])
        self.assertEqual(iro.conditionals, [])
        self.assertEqual([(v.name, v.value) for v in iro.variables],
                         [("IroTime", "byte:0xDC08EB")])

    def test_2026_launcher_points_the_profile_at_ff7_workingdir(self):
        # The 2026 Steam and GOG releases ship FFVII.exe as a launcher and the game in
        # ff7/workingdir. 7th Heaven's settings can still name the launcher before its own first
        # Play moves FF7Exe inside, so the builder follows the same workingdir rule as the launch.
        game = paths.windows_to_linux(self.golden.ff7_path, self.shop.drive_c)
        os.makedirs(os.path.join(game, "ff7", "workingdir"))
        self.shop.settings.root.find("FF7Exe").text = paths.linux_to_windows(
            os.path.join(game, "FFVII.exe"), self.shop.drive_c)
        built = runtime.build_runtime_profile(self.shop, self.shop.load_profile())
        self.assertEqual(built.ff7_path, self.golden.ff7_path + "\\ff7\\workingdir")
        self.assertEqual(built.monitor_paths[0], built.ff7_path + "\\data")

    def test_game_language_controls_a_mod_folder(self):
        self.shop.settings.root.find("FF7InstalledVersion").text = "SteamReRelease"
        language = self.shop.settings.root.find("GameLaunchSettings/SelectedGameLanguage")
        language.text = "fr"
        built = runtime.build_runtime_profile(self.shop, self.shop.load_profile())
        self.assertEqual(built.mods[0].extra_folders, [])

        language.text = "en"
        built = runtime.build_runtime_profile(self.shop, self.shop.load_profile())
        self.assertEqual(built.mods[0].extra_folders, ["always"])

    def test_option_controls_mod_folders_and_conditionals(self):
        profile = self.shop.load_profile()
        profile.items[0].settings.append(ProfileSetting(id="GoldenOption", value=0))
        built = runtime.build_runtime_profile(self.shop, profile)
        self.assertEqual(built.mods[0].extra_folders, ["always", "optional"])
        self.assertEqual(built.mods[0].conditionals, [])

    def test_conditions_can_ask_for_ffnx_settings(self):
        folder = os.path.join(self.shop.library_folder(), "M2 Golden Folder")
        with open(os.path.join(folder, "mod.xml"), "w", encoding="utf-8") as f:
            f.write("<ModInfo>%s</ModInfo>" % "".join(
                '<ModFolder Folder="%s"><ActiveWhen><Option>%s</Option></ActiveWhen></ModFolder>' % pair
                for pair in (("standard", "ffnx_aspect_ratio = 0"), ("wide", "FFNx_aspect_ratio = 2"),
                             ("vsync", "ffnx_enable_vsync = 1"), ("unknown", "ffnx_no_such_key = 0"),
                             ("text", "ffnx_save_path != 9"))))
        game = paths.game_folder(self.shop.settings.ff7_exe, self.shop.drive_c)

        def folders(toml):
            with open(os.path.join(game, "FFNx.toml"), "w", encoding="utf-8") as f:
                f.write(toml)
            return self.built().mods[0].extra_folders

        self.assertEqual(folders('aspect_ratio = 2\nenable_vsync = true\nsave_path = "save"\n'),
                         ["wide", "vsync", "unknown"])
        self.assertEqual(folders("aspect_ratio = 0\nenable_vsync = false\nsave_path = 1\n"),
                         ["standard", "unknown", "text"])
        # Without a readable file every setting is 0, as in 7th Heaven.
        self.assertEqual(folders("aspect_ratio = = 2"), ["standard", "unknown", "text"])

    def test_legacy_conditional_without_applyto_applies_to_every_file(self):
        folder = os.path.join(self.shop.library_folder(), "Legacy Conditional")
        os.makedirs(folder)
        with open(os.path.join(folder, "mod.xml"), "w", encoding="utf-8") as f:
            f.write("""<?xml version="1.0" encoding="utf-8"?>
<ModInfo>
  <ID>aaaaaaaa-1111-2222-3333-444444444444</ID>
  <Name>Legacy Conditional</Name>
  <Version>1.0</Version>
  <Conditional Folder="legacy">
    <RuntimeVar Var="Byte:0x719C60" Values="233..233" />
  </Conditional>
</ModInfo>
""")
        info = package.read_mod_info(folder)
        item = InstalledItem(mod_id=info.mod.id, mod=info.mod,
                             versions=[InstalledVersion(details=info.mod.latest,
                                                        location="Legacy Conditional")])
        library_file = library.LibraryFile.load_or_create(self.shop.library_path())
        library_file.put(item)
        library_file.save()
        profile_file = self.shop.profile_file()
        profile_file.add(ProfileItem(mod_id=info.mod.id, name="Legacy Conditional",
                                     category="Gameplay", active=True))
        profile_file.save()
        shop = workshop.Workshop(self.compatdata).load()
        built = runtime.build_runtime_profile(shop, shop.load_profile())
        legacy = next(mod for mod in built.mods if mod.base_folder.endswith("Legacy Conditional"))
        self.assertEqual(len(legacy.conditionals), 1)
        self.assertEqual(legacy.conditionals[0].folder, "legacy")
        self.assertIsInstance(legacy.conditionals[0].conditions[""], runtime.RuntimeVar)

    def test_debug_log_sets_the_log_and_the_detailed_option(self):
        built = runtime.build_runtime_profile(self.shop, log_file="C:\\game\\log.txt")
        self.assertEqual(built.log_file, "C:\\game\\log.txt")
        self.assertEqual(built.options, 1)
        self.assertIsNone(self.built().log_file)
        self.assertEqual(self.built().options, 0)


class ConditionTests(unittest.TestCase):
    def test_comparisons(self):
        setting = ProfileSetting(id="X", value=5)
        lookup = lambda name: setting if name.lower() == "x" else None  # noqa: E731
        self.assertTrue(runtime._config_setting("", lookup))
        self.assertTrue(runtime._config_setting("X = 5", lookup))
        self.assertFalse(runtime._config_setting("X = 4", lookup))
        self.assertTrue(runtime._config_setting("X != 4", lookup))
        self.assertTrue(runtime._config_setting("X < 4", lookup))
        self.assertTrue(runtime._config_setting("X <= 5", lookup))
        self.assertFalse(runtime._config_setting("X < 5", lookup))
        self.assertTrue(runtime._config_setting("X > 6", lookup))
        self.assertFalse(runtime._config_setting("X > 5", lookup))
        self.assertTrue(runtime._config_setting("X >= 5", lookup))
        self.assertFalse(runtime._config_setting("missing = 5", lookup))
        self.assertFalse(runtime._config_setting("X nope 5", lookup))

    def test_languages(self):
        self.assertTrue(runtime.matches_language("EN", "en"))
        self.assertTrue(runtime.matches_language("any", "fr"))
        self.assertTrue(runtime.matches_language("*", "de"))
        self.assertFalse(runtime.matches_language("EN", "fr"))
        self.assertEqual(runtime.normalize_language("ff7_ja"), "ja")
        self.assertEqual(runtime.normalize_language("nonsense"), "en")

    def test_dlls_follow_active_folders(self):
        dlls = ["root.dll", "optional\\a.dll", "shared\\b.dll"]
        self.assertEqual(
            runtime.keep_dlls_of_active_folders(dlls, ["optional"], []),
            ["root.dll", "shared\\b.dll"])
        self.assertEqual(
            runtime.keep_dlls_of_active_folders(dlls, ["optional"], ["optional"]),
            dlls)
        self.assertEqual(
            runtime.keep_dlls_of_active_folders([".\\optional/a.dll"], ["optional"],
                                                ["optional"]),
            ["optional\\a.dll"])


if __name__ == "__main__":
    unittest.main()

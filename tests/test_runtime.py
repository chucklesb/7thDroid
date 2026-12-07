"""Tests for the AppWrapper runtime profile: the NRBF stream, the builder and the goldens.

    python3 -m unittest discover -s tests
"""
import os
import struct
import sys
import tempfile
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIB = os.path.join(REPO, "lib")
sys.path.insert(0, LIB)

from manager import library, nrbf, package, paths, runtime, workshop  # noqa: E402
from manager.model import InstalledItem, InstalledVersion, ProfileItem, ProfileSetting  # noqa: E402
from runtime_fixtures import golden_profile, load_golden, make_prefix  # noqa: E402

class NrbfTests(unittest.TestCase):
    def test_golden_parses(self):
        graph = nrbf.loads(load_golden())
        self.assertTrue(graph.full_name.startswith("AppWrapper.RuntimeProfile"))
        self.assertEqual(graph.get("<ModPath>k__BackingField"), "C:\\7thdroid-m2-mods")
        self.assertEqual(graph.get("<FF7Path>k__BackingField"), "C:\\7thdroid-m2-game")

    def test_golden_round_trips_through_the_writer(self):
        graph = nrbf.loads(load_golden())
        again = nrbf.loads(nrbf.dumps(graph))
        self.assertEqual(nrbf.canonical(graph), nrbf.canonical(again))

    def test_truncated_stream_has_a_clear_error(self):
        data = load_golden()
        for cut in (0, 1, 12, 100, len(data) // 2):
            with self.assertRaises(nrbf.NrbfError) as caught:
                nrbf.loads(data[:cut])
            self.assertTrue(str(caught.exception))

    def test_unknown_records_and_versions_are_rejected(self):
        with self.assertRaises(nrbf.NrbfError) as caught:
            nrbf.loads(b"\x63")
        self.assertIn("record type", str(caught.exception))
        header = b"\x00" + struct.pack("<iiii", 1, -1, 2, 0)
        with self.assertRaises(nrbf.NrbfError) as caught:
            nrbf.loads(header + b"\x0b")
        self.assertIn("version", str(caught.exception))


class DecodeTests(unittest.TestCase):
    def test_golden_fields(self):
        profile = golden_profile()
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

    def test_canonical_text_is_stable(self):
        once = runtime.canonical_text(golden_profile())
        twice = runtime.canonical_text(golden_profile())
        self.assertEqual(once, twice)
        self.assertIn("base_folder: 'C:\\\\7thdroid-m2-mods\\\\M2 Golden Folder'", once)


class BuilderTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="7thdroid-runtime-")
        self.golden = golden_profile()
        self.compatdata = make_prefix(self.temporary.name, self.golden)
        self.shop = workshop.Workshop(self.compatdata).load()

    def tearDown(self):
        self.temporary.cleanup()

    def rebuild(self, profile=None):
        profile = profile or self.shop.load_profile()
        built = runtime.build_runtime_profile(self.shop, profile)
        stream = nrbf.dumps(runtime.encode_profile(built))
        return built, nrbf.loads(stream)

    def test_built_profile_matches_the_real_golden(self):
        built, graph = self.rebuild()
        self.assertEqual(runtime.canonical_text(built),
                         runtime.canonical_text(self.golden))
        decoded = runtime.decode_profile(graph)
        self.assertEqual(runtime.canonical_text(decoded),
                         runtime.canonical_text(self.golden))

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

    def test_built_graph_has_the_runtime_caches(self):
        _, graph = self.rebuild()
        mods = graph.get("<Mods>k__BackingField")
        self.assertEqual(mods.get("_size"), 2)
        for mod in mods.get("_items").values[:mods.get("_size")]:
            activated = mod.get("_activated")
            self.assertEqual([name for name, _ in activated.members],
                             ["Version", "Comparer", "Capacity"])
            overrides = mod.get("_pathOverrideNames")
            self.assertEqual([name for name, _ in overrides.members],
                             ["Version", "Comparer", "HashSize"])
            self.assertEqual(overrides.get("Version"), 0)
            self.assertEqual(overrides.get("HashSize"), 0)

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

    def test_log_and_options_are_written(self):
        profile = runtime.RuntimeProfile(
            log_file="C:\\game\\log.txt", options=1,
            mod_path="C:\\mods", ff7_path="C:\\game",
            game_files=["C:\\game\\ff7.exe"],
            monitor_paths=["C:\\game\\data"],
        )
        decoded = runtime.decode_profile(nrbf.loads(nrbf.dumps(runtime.encode_profile(profile))))
        self.assertEqual(decoded.log_file, "C:\\game\\log.txt")
        self.assertEqual(decoded.options, 1)
        self.assertEqual(decoded.mods, [])

    def test_debug_log_sets_appwrapper_log_and_options(self):
        built = runtime.build_runtime_profile(self.shop, log_file="C:\\game\\log.txt")
        self.assertEqual(built.log_file, "C:\\game\\log.txt")
        self.assertEqual(built.options, 1)
        decoded = runtime.decode_profile(nrbf.loads(nrbf.dumps(runtime.encode_profile(built))))
        self.assertEqual(decoded.log_file, "C:\\game\\log.txt")
        self.assertEqual(decoded.options, 1)

    def test_program_and_library_fields_round_trip(self):
        profile = runtime.RuntimeProfile(
            mod_path="C:\\mods", ff7_path="C:\\game",
            mods=[runtime.RuntimeMod(
                base_folder="C:\\mods\\a",
                extra_folders=["always"],
                load_libraries=["lib\\a.dll"],
                load_assemblies=["asm\\b.dll"],
                load_plugins=["plugins\\c.dll"],
                load_programs=[runtime.ProgramInfo(
                    path_to_program="program\\x.exe", program_args="--flag",
                    close_all_instances=True, wait_for_window_to_show=True,
                    window_title="X", wait_timeout_in_seconds=30)],
                variables=[runtime.Variable("Time", "byte:0xDC08EB")],
            )])
        decoded = runtime.decode_profile(nrbf.loads(nrbf.dumps(runtime.encode_profile(profile))))
        self.assertEqual(runtime.canonical_text(decoded), runtime.canonical_text(profile))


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

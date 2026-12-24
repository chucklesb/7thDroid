"""Tests for the app's settings and what they change: prefs.json, 7th Heaven's general options,
control bindings, mods dropped into the library, mod option sections and playing without mods."""

import json
import os
import sys
import tempfile
import unittest
from unittest import mock

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIB = os.path.join(REPO, "lib")
sys.path.insert(0, LIB)

import ffnx  # noqa: E402
import launch  # noqa: E402
from manager import controls, install, prefs, workshop  # noqa: E402
from manager.model import ConfigOption  # noqa: E402
from runtime_fixtures import golden_profile, make_prefix  # noqa: E402
from test_controls import make_preset  # noqa: E402
from test_install import EMPTY_LIBRARY, SETTINGS, mod_xml  # noqa: E402

DEFAULT_PRESET = "[Default] Steam KB+PlayStation (Stock).cfg"


class PrefsTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.dir.name, "data", "prefs.json")

    def tearDown(self):
        self.dir.cleanup()

    def test_defaults_without_a_file(self):
        stored = prefs.Prefs(self.path)
        self.assertTrue(stored.get("dark_theme"))
        self.assertTrue(stored.get("warn_mod_code"))
        self.assertEqual(stored.label("internal_resolution_scale"), "Auto")

    def test_set_is_saved_and_bad_values_fall_back(self):
        prefs.Prefs(self.path).set("enable_auto_run", True)
        prefs.Prefs(self.path).set("aspect_ratio", 2)
        again = prefs.Prefs(self.path)
        self.assertTrue(again.get("enable_auto_run"))
        self.assertEqual(again.label("aspect_ratio"), "Widescreen (16:9)")
        with open(self.path, "w", encoding="utf-8") as f:
            f.write('{"aspect_ratio": 99, "enable_auto_run": "yes"}')
        broken = prefs.Prefs(self.path)
        self.assertEqual(broken.get("aspect_ratio"), 0)
        self.assertFalse(broken.get("enable_auto_run"))

    def test_a_saved_display_choice_is_ignored(self):
        os.makedirs(os.path.dirname(self.path))
        with open(self.path, "w", encoding="utf-8") as f:
            f.write('{"display_index": 2, "enable_auto_run": true}')
        stored = prefs.Prefs(self.path)
        self.assertTrue(stored.get("enable_auto_run"))
        self.assertEqual(stored.ffnx_values()["display_index"], -1)

    def test_a_reset_forgets_every_setting_but_not_the_setup(self):
        stored = prefs.Prefs(self.path)
        stored.set("setup_later", True)
        stored.set("aspect_ratio", 2)
        stored.set("dark_theme", False)
        stored.set("ffnx_debug_logging", True)
        stored.reset()
        again = prefs.Prefs(self.path)
        self.assertEqual(again.values, {"setup_later": True})
        self.assertEqual((again.get("aspect_ratio"), again.get("dark_theme")), (0, True))

    def test_app_flags_stay_out_of_ffnx_values(self):
        stored = prefs.Prefs(self.path)
        self.assertFalse(stored.get("setup_later"))
        self.assertFalse(stored.get("setup_steam_skipped"))
        stored.set("setup_later", True)
        stored.set("setup_steam_skipped", True)
        again = prefs.Prefs(self.path)
        self.assertTrue(again.get("setup_later"))
        self.assertTrue(again.get("setup_steam_skipped"))
        self.assertNotIn("setup_later", again.ffnx_values())
        self.assertNotIn("setup_steam_skipped", again.ffnx_values())

    def test_ffnx_values_leave_out_the_apps_own_settings(self):
        values = prefs.Prefs(self.path).ffnx_values()
        self.assertNotIn("dark_theme", values)
        self.assertNotIn("warn_mod_code", values)
        self.assertNotIn("ffnx_debug_logging", values)

    def test_the_window_has_the_pictures_shape_and_fits_the_screen(self):
        # Portrait: as wide as the screen. Landscape: as tall as the screen. Sizes are even.
        for screen, aspect, size in (
                ((1080, 1920), 0, (1080, 810)), ((1081, 1921), 0, (1080, 810)),
                ((1080, 1920), 2, (1080, 606)), ((1080, 1920), 3, (1080, 674)),
                ((1280, 720), 0, (960, 720)), ((1920, 1080), 0, (1440, 1080)),
                ((1280, 720), 2, (1280, 720)), ((1280, 800), 2, (1280, 720)),
                ((1280, 800), 3, (1280, 800)), ((1280, 960), 0, (1280, 960))):
            self.assertEqual(prefs.window_size(screen, aspect), size, (screen, aspect))

    def test_stretch_to_fill_takes_the_whole_screen(self):
        self.assertEqual(prefs.window_size((1080, 1920), 1), (1080, 1920))
        self.assertEqual(prefs.window_size((1281, 721), 1), (1280, 720))

    def test_an_unknown_screen_gets_the_fallback_window(self):
        self.assertEqual(prefs.window_size(None, 0), prefs.FALLBACK_WINDOW)

    def test_the_game_always_runs_windowed(self):
        stored = prefs.Prefs(self.path)
        values = stored.ffnx_values((1080, 1920))
        self.assertEqual((values["fullscreen"], values["borderless"]), ("false", "false"))
        self.assertEqual((values["window_size_x"], values["window_size_y"]), (1080, 810))
        stored.set("aspect_ratio", 1)
        values = stored.ffnx_values((1080, 1920))
        self.assertEqual((values["window_size_x"], values["window_size_y"]), (1080, 1920))
        values = stored.ffnx_values()
        self.assertEqual((values["window_size_x"], values["window_size_y"]), prefs.FALLBACK_WINDOW)
        self.assertNotIn("window_mode", prefs.CHOICES)
        self.assertNotIn("resolution", prefs.CHOICES)

    def test_window_mode_and_resolution_from_an_older_file_are_ignored(self):
        os.makedirs(os.path.dirname(self.path))
        with open(self.path, "w", encoding="utf-8") as f:
            f.write('{"window_mode": "fullscreen", "resolution": "1920x1080", "enable_auto_run": true}')
        stored = prefs.Prefs(self.path)
        values = stored.ffnx_values((1280, 720))
        self.assertEqual((values["fullscreen"], values["borderless"]), ("false", "false"))
        self.assertEqual((values["window_size_x"], values["window_size_y"]), (960, 720))
        self.assertEqual(values["enable_auto_run"], "true")  # the rest of the file still counts

    def test_a_fixed_setting_from_an_older_file_is_ignored(self):
        os.makedirs(os.path.dirname(self.path))
        with open(self.path, "w", encoding="utf-8") as f:
            f.write('{"renderer_backend": 3, "show_fps": true, "show_stats": true, "show_version": true, '
                    '"show_renderer_backend": true, "speedhack_step": 0.5, "speedhack_max": 4.0, '
                    '"enable_vsync": true}')
        values = prefs.Prefs(self.path).ffnx_values()
        self.assertEqual({key: values[key] for key in prefs.FFNX_FIXED}, prefs.FFNX_FIXED)
        self.assertEqual((values["speedhack_step"], values["speedhack_max"]), (1.0, 10.0))
        self.assertEqual(values["enable_vsync"], "false")

    def test_the_saved_app_version_choice_beats_the_builds_default(self):
        for default in (False, True):
            with mock.patch.dict(prefs.APP_FLAGS, show_app_version=default):
                stored = prefs.Prefs(self.path)
                self.assertEqual(stored.get("show_app_version"), default)
                self.assertNotIn("show_app_version", stored.ffnx_values())
                stored.set("show_app_version", not default)
                self.assertEqual(prefs.Prefs(self.path).get("show_app_version"), not default)
                os.remove(self.path)

    def test_detailed_logs_switch_the_verbose_ffnx_keys_together(self):
        stored = prefs.Prefs(self.path)
        self.assertFalse(stored.get("ffnx_debug_logging"))
        values = stored.ffnx_values()
        self.assertEqual({values[key] for key in prefs.VERBOSE_FFNX_KEYS}, {"false"})
        stored.set("ffnx_debug_logging", True)
        values = prefs.Prefs(self.path).ffnx_values()
        self.assertEqual({values[key] for key in prefs.VERBOSE_FFNX_KEYS}, {"true"})
        self.assertNotIn("ffnx_debug_logging", values)

    def test_detailed_logs_never_turn_on_the_traces_that_flood_the_log(self):
        stored = prefs.Prefs(self.path)
        stored.set("ffnx_debug_logging", True)
        values = stored.ffnx_values()
        for key in ("trace_all", "trace_opcodes", "trace_renderer", "vertex_log", "create_crash_dump"):
            self.assertNotEqual(values.get(key), "true", key)
        self.assertEqual(set(prefs.VERBOSE_FFNX_KEYS),
                         {"more_debug", "renderer_debug", "trace_movies", "trace_music", "trace_sfx",
                          "trace_files", "trace_loaders", "trace_gamepad"})

    def test_ffnx_toml_takes_the_values_and_keeps_its_layout(self):
        text = ('# driver\r\nrenderer_backend = 0 # api\r\nenable_auto_run = false\r\n'
                'enable_steam_achievements = false\r\nuntouched = "x"\r\n')
        wanted = prefs.Prefs(self.path).ffnx_values()
        wanted["enable_auto_run"] = "true"
        out = ffnx.update(text, True, wanted)
        # The renderer is Vulkan; comments and line endings stay.
        self.assertIn("renderer_backend = 5 # api\r\n", out)
        self.assertIn("enable_auto_run = true\r\n", out)
        self.assertIn("enable_steam_achievements = true\r\n", out)
        self.assertIn('untouched = "x"\r\n', out)
        self.assertNotIn("window_size_x", out)


class GenerateTest(unittest.TestCase):
    """FFNx.toml is written from the template each time and never read back."""

    TEMPLATE = ('# driver\r\nrenderer_backend = 0 # api\r\nenable_vsync = false\r\n'
                'enable_steam_achievements = false\r\nff7_fps_limiter = 1\r\n'
                'external_music_path = ""\r\nuse_external_music = false\r\n')

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.folder = os.path.join(self.dir.name, "game")
        os.makedirs(self.folder)
        self.toml = os.path.join(self.folder, "FFNx.toml")
        self.default = os.path.join(self.folder, ffnx.DEFAULT_TOML)
        self.flags = os.path.join(self.dir.name, "flags.json")
        env = mock.patch.dict(os.environ, {"XDG_DATA_HOME": os.path.join(self.dir.name, "data"),
                                           "SEVENTHDROID_FFNX_DIR": os.path.join(self.dir.name, "none")})
        env.start()
        self.addCleanup(env.stop)

    def tearDown(self):
        self.dir.cleanup()

    def put(self, path, text):
        with open(path, "w", encoding="utf-8", newline="") as f:
            f.write(text)

    def text(self):
        with open(self.toml, encoding="utf-8", newline="") as f:
            return f.read()

    def test_a_stale_value_is_replaced_by_the_template_value(self):
        self.put(self.default, self.TEMPLATE)
        self.put(self.toml, self.TEMPLATE.replace("ff7_fps_limiter = 1", "ff7_fps_limiter = 3"))
        self.assertEqual(ffnx.generate(self.folder, False, "SteamReRelease"), 0)
        self.assertIn("ff7_fps_limiter = 1\r\n", self.text())

    def test_a_mod_cannot_move_or_resize_the_window(self):
        self.put(self.default, self.TEMPLATE + "display_index = -1\r\nfullscreen = true\r\nborderless = false\r\n"
                                               "window_size_x = 0\r\nwindow_size_y = 0\r\n")
        self.put(self.flags, json.dumps({"display_index": 2, "fullscreen": True, "borderless": True,
                                         "window_size_x": 640, "window_size_y": 480, "ff7_fps_limiter": 3}))
        self.assertEqual(ffnx.generate(self.folder, False, "SteamReRelease", self.flags, (1280, 720)), 0)
        for line in ("display_index = -1", "fullscreen = false", "borderless = false",
                     "window_size_x = 960", "window_size_y = 720", "ff7_fps_limiter = 3"):
            self.assertIn(line + "\r\n", self.text())

    def test_the_old_file_is_never_read(self):
        self.put(self.default, self.TEMPLATE)
        self.put(self.toml, "ff7_fps_limiter = 3\nunknown_key = 7\n")
        ffnx.generate(self.folder, True, "SteamReRelease")
        self.assertNotIn("unknown_key", self.text())
        self.assertIn("enable_steam_achievements = true\r\n", self.text())

    def test_the_toml_is_written_even_when_there_is_none_yet(self):
        self.put(self.default, self.TEMPLATE)
        self.assertEqual(ffnx.generate(self.folder, False, "SteamReRelease"), 0)
        # The renderer is Vulkan; the template's comments and line endings stay.
        self.assertIn("renderer_backend = 5 # api\r\n", self.text())
        self.assertTrue(self.text().startswith("# driver\r\n"))

    def test_the_toml_is_windowed_and_sized_from_the_screen(self):
        self.put(self.default, self.TEMPLATE + "fullscreen = true\r\nborderless = true\r\n"
                 "window_size_x = 0\r\nwindow_size_y = 0\r\n")
        self.assertEqual(ffnx.generate(self.folder, False, "SteamReRelease", screen=(1080, 1920)), 0)
        text = self.text()
        self.assertIn("fullscreen = false\r\n", text)
        self.assertIn("borderless = false\r\n", text)
        self.assertIn("window_size_x = 1080\r\n", text)
        self.assertIn("window_size_y = 810\r\n", text)

    def test_a_mod_cannot_change_the_renderer(self):
        self.put(self.default, self.TEMPLATE)
        self.put(self.flags, '{"renderer_backend": "3", "ff7_fps_limiter": 3}')
        ffnx.generate(self.folder, False, "SteamReRelease", self.flags)
        self.assertIn("renderer_backend = 5 # api\r\n", self.text())
        self.assertIn("ff7_fps_limiter = 3\r\n", self.text())

    def test_mod_flags_apply_on_top_and_last_for_this_file_only(self):
        self.put(self.default, self.TEMPLATE)
        self.put(self.flags, '{"ff7_fps_limiter": 3}')
        ffnx.generate(self.folder, False, "SteamReRelease", self.flags)
        self.assertIn("ff7_fps_limiter = 3\r\n", self.text())
        ffnx.generate(self.folder, False, "SteamReRelease")
        self.assertIn("ff7_fps_limiter = 1\r\n", self.text())

    def test_the_bundled_file_is_the_template_when_install_saved_none(self):
        bundled = os.path.join(self.dir.name, "none", "FFNx-Steam")
        os.makedirs(bundled)
        self.put(os.path.join(bundled, "FFNx.toml"), self.TEMPLATE)
        self.assertEqual(ffnx.generate(self.folder, False, "SteamReRelease"), 0)
        self.assertIn("ff7_fps_limiter = 1\r\n", self.text())

    def test_without_any_template_nothing_is_written(self):
        self.put(self.toml, "ff7_fps_limiter = 3\n")
        self.assertEqual(ffnx.generate(self.folder, False, "SteamReRelease"), 3)
        self.assertEqual(self.text(), "ff7_fps_limiter = 3\n")

    def test_a_1998_install_gets_its_music_folder(self):
        self.put(self.default, self.TEMPLATE)
        ffnx.generate(self.folder, False, "Original98")
        self.assertIn('external_music_path = "music/vgmstream"', self.text())
        self.assertIn("use_external_music = false", self.text())
        pack = os.path.join(self.folder, "music", "vgmstream")
        os.makedirs(pack)
        self.put(os.path.join(pack, "01.ogg"), "x")
        ffnx.generate(self.folder, False, "Original98")
        self.assertIn("use_external_music = true", self.text())
        ffnx.generate(self.folder, False, "SteamReRelease")
        self.assertIn('external_music_path = ""', self.text())

    def test_install_keeps_the_release_file_as_the_template(self):
        source = os.path.join(self.dir.name, "release")
        os.makedirs(source)
        for name, text in (("AF3DN.P", "d"), ("FFNx_steam_api.dll", "a"), ("FFNx.toml", self.TEMPLATE)):
            self.put(os.path.join(source, name), text)
        self.put(self.toml, "ff7_fps_limiter = 3\n")
        self.assertEqual(ffnx.install(source, self.folder), 0)
        self.assertEqual(self.text(), self.TEMPLATE)
        with open(self.default, encoding="utf-8", newline="") as f:
            self.assertEqual(f.read(), self.TEMPLATE)
        self.assertFalse(os.path.exists(self.toml + ".7thdroid-bak"))


class ShopFixture(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.cd = os.path.join(self.dir.name, "compatdata", "123")
        drive_c = os.path.join(self.cd, "pfx", "drive_c")
        self.workshop_dir = os.path.join(drive_c, "7thDroid", "7thWorkshop")
        self.controls_dir = os.path.join(drive_c, "7thDroid", "Resources", "Controls")
        self.mods = os.path.join(drive_c, "mods")
        for folder in (os.path.join(self.workshop_dir, "profiles"), self.controls_dir, self.mods):
            os.makedirs(folder)
        self.write(os.path.join(self.workshop_dir, "settings.xml"), SETTINGS)
        self.write(os.path.join(self.workshop_dir, "library.xml"), EMPTY_LIBRARY)
        self.write(os.path.join(self.workshop_dir, "profiles", "Default.xml"),
                   '<?xml version="1.0" encoding="utf-8"?>\n<Profile><Items /></Profile>\n')
        environment = mock.patch.dict(os.environ, {
            "XDG_DATA_HOME": os.path.join(self.dir.name, "data")})
        environment.start()
        self.addCleanup(environment.stop)

    def tearDown(self):
        self.dir.cleanup()

    def write(self, path, text):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)

    def shop(self):
        return workshop.Workshop(self.cd).load()

    def drop_mod(self, name, mod_id, extra=""):
        """A mod copied straight into the library folder."""
        self.write(os.path.join(self.mods, name, "mod.xml"),
                   mod_xml(mod_id, name, constraints=extra))

    def active(self):
        return {item.mod_id for item in self.shop().load_profile().active_items}


class GeneralOptionTest(ShopFixture):
    def test_options_are_added_and_removed_once(self):
        self.shop().set_option("AutoSortMods", True)
        self.shop().set_option("AutoSortMods", True)
        self.assertEqual(self.shop().settings.options.count("AutoSortMods"), 1)
        self.shop().set_option("AutoSortMods", False)
        self.assertNotIn("AutoSortMods", self.shop().settings.options)

    def test_auto_update_moves_installed_mods_policy(self):
        self.drop_mod("Mod A", "id-a")
        install.Installer(self.shop()).auto_import()
        self.shop().set_option("AutoUpdateMods", True)
        library = self.shop().load_library()
        self.assertEqual(library.default_update, "Install")
        self.assertEqual([item.update_type for item in library.items], ["Install"])
        self.shop().set_option("AutoUpdateMods", False)
        self.assertEqual(self.shop().load_library().items[0].update_type, "Notify")

    def test_the_option_defaults_are_a_fresh_installs(self):
        with open(os.path.join(REPO, "assets", "settings.xml.in"), encoding="utf-8") as f:
            template = f.read()
        for name, enabled in workshop.OPTION_DEFAULTS.items():
            self.assertEqual("<GeneralOptions>%s</GeneralOptions>" % name in template, enabled, name)
        self.assertIn("<InGameConfigOption>%s</InGameConfigOption>" % controls.DEFAULT_PRESET, template)

    def test_a_reset_keeps_the_mods_and_their_update_settings(self):
        self.drop_mod("Mod A", "id-a")
        install.Installer(self.shop()).auto_import()
        self.shop().set_option("AutoUpdateMods", True)
        self.shop().set_option("BypassCompatibility", True)
        self.shop().set_option("AutoSortMods", False)
        self.shop().set_option("CheckForUpdates", True)  # 7th Heaven's own, not shown here
        self.shop().set_update_type("id-a", "Ignore")
        active = self.active()
        self.shop().reset_settings()
        shop = self.shop()
        for name, enabled in workshop.OPTION_DEFAULTS.items():
            self.assertEqual(name in shop.settings.options, enabled, name)
        self.assertIn("CheckForUpdates", shop.settings.options)
        library = shop.load_library()
        self.assertEqual(library.default_update, "Notify")
        self.assertEqual([item.update_type for item in library.items], ["Ignore"])
        self.assertEqual(self.active(), active)

    def test_ignoring_restrictions_allows_a_conflicting_mod(self):
        self.drop_mod("Blocker", "blocker",
                      '<Compatibility><Forbid ModID="other">Other</Forbid></Compatibility>')
        self.drop_mod("Other", "other")
        install.Installer(self.shop()).auto_import()
        self.shop().set_mod_active("blocker", True)
        with self.assertRaises(workshop.WorkshopError):
            self.shop().set_mod_active("other", True)
        self.shop().set_option("BypassCompatibility", True)
        self.shop().set_mod_active("other", True)
        self.assertEqual(self.active(), {"blocker", "other"})


class AutoImportTest(ShopFixture):
    def test_registers_dropped_mods_once(self):
        self.drop_mod("Mod A", "id-a")
        self.write(os.path.join(self.mods, "temp", "mod.xml"), mod_xml("id-temp", "Temp"))
        self.write(os.path.join(self.mods, "notes.txt"), "not a mod")
        self.assertEqual(install.Installer(self.shop()).auto_import(), (["Mod A"], []))
        self.assertEqual(install.Installer(self.shop()).auto_import(), ([], []))
        self.assertEqual([item.mod_id for item in self.shop().load_library().items], ["id-a"])
        self.assertEqual(self.active(), set())

    def test_new_mods_are_activated_unless_they_contain_code(self):
        self.shop().set_option("AutoActiveNewMods", True)
        self.drop_mod("Plain", "plain")
        self.drop_mod("Coded", "coded", "<LoadLibrary>lib/x.dll</LoadLibrary>")
        install.Installer(self.shop()).auto_import()
        self.assertEqual(self.active(), {"plain"})

    def test_code_mods_are_activated_when_the_warning_is_off(self):
        prefs.Prefs().set("warn_mod_code", False)
        self.shop().set_option("AutoActiveNewMods", True)
        self.drop_mod("Coded", "coded", "<LoadLibrary>lib/x.dll</LoadLibrary>")
        install.Installer(self.shop()).auto_import()
        self.assertEqual(self.active(), {"coded"})


class BindingTest(ShopFixture):
    def setUp(self):
        super().setUp()
        self.default = os.path.join(self.controls_dir, DEFAULT_PRESET)
        self.before = make_preset(self.default, keyboard={"Ok": 45, "Cancel": 46})
        self.shop().set_input_config(DEFAULT_PRESET)

    def selected(self):
        return self.shop().settings.game_launch_settings.get("InGameConfigOption")

    def test_changing_a_built_in_preset_makes_a_custom_copy(self):
        name, cleared = self.shop().change_control("Cancel", {"keyboard": 45})
        self.assertEqual((name, cleared), ("Custom.cfg", ["Ok"]))
        self.assertEqual(self.selected(), "Custom.cfg")
        self.assertEqual(self.shop().read_control_config()["Cancel"]["keyboard"], 45)
        with open(self.default, "rb") as f:
            self.assertEqual(f.read(), bytes(self.before))
        # a custom preset is changed in place
        name, _cleared = self.shop().change_control("Menu", {"gamepad": 238})
        self.assertEqual(name, "Custom.cfg")

    def test_no_change_makes_no_copy(self):
        self.assertEqual(self.shop().change_control("Ok", {"keyboard": 45}), (DEFAULT_PRESET, []))
        self.assertEqual(os.listdir(self.controls_dir), [DEFAULT_PRESET])

    def test_deleting_a_custom_preset_selects_the_default(self):
        self.shop().change_control("Menu", {"keyboard": 30})
        self.shop().delete_control_preset("Custom.cfg")
        self.assertEqual(self.selected(), DEFAULT_PRESET)
        self.assertEqual(os.listdir(self.controls_dir), [DEFAULT_PRESET])
        with self.assertRaises(workshop.WorkshopError):
            self.shop().delete_control_preset(DEFAULT_PRESET)

    def test_captured_inputs_map_to_the_games_values(self):
        self.assertEqual(controls.key_value(45), 45)  # X
        self.assertEqual(controls.key_value(103), 200)  # arrow up
        self.assertIsNone(controls.key_value(113))  # mute is not bindable
        self.assertEqual(controls.pad_value(1, 304, 1), 236)  # A
        self.assertIsNone(controls.pad_value(1, 304, 0))  # release
        self.assertEqual(controls.pad_value(3, 16, -1), 160)  # D-pad left
        self.assertEqual(controls.pad_value(3, 0, 32767), 230)  # stick right
        self.assertIsNone(controls.pad_value(3, 0, 2000))  # stick drift
        self.assertEqual(controls.pad_value(3, 2, 255, {2: (0, 255)}), 241)  # left trigger
        self.assertEqual(controls.describe(236, "gamepad"), "A")
        self.assertEqual(controls.describe(45, "keyboard"), "X")


class OptionHeadingTest(unittest.TestCase):
    def option(self, name, kind="Bool", values=()):
        return ConfigOption(id="x", name=name, type=kind, values=list(values))

    def test_decorated_names_head_a_section(self):
        self.assertEqual(workshop.option_heading(self.option("=====Main Options=====")),
                         "Main Options")
        self.assertEqual(workshop.option_heading(self.option("--- Battle ---", "List", ["a"])),
                         "Battle")
        self.assertEqual(workshop.option_heading(self.option("Menus", "List")), "Menus")

    def test_options_with_a_choice_are_not_headings(self):
        self.assertIsNone(workshop.option_heading(self.option("== Colour ==", "List", [0, 1])))
        self.assertIsNone(workshop.option_heading(self.option("High resolution")))


class VanillaTest(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="7thdroid-vanilla-")
        self.compatdata = make_prefix(self.temporary.name, golden_profile())
        self.shop = workshop.Workshop(self.compatdata).load()

    def tearDown(self):
        self.temporary.cleanup()

    def test_without_mods_nothing_of_the_loader_is_copied(self):
        profile, folder = launch.prepare(self.shop, vanilla=True)
        self.assertIsNone(profile)
        for name in ("dinput.dll", ".7thdroid-profile"):
            self.assertFalse(os.path.exists(os.path.join(folder, name)), name)
        # the selected profile is left as it was
        self.assertEqual(len([item for item in self.shop.load_profile().items if item.active]), 2)


if __name__ == "__main__":
    unittest.main()

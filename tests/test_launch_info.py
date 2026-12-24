"""lib/launch_info.py: the facts a launch is given, read from DroidDeck's session folder, the prefix and the settings."""

import json
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "lib"))
sys.path.insert(0, HERE)

import launch_info  # noqa: E402
from runtime_fixtures import golden_header, make_prefix  # noqa: E402

FIXTURES = os.path.join(HERE, "fixtures", "droiddeck-session")
NOW = 1_800_000_000


def fixture(kind, name):
    with open(os.path.join(FIXTURES, kind, name), encoding="utf-8") as f:
        return f.read()


class SessionParsingTests(unittest.TestCase):
    def test_device_graphics_and_session_files_are_read_for_every_launch_kind(self):
        for kind, mode, device_mode in (("tile", "run", "a program under gamescope"),
                                        ("desktop", "lxqt", "desktop (KDE Plasma)"),
                                        ("steam", "steam", "Steam client (gamescope)")):
            with self.subTest(kind):
                device = launch_info.parse_device(fixture(kind, "device.txt"))
                self.assertEqual(device["session_mode"], device_mode)
                self.assertEqual(device["app_version"], "0.8.0085 (22)")
                self.assertEqual(device["panel_refresh"], "60.00 Hz")
                session = launch_info.parse_session(fixture(kind, "session.log"))
                self.assertEqual(session["mode"], mode)
                self.assertEqual(session["size"], "1280x720")
                graphics = launch_info.parse_graphics(fixture(kind, "graphics-report.txt"))
                self.assertEqual(graphics["display_driver"], "DD-Turnip_v1.6.0")
                self.assertEqual(graphics["frame_generation"], "Mode(engine=off, multiplier=2, target=0, npu=false)")
                self.assertEqual(graphics["mali_bridge"], "false, in use: false")

    def test_the_session_command_is_kept(self):
        session = launch_info.parse_session(fixture("tile", "session.log"))
        self.assertTrue(session["command"].endswith("7thdroid.sh"))
        self.assertEqual(launch_info.parse_session(fixture("steam", "session.log"))["command"],
                         "steam://rungameid/12097319887991472128")

    def test_missing_or_empty_files_give_nothing(self):
        self.assertEqual(launch_info.parse_device(""), {})
        self.assertEqual(launch_info.parse_session(""), {})
        self.assertEqual(launch_info.parse_graphics(""), {})

    def test_launch_kind_follows_the_session_and_steam_variables(self):
        self.assertEqual(launch_info.launch_kind({"mode": "run"}, {}), "app tile or program")
        self.assertEqual(launch_info.launch_kind({"mode": "lxqt"}, {}), "desktop")
        self.assertEqual(launch_info.launch_kind({"mode": "steam"}, {}), "Steam")
        self.assertEqual(launch_info.launch_kind({"mode": "run"}, {"SteamGameId": "1"}), "Steam")
        self.assertEqual(launch_info.launch_kind({}, {}), "unknown")

    def test_environment_is_allowlisted_and_secrets_are_hidden(self):
        env = {"DROIDDECK_DISPLAY_DRIVER": "DD-Turnip", "SteamGameId": "12", "HOME": "/root",
               "STEAMVIDEOTOKEN": "abc", "DISPLAY": ":1", "PATH": "/bin", "WINEDLLOVERRIDES": "dinput=n,b",
               "DD_WIDTH": "1280", "DD_FEX_URLS": "https://example.com", "SEVENTHDROID_UI": "1 2 3"}
        chosen = launch_info.selected_env(env)
        self.assertEqual(sorted(chosen), ["DD_WIDTH", "DISPLAY", "DROIDDECK_DISPLAY_DRIVER", "STEAMVIDEOTOKEN", "SteamGameId",
                                          "WINEDLLOVERRIDES"])
        self.assertEqual(chosen["STEAMVIDEOTOKEN"], "<hidden>")

    def test_detailed_logs_list_every_variable_but_still_hide_secrets(self):
        env = {"PATH": "/bin", "HOME": "/root", "STEAMVIDEOTOKEN": "abc", "MY_API_KEY": "x"}
        self.assertEqual(launch_info.selected_env(env), {"STEAMVIDEOTOKEN": "<hidden>"})
        everything = launch_info.selected_env(env, everything=True)
        self.assertEqual(sorted(everything), ["HOME", "MY_API_KEY", "PATH", "STEAMVIDEOTOKEN"])
        self.assertEqual(everything["MY_API_KEY"], "<hidden>")
        self.assertEqual(everything["PATH"], "/bin")


class SessionFolderTests(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root, True)

    def session(self, name, start, kind):
        folder = os.path.join(self.root, name)
        shutil.copytree(os.path.join(FIXTURES, kind), folder)
        with open(os.path.join(folder, "events.jsonl"), "w") as f:
            f.write('{"t":%d,"event":"session.created"}\n' % (start * 1000))
        return folder

    def test_the_newest_session_that_began_before_now_is_used(self):
        self.session("2026-12-15-01-desktop", NOW - 500, "desktop")
        self.session("2026-12-15-02-steam", NOW - 100, "steam")
        self.session("2026-12-15-03-later", NOW + 500, "tile")
        info = launch_info.droiddeck_session({"DROIDDECK_LOG_DIR": self.root}, NOW)
        self.assertEqual(info["folder"], "2026-12-15-02-steam")
        self.assertEqual(info["mode"], "steam")
        self.assertEqual(info["app_version"], "0.8.0085 (22)")

    def test_no_session_folder_gives_an_empty_answer(self):
        self.assertEqual(launch_info.droiddeck_session({"DROIDDECK_LOG_DIR": self.root}, NOW), {})


class TomlTests(unittest.TestCase):
    def test_comments_blank_lines_and_whitespace_are_removed(self):
        text = ("# a comment\n\n[section]\n  renderer_backend  =  5   # Vulkan\nname = \"a # b\"  # c\n"
                "show_fps=false\n\n#~~~~\n")
        self.assertEqual(launch_info.reduce_toml(text),
                         ["[section]", "renderer_backend = 5", 'name = "a # b"', "show_fps = false"])


class CollectTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="7thdroid-info-")
        self.addCleanup(self.temporary.cleanup)
        self.compatdata = make_prefix(self.temporary.name, golden_header())
        self.state = os.path.join(self.temporary.name, "state")
        self.dd = os.path.join(self.temporary.name, "dd")
        folder = os.path.join(self.dd, "2026-12-15-01-steam")
        shutil.copytree(os.path.join(FIXTURES, "steam"), folder)
        with open(os.path.join(folder, "events.jsonl"), "w") as f:
            f.write('{"t":%d}\n' % ((NOW - 60) * 1000))
        env = {"XDG_DATA_HOME": os.path.join(self.temporary.name, "data"),
               "XDG_CONFIG_HOME": os.path.join(self.temporary.name, "config"),
               "DROIDDECK_LOG_DIR": self.dd, "SteamGameId": "777", "SteamAppId": "42", "HOME": "/root",
               "SEVENTHDROID_APPIMAGE": "1"}
        patcher = mock.patch.dict(os.environ, env, clear=False)
        patcher.start()
        self.addCleanup(patcher.stop)

    def collect(self, **kw):
        return launch_info.collect(self.compatdata, self.state, env=dict(os.environ), now=NOW, **kw)

    def test_the_report_names_how_the_launch_started_and_the_mods(self):
        data = self.collect(proton="DroidDeck-Proton-11", ffnx_state="current", steam=True)
        self.assertEqual(data["launch"]["kind"], "Steam")
        self.assertTrue(data["launch"]["steam_overlay"])
        self.assertEqual(data["droiddeck"]["folder"], "2026-12-15-01-steam")
        self.assertEqual(data["proton"], "DroidDeck-Proton-11")
        self.assertEqual(data["ffnx"]["state"], "current")
        self.assertTrue(data["mods"]["active"])
        for mod in data["mods"]["active"]:
            self.assertTrue(mod["id"] and "version" in mod)
        self.assertNotIn("zero", "\n".join(launch_info.render_text(data)).lower())
        self.assertEqual([m["load_order"] for m in data["mods"]["active"]],
                         list(range(1, len(data["mods"]["active"]) + 1)))

    def test_text_and_json_carry_the_same_facts(self):
        data = self.collect(proton="P", ffnx_state="current")
        text = "\n".join(launch_info.render_text(data))
        self.assertTrue(text.startswith("Launch details ("))
        self.assertIn("Started from:", text)
        self.assertIn("Proton:", text)
        for mod in data["mods"]["active"]:
            self.assertIn(mod["id"], text)
        path = launch_info.write_json(data, self.state)
        with open(path, encoding="utf-8") as f:
            self.assertEqual(json.load(f)["launch"]["kind"], data["launch"]["kind"])
        self.assertFalse(os.path.exists(path + ".part"))

    def test_detailed_logs_are_said_in_the_report_and_widen_the_environment(self):
        with mock.patch.dict(os.environ, {"MY_PLAIN_VARIABLE": "yes"}):
            normal = self.collect(proton="P", ffnx_state="current")
            detailed = self.collect(proton="P", ffnx_state="current", detailed=True)
        self.assertNotIn("MY_PLAIN_VARIABLE", normal["env"])
        self.assertEqual(detailed["env"]["MY_PLAIN_VARIABLE"], "yes")
        self.assertTrue(detailed["app"]["detailed_logs"])
        text = "\n".join(launch_info.render_text(detailed))
        self.assertIn("every variable", text)
        self.assertNotIn("every variable", "\n".join(launch_info.render_text(normal)))

    def test_a_section_that_cannot_be_read_is_reported_not_raised(self):
        data = launch_info.collect(os.path.join(self.temporary.name, "nothing"), self.state,
                                   env={"DROIDDECK_LOG_DIR": self.dd}, now=NOW)
        self.assertIn("unreadable", data["game"])
        text = "\n".join(launch_info.render_text(data))
        self.assertIn("FF7:", text)
        self.assertIn("settings.xml is missing", text)

    def test_settings_report_marks_what_differs_from_the_defaults(self):
        from manager import prefs
        prefs.Prefs().set("enable_auto_run", True)
        data = self.collect()
        self.assertFalse(data["settings"]["enable_auto_run"]["default"])
        self.assertTrue(data["settings"]["enable_lighting"]["default"])
        lines = launch_info.render_text(data)
        self.assertIn("    enable_auto_run = True  *", lines)
        self.assertIn("    enable_lighting = False", lines)  # every setting is listed, changed or not
        listed = [l for l in lines if l.startswith("    ") and " = " in l and "=" not in l.split(" = ")[0]
                  and l.split(" = ")[0].strip() in data["settings"]]
        self.assertEqual(len(listed), len(data["settings"]))


if __name__ == "__main__":
    unittest.main()

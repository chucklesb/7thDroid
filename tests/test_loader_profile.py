"""Tests for the native loader's profile, alias resolution and the unsupported-mod rules."""

import os
import sys
import tempfile
import unittest
from unittest import mock

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIB = os.path.join(REPO, "lib")
sys.path.insert(0, LIB)
sys.path.insert(0, os.path.join(REPO, "tests"))

import launch  # noqa: E402
from manager import loader, loader_profile, runtime, workshop  # noqa: E402
from manager.runtime import And, ConditionalFolder, Not, Or, ProfileError, RuntimeVar  # noqa: E402
from runtime_fixtures import golden_profile, make_prefix  # noqa: E402

FOLDER_MOD = "d6f7c2a4-6f3b-4e58-9d1a-2b3c4d5e6f70"


def loader_view(profile):
    """What the native profile keeps: the legacy-only fields are dropped."""
    text = runtime.canonical_text(profile).split("\n")
    kept = []
    skip = False
    for line in text:
        stripped = line.strip()
        if stripped.startswith(("load_assemblies:", "load_plugins:")):
            continue
        if stripped.startswith(("load_programs:", "ffnx_config:", "variables:")):
            skip = True
            continue
        if skip and line.startswith("        "):
            continue
        skip = False
        if stripped.startswith("monitor_vars:"):
            continue
        kept.append(line)
    return "\n".join(kept)


class FieldTests(unittest.TestCase):
    def test_escapes_round_trip(self):
        for value in ("", "plain", "a\tb", "line\nbreak", "C:\\data\\textures", "x\\", "\\t",
                      "cr\rlf", "ünï ✓"):
            self.assertEqual(loader_profile.unescape_field(loader_profile.escape_field(value)),
                             value)

    def test_escaped_field_has_no_tab_or_newline(self):
        escaped = loader_profile.escape_field("a\tb\nc\rd")
        self.assertNotIn("\t", escaped)
        self.assertNotIn("\n", escaped)
        self.assertNotIn("\r", escaped)

    def test_bad_escape_is_an_error(self):
        for value in ("\\x", "ends\\"):
            with self.assertRaises(ProfileError):
                loader_profile.unescape_field(value)


class ExpressionTests(unittest.TestCase):
    def round_trip(self, condition):
        text = loader_profile.expression_text(condition)
        self.assertEqual(loader_profile.parse_expression(text), condition, text)
        return text

    def test_the_four_forms(self):
        var = RuntimeVar("Byte:0xDC08EB", "1,2")
        self.assertEqual(self.round_trip(var), "var(Byte:0xDC08EB;1,2)".replace(",", "\\,"))
        self.round_trip(And([var, Not(Or([var, var]))]))

    def test_empty_groups(self):
        self.assertEqual(self.round_trip(And([])), "and()")
        self.assertEqual(self.round_trip(Or([])), "or()")

    def test_special_characters_in_specs_and_values(self):
        self.round_trip(RuntimeVar("FFString:0x1:8", "a|b)(;,\\c"))
        self.round_trip(And([RuntimeVar("", ""), RuntimeVar("x", "")]))

    def test_malformed_expressions(self):
        for text in ("", "and(", "or(var(a;b)", "not()", "not(var(a;b),var(a;b))",
                     "var(a)", "var(a;b", "var(a;b)x", "xor()", "var(a;b(c)", "var(a\\"):
            with self.assertRaises(ProfileError, msg=text):
                loader_profile.parse_expression(text)


class ProfileTextTests(unittest.TestCase):
    def test_golden_round_trip(self):
        golden = golden_profile()
        again = loader_profile.loads(loader_profile.dumps(golden))
        self.assertEqual(loader_view(again), loader_view(golden))

    def test_format(self):
        text = loader_profile.dumps(golden_profile())
        lines = text.split("\n")
        self.assertEqual(lines[0], "7thdroid-profile 1")
        self.assertTrue(text.endswith("\n"))
        self.assertNotIn("\r", text)
        keywords = {line.split("\t")[0] for line in lines[1:] if line}
        self.assertEqual(keywords, {"game", "library", "game-file", "monitor", "mod",
                                    "extra-folder", "conditional-folder", "condition"})
        self.assertIn("condition\tfield\\\\foo.tex\tand(var(Byte:0xDC08EB;1),"
                      "not(var(Byte:0x00BF2CA0;2)))", text)
        self.assertIn("condition\t*\t", text)

    def test_game_files_are_relative(self):
        text = loader_profile.dumps(golden_profile())
        files = [line.split("\t", 1)[1] for line in text.split("\n")
                 if line.startswith("game-file\t")]
        self.assertTrue(files)
        self.assertFalse(any(name.lower().startswith("c:") for name in files))

    def test_log_record(self):
        profile = golden_profile()
        profile.log_file = "C:\\\\game\\log.txt"
        profile.options = 1
        again = loader_profile.loads(loader_profile.dumps(profile))
        self.assertEqual((again.log_file, again.options), ("C:\\\\game\\log.txt", 1))
        profile.options = 0
        again = loader_profile.loads(loader_profile.dumps(profile))
        self.assertEqual((again.log_file, again.options), ("C:\\\\game\\log.txt", 0))
        profile.log_file = None
        self.assertNotIn("log\t", loader_profile.dumps(profile))

    def test_odd_characters_survive(self):
        profile = golden_profile()
        profile.mods[0].base_folder = "C:\\\\mods\\tab\there\\new\nline"
        profile.mods[0].extra_folders = ["a\\b\tc"]
        again = loader_profile.loads(loader_profile.dumps(profile))
        self.assertEqual(again.mods[0].base_folder, profile.mods[0].base_folder)
        self.assertEqual(again.mods[0].extra_folders, ["a\\b\tc"])

    def test_assembly_mods_cannot_be_written(self):
        profile = golden_profile()
        profile.mods[0].name = "Needs Dotnet"
        profile.mods[0].load_assemblies = ["Code.dll"]
        with self.assertRaises(ProfileError) as caught:
            loader_profile.dumps(profile)
        self.assertIn("Needs Dotnet", str(caught.exception))
        self.assertIn(".NET", str(caught.exception))

    def test_reader_rejects_bad_files(self):
        good = loader_profile.dumps(golden_profile())
        cases = {
            "version": good.replace("7thdroid-profile 1", "7thdroid-profile 2", 1),
            "empty": "",
            "no final newline": good[:-1],
            "crlf": good.replace("\n", "\r\n"),
            "unknown record": good + "bogus\tx\n",
            "no game": good.replace("game\t", "game-x\t", 1),
            "two games": good + "game\tC:\\\\x\n",
            "extra arity": good + "monitor\ta\tb\n",
            "folder before mod": "7thdroid-profile 1\ngame\tC:\\\\g\nlibrary\tC:\\\\l\n"
                                 "extra-folder\tx\n",
            "condition before folder": "7thdroid-profile 1\ngame\tC:\\\\g\nlibrary\tC:\\\\l\n"
                                       "mod\tC:\\\\m\ncondition\t*\tand()\n",
            "bad condition": "7thdroid-profile 1\ngame\tC:\\\\g\nlibrary\tC:\\\\l\nmod\tC:\\\\m\n"
                             "conditional-folder\tf\ncondition\t*\tnope\n",
            "bad flag": "7thdroid-profile 1\nlog\tx\t2\ngame\tC:\\\\g\nlibrary\tC:\\\\l\n",
        }
        for name, text in cases.items():
            with self.assertRaises(ProfileError, msg=name):
                loader_profile.loads(text)

    def test_reader_names_the_line(self):
        with self.assertRaises(ProfileError) as caught:
            loader_profile.loads("7thdroid-profile 1\ngame\tC:\\\\g\nlibrary\tC:\\\\l\nwhat\n")
        self.assertIn("line 4", str(caught.exception))

    def test_write_and_delete(self):
        with tempfile.TemporaryDirectory() as folder:
            path = loader_profile.write(golden_profile(), folder)
            self.assertEqual(os.path.basename(path), ".7thdroid-profile")
            self.assertEqual(loader_view(loader_profile.read(path)),
                             loader_view(golden_profile()))
            self.assertEqual(os.listdir(folder), [".7thdroid-profile"])
            loader_profile.delete(folder)
            self.assertEqual(os.listdir(folder), [])
            loader_profile.delete(folder)


class ShopTests(unittest.TestCase):
    """Builder and activation rules against the golden fixture prefix."""

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="7thdroid-loader-")
        self.addCleanup(self.temporary.cleanup)
        self.golden = golden_profile()
        self.compatdata = make_prefix(self.temporary.name, self.golden)
        self.drive_c = os.path.join(self.compatdata, "pfx", "drive_c")
        self.mod_xml = os.path.join(self.drive_c, "7thdroid-m2-mods", "M2 Golden Folder",
                                    "mod.xml")
        self.native = mock.patch.dict(os.environ, {"SEVENTHDROID_LOADER": "native"})

    def shop(self):
        return workshop.Workshop(self.compatdata).load()

    def edit_mod(self, old, new):
        with open(self.mod_xml, encoding="utf-8") as f:
            text = f.read()
        self.assertIn(old, text)
        with open(self.mod_xml, "w", encoding="utf-8") as f:
            f.write(text.replace(old, new, 1))

    # -- both builders agree -----------------------------------------------------------

    def test_builders_agree_without_aliases(self):
        shop = self.shop()
        legacy = runtime.build_runtime_profile(shop)
        native = runtime.build_runtime_profile(shop, resolve_aliases=True)
        self.assertEqual(runtime.canonical_text(native), runtime.canonical_text(legacy))
        reread = loader_profile.loads(loader_profile.dumps(native))
        self.assertEqual(loader_view(reread), loader_view(self.golden))

    def test_native_profile_keeps_mods_folders_and_conditions(self):
        reread = loader_profile.loads(loader_profile.dumps(
            runtime.build_runtime_profile(self.shop(), resolve_aliases=True)))
        self.assertEqual(len(reread.mods), 2)
        folder = reread.mods[0]
        self.assertEqual(folder.extra_folders, ["always"])
        self.assertEqual([c.folder for c in folder.conditionals], ["conditional"])
        self.assertEqual(sorted(folder.conditionals[0].conditions),
                         ["", "field\\bar.tex", "field\\foo.tex"])
        self.assertIsInstance(folder.conditionals[0].conditions["field\\foo.tex"], And)

    # -- aliases -----------------------------------------------------------------------

    def alias_mod(self):
        self.edit_mod('<Or ApplyTo="">\n      <RuntimeVar Var="Byte:0xDC08EB" Values="1" />',
                      '<Or ApplyTo="">\n      <RuntimeVar Var="Time" Values="1" />\n'
                      '      <RuntimeVar Var="fieldid" Values="1..5" />\n'
                      '      <RuntimeVar Var="Mine" Values="3" />\n'
                      '      <RuntimeVar Var="Unknown" Values="4" />')
        self.edit_mod('<Variable Name="Time">byte:0xDC08EB</Variable>',
                      '<Variable Name="Time">byte:0xDC08EB</Variable>\n'
                      '  <Variable Name="Mine">Int:0xDC091C:0x1</Variable>')

    def test_aliases_are_resolved_for_the_native_loader(self):
        self.alias_mod()
        profile = runtime.build_runtime_profile(self.shop(), resolve_aliases=True)
        condition = profile.mods[0].conditionals[0].conditions[""]
        self.assertEqual([(c.var, c.values) for c in condition.children], [
            ("byte:0xDC08EB", "1"),          # the mod's own entry replaces the base Time
            ("Short:0xCC15D0", "1..5"),      # the base table, matched without regard to case
            ("Int:0xDC091C:0x1", "3"),       # another entry of the mod's own
            ("Unknown", "4"),                # not an alias: kept as written
        ])

    def test_aliases_stay_untouched_for_the_legacy_profile(self):
        self.alias_mod()
        profile = runtime.build_runtime_profile(self.shop())
        condition = profile.mods[0].conditionals[0].conditions[""]
        self.assertEqual([c.var for c in condition.children],
                         ["Time", "fieldid", "Mine", "Unknown"])

    def test_aliases_come_from_every_installed_mod(self):
        self.alias_mod()
        other = os.path.join(self.drive_c, "7thdroid-m2-mods", "M2 Golden Folder", "mod.xml")
        profile = self.shop().load_profile()
        profile.items[0].active = False   # defining mod no longer active, still installed
        profile = runtime.build_runtime_profile(self.shop(), profile, resolve_aliases=True)
        self.assertEqual(len(profile.mods), 1)
        self.assertTrue(os.path.isfile(other))

    def test_base_table(self):
        table = runtime.read_base_variables()
        self.assertEqual(len(table), 76)
        self.assertEqual(table["time"], "Byte:0xDC08EB")
        self.assertEqual(table["keyitem_phs"], "Int:0xDC0920:0x100")

    # -- LoadAssembly ------------------------------------------------------------------

    def declare_assembly(self):
        self.edit_mod("</ModInfo>", "  <LoadAssembly>Code.dll</LoadAssembly>\n</ModInfo>")

    def test_launch_refuses_an_assembly_mod_naming_it(self):
        self.declare_assembly()
        with mock.patch.dict(os.environ, {"SEVENTHDROID_LOADER": "native"}):
            with self.assertRaises(launch.LaunchError) as caught:
                launch.prepare(self.shop())
        self.assertIn("M2 Golden Folder", str(caught.exception))
        self.assertIn("Code.dll", str(caught.exception))
        self.assertFalse(os.path.exists(os.path.join(
            self.drive_c, "7thdroid-m2-game", ".7thdroid-profile")))

    def test_launch_with_the_legacy_loader_still_accepts_it(self):
        self.declare_assembly()
        with mock.patch.dict(os.environ, {"SEVENTHDROID_LOADER": "legacy"}):
            profile, _ = launch.prepare(self.shop())
        self.assertEqual(profile.mods[0].load_assemblies, ["Code.dll"])

    def test_assembly_in_an_inactive_folder_is_not_refused(self):
        self.edit_mod("</ModInfo>", '  <ModFolder Folder="never">'
                      "<ActiveWhen><GameLanguage>fr</GameLanguage></ActiveWhen></ModFolder>\n"
                      "  <LoadAssembly>never\\Code.dll</LoadAssembly>\n</ModInfo>")
        with mock.patch.dict(os.environ, {"SEVENTHDROID_LOADER": "native"}):
            profile, _ = launch.prepare(self.shop(), dry_run=True)
        self.assertEqual(profile.mods[0].load_assemblies, [])

    def test_activation_is_refused(self):
        self.declare_assembly()
        with self.native:
            shop = self.shop()
            shop.set_mod_active(FOLDER_MOD, False)
            with self.assertRaises(workshop.WorkshopError) as caught:
                shop.set_mod_active(FOLDER_MOD, True)
            self.assertIn(".NET", str(caught.exception))
            self.assertIn("M2 Golden Folder", str(caught.exception))
            self.assertFalse(shop.load_profile().get(FOLDER_MOD).active)
            self.assertIn("Code.dll", shop.mod_unsupported(FOLDER_MOD))

    def test_activation_with_the_legacy_loader_is_allowed(self):
        self.declare_assembly()
        with mock.patch.dict(os.environ, {"SEVENTHDROID_LOADER": "legacy"}):
            shop = self.shop()
            shop.set_mod_active(FOLDER_MOD, False)
            shop.set_mod_active(FOLDER_MOD, True)
            self.assertEqual(shop.mod_unsupported(FOLDER_MOD), "")

    def test_a_native_library_mod_is_not_refused(self):
        self.edit_mod("</ModInfo>", "  <LoadLibrary>Jobs.dll</LoadLibrary>\n</ModInfo>")
        with self.native:
            shop = self.shop()
            shop.set_mod_active(FOLDER_MOD, False)
            shop.set_mod_active(FOLDER_MOD, True)
            self.assertEqual(shop.mod_unsupported(FOLDER_MOD), "")

    # -- LoadPrograms ------------------------------------------------------------------

    PROGRAMS = ("  <LoadPrograms><ProgramInfo><PathToProgram>helper.exe</PathToProgram>"
                "</ProgramInfo></LoadPrograms>\n</ModInfo>")

    def test_activation_warns_about_programs(self):
        self.edit_mod("</ModInfo>", self.PROGRAMS)
        shop = self.shop()
        shop.set_mod_active(FOLDER_MOD, False)
        warnings = shop.set_mod_active(FOLDER_MOD, True)
        self.assertTrue(shop.load_profile().get(FOLDER_MOD).active)
        self.assertTrue(any("helper programs" in line and "M2 Golden Folder" in line
                            for line in warnings), warnings)

    def test_launch_warns_about_programs_and_still_starts(self):
        self.edit_mod("</ModInfo>", self.PROGRAMS)
        profile, _ = launch.prepare(self.shop(), dry_run=True)
        lines = launch.program_warnings(profile)
        self.assertEqual(len(lines), 1)
        self.assertIn("M2 Golden Folder", lines[0])
        self.assertIn("does not start", lines[0])
        self.assertEqual(launch.program_warnings(None), [])

    def test_no_programs_no_warning(self):
        profile, _ = launch.prepare(self.shop(), dry_run=True)
        self.assertEqual(launch.program_warnings(profile), [])

    # -- launch ------------------------------------------------------------------------

    def test_native_prepare_copies_one_dll_and_writes_the_profile(self):
        dll = os.path.join(self.temporary.name, "built-dinput.dll")
        with open(dll, "wb") as f:
            f.write(b"MZ native")
        game = os.path.join(self.drive_c, "7thdroid-m2-game")
        with mock.patch.dict(os.environ, {"SEVENTHDROID_LOADER": "native",
                                          "SEVENTHDROID_LOADER_DLL": dll}):
            profile, folder = launch.prepare(self.shop())
            self.assertEqual(folder, game)
            self.assertEqual(len(profile.mods), 2)
            names = set(os.listdir(game))
            for old in ("AppWrapper.dll", "nethost.dll", "AppProxy.dll", ".7thWrapperProfile"):
                self.assertNotIn(old, names)
            self.assertIn("dinput.dll", names)
            with open(os.path.join(game, "dinput.dll"), "rb") as f:
                self.assertEqual(f.read(), b"MZ native")
            reread = loader_profile.read(os.path.join(game, ".7thdroid-profile"))
            self.assertEqual(len(reread.mods), 2)
            launch.cleanup(game)
            self.assertFalse(os.path.exists(os.path.join(game, "dinput.dll")))
            self.assertFalse(os.path.exists(os.path.join(game, ".7thdroid-profile")))

    def test_native_prepare_replaces_a_legacy_install(self):
        dll = os.path.join(self.temporary.name, "built-dinput.dll")
        with open(dll, "wb") as f:
            f.write(b"MZ native")
        with mock.patch.dict(os.environ, {"SEVENTHDROID_LOADER": "legacy"}):
            _, game = launch.prepare(self.shop())
        self.assertTrue(os.path.exists(os.path.join(game, "AppWrapper.dll")))
        with mock.patch.dict(os.environ, {"SEVENTHDROID_LOADER": "native",
                                          "SEVENTHDROID_LOADER_DLL": dll}):
            launch.prepare(self.shop())
        self.assertFalse(os.path.exists(os.path.join(game, "AppWrapper.dll")))
        self.assertFalse(os.path.exists(os.path.join(game, ".7thWrapperProfile")))

    def test_native_prepare_needs_the_built_dll(self):
        missing = os.path.join(self.temporary.name, "none.dll")
        with mock.patch.dict(os.environ, {"SEVENTHDROID_LOADER": "native",
                                          "SEVENTHDROID_LOADER_DLL": missing}):
            with self.assertRaises(launch.LaunchError) as caught:
                launch.prepare(self.shop())
        self.assertIn(missing, str(caught.exception))

    def test_native_dry_run_and_vanilla_write_nothing(self):
        game = os.path.join(self.drive_c, "7thdroid-m2-game")
        with mock.patch.dict(os.environ, {"SEVENTHDROID_LOADER": "native",
                                          "SEVENTHDROID_LOADER_DLL": "/nonexistent"}):
            launch.prepare(self.shop(), dry_run=True)
            profile, _ = launch.prepare(self.shop(), vanilla=True)
        self.assertIsNone(profile)
        self.assertFalse(os.path.exists(os.path.join(game, ".7thdroid-profile")))
        self.assertFalse(os.path.exists(os.path.join(game, "dinput.dll")))

    def test_native_is_the_default_and_legacy_stays_selectable(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("SEVENTHDROID_LOADER", None)
            self.assertEqual(loader.mode(), "native")
        with mock.patch.dict(os.environ, {"SEVENTHDROID_LOADER": "bogus"}):
            self.assertEqual(loader.mode(), "native")
        with mock.patch.dict(os.environ, {"SEVENTHDROID_LOADER": " Legacy "}):
            self.assertEqual(loader.mode(), "legacy")


if __name__ == "__main__":
    unittest.main()

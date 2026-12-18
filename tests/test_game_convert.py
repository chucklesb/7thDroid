"""Tests for converting a French/German/Spanish 1998 install to English file names."""

import contextlib
import hashlib
import io
import os
import sys
import tempfile
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIB = os.path.join(REPO, "lib")
sys.path.insert(0, LIB)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from manager import game_install, lgp  # noqa: E402
from test_game_install import install_folder, write  # noqa: E402

# The English Fort Condor textures bundled with 7thDroid.
BUNDLED_GAME_DATA = os.path.join(REPO, "assets", "game-data")
BUNDLED_TEXTURES = {
    "ehelp_pal.tga": "b484f8426db41b2973177477fea5572ee51b5886a5e73355a624d0892a7f41ad",
    "ehelp1_pal.tga": "7fa0a4af0db362e4712bf02f78b48bebc4b0ab57c152bbe17edb078ffa200a4a",
}


def language_files(folder, language):
    prefix, suffix, suffix2 = game_install.LANGUAGE_PARTS[language]
    write(os.path.join(folder, "data", "field", prefix + "flevel.lgp"), b"field")
    write(os.path.join(folder, "data", "cd", "cr_" + suffix + ".lgp"), b"cr")
    write(os.path.join(folder, "data", "menu", "menu_" + suffix + ".lgp"), b"menu")
    write(os.path.join(folder, "data", "wm", "world_" + suffix + ".lgp"), b"wm")
    write(os.path.join(folder, "data", "minigame", prefix + "chocobo.lgp"), b"chocobo")
    write(os.path.join(folder, "data", "minigame", "high-" + suffix2 + ".lgp"), b"high")
    lgp.write(os.path.join(folder, "data", "cd", "disc_" + suffix + ".lgp"), [
        (prefix + "disk1_a.tex", b"disk"),
        (prefix + "_over_a.tex", b"over"),
        (prefix + "aeris_a.tex", b"not in 7th Heaven's rename list"),
        ("keep.tex", b"keep"),
    ])
    lgp.write(os.path.join(folder, "data", "minigame", prefix + "condor.lgp"), [
        (prefix + "help.tim", b"help"),
        ("fa.p", b"unprefixed model"),
        (prefix + "aa.p", b"prefixed model"),
    ])
    lgp.write(os.path.join(folder, "data", "minigame", "snowboard-" + suffix2 + ".lgp"), [
        (prefix + "a.tex", b"snow"),
        ("for_gs.tmd", b"model"),
    ])
    lgp.write(os.path.join(folder, "data", "minigame", prefix + "sub.lgp"), [
        (prefix + "hud.tex", b"hud"),
        ("font.tex", b"font"),
    ])


class ConvertTest(unittest.TestCase):
    def test_french_install_is_converted(self):
        with tempfile.TemporaryDirectory() as d:
            game = install_folder(os.path.join(d, "game"))
            language_files(game, "fr")
            self.assertEqual(game_install.detect_language(game), "fr")
            converted = game_install.convert_to_english(game)
            self.assertGreaterEqual(len(converted), 10)
            data = os.path.join(game, "data")
            for relative in ("cd/cr_us.lgp", "menu/menu_us.lgp", "wm/world_us.lgp",
                             "field/flevel.lgp", "minigame/chocobo.lgp",
                             "minigame/high-us.lgp"):
                self.assertTrue(os.path.isfile(os.path.join(data, *relative.split("/"))),
                                relative)
            denied = {entry.name: entry.data for entry in
                      lgp.read(os.path.join(data, "cd", "disc_us.lgp"))}
            self.assertEqual(denied, {"disk1_a.tex": b"disk", "e_over_a.tex": b"over",
                                      "faeris_a.tex": b"not in 7th Heaven's rename list",
                                      "keep.tex": b"keep"})
            self.assertEqual({entry.name: entry.data for entry in
                              lgp.read(os.path.join(data, "minigame", "condor.lgp"))},
                             {"ehelp.tim": b"help", "fa.p": b"unprefixed model",
                              "faa.p": b"prefixed model"})
            self.assertEqual({entry.name: entry.data for entry in
                              lgp.read(os.path.join(data, "minigame", "snowboard-us.lgp"))},
                             {"ea_k.tex": b"snow", "for_gs.tmd": b"model"})
            self.assertEqual({entry.name: entry.data for entry in
                              lgp.read(os.path.join(data, "minigame", "sub.lgp"))},
                             {"hud.tex": b"hud", "font.tex": b"font"})
            # The language originals stay in place.
            self.assertTrue(os.path.isfile(os.path.join(data, "field", "fflevel.lgp")))

    def test_german_and_spanish_names_use_their_own_suffixes(self):
        for language, expected in (("de", "high-us.lgp"), ("es", "high-us.lgp")):
            with tempfile.TemporaryDirectory() as d:
                game = install_folder(os.path.join(d, "game"))
                language_files(game, language)
                game_install.convert_to_english(game)
                self.assertTrue(os.path.isfile(os.path.join(game, "data", "minigame",
                                                             expected)))
                names = [entry.name for entry in
                         lgp.read(os.path.join(game, "data", "minigame", "snowboard-us.lgp"))]
                self.assertEqual(sorted(names), ["ea_k.tex", "for_gs.tmd"])

    def test_condor_overlay_files_are_renamed_too(self):
        with tempfile.TemporaryDirectory() as d:
            game = install_folder(os.path.join(d, "game"))
            language_files(game, "fr")
            resources = os.path.join(d, "Languages")
            write(os.path.join(resources, "Condor_Tran", "fmes00.tex"), b"palette")
            write(os.path.join(resources, "Condor_Tran", "extra.tga"), b"extra")
            game_install.convert_to_english(game, resources_dir=resources)
            entries = {entry.name: entry.data for entry in
                       lgp.read(os.path.join(game, "data", "minigame", "condor.lgp"))}
            self.assertEqual(entries["emes00.tex"], b"palette")
            self.assertEqual(entries["extra.tga"], b"extra")
            self.assertNotIn("fmes00.tex", entries)

    def test_bundled_condor_textures_are_added_to_converted_installs(self):
        for language in ("fr", "de", "es"):
            with self.subTest(language=language), tempfile.TemporaryDirectory() as d:
                game = install_folder(os.path.join(d, "game"))
                language_files(game, language)
                game_install.convert_to_english(game, resources_dir=BUNDLED_GAME_DATA)
                names = {entry.name for entry in
                         lgp.read(os.path.join(game, "data", "minigame", "condor.lgp"))}
                self.assertTrue(set(BUNDLED_TEXTURES) <= names, names)

    def test_bundled_condor_textures_can_be_added_after_assembly(self):
        with tempfile.TemporaryDirectory() as d:
            game = install_folder(os.path.join(d, "game"))
            language_files(game, "de")
            game_install.convert_to_english(game)
            self.assertTrue(game_install.translate_condor(game, BUNDLED_GAME_DATA))
            entries = {entry.name: bytes(entry.data) for entry in
                       lgp.read(os.path.join(game, "data", "minigame", "condor.lgp"))}
            for name in BUNDLED_TEXTURES:
                with open(os.path.join(BUNDLED_GAME_DATA, "Condor_Tran", name), "rb") as f:
                    self.assertEqual(entries[name], f.read())

    def test_missing_condor_textures_are_reported(self):
        with tempfile.TemporaryDirectory() as d:
            game = install_folder(os.path.join(d, "game"))
            language_files(game, "fr")
            resources = os.path.join(d, "empty")
            os.makedirs(resources)
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                game_install.convert_to_english(game, resources_dir=resources)
            self.assertIn("Fort Condor textures are missing", err.getvalue())
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                self.assertFalse(game_install.translate_condor(game, resources))
            self.assertIn("Fort Condor textures are missing", err.getvalue())

    def test_bundled_condor_textures_match_their_checksums(self):
        for name, digest in BUNDLED_TEXTURES.items():
            with open(os.path.join(BUNDLED_GAME_DATA, "Condor_Tran", name), "rb") as f:
                self.assertEqual(hashlib.sha256(f.read()).hexdigest(), digest)

    def test_install_from_discs_converts_a_french_source(self):
        with tempfile.TemporaryDirectory() as d:
            source = install_folder(os.path.join(d, "install"))
            language_files(source, "fr")
            target = os.path.join(d, "target")
            report = game_install.install_from_discs(target, source, [])
            self.assertEqual(report["language"], "fr")
            self.assertGreaterEqual(report["converted"], 10)
            self.assertTrue(os.path.isfile(os.path.join(target, "data", "cd", "disc_us.lgp")))
            self.assertEqual(report["required"], 17)


if __name__ == "__main__":
    unittest.main()

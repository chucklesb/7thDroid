"""Tests for assembling a 1998 PC install from the Install Disc and play discs."""

import contextlib
import hashlib
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIB = os.path.join(REPO, "lib")
sys.path.insert(0, LIB)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from manager import binpatch, game_install, lgp  # noqa: E402
from test_disc import make_iso  # noqa: E402


def write(path, data=b"data"):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(data)
    return path


def sha1(data):
    return hashlib.sha1(data).hexdigest()


def patch_folder(root, pairs):
    """A patch table that turns each (file, original, patched) into its patched bytes."""
    entries = []
    for number, (name, original, patched) in enumerate(pairs):
        patch_name = "%d.bd" % number
        write(os.path.join(root, patch_name), binpatch.make(original, patched))
        entries.append({"file": name, "from": sha1(original), "to": sha1(patched),
                        "patch": patch_name, "note": "test"})
    write(os.path.join(root, "manifest.json"), json.dumps({"patches": entries}).encode())
    return root


def install_folder(root, language=None):
    write(os.path.join(root, "ff7.exe"), b"stock exe")
    write(os.path.join(root, "FF7Config.exe"), b"stock config")
    write(os.path.join(root, "cloudres.bmp"), b"bmp")
    for relative in game_install.REQUIRED_FILES:
        write(os.path.join(root, *relative.split("/")), b"required " + relative.encode())
    if language:
        write(os.path.join(root, "data", "field", language + "flevel.lgp"), b"language")
    return root


def play_folder(root):
    write(os.path.join(root, "ff7", "movies", "ending2.avi"), b"ending")
    write(os.path.join(root, "ff7", "movies", "bike.avi"), b"bike")
    return root


class InstallTest(unittest.TestCase):
    def test_assembles_a_clean_install_and_keeps_the_stock_executables(self):
        with tempfile.TemporaryDirectory() as d:
            source = install_folder(os.path.join(d, "install"))
            play = play_folder(os.path.join(d, "disc3"))
            patches = patch_folder(os.path.join(d, "patches"), [
                ("ff7.exe", b"stock exe", b"patched exe"),
                ("FF7Config.exe", b"stock config", b"patched config")])
            target = os.path.join(d, "games", "FINAL FANTASY VII")
            report = game_install.install_from_discs(target, source, [play], patches)
            self.assertEqual(report["patched"], ["ff7.exe", "FF7Config.exe"])
            self.assertIn("bike.avi", report["movies"])
            self.assertIn("ending2.avi", report["movies"])
            self.assertNotIn("bike.avi", report["missing_movies"])  # 103 others are missing
            with open(os.path.join(target, "ff7.exe"), "rb") as f:
                self.assertEqual(f.read(), b"patched exe")
            with open(os.path.join(target, "FF7Config.exe"), "rb") as f:
                self.assertEqual(f.read(), b"patched config")
            backup = os.path.join(report["backup"], "ff7.exe")
            with open(backup, "rb") as f:
                self.assertEqual(f.read(), b"stock exe")
            self.assertTrue(os.path.isdir(os.path.join(target, "direct", "world")))
            self.assertTrue(os.path.isdir(os.path.join(target, "mods", "Textures")))
            self.assertTrue(os.path.isfile(os.path.join(target, "data", "movies", "bike.avi")))

    def test_an_unknown_executable_is_left_as_it_is(self):
        with tempfile.TemporaryDirectory() as d:
            source = install_folder(os.path.join(d, "install"))
            patches = patch_folder(os.path.join(d, "patches"), [
                ("ff7.exe", b"another build", b"patched exe")])
            target = os.path.join(d, "target")
            report = game_install.install_from_discs(target, source, [], patches)
            self.assertEqual(report["patched"], [])
            self.assertEqual(report["unpatched"], ["ff7.exe", "FF7Config.exe"])
            with open(os.path.join(target, "ff7.exe"), "rb") as f:
                self.assertEqual(f.read(), b"stock exe")

    def test_patching_an_installed_game_keeps_the_originals_and_is_repeatable(self):
        with tempfile.TemporaryDirectory() as d:
            patches = patch_folder(os.path.join(d, "patches"), [
                ("ff7.exe", b"stock exe", b"patched exe"),
                ("FF7Config.exe", b"stock config", b"patched config")])
            game = os.path.join(d, "game")
            write(os.path.join(game, "ff7.exe"), b"stock exe")
            write(os.path.join(game, "FF7config.exe"), b"stock config")  # the case differs
            backup = os.path.join(d, "backup")
            report = game_install.apply_english_patch(game, patches, backup)
            self.assertEqual(report["patched"], ["ff7.exe", "FF7Config.exe"])
            with open(os.path.join(game, "ff7.exe"), "rb") as f:
                self.assertEqual(f.read(), b"patched exe")
            with open(os.path.join(game, "FF7config.exe"), "rb") as f:
                self.assertEqual(f.read(), b"patched config")
            with open(os.path.join(backup, "ff7.exe"), "rb") as f:
                self.assertEqual(f.read(), b"stock exe")
            again = game_install.apply_english_patch(game, patches, backup)
            self.assertEqual(again, {"patched": [], "current": ["ff7.exe", "FF7Config.exe"],
                                     "unknown": []})

    def test_a_patch_that_does_not_give_its_hash_changes_nothing(self):
        with tempfile.TemporaryDirectory() as d:
            patches = patch_folder(os.path.join(d, "patches"), [
                ("ff7.exe", b"stock exe", b"patched exe")])
            write(os.path.join(patches, "0.bd"), binpatch.make(b"stock exe", b"something else"))
            game = os.path.join(d, "game")
            write(os.path.join(game, "ff7.exe"), b"stock exe")
            with self.assertRaises(game_install.GameInstallError):
                game_install.apply_english_patch(game, patches)
            with open(os.path.join(game, "ff7.exe"), "rb") as f:
                self.assertEqual(f.read(), b"stock exe")

    def test_battle_files_in_a_language_folder_are_put_in_place(self):
        with tempfile.TemporaryDirectory() as d:
            source = install_folder(os.path.join(d, "install"))
            moved = os.path.join(source, "data", "lang-fr", "battle", "camdat0.bin")
            os.makedirs(os.path.dirname(moved), exist_ok=True)
            os.rename(os.path.join(source, "data", "battle", "camdat0.bin"), moved)
            target = os.path.join(d, "target")
            game_install.install_from_discs(target, source, [])
            self.assertTrue(os.path.isfile(os.path.join(target, "data", "battle",
                                                        "camdat0.bin")))

    def test_language_movies_in_the_install_are_copied(self):
        with tempfile.TemporaryDirectory() as d:
            source = install_folder(os.path.join(d, "install"))
            write(os.path.join(source, "data", "lang-fr", "movies", "ending2.avi"), b"fin")
            target = os.path.join(d, "target")
            report = game_install.install_from_discs(target, source, [])
            self.assertIn("ending2.avi", report["movies"])
            with open(os.path.join(target, "data", "movies", "ending2.avi"), "rb") as f:
                self.assertEqual(f.read(), b"fin")

    def test_non_english_install_is_converted(self):
        with tempfile.TemporaryDirectory() as d:
            source = install_folder(os.path.join(d, "install"), language="f")
            target = os.path.join(d, "target")
            report = game_install.install_from_discs(target, source, [])
            self.assertEqual(report["language"], "fr")
            self.assertGreaterEqual(report["converted"], 1)
            self.assertTrue(os.path.isfile(os.path.join(target, "data", "field", "flevel.lgp")))

    def test_disc_names_in_mixed_case_are_found(self):
        # The German disc spells GCHOCOBO.lgp and KERNEL2.bin in mixed case.
        with tempfile.TemporaryDirectory() as d:
            source = install_folder(os.path.join(d, "install"), language="g")
            minigame = os.path.join(source, "data", "minigame")
            write(os.path.join(minigame, "GCHOCOBO.lgp"), b"german chocobo")
            os.rename(os.path.join(source, "data", "kernel", "kernel2.bin"),
                      os.path.join(source, "data", "kernel", "KERNEL2.bin"))
            target = os.path.join(d, "target")
            report = game_install.install_from_discs(target, source, [])
            self.assertEqual(report["language"], "de")
            with open(os.path.join(target, "data", "minigame", "chocobo.lgp"), "rb") as f:
                self.assertEqual(f.read(), b"german chocobo")

    def test_language_is_found_when_its_field_archive_is_capitalised(self):
        # The Spanish disc spells Sflevel.lgp and SCHOCOBO.lgp with a capital.
        with tempfile.TemporaryDirectory() as d:
            source = install_folder(os.path.join(d, "install"), language="s")
            os.rename(os.path.join(source, "data", "field", "sflevel.lgp"),
                      os.path.join(source, "data", "field", "Sflevel.lgp"))
            write(os.path.join(source, "data", "minigame", "SCHOCOBO.lgp"), b"spanish chocobo")
            target = os.path.join(d, "target")
            report = game_install.install_from_discs(target, source, [])
            self.assertEqual(report["language"], "es")
            self.assertTrue(os.path.isfile(os.path.join(target, "data", "field", "flevel.lgp")))
            with open(os.path.join(target, "data", "minigame", "chocobo.lgp"), "rb") as f:
                self.assertEqual(f.read(), b"spanish chocobo")

    def test_condor_graphics_can_be_added_after_assembly(self):
        with tempfile.TemporaryDirectory() as d:
            source = install_folder(os.path.join(d, "install"), language="f")
            condor = os.path.join(source, "data", "minigame", "fcondor.lgp")
            os.makedirs(os.path.dirname(condor), exist_ok=True)
            lgp.write(condor, [lgp.Entry("help.tim", b"french")])
            target = os.path.join(d, "target")
            game_install.install_from_discs(target, source, [])
            resources = os.path.join(d, "Languages")
            self.assertFalse(game_install.translate_condor(target, resources))
            write(os.path.join(resources, "Condor_Tran", "help.tim"), b"english")
            self.assertTrue(game_install.translate_condor(target, resources))
            entries = lgp.read(os.path.join(target, "data", "minigame", "condor.lgp"))
            self.assertEqual([bytes(entry.data) for entry in entries], [b"english"])

    def test_non_empty_target_is_refused(self):
        with tempfile.TemporaryDirectory() as d:
            source = install_folder(os.path.join(d, "install"))
            target = os.path.join(d, "target")
            write(os.path.join(target, "keep.txt"), b"keep")
            with self.assertRaises(game_install.GameInstallError):
                game_install.install_from_discs(target, source, [])
            self.assertTrue(os.path.isfile(os.path.join(target, "keep.txt")))

    def test_missing_required_file_removes_the_partial_install(self):
        with tempfile.TemporaryDirectory() as d:
            source = install_folder(os.path.join(d, "install"))
            os.unlink(os.path.join(source, "data", "field", "char.lgp"))
            target = os.path.join(d, "target")
            with self.assertRaises(game_install.GameInstallError) as caught:
                game_install.install_from_discs(target, source, [])
            self.assertIn("char.lgp", str(caught.exception))
            self.assertFalse(os.path.exists(target))

    def test_detects_discs_by_volume_label(self):
        with tempfile.TemporaryDirectory() as d:
            make_iso(os.path.join(d, "install.iso"), label="ff7install")
            make_iso(os.path.join(d, "disc1.iso"), label="FF7DISC1")
            make_iso(os.path.join(d, "disc2.iso"), label="FF7DISC2")
            make_iso(os.path.join(d, "disc3.iso"), label="FF7DISC3")
            found = game_install.find_discs(d)
            self.assertTrue(found["install"].endswith("install.iso"))
            self.assertEqual([os.path.basename(path) for path in found["play"]],
                             ["disc1.iso", "disc2.iso", "disc3.iso"])
            self.assertEqual(found["unknown"], [])
            self.assertEqual(found["missing"], [])

    def test_one_disc_image_finds_the_others_beside_it(self):
        with tempfile.TemporaryDirectory() as d:
            make_iso(os.path.join(d, "install.iso"), label="FF7INSTALL")
            make_iso(os.path.join(d, "disc1.iso"), label="FF7DISC1")
            make_iso(os.path.join(d, "disc2.iso"), label="FF7DISC2")
            make_iso(os.path.join(d, "disc3.iso"), label="FF7DISC3")
            found = game_install.find_discs(os.path.join(d, "disc2.iso"))
            self.assertTrue(found["install"].endswith("install.iso"))
            self.assertEqual([os.path.basename(path) for path in found["play"]],
                             ["disc1.iso", "disc2.iso", "disc3.iso"])
            self.assertEqual(found["missing"], [])

    def test_a_cue_brings_its_bin_but_counts_as_one_disc(self):
        from test_disc import make_bin_and_cue
        with tempfile.TemporaryDirectory() as d:
            cue, _bin = make_bin_and_cue(d, label="FF7DISC1")
            make_iso(os.path.join(d, "install.iso"), label="FF7INSTALL")
            found = game_install.find_discs(cue)
            self.assertEqual([os.path.basename(path) for path in found["play"]],
                             [os.path.basename(cue)])
            self.assertEqual(found["missing"], ["FF7DISC2", "FF7DISC3"])

    def test_toc_and_mds_sheets_bring_their_data_files(self):
        from test_disc import make_mds, make_toc
        with tempfile.TemporaryDirectory() as d:
            toc, _bin = make_toc(d, label="FF7DISC1", stem="disc1")
            make_mds(d, label="FF7DISC2", stem="disc2")
            make_mds(d, label="FF7DISC3", stem="disc3")
            make_mds(d, label="FF7INSTALL", stem="install")
            found = game_install.find_discs(toc)
            self.assertTrue(found["install"].endswith("install.mds"))
            self.assertEqual([os.path.basename(path) for path in found["play"]],
                             ["disc1.toc", "disc2.mds", "disc3.mds"])
            self.assertEqual(found["missing"], [])

    def test_the_missing_discs_are_named(self):
        with tempfile.TemporaryDirectory() as d:
            make_iso(os.path.join(d, "install.iso"), label="FF7INSTALL")
            make_iso(os.path.join(d, "disc1.iso"), label="FF7DISC1")
            found = game_install.find_discs(os.path.join(d, "disc1.iso"))
            self.assertEqual(found["missing"], ["FF7DISC2", "FF7DISC3"])

    def test_the_missing_install_disc_is_named(self):
        with tempfile.TemporaryDirectory() as d:
            for number in (1, 2, 3):
                make_iso(os.path.join(d, "disc%d.iso" % number),
                         label="FF7DISC%d" % number)
            found = game_install.find_discs(os.path.join(d, "disc2.iso"))
            self.assertEqual(found["missing"], ["FF7INSTALL"])


class DiscCheckPatchTest(unittest.TestCase):
    def test_patches_a_known_disc_check_once_and_leaves_unknown_files_alone(self):
        old = bytes.fromhex("a138059a00")
        new = bytes.fromhex("b801000000")
        with tempfile.TemporaryDirectory() as d:
            path = write(os.path.join(d, "ff7.exe"), b"head" + old + b"tail")
            with open(path, "rb") as f:
                data = f.read()
            sha = sha1(data)
            result_sha = sha1(data.replace(old, new))
            with mock.patch.dict(game_install.DISC_CHECK, {sha: old}, clear=True), \
                    mock.patch.dict(game_install.DISC_CHECK_RESULT, {sha: result_sha}, clear=True):
                self.assertEqual(game_install.apply_disc_check_patch(d), "patched")
                with open(path, "rb") as f:
                    self.assertEqual(f.read(), data.replace(old, new))
                self.assertEqual(game_install.apply_disc_check_patch(d), "current")
            with open(path, "wb") as f:
                f.write(b"not a known build")
            self.assertEqual(game_install.apply_disc_check_patch(d), "unknown")

    def test_a_no_cd_patched_file_is_current_for_the_1_02_patch(self):
        with tempfile.TemporaryDirectory() as d:
            path = write(os.path.join(d, "ff7.exe"), b"already patched")
            with open(path, "rb") as f:
                sha = sha1(f.read())
            with mock.patch.dict(game_install.DISC_CHECK_RESULT, {"unused": sha}, clear=True):
                report = game_install.apply_english_patch(d)
            self.assertEqual(report["current"], ["ff7.exe"])
            self.assertEqual(report["patched"], [])


class CompleteCheckTest(unittest.TestCase):
    """check tells a finished 1998 install from a folder a cancelled run left half written."""

    def check(self, target):
        with contextlib.redirect_stdout(io.StringIO()):
            return game_install.main(["check", "--target", target])

    def test_only_a_full_install_is_complete(self):
        with tempfile.TemporaryDirectory() as d:
            target = os.path.join(d, "game")
            self.assertEqual(self.check(target), 1)
            install_folder(target)
            self.assertEqual(self.check(target), 0)
            os.unlink(os.path.join(target, *game_install.REQUIRED_FILES[0].split("/")))
            self.assertEqual(self.check(target), 1)


if __name__ == "__main__":
    unittest.main()

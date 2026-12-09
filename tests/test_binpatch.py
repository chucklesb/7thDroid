"""Tests for the binary diff that makes the 1.02 executables, and for the diffs 7thDroid ships."""

import json
import os
import random
import sys
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, "lib"))

from manager import binpatch  # noqa: E402

PATCHES = os.path.join(REPO, "assets", "patches")


def program(seed, size=60000):
    """Bytes with some structure, standing in for an executable."""
    rng = random.Random(seed)
    words = [bytes(rng.randrange(256) for _ in range(rng.randrange(6, 40))) for _ in range(300)]
    out = bytearray()
    while len(out) < size:
        out += rng.choice(words)
    return bytes(out[:size])


class RoundTripTests(unittest.TestCase):
    def check(self, old, new):
        patch = binpatch.make(old, new)
        self.assertEqual(binpatch.apply(old, patch), new)
        return patch

    def test_identical_files(self):
        old = program(1)
        patch = self.check(old, old)
        self.assertLess(len(patch), 2000)

    def test_inserted_and_changed_bytes_that_shift_the_rest(self):
        old = program(2)
        new = old[:10000] + b"inserted code" * 50 + old[10000:30000] + b"\x01\x02\x03\x04" + old[30004:]
        patch = self.check(old, new)
        self.assertLess(len(patch), len(new) // 10)

    def test_call_targets_that_changed_all_over(self):
        old = bytearray(program(3))
        new = bytearray(old)
        for offset in range(500, len(new) - 8, 211):
            new[offset:offset + 4] = bytes((new[offset] ^ 0x55, 1, 2, 3))
        self.check(bytes(old), bytes(new))

    def test_a_completely_different_file(self):
        self.check(program(4, 5000), program(5, 7000))

    def test_empty_and_tiny_files(self):
        self.check(b"", b"")
        self.check(b"", b"new")
        self.check(b"old", b"")
        self.check(b"stock exe", b"patched exe")


class RefusalTests(unittest.TestCase):
    def setUp(self):
        self.old = program(6)
        self.new = self.old[:100] + b"changed" + self.old[107:]
        self.patch = binpatch.make(self.old, self.new)

    def test_another_original_is_refused(self):
        other = bytearray(self.old)
        other[5] ^= 1
        with self.assertRaises(binpatch.PatchError):
            binpatch.apply(bytes(other), self.patch)
        with self.assertRaises(binpatch.PatchError):
            binpatch.apply(self.old[:-1], self.patch)

    def test_a_damaged_patch_is_refused(self):
        for cut in (3, 20, len(self.patch) - 5):
            with self.assertRaises(binpatch.PatchError):
                binpatch.apply(self.old, self.patch[:cut])
        damaged = bytearray(self.patch)
        damaged[-30] ^= 0xFF
        with self.assertRaises(binpatch.PatchError):
            binpatch.apply(self.old, bytes(damaged))

    def test_a_patch_that_gives_the_wrong_file_is_refused(self):
        wrong = bytearray(self.patch)
        header = binpatch.HEADER.size
        wrong[header - 5] ^= 1  # the new file's recorded hash
        with self.assertRaises(binpatch.PatchError):
            binpatch.apply(self.old, bytes(wrong))

    def test_something_that_is_not_a_patch(self):
        with self.assertRaises(binpatch.PatchError):
            binpatch.apply(self.old, b"not a patch at all, not even close, really not")


class ShippedPatchTests(unittest.TestCase):
    """The table in assets/patches agrees with the diffs beside it."""

    def setUp(self):
        with open(os.path.join(PATCHES, "manifest.json"), encoding="utf-8") as f:
            self.entries = json.load(f)["patches"]

    def test_every_entry_names_a_patch_with_the_same_hashes(self):
        self.assertTrue(self.entries)
        for entry in self.entries:
            with open(os.path.join(PATCHES, entry["patch"]), "rb") as f:
                old_sha, new_sha = binpatch.expected_hashes(f.read())
            self.assertEqual((old_sha, new_sha), (entry["from"], entry["to"]), entry["patch"])

    def test_the_us_original_leads_to_the_1_02_files(self):
        targets = {(e["file"], e["from"]): e["to"] for e in self.entries}
        self.assertEqual(targets[("ff7.exe", "4eecaf14f30e8b0cc87b88c943f1119b567452d7")],
                         "141822081b3f24ea70be35d59449e0ca098881e3")
        self.assertEqual(targets[("FF7Config.exe", "3f643aab7e11228460426e62e1a6ac06b915faf6")],
                         "9a04444d25d10c0962a60391f7fe1d0565beb0a1")

    def test_no_patch_starts_from_a_patched_file(self):
        results = {entry["to"] for entry in self.entries}
        self.assertFalse(results & {entry["from"] for entry in self.entries})


if __name__ == "__main__":
    unittest.main()

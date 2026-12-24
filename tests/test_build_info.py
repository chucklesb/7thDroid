"""Tests for the short build label shown in the window header."""

import os
import sys
import tempfile
import unittest
from unittest import mock

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIB = os.path.join(REPO, "lib")
sys.path.insert(0, LIB)

import build_info  # noqa: E402


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


class BuildInfoTest(unittest.TestCase):
    def test_version_and_baked_commit(self):
        with tempfile.TemporaryDirectory() as d, \
                mock.patch.dict(os.environ, {"SEVENTHDROID_BUILD_COMMIT": ""}):
            write(os.path.join(d, "VERSION"), "1.2.3\n")
            write(os.path.join(d, "BUILD_COMMIT"), "abc1234-dirty\n")
            self.assertEqual(build_info.version_text(d), "v1.2.3+abc1234-dirty")

    def test_git_head_is_shortened(self):
        with tempfile.TemporaryDirectory() as d, \
                mock.patch.dict(os.environ, {"SEVENTHDROID_BUILD_COMMIT": ""}):
            write(os.path.join(d, "VERSION"), "1.2.3\n")
            write(os.path.join(d, ".git", "HEAD"), "ref: refs/heads/main\n")
            write(os.path.join(d, ".git", "refs", "heads", "main"),
                  "abcdef0123456789\n")
            self.assertEqual(build_info.version_text(d), "v1.2.3+abcdef0")

    def test_version_only(self):
        with tempfile.TemporaryDirectory() as d, \
                mock.patch.dict(os.environ, {"SEVENTHDROID_BUILD_COMMIT": ""}):
            write(os.path.join(d, "VERSION"), "1.2.3\n")
            self.assertEqual(build_info.version_text(d), "v1.2.3")

    def test_nothing_available(self):
        with tempfile.TemporaryDirectory() as d, \
                mock.patch.dict(os.environ, {"SEVENTHDROID_BUILD_COMMIT": ""}):
            self.assertEqual(build_info.version_text(d), "")

    def test_only_a_release_without_a_dash_is_stable(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertFalse(build_info.is_stable_release(d))
            write(os.path.join(d, "VERSION"), "1.2.3\n")
            self.assertTrue(build_info.is_stable_release(d))
            write(os.path.join(d, "VERSION"), "1.2.3-beta.1\n")
            self.assertFalse(build_info.is_stable_release(d))
            write(os.path.join(d, "VERSION"), "1.2.3\n")
            write(os.path.join(d, ".git", "HEAD"), "abc\n")
            self.assertFalse(build_info.is_stable_release(d))

    def test_a_canary_is_a_pre_release_version(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertFalse(build_info.is_canary(d))
            for version, canary in (("0.3.0", False), ("0.3.0-beta.5", True)):
                with open(os.path.join(d, "VERSION"), "w", encoding="utf-8") as f:
                    f.write(version + "\n")
                self.assertEqual(build_info.is_canary(d), canary)


if __name__ == "__main__":
    unittest.main()

"""Tests for packaging/release-notes.py, against a temporary repository shaped like the real one.

The real history: normal releases are tagged on `master`, and each pre-release on a `canary` branch
that is rebuilt from `master` for the next one, so earlier pre-release tags are not ancestors.
"""
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(REPO, "packaging", "release-notes.py")

spec = importlib.util.spec_from_file_location("release_notes", SCRIPT)
release_notes = importlib.util.module_from_spec(spec)
spec.loader.exec_module(release_notes)

GIT_ENV = {
    "GIT_AUTHOR_NAME": "Test", "GIT_AUTHOR_EMAIL": "test@example.invalid",
    "GIT_COMMITTER_NAME": "Test", "GIT_COMMITTER_EMAIL": "test@example.invalid",
    "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1",
}

CHANGELOG = """# Changelog

## [0.3.0] - 2026-12-31

### Added

- Everything since 0.2.0.

## [0.2.0] - 2026-11-11

### Added

- The 0.2.0 changes.

[0.3.0]: https://example.invalid/compare/v0.2.0...v0.3.0
[0.2.0]: https://example.invalid/releases/tag/v0.2.0
"""


class ReleaseNotesTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.repo = self.tmp.name
        self.git("init", "-q", "-b", "master")
        with open(os.path.join(self.repo, "CHANGELOG.md"), "w", encoding="utf-8") as f:
            f.write(CHANGELOG)
        self.commit("chore: start")
        # A 0.2.0 beta on a canary branch that master never merges.
        self.git("switch", "-q", "-c", "canary")
        self.commit("Version 0.2.0-beta.1 for a testing pre-release")
        self.git("tag", "v0.2.0-beta.1")
        self.git("switch", "-q", "master")
        self.commit("app: the 0.2.0 work")
        self.git("tag", "v0.2.0")
        self.commit("ui: first change after 0.2.0")
        self.commit("launch: second change after 0.2.0")

    def tearDown(self):
        self.tmp.cleanup()

    def git(self, *args):
        env = dict(os.environ, **GIT_ENV)
        return subprocess.run(["git", "-C", self.repo, *args], check=True, capture_output=True,
                              text=True, env=env).stdout

    def commit(self, subject):
        self.git("commit", "-q", "--allow-empty", "-m", subject)

    def cut_beta(self, version):
        """Rebuild canary from master, commit the VERSION bump, and tag it."""
        self.git("switch", "-q", "-C", "canary", "master")
        self.commit("release: %s" % version)
        self.git("tag", "v%s" % version)

    def notes(self, version, prerelease, ref="canary", **kwargs):
        return release_notes.notes(version, prerelease, ref, self.repo, **kwargs)

    def test_semver_precedence(self):
        key = release_notes.semver_key
        self.assertLess(key("v0.2.0-beta.6"), key("v0.2.0"))
        self.assertLess(key("v0.2.0"), key("v0.3.0-beta.1"))
        self.assertLess(key("v0.3.0-beta.2"), key("v0.3.0-beta.10"))
        self.assertLess(key("v0.3.0-beta.1"), key("v0.3.0"))
        self.assertLess(key("v1.0.0-1"), key("v1.0.0-alpha"))
        self.assertIsNone(key("latest"))

    def test_first_beta_lists_everything_since_the_last_release(self):
        self.cut_beta("0.3.0-beta.1")
        text = self.notes("0.3.0-beta.1", True)
        self.assertIn("## Changes since v0.2.0\n", text)
        self.assertIn("- ui: first change after 0.2.0\n", text)
        self.assertIn("- launch: second change after 0.2.0\n", text)
        self.assertNotIn("the 0.2.0 work", text)
        self.assertNotIn("release: ", text)
        self.assertIn("built from `canary`", text)

    def test_next_beta_starts_at_the_previous_beta_even_when_it_is_not_an_ancestor(self):
        self.cut_beta("0.3.0-beta.1")
        self.git("switch", "-q", "master")
        self.commit("launch: a fix found in beta.1")
        self.cut_beta("0.3.0-beta.2")
        self.assertNotEqual(
            subprocess.run(["git", "-C", self.repo, "merge-base", "--is-ancestor",
                            "v0.3.0-beta.1", "HEAD"]).returncode, 0)
        text = self.notes("0.3.0-beta.2", True)
        self.assertIn("## Changes since v0.3.0-beta.1\n", text)
        self.assertIn("- launch: a fix found in beta.1\n", text)
        self.assertNotIn("first change after 0.2.0", text)
        self.assertNotIn("release: ", text)

    def test_a_tag_push_never_uses_its_own_tag(self):
        self.cut_beta("0.3.0-beta.1")
        self.assertEqual(release_notes.previous_tag(self.repo, "0.3.0-beta.1"), "v0.2.0")
        self.assertEqual(release_notes.previous_tag(self.repo, "v0.3.0-beta.1"), "v0.2.0")

    def test_a_release_with_no_earlier_tag_lists_every_commit(self):
        self.assertIsNone(release_notes.previous_tag(self.repo, "0.1.0-beta.1"))
        text = self.notes("0.1.0-beta.1", True)
        self.assertIn("## Changes\n", text)
        self.assertIn("- chore: start\n", text)

    def test_normal_release_uses_its_changelog_section(self):
        text = self.notes("0.3.0", False, ref="master")
        self.assertIn("## [0.3.0] - 2026-12-31\n\n### Added\n\n- Everything since 0.2.0.\n", text)
        self.assertNotIn("0.2.0 changes", text)
        self.assertNotIn("## Changes", text)
        self.assertIn("**Desktop > Add an app > GitHub**", text)
        self.assertNotIn("pre-release", text)

    def test_normal_release_without_a_section_stops(self):
        with self.assertRaises(SystemExit):
            self.notes("0.4.0", False, ref="master")

    def test_bundled_ffnx_line(self):
        path = os.path.join(self.repo, "FFNx-version.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"tag": "1.25.2", "version": "1.25.2.0", "source": "https://example.invalid/1.25.2",
                       "patch_source": "https://example.invalid/patches"}, f)
        text = self.notes("0.3.0", False, ref="master", ffnx=path)
        self.assertTrue(text.endswith(
            "\n\nBundled FFNx: 1.25.2.0 (upstream 1.25.2 with 7thDroid's patches, GPL-3.0, "
            "source: https://example.invalid/1.25.2, patches: https://example.invalid/patches)\n"))
        self.assertNotIn("Bundled FFNx", self.notes("0.3.0", False, ref="master",
                                                    ffnx=path + ".missing"))

    def test_command_line(self):
        self.cut_beta("0.3.0-beta.1")
        out = subprocess.run(
            [sys.executable, SCRIPT, "--version", "0.3.0-beta.1", "--prerelease", "true",
             "--ref", "canary", "--repo", self.repo], check=True, capture_output=True,
            text=True).stdout
        self.assertTrue(out.startswith("**7thDroid is experimental software"))
        self.assertIn("## Changes since v0.2.0", out)


if __name__ == "__main__":
    unittest.main()

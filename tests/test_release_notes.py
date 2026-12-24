"""Tests for packaging/release-notes.py."""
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

CHANGELOG = """# Changelog

## [0.3.0] - 2026-12-31

### New

- Everything since 0.2.0.

## [0.3.0-beta.1] - 2026-12-10

### Fixed

- The beta's fix, which is
  wrapped.
- Another fix.

## [0.2.0] - 2026-11-11

- The 0.2.0 changes.

[0.3.0]: https://example.invalid/compare/v0.2.0...v0.3.0
[0.3.0-beta.1]: https://example.invalid/compare/v0.2.0...v0.3.0-beta.1
"""


class ReleaseNotesTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = tmp.name
        with open(os.path.join(self.repo, "CHANGELOG.md"), "w", encoding="utf-8") as f:
            f.write(CHANGELOG)

    def notes(self, version, prerelease, ref="canary", **kwargs):
        return release_notes.notes(version, prerelease, ref, self.repo, **kwargs)

    def test_a_pre_release_uses_its_own_section(self):
        text = self.notes("0.3.0-beta.1", True)
        self.assertIn("built from `canary`", text)
        self.assertTrue(text.endswith(
            "\n\n### Fixed\n\n- The beta's fix, which is wrapped.\n- Another fix.\n\n[All changes in detail]"
            "(https://example.invalid/compare/v0.2.0...v0.3.0-beta.1) (for developers)\n"))
        self.assertNotIn("Everything since", text)
        self.assertNotIn("0.2.0 changes", text)

    def test_a_normal_release_does_not_take_its_betas_section(self):
        text = self.notes("0.3.0", False, ref="master")
        self.assertIn("### New\n\n- Everything since 0.2.0.\n", text)
        self.assertIn("compare/v0.2.0...v0.3.0)", text)
        self.assertNotIn("beta", text)
        self.assertIn("**Desktop > Add an app > GitHub**", text)
        self.assertNotIn("pre-release", text)

    def test_the_last_section_stops_at_the_links(self):
        self.assertTrue(self.notes("0.2.0", False).endswith("\n\n- The 0.2.0 changes.\n"))

    def test_a_release_without_a_section_stops(self):
        for version, prerelease in (("0.4.0", False), ("0.3.0-beta.2", True)):
            with self.assertRaises(SystemExit):
                self.notes(version, prerelease)

    def test_bundled_ffnx_line(self):
        path = os.path.join(self.repo, "FFNx-version.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"tag": "1.25.2", "source": "https://example.invalid/1.25.2"}, f)
        text = self.notes("0.3.0", False, ref="master", ffnx=path)
        self.assertTrue(text.endswith(
            "\n\nBundled FFNx: 1.25.2 (upstream's release, GPL-3.0, source: https://example.invalid/1.25.2)\n"))
        self.assertNotIn("Bundled FFNx", self.notes("0.3.0", False, ref="master",
                                                    ffnx=path + ".missing"))

    def test_command_line(self):
        out = subprocess.run(
            [sys.executable, SCRIPT, "--version", "0.3.0-beta.1", "--prerelease", "true",
             "--ref", "canary", "--repo", self.repo], check=True, capture_output=True,
            text=True).stdout
        self.assertTrue(out.startswith("**7thDroid is experimental software"))
        self.assertIn("- The beta's fix, which is wrapped.", out)


if __name__ == "__main__":
    unittest.main()

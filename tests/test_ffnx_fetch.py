"""Tests for packaging/fetch-ffnx.py against a local API and tiny release zips."""
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
import zipfile

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(REPO, "packaging", "fetch-ffnx.py")
TAG = "1.25.2"
COMMIT = "0adf0b32b00b4e4d2e2b882e9716accff7f0e13c"
VARIANTS = ("FFNx-FF7_1998", "FFNx-Steam")
DRIVERS = ("FFNx.dll", "AF3DN.P")


def sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def make_zip(path, driver):
    with zipfile.ZipFile(path, "w") as z:
        z.writestr(driver, b"same driver")
        z.writestr("FFNx_steam_api.dll", b"api")
        z.writestr("FFNx.toml", b"renderer_backend = 0\n")
        z.writestr("COPYING.TXT", b"GPL")
        z.writestr("FFNx.pdb", b"debug symbols")
        z.writestr("AF4DN.P", b"FF8 driver")
        z.writestr("shaders/a.bin", b"shader")


def run(*args, **env):
    full = dict(os.environ, **env)
    for name in ("FFNX_DIR", "FFNX_API", "GITHUB_TOKEN"):
        if name not in env:
            full.pop(name, None)
    return subprocess.run([sys.executable, "-I", SCRIPT] + list(args),
                          capture_output=True, text=True, env=full)


class FetchTest(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.TemporaryDirectory()
        self.addCleanup(self.root.cleanup)
        self.api = os.path.join(self.root.name, "api")
        self.dest = os.path.join(self.root.name, "bundle")
        os.makedirs(os.path.join(self.api, "releases"))
        os.makedirs(os.path.join(self.api, "commits"))
        for variant, driver in zip(VARIANTS, DRIVERS):
            make_zip(self.zip_path(variant), driver)
        self.release = {"tag_name": TAG, "draft": False, "prerelease": False}
        self.publish()

    def zip_path(self, variant):
        return os.path.join(self.root.name, "%s-v%s.0.zip" % (variant, TAG))

    def write(self, name, data):
        with open(os.path.join(self.api, *name.split("/")), "w", encoding="utf-8") as f:
            json.dump(data, f)

    def publish(self):
        """The API's answer for the zips as they are now."""
        self.release["assets"] = [{"name": os.path.basename(self.zip_path(variant)),
                                   "digest": "sha256:" + sha256(self.zip_path(variant)),
                                   "browser_download_url": "file://" + self.zip_path(variant)}
                                  for variant in VARIANTS]
        self.write("releases/latest", self.release)
        self.write("commits/" + TAG, {"sha": COMMIT})

    def fetch(self):
        return run("--dest", self.dest, FFNX_API="file://" + self.api)

    def assert_refused(self, reason):
        result = self.fetch()
        self.assertEqual(result.returncode, 1)
        self.assertIn(reason, result.stderr)
        self.assertFalse(os.path.exists(self.dest))
        self.assertFalse(os.path.exists(self.dest + ".new"))

    def test_extracts_both_variants_without_the_pdb_and_the_ff8_driver(self):
        result = self.fetch()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Prepared FFNx " + TAG, result.stdout)
        for variant, driver in zip(VARIANTS, DRIVERS):
            folder = os.path.join(self.dest, variant)
            self.assertEqual(sorted(os.listdir(folder)),
                             sorted([driver, "COPYING.TXT", "FFNx.toml", "FFNx_steam_api.dll", "shaders"]))
            self.assertTrue(os.path.isfile(os.path.join(folder, "shaders", "a.bin")))

    def test_metadata_records_the_release_and_the_source(self):
        self.assertEqual(self.fetch().returncode, 0)
        with open(os.path.join(self.dest, "version.json"), encoding="utf-8") as f:
            version = json.load(f)
        self.assertEqual((version["tag"], version["version"]), (TAG, TAG + ".0"))
        self.assertEqual(version["upstream_commit"], COMMIT)
        self.assertEqual({v: a["sha256"] for v, a in version["assets"].items()},
                         {v: sha256(self.zip_path(v)) for v in VARIANTS})
        with open(os.path.join(self.dest, "NOTICE.txt"), encoding="utf-8") as f:
            notice = f.read()
        for text in ("/tree/" + TAG, COMMIT, "FFNx.pdb", "AF4DN.P", "GNU General Public", "unmodified"):
            self.assertIn(text, notice)

    def test_a_rerun_replaces_the_bundle(self):
        self.assertEqual(self.fetch().returncode, 0)
        self.assertEqual(self.fetch().returncode, 0)
        self.assertFalse(os.path.exists(self.dest + ".new"))
        self.assertFalse(os.path.exists(self.dest + ".old"))

    def test_prerelease_is_refused(self):
        self.release["prerelease"] = True
        self.publish()
        self.assert_refused("pre-release")

    def test_a_tag_that_is_not_x_y_z_is_refused(self):
        self.release["tag_name"] = "1.25.2-rc1"
        self.publish()
        self.assert_refused("not X.Y.Z")

    def test_an_unreadable_api_fails(self):
        self.api = os.path.join(self.root.name, "nowhere")
        self.assert_refused("could not read")

    def test_a_missing_package_is_refused(self):
        self.release["assets"].pop()
        self.write("releases/latest", self.release)
        self.assert_refused("has no FFNx-Steam-")

    def test_a_checksum_mismatch_is_refused(self):
        self.release["assets"][1]["digest"] = "sha256:" + "0" * 64
        self.write("releases/latest", self.release)
        self.assert_refused("does not have the SHA-256")

    def test_a_package_without_a_checksum_is_refused(self):
        self.release["assets"][0]["digest"] = None
        self.write("releases/latest", self.release)
        self.assert_refused("publishes no SHA-256")

    def test_a_failed_fetch_keeps_the_bundle_there_is(self):
        self.assertEqual(self.fetch().returncode, 0)
        self.release["assets"][1]["digest"] = "sha256:" + "0" * 64
        self.write("releases/latest", self.release)
        self.assertEqual(self.fetch().returncode, 1)
        self.assertEqual(run("--offline", "--dest", self.dest).returncode, 0)

    def test_unsafe_entry_is_refused(self):
        with zipfile.ZipFile(self.zip_path("FFNx-FF7_1998"), "a") as z:
            z.writestr("../escaped", b"x")
        self.publish()
        self.assert_refused("unsafe entry")
        self.assertFalse(os.path.exists(os.path.join(self.root.name, "escaped")))

    def test_offline_uses_a_complete_tree(self):
        self.assertEqual(self.fetch().returncode, 0)
        result = run("--offline", "--dest", self.dest)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Using cached FFNx " + TAG, result.stdout)
        result = run("--offline", "--dest", os.path.join(self.root.name, "empty"))
        self.assertEqual(result.returncode, 1)
        self.assertIn("not a complete", result.stderr)

    def test_offline_refuses_an_old_patched_tree(self):
        self.assertEqual(self.fetch().returncode, 0)
        path = os.path.join(self.dest, "version.json")
        with open(path, encoding="utf-8") as f:
            version = json.load(f)
        version["patched"] = True
        with open(path, "w", encoding="utf-8") as f:
            json.dump(version, f)
        self.assertEqual(run("--offline", "--dest", self.dest).returncode, 1)


if __name__ == "__main__":
    unittest.main()

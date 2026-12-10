"""Tests for packaging/fetch-ffnx.py, against a local release and tiny zip fixtures."""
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
VARIANTS = ("FFNx-FF7_1998", "FFNx-Steam")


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
        z.writestr("shaders/a.bin", b"shader")


class FetchFfnxTest(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.TemporaryDirectory()
        self.api = os.path.join(self.root.name, "api")
        self.dest = os.path.join(self.root.name, "bundle")
        self.assets = os.path.join(self.root.name, "assets")
        os.makedirs(os.path.join(self.api, "releases", "tags"))
        os.makedirs(self.assets)
        zips = {}
        for variant, driver in zip(VARIANTS, ("FFNx.dll", "AF3DN.P")):
            path = os.path.join(self.assets, "%s-v%s.0.zip" % (variant, TAG))
            make_zip(path, driver)
            zips[variant] = path
        self.release = {
            "tag_name": TAG,
            "draft": False,
            "prerelease": False,
            "published_at": "2026-11-07T16:34:19Z",
            "html_url": "https://example.invalid/FFNx/releases/tag/" + TAG,
            "assets": [],
        }
        for variant, path in zips.items():
            self.release["assets"].append({
                "name": os.path.basename(path),
                "size": os.path.getsize(path),
                "digest": "sha256:" + sha256(path),
                "browser_download_url": "file://" + path,
            })
        self.write_release("latest", self.release)
        self.write_release(os.path.join("tags", TAG), self.release)

    def tearDown(self):
        self.root.cleanup()

    def write_release(self, name, data):
        path = os.path.join(self.api, "releases", name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f)

    def run_tool(self, *args):
        env = dict(os.environ, FFNX_API="file://" + self.api)
        env.pop("FFNX_TAG", None)
        env.pop("GITHUB_TOKEN", None)
        return subprocess.run([sys.executable, "-I", SCRIPT, "--dest", self.dest] + list(args),
                              capture_output=True, text=True, env=env)

    def test_fetches_both_variants_without_the_pdb(self):
        result = self.run_tool()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Prepared FFNx " + TAG, result.stdout)
        for variant, driver in zip(VARIANTS, ("FFNx.dll", "AF3DN.P")):
            folder = os.path.join(self.dest, variant)
            self.assertTrue(os.path.isfile(os.path.join(folder, driver)))
            self.assertTrue(os.path.isfile(os.path.join(folder, "FFNx_steam_api.dll")))
            self.assertTrue(os.path.isfile(os.path.join(folder, "shaders", "a.bin")))
            self.assertFalse(os.path.exists(os.path.join(folder, "FFNx.pdb")))
        with open(os.path.join(self.dest, "version.json"), encoding="utf-8") as f:
            version = json.load(f)
        self.assertEqual(version["tag"], TAG)
        self.assertEqual(version["omitted"], ["FFNx.pdb"])
        self.assertEqual(set(version["assets"]), set(VARIANTS))
        with open(os.path.join(self.dest, "NOTICE.txt"), encoding="utf-8") as f:
            notice = f.read()
        self.assertIn(TAG, notice)
        self.assertIn("FFNx.pdb", notice)

    def test_same_tag_is_reused(self):
        self.assertEqual(self.run_tool().returncode, 0)
        for path in (self.assets,):
            for name in os.listdir(path):
                os.remove(os.path.join(path, name))
        result = self.run_tool()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("already", result.stdout)

    def test_digest_mismatch_is_refused(self):
        self.release["assets"][0]["digest"] = "sha256:" + "0" * 64
        self.write_release("latest", self.release)
        result = self.run_tool()
        self.assertEqual(result.returncode, 1)
        self.assertIn("SHA-256", result.stderr)
        self.assertFalse(os.path.exists(self.dest))

    def test_prerelease_is_refused(self):
        self.release["prerelease"] = True
        self.write_release("latest", self.release)
        result = self.run_tool()
        self.assertEqual(result.returncode, 1)
        self.assertIn("pre-release", result.stderr)
        self.assertFalse(os.path.exists(self.dest))

    def test_unsafe_entry_is_refused(self):
        path = os.path.join(self.assets, "FFNx-FF7_1998-v%s.0.zip" % TAG)
        with zipfile.ZipFile(path, "w") as z:
            z.writestr("FFNx.dll", b"driver")
            z.writestr("FFNx_steam_api.dll", b"api")
            z.writestr("FFNx.toml", b"x")
            z.writestr("COPYING.TXT", b"x")
            z.writestr("../escaped", b"x")
        self.release["assets"][0]["digest"] = "sha256:" + sha256(path)
        self.write_release("latest", self.release)
        result = self.run_tool()
        self.assertEqual(result.returncode, 1)
        self.assertIn("unsafe entry", result.stderr)
        self.assertFalse(os.path.exists(os.path.join(self.root.name, "escaped")))

    def test_pinned_tag(self):
        result = self.run_tool("--tag", TAG)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Prepared FFNx " + TAG, result.stdout)

    def test_offline_uses_a_complete_tree(self):
        self.assertEqual(self.run_tool().returncode, 0)
        result = self.run_tool("--offline")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Using cached FFNx " + TAG, result.stdout)
        empty = os.path.join(self.root.name, "empty")
        result = subprocess.run([sys.executable, "-I", SCRIPT, "--dest", empty, "--offline"],
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 1)
        self.assertIn("not a complete", result.stderr)


if __name__ == "__main__":
    unittest.main()

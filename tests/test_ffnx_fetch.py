"""Tests for packaging/fetch-ffnx.py: --resolve against a local API, --from-build against tiny zips."""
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
        z.writestr("shaders/a.bin", b"shader")


def run(*args, **env):
    full = dict(os.environ, **env)
    for name in ("FFNX_DIR", "FFNX_API", "GITHUB_TOKEN", "GITHUB_SHA", "GITHUB_REPOSITORY"):
        if name not in env:
            full.pop(name, None)
    return subprocess.run([sys.executable, "-I", SCRIPT] + list(args),
                          capture_output=True, text=True, env=full)


class ResolveTest(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.TemporaryDirectory()
        self.api = os.path.join(self.root.name, "api")
        os.makedirs(os.path.join(self.api, "releases"))
        os.makedirs(os.path.join(self.api, "commits"))
        self.release = {"tag_name": TAG, "draft": False, "prerelease": False}
        self.write("releases/latest", self.release)
        self.write("commits/" + TAG, {"sha": COMMIT})

    def tearDown(self):
        self.root.cleanup()

    def write(self, name, data):
        with open(os.path.join(self.api, *name.split("/")), "w", encoding="utf-8") as f:
            json.dump(data, f)

    def resolve(self):
        return run("--resolve", FFNX_API="file://" + self.api)

    def test_prints_tag_and_commit(self):
        result = self.resolve()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.split(), ["tag=" + TAG, "commit=" + COMMIT])

    def test_prerelease_is_refused(self):
        self.release["prerelease"] = True
        self.write("releases/latest", self.release)
        result = self.resolve()
        self.assertEqual(result.returncode, 1)
        self.assertIn("pre-release", result.stderr)

    def test_a_tag_that_is_not_x_y_z_is_refused(self):
        self.release["tag_name"] = "1.25.2-rc1"
        self.write("releases/latest", self.release)
        result = self.resolve()
        self.assertEqual(result.returncode, 1)
        self.assertIn("not X.Y.Z", result.stderr)

    def test_an_unreadable_api_fails(self):
        result = run("--resolve", FFNX_API="file://" + os.path.join(self.root.name, "nowhere"))
        self.assertEqual(result.returncode, 1)
        self.assertIn("could not read", result.stderr)


class FromBuildTest(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.TemporaryDirectory()
        self.build = os.path.join(self.root.name, "build")
        self.dest = os.path.join(self.root.name, "bundle")
        os.makedirs(self.build)
        for variant, driver in zip(VARIANTS, DRIVERS):
            make_zip(self.zip_path(variant), driver)
        self.info = {
            "tag": TAG,
            "version": TAG + ".0",
            "upstream_commit": COMMIT,
            "vcpkg_baseline": "9eec002df1cd109f8f104cd966a763daf9751489",
            "patches": [{"name": "0001-overlay-in-windowed-mode.patch", "sha256": "ab" * 32}],
            "msvc": "14.50.0",
        }
        self.write_build()

    def tearDown(self):
        self.root.cleanup()

    def zip_path(self, variant):
        return os.path.join(self.build, "%s-v%s.0.zip" % (variant, TAG))

    def write_build(self, sums=True):
        with open(os.path.join(self.build, "build.json"), "w", encoding="utf-8") as f:
            json.dump(self.info, f)
        if sums:
            with open(os.path.join(self.build, "SHA256SUMS"), "w", encoding="utf-8") as f:
                for variant in VARIANTS:
                    f.write("%s  %s\n" % (sha256(self.zip_path(variant)),
                                          os.path.basename(self.zip_path(variant))))

    def from_build(self, *extra):
        return run("--from-build", self.build, "--dest", self.dest, "--commit", "c0ffee", *extra,
                   GITHUB_REPOSITORY="owner/7thDroid")

    def test_extracts_both_variants_without_the_pdb(self):
        result = self.from_build()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Prepared FFNx " + TAG, result.stdout)
        for variant, driver in zip(VARIANTS, DRIVERS):
            folder = os.path.join(self.dest, variant)
            self.assertTrue(os.path.isfile(os.path.join(folder, driver)))
            self.assertTrue(os.path.isfile(os.path.join(folder, "FFNx_steam_api.dll")))
            self.assertTrue(os.path.isfile(os.path.join(folder, "shaders", "a.bin")))
            self.assertFalse(os.path.exists(os.path.join(folder, "FFNx.pdb")))

    def test_metadata_records_the_patches_and_the_source(self):
        self.assertEqual(self.from_build().returncode, 0)
        with open(os.path.join(self.dest, "version.json"), encoding="utf-8") as f:
            version = json.load(f)
        self.assertEqual(version["tag"], TAG)
        self.assertEqual(version["version"], TAG + ".0")
        self.assertTrue(version["patched"])
        self.assertEqual(version["patches"], self.info["patches"])
        self.assertEqual(version["upstream_commit"], COMMIT)
        self.assertEqual(version["vcpkg_baseline"], self.info["vcpkg_baseline"])
        self.assertEqual(version["omitted"], ["FFNx.pdb"])
        self.assertEqual(set(version["assets"]), set(VARIANTS))
        self.assertEqual(version["build_commit"], "c0ffee")
        self.assertEqual(version["patch_source"],
                         "https://github.com/owner/7thDroid/tree/c0ffee/packaging/ffnx/patches")
        with open(os.path.join(self.dest, "NOTICE.txt"), encoding="utf-8") as f:
            notice = f.read()
        for text in (TAG, "FFNx.pdb", "0001-overlay-in-windowed-mode.patch", "c0ffee", "GNU General Public"):
            self.assertIn(text, notice)

    def test_a_rerun_replaces_the_bundle(self):
        self.assertEqual(self.from_build().returncode, 0)
        self.assertEqual(self.from_build().returncode, 0)
        self.assertFalse(os.path.exists(self.dest + ".new"))
        self.assertFalse(os.path.exists(self.dest + ".old"))

    def test_a_build_without_patches_is_refused(self):
        self.info["patches"] = []
        self.write_build()
        result = self.from_build()
        self.assertEqual(result.returncode, 1)
        self.assertIn("unpatched", result.stderr)
        self.assertFalse(os.path.exists(self.dest))

    def test_a_dev_version_is_refused(self):
        self.info["version"] = TAG + "-7thdroid.1"
        self.write_build()
        result = self.from_build()
        self.assertEqual(result.returncode, 1)
        self.assertIn("expected X.Y.Z", result.stderr)

    def test_a_missing_zip_is_refused(self):
        os.remove(self.zip_path("FFNx-Steam"))
        result = self.from_build()
        self.assertEqual(result.returncode, 1)
        self.assertIn("is missing", result.stderr)

    def test_a_checksum_mismatch_is_refused(self):
        with open(os.path.join(self.build, "SHA256SUMS"), "w", encoding="utf-8") as f:
            f.write("%s  %s\n" % ("0" * 64, os.path.basename(self.zip_path("FFNx-Steam"))))
        result = self.from_build()
        self.assertEqual(result.returncode, 1)
        self.assertIn("SHA256SUMS", result.stderr)
        self.assertFalse(os.path.exists(self.dest))

    def test_unsafe_entry_is_refused(self):
        with zipfile.ZipFile(self.zip_path("FFNx-FF7_1998"), "w") as z:
            z.writestr("FFNx.dll", b"driver")
            z.writestr("FFNx_steam_api.dll", b"api")
            z.writestr("FFNx.toml", b"x")
            z.writestr("COPYING.TXT", b"x")
            z.writestr("../escaped", b"x")
        self.write_build()
        result = self.from_build()
        self.assertEqual(result.returncode, 1)
        self.assertIn("unsafe entry", result.stderr)
        self.assertFalse(os.path.exists(os.path.join(self.root.name, "escaped")))

    def test_offline_uses_a_complete_tree(self):
        self.assertEqual(self.from_build().returncode, 0)
        result = run("--offline", "--dest", self.dest)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Using cached FFNx " + TAG, result.stdout)
        result = run("--offline", "--dest", os.path.join(self.root.name, "empty"))
        self.assertEqual(result.returncode, 1)
        self.assertIn("not a complete", result.stderr)

    def test_offline_refuses_an_unpatched_tree(self):
        self.assertEqual(self.from_build().returncode, 0)
        path = os.path.join(self.dest, "version.json")
        with open(path, encoding="utf-8") as f:
            version = json.load(f)
        version["patched"] = False
        with open(path, "w", encoding="utf-8") as f:
            json.dump(version, f)
        self.assertEqual(run("--offline", "--dest", self.dest).returncode, 1)


if __name__ == "__main__":
    unittest.main()

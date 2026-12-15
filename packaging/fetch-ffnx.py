#!/usr/bin/env python3
"""Prepare 7thDroid's patched FFNx build for the AppImage.

    fetch-ffnx.py --resolve
    fetch-ffnx.py --from-build DIR [--dest DIR] [--commit SHA]
    fetch-ffnx.py --offline [--dest DIR]

7thDroid bundles FFNx built from upstream's latest stable release plus the patches in
packaging/ffnx/patches/ (packaging/ffnx/build.ps1, run by .github/workflows/ffnx.yml). Nothing
is downloaded from upstream's release page.

--resolve prints the newest stable upstream release as `tag=X.Y.Z` and `commit=SHA` lines, ready to
  append to $GITHUB_OUTPUT. It uses GitHub's `releases/latest`, which excludes drafts and
  pre-releases (both asserted again), and fails unless the tag is X.Y.Z. GITHUB_TOKEN is used when
  set, to avoid GitHub's anonymous rate limit; FFNX_API overrides the API base (the tests').
--from-build takes the CI build's output folder (the two zips, build.json and SHA256SUMS), checks
  it, and extracts each variant under DEST (default assets/ffnx, or FFNX_DIR) as:

    DEST/FFNx-FF7_1998/   the 1998 package, without FFNx.pdb
    DEST/FFNx-Steam/      the Steam package, without FFNx.pdb
    DEST/version.json     tag, version, source, patches (names and SHA-256), commits, assets
    DEST/NOTICE.txt       the GPL notice and the source offer

  FFNx.pdb is debug symbols and is the only file left out. SquashFS stores the two identical driver
  files once, so the AppImage grows by about 19 MB instead of 133 MB.
--offline uses an existing complete DEST and never reads a build folder.
"""

import argparse
import hashlib
import json
import os
import re
import shutil
import stat
import sys
import subprocess
import time
import urllib.error
import urllib.request
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_DEST = os.path.join(os.path.dirname(HERE), "assets", "ffnx")
DEFAULT_API = "https://api.github.com/repos/julianxhokaxhiu/FFNx"
SOURCE = "https://github.com/julianxhokaxhiu/FFNx"
VARIANTS = {
    "FFNx-FF7_1998": ("FFNx-FF7_1998-", "FFNx.dll"),
    "FFNx-Steam": ("FFNx-Steam-", "AF3DN.P"),
}
REQUIRED = ("FFNx.toml", "FFNx_steam_api.dll", "COPYING.TXT")
PDB = "ffnx.pdb"
TAG_PATTERN = re.compile(r"^\d+\.\d+\.\d+$")
PATCHES_PATH = "packaging/ffnx/patches"


class FetchError(Exception):
    pass


def request(url, token=""):
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "7thDroid-build"}
    if token:
        headers["Authorization"] = "Bearer " + token
    return urllib.request.Request(url, headers=headers)


def read_json(url, token=""):
    last = None
    for attempt in range(3):
        try:
            with urllib.request.urlopen(request(url, token), timeout=60) as response:
                return json.load(response)
        except (urllib.error.URLError, OSError, ValueError) as error:
            last = error
            if attempt == 2:
                raise FetchError("could not read %s: %s" % (url, error)) from error
            time.sleep(2)


def safe_entries(archive):
    """The zip's entries, with paths that could escape the target rejected."""
    entries = archive.infolist()
    for entry in entries:
        name = entry.filename
        parts = name.replace("\\", "/").split("/")
        if (name.startswith(("/", "\\")) or ".." in parts or
                stat.S_ISLNK(entry.external_attr >> 16)):
            raise FetchError("%s has an unsafe entry: %s" % (archive.filename, name))
    return entries


def extract(archive, target, driver):
    """Extract ARCHIVE to TARGET without FFNx.pdb; check the files 7thDroid needs."""
    os.makedirs(target)
    with zipfile.ZipFile(archive) as z:
        entries = safe_entries(z)
        for entry in entries:
            if entry.is_dir() or os.path.basename(entry.filename).casefold() == PDB:
                continue
            path = os.path.join(target, *entry.filename.split("/"))
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with z.open(entry) as src, open(path, "wb") as dst:
                shutil.copyfileobj(src, dst)
    for name in (driver,) + REQUIRED:
        if not os.path.isfile(os.path.join(target, name)):
            raise FetchError("%s does not contain %s" % (archive, name))


def sha256_of(path):
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def patch_source(commit):
    repository = os.environ.get("GITHUB_REPOSITORY", "")
    if repository and commit:
        return "https://github.com/%s/tree/%s/%s" % (repository, commit, PATCHES_PATH)
    return "%s/ in the 7thDroid repository" % PATCHES_PATH


def write_metadata(dest, build, assets, commit):
    tag = build["tag"]
    version = {
        "tag": tag,
        "version": build["version"],
        "source": "%s/tree/%s" % (SOURCE, tag),
        "upstream_commit": build["upstream_commit"],
        "vcpkg_baseline": build["vcpkg_baseline"],
        "patched": True,
        "patches": build["patches"],
        "patch_source": patch_source(commit),
        "build_commit": commit,
        "assets": assets,
        "omitted": ["FFNx.pdb"],
    }
    with open(os.path.join(dest, "version.json"), "w", encoding="utf-8", newline="\n") as f:
        json.dump(version, f, indent=2, sort_keys=True)
        f.write("\n")
    notice = """7thDroid bundles FFNx {tag}, the FINAL FANTASY VII game driver by Julian
Xhokaxhiu and contributors, built with 7thDroid's patches.

Upstream source:  {source}
Patches:          {patches}
                  ({names})
License:          GNU General Public License version 3. The full text is in COPYING.TXT
                  in each variant folder.

The bundled build is upstream's {tag} source with those patches applied. The upstream
tag plus the patches, at the commit this AppImage was built from, are the source offer for
the binaries in this AppImage. FFNx.pdb, the debug symbols, is left out; every other file is
as built.
""".format(tag=tag, source=version["source"], patches=version["patch_source"],
           names=", ".join(patch["name"] for patch in build["patches"]))
    with open(os.path.join(dest, "NOTICE.txt"), "w", encoding="utf-8", newline="\n") as f:
        f.write(notice)


def complete(dest):
    """True when DEST has a patched build's version.json, both drivers and the notice files."""
    try:
        with open(os.path.join(dest, "version.json"), encoding="utf-8") as f:
            version = json.load(f)
    except (OSError, ValueError):
        return False
    if not version.get("tag") or not version.get("patched"):
        return False
    if not os.path.isfile(os.path.join(dest, "NOTICE.txt")):
        return False
    for variant, (_prefix, driver) in VARIANTS.items():
        folder = os.path.join(dest, variant)
        if not os.path.isfile(os.path.join(folder, driver)):
            return False
        if any(not os.path.isfile(os.path.join(folder, name)) for name in REQUIRED):
            return False
    return True


def resolve(api, token):
    """The newest stable upstream release's (tag, commit SHA)."""
    release = read_json(api.rstrip("/") + "/releases/latest", token)
    tag = release.get("tag_name", "")
    if release.get("draft") or release.get("prerelease"):
        raise FetchError("%s is a draft or pre-release, not a stable release" % (tag or "the latest release"))
    if not TAG_PATTERN.match(tag):
        raise FetchError("the latest release's tag '%s' is not X.Y.Z" % tag)
    commit = read_json("%s/commits/%s" % (api.rstrip("/"), tag), token).get("sha", "")
    if not re.match(r"^[0-9a-f]{40}$", commit):
        raise FetchError("could not resolve the commit of FFNx %s" % tag)
    return tag, commit


def head_commit():
    try:
        out = subprocess.run(["git", "-C", HERE, "rev-parse", "HEAD"], capture_output=True, text=True)
    except OSError:
        return ""
    return out.stdout.strip() if out.returncode == 0 else ""


def read_build(build_dir):
    """build.json of the CI build, checked, and the two zips' paths."""
    try:
        with open(os.path.join(build_dir, "build.json"), encoding="utf-8-sig") as f:
            build = json.load(f)
    except (OSError, ValueError) as error:
        raise FetchError("%s has no readable build.json: %s" % (build_dir, error)) from error
    tag = build.get("tag", "")
    if not TAG_PATTERN.match(tag) or build.get("version") != tag + ".0":
        raise FetchError("build.json has tag '%s' and version '%s'; expected X.Y.Z and X.Y.Z.0" %
                         (tag, build.get("version")))
    for key in ("upstream_commit", "vcpkg_baseline"):
        if not build.get(key):
            raise FetchError("build.json has no %s" % key)
    patches = build.get("patches")
    if not patches or any(not p.get("name") or not p.get("sha256") for p in patches):
        raise FetchError("build.json lists no patches: an unpatched build is not bundled")
    zips = {}
    for variant, (prefix, _driver) in VARIANTS.items():
        path = os.path.join(build_dir, "%sv%s.zip" % (prefix, build["version"]))
        if not os.path.isfile(path):
            raise FetchError("%s is missing" % path)
        zips[variant] = path
    sums = os.path.join(build_dir, "SHA256SUMS")
    if os.path.isfile(sums):
        with open(sums, encoding="utf-8-sig") as f:
            listed = {name.strip().lstrip("*"): digest.lower() for digest, name in
                      (line.split(None, 1) for line in f if line.strip())}
        for path in zips.values():
            name = os.path.basename(path)
            if listed.get(name) != sha256_of(path):
                raise FetchError("%s does not match SHA256SUMS" % name)
    return build, zips


def from_build(build_dir, dest, commit):
    build, zips = read_build(build_dir)
    parent = os.path.dirname(dest.rstrip(os.sep)) or "."
    os.makedirs(parent, exist_ok=True)
    staging = dest.rstrip(os.sep) + ".new"
    shutil.rmtree(staging, ignore_errors=True)
    os.makedirs(staging)
    assets = {}
    for variant, (_prefix, driver) in VARIANTS.items():
        print("Extracting %s" % os.path.basename(zips[variant]))
        extract(zips[variant], os.path.join(staging, variant), driver)
        assets[variant] = {
            "name": os.path.basename(zips[variant]),
            "size": os.path.getsize(zips[variant]),
            "sha256": sha256_of(zips[variant]),
        }
    drivers = [os.path.join(staging, variant, driver) for variant, (_prefix, driver) in VARIANTS.items()]
    if sha256_of(drivers[0]) != sha256_of(drivers[1]):
        print("Note: the 1998 and Steam drivers differ; the image will be larger.")
    write_metadata(staging, build, assets, commit)

    backup = dest.rstrip(os.sep) + ".old"
    shutil.rmtree(backup, ignore_errors=True)
    if os.path.exists(dest):
        os.replace(dest, backup)
    try:
        os.replace(staging, dest)
    except OSError:
        if not os.path.exists(dest) and os.path.exists(backup):
            os.replace(backup, dest)
        raise
    shutil.rmtree(backup, ignore_errors=True)
    print("Prepared FFNx %s (patched) in %s" % (build["tag"], dest))
    return 0


def main(argv):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dest", default=os.environ.get("FFNX_DIR") or DEFAULT_DEST)
    parser.add_argument("--api", default=os.environ.get("FFNX_API") or DEFAULT_API)
    parser.add_argument("--commit", default=os.environ.get("GITHUB_SHA") or "",
                        help="the 7thDroid commit the patches are taken from (default: GITHUB_SHA, then HEAD)")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--resolve", action="store_true")
    mode.add_argument("--from-build", metavar="DIR")
    mode.add_argument("--offline", action="store_true")
    args = parser.parse_args(argv)
    dest = os.path.abspath(args.dest)
    try:
        if args.resolve:
            tag, commit = resolve(args.api, os.environ.get("GITHUB_TOKEN", ""))
            print("tag=%s\ncommit=%s" % (tag, commit))
            return 0
        if args.offline:
            if not complete(dest):
                raise FetchError("%s is not a complete FFNx bundle" % dest)
            with open(os.path.join(dest, "version.json"), encoding="utf-8") as f:
                print("Using cached FFNx %s in %s" % (json.load(f).get("tag"), dest))
            return 0
        return from_build(os.path.abspath(args.from_build), dest, args.commit or head_commit())
    except (FetchError, OSError, urllib.error.URLError, ValueError, zipfile.BadZipFile) as e:
        print("fetch-ffnx.py: %s" % e, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

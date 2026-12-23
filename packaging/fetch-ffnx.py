#!/usr/bin/env python3
"""Download upstream's official FFNx release for the AppImage.

    fetch-ffnx.py [--dest DIR]
    fetch-ffnx.py --offline [--dest DIR]

7thDroid bundles the FF7 packages of FFNx's newest stable release as upstream built them. The release
comes from GitHub's `releases/latest`, which excludes drafts and pre-releases (both checked again), and
its tag must be X.Y.Z. Each package must have the SHA-256 that GitHub publishes for it. GITHUB_TOKEN is
used for the API when set, to avoid GitHub's anonymous rate limit; FFNX_API overrides the API base (the
tests'). Each variant is extracted under DEST (default assets/ffnx, or FFNX_DIR) as:

    DEST/FFNx-FF7_1998/   the 1998 package
    DEST/FFNx-Steam/      the Steam package
    DEST/version.json     tag, version, source, commit, assets (names, sizes and SHA-256)
    DEST/NOTICE.txt       the GPL notice and where the source is

Two files are left out: FFNx.pdb (160 MB of debug symbols) and AF4DN.P (the FF8 driver). SquashFS stores
the two identical FF7 drivers once, so the AppImage grows by about 19 MB.
--offline uses an existing complete DEST and downloads nothing.
"""

import argparse
import hashlib
import json
import os
import re
import shutil
import stat
import sys
import tempfile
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
OMITTED = ("FFNx.pdb", "AF4DN.P")
TAG_PATTERN = re.compile(r"^\d+\.\d+\.\d+$")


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
    """Extract ARCHIVE to TARGET without the OMITTED files; check the files 7thDroid needs."""
    omitted = {name.casefold() for name in OMITTED}
    os.makedirs(target)
    with zipfile.ZipFile(archive) as z:
        entries = safe_entries(z)
        for entry in entries:
            if entry.is_dir() or os.path.basename(entry.filename).casefold() in omitted:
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


def write_metadata(dest, tag, commit, assets):
    source = "%s/tree/%s" % (SOURCE, tag)
    version = {
        "tag": tag,
        "version": tag + ".0",
        "source": source,
        "upstream_commit": commit,
        "assets": assets,
        "omitted": list(OMITTED),
    }
    with open(os.path.join(dest, "version.json"), "w", encoding="utf-8", newline="\n") as f:
        json.dump(version, f, indent=2, sort_keys=True)
        f.write("\n")
    notice = """7thDroid bundles FFNx {tag}, the FINAL FANTASY VII game driver by Julian
Xhokaxhiu and contributors, as released by them.

Release:  {release}
Source:   {source}
          (commit {commit})
License:  GNU General Public License version 3. The full text is in COPYING.TXT
          in each variant folder.

The files are upstream's own, unmodified. Left out are FFNx.pdb, the debug symbols, and
AF4DN.P, the FINAL FANTASY VIII driver.
""".format(tag=tag, release="%s/releases/tag/%s" % (SOURCE, tag), source=source, commit=commit)
    with open(os.path.join(dest, "NOTICE.txt"), "w", encoding="utf-8", newline="\n") as f:
        f.write(notice)


def complete(dest):
    """True when DEST has an official release's version.json, both drivers and the notice files."""
    try:
        with open(os.path.join(dest, "version.json"), encoding="utf-8") as f:
            version = json.load(f)
    except (OSError, ValueError):
        return False
    # A bundle from before 7thDroid used the official release holds a build of its own.
    if not version.get("tag") or version.get("patched"):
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
    """The newest stable upstream release's tag, commit SHA and {asset name: asset}."""
    release = read_json(api.rstrip("/") + "/releases/latest", token)
    tag = release.get("tag_name", "")
    if release.get("draft") or release.get("prerelease"):
        raise FetchError("%s is a draft or pre-release, not a stable release" % (tag or "the latest release"))
    if not TAG_PATTERN.match(tag):
        raise FetchError("the latest release's tag '%s' is not X.Y.Z" % tag)
    commit = read_json("%s/commits/%s" % (api.rstrip("/"), tag), token).get("sha", "")
    if not re.match(r"^[0-9a-f]{40}$", commit):
        raise FetchError("could not resolve the commit of FFNx %s" % tag)
    return tag, commit, {asset.get("name"): asset for asset in release.get("assets", [])}


def download(asset, path):
    """Download ASSET to PATH and return its SHA-256, which must be the one GitHub publishes."""
    name = asset["name"]
    kind, _, expected = (asset.get("digest") or "").partition(":")
    if kind != "sha256" or not re.match(r"^[0-9a-f]{64}$", expected):
        raise FetchError("GitHub publishes no SHA-256 for %s" % name)
    for attempt in range(3):
        try:
            # No token here: the download redirects to another host.
            with urllib.request.urlopen(request(asset["browser_download_url"]), timeout=60) as src, \
                    open(path, "wb") as dst:
                shutil.copyfileobj(src, dst, 1 << 20)
            break
        except OSError as error:
            if attempt == 2:
                raise FetchError("could not download %s: %s" % (name, error)) from error
            time.sleep(2)
    if sha256_of(path) != expected:
        raise FetchError("%s does not have the SHA-256 GitHub publishes" % name)
    return expected


def fetch(api, token, dest):
    tag, commit, released = resolve(api, token)
    names = {variant: "%sv%s.0.zip" % (prefix, tag) for variant, (prefix, _driver) in VARIANTS.items()}
    for name in names.values():
        if name not in released:
            raise FetchError("FFNx %s has no %s" % (tag, name))
    dest = dest.rstrip(os.sep)
    parent = os.path.dirname(dest) or "."
    os.makedirs(parent, exist_ok=True)
    staging = dest + ".new"
    shutil.rmtree(staging, ignore_errors=True)
    os.makedirs(staging)
    assets = {}
    try:
        with tempfile.TemporaryDirectory(dir=parent, prefix=".ffnx-") as downloads:
            for variant, (_prefix, driver) in VARIANTS.items():
                name = names[variant]
                path = os.path.join(downloads, name)
                print("Downloading %s" % name)
                digest = download(released[name], path)
                extract(path, os.path.join(staging, variant), driver)
                assets[variant] = {"name": name, "size": os.path.getsize(path), "sha256": digest}
        write_metadata(staging, tag, commit, assets)
    except BaseException:
        shutil.rmtree(staging, ignore_errors=True)
        raise

    backup = dest + ".old"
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
    print("Prepared FFNx %s in %s" % (tag, dest))
    return 0


def main(argv):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dest", default=os.environ.get("FFNX_DIR") or DEFAULT_DEST)
    parser.add_argument("--api", default=os.environ.get("FFNX_API") or DEFAULT_API)
    parser.add_argument("--offline", action="store_true")
    args = parser.parse_args(argv)
    dest = os.path.abspath(args.dest)
    try:
        if args.offline:
            if not complete(dest):
                raise FetchError("%s is not a complete FFNx bundle" % dest)
            with open(os.path.join(dest, "version.json"), encoding="utf-8") as f:
                print("Using cached FFNx %s in %s" % (json.load(f).get("tag"), dest))
            return 0
        return fetch(args.api, os.environ.get("GITHUB_TOKEN", ""), dest)
    except (FetchError, OSError, urllib.error.URLError, ValueError, zipfile.BadZipFile) as e:
        print("fetch-ffnx.py: %s" % e, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

#!/usr/bin/env python3
"""Fetch FFNx's latest stable release and prepare it for the AppImage.

    fetch-ffnx.py [--dest DIR] [--tag TAG] [--api URL] [--offline] [--force]

The release is resolved from GitHub's `releases/latest`, which excludes drafts and pre-releases;
both are asserted again before anything is downloaded. The FF7_1998 and Steam zips are verified
against the API's SHA-256 digest (or a computed one when GitHub does not provide a digest), then
extracted under DIR as:

    DIR/FFNx-FF7_1998/   the 1998 release, without FFNx.pdb
    DIR/FFNx-Steam/      the Steam release, without FFNx.pdb
    DIR/version.json     tag, source and release URLs, asset sizes and SHA-256
    DIR/NOTICE.txt       the GPL notice and the exact source offer

FFNx.pdb is 160 MB of debug symbols and is the only file left out. SquashFS stores the two
identical driver files once, so the AppImage grows by about 19 MB instead of 133 MB.

TAG (or FFNX_TAG) pins a release instead of using latest. FFNX_API overrides the API base;
--offline uses an existing complete DIR and never touches the network. GITHUB_TOKEN is used when
set, to avoid GitHub's anonymous rate limit in CI.
"""

import argparse
import hashlib
import json
import os
import shutil
import stat
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_DEST = os.path.join(os.path.dirname(HERE), "assets", "ffnx")
DEFAULT_API = "https://api.github.com/repos/julianxhokaxhiu/FFNx"
SOURCE = "https://github.com/julianxhokaxhiu/FFNx"
RELEASE = SOURCE + "/releases/tag/"
VARIANTS = {
    "FFNx-FF7_1998": ("FFNx-FF7_1998-", "FFNx.dll"),
    "FFNx-Steam": ("FFNx-Steam-", "AF3DN.P"),
}
REQUIRED = ("FFNx.toml", "FFNx_steam_api.dll", "COPYING.TXT")
PDB = "ffnx.pdb"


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


def download(url, path, token=""):
    """Download URL to PATH with a few retries; return its SHA-256."""
    last = None
    for attempt in range(3):
        try:
            with urllib.request.urlopen(request(url, token), timeout=120) as response, \
                    open(path, "wb") as out:
                shutil.copyfileobj(response, out)
            break
        except (urllib.error.URLError, OSError) as error:
            last = error
            if attempt == 2:
                raise FetchError("could not download %s: %s" % (url, error)) from error
            time.sleep(2)
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def asset_for(release, prefix):
    found = [asset for asset in release.get("assets", [])
             if asset.get("name", "").startswith(prefix)
             and asset.get("name", "").lower().endswith(".zip")]
    if len(found) != 1:
        raise FetchError("expected one %s*.zip asset, found %d" % (prefix, len(found)))
    return found[0]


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


def write_metadata(dest, tag, release, assets):
    version = {
        "tag": tag,
        "release": release.get("html_url") or RELEASE + tag,
        "source": "%s/tree/%s" % (SOURCE, tag),
        "published": release.get("published_at", ""),
        "assets": assets,
        "omitted": ["FFNx.pdb"],
    }
    with open(os.path.join(dest, "version.json"), "w", encoding="utf-8", newline="\n") as f:
        json.dump(version, f, indent=2, sort_keys=True)
        f.write("\n")
    notice = """7thDroid bundles FFNx {tag}, the FINAL FANTASY VII game driver by Julian
Xhokaxhiu and contributors.

Source:  {source}
Release: {release}
License: GNU General Public License version 3. The full text is in COPYING.TXT in
         each variant folder.

The bundled copies leave out FFNx.pdb, the debug symbols from the release; every
other file is as published. The exact source tag above is the source offer for the
binaries in this AppImage.
""".format(tag=tag, source=version["source"], release=version["release"])
    with open(os.path.join(dest, "NOTICE.txt"), "w", encoding="utf-8", newline="\n") as f:
        f.write(notice)


def complete(dest, tag=None):
    """True when DEST has the tag (when given), both drivers and the notice files."""
    try:
        with open(os.path.join(dest, "version.json"), encoding="utf-8") as f:
            version = json.load(f)
    except (OSError, ValueError):
        return False
    if tag and version.get("tag") != tag:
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


def resolve(api, tag, token):
    if tag:
        url = "%s/releases/tags/%s" % (api.rstrip("/"), urllib.parse.quote(tag, safe=""))
    else:
        url = api.rstrip("/") + "/releases/latest"
    release = read_json(url, token)
    if release.get("draft") or release.get("prerelease"):
        raise FetchError("%s is a draft or pre-release, not a stable release" %
                         release.get("tag_name", tag))
    resolved = release.get("tag_name", "")
    if not resolved:
        raise FetchError("the release has no tag_name")
    if tag and resolved != tag:
        raise FetchError("asked for FFNx %s, GitHub returned %s" % (tag, resolved))
    return release


def fetch(dest, api, tag, token, offline=False, force=False):
    if offline:
        if not complete(dest, tag):
            raise FetchError("%s is not a complete FFNx bundle" % dest)
        with open(os.path.join(dest, "version.json"), encoding="utf-8") as f:
            print("Using cached FFNx %s in %s" % (json.load(f).get("tag"), dest))
        return 0
    release = resolve(api, tag, token)
    resolved = release["tag_name"]
    if complete(dest, resolved) and not force:
        print("FFNx %s is already in %s" % (resolved, dest))
        return 0

    parent = os.path.dirname(dest.rstrip(os.sep)) or "."
    os.makedirs(parent, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="7thdroid-ffnx-") as temporary:
        downloaded = {}
        for variant, (prefix, driver) in VARIANTS.items():
            asset = asset_for(release, prefix)
            archive = os.path.join(temporary, asset["name"])
            print("Downloading %s" % asset["name"])
            digest = download(asset["browser_download_url"], archive, token)
            expected = (asset.get("digest") or "").removeprefix("sha256:")
            if expected and expected.lower() != digest:
                raise FetchError("%s: SHA-256 is %s, GitHub says %s" %
                                 (asset["name"], digest, expected))
            downloaded[variant] = (asset, archive, driver, digest)

        staging = dest.rstrip(os.sep) + ".new"
        shutil.rmtree(staging, ignore_errors=True)
        os.makedirs(staging)
        assets = {}
        for variant, (asset, archive, driver, digest) in downloaded.items():
            print("Extracting %s" % variant)
            extract(archive, os.path.join(staging, variant), driver)
            assets[variant] = {
                "name": asset["name"],
                "size": asset.get("size", os.path.getsize(archive)),
                "sha256": digest,
                "url": asset["browser_download_url"],
            }
        drivers = [os.path.join(staging, variant, driver)
                   for variant, (_prefix, driver) in VARIANTS.items()]
        if os.path.isfile(drivers[0]) and os.path.isfile(drivers[1]):
            with open(drivers[0], "rb") as a, open(drivers[1], "rb") as b:
                same = hashlib.sha256(a.read()).digest() == hashlib.sha256(b.read()).digest()
            if not same:
                print("Note: the 1998 and Steam drivers differ; the image will be larger.")
        write_metadata(staging, resolved, release, assets)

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
    with open(os.path.join(dest, "version.json"), encoding="utf-8") as f:
        print("Prepared FFNx %s in %s" % (json.load(f)["tag"], dest))
    return 0


def main(argv):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dest", default=os.environ.get("FFNX_DIR") or DEFAULT_DEST)
    parser.add_argument("--tag", default=os.environ.get("FFNX_TAG") or "")
    parser.add_argument("--api", default=os.environ.get("FFNX_API") or DEFAULT_API)
    parser.add_argument("--offline", action="store_true")
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args(argv)
    if args.offline and args.force:
        parser.error("--offline and --force cannot be used together")
    try:
        return fetch(os.path.abspath(args.dest), args.api, args.tag,
                     os.environ.get("GITHUB_TOKEN", ""), args.offline, args.force)
    except (FetchError, OSError, urllib.error.URLError, ValueError, zipfile.BadZipFile) as e:
        print("fetch-ffnx.py: %s" % e, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

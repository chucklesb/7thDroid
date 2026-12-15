#!/usr/bin/env python3
"""Write a GitHub release's notes for the release workflow.

    release-notes.py --version VERSION --prerelease true|false --ref REF
                     [--changelog CHANGELOG.md] [--ffnx dist/FFNx-version.json] [--repo DIR]

The notes go to standard output. They start with the experimental-software line and the install
text for a normal release or a pre-release, then:

- a normal release (X.Y.Z): its `## [X.Y.Z]` section of CHANGELOG.md, which covers the changes since
  the previous normal release;
- a pre-release (X.Y.Z-beta.N): the commit subjects since the most recent earlier release of any
  kind, normal or pre-release, leaving out merges and VERSION bumps.

"Most recent earlier release" means the tag with the highest SemVer below VERSION, not the nearest
tag in the history: a pre-release is built on a `canary` branch that is rebuilt from `master` each
time, so earlier pre-release tags are usually not ancestors of the new one. The release's own tag,
present on a tag push, is never its base because it is not below VERSION.

When the FFNx version file exists, a last line names the bundled FFNx, its upstream tag and source,
and where its patches are.
"""

import argparse
import json
import os
import re
import subprocess
import sys

SEMVER = re.compile(r"v?(\d+)\.(\d+)\.(\d+)(?:-([0-9A-Za-z.-]+))?")
# Subjects of the commits that only set VERSION for a release: "release: 0.3.0-beta.1", and the
# older "Version 0.2.0-beta.1 for a testing pre-release".
BUMP = re.compile(r"^(release: |Version )")


def semver_key(text):
    """A sort key with SemVer precedence (a pre-release sorts below its release), or None."""
    match = SEMVER.fullmatch(text)
    if not match:
        return None
    core = tuple(int(part) for part in match.group(1, 2, 3))
    pre = match.group(4)
    if pre is None:
        return core + ((1,),)
    ids = []
    for part in pre.split("."):
        # Numeric identifiers sort below alphanumeric ones, and numerically among themselves.
        ids.append((0, int(part), "") if part.isdigit() else (1, 0, part))
    return core + ((0, tuple(ids)),)


def git(repo, *args):
    return subprocess.run(["git", "-C", repo, *args], check=True, capture_output=True,
                          text=True).stdout


def previous_tag(repo, version):
    """The tag with the highest SemVer below VERSION, or None."""
    current = semver_key(version)
    best = None
    for tag in git(repo, "tag", "--list", "v*").split():
        key = semver_key(tag)
        if key is not None and key < current and (best is None or key > best[0]):
            best = (key, tag)
    return best[1] if best else None


def commit_list(repo, base):
    """The commit subjects since BASE (all of them without one), without merges and bumps."""
    args = ["log", "--no-merges", "--format=%s"]
    if base:
        args.append("%s..HEAD" % base)
    return ["- " + subject for subject in git(repo, *args).splitlines() if not BUMP.match(subject)]


def changelog_section(path, version):
    """The `## [VERSION]` section of CHANGELOG.md, heading included."""
    head = "## [%s]" % version
    lines, found = [], False
    with open(path, encoding="utf-8") as f:
        for line in f:
            if line.startswith(head):
                found = True
            elif found and line.startswith("## ["):
                break
            if found:
                lines.append(line.rstrip("\n"))
    if not found:
        raise SystemExit("CHANGELOG.md has no '%s' section for this release." % head)
    while lines and not lines[-1].strip():
        lines.pop()
    return lines


def notes(version, prerelease, ref, repo=".", changelog="CHANGELOG.md", ffnx=None):
    out = ["**7thDroid is experimental software, provided as is, without warranty of any kind. "
           "Use it at your own risk.**", ""]
    if prerelease:
        out += [
            "**This is a pre-release for testing, built from `%s`.** DroidDeck's "
            "**Add an app > GitHub** does not offer it." % ref,
            "To try it, download the AppImage below and add it in DroidDeck with "
            "**Desktop > Add an app > AppImage**.",
            "It installs as a separate **7thDroid Canary** tile with a red icon. It shares its "
            "install, settings and logs with the 7thDroid tile.",
        ]
        base = previous_tag(repo, version)
        out += ["", "## Changes" + (" since " + base if base else ""), ""]
        out += commit_list(repo, base)
    else:
        out += [
            "Install it in DroidDeck: **Desktop > Add an app > GitHub**, then enter this "
            "repository's name.",
            "Open the new 7thDroid tile: it sets up FINAL FANTASY VII, manages its mods and plays it.",
            "",
        ]
        out += changelog_section(os.path.join(repo, changelog), version)
    if ffnx and os.path.isfile(ffnx):
        with open(ffnx, encoding="utf-8") as f:
            info = json.load(f)
        out += ["", "Bundled FFNx: %s (upstream %s with 7thDroid's patches, GPL-3.0, source: %s, patches: %s)" %
                (info.get("version", info["tag"]), info["tag"], info["source"],
                 info.get("patch_source", "packaging/ffnx/patches/"))]
    return "\n".join(out) + "\n"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--version", required=True)
    parser.add_argument("--prerelease", required=True, choices=("true", "false"))
    parser.add_argument("--ref", required=True, help="the branch or tag the release is built from")
    parser.add_argument("--repo", default=".")
    parser.add_argument("--changelog", default="CHANGELOG.md")
    parser.add_argument("--ffnx", default=None, help="the build's FFNx-version.json")
    args = parser.parse_args(argv)
    if semver_key(args.version) is None:
        raise SystemExit("VERSION '%s' is not X.Y.Z or X.Y.Z-<pre-release>." % args.version)
    sys.stdout.write(notes(args.version, args.prerelease == "true", args.ref, args.repo,
                           args.changelog, args.ffnx))


if __name__ == "__main__":
    main()

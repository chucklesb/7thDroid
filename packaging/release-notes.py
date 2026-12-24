#!/usr/bin/env python3
"""Write a GitHub release's notes for the release workflow.

    release-notes.py --version VERSION --prerelease true|false --ref REF
                     [--changelog CHANGELOG.md] [--ffnx dist/FFNx-version.json] [--repo DIR]

The notes go to standard output. They start with the experimental-software line and the install
text for a normal release or a pre-release, then give the version's section of CHANGELOG.md, which
every release needs, pre-releases included. A link to the full list of commits follows, taken from
the version's `[X.Y.Z]: https://...` line at the end of CHANGELOG.md.

When the FFNx version file exists, a last line names the bundled FFNx and its source.
"""

import argparse
import json
import os
import re
import sys

SEMVER = re.compile(r"\d+\.\d+\.\d+(-[0-9A-Za-z.-]+)?")


def unwrap(lines):
    """Join wrapped lines: GitHub shows every line break in a release's text."""
    out = []
    for line in lines:
        text = line.strip()
        if text and out and out[-1] and not text.startswith(("- ", "#")) and not out[-1].startswith("#"):
            out[-1] += " " + text
        else:
            out.append(line.rstrip())
    return out


def changelog_section(path, version):
    """The text of the `## [VERSION]` section of CHANGELOG.md, and its link or None.

    The heading is left out, as the release's title already names the version."""
    head, ref = "## [%s]" % version, "[%s]: " % version
    lines, link, found, inside = [], None, False, False
    with open(path, encoding="utf-8") as f:
        for line in f.read().splitlines():
            if line.startswith("## ["):
                inside = line.startswith(head)
                found = found or inside
            elif re.match(r"\[[^]]+\]: ", line):
                inside = False
                if line.startswith(ref):
                    link = line[len(ref):].strip()
            elif inside:
                lines.append(line)
    text = "\n".join(unwrap(lines)).strip()
    if not found or not text:
        raise SystemExit("CHANGELOG.md has no '%s' section for this release." % head)
    return text, link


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
    else:
        out += [
            "Install it in DroidDeck: **Desktop > Add an app > GitHub**, then enter this "
            "repository's name.",
            "Open the new 7thDroid tile: it sets up FINAL FANTASY VII, manages its mods and plays it.",
        ]
    text, link = changelog_section(os.path.join(repo, changelog), version)
    out += ["", text]
    if link:
        out += ["", "[All changes in detail](%s) (for developers)" % link]
    if ffnx and os.path.isfile(ffnx):
        with open(ffnx, encoding="utf-8") as f:
            info = json.load(f)
        out += ["", "Bundled FFNx: %s (upstream's release, GPL-3.0, source: %s)" % (info["tag"], info["source"])]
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
    if not SEMVER.fullmatch(args.version):
        raise SystemExit("VERSION '%s' is not X.Y.Z or X.Y.Z-<pre-release>." % args.version)
    sys.stdout.write(notes(args.version, args.prerelease == "true", args.ref, args.repo,
                           args.changelog, args.ffnx))


if __name__ == "__main__":
    main()

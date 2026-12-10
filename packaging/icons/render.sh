#!/bin/bash
# Renders the icon sources to the PNGs the AppImage and the Steam entry use. The PNGs are committed, so
# a build needs no SVG renderer; run this after changing an SVG. Needs Inkscape; optipng is optional.
set -euo pipefail
cd "$(dirname "$0")/../.."
render() {
  inkscape "$1" --export-type=png --export-width=512 --export-height=512 --export-filename="$2"
  if command -v optipng >/dev/null; then optipng -quiet -o7 "$2"; fi
}
render packaging/icons/7thdroid.svg assets/7thdroid.png
render packaging/icons/7thdroid-canary.svg packaging/7thdroid-canary.png

#!/bin/sh
# Build inputhold.c as a static arm64 binary (cross compiler from the repo's pinned nixpkgs).
#
#   build_inputhold.sh [OUTPUT]      (default: inputhold-arm64 beside this script, git-ignored)
set -eu
here=$(cd "$(dirname "$0")" && pwd)
out=${1:-$here/inputhold-arm64}
rev=$(sed -n 's|.*nixpkgs.url = "github:NixOS/nixpkgs/\([0-9a-f]*\)".*|\1|p' "$here/../../../flake.nix")
nix shell "github:NixOS/nixpkgs/$rev#pkgsCross.aarch64-multiplatform.pkgsStatic.stdenv.cc" --command \
    aarch64-unknown-linux-musl-gcc -O2 -Wall -static -o "$out" "$here/inputhold.c"
echo "built $out"

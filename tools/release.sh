#!/usr/bin/env bash
# Make the signed archive of a release tag. Nothing is uploaded.
# Usage: tools/release.sh v1.2.3 [key]
set -euo pipefail

tag=${1:?usage: tools/release.sh v1.2.3 [key]}
key=${2:-${SSH_SIDEBAR_KEY:-$HOME/.ssh/ssh-sidebar-release}}
[[ $tag =~ ^v?[0-9]+(\.[0-9]+)*$ ]] || { echo "not a version: $tag" >&2; exit 1; }
cd "$(dirname "$0")/.."
[[ -f $key ]] || { echo "no signing key at $key (see CONTRIBUTING.md)" >&2; exit 1; }

mkdir -p dist
archive=dist/ssh-sidebar-$tag.tar.gz
git archive --prefix="terminator-plugin-ssh-sidebar-${tag#v}/" -o "$archive" "$tag"
rm -f "$archive.sig"
ssh-keygen -Y sign -f "$key" -n ssh-sidebar "$archive"

echo
echo "Now upload both files:"
echo "  gh release upload $tag $archive $archive.sig"

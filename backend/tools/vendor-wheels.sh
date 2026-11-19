#!/bin/sh
# Unpack the vendored wheels into a destination directory.
#
# Used by debian/rules. Wheels are pure Python, so the package stays
# Architecture: all and installs on armhf and arm64 alike.
#
#   tools/vendor-wheels.sh <destination-dir>
set -eu

dest=${1:?usage: vendor-wheels.sh <destination-dir>}
here=$(dirname "$0")
requirements="$here/../vendor/requirements.txt"

work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT

# --require-hashes makes pip refuse anything that does not match
# backend/vendor/requirements.txt; --no-deps keeps this list authoritative.
python3 -m pip download \
    --no-deps \
    --require-hashes \
    --only-binary :all: \
    --dest "$work" \
    --requirement "$requirements"

mkdir -p "$dest"
for wheel in "$work"/*.whl; do
    python3 -c 'import sys, zipfile; zipfile.ZipFile(sys.argv[1]).extractall(sys.argv[2])' "$wheel" "$dest"
done

# Trim what the runtime does not need.
find "$dest" -maxdepth 1 -name '*.dist-info' -prune -exec rm -rf {} +
find "$dest" -maxdepth 1 -name '*.data' -prune -exec rm -rf {} +
find "$dest" -name '__pycache__' -type d -prune -exec rm -rf {} +

echo "vendored into $dest:"
ls -1 "$dest"

#!/bin/sh
# Load the image tarballs produced by scripts/release-images.ps1 into the local Docker engine.
#   scripts/load-images.sh /path/to/release/images
# Verifies SHA256SUMS first; refuses to load anything if a checksum does not match.
set -eu
dir="${1:-release/images}"
cd "$dir"
if [ -f SHA256SUMS ]; then
  sha256sum -c SHA256SUMS
else
  echo "warning: no SHA256SUMS in $dir; images are not verified" >&2
fi
for file in *.tar.gz; do
  echo "loading $file"
  gzip -dc "$file" | docker load
done

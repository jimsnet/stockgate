#!/bin/sh
# Verify that released images contain no readable source of our code.
#   scripts/verify-image-protection.sh wms/svc-platform:0.1.0 wms/web:0.1.0 ...
set -eu
here="$(cd "$(dirname "$0")" && pwd)"
status=0
for image in "$@"; do
  echo "== $image"
  docker run --rm -i --entrypoint sh "$image" -s < "$here/image-protection-check.sh" || status=1
done
exit "$status"

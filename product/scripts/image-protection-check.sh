#!/bin/sh
# Runs INSIDE a released image (piped to its shell by scripts/verify-image-protection.*). Exits non-zero when the image
# contains readable source of our code or tooling that could rebuild it. See ADR-017.
fail=0
readable=$(find / -xdev \( -path '*/wms_*' -o -path '/app/*' \) \
  \( -name '*.py' -o -name '*.pyi' -o -name '*.map' -o -name '*.ts' -o -name '*.tsx' -o -name '*.jsx' \) \
  -not -path '*/node_modules/*' 2>/dev/null | head -20)
if [ -n "$readable" ]; then echo "readable source/maps:"; echo "$readable"; fail=1; fi
for tool in pip pip3 poetry nuitka gcc cc make npm npx yarn git; do
  if command -v "$tool" >/dev/null 2>&1; then echo "tool present: $tool"; fail=1; fi
done
# Python images: our code must be compiled modules; web image: server bundle exists and is not a source tree
if [ -d /opt/venv ]; then
  ls /opt/venv/lib/python3*/site-packages/wms_*.so >/dev/null 2>&1 || { echo "no compiled wms_* modules"; fail=1; }
fi
[ "$fail" -eq 0 ] && echo "protection check: ok"
exit "$fail"

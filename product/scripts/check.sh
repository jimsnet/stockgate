#!/bin/sh
# Format check, lint, types and tests for one Python project. Runs inside the `tools` container
# (see scripts/check.ps1), or directly on any machine that has Python 3.12 and Poetry.
#   scripts/check.sh packages/wms-common
set -eu
cd "$(dirname "$0")/../$1"
poetry install -q
poetry run ruff format --check .
poetry run ruff check .
poetry run mypy src
poetry run pytest -q

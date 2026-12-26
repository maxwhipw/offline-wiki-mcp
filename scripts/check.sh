#!/bin/sh
# Every gate, in one place. Must pass before a push.
set -eu
cd "$(dirname "$0")/.."
uv sync --locked --quiet
uv run --no-sync ruff format --check .
uv run --no-sync ruff check .
uv run --no-sync shellcheck setup.sh scripts/*.sh
uv run --no-sync pyright
uv run --no-sync pytest -q "$@"

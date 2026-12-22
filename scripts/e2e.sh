#!/usr/bin/env bash
# e2e — end-to-end tests against real processes.
set -euo pipefail
cd "$(dirname "$0")/.."
exec uv run pytest tests/e2e "$@"

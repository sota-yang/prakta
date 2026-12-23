#!/usr/bin/env bash
# check — every automated gate in one command; CI runs exactly this. check-docs stays last.
set -euo pipefail
cd "$(dirname "$0")/.."

step=start
trap 'echo "check: red at: $step" >&2' ERR
section() {
  step=$1
  printf '\n==> %s\n' "$step"
}

section "install dependencies"
uv sync --locked
pnpm install --frozen-lockfile

section "ruff check"
uv run --no-sync ruff check

section "ruff format"
uv run --no-sync ruff format --check

section "pyright"
uv run --no-sync pyright

section "pytest"
if [ -z "${PRAKTA_TEST_DATABASE_URL:-}" ]; then
  PRAKTA_TEST_DATABASE_URL=$(scripts/test-db.sh)
  export PRAKTA_TEST_DATABASE_URL
fi
# xdist workers get private databases via conftest.py. Eight is the measured
# throughput sweet spot (more workers hit Postgres's connection limit without
# shaving the long-tail tests); override with PYTEST_WORKERS (e.g. 1 = one worker).
if [ -z "${PYTEST_WORKERS:-}" ]; then
  ncpu=$(command -v nproc >/dev/null && nproc || echo 4)
  if [ "$ncpu" -gt 8 ]; then PYTEST_WORKERS=8; else PYTEST_WORKERS="$ncpu"; fi
fi
uv run --no-sync pytest -n "$PYTEST_WORKERS"

section "api types fresh"
# Generate to a temp file and compare with the committed output; works before the
# generated file is tracked too, and never mutates the working tree on a red run.
gen_tmp=$(mktemp)
trap 'rm -f "$gen_tmp"' EXIT
pnpm --filter @prakta/shell exec openapi-typescript ../../schemas/api.yaml -o "$gen_tmp" >/dev/null
if ! cmp -s "$gen_tmp" web/shell/src/api/schema.gen.ts; then
  echo "check: web/shell/src/api/schema.gen.ts is stale — run pnpm --filter @prakta/shell gen:api" >&2
  exit 1
fi

section "web typecheck"
pnpm -r typecheck

section "web lint"
pnpm -r lint

section "web test"
pnpm -r test

section "web build"
pnpm -r build

section "web e2e (mock mode)"
pnpm --filter @prakta/shell e2e

section "web e2e (real backend)"
pnpm --filter @prakta/shell e2e:real

section "docs"
scripts/check-docs.sh

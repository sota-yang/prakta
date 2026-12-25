#!/usr/bin/env bash
# e2e-real-server — a throwaway demo instance (replay model, replaying workers)
# for the real-backend browser smoke; web/shell/playwright.real.config.ts runs it.
# With --empty it is what a new owner starts: no demo world, model or machine.
#
# Everything is its own: a database prakta_e2e_<checkout hash>[_empty] on the test
# Postgres (scripts/test-db.sh), recreated each run; PRAKTA_HOME and the
# daemon's HOME under PRAKTA_E2E_DIR (emptied each run, kept after exit for
# reading logs); PRAKTA_E2E_PORT or a free port. It never touches ~/.prakta,
# port 7820, the systemd units, or the demo's /tmp/prakta-demo and prakta_demo.
#
# Writes $PRAKTA_E2E_DIR/owner-token once the server is up;
# $PRAKTA_E2E_DIR/server/demo-seeded appears when the world is seeded.
set -euo pipefail
cd "$(dirname "$0")/.."
root=$(pwd -P)
hash=$(printf '%s' "$root" | sha1sum | cut -c1-10)
[ "${1:-}" = --empty ] && hash="${hash}_empty"
# The daemon runs with HOME moved; keep uv's cache where it was.
export UV_CACHE_DIR="${UV_CACHE_DIR:-$(uv cache dir --color never)}"

dir="${PRAKTA_E2E_DIR:-${TMPDIR:-/tmp}/prakta-e2e-$hash}"
port="${PRAKTA_E2E_PORT:-$(uv run --no-sync python -c \
  'import socket; s = socket.socket(); s.bind(("127.0.0.1", 0)); print(s.getsockname()[1])')}"
if [ "$port" = 7820 ]; then
  echo "e2e-real-server: port 7820 belongs to the owner's instance" >&2
  exit 1
fi
url="http://127.0.0.1:$port"

# Emptied each run, so refuse a directory this script did not make.
if [ -d "$dir" ] && [ -n "$(ls -A "$dir")" ] && [ ! -f "$dir/.prakta-e2e" ]; then
  echo "e2e-real-server: $dir is not empty and not ours; pick another PRAKTA_E2E_DIR" >&2
  exit 1
fi
rm -rf "$dir"
mkdir -p "$dir/server" "$dir/home"
touch "$dir/.prakta-e2e"
echo "e2e-real-server: $url, state and logs in $dir" >&2

dist=web/shell/dist/index.html
if [ ! -f "$dist" ] || [ -n "$(find web/shell/src web/shell/index.html -newer "$dist" -print -quit)" ]; then
  pnpm --filter @prakta/shell build >/dev/null
fi

admin_url="${PRAKTA_TEST_DATABASE_URL:-$(scripts/test-db.sh)}"
db="prakta_e2e_$hash"
uv run --no-sync python - "$admin_url" "$db" <<'EOF'
import sys

import psycopg
from psycopg import sql

url, name = sys.argv[1:]
with psycopg.connect(url, autocommit=True) as conn:
    conn.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(name)))
    conn.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
EOF

export PRAKTA_DATABASE_URL="${admin_url%/*}/$db"
export PRAKTA_HOME="$dir/server"
export PRAKTA_WEB_DIR="$root/web/shell/dist"
unset PRAKTA_TEST_DATABASE_URL PRAKTA_DATA_DIR PRAKTA_SECRETS_FILE PRAKTA_WORK_DIR

pids=()
cleanup() {
  trap - EXIT
  for pid in "${pids[@]:-}"; do
    kill "$pid" 2>/dev/null || true
  done
  wait 2>/dev/null || true
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

serve=(prakta-demo serve --reset)
[ "${1:-}" = --empty ] && serve=(prakta serve)
uv run --no-sync "${serve[@]}" --host 127.0.0.1 --port "$port" >"$dir/server.log" 2>&1 &
pids+=($!)
for _ in $(seq 1 300); do
  curl -sf "$url/api/health" >/dev/null 2>&1 && break
  if ! kill -0 "${pids[0]}" 2>/dev/null; then
    echo "e2e-real-server: the server exited early; see $dir/server.log" >&2
    exit 1
  fi
  sleep 0.2
done

uv run --no-sync prakta token >"$dir/owner-token"
if [ "${1:-}" = --empty ]; then
  wait
  exit 1
fi
join_token="$(uv run --no-sync prakta local-join --server "$url")"
HOME="$dir/home" uv run --no-sync prakta-machine join "$url" "$join_token" >/dev/null
# sh as the login shell: the moved HOME has no rc files for the owner's own shell.
HOME="$dir/home" SHELL=/bin/sh uv run --no-sync prakta-machine run >"$dir/daemon.log" 2>&1 &
pids+=($!)

wait -n
echo "e2e-real-server: a server process exited; see $dir/*.log" >&2
exit 1

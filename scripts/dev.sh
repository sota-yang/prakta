#!/usr/bin/env bash
# dev — the Python server, this machine's daemon and the Vite dev server together.
# Ctrl-C stops all three. Runs started through the daemon keep running after
# Ctrl-C (they outlive daemon restarts).
#
# A fresh machine needs only uv, pnpm/node and (optionally) Docker. Without an
# existing PRAKTA_DATABASE_URL the script starts a local postgres:16 container
# (prakta-dev-pg) and points the server at it.
set -euo pipefail
cd "$(dirname "$0")/.."

url="${PRAKTA_DEV_URL:-http://127.0.0.1:7820}"
pg_port="${PRAKTA_DEV_PG_PORT:-55498}"
pg_name="${PRAKTA_DEV_PG_NAME:-prakta-dev-pg}"

# Python and web dependencies are installed on demand; uv.lock / pnpm-lock.yaml
# stay the source of truth.
uv sync --locked
if [ ! -d node_modules ] || [ ! -d web/shell/node_modules ]; then
  pnpm install --frozen-lockfile
fi

if [ -z "${PRAKTA_DATABASE_URL:-}" ] && [ -z "${PRAKTA_TEST_DATABASE_URL:-}" ]; then
  if command -v docker >/dev/null 2>&1 && docker info >/dev/null 2>&1; then
    if ! docker container inspect "$pg_name" >/dev/null 2>&1; then
      docker run --detach --name "$pg_name" \
        --env POSTGRES_HOST_AUTH_METHOD=trust --env POSTGRES_DB=prakta \
        --publish "127.0.0.1:$pg_port:5432" postgres:16 >/dev/null
    elif [ "$(docker container inspect --format '{{.State.Running}}' "$pg_name")" != true ]; then
      docker start "$pg_name" >/dev/null
    fi
    for _ in $(seq 1 120); do
      if docker exec "$pg_name" pg_isready --quiet --host 127.0.0.1 --username postgres --dbname prakta; then
        break
      fi
      sleep 0.5
    done
    export PRAKTA_DATABASE_URL="postgresql://postgres@127.0.0.1:$pg_port/prakta"
  else
    echo "dev: no PRAKTA_DATABASE_URL and Docker is unavailable; start Postgres and set PRAKTA_DATABASE_URL" >&2
    exit 1
  fi
fi

export PRAKTA_HOME="${PRAKTA_HOME:-$HOME/.prakta}"

pids=()
cleanup() {
  trap - EXIT INT TERM
  for pid in "${pids[@]:-}"; do
    kill "$pid" 2>/dev/null || true
  done
}
trap cleanup EXIT INT TERM

uv run prakta serve --host 127.0.0.1 --port "${url##*:}" &
pids+=($!)

for _ in $(seq 1 150); do
  if curl -sf "$url/api/health" >/dev/null 2>&1; then
    break
  fi
  if ! kill -0 "${pids[0]}" 2>/dev/null; then
    echo "dev: prakta serve exited early" >&2
    exit 1
  fi
  sleep 0.2
done

# Mint/rotate the main machine token and join + run the local daemon.
join_token="$(uv run prakta local-join --server "$url")"
uv run prakta-machine join "$url" "$join_token"
uv run prakta-machine run &
pids+=($!)

pnpm --filter @prakta/shell dev &
pids+=($!)

wait

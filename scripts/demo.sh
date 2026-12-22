#!/usr/bin/env bash
# demo — a Prakta instance holding the UI prototype's world, served with the
# replay model (no model keys, no chat accounts) on 127.0.0.1:7821.
#
# State lives under a scratch home (default /tmp/prakta-demo) and a database
# of its own on the dev Postgres. The first start seeds the world once this
# machine's daemon joins; `--reset` starts over. The daemon runs with HOME set
# to the scratch home, so it never touches ~/.prakta.
set -euo pipefail
cd "$(dirname "$0")/.."

port="${PRAKTA_DEMO_PORT:-7821}"
host="${PRAKTA_DEMO_HOST:-127.0.0.1}"
url="http://127.0.0.1:$port"
home="${PRAKTA_DEMO_HOME:-/tmp/prakta-demo}"
pg_port="${PRAKTA_DEV_PG_PORT:-55498}"
pg_name="${PRAKTA_DEV_PG_NAME:-prakta-dev-pg}"
reset=()
if [ "${1:-}" = "--reset" ]; then
  reset=(--reset)
  rm -rf "$home"
fi
mkdir -p "$home"

uv sync --locked
if [ ! -d node_modules ] || [ ! -d web/shell/node_modules ]; then
  pnpm install --frozen-lockfile
fi
pnpm --filter @prakta/shell build >/dev/null

if [ -z "${PRAKTA_DEMO_DATABASE_URL:-}" ]; then
  if ! docker container inspect "$pg_name" >/dev/null 2>&1; then
    docker run --detach --name "$pg_name" \
      --env POSTGRES_HOST_AUTH_METHOD=trust --env POSTGRES_DB=prakta \
      --publish "127.0.0.1:$pg_port:5432" postgres:16 >/dev/null
  elif [ "$(docker container inspect --format '{{.State.Running}}' "$pg_name")" != true ]; then
    docker start "$pg_name" >/dev/null
  fi
  for _ in $(seq 1 120); do
    docker exec "$pg_name" pg_isready --quiet --host 127.0.0.1 --username postgres && break
    sleep 0.5
  done
  if ! docker exec "$pg_name" psql -qtAU postgres \
    -c "SELECT 1 FROM pg_database WHERE datname = 'prakta_demo'" | grep -q 1; then
    docker exec "$pg_name" createdb -U postgres prakta_demo
  fi
  PRAKTA_DEMO_DATABASE_URL="postgresql://postgres@127.0.0.1:$pg_port/prakta_demo"
fi

export PRAKTA_DATABASE_URL="$PRAKTA_DEMO_DATABASE_URL"
export PRAKTA_HOME="$home/server"
unset PRAKTA_DATA_DIR PRAKTA_SECRETS_FILE PRAKTA_WORK_DIR

pids=()
cleanup() {
  trap - EXIT INT TERM
  for pid in "${pids[@]:-}"; do
    kill "$pid" 2>/dev/null || true
  done
}
trap cleanup EXIT INT TERM

uv run prakta-demo serve --host "$host" --port "$port" "${reset[@]}" &
pids+=($!)
for _ in $(seq 1 150); do
  curl -sf "$url/api/health" >/dev/null 2>&1 && break
  if ! kill -0 "${pids[0]}" 2>/dev/null; then
    echo "demo: prakta-demo serve exited early" >&2
    exit 1
  fi
  sleep 0.2
done

join_token="$(uv run prakta local-join --server "$url")"
HOME="$home" uv run prakta-machine join "$url" "$join_token" >/dev/null
HOME="$home" uv run prakta-machine run &
pids+=($!)
wait

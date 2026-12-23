#!/usr/bin/env bash
# test-db — ensure the local test Postgres container is up and print its URL.
set -euo pipefail

name=prakta-test-pg
port=55499
# One database per checkout: parallel worktrees must not drop each other's schemas.
root=$(cd "$(dirname "$0")/.." && pwd -P)
db="prakta_test_$(printf '%s' "$root" | sha1sum | cut -c1-10)"
url="postgresql://postgres@127.0.0.1:$port/$db"

if ! docker container inspect "$name" >/dev/null 2>&1; then
  docker run --detach --name "$name" \
    --env POSTGRES_HOST_AUTH_METHOD=trust --env POSTGRES_DB=prakta_test \
    --publish "127.0.0.1:$port:5432" postgres:16 \
    -c max_connections=300 -c fsync=off -c synchronous_commit=off -c full_page_writes=off >/dev/null
elif [ "$(docker container inspect --format '{{.State.Running}}' "$name")" != true ]; then
  docker start "$name" >/dev/null
fi

# Over TCP: the image's first-boot init runs a socket-only server that must not count as ready.
for _ in $(seq 1 120); do
  if docker exec "$name" pg_isready --quiet --host 127.0.0.1 --username postgres --dbname prakta_test; then
    if [ -z "$(docker exec "$name" psql -qtA -U postgres -d prakta_test -c "SELECT 1 FROM pg_database WHERE datname = '$db'")" ]; then
      docker exec "$name" createdb -U postgres "$db"
    fi
    echo "$url"
    exit 0
  fi
  sleep 0.5
done
echo "test-db: $name did not become ready" >&2
exit 1

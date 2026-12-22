"""Finding, creating, dumping and restoring Prakta's Postgres database."""

from __future__ import annotations

import secrets
import shutil
import socket
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import psycopg
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo

from .runner import OpsError, Runner

CONTAINER = "prakta-postgres"
VOLUME = "prakta-pgdata"
IMAGE = "postgres:16"
CONTAINER_USER = "prakta"
CONTAINER_DB = "prakta"
#: Host ports tried for the container, away from a system server's 5432.
CONTAINER_PORTS = range(55432, 55532)
#: Tried in order when no URL is configured: the local socket, then TCP.
LOCAL_URLS = ("postgresql:///prakta", "postgresql://localhost/prakta")


def local_urls(environ: Mapping[str, str]) -> tuple[str, ...]:
    """Where to look for a running server; libpq's ``PGHOST``/``PGPORT`` narrow it."""
    host, port = environ.get("PGHOST"), environ.get("PGPORT")
    if not (host or port):
        return LOCAL_URLS
    return (make_conninfo("", host=host or "localhost", port=port or "5432", dbname="prakta"),)


_UNREACHABLE = (
    "Is the server running",
    "Connection refused",
    "No such file or directory",
    "timeout expired",
    "could not translate host name",
)


@dataclass(frozen=True, slots=True)
class Probe:
    """What a connection attempt to ``url`` found."""

    url: str
    reachable: bool
    database_exists: bool = False
    #: Why a reachable server cannot be used (bad password, missing role).
    error: str = ""


def _parts(url: str) -> dict[str, Any]:
    return conninfo_to_dict(url)


def database_name(url: str) -> str:
    return str(_parts(url).get("dbname") or "")


def user_name(url: str) -> str:
    return str(_parts(url).get("user") or "")


def with_database(url: str, dbname: str) -> str:
    return make_conninfo(url, dbname=dbname)


def split_password(url: str) -> tuple[str, dict[str, str]]:
    """``url`` without its password, and the ``PGPASSWORD`` env carrying it,
    so the password never shows up in a process list."""
    parts = _parts(url)
    password = parts.pop("password", None)
    return make_conninfo("", **parts), ({"PGPASSWORD": str(password)} if password else {})


def container_url(password: str, port: int) -> str:
    return f"postgresql://{CONTAINER_USER}:{password}@127.0.0.1:{port}/{CONTAINER_DB}"


def new_password() -> str:
    return secrets.token_urlsafe(24)


def free_port(ports: range = CONTAINER_PORTS) -> int:
    for port in ports:
        with socket.socket() as sock:
            try:
                sock.bind(("127.0.0.1", port))
            except OSError:
                continue
            return port
    raise OpsError(f"no free port in {ports.start}-{ports.stop - 1} for the Postgres container")


async def probe(url: str) -> Probe:
    try:
        conn = await psycopg.AsyncConnection.connect(url, connect_timeout=3)
    except psycopg.Error as exc:
        message = str(exc).strip()
        if f'database "{database_name(url)}" does not exist' in message:
            return Probe(url, reachable=True)
        if any(marker in message for marker in _UNREACHABLE):
            return Probe(url, reachable=False)
        return Probe(url, reachable=True, error=message.splitlines()[-1].strip())
    await conn.close()
    return Probe(url, reachable=True, database_exists=True)


async def server_major(url: str) -> int:
    async with await psycopg.AsyncConnection.connect(url, connect_timeout=5) as conn:
        cursor = await conn.execute("SHOW server_version_num")
        row = await cursor.fetchone()
    return int(row[0]) // 10000 if row else 16


async def create_database(url: str) -> None:
    async with await psycopg.AsyncConnection.connect(
        with_database(url, "postgres"), autocommit=True, connect_timeout=5
    ) as conn:
        await conn.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(database_name(url))))


#: Run before a restore: every non-system schema but ``public`` goes, so tables
#: a newer version created don't outlive the rollback.
DROP_SCHEMAS_SQL = """DO $$DECLARE name text; BEGIN
FOR name IN SELECT nspname FROM pg_namespace
  WHERE nspname NOT LIKE 'pg\\_%' AND nspname NOT IN ('information_schema', 'public')
LOOP EXECUTE format('DROP SCHEMA %I CASCADE', name); END LOOP; END$$;"""


@dataclass(frozen=True, slots=True)
class Tools:
    """How ``pg_dump``/``pg_restore`` reach the database: inside the install's
    container, the host's client, or a throwaway ``postgres`` container."""

    container: str | None
    host_client: bool
    image: str

    def command(self, tool: str, url: str, args: list[str]) -> tuple[list[str], dict[str, str]]:
        conninfo, env = split_password(url)
        if self.container:
            exec_env = ["-e", "PGPASSWORD"] if env else []
            argv = ["docker", "exec", "-i", *exec_env, self.container, tool]
            argv += ["-U", user_name(url), "-d", database_name(url), *args]
            return argv, env
        if self.host_client:
            return [tool, "-d", conninfo, *args], env
        argv = ["docker", "run", "--rm", "-i", "--network", "host", "-e", "PGPASSWORD"]
        return [*argv, self.image, tool, "-d", conninfo, *args], env


async def tools(url: str, container: str | None) -> Tools:
    if container:
        return Tools(container, False, IMAGE)
    if all(shutil.which(tool) for tool in ("pg_dump", "pg_restore", "psql")):
        return Tools(None, True, IMAGE)
    if shutil.which("docker"):
        return Tools(None, False, f"postgres:{await server_major(url)}")
    raise OpsError("pg_dump not found: install the PostgreSQL client (postgresql-client)")


async def dump(runner: Runner, tools: Tools, url: str, target: Path) -> None:
    argv, env = tools.command("pg_dump", url, ["--format=custom", "--no-owner"])
    await runner.run(argv, env=env, stdout_path=target)


async def restore(runner: Runner, tools: Tools, url: str, source: Path) -> None:
    argv, env = tools.command("psql", url, ["-v", "ON_ERROR_STOP=1", "-c", DROP_SCHEMAS_SQL])
    await runner.run(argv, env=env)
    args = ["--no-owner", "--clean", "--if-exists", "--single-transaction", "--exit-on-error"]
    argv, env = tools.command("pg_restore", url, args)
    await runner.run(argv, env=env, stdin_path=source)

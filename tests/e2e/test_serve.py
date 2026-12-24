import asyncio
import os
import shutil
import socket
import subprocess
import time
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlparse, urlunparse

import httpx
import psycopg
import pytest
from psycopg import sql

from prakta.db import Database


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def prakta() -> str:
    executable = shutil.which("prakta")
    assert executable, "the prakta console script is not installed"
    return executable


@contextmanager
def scratch_database() -> Iterator[str]:
    """A throwaway database for tests that must not depend on shared rows."""
    dsn = os.environ.get("PRAKTA_TEST_DATABASE_URL") or os.environ["PRAKTA_DATABASE_URL"]
    name = f"prakta_e2e_{uuid.uuid4().hex[:12]}"
    with psycopg.connect(dsn, autocommit=True) as admin:
        admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
    parsed = urlparse(dsn)
    child = urlunparse(parsed._replace(path=f"/{name}"))
    try:
        yield child
    finally:
        with psycopg.connect(dsn, autocommit=True) as admin:
            admin.execute(
                "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = %s",
                (name,),
            )
            admin.execute(sql.SQL("DROP DATABASE IF EXISTS {}").format(sql.Identifier(name)))


@pytest.fixture
def env(tmp_path: Path) -> dict[str, str]:
    """Keep the secrets file and data dir out of the real home."""
    return {**os.environ, "PRAKTA_HOME": str(tmp_path / "home")}


@contextmanager
def serving(env: dict[str, str], output: list[str]) -> Iterator[str]:
    port = free_port()
    process = subprocess.Popen(
        [prakta(), "serve", "--port", str(port)],
        env=env,
        stdout=subprocess.PIPE,
        text=True,
    )
    url = f"http://127.0.0.1:{port}"
    try:
        deadline = time.monotonic() + 15
        while True:
            assert process.poll() is None, "prakta serve exited early"
            try:
                httpx.get(f"{url}/api/health", timeout=1)
                break
            except httpx.TransportError:
                if time.monotonic() > deadline:
                    raise
                time.sleep(0.1)
        yield url
    finally:
        process.terminate()
        stdout, _ = process.communicate(timeout=10)
        output.append(stdout)


def test_serve_answers_health(env: dict[str, str]) -> None:
    with serving(env, []) as url:
        response = httpx.get(f"{url}/api/health")
    assert response.status_code == 200
    assert response.json() == {"ok": True}


def enable_own_channel(database_url: str) -> None:
    """The owner's own account is no channel until they say so."""

    async def migrate() -> None:
        db = Database(database_url)
        await db.open()
        try:
            await db.migrate()
        finally:
            await db.close()

    asyncio.run(migrate())
    with psycopg.connect(database_url, autocommit=True) as conn:
        conn.execute(
            "INSERT INTO prakta.plugin_installs (name, enabled) VALUES (%s, TRUE) "
            "ON CONFLICT (name) DO UPDATE SET enabled = TRUE",
            ("feishu",),
        )
        conn.execute(
            "INSERT INTO prakta.plugin_settings (plugin_name, key, value) "
            "VALUES ('feishu', 'own_channel', 'true')"
        )


def test_serve_shuts_down_fast_while_a_channel_batch_is_in_flight(
    env: dict[str, str], tmp_path: Path
) -> None:
    """A channel running a serial batch of slow subprocess calls must not
    stretch SIGTERM -> exit past a few seconds (regression: feishu_own's cold
    chat refresh issued ~20 lark-cli lookups back to back, ~8 s)."""
    chat_count = 20
    shim_dir = tmp_path / "bin"
    shim_dir.mkdir()
    call_log = tmp_path / "lark-calls.log"
    items = ",".join(f'{{"chat_id":"oc_{index}"}}' for index in range(chat_count))
    shim = shim_dir / "lark-cli"
    shim.write_text(
        "#!/bin/sh\n"
        'if [ "$1" = profile ]; then printf \'[{"name":"own","active":true}]\'; exit; fi\n'
        '[ "$1" = --profile ] && shift 2\n'
        f'echo "$3" >> "{call_log}"\n'
        'case "$3" in\n'
        "  */authen/v1/user_info)\n"
        '    printf \'{"ok":true,"data":{"open_id":"ou_owner","name":"Owner"}}\'\n'
        "    ;;\n"
        "  */im/v1/chats)\n"
        f'    printf \'{{"ok":true,"data":{{"items":[{items}],"has_more":false}}}}\'\n'
        "    ;;\n"
        "  */im/v1/chats/oc_*)\n"
        "    sleep 0.4\n"
        '    id="${3##*/}"\n'
        '    printf \'{"ok":true,"data":{"chat_id":"%s",'
        '"chat_mode":"group","name":"Chat %s"}}\\n\' "$id" "$id"\n'
        "    ;;\n"
        "  */im/v1/messages)\n"
        '    printf \'{"ok":true,"data":{"items":[],"has_more":false}}\'\n'
        "    ;;\n"
        "  *)\n"
        '    printf \'{"ok":true,"data":{}}\'\n'
        "    ;;\n"
        "esac\n"
    )
    shim.chmod(0o755)

    port = free_port()
    url = f"http://127.0.0.1:{port}"
    with scratch_database() as database_url:
        enable_own_channel(database_url)
        process = subprocess.Popen(
            [prakta(), "serve", "--port", str(port)],
            env={
                **env,
                "PRAKTA_DATABASE_URL": database_url,
                "PATH": f"{shim_dir}{os.pathsep}{os.environ['PATH']}",
            },
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )
        try:
            deadline = time.monotonic() + 15
            while time.monotonic() < deadline:
                assert process.poll() is None, "prakta serve exited early"
                try:
                    httpx.get(f"{url}/api/health", timeout=1)
                    break
                except httpx.TransportError:
                    time.sleep(0.1)
            else:
                raise AssertionError("prakta serve did not become healthy")

            # Wait until the serial chat-detail batch is provably in flight.
            deadline = time.monotonic() + 15
            while time.monotonic() < deadline:
                calls = call_log.read_text().count("/im/v1/chats/oc_") if call_log.exists() else 0
                if calls >= 2:
                    break
                time.sleep(0.05)
            else:
                process.kill()
                raise AssertionError(
                    f"the slow channel batch never started\n{process.communicate()[0]}"
                )

            started = time.monotonic()
            process.terminate()
            output, _ = process.communicate(timeout=10)
            elapsed = time.monotonic() - started
            assert elapsed < 5, f"shutdown took {elapsed:.2f}s\n{output}"
        finally:
            if process.poll() is None:
                process.kill()
                process.communicate()


def test_serve_prints_the_owner_token_once(env: dict[str, str], tmp_path: Path) -> None:
    first: list[str] = []
    with serving(env, first):
        pass
    token = subprocess.run(
        [prakta(), "token"], env=env, capture_output=True, text=True, check=True
    ).stdout.strip()

    assert token.startswith("ptok_")
    assert token in first[0]
    assert (tmp_path / "home" / "secrets.json").stat().st_mode & 0o777 == 0o600

    second: list[str] = []
    with serving(env, second):
        pass
    assert token not in second[0]

"""The ``machines`` block: daemon WebSocket hub, join tokens, Machine handles.

Implements the server side of ``schemas/machine.yaml`` (Decision 3). Each
connected daemon is reached through a :class:`MachineHandle` (the
:class:`prakta_sdk.Machine` workers receive); the block owns hello auth,
request/response correlation, process output pushed by daemons and
heartbeats.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import inspect
import json
import logging
import re
import secrets
import shlex
from datetime import UTC, datetime, timedelta
from typing import Any

from psycopg import AsyncConnection
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from starlette.types import Receive, Scope, Send
from starlette.websockets import WebSocket

from prakta import Facade, __version__
from prakta.db import Database, notify
from prakta.live import Live
from prakta_sdk import MachineInfo

from .connection import DaemonConnection, MachineOffline
from .handle import MachineHandle, RemoteProcess, Terminal
from .terminals import Resolve, TerminalRelay

log = logging.getLogger(__name__)

#: Where the api builder mounts :attr:`Machines.websocket_endpoint`.
WS_PATH = "/machine/ws"
DEFAULT_PROJECTS_DIR = "~/prakta-projects"
DEFAULT_CLAUDE_CONFIG_DIR = "~/.claude"
MAIN_MACHINE_ID = "main"

STATUS_ROW_SQL = """
    SELECT id, name, is_main, daemon_version, last_seen, info
    FROM prakta.machines
    ORDER BY is_main DESC, created_at
    LIMIT 1
"""


async def status_row(conn: AsyncConnection[Any]) -> dict[str, Any] | None:
    """The primary machine row used by read-only operations diagnostics."""
    cur = conn.cursor(row_factory=dict_row)
    await cur.execute(STATUS_ROW_SQL)
    return await cur.fetchone()


#: The main machine's display name; the host stays factual in ``hostname``.
MAIN_MACHINE_NAME = "开发机"
#: Live topic for machine records (``{"op": "upsert", "data": Machine}``).
TOPIC = "machines"
HELLO_TIMEOUT = 10.0
CLOSE_UNAUTHORIZED = 4401
CLOSE_REPLACED = 4409


def new_token() -> str:
    # Hex, so a token never starts with "-" and reads as a CLI option.
    return secrets.token_hex(20)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def join_command(server_url: str, token: str) -> str:
    return f"prakta-machine join {shlex.quote(server_url)} {shlex.quote(token)}"


def install_command(server_url: str, token: str) -> str:
    return f"prakta-machine install --server {shlex.quote(server_url)} --token {shlex.quote(token)}"


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:40]


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


class _DaemonEndpoint:
    """ASGI app for ``/machine/ws``; authenticates with the hello token, not the cookie."""

    def __init__(self, machines: Machines) -> None:
        self._machines = machines

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "websocket":
            await send({"type": "http.response.start", "status": 404, "headers": []})
            await send({"type": "http.response.body", "body": b""})
            return
        await self._machines.handle_websocket(WebSocket(scope, receive, send))


class Machines(Facade):
    """Registry and protocol hub for ``prakta_machine`` daemons.

    Invariants:

    * Hello must present the machine's token; only its SHA-256 is stored.
      A join token is the machine's credential from then on; an unused one
      may expire, a used one stays bound to its machine until rotated.
    * The main machine (``is_main``) runs its daemon as a separate process
      like any other; :meth:`ensure_local_join` mints its token for
      ``scripts/dev.sh`` and the installer.
    * At most one socket per machine; a newer hello replaces the older one.
    * Process output is spooled with 1-based line numbers on the daemon;
      :meth:`RemoteProcess.lines` resumes from ``after_line``, including
      across reconnects and daemon restarts.
    * This block never imports noeta; :class:`MachineHandle` satisfies the
      SDK's :class:`~prakta_sdk.Machine` protocol.
    """

    dependencies = (Database, Live)

    def __init__(self, db: Database, live: Live) -> None:
        self.db = db
        self.live = live
        #: Seconds between daemon heartbeats (sent to the daemon in hello.ok).
        self.heartbeat_interval = 15.0
        #: How long process streams wait for a disconnected daemon to return.
        self.reconnect_timeout = 600.0
        self.websocket_endpoint = _DaemonEndpoint(self)
        self._connections: dict[str, DaemonConnection] = {}
        self._connected: dict[str, asyncio.Event] = {}
        #: Last record per machine, so sync callers can build a handle with
        #: the machine's home and settings without awaiting the database.
        self._info_cache: dict[str, MachineInfo] = {}
        self._relays: list[TerminalRelay] = []
        #: Callbacks fired after a daemon authenticates and is online.
        self._connect_listeners: list[Any] = []

    def add_connect_listener(self, callback: Any) -> None:
        """Register ``async callback(machine_id)`` for daemon (re)connects."""
        self._connect_listeners.append(callback)

    # ------------------------------------------------------------ registry

    async def create_machine(
        self,
        *,
        server_url: str,
        name: str = "",
        projects_dir: str = "",
        claude_config_dir: str = "",
        expires_in_seconds: int | None = None,
    ) -> dict[str, Any]:
        """Register a machine and mint its join token (the "add a machine" flow).

        Returns the ``MachineJoin`` shape: the machine plus ``join_token``
        and ``join_command``; the plaintext token is returned only here.
        """
        token = new_token()
        async with self.db.transaction() as conn:
            machine_id = await self._new_id(conn, _slug(name) or "machine")
            await self._insert(
                conn, machine_id, name, token, projects_dir, claude_config_dir, False
            )
            await self._issue(conn, machine_id, token, name, expires_in_seconds)
            record = await self._record(conn, machine_id)
            await notify(conn, TOPIC, {"op": "upsert", "data": self._json(record)})
        return {
            **self._json(record),
            "join_token": token,
            "join_command": join_command(server_url, token),
            "install_command": install_command(server_url, token),
        }

    async def create_join_token(
        self,
        *,
        label: str = "",
        expires_in_seconds: int | None = None,
        machine_id: str | None = None,
        server_url: str = "",
    ) -> dict[str, str]:
        """Mint a join token; returns ``{"token", "id", "join_command"}``.

        With ``machine_id`` the machine's token is rotated (re-join);
        otherwise a new machine named ``label`` is registered.
        """
        if machine_id is None:
            created = await self.create_machine(
                server_url=server_url, name=label, expires_in_seconds=expires_in_seconds
            )
            return {
                "token": created["join_token"],
                "id": created["id"],
                "join_command": created["join_command"],
            }
        token = new_token()
        async with self.db.transaction() as conn:
            await self._record(conn, machine_id)
            await conn.execute(
                "UPDATE prakta.machines SET token_hash = %s, updated_at = now() WHERE id = %s",
                (hash_token(token), machine_id),
            )
            await self._issue(conn, machine_id, token, label, expires_in_seconds)
        return {
            "token": token,
            "id": machine_id,
            "join_command": join_command(server_url, token),
            "install_command": install_command(server_url, token),
        }

    async def ensure_local_join(self, server_url: str = "http://127.0.0.1:7820") -> dict[str, str]:
        """Make sure the main machine exists and mint a fresh token for its daemon.

        For ``scripts/dev.sh`` and the installer, which pass the token to
        ``prakta-machine join``. Rotating keeps this idempotent: whatever the
        local daemon held before, the newly joined credential is the valid one.
        """
        async with self.db.transaction() as conn:
            cur = await conn.execute(
                "SELECT id FROM prakta.machines WHERE is_main ORDER BY created_at LIMIT 1"
            )
            row = await cur.fetchone()
            if row is None:
                token = new_token()
                machine_id = await self._new_id(conn, MAIN_MACHINE_ID)
                await self._insert(conn, machine_id, MAIN_MACHINE_NAME, token, "", "", True)
                await self._issue(conn, machine_id, token, "local", None)
                record = await self._record(conn, machine_id)
                await notify(conn, TOPIC, {"op": "upsert", "data": self._json(record)})
                return {
                    "machine_id": machine_id,
                    "token": token,
                    "join_command": join_command(server_url, token),
                    "install_command": install_command(server_url, token),
                }
        rotated = await self.create_join_token(
            label="local", machine_id=row[0], server_url=server_url
        )
        return {
            "machine_id": rotated["id"],
            "token": rotated["token"],
            "join_command": rotated["join_command"],
        }

    async def list_machines(self) -> list[dict[str, Any]]:
        """All machines (``Machine`` shape) with live connection state."""
        async with self.db.connection() as conn:
            cur = conn.cursor(row_factory=dict_row)
            await cur.execute("SELECT * FROM prakta.machines ORDER BY is_main DESC, created_at")
            return [self._json(row) for row in await cur.fetchall()]

    async def get_machine(self, machine_id: str) -> dict[str, Any]:
        """One machine (``Machine`` shape); :class:`KeyError` when unknown."""
        async with self.db.connection() as conn:
            return self._json(await self._record(conn, machine_id))

    async def update_machine(
        self,
        machine_id: str,
        *,
        name: str | None = None,
        projects_dir: str | None = None,
        claude_config_dir: str | None = None,
    ) -> dict[str, Any]:
        """Change per-machine settings (Decision 20); ``None`` keeps a value."""
        async with self.db.transaction() as conn:
            await self._record(conn, machine_id)
            await conn.execute(
                """
                UPDATE prakta.machines SET
                    name = COALESCE(%s, name),
                    projects_dir = COALESCE(%s, projects_dir),
                    claude_config_dir = COALESCE(%s, claude_config_dir),
                    updated_at = now()
                WHERE id = %s
                """,
                (name, projects_dir, claude_config_dir, machine_id),
            )
            record = await self._record(conn, machine_id)
            await notify(conn, TOPIC, {"op": "upsert", "data": self._json(record)})
        return self._json(record)

    # ------------------------------------------------------------- handles

    async def get(self, machine_id: str) -> MachineHandle:
        """The live :class:`MachineHandle`.

        Raises :class:`KeyError` when unknown and :class:`MachineOffline`
        (a :class:`RuntimeError`) when the daemon is disconnected.
        """
        async with self.db.connection() as conn:
            record = await self._record(conn, machine_id)
        self.connection(machine_id)
        return MachineHandle(self, self._info(record))

    def is_connected(self, machine_id: str) -> bool:
        return machine_id in self._connections

    def connected_ids(self) -> set[str]:
        return set(self._connections)

    def main_handle(self) -> MachineHandle | None:
        """The main machine's live handle without awaiting the database, or
        ``None`` when its daemon is not connected. Plugin contexts resolve
        their default machine through this (sync callers)."""
        if MAIN_MACHINE_ID not in self._connections:
            return None
        info = self._info_cache.get(MAIN_MACHINE_ID) or MachineInfo(
            id=MAIN_MACHINE_ID, name="main", daemon_version=""
        )
        return MachineHandle(self, info)

    def connection(self, machine_id: str) -> DaemonConnection:
        connection = self._connections.get(machine_id)
        if connection is None:
            raise MachineOffline(f"machine {machine_id} is not connected")
        return connection

    async def wait_connection(
        self, machine_id: str, timeout: float | None = None
    ) -> DaemonConnection:
        """The current socket, waiting up to ``timeout`` (default
        :attr:`reconnect_timeout`) for the daemon to (re)connect."""
        loop = asyncio.get_running_loop()
        deadline = loop.time() + (timeout or self.reconnect_timeout)
        while machine_id not in self._connections:
            event = self._connected.setdefault(machine_id, asyncio.Event())
            event.clear()
            try:
                await asyncio.wait_for(event.wait(), max(deadline - loop.time(), 0))
            except TimeoutError as exc:
                raise MachineOffline(f"machine {machine_id} did not reconnect") from exc
        return self._connections[machine_id]

    async def list_processes(self, machine_id: str) -> list[dict[str, Any]]:
        """Running and spooled processes on a machine (``ProcessInfo`` items)."""
        return await (await self.get(machine_id)).list_processes()

    async def reattach_process(self, machine_id: str, process_id: str) -> RemoteProcess:
        """A Process handle for a run the daemon still has; ``lines(after_line)`` resumes."""
        return await (await self.get(machine_id)).reattach(process_id)

    # ------------------------------------------------------ terminal relay

    async def open_terminal(
        self,
        machine_id: str,
        cwd: str,
        *,
        cols: int = 120,
        rows: int = 30,
        argv: list[str] | None = None,
        env: dict[str, str] | None = None,
    ) -> Terminal:
        """Open a PTY; bridge :meth:`Terminal.output` / ``write`` / ``resize`` to the shell."""
        handle = await self.get(machine_id)
        return await handle.open_terminal(cwd, cols=cols, rows=rows, argv=argv, env=env)

    async def attach_terminal(self, machine_id: str, pty_id: str) -> Terminal:
        """A handle to an open PTY, e.g. after the shell reconnects."""
        return (await self.get(machine_id)).terminal(pty_id)

    def terminal_relay(self, resolve: Resolve, *, idle_seconds: float = 1800.0) -> TerminalRelay:
        """The live socket's terminal handler: ``terminal:<id>`` opens a PTY
        where ``resolve(id)`` says; its PTYs are closed at :meth:`stop`."""
        relay = TerminalRelay(self, resolve, idle_seconds=idle_seconds)
        self._relays.append(relay)
        return relay

    # ----------------------------------------------------------- websocket

    async def handle_websocket(self, websocket: WebSocket) -> None:
        """Serve one daemon connection: hello, framing, heartbeat."""
        await websocket.accept()
        try:
            hello = json.loads(await asyncio.wait_for(websocket.receive_text(), HELLO_TIMEOUT))
        except Exception:  # noqa: BLE001 — any bad first frame ends the socket
            await self._close(websocket, 1002)
            return
        token = hello.get("token") if isinstance(hello, dict) else None
        info = hello.get("info") if isinstance(hello, dict) else None
        record = None
        if isinstance(token, str) and isinstance(info, dict) and hello.get("kind") == "hello":
            record = await self._authenticate(token, info, hello.get("protocol"))
        if record is None:
            with contextlib.suppress(Exception):
                await websocket.send_text(
                    json.dumps(
                        {
                            "kind": "hello.error",
                            "error": {"code": "unauthorized", "message": "invalid join token"},
                        }
                    )
                )
            await self._close(websocket, CLOSE_UNAUTHORIZED)
            return

        machine_id = record["id"]
        self._info_cache[machine_id] = self._info(record)
        connection = DaemonConnection(
            machine_id, websocket, lambda frame: self.heartbeat(machine_id, frame)
        )
        previous = self._connections.get(machine_id)
        self._connections[machine_id] = connection
        self._connected.setdefault(machine_id, asyncio.Event()).set()
        if previous is not None:
            previous.close()
            await self._close(previous.websocket, CLOSE_REPLACED)
        try:
            await connection.send(
                {
                    "kind": "hello.ok",
                    "machine_id": machine_id,
                    "server_version": __version__,
                    "heartbeat_interval": self.heartbeat_interval,
                }
            )
            await self._publish(machine_id)
            # Start the frame reader BEFORE running connect listeners: their
            # RPCs (e.g. workers re-attach) await responses that only this
            # serve loop reads/dispatches. Running listeners inline first would
            # deadlock every re-attach until the request timeout.
            serve_task = asyncio.create_task(
                connection.serve(idle_timeout=self.heartbeat_interval * 3 + 5)
            )
            for callback in list(self._connect_listeners):
                try:
                    result = callback(machine_id)
                    if inspect.isawaitable(result):
                        await result
                except Exception:
                    log.exception("machines: connect listener for %s failed", machine_id)
            await serve_task
        except MachineOffline:
            pass
        finally:
            if self._connections.get(machine_id) is connection:
                del self._connections[machine_id]
                with contextlib.suppress(Exception):
                    await self._touch(machine_id, publish=True)
            await self._close(websocket, 1000)

    async def heartbeat(self, machine_id: str, info: dict[str, Any]) -> None:
        """Record a daemon heartbeat (last seen)."""
        await self._touch(machine_id, publish=False)

    async def stop(self) -> None:
        """Close the relayed terminals, then all daemon sockets, at shutdown."""
        for relay in self._relays:
            with contextlib.suppress(Exception):
                await relay.close_all()
        for connection in list(self._connections.values()):
            connection.close()
            await self._close(connection.websocket, 1001)
        self._connections.clear()

    # ------------------------------------------------------------ internals

    async def _authenticate(
        self, token: str, info: dict[str, Any], protocol: Any = None
    ) -> dict[str, Any] | None:
        token_hash = hash_token(token)
        async with self.db.transaction() as conn:
            cur = conn.cursor(row_factory=dict_row)
            await cur.execute(
                """
                SELECT m.id, t.expires_at, t.used_at
                FROM prakta.machines m
                LEFT JOIN prakta.join_tokens t ON t.token_hash = m.token_hash
                WHERE m.token_hash = %s AND m.enabled
                """,
                (token_hash,),
            )
            found = await cur.fetchone()
            if found is None:
                return None
            if (
                found["used_at"] is None
                and found["expires_at"] is not None
                and found["expires_at"] < datetime.now(UTC)
            ):
                return None
            details = {key: info[key] for key in ("hostname", "home", "python") if key in info}
            if isinstance(protocol, int) and not isinstance(protocol, bool):
                details["protocol"] = protocol
            await conn.execute(
                """
                UPDATE prakta.machines SET
                    daemon_version = %s, os = %s, arch = %s, info = %s,
                    name = CASE WHEN name = '' THEN %s ELSE name END,
                    last_seen = now(), updated_at = now()
                WHERE id = %s
                """,
                (
                    str(info.get("daemon_version", "")),
                    str(info.get("os", "")),
                    str(info.get("arch", "")),
                    Jsonb(details),
                    str(info.get("hostname", "")),
                    found["id"],
                ),
            )
            await conn.execute(
                "UPDATE prakta.join_tokens SET used_at = now() "
                "WHERE token_hash = %s AND used_at IS NULL",
                (token_hash,),
            )
            return await self._record(conn, found["id"])

    async def _touch(self, machine_id: str, *, publish: bool) -> None:
        async with self.db.transaction() as conn:
            await conn.execute(
                "UPDATE prakta.machines SET last_seen = now() WHERE id = %s", (machine_id,)
            )
            if publish:
                record = await self._record(conn, machine_id)
                await notify(conn, TOPIC, {"op": "upsert", "data": self._json(record)})

    async def _publish(self, machine_id: str) -> None:
        async with self.db.transaction() as conn:
            record = await self._record(conn, machine_id)
            await notify(conn, TOPIC, {"op": "upsert", "data": self._json(record)})

    @staticmethod
    async def _close(websocket: WebSocket, code: int) -> None:
        with contextlib.suppress(Exception):
            await websocket.close(code)

    @staticmethod
    async def _new_id(conn: AsyncConnection[Any], base: str) -> str:
        candidate = base
        while True:
            cur = await conn.execute("SELECT 1 FROM prakta.machines WHERE id = %s", (candidate,))
            if await cur.fetchone() is None:
                return candidate
            candidate = f"{base}-{secrets.token_hex(2)}"

    @staticmethod
    async def _insert(
        conn: AsyncConnection[Any],
        machine_id: str,
        name: str,
        token: str,
        projects_dir: str,
        claude_config_dir: str,
        is_main: bool,
    ) -> None:
        await conn.execute(
            """
            INSERT INTO prakta.machines
                (id, name, token_hash, projects_dir, claude_config_dir, is_main)
            VALUES (%s, %s, %s, %s, %s, %s)
            """,
            (
                machine_id,
                name,
                hash_token(token),
                projects_dir or DEFAULT_PROJECTS_DIR,
                claude_config_dir or DEFAULT_CLAUDE_CONFIG_DIR,
                is_main,
            ),
        )

    @staticmethod
    async def _issue(
        conn: AsyncConnection[Any],
        machine_id: str,
        token: str,
        label: str,
        expires_in_seconds: int | None,
    ) -> None:
        expires = (
            datetime.now(UTC) + timedelta(seconds=expires_in_seconds)
            if expires_in_seconds
            else None
        )
        await conn.execute("DELETE FROM prakta.join_tokens WHERE machine_id = %s", (machine_id,))
        await conn.execute(
            "INSERT INTO prakta.join_tokens (token_hash, label, machine_id, expires_at) "
            "VALUES (%s, %s, %s, %s)",
            (hash_token(token), label, machine_id, expires),
        )

    @staticmethod
    async def _record(conn: AsyncConnection[Any], machine_id: str) -> dict[str, Any]:
        cur = conn.cursor(row_factory=dict_row)
        await cur.execute("SELECT * FROM prakta.machines WHERE id = %s", (machine_id,))
        row = await cur.fetchone()
        if row is None:
            raise KeyError(machine_id)
        return row

    def _json(self, row: dict[str, Any]) -> dict[str, Any]:
        connected = row["id"] in self._connections
        if connected:
            status = "online"
        elif row["last_seen"] is None:
            status = "connecting"
        else:
            status = "offline"
        info = row["info"] or {}
        return {
            "id": row["id"],
            "name": row["name"],
            "is_main": row["is_main"],
            "status": status,
            "service_version": row["daemon_version"] or None,
            "projects_root": row["projects_dir"],
            "claude_config_dir": row["claude_config_dir"],
            "os": row["os"] or None,
            "arch": row["arch"] or None,
            "hostname": info.get("hostname"),
            "home": info.get("home"),
            "heartbeat_at": _iso(row["last_seen"]),
            "created_at": _iso(row["created_at"]),
        }

    @staticmethod
    def _info(row: dict[str, Any]) -> MachineInfo:
        return MachineInfo(
            id=row["id"],
            name=row["name"],
            daemon_version=row["daemon_version"],
            info=dict(row["info"] or {}),
            projects_dir=row["projects_dir"],
            claude_config_dir=row["claude_config_dir"],
            os=row["os"],
            arch=row["arch"],
        )

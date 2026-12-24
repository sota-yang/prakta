"""The commands that run and look after the server itself (``prakta serve``)."""

import argparse
import asyncio
import json
import os
import shutil
import sys
from collections.abc import Awaitable, Callable, Sequence
from pathlib import Path

import uvicorn

from prakta import __version__
from prakta.app import build_container, create_app
from prakta.auth import Auth
from prakta.config import CLI_ENV, URL_ENV, Config
from prakta.db import Database
from prakta.ops import (
    DEFAULT_HOST,
    DEFAULT_PORT,
    InstallOptions,
    Ops,
    OpsError,
    Runner,
    format_status,
)

# Daemon frames carry whole output lines, and a line may be 64 MB.
WS_MAX_SIZE = 256 * 1024 * 1024


async def local_join(server_url: str) -> str:
    """Mint the main machine's daemon token (``Machines.ensure_local_join``)."""
    container = build_container()
    await container.db.open()
    try:
        await container.db.migrate()
        return (await container.machines.ensure_local_join(server_url))["token"]
    finally:
        await container.db.close()


def owner_auth(config: Config) -> Auth:
    """An Auth for the secrets file only; its database is never opened."""
    return Auth(Database(config.database_url), secrets_path=config.secrets_path)


def advertise(host: str, port: int, data_dir: Path) -> None:
    """Tell the shells this server runs where it answers, and let them find its
    own ``prakta`` by that name whatever else is on the ``PATH``."""
    local = "127.0.0.1" if host in ("", "0.0.0.0", "::") else host
    os.environ[URL_ENV] = f"http://{local}:{port}"
    beside = Path(sys.executable).parent / "prakta"
    found = str(beside) if beside.exists() else shutil.which("prakta")
    if not found:
        return
    os.environ[CLI_ENV] = found
    # A folder with nothing else in it: the one it is in holds this server's
    # Python too, which a project's shell must not pick up.
    folder = data_dir / "bin"
    folder.mkdir(parents=True, exist_ok=True)
    link = folder / "prakta"
    if not (link.is_symlink() and os.readlink(link) == found):
        link.unlink(missing_ok=True)
        link.symlink_to(found)
    os.environ["PATH"] = os.pathsep.join([str(folder), os.environ.get("PATH", os.defpath)])


def serve(host: str, port: int) -> None:
    config = Config.from_env()
    created = asyncio.run(owner_auth(config).initialize())
    if created:
        print(
            f"Owner token (shown once; `prakta token` prints it again): {created}\n"
            f"Saved in {config.secrets_path}",
            flush=True,
        )
    advertise(host, port, config.data_dir)
    uvicorn.run(create_app(config=config), host=host, port=port, ws_max_size=WS_MAX_SIZE)


def token() -> None:
    print(asyncio.run(owner_auth(Config.from_env()).token()))


def run_ops[T](
    action: Callable[[Ops, Runner], Awaitable[T]], *, dry_run: bool = False, database: bool = True
) -> T:
    """Run one ops action; the pool is opened only for actions that read settings."""

    async def main() -> T:
        config = Config.from_env()
        db = Database(config.database_url, min_size=1, max_size=2)
        runner = Runner(dry_run=dry_run)
        ops = Ops(db, owner_auth(config), config=config, runner=runner)
        if not database:
            return await action(ops, runner)
        async with db:
            return await action(ops, runner)

    try:
        return asyncio.run(main())
    except OpsError as exc:
        print(f"prakta: {exc}", file=sys.stderr)
        sys.exit(1)


async def confirmed_rollback(ops: Ops, runner: Runner, *, yes: bool, timeout: float) -> None:
    question = "Restore the version and database from before the last upgrade? "
    question += "Writes since that upgrade are lost."
    if not yes and not runner.confirm(question):
        raise OpsError("rollback cancelled")
    await ops.rollback(timeout=timeout)


async def self_upgrade(ops: Ops, state: str) -> None:
    if state != "status":
        await ops.set_self_upgrade_enabled(state == "on")
    verified = await ops.rollback_verified()
    enabled = "on" if await ops.self_upgrade_enabled() else "off"
    print(f"self-upgrade: {enabled}")
    if verified:
        print(f"rollback verified: {verified['version']} at {verified['at']}")
    else:
        print("rollback verified: never (run `prakta ops verify-rollback`)")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="prakta")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    commands = parser.add_subparsers(dest="command", required=True)
    serve_parser = commands.add_parser("serve", help="run the HTTP server")
    serve_parser.add_argument("--host", default=DEFAULT_HOST)
    serve_parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    commands.add_parser("token", help="print the owner token (created when missing)")
    join = commands.add_parser(
        "local-join", help="print a fresh join token for this machine's own daemon"
    )
    join.add_argument("--server", default=f"http://{DEFAULT_HOST}:{DEFAULT_PORT}")

    dry_run = argparse.ArgumentParser(add_help=False)
    dry_run.add_argument("--dry-run", action="store_true", help="print each step, change nothing")
    timeout = argparse.ArgumentParser(add_help=False)
    timeout.add_argument(
        "--timeout", type=float, default=60.0, help="seconds the server has to pass /api/health"
    )

    install = commands.add_parser(
        "install", parents=[dry_run], help="set up Postgres, the data dir and systemd user units"
    )
    install.add_argument("--host", default=DEFAULT_HOST)
    install.add_argument("--port", type=int, default=DEFAULT_PORT)
    install.add_argument("--yes", action="store_true", help="start the Postgres container unasked")
    install.add_argument(
        "--install-postgres", action="store_true", help="install Postgres with apt (uses sudo)"
    )
    upgrade = commands.add_parser(
        "upgrade", parents=[dry_run, timeout], help="upgrade the server (rolls back on failure)"
    )
    upgrade.add_argument("--to", help="commit or package version (default: HEAD / newest)")
    upgrade.add_argument(
        "--daemon", action="store_true", help="upgrade this machine's daemon instead"
    )
    rollback = commands.add_parser(
        "rollback", parents=[dry_run, timeout], help="undo the last upgrade"
    )
    rollback.add_argument("--yes", action="store_true", help="do not ask first")
    backup = commands.add_parser(
        "backup", parents=[dry_run], help="back up the database, data dir and secrets"
    )
    backup.add_argument("--keep", type=int, default=7, help="backups to keep (default 7)")
    restore = commands.add_parser(
        "restore",
        parents=[dry_run, timeout],
        help="restore a backup (destructive; requires --yes)",
    )
    restore.add_argument("backup", help="backup directory or its manifest.json")
    restore.add_argument(
        "--yes",
        action="store_true",
        help="replace the database, data dir and secrets",
    )
    ops = commands.add_parser("ops", help="operations settings")
    ops_commands = ops.add_subparsers(dest="ops_command", required=True)
    ops_commands.add_parser(
        "status", help="server, database, systemd, daemon and backup health"
    ).add_argument("--json", action="store_true", help="print the status as JSON")
    ops_commands.add_parser(
        "verify-rollback",
        parents=[dry_run, timeout],
        help="rehearse upgrade + rollback; required before self-upgrade",
    )
    toggle = ops_commands.add_parser("self-upgrade", help="may Prakta upgrade itself?")
    toggle.add_argument("state", choices=["on", "off", "status"])
    return parser


def main(argv: Sequence[str] | None = None) -> None:
    args = build_parser().parse_args(argv)

    if args.command == "serve":
        serve(args.host, args.port)
    elif args.command == "token":
        token()
    elif args.command == "local-join":
        print(asyncio.run(local_join(args.server)))
    elif args.command == "install":
        options = InstallOptions(
            host=args.host, port=args.port, yes=args.yes, install_postgres=args.install_postgres
        )
        run_ops(lambda o, _: o.install(options), dry_run=args.dry_run, database=False)
    elif args.command == "upgrade" and args.daemon:
        run_ops(lambda o, _: o.upgrade_daemon(), dry_run=args.dry_run, database=False)
    elif args.command == "upgrade":
        run_ops(lambda o, _: o.upgrade(args.to, timeout=args.timeout), dry_run=args.dry_run)
    elif args.command == "rollback":
        run_ops(
            lambda o, r: confirmed_rollback(o, r, yes=args.yes, timeout=args.timeout),
            dry_run=args.dry_run,
            database=False,
        )
    elif args.command == "backup":
        path = run_ops(lambda o, _: o.backup(keep=args.keep), dry_run=args.dry_run)
        print(f"backup: {path}")
    elif args.command == "restore":
        run_ops(
            lambda o, _: o.restore(Path(args.backup), yes=args.yes, timeout=args.timeout),
            dry_run=args.dry_run,
            database=False,
        )
    elif args.ops_command == "status":
        status = run_ops(lambda o, _: o.status(), database=False)
        if args.json:
            print(json.dumps(status, indent=2, sort_keys=True))
        else:
            print(format_status(status))
    elif args.ops_command == "verify-rollback":
        verify = run_ops(lambda o, _: o.verify_rollback(timeout=args.timeout), dry_run=args.dry_run)
        if not args.dry_run:
            print(f"rollback verified on {verify.label}; `prakta ops self-upgrade on` is allowed")
    else:
        run_ops(lambda o, _: self_upgrade(o, args.state))

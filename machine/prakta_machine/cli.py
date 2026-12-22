"""``prakta-machine join <server-url> <join-token>``, ``prakta-machine run`` and
``prakta-machine install``."""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import logging
import signal
import sys
from collections.abc import Sequence

from prakta_machine import __version__, credentials, install
from prakta_machine.client import RETRYABLE, Daemon, Rejected, verify

EXIT_NOT_JOINED = 2
EXIT_REJECTED = 3


def join(server: str, token: str) -> int:
    try:
        machine_id = asyncio.run(verify(server, token))
    except Rejected as exc:
        print(f"prakta-machine: {exc}", file=sys.stderr)
        return EXIT_REJECTED
    except RETRYABLE as exc:
        # Saved anyway: an installer may join before the server is up, and
        # `run` verifies the token on every connect.
        print(f"prakta-machine: server not reachable ({exc}); saved, will retry", file=sys.stderr)
        machine_id = ""
    path = credentials.save(credentials.Credentials(server, token, machine_id))
    print(f"joined {server} as {machine_id or '(unverified)'}; credentials in {path}")
    return 0


async def _run() -> int:
    saved = credentials.load()
    if saved is None:
        print("prakta-machine: not joined; run `prakta-machine join` first", file=sys.stderr)
        return EXIT_NOT_JOINED
    task = asyncio.create_task(Daemon(saved).run())
    loop = asyncio.get_running_loop()
    for signum in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(signum, task.cancel)
    try:
        await task
    except Rejected as exc:
        logging.getLogger("prakta_machine").error("%s", exc)
        return EXIT_REJECTED
    except asyncio.CancelledError:
        pass
    return 0


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="prakta-machine", description="Prakta machine daemon.")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    commands = parser.add_subparsers(dest="command", required=True)
    joiner = commands.add_parser("join", help="register this machine with a Prakta server")
    joiner.add_argument("server", help="server URL, e.g. http://host:7820")
    joiner.add_argument("token", help="one-time join token from the server")
    commands.add_parser("run", help="connect to the server and serve requests")
    installer = commands.add_parser(
        "install", help="join (with --server/--token) and run as a systemd user service"
    )
    installer.add_argument("--server", help="server URL to join")
    installer.add_argument("--token", help="join token from the server")
    installer.add_argument("--dry-run", action="store_true", help="print each step only")
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    if args.command == "join":
        sys.exit(join(args.server, args.token))
    if args.command == "install":
        if bool(args.server) != bool(args.token):
            parser.error("--server and --token go together")
        joining = (lambda: join(args.server, args.token)) if args.server else None
        sys.exit(install.install(join=joining, dry_run=args.dry_run))
    with contextlib.suppress(KeyboardInterrupt):
        sys.exit(asyncio.run(_run()))

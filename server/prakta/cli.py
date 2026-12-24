"""The ``prakta`` command: what the owner and the Bots do by it (``prakta.commands``),
and what runs the server. The second loads all of the server, so the first, which a
Bot calls many times over, does without it."""

from __future__ import annotations

import sys
from collections.abc import Sequence

from prakta.commands import NOUNS, overview, run, unknown

#: The verbs of ``prakta.server_cli``.
SERVER = (
    "serve",
    "token",
    "local-join",
    "install",
    "upgrade",
    "rollback",
    "backup",
    "restore",
    "ops",
)


def main(argv: Sequence[str] | None = None) -> None:
    words = list(sys.argv[1:] if argv is None else argv)
    first = words[0] if words else "help"
    if first in ("help", "-h", "--help"):
        print(f"{overview()}\n\nthe server itself (`prakta <verb> --help`): {', '.join(SERVER)}")
        return
    if first in SERVER or first == "--version":
        from prakta import server_cli

        server_cli.main(words)
        return
    if code := run(words) if first in NOUNS else unknown(first, SERVER):
        sys.exit(code)
